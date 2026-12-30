"""Which commit the README's rows are read at.

The defect: this repository's own rows were read at origin/main, which on a push is the base
branch - the commit before the fix. A commit that corrected a stale row was therefore judged
against the commit that still had the stale row, so it could never pass the check it was
making. A sibling's rows are still read at the pin, because a number checked against a newer
commit than the one drawn is stale in the way the pin exists to prevent.
"""

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import readme_row_numbers as rows  # noqa: E402


class WhichRefTheRowsAreReadAt(unittest.TestCase):
    def test_this_repository_is_read_at_head(self):
        self.assertEqual(rows.default_ref(ROOT), "HEAD")

    def test_a_sibling_is_not(self):
        sibling = os.path.join(os.path.dirname(ROOT), "some-sibling-lane")
        self.assertEqual(rows.default_ref(sibling), "origin/main")

    def test_an_explicit_ref_still_wins(self):
        # check() must not quietly override a caller that named a commit
        self.assertEqual(rows.check.__defaults__, (None,),
                         "check() should default to no ref so default_ref() decides")

    def test_the_flag_defaults_to_none_so_the_resolver_decides(self):
        with open(os.path.join(ROOT, "scripts", "readme_row_numbers.py"),
                  encoding="utf-8") as fh:
            body = fh.read()
        self.assertIn('ap.add_argument("--ref", default=None', body)
        self.assertNotIn('ap.add_argument("--ref", default="origin/main"', body)


if __name__ == "__main__":
    unittest.main()
