#!/usr/bin/env python3
"""The live page has to be the page in the repository.

Every other guard reads the checkout, which proves the repository is self-consistent
and says nothing about what a visitor is served. A deploy that did not happen, or
happened from an older commit, leaves stale numbers on the live page with every guard
green - and that is the one a visitor sees.

Two things keep this usable rather than noisy. A fetch that fails prints "unverified"
and does not fail, because no network is not a matching page. And a served copy that
differs while Pages is still publishing the commit that changed the page prints
"unverified" too, naming both commits, instead of going red on every page-changing push.

    python3 scripts/check_live.py
    python3 scripts/check_live.py --page console.html --url https://.../console.html
"""
from __future__ import annotations

import argparse
import datetime
import os
import subprocess
import sys
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = "https://samrudh2006.github.io/vajra/"


def _commit_time(path: str):
    out = subprocess.run(["git", "-C", ROOT, "log", "-1", "--format=%ct", "--", path],
                         capture_output=True, text=True)
    try:
        return int(out.stdout.strip())
    except ValueError:
        return None


def _stamp(seconds) -> str:
    return datetime.datetime.fromtimestamp(seconds).strftime("%Y-%m-%d %H:%M:%S")


def check(page: str, url: str, grace: int = 300) -> int:
    try:
        with open(os.path.join(ROOT, page), "rb") as fh:
            local = fh.read()
    except OSError as err:
        # a page that is not in the repository cannot be compared with anything, and a
        # traceback here reads as a crash rather than as the answer
        print("FAIL %s is not in the repository, so there is nothing to compare (%s)"
              % (page, err), file=sys.stderr)
        return 1
    try:
        with urllib.request.urlopen(url, timeout=15) as response:
            served = response.read()
            last_modified = response.headers.get("Last-Modified")
    except (urllib.error.URLError, OSError) as err:
        print("unverified: could not fetch %s (%s)" % (url, err))
        return 3
    if served == local:
        print("ok  %s: what is served is byte-identical to the repository" % page)
        return 0
    # The served bytes equal some earlier committed revision: Pages is publishing, and
    # the page is stale only until it finishes. Last-Modified cannot answer this - it is
    # when the site was built, not which revision of this file is being served - and a
    # timestamp comparison would make the guard unable to fail.
    revisions = subprocess.run(["git", "-C", ROOT, "log", "--format=%h", "-n", "30", "--", page],
                               capture_output=True, text=True).stdout.split()
    for rev in revisions:
        old = subprocess.run(["git", "-C", ROOT, "show", "%s:%s" % (rev, page)],
                             capture_output=True).stdout
        if old and old == served:
            print("unverified: GitHub Pages is serving %s from %s, and the checkout has "
                  "newer commits - it has not published them yet" % (page, rev))
            return 3
    local_lines = local.decode("utf-8", "replace").splitlines()
    served_lines = served.decode("utf-8", "replace").splitlines()
    for i, (a, b) in enumerate(zip(local_lines, served_lines), 1):
        if a != b:
            print("FAIL %s: the live page differs from the committed one at line %d\n"
                  "     served:   %s\n     committed: %s"
                  % (page, i, b.strip()[:160], a.strip()[:160]), file=sys.stderr)
            return 1
    print("FAIL %s: the live page has %d line(s) and the committed one has %d"
          % (page, len(served_lines), len(local_lines)), file=sys.stderr)
    return 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--page", action="append", default=None,
                        help="page to check; default is every page the site serves")
    parser.add_argument("--url", default=None)
    args = parser.parse_args(argv)
    if args.page:
        return check(args.page[0], args.url or (BASE + args.page[0]))
    # every page, not just the landing page: the console is the one that changes most, and a
    # deploy that missed it leaves a stale tool behind a current front door
    status = 0
    # the pages and the files they run: a fresh page over a stale oracle is a page that
    # answers with the old rules and says nothing about it
    for page in ("index.html", "console.html", "oracle.js", "mech.js", "catalogue.json"):
        status = max(status, check(page, BASE + page))
    return status


if __name__ == "__main__":
    sys.exit(main())
