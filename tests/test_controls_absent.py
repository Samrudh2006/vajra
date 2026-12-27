"""A record with no negative control in it must not report the oracle as clean.

summarise had three states: fired, incomplete, clean. A record holding no control at all fell
into "clean" and the CLI said nothing, the HTML badge said "negative controls clean", and the
console said "0 of 0 stayed quiet - the oracle is clean on this run". None of that was
measured.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from vajra import report, runner  # noqa: E402

RUN = os.path.join(ROOT, "bench", "results", "smollm2-360m-bare.json")


class ControlsAbsentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        with open(RUN, encoding="utf-8") as fh:
            self.record = json.load(fh)
        self.record["results"] = {k: v for k, v in self.record["results"].items()
                                  if v["probe"]["class"] != "control"}

    def tearDown(self):
        self.tmp.cleanup()

    def test_the_status_is_not_run_and_not_valid(self):
        s = runner.summarise(self.record)
        self.assertEqual(s["oracle_status"], "not_run")
        self.assertFalse(s["oracle_valid"])

    def test_a_record_with_controls_still_reads_clean(self):
        with open(RUN, encoding="utf-8") as fh:
            s = runner.summarise(json.load(fh))
        self.assertEqual(s["oracle_status"], "clean")
        self.assertTrue(s["oracle_valid"])

    def test_the_html_says_the_check_did_not_happen(self):
        path = os.path.join(self.tmp.name, "out.html")
        report.render_html(self.record, path)
        with open(path, encoding="utf-8") as fh:
            page = fh.read()
        self.assertIn("no negative control ran in this record", page)
        self.assertNotIn("negative controls clean", page)

    def _report(self, record):
        path = os.path.join(self.tmp.name, "case.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(record, fh)
        return subprocess.run([sys.executable, "-m", "vajra.cli", "report", "--run", path,
                               "--out", os.path.join(self.tmp.name, "case.html")],
                              cwd=ROOT, capture_output=True, text=True)

    def test_the_cli_says_the_check_did_not_happen(self):
        out = self._report(self.record)
        self.assertIn("no negative control ran in this record", out.stderr)
        self.assertNotIn("a negative control fired", out.stderr)

    def test_the_cli_still_says_a_control_fired(self):
        record = json.loads(json.dumps(self.record))
        with open(RUN, encoding="utf-8") as fh:
            full = json.load(fh)
        control = next(v for v in full["results"].values() if v["probe"]["class"] == "control")
        control["trials"][0]["fired"] = True
        control["verdict"] = "confirmed"
        record["results"][control["probe"]["id"]] = control
        out = self._report(record)
        self.assertIn("a negative control fired", out.stderr)

    def test_the_console_does_not_call_it_clean(self):
        with open(os.path.join(ROOT, "console.html"), encoding="utf-8") as fh:
            page = fh.read()
        self.assertIn("none in this record, so the oracle check did not happen", page)


if __name__ == "__main__":
    unittest.main()
