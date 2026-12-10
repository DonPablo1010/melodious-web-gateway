"""Tests for stable-tags.py: python3 -m unittest discover -s scripts"""
import importlib.util
import pathlib
import unittest

spec = importlib.util.spec_from_file_location('stable_tags', pathlib.Path(__file__).with_name('stable-tags.py'))
st = importlib.util.module_from_spec(spec)
spec.loader.exec_module(st)

LEGACY = ['0.1.0', '0.1.0-test.1', '0.1.0-test.2', 'latest', 'edge', 'sha-248cf91a0c95-base-08a4-run-1-2-amd64']


class StableTagsTest(unittest.TestCase):
    def test_first_release_ignores_legacy_tags(self):
        self.assertEqual(st.next_revision('2.6.0', LEGACY), '2.6.0-r1')
        self.assertEqual(st.floating('2.6.0-r1', LEGACY), ['2.6.0', '2.6', 'latest'])

    def test_rebuild_gets_next_revision(self):
        tags = LEGACY + ['2.6.0-r1', '2.6.0-r2', '2.6.1-r1']
        self.assertEqual(st.next_revision('2.6.0', tags), '2.6.0-r3')
        self.assertEqual(st.next_revision('2.6.1', tags), '2.6.1-r2')

    def test_older_line_does_not_move_newer_floating_tags(self):
        tags = ['2.6.0-r1', '2.7.0-r1']
        self.assertEqual(st.floating('2.6.0-r2', tags), ['2.6.0', '2.6'])
        self.assertEqual(st.floating('2.6.1-r1', tags + ['2.6.1-r1']), ['2.6.1', '2.6'])
        self.assertEqual(st.floating('2.7.0-r2', tags), ['2.7.0', '2.7', 'latest'])

    def test_older_patch_keeps_only_its_own_tag(self):
        self.assertEqual(st.floating('2.6.0-r2', ['2.6.0-r1', '2.6.1-r1']), ['2.6.0'])

    def test_rejects_bad_input(self):
        with self.assertRaises(SystemExit):
            st.next_revision('v2.6.0', [])
        with self.assertRaises(SystemExit):
            st.floating('2.6.0', [])


if __name__ == '__main__':
    unittest.main()
