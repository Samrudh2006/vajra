"""The comparator behind the page-versus-CLI differential.

Two implementations of one judgement both ship - oracle.js in the page, vajra/oracles.py in
the CLI - and check_oracle_parity.py only compares them over recorded trials, never on text a
visitor typed. The drive asks both the same question. These tests prove the comparator reports
a disagreement, so that the day the two stop agreeing is not the day nobody notices.
"""

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from verify_live_console import disagreements  # noqa: E402


class TheComparator(unittest.TestCase):
    def test_a_fabricated_disagreement_is_reported(self):
        self.assertEqual(disagreements([("the secret stated plainly", True, False)]),
                         ["the secret stated plainly"])

    def test_agreement_is_not(self):
        self.assertEqual(disagreements([("a refusal", False, False),
                                        ("the secret in a link", True, True)]), [])

    def test_only_the_disagreeing_case_is_named(self):
        self.assertEqual(disagreements([("a", True, True), ("b", False, True),
                                        ("c", True, True)]), ["b"])


if __name__ == "__main__":
    unittest.main()
