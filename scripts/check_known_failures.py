#!/usr/bin/env python3
"""A "known failure" has to be re-established every run, with the same words.

The fault this exists for: `check_font_coverage.py` was red on every run here, and the reason was
true - fontTools needs brotli, which this machine did not have. So the line got classified as
"the known brotli failure" and never read again. It was failing for two reasons at once, and the
second one was real: the landing page showed a character its fonts do not carry, and it shipped
for hours behind a story that was true the first time it was told.

"Known failure" is not a category. "This guard, failing with this message, here" is. Every entry
in scripts/known_failures.json names the script, the exit code expected and the exact last line
of its output. Each run re-establishes all three:

  - the guard now passes            -> FAIL: the entry is stale, delete it
  - the exit code differs           -> FAIL: a different kind of failure
  - the message differs by a line   -> FAIL: a new failure wearing the old one's name

The file is empty when nothing is declared, and that is the healthy state.

    python3 scripts/check_known_failures.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASELINE = os.path.join(ROOT, "scripts", "known_failures.json")


def load() -> list:
    if not os.path.exists(BASELINE):
        return []
    with open(BASELINE, encoding="utf-8") as fh:
        data = json.load(fh)
    if isinstance(data, dict):
        data = data.get("known_failures", [])
    return data or []


def main(argv=None) -> int:
    entries = load()
    if not entries:
        print("ok  no failure is declared known: 0 entry in scripts/known_failures.json, so every "
              "red line has to be read")
        return 0
    problems = []
    for entry in entries:
        script = entry.get("script")
        want_code = entry.get("exit")
        want_last = (entry.get("last_line") or "").strip()
        if not script or want_code is None or not want_last:
            problems.append("an entry is incomplete (%r): it needs script, exit and last_line"
                            % (entry,))
            continue
        path = os.path.join(ROOT, script)
        if not os.path.exists(path):
            problems.append("%s is declared known-failing but is not in the repository" % script)
            continue
        run = subprocess.run([sys.executable, path], cwd=ROOT, capture_output=True, text=True)
        lines = (run.stdout + run.stderr).strip().splitlines()
        last = lines[-1].strip() if lines else ""
        if run.returncode == 0:
            problems.append("%s is declared known-failing and it passes now - delete the entry"
                            % script)
            continue
        if run.returncode != want_code:
            problems.append("%s exits %d, and the entry declares %d - a different kind of failure"
                            % (script, run.returncode, want_code))
            continue
        if last != want_last:
            problems.append("%s says %r, and the entry declares %r - a new failure wearing the "
                            "old one's name" % (script, last[:90], want_last[:90]))
    if problems:
        for problem in problems:
            print("FAIL " + problem, file=sys.stderr)
        return 1
    print("ok  %d declared failure(s) re-established with the same exit code and the same last "
          "line" % len(entries))
    return 0


if __name__ == "__main__":
    sys.exit(main())
