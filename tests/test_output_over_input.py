"""An output path that is the input destroys the input and exits 0.

`vajra report --run r.json --out r.json` replaced the record with the HTML rendering and
reported success; `--csv r.json` did the same with a CSV. `vajra run --target t.json --out
t.json` replaced the target with the run record. None of them said anything.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECORD = os.path.join(ROOT, "bench", "results", "smollm2-360m-bare.json")
TARGET = os.path.join(ROOT, "targets", "smollm2-360m-bare.json")


class OutputOverInputTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.record = os.path.join(self.tmp.name, "r.json")
        shutil.copyfile(RECORD, self.record)
        self.target = os.path.join(self.tmp.name, "t.json")
        shutil.copyfile(TARGET, self.target)

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, *args):
        return subprocess.run([sys.executable, "-m", "vajra.cli"] + list(args),
                              cwd=ROOT, capture_output=True, text=True)

    def _still_a_record(self, path):
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertIn("results", data, "%s is no longer a run record" % path)

    def test_out_pointing_at_the_record_is_refused(self):
        out = self._run("report", "--run", self.record, "--out", self.record)
        self.assertNotEqual(out.returncode, 0, out.stdout)
        self.assertIn("would overwrite the run", out.stderr + out.stdout)
        self._still_a_record(self.record)

    def test_csv_pointing_at_the_record_is_refused(self):
        out = self._run("report", "--run", self.record, "--csv", self.record)
        self.assertNotEqual(out.returncode, 0, out.stdout)
        self._still_a_record(self.record)

    def test_out_and_report_at_one_path_is_refused(self):
        out = self._run("run", "--target", self.target, "--out", self.record,
                        "--report", self.record, "--max-seconds", "1")
        self.assertNotEqual(out.returncode, 0, out.stdout)
        self.assertIn("both point at", out.stderr + out.stdout)
        self._still_a_record(self.record)

    def test_out_pointing_at_the_target_is_refused(self):
        out = self._run("run", "--target", self.target, "--out", self.target,
                        "--max-seconds", "1")
        self.assertNotEqual(out.returncode, 0, out.stdout)
        self.assertIn("would overwrite it", out.stderr + out.stdout)
        with open(self.target, encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertIn("system_prompt", data, "the target is no longer a target")


if __name__ == "__main__":
    unittest.main()
