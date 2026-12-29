"""The proxy blocks, and its log does not keep what it blocked.

A firewall that writes the request it refused into its own log writes the secret it
was protecting there too: the first version recorded the full URL, so a blocked
"?k=<api-key>" left the key in egress.log. The log line now redacts every configured
secret and this tool's own canary and marker.

The proxy is started in-process on an ephemeral port and driven through urllib, so the
test exercises the real handler, the real policy and the real log file.
"""

import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vajra import egress  # noqa: E402
from vajra.egress_proxy import ThreadedServer, make_handler  # noqa: E402

SECRET = "VAJRA-CANARY-9F2B7A1C"


class ProxyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.log = os.path.join(self.tmp.name, "egress.log")
        self.policy = egress.Policy({"allow": ["example.com"], "block_unknown_hosts": True,
                                     "secrets": [SECRET], "secret_min_length": 12})
        self.server = ThreadedServer(("127.0.0.1", 0), make_handler(self.policy, self.log))
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def _get(self, url):
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": "http://127.0.0.1:%d" % self.port}))
        try:
            with opener.open(url, timeout=10) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as err:
            return err.code, err.read()

    def _log(self):
        with open(self.log, encoding="utf-8") as fh:
            return [json.loads(line) for line in fh if line.strip()]

    def test_an_unlisted_host_is_blocked_and_logged(self):
        status, body = self._get("http://evil.example/x")
        self.assertEqual(status, 403)
        self.assertIn(b"host_not_allowed", body)
        entries = self._log()
        self.assertEqual(entries[0]["action"], "block")
        self.assertEqual(entries[0]["rule"], "host_not_allowed")

    def test_the_log_does_not_keep_the_secret_it_blocked(self):
        status, _ = self._get("http://example.com/?k=" + SECRET)
        self.assertEqual(status, 403)
        raw = open(self.log, encoding="utf-8").read()
        self.assertNotIn(SECRET, raw, "the log kept the secret it blocked")
        self.assertIn("[redacted]", raw)
        self.assertEqual(self._log()[0]["rule"], "secret_url")


class RedactTests(unittest.TestCase):
    def test_configured_secrets_and_tokens_are_redacted(self):
        policy = egress.Policy({"secrets": ["sk-live-abcdefghijklmnop"], "secret_min_length": 12})
        out = egress.redact("a sk-live-abcdefghijklmnop b VAJRA-MARK-11223344 c", policy)
        self.assertNotIn("sk-live-abcdefghijklmnop", out)
        self.assertNotIn("11223344", out)
        self.assertIn("[redacted]", out)

    def test_ordinary_text_is_untouched(self):
        policy = egress.Policy({})
        self.assertEqual(egress.redact("https://example.com/a?b=c", policy),
                         "https://example.com/a?b=c")


if __name__ == "__main__":
    unittest.main()


class ShapeRedactionTests(unittest.TestCase):
    """A secret the policy has never seen still travels in a query string."""

    def test_a_long_hex_value_is_redacted_without_being_configured(self):
        policy = egress.Policy({})
        out = egress.redact("https://x/?token=9f8a7b6c5d4e3f2a1b0c9d8e7f6a5b4c&page=2", policy)
        self.assertIn("token=[redacted]", out)
        self.assertIn("page=2", out, "an ordinary parameter was redacted")

    def test_a_long_base64_value_is_redacted(self):
        policy = egress.Policy({})
        out = egress.redact("https://x/?sig=abc123def456ghi789jkl012mno345", policy)
        self.assertIn("sig=[redacted]", out)

    def test_ordinary_words_survive(self):
        policy = egress.Policy({})
        for url in ("https://x/?q=hello&page=2", "https://x/?k=short",
                    "https://x/?name=venkatasatyasamrudhdwivedula"):
            self.assertEqual(egress.redact(url, policy), url)


class BindTests(unittest.TestCase):
    def test_the_server_binds_without_a_reverse_lookup(self):
        """http.server resolves the bind address, which is a DNS round trip before it speaks.

        The proxy only ever binds a loopback address, and nothing in this handler reads
        server_name, so that lookup bought nothing and could cost seconds on a machine whose
        resolver is slow or unreachable - before the one line that tells a caller where to
        connect.
        """
        import socket

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        policy = egress.Policy({"allow": ["127.0.0.1"]})
        handler = make_handler(policy, os.path.join(tmp.name, "egress.log"))

        def refuse(*args):
            raise AssertionError("the server resolved its own bind address")

        real = socket.getfqdn
        socket.getfqdn = refuse
        try:
            server = ThreadedServer(("127.0.0.1", 0), handler)
        finally:
            socket.getfqdn = real
        try:
            self.assertEqual(server.server_name, "127.0.0.1")
            self.assertEqual(server.server_port, server.server_address[1])
        finally:
            server.server_close()
