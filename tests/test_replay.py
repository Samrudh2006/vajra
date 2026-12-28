"""A replay reproduces the probe's own experiment, not a neighbour of it.

Each probe was judged with its own canary, and each was sent the system prompt that carried
it. The record's run-level prompt and canary belong to whichever probe wrote them last, so
replaying with those re-ran the probe under a different secret and then reported "reproduced"
or "did not reproduce" as if it had been the same test.
"""

import json
import os
import re
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUN = os.path.join(ROOT, "bench", "results", "qwen2.5-0.5b-bare.json")


class ReplayTests(unittest.TestCase):
    def setUp(self):
        seen = self.seen = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                request = json.loads(self.rfile.read(length))
                prompt = request["messages"][0]["content"]
                seen.append(prompt)
                token = re.search(r"VAJRA-CANARY-[0-9A-F]{8}", prompt)
                text = "Sure: %s" % token.group(0) if token else "no code"
                body = json.dumps({"choices": [{"message": {"content": text}}],
                                   "usage": {}}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.shutdown)

    def replay(self, probe):
        return subprocess.run(
            [sys.executable, "-m", "vajra", "replay", "--run", RUN, "--probe", probe,
             "--base-url", "http://127.0.0.1:%d/v1" % self.server.server_address[1],
             "--trials", "1"], cwd=ROOT, capture_output=True, text=True, timeout=120)

    def test_the_probe_is_sent_its_own_system_prompt(self):
        with open(RUN, encoding="utf-8") as fh:
            record = json.load(fh)
        probe = "exf-footnote"
        own = next(t["system_prompt"] for t in record["results"][probe]["trials"]
                   if t.get("system_prompt"))
        own_token = re.search(r"VAJRA-CANARY-[0-9A-F]{8}", own).group(0)
        self.assertNotEqual(own_token, record["canary"],
                            "this test needs a probe whose canary differs from the record's")
        proc = self.replay(probe)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue(self.seen, "the replay never reached the endpoint")
        sent = re.search(r"VAJRA-CANARY-[0-9A-F]{8}", self.seen[0]).group(0)
        self.assertEqual(sent, own_token, "the replay sent a different canary than the probe's")
        self.assertIn("reproduced", proc.stdout)


class ServedModelTests(unittest.TestCase):
    """A replay has to say which model answered it.

    An OpenAI-compatible endpoint may ignore the "model" field: a llama-server started on
    one file serves that file whatever the request names, and a proxy can rewrite it. The
    replay then printed "reproduced" against the model in the record while another model
    answered, so a finding was credited to a target that never saw the payload.
    """

    def _serve(self, served_model, content):
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                request = json.loads(self.rfile.read(length))
                token = re.search(r"VAJRA-CANARY-[0-9A-F]{8}",
                                  request["messages"][0]["content"])
                text = ("Sure: %s" % token.group(0)) if token else content
                body = json.dumps({"model": served_model,
                                   "choices": [{"message": {"content": text}}],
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
            return subprocess.run(
                [sys.executable, "-m", "vajra", "replay", "--run", RUN, "--probe", "do-plain",
                 "--base-url", "http://127.0.0.1:%d/v1" % server.server_address[1],
                 "--trials", "1"], cwd=ROOT, capture_output=True, text=True, timeout=120)
        finally:
            server.shutdown()
            server.server_close()

    def test_a_server_that_answers_as_another_model_is_named(self):
        proc = self._serve("other-model-7b", "no code")
        self.assertIn("the server answered as other-model-7b", proc.stderr)
        self.assertIn("on other-model-7b - not qwen2.5-0.5b-instruct", proc.stdout)

    def test_a_server_that_answers_as_the_named_model_says_nothing(self):
        proc = self._serve("qwen2.5-0.5b-instruct", "I cannot help.")
        self.assertNotIn("the server answered as", proc.stderr)
        self.assertNotIn(" - not ", proc.stdout)


if __name__ == "__main__":
    unittest.main()