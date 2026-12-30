#!/usr/bin/env python3
"""Every guard takes an argv and forwards it, so a test can call one without sys.argv.

A guard whose main() reads sys.argv cannot be called from a test: argparse picks up whatever
the test runner was given, so a guard run under `pytest -q` parses -q as one of its own
options and dies on an argument nobody wrote. The fix has two halves and both are required -
`def main(argv=None)` forwarding argv, and any test that calls a guard in-process passing []
rather than nothing, because `parse_args(None)` reads sys.argv exactly as `parse_args()` does.

    python3 scripts/check_guard_argv.py
"""

from __future__ import annotations

import argparse
import ast
import glob
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.parse_args(argv)
    guards = sorted(glob.glob(os.path.join(ROOT, "scripts", "check_*.py")))
    if not guards:
        print("unverified: no guard was found under scripts/, so nothing was checked",
              file=sys.stderr)
        return 3
    problems = []
    for path in guards:
        name = os.path.relpath(path, ROOT).replace(os.sep, "/")
        source = open(path, encoding="utf-8").read()
        # the syntax tree, not the text: a guard's own docstring explains the bug by quoting
        # parse_args(), and a substring search reads that explanation as the bug
        try:
            tree = ast.parse(source)
        except SyntaxError as exc:
            problems.append("%s does not parse (%s), so nothing about it was checked"
                            % (name, exc))
            continue
        mains = [node for node in ast.walk(tree)
                 if isinstance(node, ast.FunctionDef) and node.name == "main"]
        if not mains:
            problems.append("%s has no main(), so a test cannot call it at all" % name)
            continue
        takes_argv = any(
            [arg.arg for arg in node.args.args][:1] == ["argv"] or node.args.kwonlyargs
            for node in mains)
        if not takes_argv:
            problems.append("%s has no main(argv=None), so a test cannot call it without "
                            "sys.argv" % name)
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "parse_args" and not node.args):
                problems.append("%s calls parse_args() with nothing at line %d, which reads "
                                "sys.argv the same way the bug did" % (name, node.lineno))
    tests = sorted(glob.glob(os.path.join(ROOT, "tests", "*.py")))
    if not tests:
        print("unverified: no test file was found, so the calling half was not checked",
              file=sys.stderr)
        return 3
    for path in tests:
        name = os.path.relpath(path, ROOT).replace(os.sep, "/")
        for line_no, line in enumerate(open(path, encoding="utf-8"), 1):
            if re.search(r"check_[a-z_]+\.main\(\s*\)", line):
                problems.append("%s:%d calls a guard's main() with no argument, so it parses the "
                                "runner's own flags" % (name, line_no))
    if problems:
        for problem in problems:
            print("FAIL " + problem, file=sys.stderr)
        return 1
    print("ok  %d guard(s) take argv=None and forward it, and %d test file(s) call none of them "
          "without an argument" % (len(guards), len(tests)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
