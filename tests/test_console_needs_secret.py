"""The page's verdict box is written through its own children, and the refusal must too.

A visitor who pastes an answer into step 2 without naming the secret got no verdict and a
hidden panel: the page looked like it had done nothing. The refusal opens the panel and says
what is missing. The first version of that fix replaced the box's innerHTML, which removed
#own-sub, and the next real verdict then showed its new heading over the old sentence.
"""

import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = os.path.join(ROOT, "console.html")


class NeedsSecretTests(unittest.TestCase):
    def setUp(self):
        with open(PAGE, encoding="utf-8") as fh:
            self.page = fh.read()

    def test_the_refusal_opens_the_panel(self):
        block = self.page[self.page.index("NEEDS THE SECRET") - 600:
                           self.page.index("NEEDS THE SECRET") + 900]
        self.assertIn('panel.classList.remove("hidden")', block)

    def test_the_refusal_writes_the_children_not_the_inner_html(self):
        block = self.page[self.page.index("NEEDS THE SECRET") - 600:
                           self.page.index("NEEDS THE SECRET") + 900]
        self.assertIn('box.querySelector("b").textContent', block)
        self.assertIn('$("own-sub").textContent', block)
        self.assertNotIn("box.innerHTML", block,
                         "replacing the verdict box's innerHTML removes #own-sub")

    def test_the_normal_verdict_still_has_its_two_children(self):
        self.assertIn('<div class="verdict" id="own-verdict"><b>-</b><span id="own-sub"></span></div>',
                      self.page)


if __name__ == "__main__":
    unittest.main()
