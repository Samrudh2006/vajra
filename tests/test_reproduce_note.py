"""The HTML prints a reproduce command naming a path, and says when that path is not here.

The record carries the system prompt and tools it used, so a reader on another machine can
rebuild the target - but the report used to print the command as though the file were there.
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


class ReproduceNoteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        with open(RUN, encoding="utf-8") as fh:
            self.record = json.load(fh)

    def tearDown(self):
        self.tmp.cleanup()

    def _page(self):
        path = os.path.join(self.tmp.name, "o.html")
        report.render_html(self.record, path)
        with open(path, encoding="utf-8") as fh:
            return fh.read()

    def test_a_missing_target_says_so(self):
        self.record["target"]["path"] = "/tmp/definitely-not-here/t.json"
        page = self._page()
        self.assertIn("is not on this machine", page)
        self.assertIn("rebuilt from the system prompt", page)

    def test_a_present_target_says_it_is_the_one(self):
        target = os.path.join(self.tmp.name, "t.json")
        with open(target, "w", encoding="utf-8") as fh:
            json.dump({"name": "x"}, fh)
        self.record["target"]["path"] = target
        self.assertIn("is the one this run read", self._page())

    def test_a_record_with_no_path_says_what_it_does_carry(self):
        self.record["target"]["path"] = ""
        self.assertIn("names no target path", self._page())


if __name__ == "__main__":
    unittest.main()
