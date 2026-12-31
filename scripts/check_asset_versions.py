#!/usr/bin/env python3
"""Every script and stylesheet a page loads carries its own file's hash.

A page and the code it runs are two files, and a browser that cached the second one
keeps running the old code against the new markup - after a deploy the page shows the
new sentence while the old engine answers, with no error anywhere. A hand-kept
"?v=3" does not fix that either: it is bumped by hand, and one forgotten bump leaves
every later fix invisible.

So the token is the file's own SHA-256, first eight hex characters, and this guard
recomputes it from the file on disk. A changed script or stylesheet without a
restamped page fails here, before it can reach a reader who already has the old copy.

    python3 scripts/check_asset_versions.py          # verify, exit non-zero on drift
    python3 scripts/check_asset_versions.py --write  # restamp the pages
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGES = ["index.html", "console.html"]
# The token group is deliberately greedy over the whole query value: a mangled token
# like ?v=deadbeef-3d586e66 used to make the reference invisible to this guard (the
# regex would not match at all), so a page could ship a stale token and pass. Any
# ?v= value is captured and compared now.
# The whole attribute value is matched, not just a well-formed ?v= token: a mangled
# token like ?v=deadbeef-3d586e66 or a stray ?x= used to make the reference invisible
# to this guard, because the pattern stopped matching and the asset was never counted.
REF = re.compile(r'((?:src|href)=")([^"?#]+\.(?:js|css))([^"]*)(")')


def digest(path: str) -> str:
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()[:8]


def stamp(page: str) -> tuple:
    """Return (new_page_text, [(asset, token, expected)]) for one page."""
    problems = []

    def replace(match):
        prefix, asset, query, suffix = match.groups()
        path = os.path.join(ROOT, asset)
        if not os.path.exists(path):
            problems.append((asset, query, None))
            return match.group(0)
        expected = digest(path)
        if query != "?v=" + expected:
            problems.append((asset, query, expected))
        return "%s%s?v=%s%s" % (prefix, asset, expected, suffix)

    with open(os.path.join(ROOT, page), encoding="utf-8") as fh:
        text = fh.read()
    return REF.sub(replace, text), problems


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="restamp the pages")
    args = parser.parse_args(argv)

    failures = 0
    for page in PAGES:
        path = os.path.join(ROOT, page)
        if not os.path.exists(path):
            continue
        new_text, problems = stamp(page)
        if args.write:
            if new_text != open(path, encoding="utf-8").read():
                with open(path, "w", encoding="utf-8",
                   newline="") as fh:
                    fh.write(new_text)
                print("restamped %s" % page)
            continue
        for asset, token, expected in problems:
            if expected is None:
                print("FAIL %s loads %s, which is not in the repository" % (page, asset),
                      file=sys.stderr)
            elif not token:
                print("FAIL %s loads %s with no ?v= token, so a cached copy can outlive a deploy"
                      % (page, asset), file=sys.stderr)
            else:
                print("FAIL %s loads %s%s but the file's hash is %s, so the token has to be ?v=%s"
                      % (page, asset, token, expected, expected), file=sys.stderr)
            failures += 1
        if not problems:
            count = len(REF.findall(new_text))
            print("ok  %s: %d asset(s) carry their own hash" % (page, count))

    if failures:
        print("run: python3 scripts/check_asset_versions.py --write", file=sys.stderr)
        return 1
    if args.write:
        print("all pages stamped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
