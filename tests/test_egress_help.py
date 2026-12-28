"""`vajra egress --help` named its flags and said nothing about any of them.

A firewall's own commands are read by whoever has to run it, and the help is where they
learn that serve re-reads its policy, that port 0 picks a free one, and that the log has a
default.
"""

import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class EgressHelpTests(unittest.TestCase):
    def setUp(self):
        self.help = subprocess.run([sys.executable, "-m", "vajra.cli", "egress", "--help"],
                                   cwd=ROOT, capture_output=True, text=True, timeout=60).stdout
        self.text = " ".join(self.help.split())

    def test_the_policy_flag_says_serve_reloads_it(self):
        self.assertIn("re-reads it when the file changes", self.text)

    def test_the_port_flag_says_zero_picks_a_free_one(self):
        self.assertIn("0 picks a free one", self.text)

    def test_the_log_flag_names_its_default(self):
        self.assertIn("./egress.log", self.text)

    def test_every_egress_flag_has_help(self):
        for flag in ("--policy", "--url", "--method", "--header", "--body", "--port",
                     "--log", "--write"):
            self.assertIn(flag, self.help)


if __name__ == "__main__":
    unittest.main()
