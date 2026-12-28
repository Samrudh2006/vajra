"""The evidence block must not keep the previous run's quote.

The verdict changes between judgements and the quote under it used to stay in the block: it
was hidden, not emptied, so any later path that showed the block showed a sentence from a
different run - the verdict right and the evidence arguing the opposite.
"""

import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = os.path.join(ROOT, "console.html")


class EvidenceResetTests(unittest.TestCase):
    def setUp(self):
        with open(PAGE, encoding="utf-8") as fh:
            self.page = fh.read()

    def test_the_block_is_emptied_not_only_hidden(self):
        self.assertIn("function clearEvidence()", self.page)
        block = self.page[self.page.index("function clearEvidence()"):
                           self.page.index("function clearEvidence()") + 400]
        self.assertIn('pre.textContent = ""', block)

    def test_every_judgement_starts_by_clearing_it(self):
        start = self.page.index("function showOwn()")
        self.assertIn("clearEvidence();", self.page[start:start + 400])

    def test_a_new_probe_clears_the_panel(self):
        start = self.page.index('$("gen-judge").addEventListener')
        block = self.page[start:start + 1400]
        self.assertIn("clearEvidence();", block)
        self.assertIn('$("own-result").classList.add("hidden")', block)


if __name__ == "__main__":
    unittest.main()
