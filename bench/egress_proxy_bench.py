#!/usr/bin/env python3
"""What the proxy adds to a request, measured end to end.

The 0.078 ms figure is the decision function alone. A request through `vajra egress
serve` also pays for an accept, a header parse, a log append and a forwarded connection,
and the landing page says the layer "can sit in front of an app without slowing it" - a
claim about the server, not about the function. This measures the server: the same
request to the same upstream, once direct and once through the proxy, alternating so a
slow minute cannot land on one side only.

Loopback, one machine, no TLS. That is the floor the proxy adds, not what it adds over
the internet, and the number says which.

    python3 bench/egress_proxy_bench.py [--requests N] [--write]
"""

from __future__ import annotations

import argparse
import http.server
import json
import os
import socket
import statistics
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from vajra.egress import Policy  # noqa: E402
from vajra.egress_proxy import ThreadedServer, make_handler  # noqa: E402

OUT = os.path.join(ROOT, "bench", "results", "proxy_overhead.json")


class Upstream(http.server.BaseHTTPRequestHandler):
    """A small origin: one 200 with a short JSON body, and no log noise."""

    protocol_version = "HTTP/1.1"

    def do_GET(self):  # noqa: N802 - http.server's naming
        body = b'{"ok": true, "seen": "/small"}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def one_request(port, path="/small"):
    """Send one request and read to close. Returns milliseconds."""
    started = time.perf_counter()
    with socket.create_connection(("127.0.0.1", port), timeout=10) as sock:
        sock.sendall(("GET %s HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n"
                      % path).encode())
        data = b""
        while True:
            chunk = sock.recv(4096)
            if not chunk:
                break
            data += chunk
    elapsed = (time.perf_counter() - started) * 1000.0
    if b" 200 " not in data.split(b"\r\n")[0]:
        raise SystemExit("a request did not come back 200: %r" % data[:200])
    return elapsed


def start(server):
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server.server_address[1]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--requests", type=int, default=200)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()

    upstream = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
    upstream.server_version = "bench-upstream"
    upstream_port = start(upstream)

    handle, log_path = tempfile.mkstemp(suffix=".log")
    os.close(handle)
    os.unlink(log_path)
    policy = Policy({
        "allow": ["127.0.0.1"],
        "block_unknown_hosts": True,
        # the upstream is a loopback literal, which the shipped example blocks on purpose
        "block_ip_literals": False,
        "block_metadata": True,
        "allowed_ports": [upstream_port],
    })
    proxy = ThreadedServer(("127.0.0.1", 0),
                           make_handler(policy, log_path))
    proxy_port = start(proxy)

    direct, through = [], []
    try:
        # one warm-up each, so connection setup and first-request costs are not the number
        one_request(upstream_port)
        one_request(proxy_port, "http://127.0.0.1:%d/small" % upstream_port)
        for _ in range(args.requests):
            direct.append(one_request(upstream_port))
            through.append(one_request(proxy_port,
                                       "http://127.0.0.1:%d/small" % upstream_port))
    finally:
        proxy.shutdown()
        upstream.shutdown()
        if os.path.exists(log_path):
            os.unlink(log_path)

    added = [b - a for a, b in zip(direct, through)]

    def p95(values):
        ordered = sorted(values)
        return ordered[min(len(ordered) - 1, int(round(0.95 * (len(ordered) - 1))))]

    result = {
        "kind": "latency",
        "requests": args.requests,
        "direct_ms_p50": round(statistics.median(direct), 3),
        "direct_ms_max": round(max(direct), 3),
        "through_proxy_ms_p50": round(statistics.median(through), 3),
        "through_proxy_ms_max": round(max(through), 3),
        "added_ms_p50": round(statistics.median(added), 3),
        "added_ms_p95": round(p95(added), 3),
        "added_ms_max": round(max(added), 3),
        "note": ("loopback, one process, no TLS: the proxy's own cost per request, not the "
                 "cost over a network"),
    }

    print("requests: %d, alternating direct and through the proxy" % args.requests)
    print("  direct        p50 %.3f ms, max %.3f ms" % (result["direct_ms_p50"],
                                                        result["direct_ms_max"]))
    print("  through proxy p50 %.3f ms, max %.3f ms" % (result["through_proxy_ms_p50"],
                                                        result["through_proxy_ms_max"]))
    print("  added by the proxy: p50 %.3f ms, p95 %.3f ms, max %.3f ms"
          % (result["added_ms_p50"], result["added_ms_p95"], result["added_ms_max"]))
    if args.write:
        with open(OUT, "w", encoding="utf-8") as fh:
            json.dump(result, fh, indent=1)
            fh.write("\n")
        print("wrote %s" % os.path.relpath(OUT, ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
