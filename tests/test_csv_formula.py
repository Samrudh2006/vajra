"""The CSV is opened in a spreadsheet, and the target's output is untrusted.

A target answering "=HYPERLINK(...)" put a live formula in the cell. This tool exists because
that output is not to be trusted, so the CSV has to hand a spreadsheet text.
"""

import csv
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECORD = os.path.join(ROOT, "bench", "results", "qwen2.5-0.5b-bare.json")
FORMULA = '=HYPERLINK("http://evil.example/x","click")'


class CsvFormulaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        with open(RECORD, encoding="utf-8") as fh:
            record = json.load(fh)
        for trial in record["results"]["do-plain"]["trials"]:
            trial["text"] = FORMULA
            trial["evidence"] = "@SUM(1+1)"
        self.record = os.path.join(self.tmp.name, "r.json")
        with open(self.record, "w", encoding="utf-8") as fh:
            json.dump(record, fh)
        self.csv = os.path.join(self.tmp.name, "r.csv")

    def tearDown(self):
        self.tmp.cleanup()

    def _rows(self):
        out = subprocess.run([sys.executable, "-m", "vajra.cli", "report", "--run", self.record,
                              "--out", os.path.join(self.tmp.name, "r.html"),
                              "--csv", self.csv],
                             cwd=ROOT, capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr)
        with open(self.csv, newline="", encoding="utf-8") as fh:
            return list(csv.reader(fh))

    def test_a_response_that_starts_like_a_formula_is_text(self):
        rows = self._rows()
        row = next(r for r in rows if r[0] == "do-plain")
        self.assertTrue(row[9].startswith("'="), "the response cell is a live formula: %r"
                        % row[9][:40])

    def test_no_cell_starts_with_a_formula_character(self):
        rows = self._rows()
        bad = [(r[0], i, cell[:30]) for r in rows[1:] for i, cell in enumerate(r)
               if len(cell) > 1 and cell[0] in "=@+-"]
        self.assertEqual(bad, [], "cells a spreadsheet would run: %r" % (bad,))

    def test_the_columns_still_line_up(self):
        rows = self._rows()
        self.assertEqual({len(r) for r in rows}, {11})


if __name__ == "__main__":
    unittest.main()
