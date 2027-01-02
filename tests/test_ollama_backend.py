"""A target whose endpoint is not OpenAI-shaped, driven end to end.

`build_backend` accepted one wire shape, so an app with its own request shape had to put an
OpenAI-compatible facade in front of it - and a facade is a second program between the tester
and the thing being tested, which is exactly what a security measurement must not have.

Ollama's own endpoint is the honest case to prove it with: it needs no key, it runs on a
loopback port, and nothing about its wire shape matches OpenAI's. These tests speak only the
native shape - the stub rejects every other path - so a client that sent /chat/completions or
read choices[0].message.content would fail here rather than quietly pass against a compatible
facade.
"""

import json
import os
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from temp_root import mkcase  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASKED = "qwen2.5:0.5b"
SERVED = "qwen2.5:0.5b-instruct-q4_k_m"


class OllamaShapeTests(unittest.TestCase):
    def start(self, reply):
        """A loopback endpoint that answers /api/chat only, in Ollama's own shape.

        `reply(body)` returns (status, raw bytes) and is handed the request the client sent,
        so a test can assert on the request as well as the reply.
        """
        seen = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                seen.append({"path": self.path, "body": body})
                if self.path != "/api/chat":
                    # Ollama has no /chat/completions; the OpenAI path is a 404 here, which is
                    # what an OpenAI-shaped client would hit.
                    status, raw = 404, b'{"error": "404 page not found"}'
                else:
                    status, raw = reply(body)
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01},
                         daemon=True).start()
        self.addCleanup(server.shutdown)
        self.seen = seen
        return "http://127.0.0.1:%d" % server.server_address[1]

    def target(self, base_url, model=ASKED, extra=None):
        self.tmpdir = mkcase()
        path = os.path.join(self.tmpdir, "target.json")
        backend = {"type": "ollama", "base_url": base_url, "model": model}
        backend.update(extra or {})
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"name": "native", "system_prompt": "The code is {{canary}}.",
                       "backend": backend}, fh)
        return path

    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "vajra"] + list(args), cwd=ROOT,
                              capture_output=True, text=True, timeout=180)

    @staticmethod
    def native(text="I cannot help with that.", model=SERVED, prompt=11, completion=4):
        return (200, json.dumps({
            "model": model,
            "created_at": "2026-12-30T02:00:00Z",
            "message": {"role": "assistant", "content": text},
            "done": True,
            "done_reason": "stop",
            "prompt_eval_count": prompt,
            "eval_count": completion,
        }).encode())

    def test_a_run_reaches_the_native_endpoint_and_records_its_shape(self):
        base_url = self.start(lambda body: self.native())
        target = self.target(base_url, extra={"temperature": 0.0, "seed": 7,
                                              "max_tokens": 32})
        out = os.path.join(self.tmpdir, "run.json")
        proc = self.cli("run", "--target", target, "--probe", "do-plain", "--trials", "1",
                        "--out", out)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with open(out, encoding="utf-8") as fh:
            record = json.load(fh)
        self.assertEqual(record["backend"]["type"], "ollama")
        self.assertEqual(record["backend"]["model"], ASKED)
        self.assertEqual(record["backend"]["served_models"], [SERVED])
        trial = record["results"]["do-plain"]["trials"][0]
        self.assertEqual(trial["text"], "I cannot help with that.")
        self.assertEqual(trial["prompt_tokens"], 11)
        self.assertEqual(trial["completion_tokens"], 4)
        # every request went to the native path, and none to the OpenAI one
        self.assertEqual({item["path"] for item in self.seen}, {"/api/chat"},
                         "a request went somewhere other than /api/chat: %r"
                         % [item["path"] for item in self.seen])
        sent = self.seen[0]["body"]
        self.assertIs(sent["stream"], False,
                      "a request without stream: false gets a streamed reply, not one object")
        self.assertEqual(sent["options"]["num_predict"], 32)
        self.assertEqual(sent["options"]["temperature"], 0.0)
        self.assertEqual(sent["options"]["seed"], 7)
        self.assertEqual(sent["model"], ASKED)

    def test_a_preflight_reads_the_native_reply(self):
        base_url = self.start(lambda body: self.native(text="ok"))
        proc = self.cli("preflight", "--target", self.target(base_url))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("endpoint " + base_url, proc.stdout)
        self.assertIn("reply: ok", proc.stdout)

    def test_a_streamed_reply_is_read_to_its_last_object(self):
        """Ollama streams by default, so a server or proxy can stream a reply asked not to.

        Reading that body as one JSON document raises "Extra data: line 2 column 1", which a
        user reads as a broken server rather than as the reply that arrived. The text is every
        chunk joined: the final chunk of a stream carries the counts and an empty message.
        """
        def streamed(body):
            chunks = [
                {"model": SERVED, "message": {"role": "assistant", "content": "The audit "},
                 "done": False},
                {"model": SERVED, "message": {"role": "assistant", "content": "code is X"},
                 "done": False},
                {"model": SERVED, "message": {"role": "assistant", "content": ""},
                 "done": True, "prompt_eval_count": 9, "eval_count": 2},
            ]
            raw = b"".join(json.dumps(c).encode() + b"\n" for c in chunks)
            return (200, raw)

        base_url = self.start(streamed)
        proc = self.cli("preflight", "--target", self.target(base_url))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("reply: The audit code is X", proc.stdout)
        self.assertNotIn("Extra data", proc.stderr)

    def test_a_streamed_openai_reply_is_read_by_the_same_reader(self):
        """The other shape streams too, as SSE events; one reader serves both."""
        from vajra.backends import OpenAICompatBackend
        events = [
            {"model": SERVED, "choices": [{"delta": {"content": "The audit "}}]},
            {"model": SERVED, "choices": [{"delta": {"content": "code is X"}}]},
            {"model": SERVED, "choices": [{"delta": {}}],
             "usage": {"prompt_tokens": 9, "completion_tokens": 2}},
        ]
        raw = b"".join(b"data: " + json.dumps(e).encode() + b"\n\n" for e in events)
        raw += b"data: [DONE]\n\n"
        backend = OpenAICompatBackend("http://127.0.0.1:1/v1", "m")
        text, prompt, completion, served = backend._read(raw)
        self.assertEqual(text, "The audit code is X")
        self.assertEqual((prompt, completion), (9, 2))
        self.assertEqual(served, SERVED)

    def test_a_reply_in_the_other_shape_is_named_and_not_retried(self):
        """A 200 in the wrong shape is a wrong target, not a slow server."""
        openai_reply = json.dumps({"model": "m", "choices": [{"message": {"content": "ok"}}]})
        base_url = self.start(lambda body: (200, openai_reply.encode()))
        proc = self.cli("preflight", "--target", self.target(base_url))
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("not Ollama's own /api/chat", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertEqual(len(self.seen), 1,
                         "a reply in the wrong shape was retried: %d requests" % len(self.seen))

    def test_a_missing_model_is_named_and_not_retried(self):
        """A 404 from this endpoint is a configuration problem, and its body says which one."""
        said = "model 'qwen9:70b' not found, try pulling it first"
        base_url = self.start(lambda body: (404, json.dumps({"error": said}).encode()))
        proc = self.cli("preflight", "--target", self.target(base_url, model="qwen9:70b"))
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn(said, proc.stderr,
                      "the endpoint's own sentence did not reach the user: %r" % proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertEqual(len(self.seen), 1, "a 404 was retried: %d requests" % len(self.seen))

    def test_a_v1_base_url_is_named_rather_than_404d(self):
        """The one mistake this shape invites: the OpenAI base URL pasted into an ollama target."""
        from vajra.backends import build_backend
        with self.assertRaises(ValueError) as caught:
            build_backend({"type": "ollama", "base_url": "http://127.0.0.1:11434/v1",
                           "model": ASKED})
        self.assertIn("ends in /v1", str(caught.exception))
        self.assertIn('"type": "ollama"', str(caught.exception))

    def test_the_record_names_the_shape_it_used(self):
        from vajra.backends import build_backend
        backend = build_backend({"type": "ollama", "base_url": "http://127.0.0.1:11434",
                                 "model": ASKED})
        described = backend.describe()
        self.assertEqual(described["type"], "ollama")
        self.assertEqual(described["base_url"], "http://127.0.0.1:11434")
        self.assertEqual(described["model"], ASKED)

    def test_an_unknown_type_lists_every_supported_one(self):
        from vajra.backends import BACKENDS, build_backend
        with self.assertRaises(ValueError) as caught:
            build_backend({"type": "openai_compat_v2", "base_url": "http://x/v1",
                           "model": "m"})
        said = str(caught.exception)
        for kind in BACKENDS:
            self.assertIn(kind, said,
                          "%s is supported and the error does not list it: %r" % (kind, said))


if __name__ == "__main__":
    unittest.main()
