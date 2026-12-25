import unittest

from textkit import squeeze


class TestSqueeze(unittest.TestCase):
    def test_runs_become_one_space(self):
        self.assertEqual(squeeze("a  b\n c"), "a b c")

    def test_ends_are_trimmed(self):
        self.assertEqual(squeeze("  a  "), "a")
