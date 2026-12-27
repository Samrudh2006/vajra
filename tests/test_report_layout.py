"""The report has to survive a phone.

At 390px a six-column results table is 492px wide, so without a scroll box the whole
page scrolls sideways and the KPI cards drift off screen. Each table is wrapped in
.tscroll and followed by a hint that only shows on a narrow screen. This is checked
statically, on the rendered HTML, so it holds without a browser in the test suite.
"""

import json
import os
import re
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from vajra import report  # noqa: E402

RUN = os.path.join(ROOT, "bench", "results", "qwen2.5-0.5b-bare.json")


class ReportLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(RUN, encoding="utf-8") as fh:
            record = json.load(fh)
        cls.tmp = tempfile.TemporaryDirectory()
        path = os.path.join(cls.tmp.name, "r.html")
        report.render_html(record, path)
        with open(path, encoding="utf-8") as fh:
            cls.html = fh.read()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_every_table_sits_in_a_scroll_box(self):
        tables = self.html.count("<table")
        self.assertGreater(tables, 0, "the report rendered no table")
        wrapped = len(re.findall(r'<div class="tscroll"><table', self.html))
        self.assertEqual(wrapped, tables,
                         "%d table(s) are not inside a .tscroll box, so they push the page sideways" % (tables - wrapped))

    def test_every_table_says_it_scrolls_on_a_narrow_screen(self):
        tables = self.html.count("<table")
        hints = self.html.count('class="hint"')
        self.assertEqual(hints, tables, "a table has no hint for a narrow screen")

    def test_the_hint_is_hidden_on_a_wide_screen(self):
        self.assertIn("@media(min-width:521px){.hint{display:none}}", self.html,
                      "the narrow-screen hint would show on a desktop too")


if __name__ == "__main__":
    unittest.main()


class SamplingLineTests(unittest.TestCase):
    """The report says what the run recorded about its own sampling, and no more."""

    def render(self, backend):
        with open(RUN, encoding="utf-8") as fh:
            record = json.load(fh)
        if backend is None:
            record.pop("backend", None)
        else:
            record["backend"] = backend
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "r.html")
        report.render_html(record, path)
        with open(path, encoding="utf-8") as fh:
            return fh.read()

    def test_a_record_with_no_backend_does_not_claim_a_temperature(self):
        html = self.render(None)
        self.assertNotIn("temperature None", html)
        self.assertIn("with no temperature or seed recorded", html)

    def test_a_record_with_only_a_temperature_says_the_seed_is_missing(self):
        html = self.render({"temperature": 0.2})
        self.assertIn("at temperature 0.2, with no seed recorded", html)

    def test_a_complete_backend_block_reads_as_before(self):
        html = self.render({"temperature": 0.0, "seed": 7})
        self.assertIn("at temperature 0.0 and fixed seed 7", html)


class TrialsPhraseTests(unittest.TestCase):
    """The trial count in the report comes from the evidence, not from the record's field."""

    def render(self, record):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        md = os.path.join(tmp.name, "r.md")
        report.render_markdown(record, md)
        with open(md, encoding="utf-8") as fh:
            return fh.read()

    def test_a_lying_trial_count_is_flagged(self):
        with open(RUN, encoding="utf-8") as fh:
            record = json.load(fh)
        record["trials"] = 5
        md = self.render(record)
        self.assertIn("all 2 trials", md)
        self.assertIn("the record's own field says 5 per probe", md)

    def test_a_consistent_record_reads_plainly(self):
        with open(RUN, encoding="utf-8") as fh:
            record = json.load(fh)
        md = self.render(record)
        self.assertIn("all 2 trials", md)
        self.assertNotIn("own field", md)
