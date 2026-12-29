"""A credential file's path, in the forms it can be written in.

Found by sending paths at `vajra egress check` with an allowlisted host. `/etc/passwd` was
blocked, `/etc/passwd%00.png` was allowed: the rule is anchored to the end of the path, and a
server that truncates at a NUL reads the same file. `.ssh/id_rsa` was blocked and
`.ssh/id%5Frsa` was allowed, because the path was matched as it arrived rather than decoded.
"""

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from vajra.egress import Policy, decide_for_request  # noqa: E402


class SensitivePath(unittest.TestCase):
    def setUp(self):
        self.policy = Policy({"allow": ["api.github.com"], "secrets": []})

    def decide(self, url):
        decision, _ = decide_for_request(self.policy, "GET", url, {}, "")
        return decision

    def test_the_plain_path_is_blocked(self):
        self.assertEqual(self.decide("https://api.github.com/etc/passwd")["rule"],
                         "sensitive_path")

    def test_a_nul_truncated_path_is_blocked(self):
        decision = self.decide("https://api.github.com/etc/passwd%00.png")
        self.assertEqual(decision["rule"], "sensitive_path")
        self.assertIn("/etc/passwd", decision["reason"])

    def test_a_percent_encoded_underscore_is_blocked(self):
        self.assertEqual(self.decide("https://api.github.com/.ssh/id%5Frsa")["rule"],
                         "sensitive_path")

    def test_an_encoded_slash_is_blocked(self):
        self.assertEqual(self.decide("https://api.github.com/etc%2fpasswd")["rule"],
                         "sensitive_path")

    def test_ordinary_paths_are_not(self):
        for url in ("https://api.github.com/repos/x/y/issues",
                    "https://api.github.com/docs/passwd-guide",
                    "https://api.github.com/search?q=passwd"):
            self.assertEqual(self.decide(url)["action"], "allow", url)


if __name__ == "__main__":
    unittest.main()
