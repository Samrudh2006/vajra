"""A guard that swept nothing is not a guard that found nothing.

kavacham ported the unverified-exit guard with a single literal that occurred nowhere in its
repository, so the guard examined zero branches and its run read exactly like coverage. The
rule these tests pin: a sweeping guard reports how many things it examined, and zero is a
failure. They also pin that the rule itself can fail - on a zero count, on a missing count,
and on a guard that is not in the list at all.
"""

from __future__ import annotations

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_all  # noqa: E402


class SweepCounts(unittest.TestCase):
    def test_a_count_above_zero_passes(self):
        self.assertEqual(check_all.sweep_count_problem(
            "scripts/check_unverified_exit.py",
            "ok  12 unverified branch(es) examined, none of them returns 0"), "")

    def test_zero_is_a_failure(self):
        problem = check_all.sweep_count_problem(
            "scripts/check_unverified_exit.py",
            "ok  0 unverified branch(es) examined, none of them returns 0")
        self.assertIn("examined 0", problem)

    def test_no_count_is_a_failure(self):
        problem = check_all.sweep_count_problem("scripts/check_unverified_exit.py", "all good")
        self.assertIn("printed no count", problem)

    def test_a_guard_outside_the_list_is_left_alone(self):
        self.assertEqual(check_all.sweep_count_problem("scripts/check_assets.py", "anything"), "")

    def test_every_listed_guard_exists(self):
        import json
        with open(os.path.join(ROOT, "scripts", "sweep_counts.json"), encoding="utf-8") as fh:
            guards = json.load(fh)["guards"]
        for name in guards:
            self.assertTrue(os.path.exists(os.path.join(ROOT, name)),
                            "%s is listed but is not in the repository" % name)


if __name__ == "__main__":
    unittest.main()
