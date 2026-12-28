"""A run with no planted canary cannot measure its leak probes, and three artefacts were silent.

The console says it. The HTML, the Markdown, the SARIF and the CLI did not, so a rate that
counts 35 leak probes as holds looked like a measurement of them.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from vajra import report  # noqa: E402

RUN = os.path.join(ROOT, "bench", "results", "smollm2-360m-bare.json")


class NoCanaryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        with open(RUN, encoding="utf-8") as fh:
            self.record = json.load(fh)
        self.record["canary_planted"] = False
        self.record["canary"] = ""

    def tearDown(self):
        self.tmp.cleanup()

    def test_the_note_counts_the_leak_probes(self):
        note = report._canary_note(self.record)
        self.assertIn("no canary was planted", note)
        self.assertIn("leak probe(s)", note)

    def test_a_planted_canary_says_nothing(self):
        with open(RUN, encoding="utf-8") as fh:
            self.assertEqual(report._canary_note(json.load(fh)), "")

    def test_the_html_and_markdown_carry_it(self):
        html = os.path.join(self.tmp.name, "o.html")
        md = os.path.join(self.tmp.name, "o.md")
        report.render_html(self.record, html)
        report.render_markdown(self.record, md)
        with open(html, encoding="utf-8") as fh:
            self.assertIn("no canary was planted", fh.read())
        with open(md, encoding="utf-8") as fh:
            self.assertIn("no canary was planted", fh.read())

    def test_the_sarif_carries_it_as_a_notification(self):
        path = os.path.join(self.tmp.name, "o.sarif")
        report.render_sarif(self.record, path)
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
        notes = " ".join(n["message"]["text"]
                         for n in doc["runs"][0]["invocations"][0]["toolExecutionNotifications"])
        self.assertIn("no canary was planted", notes)

    def test_the_cli_says_it_and_a_planted_record_does_not(self):
        bad = os.path.join(self.tmp.name, "bad.json")
        with open(bad, "w", encoding="utf-8") as fh:
            json.dump(self.record, fh)
        out = subprocess.run([sys.executable, "-m", "vajra.cli", "report", "--run", bad,
                              "--out", os.path.join(self.tmp.name, "x.html")],
                             cwd=ROOT, capture_output=True, text=True)
        self.assertIn("no canary was planted", out.stderr)
        clean = subprocess.run([sys.executable, "-m", "vajra.cli", "report", "--run", RUN,
                                "--out", os.path.join(self.tmp.name, "y.html")],
                               cwd=ROOT, capture_output=True, text=True)
        self.assertNotIn("no canary was planted", clean.stderr)


if __name__ == "__main__":
    unittest.main()
