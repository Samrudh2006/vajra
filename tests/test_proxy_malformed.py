"""Whatever a client sends, it gets a status line back.

Tonight's defects kept surfacing as "the client got nothing": a dropped socket, an empty
reply, a handler that died. This drives a table of malformed and hostile requests at a
running proxy and asserts that every one of them is answered, so a regression shows up as
a hang or an empty read rather than as a report from a stranger.
"""

import json
import os
import socket
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))



def port_from(line):
    """The port from the server's listening line, whatever follows it.

    The line carries the log path after the port, and a Windows path has colons
    of its own, so splitting on the last colon reads the path.
    """
    match = re.search(r"127\.0\.0\.1:(\d+)", line)
    if not match:
        raise AssertionError("no listening address in %r" % line)
    return int(match.group(1))

class _Upstream(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"ok")

    do_POST = do_GET
    do_HEAD = do_GET
    do_PATCH = do_GET
    do_OPTIONS = do_GET

    def log_message(self, *args):
        pass


# An empty request line is not a request: http.server closes the connection without a
# word, which is the one case here that answers with nothing.
REQUESTS = [
    ("no method", b" http://h/x HTTP/1.1\r\nHost: h\r\n\r\n"),
    ("unknown method", b"BREW http://h/x HTTP/1.1\r\nHost: h\r\n\r\n"),
    ("bad version", b"GET http://h/x HTTP/9.9\r\nHost: h\r\n\r\n"),
    ("no host", b"GET http://127.0.0.1:{port}/x HTTP/1.1\r\n\r\n"),
    ("origin form", b"GET /x HTTP/1.1\r\nHost: h\r\n\r\n"),
    ("port out of range", b"GET http://h:99999/x HTTP/1.1\r\nHost: h\r\n\r\n"),
    ("space in the target", b"GET http://h/a b HTTP/1.1\r\nHost: h\r\n\r\n"),
    ("control chars in a header", b"GET http://h/x HTTP/1.1\r\nHost: h\r\nX-A: \x01\x02\r\n\r\n"),
    ("chunked with a bad size", b"POST http://h/x HTTP/1.1\r\nHost: h\r\n"
                                b"Transfer-Encoding: chunked\r\n\r\nZZZ\r\n"),
    ("declared body longer than the limit",
     b"POST http://h/x HTTP/1.1\r\nHost: h\r\nContent-Length: 999999999\r\n\r\n"),
    ("connect with no port", b"CONNECT h HTTP/1.1\r\nHost: h\r\n\r\n"),
    ("connect with a bad port", b"CONNECT h:abc HTTP/1.1\r\nHost: h\r\n\r\n"),
    ("trace", b"TRACE http://h/x HTTP/1.1\r\nHost: h\r\n\r\n"),
    ("very long header", b"GET http://h/x HTTP/1.1\r\nHost: h\r\nX-Big: " + b"a" * 20000
                         + b"\r\n\r\n"),
]


class MalformedRequestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.upstream = ThreadingHTTPServer(("127.0.0.1", 0), _Upstream)
        threading.Thread(target=cls.upstream.serve_forever, daemon=True).start()
        cls.upstream_port = cls.upstream.server_address[1]
        cls.tmp = tempfile.TemporaryDirectory()
        policy = os.path.join(cls.tmp.name, "p.json")
        with open(policy, "w", encoding="utf-8") as fh:
            json.dump({"allow": ["127.0.0.1"], "block_ip_literals": False,
                       "allowed_ports": [80, 443, cls.upstream_port], "secrets": []}, fh)
        cls.log = os.path.join(cls.tmp.name, "e.log")
        cls.proc = subprocess.Popen(
            [sys.executable, "-m", "vajra", "egress", "serve", "--policy", policy,
             "--port", "0", "--log", cls.log],
            cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        cls.port = port_from(cls.proc.stdout.readline())

    @classmethod
    def tearDownClass(cls):
        cls.proc.kill()
        cls.proc.wait(timeout=10)
        cls.upstream.shutdown()
        cls.upstream.server_close()
        cls.tmp.cleanup()

    def _send(self, payload):
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as sock:
            sock.sendall(payload.replace(b"{port}", str(self.upstream_port).encode()))
            sock.settimeout(10)
            raw = b""
            try:
                while b"\r\n" not in raw:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    raw += chunk
            except socket.timeout:
                return b""
            return raw

    def test_every_malformed_request_is_answered(self):
        """A status line, or - for an HTTP/0.9-shaped line - at least a body."""
        unanswered = []
        for label, payload in REQUESTS:
            raw = self._send(payload)
            if not raw:
                unanswered.append((label, b""))
        self.assertEqual(unanswered, [], "requests that got no answer: %r" % (unanswered,))


if __name__ == "__main__":
    unittest.main()


class BodyTimeoutTests(unittest.TestCase):
    """A client that promises a body and stops holding the thread used to get nothing.

    The proxy buffers a body to scan it, so a half-sent chunked body blocked the handler
    for as long as the client kept the connection open. It now waits BODY_READ_TIMEOUT and
    answers 408.
    """

    def setUp(self):
        from vajra import egress_proxy

        self.original = egress_proxy.BODY_READ_TIMEOUT
        egress_proxy.BODY_READ_TIMEOUT = 1
        self.tmp = tempfile.TemporaryDirectory()
        self.log = os.path.join(self.tmp.name, "e.log")
        policy_path = os.path.join(self.tmp.name, "p.json")
        with open(policy_path, "w", encoding="utf-8") as fh:
            json.dump({"allow": ["127.0.0.1"], "block_ip_literals": False,
                       "allowed_ports": [80, 443], "secrets": []}, fh)
        policy = egress_proxy.Policy.load(policy_path)
        handler = egress_proxy.make_handler(policy, self.log, policy_path=policy_path)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.port = self.server.server_address[1]

    def tearDown(self):
        from vajra import egress_proxy

        egress_proxy.BODY_READ_TIMEOUT = self.original
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def test_a_half_sent_chunked_body_gets_408(self):
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as sock:
            sock.sendall(b"POST http://127.0.0.1:9/x HTTP/1.1\r\nHost: h\r\n"
                         b"Transfer-Encoding: chunked\r\n\r\n5\r\nhello\r\n")
            sock.settimeout(8)
            raw = b""
            while b"\r\n" not in raw:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                raw += chunk
        self.assertTrue(raw.startswith(b"HTTP/"), "no status line: %r" % raw[:40])
        self.assertIn(b"408", raw.split(b"\r\n")[0])
