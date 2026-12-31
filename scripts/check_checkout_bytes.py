#!/usr/bin/env python3
"""Every byte comparison in this repository is only sound because the checkout is byte-exact.

Several guards here compare bytes: check_asset_versions hashes a file and compares the hash to
the token the page loads it with, check_live compares what the site serves with the file in the
tree, and check_staged compares a file's blob with the one in the index. Every one of them is
wrong on a checkout that rewrites LF to CRLF, and only on the platform nobody runs locally - a
Windows CI job went red on every commit for exactly that reason before `.gitattributes` said
`* -text`.

So the rule is stated once, at the checkout, and this guard keeps it stated: `.gitattributes`
must still turn text conversion off for everything, and no tracked text file may carry a CRLF
in the working tree. A CRLF here is either a checkout that converted a file or a tool that wrote
one; both make the byte comparisons above compare the wrong things.

    python3 scripts/check_checkout_bytes.py
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ATTRIBUTES = os.path.join(ROOT, ".gitattributes")
NUL_WINDOW = 8192


SKIP_DIRS = {".git", "__pycache__", "node_modules", ".mypy_cache", ".pytest_cache"}


def tracked_files() -> list:
    """The files this checkout holds, from git when git can answer.

    A copy of the tree made by the mutation harness has no .git in it, so git names nothing
    there and the guard would report unverified on the very copy it is meant to judge. The walk
    is the fallback, not the rule: git's list is the one that matches what a commit carries.
    """
    result = subprocess.run(["git", "-C", ROOT, "ls-files", "-z"],
                            capture_output=True, text=True)
    named = [p for p in result.stdout.split("\0") if p]
    if named:
        return named
    found = []
    for base, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in files:
            full = os.path.join(base, name)
            found.append(os.path.relpath(full, ROOT).replace(os.sep, "/"))
    return sorted(found)


def is_text(data: bytes) -> bool:
    return b"\0" not in data[:NUL_WINDOW]


def attribute_lines() -> list:
    try:
        with open(ATTRIBUTES, encoding="utf-8") as fh:
            return [line.strip() for line in fh if line.strip() and not line.startswith("#")]
    except OSError:
        return []


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.parse_args(argv)
    problems = []
    rules = attribute_lines()
    if not rules:
        print("FAIL %s is missing or carries no rule, so every byte comparison in this "
              "repository is at the mercy of core.autocrlf on the machine that runs it"
              % os.path.relpath(ATTRIBUTES, ROOT), file=sys.stderr)
        return 1
    if "* -text" not in rules:
        print("FAIL .gitattributes does not say `* -text`, so a Windows checkout rewrites LF to "
              "CRLF and check_asset_versions, check_live and check_staged compare the wrong "
              "bytes. The rules it does carry: %s" % "; ".join(rules), file=sys.stderr)
        return 1
    files = tracked_files()
    if not files:
        print("unverified: git named no tracked file, so nothing was read", file=sys.stderr)
        return 3
    examined = 0
    for path in files:
        full = os.path.join(ROOT, path)
        try:
            with open(full, "rb") as fh:
                data = fh.read()
        except OSError:
            continue
        if not is_text(data):
            continue
        examined += 1
        if b"\r\n" in data:
            problems.append(path)
    if examined == 0:
        print("unverified: no tracked text file was read, so this is not a pass", file=sys.stderr)
        return 3
    for path in problems[:20]:
        print("FAIL %s carries CRLF in the working tree, so a byte comparison against the "
              "commit or against the served page is comparing line endings and not content"
              % path, file=sys.stderr)
    if problems:
        print("FAIL %d of %d tracked text file(s) carry CRLF" % (len(problems), examined),
              file=sys.stderr)
        return 1
    print("ok  %d tracked text file(s): none carries CRLF, and .gitattributes keeps the "
          "checkout byte-exact with `* -text`" % examined)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
