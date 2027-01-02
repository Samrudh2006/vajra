"""One method rule, reached by the CLI, the proxy and the page.

The proxy refused TRACE in its own handler while the decision function - which the CLI runs, and
which the page runs in the tab - allowed it. A visitor checking a TRACE with the CLI was told
"allow" for a method the proxy would never forward, and the page would have said the same.

The refusal lives in `evaluate_request` now, so all three reach it. This holds the three of them
to one answer, which is the thing that was wrong.
"""

import os
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from vajra.egress import Policy, decide_for_request  # noqa: E402
from vajra.egress_proxy import ThreadedServer, make_handler  # noqa: E402
from tests.http_harness import serve_in_background  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from temp_root import mkcase  # noqa: E402


class Decision(unittest.TestCase):
    def setUp(self):
        self.policy = Policy({"allow": ["api.github.com"], "secrets": []})

    def decide(self, method):
        decision, _ = decide_for_request(self.policy, method, "https://api.github.com/x", {}, "")
        return decision

    def test_trace_is_refused_by_the_decision_function(self):
        decision = self.decide("TRACE")
        self.assertEqual(decision["action"], "block")
        self.assertEqual(decision["rule"], "method")
        self.assertIn("echoes the request back", decision["reason"])

    def test_trace_is_refused_whatever_the_case(self):
        self.assertEqual(self.decide("trace")["rule"], "method")

    def test_the_methods_the_proxy_forwards_are_allowed(self):
        for method in ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"):
            self.assertEqual(self.decide(method)["action"], "allow", method)


class _Upstream(BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"ok"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class Agree(unittest.TestCase):
    def setUp(self):
        self.up = ThreadingHTTPServer(("127.0.0.1", 0), _Upstream)
        self.up_port = self.up.server_address[1]
        serve_in_background(self.up)
        handle, self.log = tempfile.mkstemp(suffix=".log")
        os.close(handle)
        open(self.log, "w").close()
        self.proxy = ThreadedServer(("127.0.0.1", 0), make_handler(
            Policy({"allow": ["127.0.0.1"], "block_ip_literals": False,
                    "allowed_ports": [self.up_port], "secrets": []}), self.log))
        serve_in_background(self.proxy)
        self.port = self.proxy.server_address[1]

    def tearDown(self):
        self.proxy.shutdown()
        self.proxy.server_close()
        self.up.shutdown()
        self.up.server_close()
        os.unlink(self.log)

    def test_the_proxy_refuses_trace_with_the_same_rule(self):
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        sock.sendall(("TRACE http://127.0.0.1:%d/x HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n"
                      "Connection: close\r\n\r\n" % (self.up_port, self.up_port)).encode())
        data = b""
        try:
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                data += chunk
        except socket.timeout:
            pass
        sock.close()
        self.assertIn(b"403", data.split(b"\r\n")[0])
        with open(self.log, encoding="utf-8") as fh:
            line = [__import__("json").loads(row) for row in fh if row.strip()][-1]
        self.assertEqual(line["rule"], "method")

    def test_the_cli_refuses_trace_and_exits_one(self):
        policy = os.path.join(mkcase(prefix="vajra-methods-"), "policy.json")
        with open(policy, "w", encoding="utf-8") as fh:
            fh.write('{"allow": ["api.github.com"]}')
        out = subprocess.run([sys.executable, "-m", "vajra", "egress", "check",
                              "--policy", policy, "--url", "https://api.github.com/x",
                              "--method", "TRACE"],
                             cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("rule=method", out.stdout)


if __name__ == "__main__":
    unittest.main()
