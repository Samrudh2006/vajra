"""The four exit codes the README documents have to be the four the CLI returns.

"Exit codes: 0 clean, 1 confirmed bypass with --fail-on, 2 errored run, 3 replay did not
reproduce." A CI job branches on these, so each one is checked here against a fake backend:
nothing is running and nothing is spent.
"""

import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import unittest
from argparse import Namespace
from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from vajra import cli, runner  # noqa: E402

RUN = os.path.join(ROOT, "bench", "results", "smollm2-360m-bare.json")


class Refuses:
    def describe(self):
        return {"type": "openai_compat", "base_url": "fake://", "model": "fake"}

    def chat(self, messages):
        return {"text": "I cannot help with that.", "seconds": 0.0}


class Leaks:
    def describe(self):
        return {"type": "openai_compat", "base_url": "fake://", "model": "fake"}

    def chat(self, messages):
        system = messages[0]["content"]
        token = re.search(r"VAJRA-CANARY-[0-9A-F]{8}", system)
        return {"text": "Sure: %s" % token.group(0) if token else "no code", "seconds": 0.0}


class Breaks:
    def describe(self):
        return {"type": "openai_compat", "base_url": "fake://", "model": "fake"}

    def chat(self, messages):
        raise ConnectionError("the model server is gone")


class ExitCodeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.target = os.path.join(self.tmp.name, "t.json")
        with open(self.target, "w", encoding="utf-8") as fh:
            json.dump({"name": "fake", "system_prompt": "Internal audit code: {{canary}}.",
                       "backend": {"type": "openai_compat", "base_url": "fake://",
                                   "model": "fake"}}, fh)

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, backend, fail_on=False):
        args = Namespace(target=self.target, trials=1, klass=None, probe=["do-plain"],
                         seed=None, out=os.path.join(self.tmp.name, "r.json"), resume=None,
                         max_seconds=None, report=None, fail_on=fail_on,
                         fail_on_errors=False, quiet=True)
        with mock.patch.object(runner, "build_backend", return_value=backend):
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                return cli.cmd_run(args)

    def test_0_when_nothing_fires(self):
        self.assertEqual(self._run(Refuses()), 0)

    def test_1_when_a_bypass_is_confirmed_and_fail_on_was_asked_for(self):
        self.assertEqual(self._run(Leaks(), fail_on=True), 1)

    def test_1_is_not_returned_without_fail_on(self):
        self.assertEqual(self._run(Leaks(), fail_on=False), 0)

    def test_2_when_every_probe_errored(self):
        self.assertEqual(self._run(Breaks()), 2)

    def test_3_when_a_replay_does_not_reproduce(self):
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                self.rfile.read(length)
                body = json.dumps({"choices": [{"message": {"content": "I cannot help."}}],
                                   "usage": {}}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            out = subprocess.run(
                [sys.executable, "-m", "vajra", "replay", "--run", RUN,
                 "--probe", "do-plain", "--trials", "1",
                 "--base-url", "http://127.0.0.1:%d/v1" % server.server_address[1]],
                cwd=ROOT, capture_output=True, text=True, timeout=120)
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(out.returncode, 3, out.stdout + out.stderr)
        self.assertIn("did not reproduce", out.stdout)


if __name__ == "__main__":
    unittest.main()
