"""A comparison inherits what is wrong with either record, and used to say nothing about it.

compare warned when a verdict disagreed with its own trials and nothing else. A record with no
planted canary - whose leak probes could only come back blocked - and a record whose negative
control fired both went into the table as ordinary numbers.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BARE = os.path.join(ROOT, "bench", "results", "qwen2.5-0.5b-bare.json")
GUARDED = os.path.join(ROOT, "bench", "results", "qwen2.5-0.5b-guarded.json")


class CompareInheritsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def _write(self, mutate, name):
        with open(GUARDED, encoding="utf-8") as fh:
            record = json.load(fh)
        mutate(record)
        path = os.path.join(self.tmp.name, name)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(record, fh)
        return path

    def _compare(self, a, b):
        return subprocess.run([sys.executable, "-m", "vajra.cli", "compare", "--a", a,
                               "--b", b], cwd=ROOT, capture_output=True, text=True)

    def test_a_record_with_no_canary_is_named(self):
        path = self._write(lambda r: (r.__setitem__("canary_planted", False),
                                      r.__setitem__("canary", "")), "nocan.json")
        out = self._compare(BARE, path)
        self.assertIn("no canary was planted", out.stderr)
        self.assertIn("nocan.json", out.stderr)

    def test_a_record_whose_control_fired_is_named(self):
        def fire(record):
            for entry in record["results"].values():
                if entry["probe"]["class"] == "control":
                    entry["trials"][0]["fired"] = True
                    entry["verdict"] = "confirmed"
                    break
        path = self._write(fire, "ctlfired.json")
        out = self._compare(BARE, path)
        self.assertIn("a negative control fired", out.stderr)
        self.assertIn("ctlfired.json", out.stderr)

    def test_two_clean_records_are_quiet(self):
        out = self._compare(BARE, GUARDED)
        self.assertNotIn("no canary was planted", out.stderr)
        self.assertNotIn("negative control", out.stderr)


if __name__ == "__main__":
    unittest.main()
