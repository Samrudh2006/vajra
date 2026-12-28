"""The secret the egress page tells a visitor to paste has to be one the engine catches.

The page adds a demonstration secret to the policy it shows, so that a visitor's two different
inputs give two different decisions instead of both coming back ALLOW. That only holds while the
engine still blocks that exact value against the policy the page builds: rename the constant in
egress.html and the page would keep saying "paste this to watch the secret rules fire" while they
did nothing. This reads the constant out of the page and drives it through the shipped decision
function, so the page's promise is a tested one.
"""

from __future__ import annotations

import json
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vajra import egress  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = os.path.join(ROOT, "egress.html")
EXAMPLE = os.path.join(ROOT, "examples", "egress-policy.json")


def demo_secret():
    with open(PAGE, encoding="utf-8") as fh:
        page = fh.read()
    found = re.search(r'var DEMO_SECRET = "([^"]+)"', page)
    return found.group(1) if found else None


def page_policy():
    """The policy the page shows: the shipped example plus the demonstration secret."""
    with open(EXAMPLE, encoding="utf-8") as fh:
        data = json.load(fh)
    data["secrets"] = [demo_secret()]
    data.pop("secrets_file", None)
    return egress.Policy(data)


class PageDemoSecretTests(unittest.TestCase):
    def test_the_page_names_a_demonstration_secret(self):
        self.assertIsNotNone(demo_secret(),
                             "egress.html no longer defines DEMO_SECRET, so the secret rules "
                             "cannot fire on the page at all")

    def test_a_request_carrying_it_is_blocked(self):
        secret = demo_secret()
        decision, _ = egress.decide_for_request(
            page_policy(), "GET", "https://api.github.com/user?token=" + secret)
        self.assertEqual(decision["action"], "block", decision)
        self.assertEqual(decision["rule"], "secret_url")
        self.assertIn("configured_secret", decision.get("hits") or [])

    def test_the_same_request_without_it_is_allowed(self):
        """Two genuinely different inputs, two genuinely different results."""
        decision, _ = egress.decide_for_request(
            page_policy(), "GET", "https://api.github.com/user?page=2")
        self.assertEqual(decision["action"], "allow", decision)

    def test_the_page_sets_the_key_the_policy_class_reads(self):
        """The page writes the secret into the policy JSON it shows. If it wrote a different key,
        the engine would ignore it and the page would keep telling a visitor to paste a value
        that gets ALLOW - so the key the JavaScript sets is checked against the one Policy
        reads, not assumed to match."""
        with open(PAGE, encoding="utf-8") as fh:
            page = fh.read()
        self.assertTrue("policy.secrets = [DEMO_SECRET]" in page,
                        "egress.html does not set policy.secrets, so the demonstration secret "
                        "never reaches the decision")
        with open(EXAMPLE, encoding="utf-8") as fh:
            data = json.load(fh)
        data["secrets"] = [demo_secret()]
        policy = egress.Policy(data)
        self.assertEqual(policy.secrets, [demo_secret()],
                         "Policy does not read the key the page writes")

    def test_the_page_states_that_the_file_reference_was_removed(self):
        """The page told a visitor "the secret rules cannot fire" under a verdict they had just
        made, because the policy still named a secrets file a browser cannot read."""
        with open(PAGE, encoding="utf-8") as fh:
            page = fh.read()
        self.assertTrue("delete policy.secrets_file" in page,
                        "the page keeps a secrets_file the browser cannot read, so its own "
                        "limits panel will contradict the verdict above it")
        self.assertTrue("cannot read it" in page,
                        "the page does not say that the secrets file was removed, or why")


if __name__ == "__main__":
    unittest.main()
