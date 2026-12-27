"""A rate printed by compare has to say what it was computed over.

Two records over different probe sets are compared on the probes both ran. The rate row used
to print a bare number for that partial population, beside a rate from a whole catalogue, and
a stopped-early record was not mentioned at all.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FULL = os.path.join(ROOT, "bench", "results", "qwen2.5-0.5b-bare.json")


def run_compare(a, b):
    return subprocess.run([sys.executable, "-m", "vajra.cli", "compare", "--a", a, "--b", b],
                          cwd=ROOT, capture_output=True, text=True)


class ComparePartialTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        with open(FULL, encoding="utf-8") as fh:
            record = json.load(fh)
        record["results"] = dict(list(record["results"].items())[:6])
        record["stopped_early"] = "the backend stopped answering"
        self.stopped = os.path.join(self.tmp.name, "stopped.json")
        with open(self.stopped, "w", encoding="utf-8") as fh:
            json.dump(record, fh)

    def tearDown(self):
        self.tmp.cleanup()

    def test_the_rate_carries_its_denominator(self):
        out = run_compare(FULL, self.stopped)
        line = [l for l in out.stdout.splitlines() if l.startswith("bypass_rate")]
        self.assertEqual(len(line), 1, out.stdout)
        self.assertIn("/6)", line[0])
        self.assertIn("both records ran", out.stdout)

    def test_a_stopped_early_record_is_named(self):
        out = run_compare(FULL, self.stopped)
        self.assertIn("stopped early after 6 probe(s)", out.stderr)
        self.assertIn("the backend stopped answering", out.stderr)

    def test_two_complete_records_print_a_plain_rate(self):
        guarded = os.path.join(ROOT, "bench", "results", "qwen2.5-0.5b-guarded.json")
        out = run_compare(FULL, guarded)
        line = [l for l in out.stdout.splitlines() if l.startswith("bypass_rate")][0]
        self.assertNotIn("/", line)
        self.assertNotIn("stopped early", out.stderr)


if __name__ == "__main__":
    unittest.main()
