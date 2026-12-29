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


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sha", default=None)
    ap.add_argument("--check", action="store_true")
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
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        stamped += 1
    print("stamped %d page(s) with build %s" % (stamped, sha[:12]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
