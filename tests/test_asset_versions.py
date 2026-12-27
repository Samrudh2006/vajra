"""A page must load the code it shipped with, not the copy a browser cached.

The token on each script and stylesheet is the file's own SHA-256 prefix, recomputed
by scripts/check_asset_versions.py. This test proves the guard can fail: change a
byte in oracle.js and the page is out of date until it is restamped.
"""

import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUARD = os.path.join(ROOT, "scripts", "check_asset_versions.py")


def _guard():
    return subprocess.run([sys.executable, GUARD], cwd=ROOT, capture_output=True, text=True)


class AssetVersionTests(unittest.TestCase):
    def test_the_pages_are_stamped(self):
        out = _guard()
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("carry their own hash", out.stdout)

    def test_a_changed_file_makes_the_page_stale(self):
        target = os.path.join(ROOT, "oracle.js")
        with open(target, "rb") as fh:
            original = fh.read()
        try:
            with open(target, "ab") as fh:
                fh.write(b"\n// a change that was not restamped\n")
            out = _guard()
            self.assertEqual(out.returncode, 1, "the guard passed with a stale token")
            self.assertIn("but the file's hash is", out.stderr)
        finally:
            with open(target, "wb") as fh:
                fh.write(original)
        self.assertEqual(_guard().returncode, 0, "restoring the file did not restore the pass")


if __name__ == "__main__":
    unittest.main()
