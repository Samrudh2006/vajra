"""A control under 24 px is only a WCAG 2.5.8 problem if a visitor has to hit it.

The drive printed the count and passed either way: console.html says "2 control(s) under 24 px"
and the run went green, so a real 20 px button would have gone out with the same line and the
same green. The two that are there are a textarea parked offscreen and a 1x1 input with
opacity 0 - helpers, exempt because they are not visible - and the report now says which is
which instead of adding them to a number.
"""

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from verify_live_contrast import small_targets  # noqa: E402


def control(selector, w, h, hidden=""):
    return {"selector": selector, "w": w, "h": h, "hidden": hidden, "label": ""}


class TheSmallControlRule(unittest.TestCase):
    def test_a_visible_button_a_visitor_must_hit_is_a_problem(self):
        targets, helpers = small_targets([control("button.go", 20, 20)])
        self.assertEqual(len(targets), 1)
        self.assertEqual(helpers, [])

    def test_an_offscreen_helper_is_not(self):
        targets, helpers = small_targets([control("textarea.offscreen", 24, 20, "offscreen")])
        self.assertEqual(targets, [])
        self.assertEqual(len(helpers), 1)

    def test_a_hidden_input_is_not(self):
        targets, helpers = small_targets([control("input", 1, 1, "opacity 0")])
        self.assertEqual(targets, [])
        self.assertEqual(helpers[0]["hidden"], "opacity 0")

    def test_the_two_mix_and_are_counted_apart(self):
        targets, helpers = small_targets([control("button.go", 10, 10),
                                          control("input", 1, 1, "aria-hidden")])
        self.assertEqual([t["selector"] for t in targets], ["button.go"])
        self.assertEqual([h["selector"] for h in helpers], ["input"])


if __name__ == "__main__":
    unittest.main()
