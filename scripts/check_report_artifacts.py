#!/usr/bin/env python3
"""The committed report files are what the CLI renders from their record today.

`bench/results/*.html` are checked in as the evidence a reader opens. Nothing compared them to
the renderer, so two of the three went stale without a sound: they were generated before the
renderer learned to wrap a six-column table for a phone, and before it stopped saying "2 trials
per probe" about a record whose trials are not all per probe. A reader opening the committed
report saw the old layout and the old sentence, and every guard passed.

This runs the CLI, the same way a reader would, and compares the bytes.

    python3 scripts/check_report_artifacts.py
"""

from __future__ import annotations

import glob
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def artifacts():
    return sorted(glob.glob(os.path.join(ROOT, "bench", "results", "*.html")))


def main(argv=None) -> int:
    found = artifacts()
    if not found:
        print("FAIL no report artifact under bench/results to check", file=sys.stderr)
        return 1
    problems = []
    for path in found:
        record = path[:-5] + ".json"
        name = os.path.relpath(path, ROOT)
        if not os.path.exists(record):
            problems.append("%s has no record beside it (%s)"
                            % (name, os.path.relpath(record, ROOT)))
            continue
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "report.html")
            made = subprocess.run([sys.executable, "-m", "vajra.cli", "report",
                                   "--run", record, "--out", out],
                                  cwd=ROOT, capture_output=True, text=True)
            if made.returncode != 0 or not os.path.exists(out):
                problems.append("%s: the CLI could not render its record: %s"
                                % (name, (made.stderr or made.stdout).strip()[:200]))
                continue
            with open(path, "rb") as fh:
                committed = fh.read()
            with open(out, "rb") as fh:
                fresh = fh.read()
        if committed != fresh:
            old = committed.decode("utf-8", "replace").splitlines()
            new = fresh.decode("utf-8", "replace").splitlines()
            line = next((i for i, (a, b) in enumerate(zip(old, new), 1) if a != b),
                        min(len(old), len(new)) + 1)
            was = old[line - 1][:100] if line <= len(old) else "(the file ends)"
            now = new[line - 1][:100] if line <= len(new) else "(the file ends)"
            problems.append("%s is stale from line %d: committed %r, the CLI renders %r"
                            % (name, line, was, now))
    if problems:
        for problem in problems:
            print("FAIL " + problem, file=sys.stderr)
        print("     regenerate with: python3 -m vajra.cli report --run <record> --out <file>",
              file=sys.stderr)
        return 1
    print("ok   %d committed report artifact(s) match what the CLI renders from their record"
          % len(found))
    return 0


if __name__ == "__main__":
    sys.exit(main())
