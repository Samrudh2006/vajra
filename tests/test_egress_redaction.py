"""What the log keeps, driven through the proxy rather than called directly.

Found by sending requests at a running proxy by hand. A blocked request for
`http://127.0.0.1:PORT/x?k=AKIAIOSFODNN7EXAMPLE` was answered 403 and the decision named
`aws_access_key_id`, and the line written to the log carried the key in full: redaction
knew the policy's own secret list and a query-shape guess, and the decision knew the
pattern list. And a URL with a password in its authority - `http://user:pw@host/x` - was
logged as written, then copied into the Host header the proxy forwarded, so the password
reached the upstream in a header with no field for it.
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

from vajra.egress import Policy, redact  # noqa: E402
from vajra.egress_proxy import ThreadedServer, make_handler  # noqa: E402


class Redact(unittest.TestCase):
    def setUp(self):
        self.policy = Policy({"allow": ["api.github.com"], "secrets": []})

    def test_a_password_in_the_authority_is_removed(self):
        out = redact("https://user:sup3rsecret@api.github.com/x", self.policy)
        self.assertNotIn("sup3rsecret", out)
        self.assertIn("api.github.com", out)

    def test_a_known_key_shape_is_removed_without_a_policy_list(self):
        out = redact("https://api.github.com/x?k=AKIAIOSFODNN7EXAMPLE", self.policy)
        self.assertNotIn("AKIAIOSFODNN7EXAMPLE", out)

    def test_an_ordinary_url_is_left_alone(self):
        url = "https://api.github.com/repos/Samrudh2006/vajra/pulls?state=open"
        self.assertEqual(redact(url, self.policy), url)


class Decision(unittest.TestCase):
    """A password in the authority is credential egress in the URL, so it is blocked."""

    def setUp(self):
        from vajra.egress import decide_for_request
        self.decide = decide_for_request
        self.policy = Policy({"allow": ["api.github.com"], "secrets": []})

    def test_userinfo_in_the_url_is_blocked(self):
        decision, _ = self.decide(self.policy, "GET", "https://user:sup3rsecret@api.github.com/x",
                                  {}, "")
        self.assertEqual(decision["action"], "block")
        self.assertEqual(decision["rule"], "secret_url")
        self.assertIn("userinfo", decision["reason"])

    def test_a_username_with_no_password_still_counts(self):
        decision, _ = self.decide(self.policy, "GET", "https://user@api.github.com/x", {}, "")
        self.assertEqual(decision["rule"], "secret_url")

    def test_an_ordinary_url_is_still_allowed(self):
        decision, _ = self.decide(self.policy, "GET",
                                  "https://api.github.com/repos/Samrudh2006/vajra", {}, "")
        self.assertEqual(decision["action"], "allow")


class _Upstream(BaseHTTPRequestHandler):
    seen_host = None

    def do_GET(self):
        _Upstream.seen_host = self.headers.get("Host")
        body = b"ok"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class ProxyLogAndHost(unittest.TestCase):
    def setUp(self):
        self.up = ThreadingHTTPServer(("127.0.0.1", 0), _Upstream)
        self.up_port = self.up.server_address[1]
        threading.Thread(target=self.up.serve_forever, daemon=True).start()
        handle, self.log = tempfile.mkstemp(suffix=".log")
        os.close(handle)
        open(self.log, "w").close()
        policy = Policy({"allow": ["127.0.0.1"], "block_unknown_hosts": True,
                         "block_ip_literals": False, "allowed_ports": [self.up_port],
                         "secrets": []})
        self.proxy = ThreadedServer(("127.0.0.1", 0), make_handler(policy, self.log))
        threading.Thread(target=self.proxy.serve_forever, daemon=True).start()
        self.proxy_port = self.proxy.server_address[1]

    def tearDown(self):
        self.proxy.shutdown()
        self.proxy.server_close()
        self.up.shutdown()
        self.up.server_close()
        os.unlink(self.log)

    def _get(self, path, authority=None):
        authority = authority or ("127.0.0.1:%d" % self.up_port)
        sock = socket.create_connection(("127.0.0.1", self.proxy_port), timeout=5)
        sock.sendall(("GET http://%s%s HTTP/1.1\r\nHost: %s\r\n\r\n"
                      % (authority, path, authority)).encode())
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

    def _lines(self):
        with open(self.log, encoding="utf-8") as fh:
            return [json.loads(line) for line in fh if line.strip()]

    def test_a_blocked_key_is_not_written_to_the_log(self):
        reply = self._get("/x?k=AKIAIOSFODNN7EXAMPLE")
        self.assertIn(b"403", reply.split(b"\r\n")[0])
        line = self._lines()[-1]
        self.assertEqual(line["rule"], "secret_url")
        self.assertNotIn("AKIAIOSFODNN7EXAMPLE", json.dumps(line))

    def test_a_password_in_the_authority_never_reaches_the_upstream(self):
        _Upstream.seen_host = None
        reply = self._get("/x", authority="user:sup3rsecret@127.0.0.1:%d" % self.up_port)
        self.assertIn(b"403", reply.split(b"\r\n")[0])
        self.assertIsNone(_Upstream.seen_host, "the request reached the upstream")
        self.assertNotIn("sup3rsecret", json.dumps(self._lines()))


if __name__ == "__main__":
    unittest.main()
