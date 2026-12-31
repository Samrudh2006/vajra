#!/usr/bin/env python3
"""Every README row that names a source has the numbers that source carries.

scripts/readme_row_numbers.py answers this question and nothing ran it: it was a report, and a
report nobody runs is a check nobody has. This guard runs it against this repository's own README
and fails on any row whose stated number its named source does not carry - STALE, UNOWNED,
RIGHT NUMBER WRONG COLUMN.

It reads the README at HEAD when git can answer and from the working tree when it cannot, because
the mutation harness judges a copy of the tree that has no .git in it. A run that examined no row
exits 3: a README whose rows all lost their source column would otherwise pass silently, which is
the zero-examined failure this repository has been caught by before.

    python3 scripts/check_readme_rows.py
"""

from __future__ import annotations

import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import readme_row_numbers  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.parse_args(argv)
    problems = rows = checked = None
    # WORKTREE first: the tree is what this run is judging, and the mutation harness judges a
    # copy whose faults are in the working tree while HEAD still holds the unmutated file. HEAD
    # is the fallback for a checkout that has no readable README on disk.
    for ref in ("WORKTREE", "HEAD"):
        try:
            problems, rows, checked = readme_row_numbers.check(ROOT, ref)
            break
        except SystemExit:
            continue
    if problems is None:
        print("unverified: neither HEAD nor the working tree could be read, so no row was "
              "checked", file=sys.stderr)
        return 3
    for problem in problems:
        print("FAIL " + problem, file=sys.stderr)
    if problems:
        print("FAIL %d row problem(s): %d row(s) with a named source, %d number(s) checked"
              % (len(problems), rows, checked), file=sys.stderr)
        return 1
    if checked == 0:
        print("unverified: %d row(s) carry a named source and no number, so nothing was "
              "compared and this is not a pass" % rows, file=sys.stderr)
        return 3
    print("ok  %d row(s) with a named source, %d number(s) checked, every one carried by the "
          "file its row names" % (rows, checked))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
