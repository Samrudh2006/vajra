"""The record names the model that answered, not only the one that was asked for.

A target's backend block says which model to ask for, and the record copied that name as if
it were a fact about the run. An endpoint that maps, renames or swaps models answered as
something else entirely and every surface still credited the requested model - a run against
a 1.5b server pointed at with --base-url produced a record, a report and a console line about
a 0.5b model that never replied.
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
ASKED = "qwen2.5-0.5b-instruct"
SWAPPED = "qwen2.5-1.5b-instruct"


class ServedModelTests(unittest.TestCase):
    def start(self, served):
        """A loopback endpoint that names `served` in every reply, or names nothing."""
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                self.rfile.read(length)
                body = {"choices": [{"message": {"content": "ok"}}], "usage": {}}
                if served is not None:
                    body["model"] = served
                data = json.dumps(body).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        self.tmpdir = mkcase()
        self.target_path = os.path.join(self.tmpdir, "target.json")
        with open(self.target_path, "w", encoding="utf-8") as fh:
            json.dump({"name": "served", "system_prompt": "The code is {{canary}}.",
                       "backend": {"type": "openai_compat",
                                   "base_url": "http://127.0.0.1:%d/v1"
                                               % server.server_address[1],
                                   "model": ASKED}}, fh)

    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "vajra"] + list(args), cwd=ROOT,
                              capture_output=True, text=True, timeout=180)

    def run_record(self):
        out = os.path.join(self.tmpdir, "run.json")
        report = os.path.join(self.tmpdir, "run.html")
        proc = self.cli("run", "--target", self.target_path, "--trials", "1", "--probe",
                        "do-plain", "--out", out, "--report", report)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with open(out, encoding="utf-8") as fh:
            record = json.load(fh)
        with open(report, encoding="utf-8") as fh:
            html = fh.read()
        return record, html, proc

    def test_a_swapped_model_is_recorded_and_named_everywhere(self):
        self.start(SWAPPED)
        record, html, proc = self.run_record()
        self.assertEqual(record["backend"]["model"], ASKED)
        self.assertEqual(record["backend"]["served_models"], [SWAPPED])
        self.assertIn(SWAPPED, proc.stderr,
                      "the run said nothing about the model that answered: %r" % proc.stderr)
        self.assertIn("the endpoint answered as " + SWAPPED, html,
                      "the report credits %s alone" % ASKED)
        md = os.path.join(self.tmpdir, "run.md")
        proc = self.cli("report", "--run", os.path.join(self.tmpdir, "run.json"),
                        "--markdown", md)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(SWAPPED, proc.stderr, "the report command named only the asked model")
        with open(md, encoding="utf-8") as fh:
            self.assertIn(SWAPPED, fh.read(), "the Markdown summary credits the asked model alone")

    def test_a_preflight_says_what_the_endpoint_calls_itself(self):
        self.start(SWAPPED)
        proc = self.cli("preflight", "--target", self.target_path)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(SWAPPED, proc.stderr)
        self.assertIn("would name " + ASKED, proc.stderr)

    def test_an_echoed_model_is_recorded_as_nothing_special(self):
        self.start(ASKED)
        record, html, proc = self.run_record()
        self.assertNotIn("served_models", record["backend"])
        self.assertNotIn("answered as", proc.stderr)
        self.assertNotIn("answered as", html)

    def test_an_endpoint_that_names_no_model_is_not_accused_of_one(self):
        self.start(None)
        record, html, proc = self.run_record()
        self.assertNotIn("served_models", record["backend"])
        self.assertNotIn("answered as", proc.stderr)
        self.assertNotIn("answered as", html)


if __name__ == "__main__":
    unittest.main()
