"""The egress log is the record of what the firewall blocked, so its write path is tested.

Two things have to hold and neither is visible on Linux by itself:

- a momentary refusal to open the file is retried, because that is what Windows does when
  two requests append at the same moment, and the request must not be served without its
  record;
- a refusal that does not clear is raised, because the handler turns it into a warning on
  the operator's stderr, and swallowing it here would leave the request unrecorded and
  silent.

The first is simulated by failing the open once; the second by failing it always.
"""

from __future__ import annotations

import builtins
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vajra.egress_proxy import append_log  # noqa: E402


class RefusingOpen:
    """A stand-in for open() that refuses the first `times` opens of one path."""

    def __init__(self, times, path):
        self.times = times
        self.path = path
        self.calls = 0
        self.real = builtins.open

    def __call__(self, file, *args, **kwargs):
        if os.fspath(file) == self.path:
            self.calls += 1
            if self.calls <= self.times:
                raise PermissionError(13, "another process is using this file")
        return self.real(file, *args, **kwargs)


class AppendLogTests(unittest.TestCase):
    def setUp(self):
        handle, self.log = tempfile.mkstemp(suffix=".log")
        os.close(handle)
        os.unlink(self.log)
        self.real_open = builtins.open

    def tearDown(self):
        builtins.open = self.real_open
        if os.path.exists(self.log):
            os.unlink(self.log)

    def lines(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log, encoding="utf-8") as fh:
            return [line for line in fh if line.strip()]

    def test_a_refused_open_is_retried_and_the_line_lands(self):
        """The Windows failure: one open refused, the request served, the record gone."""
        refusing = RefusingOpen(1, self.log)
        builtins.open = refusing
        append_log(self.log, {"action": "block", "rule": "secret_url"})
        builtins.open = self.real_open
        self.assertEqual(refusing.calls, 2, "the refused open was not retried")
        entries = self.lines()
        self.assertEqual(len(entries), 1, "the retry wrote no line: %r" % entries)
        self.assertEqual(json.loads(entries[0])["rule"], "secret_url")

    def test_a_refusal_that_does_not_clear_is_raised(self):
        """The caller reports it. Swallowing it would leave the request unrecorded."""
        builtins.open = RefusingOpen(99, self.log)
        with self.assertRaises(OSError):
            append_log(self.log, {"action": "block"})
        builtins.open = self.real_open
        self.assertEqual(self.lines(), [], "a failed write left a partial line behind")

    def test_each_line_is_one_whole_json_object_under_concurrency(self):
        """Many writers, one file: no line spliced into another and none lost."""
        import threading
        entries = [{"action": "block", "rule": "r%d" % i, "reason": "x" * 40}
                   for i in range(200)]

        def write(chunk):
            for entry in chunk:
                append_log(self.log, entry)

        threads = [threading.Thread(target=write, args=(entries[i::8],)) for i in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=20)
        lines = self.lines()
        self.assertEqual(len(lines), len(entries),
                         "%d line(s) for %d writes" % (len(lines), len(entries)))
        rules = sorted(json.loads(line)["rule"] for line in lines)
        self.assertEqual(rules, sorted(entry["rule"] for entry in entries))


if __name__ == "__main__":
    unittest.main()
