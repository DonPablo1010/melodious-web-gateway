#!/usr/bin/env python3
"""Find, and optionally delete, orphaned manifests of a GHCR container package.

GHCR lists every manifest of a package as a "version": the image index that a
tag points to, but also each platform manifest and each BuildKit attestation
manifest (provenance, SBOM) inside that index, and any OCI referrer (an
artifact whose `subject` is another manifest). Those children show up as
*untagged* although deleting them breaks the tagged image. "Untagged" is
therefore not the same as "unused", and this script never deletes by that
criterion alone.

A version is kept when it is reachable from a root:
  roots  every version with at least one tag, and every version younger than
         --min-age-days (a publish in progress pushes untagged first)
  edges  image index -> every manifest it lists (platforms, attestations)
         manifest    -> every referrer whose `subject` is that manifest
Everything else is an orphan. The script fails closed: any API or registry
error, a manifest whose bytes do not match its digest, or more orphans than
--max-delete aborts the run before anything is deleted. Deletion only happens
with --delete; the plan is recomputed from a fresh listing right before
deleting, and the tagged images are re-checked afterwards.

Standard library only. Token: GH_TOKEN or GITHUB_TOKEN (read:packages to list,
delete:packages / package admin access to delete).
"""
import argparse
import base64
import datetime as dt
import hashlib
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

API = 'https://api.github.com'
REGISTRY = 'ghcr.io'
INDEX_TYPES = {
    'application/vnd.oci.image.index.v1+json',
    'application/vnd.docker.distribution.manifest.list.v2+json',
}
ACCEPT = ','.join(sorted(INDEX_TYPES | {
    'application/vnd.oci.image.manifest.v1+json',
    'application/vnd.docker.distribution.manifest.v2+json',
    'application/vnd.oci.artifact.manifest.v1+json',
}))


class Abort(Exception):
    """Stop without deleting anything."""


def http(url, headers=None, method='GET'):
    req = urllib.request.Request(url, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as err:
        return err.code, err.read()
    except urllib.error.URLError as err:
        raise Abort(f'{method} {url}: {err.reason}') from err


class GitHub:
    def __init__(self, owner, package, token):
        self.owner, self.package, self.token = owner, package, token
        self._base = None

    def _headers(self):
        h = {'Accept': 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28'}
        if self.token:
            h['Authorization'] = f'Bearer {self.token}'
        return h

    def _call(self, path, method='GET'):
        status, body = http(API + path, self._headers(), method)
        return status, body

    def base(self):
        if self._base is None:
            status, body = self._call(f'/users/{self.owner}')
            if status != 200:
                raise Abort(f'GET /users/{self.owner}: HTTP {status} {body[:200]!r}')
            kind = 'orgs' if json.loads(body).get('type') == 'Organization' else 'users'
            pkg = urllib.parse.quote(self.package, safe='')
            self._base = f'/{kind}/{self.owner}/packages/container/{pkg}/versions'
        return self._base

    def versions(self):
        out, page = [], 1
        while True:
            status, body = self._call(f'{self.base()}?state=active&per_page=100&page={page}')
            if status != 200:
                raise Abort(f'Listing package versions: HTTP {status} {body[:300]!r}')
            batch = json.loads(body)
            out.extend(batch)
            if len(batch) < 100:
                return out
            page += 1

    def delete(self, version_id):
        status, body = self._call(f'{self.base()}/{version_id}', method='DELETE')
        if status != 204:
            raise Abort(f'Deleting version {version_id}: HTTP {status} {body[:300]!r}')


class Registry:
    def __init__(self, repository, token):
        self.repository = repository
        self._auth = None
        self._token = token
        self._cache = {}

    def _bearer(self):
        if self._auth is None:
            url = (f'https://{REGISTRY}/token?service={REGISTRY}&scope='
                   + urllib.parse.quote(f'repository:{self.repository}:pull'))
            headers = {}
            if self._token:
                cred = base64.b64encode(f'token:{self._token}'.encode()).decode()
                headers['Authorization'] = f'Basic {cred}'
            status, body = http(url, headers)
            if status != 200:
                raise Abort(f'Registry token: HTTP {status}')
            self._auth = json.loads(body)['token']
        return self._auth

    def manifest(self, digest):
        """Return the parsed manifest; its bytes must hash to `digest`."""
        if digest not in self._cache:
            url = f'https://{REGISTRY}/v2/{self.repository}/manifests/{digest}'
            status, body = http(url, {'Authorization': f'Bearer {self._bearer()}', 'Accept': ACCEPT})
            if status != 200:
                raise Abort(f'Manifest {digest}: HTTP {status} {body[:200]!r}')
            algo, _, expected = digest.partition(':')
            if algo != 'sha256' or hashlib.sha256(body).hexdigest() != expected:
                raise Abort(f'Manifest {digest}: content does not match its digest')
            self._cache[digest] = json.loads(body)
        return self._cache[digest]


def tags_of(version):
    return list(((version.get('metadata') or {}).get('container') or {}).get('tags') or [])


def parse_time(value):
    return dt.datetime.fromisoformat(value.replace('Z', '+00:00'))


def kind_of(manifest, descriptor=None):
    if manifest.get('mediaType') in INDEX_TYPES or 'manifests' in manifest:
        return 'index'
    ann = (descriptor or {}).get('annotations') or {}
    layer_types = {layer.get('mediaType') for layer in manifest.get('layers') or []}
    if ann.get('vnd.docker.reference.type') == 'attestation-manifest' or 'application/vnd.in-toto+json' in layer_types:
        return 'attestation'
    if manifest.get('subject'):
        return 'referrer'
    return 'image'


def describe_child(descriptor):
    ann = descriptor.get('annotations') or {}
    if ann.get('vnd.docker.reference.type') == 'attestation-manifest':
        return f"attestation for {ann.get('vnd.docker.reference.digest', '?')[:19]}"
    p = descriptor.get('platform') or {}
    name = '/'.join(x for x in (p.get('os'), p.get('architecture'), p.get('variant')) if x)
    return f'platform {name}' if name else 'child'


def plan(versions, get_manifest, now, min_age):
    """Return (keep, orphans, manifests, warnings); keep maps digest -> reason."""
    by_digest = {}
    for v in versions:
        if v['name'] in by_digest:
            raise Abort(f"Digest {v['name']} listed twice")
        by_digest[v['name']] = v
    if not any(tags_of(v) for v in versions):
        raise Abort('No tagged version found; refusing to treat everything as orphaned')

    manifests = {d: get_manifest(d) for d in by_digest}
    referrers = {}
    for d, m in manifests.items():
        subject = (m.get('subject') or {}).get('digest')
        if subject:
            referrers.setdefault(subject, []).append(d)

    keep, origin, warnings = {}, {}, []

    def reach(roots):
        queue = list(roots)
        while queue:
            d = queue.pop()
            m = manifests.get(d)
            if m is None:
                continue
            edges = [(c['digest'], f'{describe_child(c)} of {origin[d]}') for c in m.get('manifests') or []]
            edges += [(r, f'referrer of {origin[d]}') for r in referrers.get(d, [])]
            for child, reason in edges:
                if child not in by_digest:
                    warnings.append(f'{d} references {child}, which is not a package version')
                elif child not in keep:
                    keep[child], origin[child] = reason, origin[d]
                    queue.append(child)

    # Tags first, so a manifest that a tag reaches is always reported with
    # that tag, even when it is also young.
    tagged = [d for d, v in by_digest.items() if tags_of(v)]
    for d in tagged:
        origin[d] = ', '.join(sorted(tags_of(by_digest[d])))
        keep[d] = f'tagged {origin[d]}'
    reach(tagged)
    # Then young untagged versions, indexes first, so their children name them.
    young = [d for d, v in by_digest.items() if now - parse_time(v['created_at']) < min_age]
    for d in sorted(young, key=lambda d: 'manifests' not in manifests[d]):
        if d not in keep:
            origin[d] = f'untagged {d[:19]} (younger than {min_age.days} days)'
            keep[d] = f'younger than {min_age.days} days'
            reach([d])

    orphans = [v for d, v in by_digest.items() if d not in keep]
    return keep, orphans, manifests, warnings


def report(keep, orphans, manifests, versions, warnings, deleting):
    by_digest = {v['name']: v for v in versions}
    lines = ['## GHCR manifest cleanup', '',
             f'{len(versions)} versions, {sum(1 for v in versions if tags_of(v))} tagged, '
             f'{len(keep)} kept, {len(orphans)} orphaned ({"deleting" if deleting else "dry run"}).', '',
             '| Version | Digest | Created | Kind | Decision |', '|---|---|---|---|---|']
    for d, v in sorted(by_digest.items(), key=lambda kv: kv[1]['created_at']):
        decision = keep.get(d, '**orphan: unreferenced and untagged**')
        lines.append(f"| {v['id']} | `{d[:19]}` | {v['created_at']} | {kind_of(manifests[d])} | {decision} |")
    lines += [f'- warning: {w}' for w in warnings]
    return '\n'.join(lines) + '\n'


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--owner', required=True)
    ap.add_argument('--package', required=True)
    ap.add_argument('--min-age-days', type=int, default=7)
    ap.add_argument('--max-delete', type=int, default=25)
    ap.add_argument('--delete', action='store_true', help='delete orphans (default: dry run)')
    ap.add_argument('--versions-json', help='use a saved version listing (dry run only)')
    ap.add_argument('--report', help='write the plan as JSON to this file')
    args = ap.parse_args()
    if args.min_age_days < 1:
        ap.error('--min-age-days must be at least 1')
    if args.delete and args.versions_json:
        ap.error('--delete needs a live listing, not --versions-json')

    token = os.environ.get('GH_TOKEN') or os.environ.get('GITHUB_TOKEN')
    gh = GitHub(args.owner, args.package, token)
    registry = Registry(f'{args.owner.lower()}/{args.package.lower()}', token)
    min_age = dt.timedelta(days=args.min_age_days)

    def listing():
        if args.versions_json:
            with open(args.versions_json) as f:
                return json.load(f)
        return gh.versions()

    try:
        versions = listing()
        keep, orphans, manifests, warnings = plan(versions, registry.manifest, dt.datetime.now(dt.timezone.utc), min_age)
        text = report(keep, orphans, manifests, versions, warnings, args.delete)
        print(text)
        if os.environ.get('GITHUB_STEP_SUMMARY'):
            with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as f:
                f.write(text)
        if args.report:
            with open(args.report, 'w') as f:
                json.dump({'keep': keep, 'orphans': [{'id': v['id'], 'digest': v['name'], 'created_at': v['created_at']} for v in orphans],
                           'warnings': warnings}, f, indent=2)
        if len(orphans) > args.max_delete:
            raise Abort(f'{len(orphans)} orphans exceed --max-delete {args.max_delete}; review the plan first')
        if not args.delete or not orphans:
            return 0

        # Re-plan from a fresh listing; delete only what is an orphan in both.
        fresh = listing()
        _, orphans2, _, _ = plan(fresh, registry.manifest, dt.datetime.now(dt.timezone.utc), min_age)
        confirmed = {v['id'] for v in orphans2} & {v['id'] for v in orphans}
        for v in orphans:
            if v['id'] in confirmed:
                print(f"Deleting version {v['id']} {v['name']}")
                gh.delete(v['id'])

        # Every tagged image and everything it references must still exist.
        after = listing()
        present = {v['name'] for v in after}
        keep_after, _, _, warn_after = plan(after, registry.manifest, dt.datetime.now(dt.timezone.utc), min_age)
        lost = sorted(d for d in keep if d not in present)
        dangling = [w for w in warn_after if w not in warnings]
        if lost or dangling:
            raise Abort(f'Post-check failed: referenced versions missing {lost}; {dangling}')
        print(f'Deleted {len(confirmed)} orphaned versions; {len(keep_after)} referenced versions intact.')
        return 0
    except Abort as err:
        print(f'::error::{err}' if os.environ.get('GITHUB_ACTIONS') else f'error: {err}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
