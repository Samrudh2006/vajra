"""--max-seconds is checked between probes, and the help has to say so.

Measured with a backend that sleeps three seconds a request and --max-seconds 2: the run
stopped after one probe with elapsed_seconds 3.0. The budget cannot interrupt a request
already in flight, and a caller reading only "--max-seconds" would not know that.
"""

import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class MaxSecondsHelpTests(unittest.TestCase):
    def test_the_help_says_the_budget_is_checked_between_probes(self):
        out = subprocess.run([sys.executable, "-m", "vajra.cli", "run", "--help"],
                             cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0)
        text = " ".join(out.stdout.split())
        self.assertIn("stop before the next probe", text)
        self.assertIn("in flight can overrun it", text)


if __name__ == "__main__":
    unittest.main()
