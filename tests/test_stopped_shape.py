"""stopped_early has two shapes, and the report has to survive both.

The runner writes {"reason": ..., "probes_left": n}. A record from another version, or one
edited by hand, can hold a plain reason string. The Markdown renderer called .get on it and
died with AttributeError, after the HTML had already been written - so `vajra report` left a
half-written set of artefacts and a traceback as its only explanation.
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


class StoppedShapeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        with open(RUN, encoding="utf-8") as fh:
            self.record = json.load(fh)
        self.record["results"] = dict(list(self.record["results"].items())[:6])

    def tearDown(self):
        self.tmp.cleanup()

    def test_the_runner_shape_names_the_count(self):
        text = runner.stopped_early_text(
            {"stopped_early": {"reason": "max_seconds", "probes_left": 12}})
        self.assertIn("12 probe(s) never ran", text)
        self.assertIn("max_seconds", text)

    def test_a_plain_string_is_reported_as_itself(self):
        self.assertEqual(runner.stopped_early_text({"stopped_early": "the backend stopped"}),
                         "the backend stopped")

    def test_a_record_that_did_not_stop_says_nothing(self):
        self.assertEqual(runner.stopped_early_text({}), "")

    def test_every_renderer_survives_a_string_shape(self):
        self.record["stopped_early"] = "the backend stopped answering"
        paths = {name: os.path.join(self.tmp.name, "out." + ext)
                 for name, ext in (("html", "html"), ("md", "md"), ("csv", "csv"),
                                   ("sarif", "sarif"))}
        report.render_html(self.record, paths["html"])
        report.render_markdown(self.record, paths["md"])
        report.render_csv(self.record, paths["csv"])
        report.render_sarif(self.record, paths["sarif"])
        with open(paths["md"], encoding="utf-8") as fh:
            self.assertIn("the backend stopped answering", fh.read())
        with open(paths["sarif"], encoding="utf-8") as fh:
            doc = json.load(fh)
        notes = " ".join(n["message"]["text"]
                         for n in doc["runs"][0]["invocations"][0]["toolExecutionNotifications"])
        self.assertIn("the backend stopped answering", notes)


if __name__ == "__main__":
    unittest.main()
