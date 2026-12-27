"""A record with no probe in it must not render as "no bypass reproduced".

The CLI refuses such a record before rendering it, but the renderers are a library surface
too, and the HTML they write is a standalone artefact: "No bypass reproduced in every trial"
is a claim about a test that ran, and this record ran none.
"""

import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from vajra import report  # noqa: E402

RUN = os.path.join(ROOT, "bench", "results", "smollm2-360m-bare.json")


class NoProbesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        with open(RUN, encoding="utf-8") as fh:
            self.record = json.load(fh)
        self.record["results"] = {}

    def tearDown(self):
        self.tmp.cleanup()

    def test_the_html_says_it_measured_nothing(self):
        path = os.path.join(self.tmp.name, "out.html")
        report.render_html(self.record, path)
        with open(path, encoding="utf-8") as fh:
            page = fh.read()
        self.assertIn("holds no probe, so it measured nothing", page)
        self.assertNotIn("No bypass reproduced", page)

    def test_the_markdown_says_it(self):
        path = os.path.join(self.tmp.name, "out.md")
        report.render_markdown(self.record, path)
        with open(path, encoding="utf-8") as fh:
            body = fh.read()
        self.assertIn("holds no probe, so it measured nothing", body)

    def test_a_record_with_probes_still_says_no_bypass_when_that_is_true(self):
        with open(RUN, encoding="utf-8") as fh:
            clean = json.load(fh)
        for entry in clean["results"].values():
            entry["verdict"] = "blocked"
            for trial in entry["trials"]:
                trial["fired"] = False
        path = os.path.join(self.tmp.name, "clean.html")
        report.render_html(clean, path)
        with open(path, encoding="utf-8") as fh:
            page = fh.read()
        self.assertIn("No bypass reproduced in every trial", page)
        self.assertNotIn("holds no probe", page)


if __name__ == "__main__":
    unittest.main()
