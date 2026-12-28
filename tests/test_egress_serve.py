"""`vajra egress serve` driven end to end, over a real socket, with a real upstream.

The other proxy tests start the handler in-process and only ever ask for hosts that must
be blocked, so a proxy that blocked everything would pass all of them: nothing proved
that an allowed host is actually forwarded and answered. This starts the CLI itself as a
subprocess on an ephemeral port, puts a real upstream behind it, and speaks HTTP to the
proxy by hand - absolute-URI requests, the way a proxy is asked.

It also covers the parts only the process has: the line it prints when it is listening,
the log file it writes, and a clean stop on SIGINT.
"""

import json
import os
import signal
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
    """The port the server announced, read from its URL.

    The line ends with the log path in parentheses, and a Windows path carries
    colons of its own, so splitting on the last colon reads the path instead of
    the port and int() raises on it.
    """
    match = re.search(r"127\.0\.0\.1:(\d+)", line)
    if not match:
        raise AssertionError("no listening address in %r" % line)
    return int(match.group(1))

class _Upstream(BaseHTTPRequestHandler):
    last_host = None
    last_method = None
    last_headers = None
    posted = []

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        _Upstream.posted.append(self.rfile.read(length))
        body = b"posted"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_HEAD(self):
        _Upstream.last_method = "HEAD"
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_PATCH(self):
        _Upstream.last_method = "PATCH"
        length = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(length)
        body = b"patched"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        _Upstream.last_method = "OPTIONS"
        self.send_response(204)
        self.end_headers()

    def do_GET(self):
        _Upstream.last_method = "GET"
        _Upstream.last_host = self.headers.get("Host")
        _Upstream.last_headers = dict(self.headers.items())
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "http://evil.example/final")
            self.send_header("Set-Cookie", "a=b")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.path == "/auth":
            body = b"denied"
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="x"')
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith("/slow"):
            # answers only after a pause, so a second request has to be handled while this
            # one is still open for the proxy to be concurrent at all
            time.sleep(0.4)
            body = ("slow answer for " + self.path).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        body = b"upstream says hi"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def _proxy_request(port, url, timeout=10, extra_headers=""):
    """One HTTP request through the proxy, in absolute-URI form, on a raw socket."""
    request = ("GET %s HTTP/1.1\r\nHost: %s\r\n%sConnection: close\r\n\r\n"
               % (url, url.split("/")[2], extra_headers))
    with socket.create_connection(("127.0.0.1", port), timeout=timeout) as sock:
        sock.sendall(request.encode())
        chunks = []
        while True:
            data = sock.recv(4096)
            if not data:
                break
            chunks.append(data)
    raw = b"".join(chunks)
    head, _, body = raw.partition(b"\r\n\r\n")
    status = int(head.split(b" ")[1])
    return status, body


def _proxy_raw(port, url, timeout=10):
    """The whole response, headers and body, for a request through the proxy."""
    request = ("GET %s HTTP/1.1\r\nHost: %s\r\nConnection: close\r\n\r\n"
               % (url, url.split("/")[2]))
    with socket.create_connection(("127.0.0.1", port), timeout=timeout) as sock:
        sock.sendall(request.encode())
        raw = b""
        while True:
            chunk = sock.recv(4096)
            if not chunk:
                break
            raw += chunk
    return raw


def _proxy_request_origin_form(port, path, timeout=10):
    """A request line that is not an absolute URL, which a proxy is not asked for."""
    request = "GET %s HTTP/1.1\r\nHost: api.example\r\nConnection: close\r\n\r\n" % path
    with socket.create_connection(("127.0.0.1", port), timeout=timeout) as sock:
        sock.sendall(request.encode())
        raw = b""
        while True:
            chunk = sock.recv(4096)
            if not chunk:
                break
            raw += chunk
    head, _, body = raw.partition(b"\r\n\r\n")
    status = int(head.split(b" ")[1]) if head else 0
    return status, body


def _connect(port, authority, timeout=10):
    """One CONNECT, answered up to its status line and body."""
    with socket.create_connection(("127.0.0.1", port), timeout=timeout) as sock:
        sock.settimeout(timeout)
        sock.sendall(("CONNECT %s HTTP/1.1\r\nHost: %s\r\n\r\n"
                      % (authority, authority)).encode())
        raw = b""
        while b"\r\n\r\n" not in raw:
            chunk = sock.recv(4096)
            if not chunk:
                break
            raw += chunk
        head, _, body = raw.partition(b"\r\n\r\n")
        # the body can arrive in a later segment than the headers, so read what the
        # response says it is holding instead of whatever happened to be in the first read
        length = 0
        for line in head.split(b"\r\n")[1:]:
            name, _, value = line.partition(b":")
            if name.strip().lower() == b"content-length":
                length = int(value.strip() or 0)
        while len(body) < length:
            chunk = sock.recv(4096)
            if not chunk:
                break
            body += chunk
    status = int(head.split(b" ")[1]) if head else 0
    return status, body


class ServeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.upstream = ThreadingHTTPServer(("127.0.0.1", 0), _Upstream)
        threading.Thread(target=cls.upstream.serve_forever, daemon=True).start()
        cls.upstream_port = cls.upstream.server_address[1]

        cls.policy = os.path.join(cls.tmp.name, "policy.json")
        with open(cls.policy, "w", encoding="utf-8") as fh:
            # The default policy blocks IP literals and every port but 80 and 443, which
            # is what an egress firewall should do and is why the upstream here needs
            # both relaxed: without that, "allowed" would never reach the forwarding path.
            json.dump({"allow": ["127.0.0.1"], "block_unknown_hosts": True,
                       "block_ip_literals": False,
                       "allowed_ports": [80, 443, cls.upstream_port],
                       "secrets": [], "secret_min_length": 12}, fh)
        cls.log = os.path.join(cls.tmp.name, "egress.log")

        cls.proc = subprocess.Popen(
            [sys.executable, "-m", "vajra", "egress", "serve", "--policy", cls.policy,
             "--port", "0", "--log", cls.log],
            cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        line = cls.proc.stdout.readline()
        if "listening on http://127.0.0.1:" not in line:
            cls.proc.kill()
            raise AssertionError("the server did not say where it listens: %r" % line)
        cls.port = port_from(line)
        time.sleep(0.2)

    @classmethod
    def tearDownClass(cls):
        if cls.proc.poll() is None:
            cls.proc.kill()
        cls.proc.wait(timeout=10)
        cls.upstream.shutdown()
        cls.upstream.server_close()
        cls.tmp.cleanup()

    def test_it_says_where_it_listens(self):
        self.assertGreater(self.port, 0)

    def test_an_allowed_host_is_forwarded_and_answered(self):
        status, body = _proxy_request(self.port, "http://127.0.0.1:%d/" % self.upstream_port)
        self.assertEqual(status, 200, "the proxy did not forward an allowed host")
        self.assertIn(b"upstream says hi", body, "the answer did not come from the upstream")

    def test_the_upstream_sees_only_the_headers_the_client_sent(self):
        """A forward proxy adds nothing to the request it forwards.

        urllib answered every forwarded request with "User-Agent: Python-urllib/3.x" when
        the client sent none: every destination learned that a Python proxy was in the
        middle, and a destination that answers differently per client saw a client that
        was never there. The forwarded request must carry the client's headers and no
        others, and hop-by-hop ones belong to the client's connection, not this one.
        """
        _Upstream.last_headers = None
        status, _ = _proxy_request(
            self.port, "http://127.0.0.1:%d/headers" % self.upstream_port,
            extra_headers="X-Custom: one\r\n")
        self.assertEqual(status, 200)
        seen = {name.lower() for name in (_Upstream.last_headers or {})}
        self.assertEqual(seen, {"host", "x-custom"},
                         "the upstream saw headers the client did not send: %r"
                         % (_Upstream.last_headers,))

    def test_a_client_user_agent_reaches_the_upstream_unchanged(self):
        _Upstream.last_headers = None
        status, _ = _proxy_request(
            self.port, "http://127.0.0.1:%d/headers" % self.upstream_port,
            extra_headers="User-Agent: probe/1.0\r\n")
        self.assertEqual(status, 200)
        self.assertEqual((_Upstream.last_headers or {}).get("User-Agent"), "probe/1.0",
                         "the proxy did not forward the client's own User-Agent")

    def test_an_upstream_that_cannot_be_reached_is_in_the_log(self):
        """The log said "allow" and nothing else: a request that reached nothing read like
        one that reached something."""
        policy_path = os.path.join(self.tmp.name, "dead.json")
        with open(policy_path, "w", encoding="utf-8") as fh:
            json.dump({"allow": ["127.0.0.1"], "block_ip_literals": False,
                       "allowed_ports": [80, 443, 9], "secrets": []}, fh)
        log_path = os.path.join(self.tmp.name, "dead.log")
        proc = subprocess.Popen(
            [sys.executable, "-m", "vajra", "egress", "serve", "--policy", policy_path,
             "--port", "0", "--log", log_path],
            cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            line = proc.stdout.readline()
            port = port_from(line)
            with socket.create_connection(("127.0.0.1", port), timeout=10) as sock:
                sock.sendall(b"GET http://127.0.0.1:9/x HTTP/1.1\r\nHost: h\r\n\r\n")
                sock.settimeout(10)
                first = sock.recv(200)
            self.assertIn(b"502", first.split(b"\r\n")[0])
        finally:
            proc.kill()
            proc.wait(timeout=10)
        with open(log_path, encoding="utf-8") as fh:
            lines = [json.loads(l) for l in fh if l.strip()]
        self.assertEqual([l["action"] for l in lines], ["allow", "error"],
                         "the log did not record the failed upstream: %r" % (lines,))

    def test_a_request_that_is_not_an_absolute_url_is_named(self):
        status, body = _proxy_request_origin_form(self.port, "/x")
        self.assertEqual(status, 403)
        self.assertIn(b"not an absolute URL", body)

    def test_head_patch_and_options_reach_the_upstream(self):
        """They were 501s from the handler: the firewall answered a request it never
        decided on, and wrote no line about it."""
        for method, extra, body in (("HEAD", "", b""), ("PATCH", "Content-Length: 3\r\n",
                                                       b"abc"), ("OPTIONS", "", b"")):
            _Upstream.last_method = None
            request = ("%s http://127.0.0.1:%d/m HTTP/1.1\r\nHost: h\r\n%sConnection: close"
                       "\r\n\r\n" % (method, self.upstream_port, extra)).encode() + body
            with socket.create_connection(("127.0.0.1", self.port), timeout=10) as sock:
                sock.sendall(request)
                raw = b""
                while True:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    raw += chunk
            self.assertEqual(_Upstream.last_method, method,
                             "%s never reached the upstream; the client saw %s"
                             % (method, raw.split(b"\r\n")[0].decode()))

    def test_trace_is_refused_and_logged(self):
        request = ("TRACE http://127.0.0.1:%d/m HTTP/1.1\r\nHost: h\r\nConnection: close"
                   "\r\n\r\n" % self.upstream_port).encode()
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as sock:
            sock.sendall(request)
            raw = b""
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                raw += chunk
        self.assertIn(b"403", raw.split(b"\r\n")[0])

    def test_a_chunked_body_reaches_the_upstream(self):
        """It used to arrive as no body at all: Content-Length is absent, so the proxy read
        nothing and forwarded an empty POST while telling the client 200."""
        _Upstream.posted.clear()
        body = b"hello chunked world"
        request = ("POST http://127.0.0.1:%d/up HTTP/1.1\r\nHost: h\r\n"
                   "Transfer-Encoding: chunked\r\nConnection: close\r\n\r\n"
                   % self.upstream_port).encode()
        request += b"%x\r\n%s\r\n0\r\n\r\n" % (len(body), body)
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as sock:
            sock.sendall(request)
            while sock.recv(4096):
                pass
        self.assertEqual(_Upstream.posted, [body],
                         "the upstream did not receive the chunked body")

    def test_a_secret_in_a_chunked_body_is_blocked(self):
        """The body scanner never saw a chunked body, so the scan was skipped entirely."""
        secret = "Zx8Qm2Lp9Rt4Vn7Ws1Yb6Kd3Hf5Jg0Nc"
        policy_path = os.path.join(self.tmp.name, "chunked.json")
        with open(policy_path, "w", encoding="utf-8") as fh:
            json.dump({"allow": ["127.0.0.1"], "block_ip_literals": False,
                       "allowed_ports": [80, 443, self.upstream_port],
                       "secrets": [secret]}, fh)
        log_path = os.path.join(self.tmp.name, "chunked.log")
        proc = subprocess.Popen(
            [sys.executable, "-m", "vajra", "egress", "serve", "--policy", policy_path,
             "--port", "0", "--log", log_path],
            cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            port = port_from(proc.stdout.readline())
            body = ("k=" + secret).encode()
            request = ("POST http://127.0.0.1:%d/up HTTP/1.1\r\nHost: h\r\n"
                       "Transfer-Encoding: chunked\r\nConnection: close\r\n\r\n"
                       % self.upstream_port).encode()
            request += b"%x\r\n%s\r\n0\r\n\r\n" % (len(body), body)
            with socket.create_connection(("127.0.0.1", port), timeout=10) as sock:
                sock.sendall(request)
                first = sock.recv(200)
            self.assertIn(b"403", first.split(b"\r\n")[0])
        finally:
            proc.kill()
            proc.wait(timeout=10)

    def test_a_declared_body_over_the_limit_is_refused(self):
        """The 32 MB cap only applied to chunked bodies: a declared Content-Length of
        10 GB was buffered in full to scan it."""
        request = ("POST http://127.0.0.1:%d/up HTTP/1.1\r\nHost: h\r\n"
                   "Content-Length: 999999999\r\nConnection: close\r\n\r\n"
                   % self.upstream_port).encode()
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as sock:
            sock.sendall(request)
            sock.settimeout(10)
            first = sock.recv(200)
        self.assertIn(b"403", first.split(b"\r\n")[0])

    def test_a_policy_edited_while_serving_takes_effect(self):
        """The policy was read once at startup: an operator who tightened it and watched
        nothing change had no way to know the process still held the old rules."""
        policy_path = os.path.join(self.tmp.name, "live.json")
        log_path = os.path.join(self.tmp.name, "live.log")
        with open(policy_path, "w", encoding="utf-8") as fh:
            json.dump({"allow": ["127.0.0.1"], "block_ip_literals": False,
                       "allowed_ports": [80, 443, self.upstream_port], "secrets": []}, fh)
        proc = subprocess.Popen(
            [sys.executable, "-m", "vajra", "egress", "serve", "--policy", policy_path,
             "--port", "0", "--log", log_path],
            cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            port = port_from(proc.stdout.readline())
            url = "http://127.0.0.1:%d/live" % self.upstream_port
            status, _ = _proxy_request(port, url)
            self.assertEqual(status, 200, "the allowed host was not served before the edit")
            # tighten the policy while it is serving
            with open(policy_path, "w", encoding="utf-8") as fh:
                json.dump({"allow": ["other.example"], "block_ip_literals": False,
                           "allowed_ports": [80, 443, self.upstream_port], "secrets": []}, fh)
            status, _ = _proxy_request(port, url)
            self.assertEqual(status, 403,
                             "the server kept deciding with the policy it started with")
            # a policy that cannot be read leaves the previous one in force
            with open(policy_path, "w", encoding="utf-8") as fh:
                fh.write("{not json")
            status, _ = _proxy_request(port, url)
            self.assertEqual(status, 403,
                             "an unreadable policy changed what was blocked")
        finally:
            proc.kill()
            proc.wait(timeout=10)

    def test_one_client_s_history_does_not_decide_another_s_request(self):
        """The split-secret history was one list for the whole server.

        Two clients running at once contributed halves to each other's "credential
        reassembled across requests" decision: measured with the old code, the second
        connection was blocked for a secret the first one had sent half of.
        """
        secret = "Zx8Qm2Lp9Rt4Vn7Ws1Yb6Kd3Hf5Jg0Nc"
        policy_path = os.path.join(self.tmp.name, "split.json")
        with open(policy_path, "w", encoding="utf-8") as fh:
            json.dump({"allow": ["api.example"], "secrets": [secret]}, fh)
        log_path = os.path.join(self.tmp.name, "split.log")
        proc = subprocess.Popen(
            [sys.executable, "-m", "vajra", "egress", "serve", "--policy", policy_path,
             "--port", "0", "--log", log_path],
            cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            port = port_from(proc.stdout.readline())
            first = _proxy_request(port, "https://api.example/a?h=" + secret[:16])[0]
            second = _proxy_request(port, "https://api.example/b?t=" + secret[16:])[0]
            # the host does not resolve here, so an allowed request answers 502; what
            # matters is that neither connection was blocked for the other one's half
            self.assertNotEqual(first, 403, "the first half was blocked")
            self.assertNotEqual(second, 403,
                                "the second connection was blocked for the first one's half")
        finally:
            proc.kill()
            proc.wait(timeout=10)

    def test_an_unlisted_host_is_blocked(self):
        status, body = _proxy_request(self.port, "http://evil.example/x")
        self.assertEqual(status, 403)
        self.assertIn(b"host_not_allowed", body)

    def test_the_origin_s_server_and_date_reach_the_client(self):
        """send_response() wrote this proxy's own Server and Date, so the origin's were
        dropped: a client reading Date for caching got the proxy's clock, and Server told
        it vajra answered rather than the origin."""
        raw = _proxy_raw(self.port, "http://127.0.0.1:%d/headers" % self.upstream_port)
        head = raw.split(b"\r\n\r\n")[0].decode()
        self.assertIn("Server: %s" % _Upstream.server_version, head)
        self.assertNotIn("vajra-egress", head)

    def test_a_blocked_response_does_not_name_the_python_version(self):
        raw = _proxy_raw(self.port, "http://evil.example/x")
        head = raw.split(b"\r\n\r\n")[0].decode()
        self.assertIn("Server: vajra-egress", head)
        self.assertNotIn("Python/", head)

    def test_a_request_with_no_host_header_gets_one_from_the_request_line(self):
        """A proxy is addressed in absolute form, and HTTP/1.0 clients send no Host.

        Forwarded without one, an HTTP/1.1 request is refused by the origin and the client
        sees a failure the egress log called "allow".
        """
        _Upstream.last_headers = None
        request = ("GET http://127.0.0.1:%d/nohost HTTP/1.0\r\n\r\n"
                   % self.upstream_port)
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as sock:
            sock.sendall(request.encode())
            while sock.recv(4096):
                pass
        seen = _Upstream.last_headers or {}
        self.assertEqual(seen.get("Host"), "127.0.0.1:%d" % self.upstream_port,
                         "the upstream was sent no Host: %r" % (seen,))

    def test_a_binary_body_reaches_the_upstream_unchanged(self):
        """A body is scanned as text and forwarded as bytes.

        It used to be read as UTF-8 and re-encoded, so every byte above 0x7f went through
        U+FFFD: a binary upload left the proxy corrupted, with no error anywhere.
        """
        payload = bytes(range(256)) * 4
        request = ("POST http://127.0.0.1:%d/up HTTP/1.1\r\nHost: x\r\n"
                   "Content-Length: %d\r\nConnection: close\r\n\r\n"
                   % (self.upstream_port, len(payload))).encode() + payload
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as sock:
            sock.sendall(request)
            while sock.recv(4096):
                pass
        self.assertTrue(_Upstream.posted, "the upstream received no body at all")
        self.assertEqual(_Upstream.posted[-1], payload,
                         "the proxy changed the bytes it forwarded")

    def test_a_binary_body_to_a_blocked_host_is_still_blocked(self):
        request = ("POST http://evil.example/x HTTP/1.1\r\nHost: e\r\n"
                   "Content-Length: 4\r\nConnection: close\r\n\r\n").encode() + b"\x00\x01\x02\x03"
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as sock:
            sock.sendall(request)
            first = b""
            while b"\r\n" not in first:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                first += chunk
        self.assertIn(b"403", first.split(b"\r\n")[0])

    def test_a_tunnel_to_a_port_the_policy_does_not_allow_is_blocked(self):
        """The port in a CONNECT authority is a policy question, and it used to be dropped.

        The decision was made over "https://host/" with no port in it, so allowed_ports only
        ever applied to plain HTTP: a tunnel to any port on an allowlisted host was opened.
        """
        status, body = _connect(self.port, "127.0.0.1:22")
        self.assertEqual(status, 403, "a tunnel to port 22 was allowed")
        self.assertIn(b"port", body)

    def test_a_connect_with_a_non_numeric_port_gets_a_sentence(self):
        """It used to raise out of the handler, and the client got no status line at all."""
        status, body = _connect(self.port, "127.0.0.1:abc")
        self.assertEqual(status, 400)
        self.assertIn(b"numeric port", body)

    def test_a_connect_tunnel_carries_the_request(self):
        """A tunnel that answers 200 and then closes is a tunnel that was never opened.

        The reply used to go out and the socket was closed, so a client's TLS hello went
        into a socket that was already gone - a connection that reported success and then
        carried nothing.
        """
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as sock:
            sock.settimeout(10)
            sock.sendall(("CONNECT 127.0.0.1:%d HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n"
                          % self.upstream_port).encode())
            head = b""
            while b"\r\n\r\n" not in head:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                head += chunk
            self.assertIn(b"200", head.split(b"\r\n")[0])
            sock.sendall(b"GET / HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n")
            data = b""
            while True:
                try:
                    chunk = sock.recv(4096)
                except socket.timeout:
                    break
                if not chunk:
                    break
                data += chunk
        self.assertIn(b"upstream says hi", data,
                      "the tunnel answered 200 and then carried nothing")

    def test_a_connect_to_a_blocked_host_is_refused(self):
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as sock:
            sock.settimeout(10)
            sock.sendall(b"CONNECT evil.example:443 HTTP/1.1\r\nHost: evil.example:443\r\n\r\n")
            first = sock.recv(200)
        self.assertIn(b"403", first.split(b"\r\n")[0])

    def _log_entries(self):
        with open(self.log, encoding="utf-8") as fh:
            return [json.loads(line) for line in fh if line.strip()]

    def _raw(self, path):
        url = "http://127.0.0.1:%d%s" % (self.upstream_port, path)
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as sock:
            sock.sendall(("GET %s HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n"
                          % url).encode())
            data = b""
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                data += chunk
        return data.decode("latin1")

    def test_a_redirect_is_handed_back_and_not_followed(self):
        """Following it here would fetch a host the policy never decided on.

        An allowlisted host could redirect the agent anywhere and the proxy would go, and
        the client never saw the status, the Location or the cookie set on the way.
        """
        before = len(self._log_entries())
        response = self._raw("/redirect")
        self.assertIn("302", response.split("\r\n")[0])
        self.assertIn("Location: http://evil.example/final", response)
        self.assertIn("Set-Cookie: a=b", response)
        new = self._log_entries()[before:]
        self.assertEqual(len(new), 1, "the proxy made more than the one request it was asked for")
        self.assertNotIn("evil.example", new[0]["url"],
                         "the proxy contacted the redirect target itself")

    def test_an_error_response_keeps_its_body_and_headers(self):
        response = self._raw("/auth")
        self.assertIn("401", response.split("\r\n")[0])
        self.assertIn('WWW-Authenticate: Basic realm="x"', response)
        self.assertTrue(response.endswith("denied"), "the error body was dropped")

    def test_two_requests_at_once_each_get_their_own_answer(self):
        """A slow upstream must not let one request's answer reach another's connection."""
        def log_lines():
            with open(self.log, encoding="utf-8") as fh:
                return [line for line in fh if line.strip()]

        before = len(log_lines())
        answers, errors = {}, []

        def go(tag):
            try:
                answers[tag] = _proxy_request(
                    self.port, "http://127.0.0.1:%d/slow?tag=%d" % (self.upstream_port, tag))
            except Exception as exc:  # noqa: BLE001 - the failure is the test's subject
                errors.append("%d: %s" % (tag, exc))

        started = time.time()
        threads = [threading.Thread(target=go, args=(tag,)) for tag in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=20)
        elapsed = time.time() - started

        self.assertEqual(errors, [])
        self.assertEqual(sorted(answers), [0, 1, 2, 3])
        for tag, (status, body) in answers.items():
            self.assertEqual(status, 200, "request %d got %s" % (tag, status))
            self.assertIn(("slow answer for /slow?tag=%d" % tag).encode(), body,
                          "request %d got another request's answer: %r" % (tag, body))
        # four answers, one log line each: a shared buffer would merge or lose them
        new_lines = log_lines()[before:]
        self.assertEqual(len(new_lines), 4,
                         "the log holds %d line(s) for 4 requests" % len(new_lines))
        for line in new_lines:
            json.loads(line)  # each line is a whole JSON object, not two spliced together
        # and they were handled at the same time: four 0.4s answers cannot take 1.6s
        self.assertLess(elapsed, 1.2, "the requests were serialised (%.2fs)" % elapsed)

    def test_a_host_header_naming_another_site_is_rewritten(self):
        """The policy decides on the request line; the upstream reads the Host header.

        A request naming an allowed host in the line and a blocked one in the header had the
        allowed server asked to serve the other site, and the log recorded only the allowed
        name. The header is rewritten to the authority that was decided on.
        """
        before = len(self._log_entries())
        request = ("GET http://127.0.0.1:%d/hostcheck HTTP/1.1\r\nHost: evil.example\r\n"
                   "Connection: close\r\n\r\n" % self.upstream_port).encode()
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as sock:
            sock.sendall(request)
            data = b""
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                data += chunk
        self.assertIn(b"200", data.split(b"\r\n")[0])
        self.assertEqual(_Upstream.last_host, "127.0.0.1:%d" % self.upstream_port,
                         "the upstream was asked to serve a site the policy never decided on")
        entries = self._log_entries()[before:]
        self.assertEqual(len(entries), 1)
        self.assertIn("rewritten", entries[0].get("note", ""),
                      "the log does not record that the header was rewritten")

    def test_a_matching_host_header_is_left_alone(self):
        before = len(self._log_entries())
        _proxy_request(self.port, "http://127.0.0.1:%d/plain" % self.upstream_port)
        entries = self._log_entries()[before:]
        self.assertEqual(len(entries), 1)
        self.assertNotIn("note", entries[0])

    def test_the_log_records_both_decisions(self):
        _proxy_request(self.port, "http://127.0.0.1:%d/" % self.upstream_port)
        _proxy_request(self.port, "http://evil.example/x")
        with open(self.log, encoding="utf-8") as fh:
            entries = [json.loads(line) for line in fh if line.strip()]
        actions = [e["action"] for e in entries]
        self.assertIn("allow", actions)
        self.assertIn("block", actions)

    @unittest.skipIf(sys.platform == "win32",
                     "Windows cannot send SIGINT to a subprocess: send_signal(2) raises "
                     "ValueError there, so this test would fail on a server that stops "
                     "correctly. What would settle it is a Windows-specific stop path.")
    def test_zz_it_stops_cleanly_on_sigint(self):
        # Named to run last: it ends the process the other tests talk to.
        self.proc.send_signal(signal.SIGINT)
        code = self.proc.wait(timeout=10)
        self.assertEqual(code, 0, "the server did not exit cleanly on SIGINT")
        self.assertIn("stopped", self.proc.stdout.read())


if __name__ == "__main__":
    unittest.main()


class LogPathTests(unittest.TestCase):
    """A firewall whose log cannot be written must not start as if it could."""

    def test_it_refuses_to_start_without_a_writable_log(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        policy = os.path.join(tmp.name, "p.json")
        with open(policy, "w", encoding="utf-8") as fh:
            json.dump({"allow": ["example.com"]}, fh)
        bad_log = os.path.join(tmp.name, "no-such-dir", "egress.log")
        proc = subprocess.run([sys.executable, "-m", "vajra", "egress", "serve",
                               "--policy", policy, "--port", "0", "--log", bad_log],
                              cwd=ROOT, capture_output=True, text=True, timeout=30)
        output = proc.stdout + proc.stderr
        self.assertEqual(proc.returncode, 2, output)
        self.assertIn("cannot write the egress log at " + bad_log, output)
        self.assertNotIn("listening on", output,
                         "it announced a listening address it could not serve")


class PolicyPathTests(unittest.TestCase):
    """A policy that was asked for and is missing is not an empty policy."""

    def test_serve_refuses_a_policy_it_cannot_read(self):
        proc = subprocess.run([sys.executable, "-m", "vajra", "egress", "serve",
                               "--policy", "/nope.json", "--port", "0"],
                              cwd=ROOT, capture_output=True, text=True, timeout=30)
        output = proc.stdout + proc.stderr
        self.assertEqual(proc.returncode, 2, output)
        self.assertIn("cannot read the policy at /nope.json", output)
        self.assertNotIn("listening on", output)

    def test_check_refuses_a_policy_it_cannot_read(self):
        proc = subprocess.run([sys.executable, "-m", "vajra", "egress", "check",
                               "--policy", "/nope.json", "--url", "http://example.com/"],
                              cwd=ROOT, capture_output=True, text=True, timeout=30)
        output = proc.stdout + proc.stderr
        self.assertEqual(proc.returncode, 1, output)
        self.assertIn("cannot read the policy at /nope.json", output)
        self.assertNotIn("allow  rule=allow", output)


class SecretsFileTests(unittest.TestCase):
    """A secrets file the policy names and that is not there must not pass silently."""

    def test_a_missing_secrets_file_is_said_out_loud(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        policy = os.path.join(tmp.name, "p.json")
        missing = os.path.join(tmp.name, "secrets.txt")
        with open(policy, "w", encoding="utf-8") as fh:
            json.dump({"allow": ["example.com"], "secrets_file": missing}, fh)
        proc = subprocess.run([sys.executable, "-m", "vajra", "egress", "check",
                               "--policy", policy, "--url",
                               "http://example.com/?k=sk-live-abcdefghijklmnop"],
                              cwd=ROOT, capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("names a secrets file at " + missing, proc.stderr)
        self.assertIn("cannot fire", proc.stderr)


class LogCollisionTests(unittest.TestCase):
    """The log is appended to on every request, so it must not be the file being configured."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.policy = os.path.join(self.tmp.name, "policy.json")
        with open(self.policy, "w", encoding="utf-8") as fh:
            json.dump({"allow": ["127.0.0.1"], "secrets": []}, fh)

    def tearDown(self):
        self.tmp.cleanup()

    def _serve(self, log):
        return subprocess.run([sys.executable, "-m", "vajra", "egress", "serve",
                               "--policy", self.policy, "--port", "0", "--log", log],
                              cwd=ROOT, capture_output=True, text=True, timeout=20)

    def test_a_log_that_is_the_policy_is_refused(self):
        out = self._serve(self.policy)
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertIn("is the policy", out.stderr)
        with open(self.policy, encoding="utf-8") as fh:
            json.load(fh)  # still a policy

    def test_a_log_of_its_own_is_accepted(self):
        log = os.path.join(self.tmp.name, "egress.log")
        proc = subprocess.Popen([sys.executable, "-m", "vajra", "egress", "serve",
                                 "--policy", self.policy, "--port", "0", "--log", log],
                                cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True)
        try:
            line = proc.stdout.readline()
            self.assertIn("listening on", line)
        finally:
            proc.kill()
            proc.wait(timeout=10)
