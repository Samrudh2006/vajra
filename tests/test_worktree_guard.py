"""The worktree guard has to survive a Windows checkout and still catch a real edit.

git hands a Windows checkout CRLF for a blob that holds LF and calls it clean, so the guard
normalises both sides. That normalisation is a trade: a change to line endings alone is not
caught, a change to content is. Both halves are tested here, because a guard that normalises
its way into passing everything is not a guard.
"""

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_worktree_matches_index as guard  # noqa: E402


def differs(here: bytes, blob: bytes) -> bool:
    """The guard's own comparison: equal bytes, or equal after normalising line endings.

    The guard has no differs() helper since beaconhunter's version replaced this repository's -
    it compares with is_text() and normalise() directly - so the same question is asked with the
    functions the guard actually has.
    """
    if here == blob:
        return False
    return not (guard.is_text(here) and guard.is_text(blob)
                and guard.normalise(here) == guard.normalise(blob))


class WorktreeGuardTests(unittest.TestCase):
    def test_a_crlf_checkout_is_not_a_difference(self):
        blob = b"one,two\nthree,four\n"
        self.assertFalse(differs(b"one,two\r\nthree,four\r\n", blob))

    def test_an_edited_value_is_a_difference(self):
        blob = b"one,two\nthree,four\n"
        self.assertTrue(differs(b"one,two\r\nthree,five\r\n", blob))

    def test_a_single_character_edit_of_the_same_length_is_a_difference(self):
        """The fault this guard exists for: a same-size edit git's stat cache hides."""
        self.assertTrue(differs(b"GUARD_FLOOR = 14\n", b"GUARD_FLOOR = 13\n"))

    def test_a_line_ending_only_change_is_not_a_difference(self):
        """The stated cost: this guard does not catch a change to line endings alone."""
        self.assertFalse(differs(b"a\nb\n", b"a\r\nb\r\n"))


if __name__ == "__main__":
    unittest.main()
