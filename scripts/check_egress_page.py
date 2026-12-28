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
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = os.path.join(ROOT, "egress.html")
INDEX = os.path.join(ROOT, "index.html")
MODULE = os.path.join(ROOT, "vajra", "egress.py")


def main() -> int:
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

    if problems:
        for problem in problems:
            print("FAIL " + problem, file=sys.stderr)
        return 1
    print("ok  egress.html runs vajra/egress.py's evaluate_request and policy_limits, carries "
          "no copy of the rules, and the landing page links to it")
    return 0


if __name__ == "__main__":
    sys.exit(main())
