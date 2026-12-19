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
        self.assertEqual(st.releases(LEGACY), [])
        self.assertEqual(st.floating('2.6.0', LEGACY), ['2.6', 'latest'])

    def test_rebuild_keeps_the_floating_tags_it_had(self):
        self.assertEqual(st.floating('2.6.0', LEGACY + ['2.6.0', '2.6']), ['2.6', 'latest'])

    def test_older_line_does_not_move_newer_floating_tags(self):
        tags = ['2.6.0', '2.7.0']
        self.assertEqual(st.floating('2.6.0', tags), ['2.6'])
        self.assertEqual(st.floating('2.6.1', tags + ['2.6.1']), ['2.6'])
        self.assertEqual(st.floating('2.7.0', tags), ['2.7', 'latest'])

    def test_older_patch_takes_no_floating_tag(self):
        self.assertEqual(st.floating('2.6.0', ['2.6.0', '2.6.1']), [])

    def test_released_versions_sort_numerically(self):
        self.assertEqual(st.releases(LEGACY + ['2.10.0', '2.6.0', '2', '2.6', '2.6.0-r1']), [(2, 6, 0), (2, 10, 0)])

    def test_rejects_bad_input(self):
        with self.assertRaises(SystemExit):
            st.floating('v2.6.0', [])
        with self.assertRaises(SystemExit):
            st.floating('2.6.0-r1', [])


if __name__ == '__main__':
    unittest.main()
