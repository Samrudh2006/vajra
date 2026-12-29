"""The proxy log is readable back, and an unreadable line is named rather than dropped.

`vajra egress serve` writes one JSON line per decision and nothing in the tool read that
file until now, so an operator had a wall of JSONL and no answer to "what did it block".
These tests hold the summary to the two things that make it trustworthy: every count comes
from a line that parsed, and a line that did not parse is counted and named.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vajra import egress_log  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

LINES = [
    {"method": "GET", "url": "https://evil.example/x", "action": "block",
     "rule": "host_not_allowed", "reason": "not on the allowlist"},
    {"method": "GET", "url": "https://api.github.com/user?token=REDACTED", "action": "block",
     "rule": "secret_url", "reason": "credential"},
    {"method": "GET", "url": "https://api.github.com/user?page=2", "action": "allow",
     "rule": "allow", "reason": "no signal"},
    {"method": "CONNECT", "url": "https://api.github.com:443/", "action": "block",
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


if __name__ == "__main__":
    unittest.main()
