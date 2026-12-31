#!/usr/bin/env python3
"""The suite's test count, compared with the count the last commit recorded.

A count compared against a number someone worked out in their head is not a check. This
repository lost thirteen tests once, in another lane, because a `cat >` wrote a new file over an
existing one: the suite ran, the count guard ran, and both agreed with a tree that was
self-consistent. What noticed was a person, twenty minutes later, comparing two arithmetic
results.

So the count is written down with the reason it last moved, and this guard fails when the suite
does not hold that many tests. When it fails, it names the files whose test count changed since
HEAD, so the reason is a sentence about a real change rather than a number adjusted to fit.

    python3 scripts/check_suite_count.py            # compare with scripts/test_count.json
    python3 scripts/check_suite_count.py --write    # record the count, with --why "<reason>"
"""

from __future__ import annotations

import argparse
import ast
import glob
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECORD = os.path.join(ROOT, "scripts", "test_count.json")


def counts(files: list) -> dict:
    """{relative path: number of test functions} for the files given."""
    out = {}
    for path in files:
        try:
            with open(path, encoding="utf-8") as fh:
                tree = ast.parse(fh.read())
        except (OSError, SyntaxError):
            continue
        found = 0
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and \
                    node.name.startswith("test"):
                found += 1
        out[os.path.relpath(path, ROOT).replace(os.sep, "/")] = found
    return out


def at_head() -> dict:
    """The same counts for the tests HEAD carries, or {} when git cannot answer."""
    listing = subprocess.run(["git", "-C", ROOT, "ls-tree", "-r", "HEAD", "--name-only", "tests/"],
                             capture_output=True, text=True)
    if listing.returncode != 0:
        return {}
    out = {}
    for name in listing.stdout.split():
        if not name.endswith(".py") or not os.path.basename(name).startswith("test_"):
            continue
        blob = subprocess.run(["git", "-C", ROOT, "show", "HEAD:%s" % name],
                              capture_output=True, text=True)
        if blob.returncode != 0:
            continue
        try:
            tree = ast.parse(blob.stdout)
        except SyntaxError:
            continue
        found = 0
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and \
                    node.name.startswith("test"):
                found += 1
        out[name] = found
    return out


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true",
                        help="record the current count in scripts/test_count.json")
    parser.add_argument("--why", default="",
                        help="the reason the count last moved; required with --write")
    args = parser.parse_args(argv)

    current = counts(sorted(glob.glob(os.path.join(ROOT, "tests", "test_*.py"))))
    if not current:
        print("unverified: no test file was found under tests/, so nothing was counted",
              file=sys.stderr)
        return 3
    total = sum(current.values())
    if total == 0:
        print("unverified: the test files hold no test function at all, which is not a pass",
              file=sys.stderr)
        return 3

    if args.write:
        if not args.why.strip():
            print("refusing to record %d test(s) without --why: a count that moves without a "
                  "reason is the thing this file exists to prevent" % total, file=sys.stderr)
            return 1
        with open(RECORD, "w", encoding="utf-8", newline="") as fh:
            json.dump({"count": total, "why": args.why.strip()}, fh, indent=1)
            fh.write("\n")
        print("recorded %d test(s): %s" % (total, args.why.strip()))
        return 0

    try:
        with open(RECORD, encoding="utf-8") as fh:
            record = json.load(fh)
    except (OSError, ValueError):
        print("FAIL %s is missing or unreadable, so the suite's count has no baseline"
              % os.path.relpath(RECORD, ROOT), file=sys.stderr)
        return 1
    recorded = record.get("count")
    if not isinstance(recorded, int):
        print("FAIL %s records no count" % os.path.relpath(RECORD, ROOT), file=sys.stderr)
        return 1
    if recorded == total:
        print("ok  %d test function(s) in %d file(s), the count %s records (last moved: %s)"
              % (total, len(current), os.path.relpath(RECORD, ROOT), record.get("why", "no reason")))
        return 0
    head = at_head()
    moved = []
    for name in sorted(set(current) | set(head)):
        was = head.get(name)
        now = current.get(name)
        if was != now:
            moved.append("%s %s -> %s" % (name, "absent" if was is None else was,
                                          "absent" if now is None else now))
    print("FAIL the suite holds %d test function(s) and %s records %d (last moved: %s). "
          "Name the change and record it with --write --why."
          % (total, os.path.relpath(RECORD, ROOT), recorded, record.get("why", "no reason")),
          file=sys.stderr)
    for line in moved[:20]:
        print("     %s" % line, file=sys.stderr)
    if not moved:
        print("     no per-file change against HEAD, so the count moved without a file changing "
              "shape: check for a test file that was overwritten", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
