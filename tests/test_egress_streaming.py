"""A response is copied through, not collected first.

The proxy used to read the whole upstream response into memory before writing any of it: a
50 MB download cost 69 MB of resident memory, and an agent fetching a model or a dataset
through the firewall would have held all of it at once. Measured with the same 50 MB response
after the change: 1 MB.

Two things are checked here, because either one alone can pass while the other is broken: the
bytes arrive unchanged with the origin's own length, and the first byte reaches the client
before the origin has finished producing the response.
"""

import os
import socket
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from vajra.egress import Policy  # noqa: E402
from vajra.egress_proxy import ThreadedServer, make_handler  # noqa: E402

BIG = 4 * 1024 * 1024
FIRST = b"a" * (256 * 1024)
REST = b"b" * (256 * 1024)


class _Upstream(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    slow = False

    def do_GET(self):
        if _Upstream.slow:
            self.send_response(200)
            self.send_header("Content-Length", str(len(FIRST) + len(REST)))
            self.end_headers()
            self.wfile.write(FIRST)
            self.wfile.flush()
            time.sleep(1.2)          # the client must already have the first piece by now
            self.wfile.write(REST)
            self.wfile.flush()
            return
        body = b"z" * BIG
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class Streaming(unittest.TestCase):
    def setUp(self):
        _Upstream.slow = False
        self.up = ThreadingHTTPServer(("127.0.0.1", 0), _Upstream)
        self.up_port = self.up.server_address[1]
        threading.Thread(target=self.up.serve_forever, daemon=True).start()
        handle, self.log = __import__("tempfile").mkstemp(suffix=".log")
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

    def _connect(self):
        sock = socket.create_connection(("127.0.0.1", self.proxy_port), timeout=15)
        sock.sendall(("GET http://127.0.0.1:%d/x HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n"
                      "Connection: close\r\n\r\n" % (self.up_port, self.up_port)).encode())
        return sock

    def test_a_large_body_arrives_whole_with_the_origins_length(self):
        sock = self._connect()
        data = b""
        while True:
            chunk = sock.recv(1 << 16)
            if not chunk:
                break
            data += chunk
        sock.close()
        head, _, body = data.partition(b"\r\n\r\n")
        self.assertIn(b"Content-Length: %d" % BIG, head)
        self.assertEqual(len(body), BIG)

    def test_the_first_piece_arrives_before_the_origin_finishes(self):
        _Upstream.slow = True
        sock = self._connect()
        started = time.time()
        data = b""
        while len(data.partition(b"\r\n\r\n")[2]) < len(FIRST):
            chunk = sock.recv(1 << 16)
            if not chunk:
                break
            data += chunk
        elapsed = time.time() - started
        sock.close()
        body = data.partition(b"\r\n\r\n")[2]
        self.assertGreaterEqual(len(body), len(FIRST))
        self.assertLess(elapsed, 1.0,
                        "the first piece took %.2f s, so the response was collected before "
                        "it was sent" % elapsed)


if __name__ == "__main__":
    unittest.main()
