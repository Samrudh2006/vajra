"""A local enforcing proxy: HTTP forward proxy, CONNECT host gating, optional TLS interception.

Run it, point the agent's HTTP(S)_PROXY at it, and every plain-HTTP request is
inspected by vajra.egress before it leaves. CONNECT tunnels are allowed or refused
on hostname alone unless interception is turned on with `--intercept`, which
terminates the tunnel with a certificate this tool signs and decides the request
inside it too. Interception is off by default because it needs a CA the client
trusts, and that step is the operator's.

  vajra egress serve --port 8899 --policy policy.json
  vajra egress serve --port 8899 --policy policy.json --intercept ca/
"""

import http.client
import http.server
import json
import os
import socket
import socketserver
import signal
import ssl
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request

from .egress import redact, Policy, PolicyError, decide_for_request, policy_limits
from .intercept import CertAuthority, InterceptError


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Hand the redirect back instead of following it.

    Following it here meant the proxy fetched a host the policy had never decided on -
    an allowlisted host could redirect the agent anywhere - and the client never saw the
    status, the Location or the cookies set on the way.
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)

# Hop-by-hop headers belong to one connection, and the length is recomputed for the copy.
# A request body larger than this is refused rather than buffered: the proxy reads the
# whole body to scan it, and a client can send as much as it likes.
MAX_BODY = 32 * 1024 * 1024

# How long the proxy will wait for a body it has been promised. Without a limit, a client
# that sends half a chunked body and stops holds a handler thread for as long as it likes
# and never gets an answer.
BODY_READ_TIMEOUT = 30

_HOP = ("connection", "transfer-encoding", "content-length", "keep-alive",
        "proxy-connection")

# A response up to this size is read in one go; a larger one is copied through in pieces so the
# proxy never holds it. 256 KB is far below the memory that matters and above the size of the
# responses a request-level bench measures.
BUFFER_LIMIT = 256 * 1024


def _framing_length(values, transfer):
    """(length, problem): the body length, or why the framing cannot be trusted.

    Sent at a running proxy by hand: `Content-Length: 5, 5` reached int() as a ValueError and
    the client got a 502 that the log called an upstream error, though the upstream had not been
    asked anything; `Content-Length: -5` did the same through rfile.read. And two
    Content-Length headers with different values are the classic smuggling pair - this proxy
    would read one length and the origin the other - so the request is refused rather than
    guessed at.
    """
    if not values:
        return 0, None
    cleaned = [value.strip() for value in values]
    if len(set(cleaned)) > 1:
        return None, ("two Content-Length headers with different values (%s): the proxy and "
                      "the origin would frame the body differently"
                      % ", ".join(sorted(set(cleaned))))
    value = cleaned[0]
    if not value.isdigit():
        return None, ("Content-Length %r is not a single number, so the body cannot be framed"
                      % value)
    if "chunked" in transfer:
        return None, ("both Transfer-Encoding: chunked and Content-Length are present, so the "
                      "proxy and the origin would frame the body differently")
    return int(value), None


# One append at a time. Windows refuses the second of two opens of the same file made
# at the same moment, and the handler below catches that OSError, tells an stderr nobody
# may be reading, and answers the request anyway - so two requests arriving together
# could leave one of them out of the record. CI found it: "the log holds 3 line(s) for
# 4 requests" on a commit that touched no proxy code. The log is the record of what this
# firewall blocked, so it is the last thing that may go missing.
_LOG_LOCK = threading.Lock()


def append_log(log_path, entry):
    """Write one whole line, with the appends serialised and one retry on a failed open."""
    line = json.dumps(entry) + "\n"
    with _LOG_LOCK:
        try:
            with open(log_path, "a", encoding="utf-8") as fh:
                fh.write(line)
        except OSError:
            # A sharing violation is momentary: the other writer is closing. One retry
            # covers it, and a second failure is raised for the caller to report.
            with open(log_path, "a", encoding="utf-8") as fh:
                fh.write(line)


def make_handler(policy, log_path, policy_path=None, authority=None):
    def _policy_stamp(path):
        if not path:
            return None
        try:
            st = os.stat(path)
        except OSError:
            return None
        return (st.st_mtime_ns, st.st_size)

    # No history list here: it was one list for the whole server, shared by every
    # connection, so two clients running at once contributed halves to each other's
    # "secret split across requests" decision - and the trim raced. The history belongs to
    # a connection, so it lives on the handler.
    # The policy was read once, when the server started, and never again: an operator who
    # tightened it and watched nothing change had no way to know the process was still
    # deciding with the old rules.
    state = {"stamp": _policy_stamp(policy_path), "warned": None}

    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _reload_policy(self):
            nonlocal policy
            if not policy_path:
                return
            stamp = _policy_stamp(policy_path)
            if stamp is None or stamp == state["stamp"]:
                return
            state["stamp"] = stamp
            try:
                policy = Policy.load(policy_path)
            except (OSError, ValueError) as err:
                # ValueError covers both a policy that is not JSON and one whose fields are
                # the wrong shape: an exception here reached the client as an empty reply.
                # keep deciding with the policy that was read, and say so once: silently
                # falling back to anything else would change what is blocked
                if state["warned"] != str(err):
                    print("WARNING: the policy at %s changed and could not be read (%s); "
                          "this server is still running the previous policy"
                          % (policy_path, err), file=sys.stderr, flush=True)
                    state["warned"] = str(err)
                return
            state["warned"] = None
            print("policy reloaded from %s" % policy_path, file=sys.stderr, flush=True)

        server_version = "vajra-egress"
        # the default appends the interpreter version to every response
        sys_version = ""

        def version_string(self):
            return self.server_version

        def log_message(self, fmt, *args):
            pass

        def _record(self, method, url, headers, body, decision):
            # the log is a record of what was blocked, not a copy of the secret
            entry = {"method": method, "url": redact(url, policy), "action": decision["action"],
                     "rule": decision["rule"], "reason": decision["reason"]}
            note = getattr(self, "_host_note", "")
            if note:
                # The note quotes the Host header the client sent, and that header can carry
                # the password from a URL's authority: the URL was redacted and the note beside
                # it was not, so the log kept the password in the field next door.
                entry["note"] = redact(note, policy)
            try:
                append_log(log_path, entry)
            except OSError as exc:
                # a request that cannot be logged still gets its decision, but the operator
                # is told on every one: a firewall silently running without its record is
                # worse than one that says it cannot keep it
                print("WARNING: could not write the egress log at %s: %s"
                      % (log_path, exc.strerror or exc), file=sys.stderr, flush=True)

        def _body_timeout(self, method):
            decision = {"action": "block", "rule": "body", "host": "",
                        "reason": "the request body did not arrive within %d seconds"
                        % BODY_READ_TIMEOUT}
            self._record(method, self.path, {}, "", decision)
            payload = json.dumps({"blocked": True, "rule": decision["rule"],
                                  "reason": decision["reason"]}).encode()
            self.send_response(408)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            self.close_connection = True

        def _record_error(self, method, url, reason):
            entry = {"method": method, "url": redact(url, policy), "action": "error",
                     "rule": "upstream_error", "reason": reason}
            try:
                append_log(log_path, entry)
            except OSError as exc:
                print("WARNING: could not write the egress log at %s: %s"
                      % (log_path, exc.strerror or exc), file=sys.stderr, flush=True)

        def _deny(self, decision):
            payload = json.dumps({"blocked": True, "rule": decision["rule"],
                                  "reason": decision["reason"]}).encode()
            self.send_response(403)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def _handle(self, method):
            """The request path, with one guard around it.

            Ten defects tonight reached the client as an empty reply, because an exception
            inside the handler is caught by http.server, printed to stderr, and the
            connection closed - the client saw nothing at all. Whatever goes wrong, the
            client gets a status, the log gets a line, and the operator gets the traceback.
            """
            try:
                return self._handle_inner(method)
            except (ConnectionResetError, BrokenPipeError, ConnectionAbortedError):
                # The client hung up before its reply was written: a browser cancelling, a
                # scanner, a client that sent a request and left. The decision was already made
                # and recorded, so recording a second line here made one blocked request read as
                # one block plus one failure - `vajra egress log` counted both - and printed
                # ERROR for something the proxy had not got wrong.
                self.close_connection = True
                return
            except Exception as exc:
                try:
                    self._record_error(method, self.path, "proxy_error: %s: %s"
                                       % (type(exc).__name__, exc))
                except Exception:
                    pass
                print("ERROR: the proxy failed on %s %s: %s: %s"
                      % (method, self.path, type(exc).__name__, exc),
                      file=sys.stderr, flush=True)
                try:
                    payload = json.dumps({"error": "the proxy failed on this request: %s"
                                          % exc}).encode()
                    self.send_response(502)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                except Exception:
                    pass
                self.close_connection = True

        def _read_chunked(self):
            """The body of a chunked request, de-chunked, or None if it is malformed.

            A chunked upload used to arrive as no body at all: Content-Length is absent, so
            the proxy read nothing, stripped Transfer-Encoding as hop-by-hop and forwarded
            an empty POST. The client was told 200 and its data reached nobody.
            """
            data = bytearray()
            while True:
                line = self.rfile.readline(65536)
                if not line:
                    return None
                size_text = line.split(b";", 1)[0].strip()
                try:
                    size = int(size_text, 16)
                except ValueError:
                    return None
                if size == 0:
                    # the trailer section ends with a blank line
                    while True:
                        trailer = self.rfile.readline(65536)
                        if not trailer or trailer in (b"\r\n", b"\n"):
                            break
                    return bytes(data)
                if len(data) + size > MAX_BODY:
                    return None
                chunk = self.rfile.read(size)
                if len(chunk) != size:
                    return None
                data += chunk
                self.rfile.read(2)  # the CRLF after each chunk

        def _handle_inner(self, method):
            self._reload_policy()
            # Inside an intercepted tunnel the request line is in origin form - a path, not a
            # URL - so the decision function would have no host to look up. The authority the
            # tunnel was opened to is put back in front of it here, which is what makes the
            # request inside the tunnel go through the same rules as a plain one.
            tunnel = getattr(self, "_tunnel_authority", None)
            if tunnel and not self.path.lower().startswith(("http://", "https://")):
                self.path = tunnel + (self.path if self.path.startswith("/") else "/" + self.path)
            transfer = (self.headers.get("Transfer-Encoding") or "").lower()
            length, framing_problem = _framing_length(
                self.headers.get_all("Content-Length") or [], transfer)
            if framing_problem:
                decision = {"action": "block", "rule": "smuggling", "host": "",
                            "reason": framing_problem}
                self._record(method, self.path, {}, "", decision)
                self.close_connection = True
                return self._deny(decision)
            self.connection.settimeout(BODY_READ_TIMEOUT)
            if "chunked" in transfer:
                try:
                    chunked_body = self._read_chunked()
                except (socket.timeout, TimeoutError):
                    return self._body_timeout(method)
                if chunked_body is None:
                    decision = {"action": "block", "rule": "body", "host": "",
                                "reason": "the chunked request body could not be read, so it "
                                "could not be checked"}
                    self._record(method, self.path, {}, "", decision)
                    return self._deny(decision)
                raw = chunked_body
            elif length > MAX_BODY:
                # The cap only applied to chunked bodies, so a client could declare a
                # 10 GB Content-Length and have the proxy buffer it.
                decision = {"action": "block", "rule": "body", "host": "",
                            "reason": "the request body is %d bytes, over the %d-byte limit "
                            "this proxy will buffer to scan it" % (length, MAX_BODY)}
                self._record(method, self.path, {}, "", decision)
                self.close_connection = True
                return self._deny(decision)
            else:
                try:
                    raw = self.rfile.read(length) if length else b""
                except (socket.timeout, TimeoutError):
                    return self._body_timeout(method)
            # The body is scanned as text and forwarded as the bytes that arrived. Reading
            # it as UTF-8 and re-encoding sent every byte above 0x7f through U+FFFD, so a
            # binary upload came out of the proxy corrupted with no error anywhere.
            headers = dict(self.headers.items())
            # A proxied request names its destination twice: in the request line and in the
            # Host header. The policy decides on the request line, and the header is what the
            # upstream reads, so a request naming an allowed host in the line and a blocked
            # one in the header had the allowed server asked to serve the other site. The
            # header is rewritten to the authority that was decided on, and the original is
            # kept in the log so the mismatch is still visible there.
            parts = urllib.parse.urlsplit(self.path)
            # The authority of a URL can carry a password - http://user:pw@host/ - and this
            # value is written into the forwarded Host header. A Host header has no userinfo
            # field: the origin got "Host: user:pw@127.0.0.1:8080" and the password travelled
            # to the upstream inside a header nobody meant to put it in.
            authority = (parts.netloc or "").rsplit("@", 1)[-1]
            header_host = ""
            for name, value in headers.items():
                if name.lower() == "host":
                    header_host = value or ""
            if authority and not header_host:
                # A proxy is addressed in absolute form, and HTTP/1.0 clients often send no
                # Host at all. Forwarded without one, an HTTP/1.1 request is refused by the
                # origin (400) and the client sees a failure the egress log called "allow".
                headers["Host"] = authority
                self._host_note = "Host header added from the request line: %r" % authority
            elif authority and header_host.strip().lower() != authority.lower():
                for name in list(headers):
                    if name.lower() == "host":
                        headers[name] = authority
                self._host_note = "Host header %r rewritten to %r" % (header_host, authority)
            else:
                self._host_note = ""
            history = getattr(self, "_history", None)
            if history is None:
                history = self._history = []
            decision, body = decide_for_request(policy, method, self.path, headers, raw, history)
            self._record(method, self.path, headers, body, decision)
            if decision["action"] == "block":
                return self._deny(decision)
            history.append(self.path + body)
            del history[:-8]
            try:
                # The request is forwarded with the client's own headers and no additions.
                # urllib sends "User-Agent: Python-urllib/3.10" for a client that sent none,
                # which announces this firewall to every destination and can change what the
                # destination answers; http.client sends exactly what it is given.
                parts = urllib.parse.urlsplit(self.path)
                connect = (http.client.HTTPSConnection if parts.scheme == "https"
                           else http.client.HTTPConnection)
                conn = connect(parts.hostname, parts.port, timeout=60)
                try:
                    target = parts.path or "/"
                    if parts.query:
                        target += "?" + parts.query
                    conn.putrequest(method, target, skip_host=True, skip_accept_encoding=True)
                    for name, value in headers.items():
                        if name.lower() in _HOP:
                            continue
                        conn.putheader(name, value)
                    if raw:
                        conn.putheader("Content-Length", str(len(raw)))
                    conn.endheaders(raw or None)
                    resp = conn.getresponse()
                    # a 3xx, 4xx or 5xx is the upstream's answer, not this proxy's failure:
                    # forward its status, its headers and its body as they are
                    # send_response() would add this proxy's own Server and Date, so the
                    # origin's were dropped and a client reading Date for caching, or
                    # Server for what answered it, got the proxy's answer instead. The
                    # status line goes out bare and the origin's headers travel through.
                    self.send_response_only(resp.status)
                    for name, value in resp.getheaders():
                        if name.lower() in _HOP:
                            continue
                        self.send_header(name, value)
                    # The origin's own length is passed on and the body is copied in pieces. This
                    # proxy used to read the whole response into memory before writing any of it:
                    # a 50 MB download cost 69 MB of resident memory, and an agent fetching a
                    # model or a dataset through the firewall would have held all of it at once.
                    # An origin that sent no length (chunked) leaves the client to read to the end
                    # of a connection this proxy closes.
                    # A small response is cheaper to read and write in one go; a large one must
                    # not be held at all. Measured with the 300-request bench on this machine:
                    # streaming everything cost 0.014 ms more per small response, so the small
                    # case keeps the single read and the large case streams.
                    length = resp.getheader("Content-Length")
                    if length is not None and length.isdigit() and int(length) <= BUFFER_LIMIT:
                        data = resp.read()
                        self.send_header("Content-Length", str(len(data)))
                        self.end_headers()
                        self.wfile.write(data)
                    else:
                        if length is not None:
                            self.send_header("Content-Length", length)
                        else:
                            self.close_connection = True
                        self.end_headers()
                        while True:
                            chunk = resp.read(65536)
                            if not chunk:
                                break
                            self.wfile.write(chunk)
                        self.wfile.flush()
                finally:
                    conn.close()
            except Exception as exc:
                # The log said "allow" and nothing else, so a request that never reached
                # anything read exactly like one that did.
                self._record_error(method, self.path, "upstream_error: %s" % exc)
                msg = ("upstream error: %s" % exc).encode()
                self.send_response(502)
                self.send_header("Content-Length", str(len(msg)))
                self.end_headers()
                self.wfile.write(msg)

        def _intercept_tunnel(self, authority, host, port):
            """Terminate the tunnel, then decide each request inside it.

            The tunnel used to be relayed unopened, so the hostname was the whole check: a
            request to an allowlisted host could carry any URL, any header and any body past a
            firewall whose log line said "allow". Here the tunnel is terminated with a
            certificate minted for that host, and each request inside it goes through the same
            handler a plain-HTTP request does - so the URL, the headers and the body are all
            decided, and the log records what was decided.
            """
            self.wfile.flush()
            try:
                context = authority.context_for(host)
            except InterceptError as exc:
                self._record_error("CONNECT", self.path, "interception: %s" % exc)
                self.close_connection = True
                return
            try:
                tunnel = context.wrap_socket(self.connection, server_side=True)
            except (ssl.SSLError, OSError) as exc:
                # A client that does not trust the CA gets a handshake failure, and the log
                # has to say so: the request never reached the rules, and a silent close
                # would read as a network fault.
                self._record_error("CONNECT", self.path,
                                   "tls handshake failed inside the tunnel: %s" % exc)
                self.close_connection = True
                return
            self.connection = tunnel
            self.rfile = tunnel.makefile("rb", -1)
            self.wfile = tunnel.makefile("wb", 0)
            self._tunnel_authority = "https://%s:%d" % (host, port)
            try:
                while True:
                    self.close_connection = False
                    self.handle_one_request()
                    if self.close_connection:
                        break
            finally:
                self.close_connection = True

        def do_GET(self):
            self._handle("GET")

        def do_POST(self):
            self._handle("POST")

        def do_PUT(self):
            self._handle("PUT")

        def do_DELETE(self):
            self._handle("DELETE")

        def do_HEAD(self):
            self._handle("HEAD")

        def do_PATCH(self):
            self._handle("PATCH")

        def do_OPTIONS(self):
            self._handle("OPTIONS")

        def do_TRACE(self):
            # TRACE echoes the request back, which is the cross-site tracing vector. The refusal
            # is a rule in the decision function now, so the CLI and the page refuse it too; this
            # method only routes the request through the path every other method takes.
            self._handle("TRACE")

        def do_CONNECT(self):
            self._reload_policy()
            if getattr(self, "_tunnel_authority", None):
                # A CONNECT sent inside an intercepted tunnel would open a connection that is
                # relayed unopened - the exact hole interception exists to close, reachable by
                # a client that nests one. Refused, and recorded as its own rule so the log
                # says why rather than reading like a host-level block.
                decision = {"action": "block", "rule": "nested_connect", "host": "",
                            "reason": "a CONNECT inside an intercepted tunnel would be relayed "
                                      "unread, so this proxy refuses to nest one"}
                self._record("CONNECT", self.path, {}, "", decision)
                return self._deny(decision)
            host, _, port_text = self.path.partition(":")
            host = (host or "").lower()
            try:
                port = int(port_text or 443)
                if not 0 < port < 65536:
                    raise ValueError(port)
            except ValueError:
                # This used to raise out of the handler: the client got a dropped socket
                # with no status line at all, so "CONNECT host:abc" looked like a dead proxy.
                msg = ("bad CONNECT target %r: the authority must be host:port with a "
                       "numeric port" % self.path).encode()
                self.send_response(400)
                self.send_header("Content-Length", str(len(msg)))
                self.end_headers()
                self.wfile.write(msg)
                return
            # The port travels into the decision: it used to be dropped, so the host gate
            # passed a tunnel to any port on an allowlisted host and allowed_ports only ever
            # applied to plain HTTP.
            decision, _body = decide_for_request(policy, "CONNECT",
                                                 "https://%s:%d/" % (host, port))
            self._record("CONNECT", self.path, {}, "", decision)
            if decision["action"] == "block":
                return self._deny(decision)
            # "200 Connection established" and then closing was a tunnel that was never
            # opened: the client sent its TLS hello into a socket that was already gone.
            # The tunnel is relayed now, unopened, which is what host-level inspection
            # means - the decision above is the whole check, and the bytes pass through.
            try:
                upstream = socket.create_connection((host, port), timeout=30)
            except OSError as exc:
                msg = ("upstream error: %s" % exc).encode()
                self.send_response(502)
                self.send_header("Content-Length", str(len(msg)))
                self.end_headers()
                self.wfile.write(msg)
                return
            self.send_response(200, "Connection established")
            self.end_headers()
            if authority is not None:
                return self._intercept_tunnel(authority, host, port)

            def pump(src, dst):
                try:
                    while True:
                        chunk = src.recv(65536)
                        if not chunk:
                            break
                        dst.sendall(chunk)
                except OSError:
                    pass
                finally:
                    try:
                        dst.shutdown(socket.SHUT_WR)
                    except OSError:
                        pass

            threading.Thread(target=pump, args=(upstream, self.connection),
                             daemon=True).start()
            pump(self.connection, upstream)
            upstream.close()
            self.close_connection = True

    return Handler


class ThreadedServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def server_bind(self):
        """Bind the socket without the reverse DNS lookup http.server does here.

        HTTPServer.server_bind calls socket.getfqdn(host) before the server can announce its
        address, which is a resolver round trip on a socket that is always a loopback address in
        this tool. On a machine whose resolver is slow or unreachable that is time spent before
        the proxy says where it is listening, for a name nothing here reads: this handler never
        uses server_name, and CGI is not part of this server.
        """
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = host
        self.server_port = port


def serve(policy_path, port=8899, log_path=None, intercept=None):
    try:
        try:
            policy = Policy.load(policy_path)
        except PolicyError as err:
            sys.exit("%s: %s" % (policy_path, err))
    except OSError as err:
        print("cannot read the policy at %s: %s - refusing to start, because a server with "
              "no policy allows every host" % (policy_path, err.strerror or err),
              file=sys.stderr)
        return 2
    log_path = log_path or os.path.join(os.getcwd(), "egress.log")
    # the log is appended to on every request, so pointing it at the policy or at the secrets
    # file mangles the file this server was configured from
    for label, other in (("the policy", policy_path),
                         ("the secrets file", getattr(policy, "secrets_file", None))):
        if other and os.path.realpath(log_path) == os.path.realpath(other):
            print("the log at %s is %s - every request appends a line to the log, so the "
                  "server would overwrite the file it was configured from; give the log a "
                  "path of its own" % (log_path, label), file=sys.stderr)
            return 2
    # The log is the record of what this firewall blocked. Starting without one used to
    # succeed, print the path it would use, and then fail every request with an empty
    # reply: the client got nothing at all and the operator was told nothing.
    if policy.secrets_file_missing:
        print("WARNING: the policy names a secrets file at %s, which is not there, so the "
              "secret rules cannot fire" % policy.secrets_file, file=sys.stderr, flush=True)
    # `check` has always printed what the policy can and cannot decide; `serve` did not, so a
    # policy with no allowlist started an open proxy that said only "listening" - the one
    # sentence an operator most needs is the one that was missing.
    for sentence in policy_limits(policy):
        print("WARNING: " + sentence, file=sys.stderr, flush=True)
    try:
        with open(log_path, "a", encoding="utf-8"):
            pass
    except OSError as exc:
        print("cannot write the egress log at %s: %s - refusing to start, because the log "
              "is the record of what was blocked" % (log_path, exc.strerror or exc),
              file=sys.stderr)
        return 2
    # The CA is built before the socket is bound: a mode that starts listening and only then
    # discovers it cannot mint a certificate would answer CONNECT with a 200 and then close,
    # which is exactly the tunnel-that-was-never-opened failure this file already has a
    # comment about.
    authority = None
    if intercept:
        try:
            authority = CertAuthority(intercept)
        except InterceptError as err:
            print("cannot intercept TLS: %s" % err, file=sys.stderr)
            return 2
    server = ThreadedServer(("127.0.0.1", port), make_handler(policy, log_path,
                                                              policy_path=policy_path,
                                                              authority=authority))
    if authority is not None:
        print("TLS interception is on: every CONNECT tunnel is terminated with a certificate "
              "signed by %s, so every client of this proxy has to trust that certificate, and "
              "the request inside the tunnel is decided by the same policy as a plain one"
              % authority.cert, flush=True)
    # the bound port, not the one that was asked for: with --port 0 the OS picks one, and
    # a message naming 0 leaves the caller with no address to connect to
    print("vajra egress listening on http://127.0.0.1:%d (log %s)"
          % (server.server_address[1], log_path), flush=True)
    # A proxy stopped with SIGTERM has to leave nothing behind. Python runs its atexit handlers on
    # KeyboardInterrupt but not on SIGTERM, whose default action ends the process outright - so the
    # certificate work directory the interception authority made stayed in /tmp for every proxy a
    # test or a service manager stopped, three per test run (measured 2027-01-02). Turning SIGTERM
    # into SystemExit is what lets the cleanup run, and it is also what a service manager expects:
    # the process asked to stop, stops.
    def _stop(signum, frame):
        raise SystemExit(0)

    try:
        signal.signal(signal.SIGTERM, _stop)
    except (ValueError, OSError):
        pass          # not the main thread, or a platform without it: nothing to install
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("stopped", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(serve(sys.argv[1] if len(sys.argv) > 1 else None))
