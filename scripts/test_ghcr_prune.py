"""Tests for ghcr-prune.py's reachability plan: python3 -m unittest discover -s scripts"""
import datetime as dt
import importlib.util
import pathlib
import unittest

spec = importlib.util.spec_from_file_location('ghcr_prune', pathlib.Path(__file__).with_name('ghcr-prune.py'))
prune = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prune)

NOW = dt.datetime(2026, 12, 10, tzinfo=dt.timezone.utc)
OLD, NEW = '2026-11-01T00:00:00Z', '2026-12-09T23:00:00Z'
INDEX = 'application/vnd.oci.image.index.v1+json'
IMAGE = 'application/vnd.oci.image.manifest.v1+json'


def d(n):
    return f'sha256:{n:064x}'


def image(subject=None):
    m = {'mediaType': IMAGE, 'config': {}, 'layers': []}
    if subject:
        m['subject'] = {'digest': subject}
    return m


def index(*children, attest=()):
    ms = [{'mediaType': IMAGE, 'digest': c, 'platform': {'os': 'linux', 'architecture': a}}
          for c, a in zip(children, ('amd64', 'arm64'))]
    ms += [{'mediaType': IMAGE, 'digest': a, 'platform': {'os': 'unknown', 'architecture': 'unknown'},
            'annotations': {'vnd.docker.reference.type': 'attestation-manifest', 'vnd.docker.reference.digest': s}}
           for a, s in attest]
    return {'mediaType': INDEX, 'manifests': ms}


def run(entries):
    """entries: list of (digest, manifest, tags, created)."""
    versions = [{'id': i, 'name': dg, 'created_at': c, 'metadata': {'container': {'tags': t}}}
                for i, (dg, _, t, c) in enumerate(entries)]
    manifests = {dg: m for dg, m, _, _ in entries}
    keep, orphans, _, warnings = prune.plan(versions, manifests.__getitem__, NOW, dt.timedelta(days=7))
    return keep, sorted(v['name'] for v in orphans), warnings


class PlanTest(unittest.TestCase):
    def test_children_and_attestations_of_tagged_index_are_kept(self):
        keep, orphans, _ = run([
            (d(1), index(d(2), d(3), attest=[(d(4), d(2)), (d(5), d(3))]), ['1.0.0', 'latest'], OLD),
            (d(2), image(), [], OLD), (d(3), image(), [], OLD), (d(4), image(), [], OLD), (d(5), image(), [], OLD),
        ])
        self.assertEqual(orphans, [])
        self.assertIn('platform linux/amd64 of 1.0.0, latest', keep[d(2)])
        self.assertIn('attestation', keep[d(4)])

    def test_untagged_old_index_and_its_exclusive_children_are_orphans(self):
        _, orphans, _ = run([
            (d(1), index(d(2), d(3)), ['edge'], OLD), (d(2), image(), [], OLD), (d(3), image(), [], OLD),
            (d(10), index(d(11), d(3)), [], OLD), (d(11), image(), [], OLD),
        ])
        self.assertEqual(orphans, [d(10), d(11)])  # d(3) is shared with the tagged index

    def test_young_untagged_index_protects_old_children(self):
        _, orphans, _ = run([
            (d(1), image(), ['keep'], OLD),
            (d(10), index(d(11)), [], NEW), (d(11), image(), [], OLD),
        ])
        self.assertEqual(orphans, [])

    def test_young_children_of_a_tagged_index_show_the_tag(self):
        keep, orphans, _ = run([
            (d(1), index(d(2), attest=[(d(3), d(2))]), ['0.1.0-test.2'], OLD),
            (d(2), image(), [], NEW), (d(3), image(), [], NEW),
            (d(10), index(d(11)), [], NEW), (d(11), image(), [], NEW),
        ])
        self.assertEqual(orphans, [])
        self.assertEqual(keep[d(2)], 'platform linux/amd64 of 0.1.0-test.2')
        self.assertIn('of 0.1.0-test.2', keep[d(3)])
        self.assertEqual(keep[d(10)], 'younger than 7 days')
        self.assertIn('(younger than 7 days)', keep[d(11)])

    def test_referrers_follow_their_subject(self):
        keep, orphans, _ = run([
            (d(1), index(d(2)), ['1.0.0'], OLD), (d(2), image(), [], OLD),
            (d(3), image(subject=d(2)), [], OLD),          # e.g. a signature or attestation bundle
            (d(4), image(subject=d(3)), [], OLD),          # referrer of a referrer
            (d(5), image(subject=d(99)), [], OLD),         # subject no longer exists
        ])
        self.assertEqual(orphans, [d(5)])
        self.assertIn('referrer', keep[d(4)])

    def test_dangling_reference_is_reported(self):
        _, _, warnings = run([(d(1), index(d(2)), ['x'], OLD)])
        self.assertEqual(len(warnings), 1)

    def test_refuses_when_nothing_is_tagged(self):
        with self.assertRaises(prune.Abort):
            run([(d(1), image(), [], OLD)])


if __name__ == '__main__':
    unittest.main()
