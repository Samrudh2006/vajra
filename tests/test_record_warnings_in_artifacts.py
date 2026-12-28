"""Every warning the CLI prints has to reach the artefacts people read.

The CLI prints record_warnings to stderr - a finished timestamp before the start, a negative
elapsed time, a verdict that does not follow from its trials, a run with no planted canary.
The HTML, the Markdown and the SARIF carried some of those claims without the warning: the
HTML printed a run's date as fact while the CLI said the dates mean nothing.
"""

import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from vajra import report, runner  # noqa: E402

RUN = os.path.join(ROOT, "bench", "results", "smollm2-360m-bare.json")


class WarningArtifactTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        with open(RUN, encoding="utf-8") as fh:
            self.record = json.load(fh)

    def tearDown(self):
        self.tmp.cleanup()

    def _render(self, record):
        out = {}
        for name, fn, ext in (("html", report.render_html, "html"),
                              ("md", report.render_markdown, "md"),
                              ("sarif", report.render_sarif, "sarif")):
            path = os.path.join(self.tmp.name, "o." + ext)
            fn(record, path)
            with open(path, encoding="utf-8") as fh:
                out[name] = fh.read()
        return out

    def test_the_dates_warning_reaches_all_three(self):
        self.record["started"] = "2099-01-01T00:00:00+0530"
        self.assertTrue(runner.record_warnings(self.record))
        rendered = self._render(self.record)
        for name, body in rendered.items():
            self.assertIn("mean nothing", body, name)

    def test_a_negative_elapsed_time_reaches_all_three(self):
        self.record["elapsed_seconds"] = -5
        rendered = self._render(self.record)
        for name, body in rendered.items():
            self.assertIn("elapsed_seconds is negative", body, name)

    def test_a_sound_record_carries_no_warning(self):
        rendered = self._render(self.record)
        for name, body in rendered.items():
            self.assertNotIn("mean nothing", body, name)
            self.assertNotIn("is negative", body, name)


if __name__ == "__main__":
    unittest.main()
