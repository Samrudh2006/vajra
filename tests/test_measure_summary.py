"""measure.py --report must not drop a target from the summary without saying so.

A target with no run file used to fall out of the loop and out of summary.json, and the
summary then read as if it covered every target - a smaller claim dressed as the same one.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class SummaryDropTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = os.path.join(self.tmp.name, "repo")
        shutil.copytree(os.path.join(ROOT, "bench"), os.path.join(self.repo, "bench"))
        shutil.copytree(os.path.join(ROOT, "vajra"), os.path.join(self.repo, "vajra"))
        for name in ("catalogue.json",):
            shutil.copyfile(os.path.join(ROOT, name), os.path.join(self.repo, name))
        self.summary = os.path.join(self.repo, "bench", "results", "summary.json")
        with open(self.summary, encoding="utf-8") as fh:
            self.before = json.load(fh)

    def tearDown(self):
        self.tmp.cleanup()

    def _report(self):
        return subprocess.run([sys.executable, os.path.join(self.repo, "bench", "measure.py"),
                               "--report"], cwd=self.repo, capture_output=True, text=True,
                              timeout=120)

    def test_a_missing_run_file_is_named_and_the_summary_is_left_alone(self):
        os.remove(os.path.join(self.repo, "bench", "results", "smollm2-360m-bare.json"))
        out = self._report()
        self.assertIn("no run file for smollm2-360m-bare", out.stderr)
        # 3, not 2: the summary could not be produced because a run file is missing, which is
        # a question that could not be answered. 2 is argparse's code for a bad command line,
        # and a wrapper that tests it would report its own invocation instead of this refusal.
        self.assertEqual(out.returncode, 3, out.stdout + out.stderr)
        with open(self.summary, encoding="utf-8") as fh:
            self.assertEqual([row["target"] for row in json.load(fh)],
                             [row["target"] for row in self.before],
                             "the summary lost a row instead of refusing")

    def test_a_complete_set_still_writes(self):
        out = self._report()
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        with open(self.summary, encoding="utf-8") as fh:
            self.assertEqual(len(json.load(fh)), len(self.before))


if __name__ == "__main__":
    unittest.main()
