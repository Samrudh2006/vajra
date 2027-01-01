#!/usr/bin/env python3
"""Stamp the commit into every page the host serves, so a page can name its own build.

Every argument about a page came down to nobody being able to say which build they were
looking at: the host serves HTML with max-age=600, so a check run inside ten minutes of a
deploy reads the previous page and reports faults that are already fixed.

This writes one meta tag into the served copy of each page:

    <meta name="vajra-build" content="<sha>">

The deploy workflow runs it on the checked-out tree just before the artifact is uploaded, so
the tag exists only in what is served, never in the repository.

    python3 scripts/stamp_build.py                  # HEAD's sha
    python3 scripts/stamp_build.py --sha abc1234    # explicit
    python3 scripts/stamp_build.py --check          # what each page names now
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGES = ["index.html", "console.html", "egress.html"]
TAG = re.compile(r'<meta name="vajra-build" content="([0-9a-f]{7,40})">')


def head_sha() -> str:
    return subprocess.run(["git", "-C", ROOT, "rev-parse", "HEAD"], capture_output=True,
                          text=True, check=True).stdout.strip()



def write_json(sha: str) -> int:
    """Write build.json with the sha of the commit the site was built from.

    This repo's Pages source is still "deploy from a branch", which the workflow cannot
    change (the token has no admin scope), so the served tree is whatever is committed. A
    workflow writes this file with the pushed sha and commits it, which makes the served
    build nameable from one request to /build.json.
    """
    import hashlib
    import json
    import time
    # The fleet standard for this record is three keys with one spelling each: commit (the full
    # sha whose tree the served files match), generated (UTC ISO-8601), and files (each served
    # path against the sha256 of the bytes served). Six spellings of the first fact were in use
    # across sixteen lanes on 2027-01-01, and a reader asking "which build is this" got an answer
    # from some pages and nothing from others. `source` stays as this lane's extra.
    served = {}
    for name in sorted(os.listdir(ROOT)):
        if not os.path.isfile(os.path.join(ROOT, name)) or name == "build.json":
            continue
        if not name.endswith((".html", ".js", ".css", ".json", ".svg")):
            continue
        with open(os.path.join(ROOT, name), "rb") as fh:
            served[name] = hashlib.sha256(fh.read()).hexdigest()
    path = os.path.join(ROOT, "build.json")
    with open(path, "w", encoding="utf-8",
                   newline="") as fh:
        json.dump({"commit": sha,
                   "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                   "files": served,
                   "source": "stamp_build.py"}, fh, indent=1)
        fh.write("\n")
    print("wrote build.json with commit %s, %d file(s) hashed" % (sha[:12], len(served)))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sha", default=None)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--json-file", action="store_true")
    args = ap.parse_args(argv)

    if args.check:
        seen = 0
        for page in PAGES:
            with open(os.path.join(ROOT, page), encoding="utf-8") as fh:
                found = TAG.search(fh.read())
            if found:
                print("  %s names build %s" % (page, found.group(1)[:12]))
                seen += 1
            else:
                print("  %s names no build" % page)
        print("%d of %d page(s) name their build" % (seen, len(PAGES)))
        return 0 if seen == len(PAGES) else 1

    sha = args.sha or os.environ.get("GITHUB_SHA") or head_sha()
    if args.json_file:
        return write_json(sha)
    if not re.fullmatch(r"[0-9a-f]{7,40}", sha or ""):
        print("FAIL no usable sha: %r" % (sha,), file=sys.stderr)
        return 1
    stamped = 0
    for page in PAGES:
        path = os.path.join(ROOT, page)
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        if TAG.search(text):
            text = TAG.sub('<meta name="vajra-build" content="%s">' % sha, text, count=1)
        else:
            if "<head>" not in text:
                print("FAIL %s has no <head> to stamp" % page, file=sys.stderr)
                return 1
            text = text.replace("<head>", '<head>\n<meta name="vajra-build" content="%s">' % sha, 1)
        with open(path, "w", encoding="utf-8",
                   newline="") as fh:
            fh.write(text)
        stamped += 1
    print("stamped %d page(s) with build %s" % (stamped, sha[:12]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
