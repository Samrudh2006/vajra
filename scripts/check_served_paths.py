#!/usr/bin/env python3
"""Every path the pages fetch at runtime is served by the host.

A check that reads the repository cannot see a hosting rule. GitHub Pages runs Jekyll, and Jekyll
excludes every path beginning with an underscore: a sibling lane's page fetched
data/index/_techniques.json, which was committed, present and hashed in its build record, and
answered 404 on the served site. The tree check passed, the reader check passed, and the control was
broken for as long as anyone had believed it worked.

So this reads the paths out of the pages and the scripts they load, and asks the deployed host for
each one over HTTP. A 404 is a fault - the file exists in the tree and the server does not hand it
over - not a cannot-decide. `.nojekyll` at the repository root is the fix for the underscore case,
and it is here; this guard is what notices when some other hosting rule does the same thing.

    python3 scripts/check_served_paths.py
    python3 scripts/check_served_paths.py --site http://127.0.0.1:8000/

Exit 0 every path is served, 1 a path the page fetches is not, 3 the host could not be reached.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = os.environ.get("VAJRA_SITE", "https://samrudh2006.github.io/vajra/")
SOURCES = ("index.html", "console.html", "egress.html", "mech.js", "oracle.js", "build-line.js")
FETCH = re.compile(r"""fetch\(\s*["']([^"']+)["']""")


def fetched_paths() -> list:
    found = []
    for name in SOURCES:
        path = os.path.join(ROOT, name)
        try:
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
        except OSError:
            continue
        for target in FETCH.findall(text):
            if target.startswith(("http://", "https://", "//", "data:")):
                continue
            clean = target.split("?")[0].lstrip("./")
            if clean and clean not in found:
                found.append(clean)
    return found


def status(site: str, path: str) -> int:
    request = urllib.request.Request(site + path + "?cb=%d" % os.getpid(),
                                     headers={"User-Agent": "vajra-served-paths"})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.status
    except urllib.error.HTTPError as err:
        return err.code
    except (urllib.error.URLError, OSError):
        return -1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--site", default=SITE)
    args = parser.parse_args(argv)
    paths = fetched_paths()
    if not paths:
        print("unverified: no fetch() path was found in the pages or their scripts, so nothing was "
              "asked of the host", file=sys.stderr)
        return 3
    problems = []
    for path in paths:
        code = status(args.site, path)
        if code == 200:
            print("ok   %s is served" % path)
            continue
        if code == -1:
            print("unverified: the host could not be reached for %s, so it was not checked"
                  % path, file=sys.stderr)
            return 3
        problems.append("%s is fetched by a page and the host answers %d for it, while the "
                        "repository carries it" % (path, code))
    # The underscore rule, attached to the 404 it explains rather than asserted on its own. Jekyll
    # excludes paths with a segment beginning with an underscore unless .nojekyll is present - the
    # fleet measured five repositories with the file serving every underscored path and two
    # without it serving none - so a page with no underscored path does not need the file, and a
    # page whose underscored path 404s without the file has the explanation in hand.
    underscored = [p for p in paths if any(seg.startswith("_") for seg in p.split("/"))]
    has_nojekyll = os.path.exists(os.path.join(ROOT, ".nojekyll"))
    if underscored and not has_nojekyll:
        problems.append("no .nojekyll at the repository root, and %d fetched path(s) carry an "
                        "underscore segment (%s): this is the Jekyll underscore rule, which "
                        "excludes them from what the host publishes"
                        % (len(underscored), ", ".join(underscored[:3])))
    for problem in problems:
        print("FAIL " + problem, file=sys.stderr)
    if problems:
        print("FAIL %d served-path problem(s) on %s" % (len(problems), args.site), file=sys.stderr)
        return 1
    print("ok  %d path(s) a page fetches are served by %s%s"
          % (len(paths), args.site,
             ", and .nojekyll is in the tree" if has_nojekyll
             else ", and no fetched path carries an underscore segment, so .nojekyll is not needed "
                  "here"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
