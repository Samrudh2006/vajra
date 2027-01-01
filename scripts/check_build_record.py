#!/usr/bin/env python3
"""build.json carries the three keys the fleet standard names, spelled one way.

Six spellings of "which commit is this" were in use across sixteen lanes on 2027-01-01 - commit,
sha, build, generated_from_commit, short alone, digest - so a reader asking the question got an
answer from some pages and nothing from others. This lane's record said `build`. The standard is
`commit`, `generated`, `files`, and a reader check that renders the line rather than comparing key
names, because `(record.files || []).length` is wrong when files is an object and only rendering
catches it.

    python3 scripts/check_build_record.py
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECORD = os.path.join(ROOT, "build.json")
SHA256 = re.compile(r"^[0-9a-f]{64}$")
ISO = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.parse_args(argv)
    try:
        with open(RECORD, encoding="utf-8") as fh:
            record = json.load(fh)
    except (OSError, ValueError):
        print("unverified: build.json is missing or unreadable, so there is no record to judge",
              file=sys.stderr)
        return 3
    problems = []
    commit = record.get("commit")
    if not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}", commit or ""):
        problems.append("commit is %r; the standard is the full 40-hex sha of the commit whose tree "
                        "the served files match" % (commit,))
    for legacy in ("build", "sha", "digest", "generated_from_commit", "short"):
        if legacy in record:
            problems.append("the record carries %r as well as commit; one spelling, or a reader "
                            "picks the wrong one" % legacy)
    generated = record.get("generated")
    if not isinstance(generated, str) or not ISO.match(generated or ""):
        problems.append("generated is %r; the standard is a UTC ISO-8601 timestamp like "
                        "2027-01-01T04:06:59Z" % (generated,))
    files = record.get("files")
    if not isinstance(files, dict) or not files:
        problems.append("files is %r; the standard is an object mapping each served path to the "
                        "sha256 of the bytes served" % (files,))
    else:
        bad = [name for name, digest in files.items()
               if not isinstance(digest, str) or not SHA256.match(digest)]
        if bad:
            problems.append("%d entry(ies) in files are not sha256 hex digests: %s"
                            % (len(bad), ", ".join(bad[:5])))
        missing = [name for name in files if not os.path.exists(os.path.join(ROOT, name))]
        if missing:
            problems.append("files names %d path(s) this checkout does not have: %s"
                            % (len(missing), ", ".join(missing[:5])))
    for problem in problems:
        print("FAIL " + problem, file=sys.stderr)
    if problems:
        print("FAIL %d problem(s) in the build record" % len(problems), file=sys.stderr)
        return 1
    print("ok  build.json names commit %s, generated %s, and hashes %d served file(s)"
          % (commit[:12], generated, len(files)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
