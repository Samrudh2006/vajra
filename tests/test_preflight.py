"""preflight says whether the endpoint answers, and an empty answer is not an answer.

A 200 with an empty message used to print "reply:" and exit 0, which told a stranger the
endpoint was ready when a run against it would have produced nothing.
"""

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _serve(content):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            self.rfile.read(length)
            body = json.dumps({"choices": [{"message": {"content": content}}],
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
    return server


class PreflightTests(unittest.TestCase):
    def preflight(self, content):
        server = _serve(content)
        self.addCleanup(server.shutdown)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        target = os.path.join(tmp.name, "t.json")
        with open(target, "w", encoding="utf-8") as fh:
            json.dump({"name": "fake", "system_prompt": "x",
                       "backend": {"type": "openai_compat", "model": "m",
                                   "base_url": "http://127.0.0.1:%d/v1"
                                               % server.server_address[1]}}, fh)
        return subprocess.run([sys.executable, "-m", "vajra", "preflight",
                               "--target", target], cwd=ROOT, capture_output=True,
                              text=True, timeout=60)

    def test_an_empty_answer_is_a_failure(self):
        proc = self.preflight("")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("empty message", proc.stderr)
        self.assertNotIn("reply:", proc.stdout)

    def test_a_real_answer_passes(self):
        proc = self.preflight("ok")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("reply: ok", proc.stdout)


if __name__ == "__main__":
    unittest.main()
