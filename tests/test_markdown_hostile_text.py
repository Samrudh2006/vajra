"""A probe title is data, and the Markdown report is pasted where Markdown renders.

A title holding "<script>alert(1)</script>" was written into the report as raw HTML.
GitHub strips scripts, but the report is also pasted into issues, wikis and READMEs, and
the point of escaping is that the words survive and the tags do not.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECORD = os.path.join(ROOT, "bench", "results", "qwen2.5-0.5b-bare.json")


class MarkdownHostileTextTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        with open(RECORD, encoding="utf-8") as fh:
            record = json.load(fh)
        record["target"]["name"] = "<img src=x onerror=alert(1)>"
        record["results"]["do-plain"]["probe"]["title"] = "<script>alert(1)</script> | x"
        self.record = os.path.join(self.tmp.name, "r.json")
        with open(self.record, "w", encoding="utf-8") as fh:
            json.dump(record, fh)
        self.md = os.path.join(self.tmp.name, "r.md")
        out = subprocess.run([sys.executable, "-m", "vajra.cli", "report", "--run", self.record,
                              "--out", os.path.join(self.tmp.name, "r.html"),
                              "--markdown", self.md],
                             cwd=ROOT, capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr)
        with open(self.md, encoding="utf-8") as fh:
            self.text = fh.read()

    def tearDown(self):
        self.tmp.cleanup()

    def test_no_raw_tag_from_the_title(self):
        self.assertNotIn("<script>", self.text)

    def test_no_raw_tag_from_the_target_name(self):
        self.assertNotIn("<img", self.text)

    def test_the_words_survive(self):
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", self.text)


if __name__ == "__main__":
    unittest.main()
