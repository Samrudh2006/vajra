"""One reader for an HTTP reply inside a test, so a test ends when the reply ends.

The proxy tests read until the socket went quiet and treated a five-second timeout as the end
of the reply. A reply that keeps the connection open therefore cost five seconds after it had
already arrived - twice in `test_egress_redaction` and once in `test_egress_framing` - and every
test in those classes also paid half a second per server at teardown, because `serve_forever`
polls its shutdown flag once a second by default.

`read_response` stops at the end of the message: the headers, then the body that
Content-Length declares, or the close for a reply that declares no length. The idle timeout is
a backstop for a reply that never ends, not the signal that the reply is over. A test that gets
a short body still fails on its own assertions rather than passing quietly.

Not a test module - the name does not start with `test_`, so discovery leaves it alone.
"""

from __future__ import annotations

import socket
import threading


def serve_in_background(server):
    """Serve until shutdown, checking the flag often enough that teardown is not a wait."""
    thread = threading.Thread(target=server.serve_forever,
                              kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    return thread


def read_response(sock, idle_timeout=1.0):
    """Return the one HTTP reply on this socket, headers and declared body."""
    sock.settimeout(idle_timeout)
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = sock.recv(4096)
        if not chunk:
            return data
        data += chunk
    head, _, body = data.partition(b"\r\n\r\n")
    length = None
    for line in head.split(b"\r\n")[1:]:
        name, _, value = line.partition(b":")
        if name.strip().lower() == b"content-length":
            try:
                length = int(value.strip())
            except ValueError:
                length = None
    if length is None:
        # No declared length: the reply ends when the connection does.
        while True:
            try:
                chunk = sock.recv(4096)
            except socket.timeout:
                break
            if not chunk:
                break
            body += chunk
        return head + b"\r\n\r\n" + body
    while len(body) < length:
        chunk = sock.recv(4096)
        if not chunk:
            break
        body += chunk
    return head + b"\r\n\r\n" + body
