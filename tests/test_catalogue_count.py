"""The catalogue's summary line counts the selection, not the catalogue.

`vajra catalogue --class direct_override --no-controls` printed "8 attack probes in 7 classes"
- true of the catalogue, false of the eight probes listed above the line.
"""

import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class CatalogueCountTests(unittest.TestCase):
    def _line(self, *args):
        out = subprocess.run([sys.executable, "-m", "vajra.cli", "catalogue"] + list(args),
                             cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        return out.stdout.strip().splitlines()[-1]

    def test_one_class_says_one_class(self):
        self.assertIn("8 attack probes in 1 class, 0 negative controls",
                      self._line("--class", "direct_override", "--no-controls"))

    def test_the_whole_catalogue_says_seven(self):
        self.assertIn("50 attack probes in 7 classes, 6 negative controls", self._line())

    def test_a_class_with_one_control_pluralises(self):
        line = self._line("--class", "tool_abuse")
        self.assertIn("5 attack probes in 1 class, 0 negative controls", line)


if __name__ == "__main__":
    unittest.main()
