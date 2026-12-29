"""Twelve requests at once, and every one of them decided on its own contents.

The proxy keeps per-request state - the split-secret history, the Host-header note - on the
handler. A regression there is invisible to a test that sends one request at a time: an earlier
version kept one history list for the whole server, so one client's request decided another's
verdict. This sends the two kinds together, on purpose, and reads both the replies and the log.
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

SECRET = "SPLITSECRET-0123456789"


class _Upstream(BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"ok"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class Concurrency(unittest.TestCase):
    def setUp(self):
        self.up = ThreadingHTTPServer(("127.0.0.1", 0), _Upstream)
        self.up_port = self.up.server_address[1]
        threading.Thread(target=self.up.serve_forever, daemon=True).start()
        handle, self.log = tempfile.mkstemp(suffix=".log")
        os.close(handle)
        open(self.log, "w").close()
        policy = Policy({"allow": ["127.0.0.1"], "block_ip_literals": False,
                         "allowed_ports": [self.up_port], "secrets": [SECRET]})
        self.proxy = ThreadedServer(("127.0.0.1", 0), make_handler(policy, self.log))
        threading.Thread(target=self.proxy.serve_forever, daemon=True).start()
        self.proxy_port = self.proxy.server_address[1]

    def tearDown(self):
        self.proxy.shutdown()
        self.proxy.server_close()
        self.up.shutdown()
        self.up.server_close()
        os.unlink(self.log)

    def _request(self, carries_secret, results, index):
        if carries_secret:
            # split across two header values: neither value holds the secret on its own, so a
            # history shared between requests would let one of these borrow the other's half
            headers = "X-A: SPLITSECRET-\r\nX-B: 0123456789\r\n"
        else:
            headers = "X-A: hello\r\nX-B: world\r\n"
        # Connection: close, so the reply ends the socket instead of the test waiting out its
        # timeout on a kept-alive connection
        line = ("GET http://127.0.0.1:%d/x HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n"
                "Connection: close\r\n%s\r\n"
                % (self.up_port, self.up_port, headers))
        sock = socket.create_connection(("127.0.0.1", self.proxy_port), timeout=10)
        sock.sendall(line.encode())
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
        results[index] = data.split(b"\r\n")[0].decode("latin1")

    def test_twelve_at_once_each_decided_on_its_own_contents(self):
        results = {}
        threads = []
        for index in range(12):
            carries_secret = index % 2 == 0
            threads.append(threading.Thread(target=self._request,
                                            args=(carries_secret, results, index)))
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=20)
        self.assertEqual(len(results), 12, "a request never came back")

        wrong = {index: reply for index, reply in results.items()
                 if ("403" in reply) != (index % 2 == 0)}
        self.assertEqual(wrong, {}, "a request was decided by another request's contents")

        with open(self.log, encoding="utf-8") as fh:
            lines = [json.loads(line) for line in fh if line.strip()]
        self.assertEqual(len(lines), 12, "the log does not hold one line per request")
        self.assertEqual(sum(1 for line in lines if line["rule"] == "secret_headers"), 6)
        self.assertEqual(sum(1 for line in lines if line["action"] == "allow"), 6)


if __name__ == "__main__":
    unittest.main()
