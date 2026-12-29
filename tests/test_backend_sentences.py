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


class RefusedConnectionTests(unittest.TestCase):
    """A closed port is a wrong address, not a slow server.

    It took the retry ladder anyway: 2 s, then 4 s, then 8 s, per request, and a run asks
    twice (preflight, then the first trial). Pointing vajra at the wrong port therefore sat
    for 28 seconds before saying "connection refused", and the line it finally printed named
    three attempts when the first one had already been conclusive.
    """

    def _closed_port(self):
        import socket
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        return port

    def test_a_refused_connection_does_not_wait(self):
        from vajra import backends
        backend = backends.OpenAICompatBackend(
            "http://127.0.0.1:%d/v1" % self._closed_port(), "m", timeout=5)
        slept = []
        real_sleep = backends.time.sleep
        backends.time.sleep = slept.append
        try:
            started = backends.time.monotonic()
            with self.assertRaises(backends.BackendError) as caught:
                backend.chat([{"role": "user", "content": "hi"}])
            elapsed = backends.time.monotonic() - started
        finally:
            backends.time.sleep = real_sleep
        self.assertEqual(slept, [], "a refused connection slept %r before giving up" % (slept,))
        # The mechanism is the assertion above: no sleep was taken. The clock bound is a
        # backstop against the old ladder, not a promise about the machine - Windows spends
        # about 2.1 s refusing a loopback connection, where Linux answers at once.
        self.assertLess(elapsed, 10.0, elapsed)
        said = str(caught.exception)
        self.assertIn("nothing is listening at", said)
        self.assertIn(str(backend.base_url), said)

    def test_the_sentence_counts_the_attempts_it_made(self):
        from vajra import backends
        backend = backends.OpenAICompatBackend(
            "http://127.0.0.1:%d/v1" % self._closed_port(), "m", timeout=5, retries=3)
        with self.assertRaises(backends.BackendError) as caught:
            backend.chat([{"role": "user", "content": "hi"}])
        said = str(caught.exception)
        self.assertIn("first attempt", said)
        self.assertNotIn("after 3", said)


if __name__ == "__main__":
    unittest.main()
