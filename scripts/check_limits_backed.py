#!/usr/bin/env python3
"""Every limit this README states names the test, script or measurement that makes it true.

An honest-limits section is prose, and prose drifts away from the code without anyone deciding to
lie. Two shapes came out of this job: a claim that was true by luck (nothing had yet exercised the
case that breaks it), and a claim true only of a configuration nobody runs (the commit identity,
"enforced by the hook", in an environment that switches hooks off). Both read as protection.

So each limit here names its evidence, and this fails when a named test stops existing. It proves
the named test exists, not that it asserts anything - that stays a read, and the table says which
test to read.

The ratchet: a limit with no test yet reads "untested - <what a test would have to do>", the count
of those is printed on every run, and it may not go up. Lowering the constant is a commit, so the
direction is on the record and nobody is asked to fix everything at once.

    python3 scripts/check_limits_backed.py
    python3 scripts/check_limits_backed.py --self-test
"""

from __future__ import annotations

import argparse
import glob
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
README = os.path.join(ROOT, "README.md")
HEADING = "## Honest limits"
TABLE_MARKER = "**How each of these is checked.**"

# Adoption 2026-12-30: the last untested limit got its test the same day, so the ceiling is 0.
# Raising it is the thing this constant exists to stop; a new untested row has to be argued for
# in a diff.
MAX_UNTESTED = 0


def suite_text() -> str:
    """Every test file, concatenated: the suite is many files here, not one."""
    parts = []
    for path in sorted(glob.glob(os.path.join(ROOT, "tests", "*.py"))):
        with open(path, encoding="utf-8") as fh:
            parts.append(fh.read())
    return "\n".join(parts)


def section(readme: str) -> str:
    start = readme.find(HEADING)
    if start < 0:
        return ""
    end = readme.find("\n## ", start + len(HEADING))
    return readme[start:end if end >= 0 else len(readme)]


def parse(readme: str):
    """(limits, rows) as written in the README."""
    text = section(readme)
    limits = [line[2:].strip() for line in text.splitlines() if line.startswith("- ")]
    rows = []
    if TABLE_MARKER in text:
        body = text.split(TABLE_MARKER, 1)[1]
        for line in body.splitlines():
            if not line.startswith("|"):
                if rows:
                    break
                continue
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if len(cells) != 2 or cells[0].lower() == "limit" or set(cells[0]) <= set("-: "):
                continue
            rows.append((cells[0], cells[1]))
    return limits, rows


def problems(readme: str, suite: str) -> list:
    out = []
    text = section(readme)
    if not text:
        return ["the README has no %r section" % HEADING]
    limits, rows = parse(readme)
    if not limits:
        out.append("%r states no limit, so there is nothing to hold" % HEADING)
    if TABLE_MARKER not in text:
        return out + ["the limits section does not say how each one is checked"]
    if len(rows) < len(limits):
        out.append("%d limit(s) but %d row(s) in the evidence table" % (len(limits), len(rows)))
    untested = 0
    for limit, evidence in rows:
        if "untested" in evidence.lower():
            untested += 1
            if "what a test would have to do" not in evidence.lower():
                out.append("the row for %r says untested without saying what a test would have "
                           "to do" % limit)
        for name in re.findall(r"`([^`]+)`", evidence):
            if name.startswith("test_"):
                if ("def %s(" % name) not in suite:
                    out.append("the table names %s, which is not in the test suite" % name)
            elif os.path.sep in name or name.endswith(".py"):
                if not os.path.exists(os.path.join(ROOT, name)):
                    out.append("the table names %s, which does not exist" % name)
            elif not os.path.exists(os.path.join(ROOT, name)):
                out.append("the table names %r, which is neither a test, a path that exists, nor "
                           "a sentence a reader can check" % name)
    if untested > MAX_UNTESTED:
        out.append("%d limit(s) are untested and the ceiling is %d - a test lands before the "
                   "ceiling rises" % (untested, MAX_UNTESTED))
    return out


def counts(readme: str):
    limits, rows = parse(readme)
    untested = sum(1 for _l, e in rows if "untested" in e.lower())
    return len(limits), len(rows) - untested, untested


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="every stated limit names its evidence")
    parser.add_argument("--self-test", action="store_true",
                        help="require the committed mapping to pass, then break a copy two ways "
                             "and require both to be rejected")
    args = parser.parse_args(argv)
    with open(README, encoding="utf-8") as fh:
        readme = fh.read()
    suite = suite_text()

    if args.self_test:
        committed = problems(readme, suite)
        if committed:
            print("self-test: the committed README does not derive: %s" % committed,
                  file=sys.stderr)
            return 1
        limits, rows = parse(readme)
        if not rows:
            print("self-test: there is no table to break", file=sys.stderr)
            return 1
        named_test = None
        named_path = None
        for _limit, evidence in rows:
            for name in re.findall(r"`([^`]+)`", evidence):
                if name.startswith("test_") and named_test is None:
                    named_test = name
                elif (os.path.sep in name or name.endswith(".py")) and named_path is None:
                    named_path = name
        if not named_test or not named_path:
            print("self-test: the table names no test and no script to break",
                  file=sys.stderr)
            return 1
        broken_test = readme.replace("`%s`" % named_test, "`test_a_test_that_does_not_exist`")
        found = problems(broken_test, suite)
        if not found:
            print("self-test: a named test that does not exist was accepted", file=sys.stderr)
            return 1
        print("self-test: a missing test is rejected: %s" % found[0])
        broken_path = readme.replace("`%s`" % named_path, "`scripts/check_nothing.py`")
        found = problems(broken_path, suite)
        if not found:
            print("self-test: a named script that does not exist was accepted", file=sys.stderr)
            return 1
        print("self-test: a missing script is rejected: %s" % found[0])
        # The ratchet is a third branch: one more untested row than the ceiling must fail, or the
        # constant is decoration.
        ratcheted = readme.replace(
            "| The exit codes are the contract |",
            "| A limit nobody wrote down | untested - what a test would have to do: nothing yet |\n"
            "| The exit codes are the contract |")
        found = problems(ratcheted, suite)
        if not found or "ceiling" not in found[-1]:
            print("self-test: a row over the untested ceiling was accepted: %r" % (found,),
                  file=sys.stderr)
            return 1
        print("self-test: a row over the untested ceiling is rejected: %s" % found[-1])
        print("self-test: the mapping passes, and a missing test or script fails")
        return 0

    found = problems(readme, suite)
    if found:
        for problem in found:
            print("FAIL " + problem, file=sys.stderr)
        return 1
    claims, held, untested = counts(readme)
    print("ok   %d limit(s): %d held by a named test, script or measurement, %d untested "
          "(ceiling %d)" % (claims, held, untested, MAX_UNTESTED))
    return 0


if __name__ == "__main__":
    sys.exit(main())
