#!/usr/bin/env python3
"""A check that could not run does not report success.

Every drive and every measurement script here says "unverified" when it cannot read its subject:
no token, no browser, no websocket-client, a page that would not load. The message is honest;
the exit code used to contradict it. `scripts/verify_ci_status.py` printed "unverified: no
GITHUB_TOKEN in the environment, so CI was not read" and exited 0, so anything reading the code
- a workflow, a gate, a lane - treated "I could not look" as "nothing to report". Ten branches
across seven scripts had the same shape on 2026-12-31.

Exit 3 means "the question could not be asked"; exit 1 means "the answer is wrong"; exit 0 means
"asked and answered". This guard holds the third one: any line that prints "unverified" must not
be followed by `return 0` inside the same branch.

Its own first run failed on itself: the message it prints when it finds a bad branch contains
the word it searches for, so it reported its own sentence as the fault. It matches the literal
`"unverified:"` with the colon now, which is what every branch here actually prints. A guard
that searches text for the thing its own messages describe will always find it - the same fault
as the syntax-tree rewrite in `check_guard_argv.py`.

    python3 scripts/check_unverified_exit.py
"""

from __future__ import annotations

import argparse
import glob
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOOKAHEAD = 4


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.parse_args(argv)
    paths = sorted(glob.glob(os.path.join(ROOT, "scripts", "*.py")))
    if not paths:
        print("unverified: no script was found under scripts/, so nothing was checked",
              file=sys.stderr)
        return 3
    problems = []
    examined = 0
    for path in paths:
        name = os.path.relpath(path, ROOT).replace(os.sep, "/")
        lines = open(path, encoding="utf-8").read().split("\n")
        for index, line in enumerate(lines):
            # the literals the branches use, at the start of what they print: "unverified:",
            # "skip ", "could not", "no token". A guard that talks about these in its own
            # messages must not be read as one, which is why the match is on the printed
            # string's first word rather than on the line.
            printed = re.search(r'print\(\s*"([^"]*)"', line)
            if not printed:
                continue
            start = printed.group(1).lower()
            if not start.startswith(("unverified:", "skip ", "could not", "no token")):
                continue
            examined += 1
            # the FIRST return after the print is the one that answers it. Scanning the whole
            # window for any "return 0" read the fall-through at the end of a guard as the
            # answer to a branch that had already returned 3 four lines above it.
            for ahead in range(index, min(index + LOOKAHEAD, len(lines))):
                decision = re.match(r"^\s*return (\d+)\s*$", lines[ahead])
                if decision:
                    if decision.group(1) == "0":
                        problems.append("%s:%d prints unverified and returns 0 four lines later"
                                        % (name, index + 1))
                    break
    if problems:
        for problem in problems:
            print("FAIL " + problem, file=sys.stderr)
        print("FAIL %d of %d unverified branch(es) report success for not running"
              % (len(problems), examined), file=sys.stderr)
        return 1
    if examined == 0:
        # the pattern matched nothing, which is what a guard whose literal is wrong looks
        # like: kavacham's port of this guard matched a phrase that occurs nowhere in its
        # repository and reported a clean run on zero branches
        print("unverified: no branch matching the not-run literals was found under scripts/, so "
              "nothing was examined and this is not a pass", file=sys.stderr)
        return 3
    print("ok  %d unverified branch(es) examined, none of them returns 0" % examined)
    return 0


if __name__ == "__main__":
    sys.exit(main())
