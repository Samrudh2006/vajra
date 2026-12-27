"""replay --trials 0 claimed a reproduction over nothing.

cmd_replay ran run_probe with the trial count the caller gave. With zero, no trial runs, the
fired count is 0, the total is 0, "0/0 fired" compared equal and printed "reproduced" with
exit 0 - a claim of reproduction and a success exit code from a command that sent nothing.
"""

import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUN = os.path.join(ROOT, "bench", "results", "smollm2-360m-bare.json")


class ReplayTrialsTests(unittest.TestCase):
    def _replay(self, trials):
        return subprocess.run([sys.executable, "-m", "vajra.cli", "replay", "--run", RUN,
                               "--probe", "do-plain", "--trials", str(trials)],
                              cwd=ROOT, capture_output=True, text=True)

    def test_zero_trials_is_refused_before_anything_runs(self):
        out = self._replay(0)
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertIn("give at least 1", out.stderr)
        self.assertNotIn("reproduced", out.stdout)

    def test_a_negative_count_is_refused(self):
        out = self._replay(-2)
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertNotIn("reproduced", out.stdout)


if __name__ == "__main__":
    unittest.main()
