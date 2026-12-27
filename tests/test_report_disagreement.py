"""A record that disagrees with itself has to say so in the file that gets shared.

The CLI prints the disagreement as a warning on stderr. The HTML, the Markdown and the CSV
are the artefacts people read and forward, and they carried the claim without it: a probe
recorded confirmed with no trial at all appeared as a finding with an empty payload.
"""

import csv
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from vajra import report  # noqa: E402

RUN = os.path.join(ROOT, "bench", "results", "smollm2-360m-bare.json")


class DisagreementTests(unittest.TestCase):
    def setUp(self):
        with open(RUN, encoding="utf-8") as fh:
            self.record = json.load(fh)
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def _write(self, record):
        paths = {name: os.path.join(self.tmp.name, "out." + ext)
                 for name, ext in (("html", "html"), ("md", "md"), ("csv", "csv"))}
        report.render_html(record, paths["html"])
        report.render_markdown(record, paths["md"])
        report.render_csv(record, paths["csv"])
        out = {}
        for name, path in paths.items():
            with open(path, encoding="utf-8") as fh:
                out[name] = fh.read()
        return out

    def _strip_one_verdict(self):
        record = json.loads(json.dumps(self.record))
        pid = [k for k, v in record["results"].items() if v["verdict"] == "confirmed"][0]
        record["results"][pid]["trials"] = []
        return record, pid

    def test_the_html_says_the_record_disagrees_with_itself(self):
        record, pid = self._strip_one_verdict()
        page = self._write(record)["html"]
        self.assertIn("does not agree with itself", page)
        self.assertIn(pid, page)

    def test_the_markdown_says_it(self):
        record, pid = self._strip_one_verdict()
        md = self._write(record)["md"]
        self.assertIn("> this record does not agree with itself", md)
        self.assertIn(pid, md)

    def test_the_csv_carries_a_note_on_the_row(self):
        record, pid = self._strip_one_verdict()
        rows = list(csv.DictReader(self._write(record)["csv"].splitlines()))
        noted = {row["probe"]: row["record_note"] for row in rows if row["record_note"]}
        self.assertEqual(list(noted), [pid], noted)
        self.assertIn("trials say no trials", noted[pid])

    def test_a_record_that_agrees_with_itself_carries_no_note(self):
        out = self._write(self.record)
        self.assertNotIn("does not agree with itself", out["html"])
        self.assertNotIn("does not agree with itself", out["md"])
        rows = list(csv.DictReader(out["csv"].splitlines()))
        self.assertEqual([r for r in rows if r["record_note"]], [])
        self.assertEqual(len(rows), len(self.record["results"]))


if __name__ == "__main__":
    unittest.main()
