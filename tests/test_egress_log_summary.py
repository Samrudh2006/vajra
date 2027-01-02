"""The proxy log is readable back, and an unreadable line is named rather than dropped.

`vajra egress serve` writes one JSON line per decision and nothing in the tool read that
file until now, so an operator had a wall of JSONL and no answer to "what did it block".
These tests hold the summary to the two things that make it trustworthy: every count comes
from a line that parsed, and a line that did not parse is counted and named.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vajra import egress_log  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from temp_root import mkcase  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

LINES = [
    {"method": "GET", "url": "https://evil.example/x", "action": "block",
     "rule": "host_not_allowed", "reason": "not on the allowlist"},
    {"method": "GET", "url": "https://api.github.com/user?token=REDACTED", "action": "block",
     "rule": "secret_url", "reason": "credential"},
    {"method": "GET", "url": "https://api.github.com/user?page=2", "action": "allow",
     "rule": "allow", "reason": "no signal"},
    # the shape serve actually writes for a tunnel: host:port, no scheme
    {"method": "CONNECT", "url": "api.github.com:443", "action": "block",
     "rule": "host_not_allowed", "reason": "not on the allowlist"},
]


def text_of(entries, extra=()):
    return "\n".join([json.dumps(entry) for entry in entries] + list(extra)) + "\n"


class SummaryTests(unittest.TestCase):
    def test_every_count_comes_from_a_parsed_line(self):
        summary = egress_log.summarise(text_of(LINES))
        self.assertEqual(summary["decisions"], 4)
        self.assertEqual(summary["by_action"], {"block": 3, "allow": 1})
        self.assertEqual(summary["by_rule"], {"host_not_allowed": 2, "secret_url": 1,
                                              "allow": 1})

    def test_hosts_are_read_from_the_redacted_url(self):
        """The log carries no host field; the host comes out of the URL it does carry.

        A CONNECT line names host:port, and counting that as a separate host splits one
        host's answer in two - the first version of this did exactly that.
        """
        summary = egress_log.summarise(text_of(LINES))
        self.assertEqual(summary["hosts"], {"api.github.com": 3, "evil.example": 1})
        self.assertEqual(summary["blocked_hosts"], {"api.github.com": 2, "evil.example": 1})

    def test_an_unreadable_line_is_counted_and_named(self):
        """Silently skipping it would make the totals a claim the log cannot support."""
        summary = egress_log.summarise(text_of(LINES, extra=["not json at all"]))
        self.assertEqual(summary["decisions"], 4, "a bad line was counted as a decision")
        self.assertEqual(summary["malformed_lines"], [5])
        rendered = "\n".join(egress_log.format_summary(summary))
        self.assertIn("1 line(s) could not be read: 5", rendered)
        self.assertIn("the totals above are of the lines that could", rendered)

    def test_json_that_is_not_an_object_is_unreadable_too(self):
        summary = egress_log.summarise(text_of([], extra=['["a list"]']))
        self.assertEqual(summary["decisions"], 0)
        self.assertEqual(summary["malformed_lines"], [1])

    def test_an_empty_log_says_so(self):
        rendered = "\n".join(egress_log.format_summary(egress_log.summarise("")))
        self.assertIn("no decisions in this log", rendered)

    def test_the_command_reads_a_log_and_reports_the_same_counts(self):
        """The summary above is only useful if `vajra egress log` is wired to it."""
        handle, path = tempfile.mkstemp(suffix=".log")
        with os.fdopen(handle, "w", encoding="utf-8") as fh:
            fh.write(text_of(LINES))
        try:
            proc = subprocess.run(
                [sys.executable, "-m", "vajra", "egress", "log", "--log", path, "--json"],
                cwd=ROOT, capture_output=True, text=True, timeout=120)
            plain = subprocess.run(
                [sys.executable, "-m", "vajra", "egress", "log", "--log", path],
                cwd=ROOT, capture_output=True, text=True, timeout=120)
        finally:
            os.unlink(path)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        summary = json.loads(proc.stdout)
        self.assertEqual(summary["decisions"], 4)
        self.assertEqual(summary["by_action"], {"block": 3, "allow": 1})
        self.assertEqual(plain.returncode, 0, plain.stderr)
        self.assertIn("4 decision(s)", plain.stdout)

    def test_a_missing_log_is_an_error_not_an_empty_summary(self):
        """An empty summary for a path that does not exist would read as 'nothing happened'."""
        proc = subprocess.run(
            [sys.executable, "-m", "vajra", "egress", "log", "--log",
             os.path.join(tempfile.gettempdir(), "vajra-no-such-log.log")],
            cwd=ROOT, capture_output=True, text=True, timeout=120)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("cannot read the log at", proc.stderr)

    def test_a_tunnel_is_counted_apart_from_the_requests_inside_it(self):
        """With interception on, one HTTPS request is two decisions, and the total says so.

        A reader takes the decision count for the traffic. After interception every HTTPS
        request is a CONNECT decision plus the decision on the request inside the tunnel, so
        the count doubled without the number of requests changing.
        """
        text = "\n".join(json.dumps(entry) for entry in (
            {"method": "CONNECT", "url": "api.example:443", "action": "allow",
             "rule": "allow"},
            {"method": "GET", "url": "https://api.example/one", "action": "allow",
             "rule": "allow"},
        ))
        summary = egress_log.summarise(text)
        self.assertEqual(summary["decisions"], 2)
        self.assertEqual(summary["tunnels"], 1)
        lines = egress_log.format_summary(summary)
        self.assertIn("1 of them CONNECT tunnel(s)", lines[1])
        self.assertIn("not the number of requests", lines[1])

    def test_the_summary_reads_the_log_serve_actually_writes(self):
        """The fixtures above are my idea of the log. This is the log.

        Read against real output, the tunnel line - "host:port" with no scheme - fell out
        of the host counts entirely, because the code looked for "://". A hand-written
        fixture cannot find that; a server can.
        """
        import re
        import socket

        policy = {"allow": ["127.0.0.1"], "block_unknown_hosts": True,
                  "block_ip_literals": False, "allowed_ports": [80, 443],
                  "secrets": ["DEMO-SECRET-0000-1111-2222-3333"]}
        # A directory of its own, not mkstemp: on Windows the handle mkstemp returns keeps
        # the file open, and unlinking it raises WinError 32 - which is how this test
        # failed its first Windows run, before it had read a single line of the log.
        workdir = mkcase()
        policy_path = os.path.join(workdir, "policy.json")
        log_path = os.path.join(workdir, "egress.log")
        with open(policy_path, "w", encoding="utf-8") as fh:
            json.dump(policy, fh)
        proc = subprocess.Popen(
            [sys.executable, "-m", "vajra", "egress", "serve", "--port", "0",
             "--policy", policy_path, "--log", log_path],
            cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            announced = proc.stdout.readline()
            port = int(re.search(r"127\.0\.0\.1:(\d+)", announced).group(1))
            with socket.create_connection(("127.0.0.1", port), timeout=10) as sock:
                sock.sendall(("GET http://evil.example/x?token=DEMO-SECRET-0000-1111-2222-3333 "
                              "HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n")
                             .encode())
                while sock.recv(4096):
                    pass
            with socket.create_connection(("127.0.0.1", port), timeout=10) as sock:
                sock.sendall(b"CONNECT evil.example:443 HTTP/1.1\r\n"
                             b"Host: evil.example:443\r\n\r\n")
                sock.recv(200)
        finally:
            proc.terminate()
            proc.wait(timeout=20)
        try:
            with open(log_path, encoding="utf-8") as fh:
                summary = egress_log.summarise(fh.read())
        finally:
            shutil.rmtree(workdir, ignore_errors=True)
        self.assertEqual(summary["decisions"], 2)
        self.assertEqual(summary["by_action"], {"block": 2})
        self.assertEqual(summary["blocked_hosts"], {"evil.example": 2},
                         "a tunnel was dropped from the host counts: %r"
                         % (summary["blocked_hosts"],))


if __name__ == "__main__":
    unittest.main()
