"""A replay against a dead endpoint has to say so, quickly.

`vajra replay` reads the endpoint out of the stored run. When nothing is listening
there it used to print nothing and wait for the backend's own timeout - three silent
minutes on the committed runs, which reads as a hang and gives a stranger no idea what
to do. The command now names the endpoint it will use before connecting, refuses in a
few seconds when nothing is there, and says how to point it somewhere else.

These tests drive the real CLI as a subprocess, because the failure was in what the
command printed and how long it took, not in a function's return value.
"""

import os
import subprocess
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUN = os.path.join(ROOT, "bench", "results", "qwen2.5-0.5b-bare.json")
DEAD = "http://127.0.0.1:9/v1"   # discard port: nothing listens, connection refused at once


def _cli(*args, timeout=60):
    return subprocess.run([sys.executable, "-m", "vajra"] + list(args), cwd=ROOT,
                          capture_output=True, text=True, timeout=timeout)


class ReplayOfflineTests(unittest.TestCase):
    def test_a_dead_endpoint_is_named_and_refused_quickly(self):
        started = time.time()
        out = _cli("replay", "--run", RUN, "--probe", "do-plain", "--base-url", DEAD)
        elapsed = time.time() - started
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertIn("nothing is listening", out.stderr)
        self.assertIn("127.0.0.1:9", out.stderr,
                      "the message has to name the host and port it could not reach")
        self.assertIn("--base-url", out.stderr,
                      "the message has to say how to point the replay somewhere else")
        self.assertLess(elapsed, 20, "a refused connection must not wait for the model timeout")

    def test_it_says_where_it_is_going_before_it_goes(self):
        out = _cli("replay", "--run", RUN, "--probe", "do-plain", "--base-url", DEAD)
        self.assertIn("replaying do-plain", out.stdout)
        self.assertIn(DEAD, out.stdout)

    def test_an_unknown_probe_lists_what_the_run_has(self):
        out = _cli("replay", "--run", RUN, "--probe", "no-such-probe")
        self.assertEqual(out.returncode, 2)
        self.assertIn("no probe 'no-such-probe'", out.stderr)
        self.assertIn("56 probes", out.stderr)


if __name__ == "__main__":
    unittest.main()


class EndpointDownTests(unittest.TestCase):
    """The two other commands that talk to the endpoint have to answer, not traceback."""

    def _target(self, tmpdir):
        import json
        path = os.path.join(tmpdir, "dead.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({
                "name": "dead",
                "backend": {"type": "openai_compat", "base_url": DEAD,
                            "model": "none", "retries": 1, "timeout": 5},
                "system_prompt": "audit code {{canary}}",
            }, fh)
        return path

    def test_preflight_answers_instead_of_raising(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            target = self._target(tmp)
            out = _cli("preflight", "--target", target)
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertIn("no reply", out.stderr)
        self.assertIn("start that model server", out.stderr)
        self.assertNotIn("Traceback", out.stderr)

    def test_a_run_where_everything_errored_says_so(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            target = self._target(tmp)
            out = _cli("run", "--target", target, "--trials", "1", "--probe", "do-plain",
                       "--out", os.path.join(tmp, "run.json"))
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertIn("every probe errored", out.stderr)
        self.assertIn(DEAD, out.stderr)
        self.assertNotIn("Traceback", out.stderr)


class BadInputTests(unittest.TestCase):
    """A typo in a path is a message, not a traceback."""

    def test_missing_files_say_which_file(self):
        for args in (("run", "--target", "nope.json"),
                     ("report", "--run", "nope.json"),
                     ("replay", "--run", "nope.json", "--probe", "x"),
                     ("preflight", "--target", "nope.json"),
                     ("compare", "--a", RUN, "--b", "nope.json")):
            with self.subTest(command=args[0]):
                out = _cli(*args)
                self.assertNotIn("Traceback", out.stderr, "%s raised instead of explaining" % args[0])
                self.assertIn("nope.json", out.stderr)
                self.assertNotEqual(out.returncode, 0)

    def test_an_unknown_class_lists_the_classes(self):
        out = _cli("catalogue", "--class", "nonsense")
        self.assertNotIn("Traceback", out.stderr)
        self.assertIn("no attack class called 'nonsense'", out.stderr)
        self.assertIn("direct_override", out.stderr)

    def test_invalid_json_says_where(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "bad.json")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("{bad")
            out = _cli("report", "--run", path)
        self.assertNotIn("Traceback", out.stderr)
        self.assertIn("not valid JSON", out.stderr)
