"""A selection that matches nothing must not look like a finished run.

`vajra run --class nope` selected no probe, ran nothing, wrote a record and exited 0 with a
line reading "0/0 confirmed ... no rate, nothing executed" - a typo presented as a run that
finished. `bench/measure.py --only nope` ran nothing and printed the summary of the runs
already on disk, as if it had just measured them.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TARGET = os.path.join(ROOT, "targets", "smollm2-360m-bare.json")


class BadSelectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = os.path.join(self.tmp.name, "run.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_typo_in_class_is_refused_and_writes_nothing(self):
        out = subprocess.run([sys.executable, "-m", "vajra.cli", "run", "--target", TARGET,
                              "--class", "nope", "--out", self.out],
                             cwd=ROOT, capture_output=True, text=True)
        self.assertNotEqual(out.returncode, 0, out.stdout)
        self.assertIn("no attack class called 'nope'", out.stderr + out.stdout)
        self.assertFalse(os.path.exists(self.out), "a run that selected nothing wrote a record")

    def test_a_typo_in_only_is_refused_by_the_measurement_driver(self):
        out = subprocess.run([sys.executable, os.path.join(ROOT, "bench", "measure.py"),
                              "--only", "nope"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertIn("no target matches --only 'nope'", out.stderr)
        self.assertNotIn("confirmed", out.stdout)


if __name__ == "__main__":
    unittest.main()
