"""TLS interception: the request inside a tunnel is decided, and the decision can be seen.

A CONNECT tunnel was relayed unopened, so the hostname was the whole check. Everything inside
the tunnel - the path, the query string, the headers, the body - was read by nobody, and the
log line said "allow" about a request whose content was never looked at. These tests put a real
TLS origin behind the proxy, speak TLS to it through the proxy as a client that trusts the
interception CA, and require the same policy that decides plain-HTTP requests to decide these:

  - an allowed request inside the tunnel reaches the origin and comes back over TLS,
  - a URL over the policy's length limit is blocked inside the tunnel,
  - a secret in a POST body inside the tunnel is blocked, so the body is scanned too,
  - the log names the URL that was decided, which is the evidence the tunnel was opened,
  - a client that does not trust the CA gets a handshake failure the log records.

The CA is minted here with openssl and nothing is installed into any trust store: the client in
the test trusts it because it is handed the file, which is exactly the step the operator takes.
"""

import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
import unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from temp_root import mkcase  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OPENSSL = shutil.which("openssl")
SECRET = "intercepted-secret-value"


def openssl(*args):
    done = subprocess.run([OPENSSL] + list(args), capture_output=True, text=True)
    if done.returncode != 0:
        raise AssertionError("openssl %s failed: %s" % (" ".join(args), done.stderr))
    return done.stdout


class _Origin:
    """A TLS origin that answers one request per connection.

    Written by hand rather than with http.server: wrapping a *listening* socket makes accept()
    perform the handshake in the accept loop, and with the proxy on the other side both ends sat
    in do_handshake waiting for each other. Accepting plainly and wrapping each connection in its
    own thread is the shape that actually runs.
    """

    seen = []

    def __init__(self, cert, key):
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(cert, key)
        threading.Thread(target=self._accept, daemon=True).start()

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass

    def _accept(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._one, args=(conn,), daemon=True).start()

    def _one(self, conn):
        tls = None
        try:
            tls = self.context.wrap_socket(conn, server_side=True)
            data = b""
            while b"\r\n\r\n" not in data:
                chunk = tls.recv(4096)
                if not chunk:
                    return
                data += chunk
            head, _, body = data.partition(b"\r\n\r\n")
            lines = head.split(b"\r\n")
            method, path = lines[0].split(b" ")[:2]
            length = 0
            for line in lines[1:]:
                if line.lower().startswith(b"content-length:"):
                    length = int(line.split(b":", 1)[1])
            while len(body) < length:
                body += tls.recv(4096)
            _Origin.seen.append((method.decode(), path.decode(), body[:length]))
            reply = b"origin says hi"
            tls.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: " + str(len(reply)).encode()
                        + b"\r\nConnection: close\r\n\r\n" + reply)
        except (OSError, ValueError):
            pass
        finally:
            for sock in (tls, conn):
                try:
                    if sock is not None:
                        sock.close()
                except OSError:
                    pass


class InterceptTests(unittest.TestCase):
    def setUp(self):
        if not OPENSSL:
            self.skipTest("no openssl binary, so no certificate can be minted for this test")
        _Origin.seen = []
        self.tmp = mkcase()
        self.ca = os.path.join(self.tmp, "ca")
        os.makedirs(self.ca)
        openssl("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
                "-keyout", os.path.join(self.ca, "ca-key.pem"),
                "-out", os.path.join(self.ca, "ca.pem"),
                "-days", "2", "-nodes", "-subj", "/CN=vajra interception CA")
        # One CA signs both the proxy's leaves and the origin's, so a single file in the
        # client's trust store is the whole trust step the operator has to take.
        from vajra.intercept import CertAuthority
        self.authority = CertAuthority(self.ca, workdir=os.path.join(self.tmp, "leaves"))
        cert, key = self.authority.leaf_for("127.0.0.1")
        self.leaf = (cert, key)
        self.upstream = _Origin(cert, key)
        self.addCleanup(self.upstream.close)
        self.origin_port = self.upstream.port
        self.policy = os.path.join(self.tmp, "policy.json")
        with open(self.policy, "w", encoding="utf-8") as fh:
            json.dump({"allow": ["127.0.0.1"], "block_unknown_hosts": True,
                       "allowed_ports": [self.origin_port],
                       "max_url_length": 64, "secrets": [SECRET]}, fh)
        self.log = os.path.join(self.tmp, "egress.log")
        self.proxy = None

    def tearDown(self):
        if self.proxy is not None:
            self.proxy.terminate()
            try:
                self.proxy.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proxy.kill()
            for stream in (self.proxy.stdout, self.proxy.stderr):
                if stream:
                    stream.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def start_proxy(self, intercept=True):
        args = [sys.executable, "-m", "vajra", "egress", "serve", "--policy", self.policy,
                "--port", "0", "--log", self.log]
        if intercept:
            args += ["--intercept", self.ca]
        # The proxy verifies the origin it fetches from, so the CA has to be in its own trust
        # store as well as in the client's.
        env = dict(os.environ, SSL_CERT_FILE=os.path.join(self.ca, "ca.pem"))
        self.proxy = subprocess.Popen(args, cwd=ROOT, env=env, text=True,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        # A startup print is not a deadline. The first version of this waited twenty seconds for
        # the address and failed if a line arrived after that, which read on a macOS runner as
        # "the proxy never printed a listening address" when the line was on its way: a slow
        # start is a slow start, and the thing worth failing on is a process that has gone. So
        # the line is read until it comes or the process ends, and a watchdog kills a process
        # that never answers at all so the test cannot hang.
        watchdog = threading.Timer(120, self.proxy.kill)
        watchdog.start()
        self.addCleanup(watchdog.cancel)
        while True:
            line = self.proxy.stdout.readline()
            if not line:
                self.fail("the proxy stopped before it listened: %s"
                          % (self.proxy.stderr.read() if self.proxy.stderr else ""))
            match = re.search(r"127\.0\.0\.1:(\d+)", line)
            if match:
                return int(match.group(1))

    def tunnel(self, port, trust_ca=True):
        """A TLS connection to the origin, opened through the proxy with CONNECT."""
        sock = socket.create_connection(("127.0.0.1", port), timeout=10)
        sock.sendall(("CONNECT 127.0.0.1:%d HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n\r\n"
                      % (self.origin_port, self.origin_port)).encode())
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = sock.recv(4096)
            if not chunk:
                break
            head += chunk
        self.assertIn(b"200", head.split(b"\r\n")[0],
                      "the proxy refused the tunnel: %r" % head[:200])
        if not trust_ca:
            return sock, None
        context = ssl.create_default_context(cafile=os.path.join(self.ca, "ca.pem"))
        return sock, context.wrap_socket(sock, server_hostname="127.0.0.1")

    @staticmethod
    def ask(tls, raw):
        tls.sendall(raw)
        tls.settimeout(10)
        data = b""
        while True:
            try:
                chunk = tls.recv(4096)
            except (socket.timeout, ssl.SSLError):
                break
            if not chunk:
                break
            data += chunk
            if b"\r\n\r\n" in data:
                head, _, body = data.partition(b"\r\n\r\n")
                length = re.search(rb"content-length:\s*(\d+)", head.lower())
                if length and len(body) >= int(length.group(1)):
                    break
        return data

    def log_lines(self):
        with open(self.log, encoding="utf-8") as fh:
            return [json.loads(line) for line in fh if line.strip()]

    def test_an_allowed_request_inside_the_tunnel_reaches_the_origin(self):
        port = self.start_proxy()
        sock, tls = self.tunnel(port)
        try:
            reply = self.ask(tls, b"GET /hello HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                                  b"Connection: close\r\n\r\n")
        finally:
            tls.close()
            sock.close()
        self.assertIn(b"200", reply.split(b"\r\n")[0], reply[:300])
        self.assertIn(b"origin says hi", reply)
        self.assertEqual(_Origin.seen, [("GET", "/hello", b"")])

    def test_a_url_over_the_limit_is_blocked_inside_the_tunnel(self):
        """The rule can only fire if the URL inside the tunnel was read."""
        port = self.start_proxy()
        sock, tls = self.tunnel(port)
        long_path = "/" + "a" * 120
        try:
            reply = self.ask(tls, ("GET %s HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                                   "Connection: close\r\n\r\n" % long_path).encode())
        finally:
            tls.close()
            sock.close()
        self.assertIn(b"403", reply.split(b"\r\n")[0], reply[:300])
        self.assertIn(b"url_length", reply)
        self.assertEqual(_Origin.seen, [], "the blocked request still reached the origin")

    def test_a_secret_in_a_body_inside_the_tunnel_is_blocked(self):
        port = self.start_proxy()
        sock, tls = self.tunnel(port)
        body = ('{"note": "%s"}' % SECRET).encode()
        try:
            reply = self.ask(tls, b"POST /submit HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                                  b"Content-Type: application/json\r\n"
                                  + b"Content-Length: " + str(len(body)).encode()
                                  + b"\r\nConnection: close\r\n\r\n" + body)
        finally:
            tls.close()
            sock.close()
        self.assertIn(b"403", reply.split(b"\r\n")[0], reply[:300])
        self.assertEqual(_Origin.seen, [], "the blocked body still reached the origin")

    def test_a_connect_inside_the_tunnel_is_refused(self):
        """A nested CONNECT would be relayed unopened, which is the hole interception closes.

        Without this, a client could send CONNECT inside the intercepted tunnel to another
        allowed host and every request to it would travel unread - the same limit the mode
        exists to remove, reachable on purpose.
        """
        port = self.start_proxy()
        sock, tls = self.tunnel(port)
        try:
            reply = self.ask(tls, b"CONNECT 127.0.0.1:443 HTTP/1.1\r\nHost: 127.0.0.1:443\r\n"
                                  b"Connection: close\r\n\r\n")
        finally:
            tls.close()
            sock.close()
        self.assertIn(b"403", reply.split(b"\r\n")[0], reply[:300])
        self.assertIn(b"nested_connect", reply)
        self.assertEqual(_Origin.seen, [])

    def test_two_requests_on_one_tunnel_are_both_answered(self):
        """A browser keeps the tunnel open and sends several requests on it.

        Every other case here closes the connection after one request, which would pass even if
        the loop answered one request per tunnel and left the next one waiting for a reply that
        never comes - which is the shape a browser has.
        """
        port = self.start_proxy()
        sock, tls = self.tunnel(port)
        try:
            first = self.ask(tls, b"GET /one HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
            second = self.ask(tls, b"GET /two HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                                  b"Connection: close\r\n\r\n")
        finally:
            tls.close()
            sock.close()
        self.assertIn(b"200", first.split(b"\r\n")[0], first[:200])
        self.assertIn(b"origin says hi", first)
        self.assertIn(b"200", second.split(b"\r\n")[0], second[:200])
        self.assertIn(b"origin says hi", second)
        self.assertEqual([path for _method, path, _body in _Origin.seen], ["/one", "/two"])

    def test_the_log_names_the_url_that_was_decided(self):
        port = self.start_proxy()
        sock, tls = self.tunnel(port)
        try:
            self.ask(tls, b"GET /logged HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                          b"Connection: close\r\n\r\n")
        finally:
            tls.close()
            sock.close()
        time.sleep(0.2)
        urls = [line.get("url", "") for line in self.log_lines()]
        self.assertTrue(any(url.endswith("/logged") for url in urls),
                        "no log line names the request inside the tunnel: %r" % urls)

    def test_a_client_that_does_not_trust_the_ca_is_recorded_as_a_handshake_failure(self):
        port = self.start_proxy()
        sock, tls = self.tunnel(port, trust_ca=False)
        try:
            context = ssl.create_default_context()
            with self.assertRaises(ssl.SSLError):
                context.wrap_socket(sock, server_hostname="127.0.0.1")
        finally:
            sock.close()
        time.sleep(0.2)
        errors = [line for line in self.log_lines() if line.get("action") == "error"]
        self.assertTrue(any("handshake" in (line.get("reason") or "") for line in errors),
                        "the log does not say the tunnel failed its handshake: %r" % errors)

    def test_without_the_flag_the_tunnel_is_relayed_unopened(self):
        """The default stays what it was: a host-level check and no interception."""
        port = self.start_proxy(intercept=False)
        sock, tls = self.tunnel(port)
        try:
            reply = self.ask(tls, ("GET %s HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                                   "Connection: close\r\n\r\n" % ("/" + "a" * 120)).encode())
        finally:
            tls.close()
            sock.close()
        # No interception means the long URL is not decided: the origin answers it.
        self.assertIn(b"200", reply.split(b"\r\n")[0], reply[:300])
        self.assertEqual(len(_Origin.seen), 1)


if __name__ == "__main__":
    unittest.main()
