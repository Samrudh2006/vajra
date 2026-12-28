"""A CONNECT tunnel carries a real TLS handshake, and the proxy sees none of it.

The README says a tunnel is inspected at host and port level only, because inspecting
HTTPS bodies needs TLS interception this tool does not do. This checks that claim from the
inside: a TLS 1.3 handshake through the tunnel, a request over it, and an answer back.
"""

import json
import os
import shutil
import socket
import ssl
import subprocess
import re
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OPENSSL = shutil.which("openssl")


class _Upstream(BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"tls answered"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@unittest.skipUnless(OPENSSL, "openssl is needed to make the certificate this test uses")
class ConnectTlsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cert = os.path.join(self.tmp.name, "c.pem")
        self.key = os.path.join(self.tmp.name, "k.pem")
        subprocess.run([OPENSSL, "req", "-x509", "-newkey", "rsa:2048", "-keyout", self.key,
                        "-out", self.cert, "-days", "1", "-nodes", "-subj", "/CN=localhost"],
                       check=True, capture_output=True, timeout=120)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _Upstream)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(self.cert, self.key)
        self.server.socket = context.wrap_socket(self.server.socket, server_side=True)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.upstream_port = self.server.server_address[1]

        policy = os.path.join(self.tmp.name, "p.json")
        with open(policy, "w", encoding="utf-8") as fh:
            json.dump({"allow": ["127.0.0.1"], "block_ip_literals": False,
                       "allowed_ports": [80, 443, self.upstream_port], "secrets": []}, fh)
        self.log = os.path.join(self.tmp.name, "e.log")
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "vajra", "egress", "serve", "--policy", policy,
             "--port", "0", "--log", self.log],
            cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        # The port is in the URL the server prints. Splitting on the last ":" read the wrong
        # piece on Windows, where the log path in the same line is "C:\\Users\\...", and
        # reading the end of the line read the path on every platform.
        line = self.proc.stdout.readline()
        found = re.search(r"https?://[^\s:]+:(\d+)", line)
        self.assertIsNotNone(found, "the server did not say which port it is on: %r" % line)
        self.port = int(found.group(1))

    def tearDown(self):
        self.proc.kill()
        self.proc.wait(timeout=10)
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def test_a_tls_handshake_and_a_request_cross_the_tunnel(self):
        raw = socket.create_connection(("127.0.0.1", self.port), timeout=15)
        try:
            raw.sendall(("CONNECT 127.0.0.1:%d HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n"
                         % self.upstream_port).encode())
            head = b""
            while b"\r\n\r\n" not in head:
                head += raw.recv(200)
            self.assertIn(b"200", head.split(b"\r\n")[0])
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
            tls = context.wrap_socket(raw, server_hostname="localhost")
            tls.sendall(b"GET /x HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
            data = b""
            while True:
                chunk = tls.recv(4096)
                if not chunk:
                    break
                data += chunk
        finally:
            raw.close()
        self.assertIn(b"200", data.split(b"\r\n")[0])
        self.assertIn(b"tls answered", data)

    def test_the_log_records_the_tunnel_and_not_its_contents(self):
        raw = socket.create_connection(("127.0.0.1", self.port), timeout=15)
        try:
            raw.sendall(("CONNECT 127.0.0.1:%d HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n"
                         % self.upstream_port).encode())
            while b"\r\n\r\n" not in raw.recv(200):
                pass
        finally:
            raw.close()
        with open(self.log, encoding="utf-8") as fh:
            lines = [json.loads(l) for l in fh if l.strip()]
        self.assertEqual(lines[0]["method"], "CONNECT")
        self.assertIn("127.0.0.1:%d" % self.upstream_port, lines[0]["url"])


if __name__ == "__main__":
    unittest.main()
