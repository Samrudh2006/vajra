#!/usr/bin/env python3
"""The egress page has to run the repository's decision function, not a copy of it.

egress.html is the only page that answers a stranger's own request about the firewall, and
its whole claim is that the answer is the one the CLI and the proxy give. That holds only
while the page fetches vajra/egress.py and calls evaluate_request in it: a second
implementation in JavaScript would drift from the Python the way the console's oracle did
before oracle.js, and nothing on the page would look wrong while it happened.

    python3 scripts/check_egress_page.py
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = os.path.join(ROOT, "egress.html")
INDEX = os.path.join(ROOT, "index.html")
MODULE = os.path.join(ROOT, "vajra", "egress.py")


def shell_quote_check(page):
    """Quote a URL the way the page does, then let a real shell read it back."""
    node = shutil.which("node") or shutil.which("nodejs")
    if not node:
        return ["node is not installed, so the page's shell quoting was not run"]
    match = re.search(r"function shellQuote\(text\) \{.*?\n  \}", page, re.S)
    if not match:
        return ["egress.html has no shellQuote, so the copyable command breaks on a URL "
                "holding a single quote"]
    url = "https://collector.example/x?a=it's&b=2"
    script = match.group(0) + "\nconsole.log(shellQuote(%r));" % url
    result = subprocess.run([node, "-e", script], capture_output=True, text=True)
    if result.returncode != 0:
        return ["the page's shellQuote could not be run: " + result.stderr.strip()]
    quoted = result.stdout.strip()
    back = subprocess.run(["sh", "-c", "printf %s " + quoted], capture_output=True, text=True)
    if back.stdout != url:
        return ["a URL holding a single quote does not survive the copyable command: %r read "
                "back as %r" % (url, back.stdout)]
    return []


def main(argv=None) -> int:
    with open(PAGE, encoding="utf-8") as fh:
        page = fh.read()
    with open(INDEX, encoding="utf-8") as fh:
        index = fh.read()
    with open(MODULE, encoding="utf-8") as fh:
        module = fh.read()

    problems = []

    # the page must load the shipped module from this site
    if not re.search(r'fetch\(\s*"vajra/egress\.py"', page):
        problems.append("egress.html does not fetch vajra/egress.py, so it is not running "
                        "the function the CLI runs")

    # and it must call the names that module defines, not re-implement them
    for name in ("evaluate_request", "policy_limits"):
        if not re.search(r"\b%s\b" % name, page):
            problems.append("egress.html never calls %s, which the module provides" % name)
        if name not in module:
            problems.append("vajra/egress.py no longer defines %s" % name)

    # a copy of the decision logic in the page is the failure this guard exists for
    for shape in ("def evaluate_request", "def policy_limits", "SECRET_PATTERNS",
                  "block_unknown_hosts"):
        if shape in page:
            problems.append("egress.html carries its own copy of the decision logic (%r); it "
                            "has to call the module instead" % shape)

    # a page nobody links to is a page nobody reaches
    if 'href="./egress.html"' not in index:
        problems.append("the landing page does not link to egress.html")

    # the line under the verdict is meant to be copied into a terminal: a URL with a quote in
    # it ended the shell's string, so the quoting is checked by round-tripping it through a shell
    problems.extend(shell_quote_check(page))

    # the page states what the runtime costs; the measurement is in docs/MEASUREMENTS.md
    stated = re.search(r"about ([0-9.]+) MB", page)
    if not stated:
        problems.append("egress.html no longer states what the Python runtime costs")
    else:
        with open(os.path.join(ROOT, "docs", "MEASUREMENTS.md"), encoding="utf-8") as fh:
            measured = re.search(r"the Python runtime, first click only \| ([0-9,]+) B", fh.read())
        if not measured:
            problems.append("docs/MEASUREMENTS.md no longer records the runtime's size")
        else:
            want = round(int(measured.group(1).replace(",", "")) / 1e6, 1)
            if abs(float(stated.group(1)) - want) > 0.05:
                problems.append("egress.html says the runtime is about %s MB and the measurement "
                                "is %s MB (%s bytes)"
                                % (stated.group(1), want, measured.group(1)))

    if problems:
        for problem in problems:
            print("FAIL " + problem, file=sys.stderr)
        return 1
    print("ok  egress.html runs vajra/egress.py's evaluate_request and policy_limits, carries "
          "no copy of the rules, the landing page links to it, its copyable command survives a "
          "quoted URL, and its stated runtime size matches the measurement")
    return 0


if __name__ == "__main__":
    sys.exit(main())
