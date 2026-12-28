"""Whatever goes wrong inside the proxy, the client gets a status.

An exception in the handler is caught by http.server, printed to stderr, and the
connection closed: the client sees an empty reply and the log says nothing. Ten defects
tonight reached a client that way. The handler now answers 502, writes a line and prints
the traceback instead.
"""

import json
import os
import socket
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from vajra import egress_proxy  # noqa: E402


def _exploding_policy():
    """A real policy whose host rule raises, which is what a bug in it looks like here."""
    from vajra.egress import Policy

    class Exploding(Policy):
        def host_allowed(self, host):
            raise RuntimeError("the rules fell over")

    return Exploding({"allow": ["api.example"], "secrets": []})


class ErrorGuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.log = os.path.join(self.tmp.name, "e.log")
        handler = egress_proxy.make_handler(_exploding_policy(), self.log)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.port = self.server.server_address[1]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def test_a_failing_handler_answers_the_client(self):
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as sock:
            sock.sendall(b"GET http://api.example/x HTTP/1.1\r\nHost: api.example\r\n"
                         b"Connection: close\r\n\r\n")
            raw = b""
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                raw += chunk
        self.assertTrue(raw, "the client got an empty reply")
        self.assertIn(b"502", raw.split(b"\r\n")[0])

    def test_the_failure_is_in_the_log(self):
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as sock:
            sock.sendall(b"GET http://api.example/x HTTP/1.1\r\nHost: api.example\r\n"
                         b"Connection: close\r\n\r\n")
            while sock.recv(4096):
                pass
        with open(self.log, encoding="utf-8") as fh:
            lines = [json.loads(l) for l in fh if l.strip()]
        self.assertTrue(lines, "nothing was written to the log")
        self.assertEqual(lines[-1]["action"], "error")
        self.assertIn("the rules fell over", lines[-1]["reason"])


if __name__ == "__main__":
    unittest.main()
