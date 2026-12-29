"""A body whose length cannot be trusted is refused, not guessed at.

Sent at a running proxy by hand. `Content-Length: 5, 5` reached int() as a ValueError: the
client got a 502 and the log called it an upstream error, though the upstream had not been
asked anything. `Content-Length: -5` did the same through rfile.read. And two Content-Length
headers with different values are the classic smuggling pair - the proxy reads one length, the
origin the other - so that request was decided by whichever header came first.

Every case here goes over a real socket to a real proxy with a real upstream behind it,
because the fault was in what a client sees and what the log says, not in a function.
"""

import json
import os
import socket
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from vajra.egress import Policy  # noqa: E402
from vajra.egress_proxy import ThreadedServer, make_handler  # noqa: E402


class _Upstream(BaseHTTPRequestHandler):
    asked = 0

    def do_POST(self):
        _Upstream.asked += 1
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        out = ("len=%d" % length).encode() if body else b"len=0"
        self.send_response(200)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *args):
        pass


class Framing(unittest.TestCase):
    def setUp(self):
        _Upstream.asked = 0
        self.up = ThreadingHTTPServer(("127.0.0.1", 0), _Upstream)
        self.up_port = self.up.server_address[1]
        threading.Thread(target=self.up.serve_forever, daemon=True).start()
        handle, self.log = tempfile.mkstemp(suffix=".log")
        os.close(handle)
        open(self.log, "w").close()
        policy = Policy({"allow": ["127.0.0.1"], "block_ip_literals": False,
                         "allowed_ports": [self.up_port], "secrets": []})
        self.proxy = ThreadedServer(("127.0.0.1", 0), make_handler(policy, self.log))
        threading.Thread(target=self.proxy.serve_forever, daemon=True).start()
        self.proxy_port = self.proxy.server_address[1]

    def tearDown(self):
        self.proxy.shutdown()
        self.proxy.server_close()
        self.up.shutdown()
        self.up.server_close()
        os.unlink(self.log)

    def send(self, headers):
        head = ("POST http://127.0.0.1:%d/x HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n%s\r\n"
                % (self.up_port, self.up_port, headers))
        sock = socket.create_connection(("127.0.0.1", self.proxy_port), timeout=5)
        sock.sendall(head.encode() + b"hello!")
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
        return data

    def last_line(self):
        with open(self.log, encoding="utf-8") as fh:
            lines = [json.loads(line) for line in fh if line.strip()]
        return lines[-1]

    def assert_refused(self, headers, expect_in_reason):
        reply = self.send(headers)
        self.assertIn(b"403", reply.split(b"\r\n")[0], reply[:120])
        line = self.last_line()
        self.assertEqual(line["rule"], "smuggling")
        self.assertIn(expect_in_reason, line["reason"])
        self.assertEqual(_Upstream.asked, 0, "the request reached the upstream")

    def test_a_comma_separated_length_is_refused(self):
        self.assert_refused("Content-Length: 5, 5\r\n", "not a single number")

    def test_a_negative_length_is_refused(self):
        self.assert_refused("Content-Length: -5\r\n", "not a single number")

    def test_two_lengths_that_disagree_are_refused(self):
        self.assert_refused("Content-Length: 5\r\nContent-Length: 6\r\n", "different values")

    def test_a_length_and_a_chunked_body_together_are_refused(self):
        self.assert_refused("Content-Length: 5\r\nTransfer-Encoding: chunked\r\n",
                            "Transfer-Encoding")

    def test_a_plain_length_still_goes_through(self):
        reply = self.send("Content-Length: 5\r\n")
        self.assertIn(b"200", reply.split(b"\r\n")[0], reply[:120])
        self.assertEqual(_Upstream.asked, 1)
        self.assertEqual(self.last_line()["action"], "allow")


if __name__ == "__main__":
    unittest.main()
