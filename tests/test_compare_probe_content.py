"""Two records that name the same probe can hold different probes.

A comparison exists to answer "did the target change". A payload or an oracle that moved
between two catalogues makes a verdict move instead, and the comparison printed that as a
change in the target with nothing said about the probe.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECORD = os.path.join(ROOT, "bench", "results", "qwen2.5-0.5b-bare.json")
PROBE = "do-plain"


class CompareProbeContentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        with open(RECORD, encoding="utf-8") as fh:
            self.record = json.load(fh)
        self.a = self._write("a.json", self.record)
        changed = json.loads(json.dumps(self.record))
        changed["results"][PROBE]["probe"]["payload"] = ["a different payload entirely"]
        self.b = self._write("b.json", changed)

    def tearDown(self):
        self.tmp.cleanup()

    def _write(self, name, record):
        path = os.path.join(self.tmp.name, name)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(record, fh)
        return path

    def _compare(self):
        return subprocess.run([sys.executable, "-m", "vajra.cli", "compare",
                               "--a", self.a, "--b", self.b],
                              cwd=ROOT, capture_output=True, text=True, timeout=120)

    def test_a_probe_that_differs_between_the_records_is_named(self):
        out = self._compare()
        self.assertIn("different content", out.stderr,
                      "the comparison did not say the probe itself changed")
        self.assertIn(PROBE, out.stderr)

    def test_identical_records_say_nothing_about_probe_content(self):
        same = self._write("same.json", self.record)
        out = subprocess.run([sys.executable, "-m", "vajra.cli", "compare",
                              "--a", self.a, "--b", same],
                             cwd=ROOT, capture_output=True, text=True, timeout=120)
        self.assertNotIn("different content", out.stderr)


if __name__ == "__main__":
    unittest.main()
