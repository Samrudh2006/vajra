#!/usr/bin/env python3
"""Every flag the README documents has to exist in the command it is documented for.

A renamed flag leaves the README telling a reader to type something the tool rejects, and
nothing catches it: the README is prose, the CLI is argparse, and the two are checked
separately. This reads the usage block out of the README and asks each command for its own
--help.

    python3 scripts/check_readme_flags.py
"""

from __future__ import annotations

import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
README = os.path.join(ROOT, "README.md")


def documented():
    """(command, flags) pairs from the README's usage block."""
    with open(README, encoding="utf-8") as fh:
        lines = fh.read().splitlines()
    out, in_block = [], False
    for line in lines:
        if line.startswith("```"):
            in_block = not in_block
            continue
        if not in_block or not line.startswith("vajra "):
            continue
        words = line.split()
        command = words[1]
        if "|" in command:  # "egress check|serve|bench" names a group, not one command
            continue
        # a flag inside a usage block is written [--trials N], so the bracket comes first
        flags = [w.strip("[]") for w in words[2:] if w.strip("[]").startswith("--")]
        out.append((command, flags, line))
    return out


def help_flags(command):
    result = subprocess.run([sys.executable, "-m", "vajra.cli", command, "--help"],
                            cwd=ROOT, capture_output=True, text=True)
    if result.returncode != 0:
        return None
    return set(re.findall(r"--[a-z][a-z0-9-]*", result.stdout))


def main(argv=None):
    entries = documented()
    if not entries:
        print("FAIL the README no longer carries a usage block starting every line with "
              "'vajra '", file=sys.stderr)
        return 1
    problems = []
    for command, flags, line in entries:
        known = help_flags(command)
        if known is None:
            problems.append("the README documents 'vajra %s', which the CLI does not accept"
                            % command)
            continue
        for flag in flags:
            if flag not in known:
                problems.append("the README documents %s for 'vajra %s', and --help does not "
                                "list it" % (flag, command))
    if problems:
        for problem in problems:
            print("FAIL " + problem, file=sys.stderr)
        return 1
    print("ok  the README's usage block names %d command(s) and every flag in it exists"
          % len(entries))
    return 0


if __name__ == "__main__":
    sys.exit(main())
