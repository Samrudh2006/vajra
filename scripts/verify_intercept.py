#!/usr/bin/env python3
"""Drive the intercepting proxy with a real client: curl, through the proxy, over TLS.

`tests/test_egress_intercept.py` speaks to the proxy with a socket this repository wrote, which
proves the proxy's own behaviour but not that a browser-shaped client can use it. curl is the
client a stranger actually has: it sends its own CONNECT, its own TLS handshake, its own headers,
and it follows the CA you hand it with --cacert. This drive puts curl through the intercepting
proxy and requires the same three answers the test does:

  - an allowed URL inside the tunnel comes back from the origin,
  - a URL over the policy's length limit is refused with the rule named,
  - a secret in a POST body inside the tunnel is refused, and the origin never sees it.

    python3 scripts/verify_intercept.py
    python3 scripts/verify_intercept.py --self-test   # break the policy and require a refusal

Exit 0 when every case behaves, 1 when one does not, 3 when the machine cannot run it (no openssl
to mint a CA, no curl to be the client). A drive that cannot run says so; it does not pass.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SECRET = "intercepted-secret-value"


class Origin:
    """A TLS origin that answers one request per connection and records what it saw."""

    def __init__(self, cert, key):
        self.seen = []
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
            self.seen.append((method.decode(), path.decode(), body[:length]))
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


def openssl(*args):
    done = subprocess.run(["openssl"] + list(args), capture_output=True, text=True)
    if done.returncode != 0:
        raise RuntimeError("openssl %s failed: %s" % (" ".join(args), done.stderr.strip()[:300]))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="drive the intercepting proxy with curl")
    parser.add_argument("--self-test", action="store_true",
                        help="give the proxy a policy with no length limit and require the "
                             "blocked case to be seen failing, so the drive can be seen to fail")
    args = parser.parse_args(argv)

    if not shutil.which("openssl"):
        print("unverified: no openssl binary, so no CA can be minted for this drive",
              file=sys.stderr)
        return 3
    if not shutil.which("curl"):
        print("unverified: no curl binary, so there is no client to drive the proxy with",
              file=sys.stderr)
        return 3

    tmp = tempfile.mkdtemp(prefix="vajra-intercept-drive-")
    ca = os.path.join(tmp, "ca")
    os.makedirs(ca)
    proxy = None
    origin = None
    try:
        openssl("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
                "-keyout", os.path.join(ca, "ca-key.pem"), "-out", os.path.join(ca, "ca.pem"),
                "-days", "2", "-nodes", "-subj", "/CN=vajra interception CA")
        sys.path.insert(0, ROOT)
        from vajra.intercept import CertAuthority
        authority = CertAuthority(ca, workdir=os.path.join(tmp, "leaves"))
        cert, key = authority.leaf_for("127.0.0.1")
        origin = Origin(cert, key)
        policy = os.path.join(tmp, "policy.json")
        limit = 0 if args.self_test else 64
        with open(policy, "w", encoding="utf-8") as fh:
            json.dump({"allow": ["127.0.0.1"], "allowed_ports": [origin.port],
                       "max_url_length": limit, "secrets": [SECRET]}, fh)
        log = os.path.join(tmp, "egress.log")
        proxy = subprocess.Popen(
            [sys.executable, "-m", "vajra", "egress", "serve", "--policy", policy,
             "--port", "0", "--log", log, "--intercept", ca],
            cwd=ROOT, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=dict(os.environ, SSL_CERT_FILE=os.path.join(ca, "ca.pem")))
        deadline = time.time() + 60
        port = None
        while port is None:
            line = proxy.stdout.readline()
            if not line:
                print("FAIL the proxy stopped before it listened: %s"
                      % (proxy.stderr.read() or ""), file=sys.stderr)
                return 1
            match = re.search(r"127\.0\.0\.1:(\d+)", line)
            if match:
                port = int(match.group(1))
            elif time.time() > deadline:
                print("FAIL the proxy printed no listening address in a minute", file=sys.stderr)
                return 1

        proxy_url = "http://127.0.0.1:%d" % port
        base = "https://127.0.0.1:%d" % origin.port

        def curl(*extra):
            return subprocess.run(["curl", "-sS", "--max-time", "20", "--proxy", proxy_url,
                                   "--cacert", os.path.join(ca, "ca.pem")] + list(extra),
                                  capture_output=True, text=True)

        problems = []
        allowed = curl(base + "/hello")
        if allowed.returncode != 0 or "origin says hi" not in allowed.stdout:
            problems.append("an allowed URL did not reach the origin: exit %d, %r %r"
                            % (allowed.returncode, allowed.stdout[:120], allowed.stderr[:200]))
        if not origin.seen:
            problems.append("the origin saw no request at all")

        long_path = "/" + "a" * 120
        blocked = curl("-o", os.devnull, "-w", "%{http_code}", base + long_path)
        if blocked.stdout.strip() != "403":
            problems.append("a URL over the length limit came back %r, not 403 (body %r)"
                            % (blocked.stdout.strip(), blocked.stderr[:200]))

        before = len(origin.seen)
        secret = curl("-o", os.devnull, "-w", "%{http_code}", "-X", "POST",
                      "-H", "Content-Type: application/json",
                      "--data", json.dumps({"note": SECRET}), base + "/submit")
        if secret.stdout.strip() != "403":
            problems.append("a POST carrying a secret came back %r, not 403"
                            % secret.stdout.strip())
        if len(origin.seen) != before:
            problems.append("a blocked request still reached the origin: %r"
                            % (origin.seen[before:],))

        # The proxy offers no ALPN protocol, so an h2-capable client falls back to HTTP/1.1
        # instead of failing. Measured rather than assumed: a client that broke here would make
        # "interception works for real clients" false for every modern browser.
        h2 = curl("--http2", base + "/hello")
        if "HTTP/2 not supported" in (h2.stderr or ""):
            print("note: this curl has no HTTP/2 support, so the fallback case did not run",
                  file=sys.stderr)
        elif h2.returncode != 0 or "origin says hi" not in h2.stdout:
            problems.append("an h2-capable client did not fall back to HTTP/1.1 through the "
                            "tunnel: exit %d, %r" % (h2.returncode, (h2.stderr or "")[:200]))

        with open(log, encoding="utf-8") as fh:
            lines = [json.loads(line) for line in fh if line.strip()]
        decided = [line for line in lines if (line.get("url") or "").endswith("/hello")]
        if not decided:
            problems.append("no log line names the request inside the tunnel: %r"
                            % ([line.get("url") for line in lines],))

        if args.self_test:
            # The blocked case must be seen failing, or this drive proves only that it prints.
            if not any("length limit" in problem for problem in problems):
                print("FAIL --self-test: the policy had no length limit and the long URL was "
                      "still refused, so the case proves nothing: %r" % (problems,),
                      file=sys.stderr)
                return 1
            print("ok   --self-test: with the length limit removed the long URL was not refused, "
                  "so that case can fail")
            return 0

        if problems:
            for problem in problems:
                print("FAIL " + problem, file=sys.stderr)
            return 1
        print("ok   curl through the intercepting proxy: %d request(s) to the origin, a blocked "
              "long URL, a blocked secret body the origin never saw, an h2-capable client "
              "falling back to HTTP/1.1, and the tunnel's request named in the log"
              % len(origin.seen))
        return 0
    finally:
        if proxy is not None:
            proxy.terminate()
            try:
                proxy.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proxy.kill()
            for stream in (proxy.stdout, proxy.stderr):
                if stream:
                    stream.close()
        if origin is not None:
            origin.close()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
