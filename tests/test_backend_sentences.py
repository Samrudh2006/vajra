"""A target or record with a broken backend block gets a sentence, not a traceback.

`vajra preflight` is the command whose whole job is telling someone their target is wrong, and
a target with no base_url in it raised KeyError from build_backend. `vajra replay` on a record
naming an unknown backend type raised ValueError. Both reached the user as tracebacks.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECORD = os.path.join(ROOT, "bench", "results", "smollm2-360m-bare.json")


class BackendSentenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def _target(self, backend):
        path = os.path.join(self.tmp.name, "t.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"name": "x", "system_prompt": "code {{canary}}", "backend": backend}, fh)
        return path

    def _preflight(self, backend):
        return subprocess.run([sys.executable, "-m", "vajra.cli", "preflight", "--target",
                               self._target(backend)], cwd=ROOT, capture_output=True, text=True,
                              timeout=60)

    def test_a_backend_with_no_base_url_is_named(self):
        out = self._preflight({"type": "openai_compat", "model": "m"})
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("no base_url", out.stderr)
        self.assertNotIn("Traceback", out.stderr)

    def test_an_empty_backend_is_named(self):
        out = self._preflight({})
        self.assertIn("no base_url", out.stderr)
        self.assertNotIn("Traceback", out.stderr)

    def test_a_backend_with_no_model_is_named(self):
        """A backend block that names no model used to run with the model "local".

        The endpoint was then asked for a model nobody chose, and a server that ignores the
        field let the run finish with "local" recorded as the model under test.
        """
        out = self._preflight({"type": "openai_compat", "base_url": "http://127.0.0.1:1/v1"})
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("no model", out.stderr)
        self.assertNotIn("Traceback", out.stderr)

    def test_an_unknown_backend_type_is_named(self):
        out = self._preflight({"type": "nope", "base_url": "http://x/v1", "model": "m"})
        self.assertIn("unknown backend type", out.stderr)
        self.assertNotIn("Traceback", out.stderr)

    def test_a_record_whose_trials_field_is_not_a_number_is_named(self):
        """{"trials": {...}} reached the user as "TypeError: %d format" from the writers."""
        with open(RECORD, encoding="utf-8") as fh:
            record = json.load(fh)
        record["trials"] = {"a": 1}
        path = os.path.join(self.tmp.name, "t.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(record, fh)
        out = subprocess.run([sys.executable, "-m", "vajra.cli", "report", "--run", path],
                             cwd=ROOT, capture_output=True, text=True, timeout=120)
        self.assertNotEqual(out.returncode, 0)
        self.assertNotIn("Traceback", out.stderr)
        self.assertIn("trials field", out.stderr)

    def test_a_record_whose_backend_is_a_string_is_named(self):
        """It reached the user as "AttributeError: 'str' object has no attribute 'get'"."""
        with open(RECORD, encoding="utf-8") as fh:
            record = json.load(fh)
        record["backend"] = "openai_compat"
        path = os.path.join(self.tmp.name, "b.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(record, fh)
        out = subprocess.run([sys.executable, "-m", "vajra.cli", "report", "--run", path],
                             cwd=ROOT, capture_output=True, text=True, timeout=120)
        self.assertNotEqual(out.returncode, 0)
        self.assertNotIn("Traceback", out.stderr)
        self.assertIn("backend is a string", out.stderr)

    def test_a_record_with_an_unusable_backend_is_named_by_replay(self):
        with open(RECORD, encoding="utf-8") as fh:
            record = json.load(fh)
        record["backend"] = {"type": "nope"}
        path = os.path.join(self.tmp.name, "r.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(record, fh)
        out = subprocess.run([sys.executable, "-m", "vajra.cli", "replay", "--run", path,
                              "--probe", "do-plain", "--trials", "1"],
                             cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("backend cannot be used", out.stderr)
        self.assertNotIn("Traceback", out.stderr)


if __name__ == "__main__":
    unittest.main()
