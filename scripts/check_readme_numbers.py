#!/usr/bin/env python3
"""The results table in the README has to be the committed benchmark.

index.html is checked against bench/results by check_page.py, and the README's table - the
first numbers a reader meets - was checked by nothing. A regenerated run leaves it stale and
every guard stays green, which is the same staleness the page guard exists to prevent, one
document over.

    python3 scripts/check_readme_numbers.py
"""
from __future__ import annotations

import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
README = os.path.join(ROOT, "README.md")
SUMMARY = os.path.join(ROOT, "bench", "results", "summary.json")

ROW = re.compile(r"\|\s*`([\w.\-]+)`\s*\|\s*([^|]+?)\s*\|\s*\*\*(\d+)/(\d+)\*\*\s*\|\s*"
                 r"(\d+)\s*\|\s*(\d+)\s*\|\s*([\d.]+)%\s*\|\s*(\d+)/(\d+)\s*\|")


def main() -> int:
    with open(README, encoding="utf-8") as fh:
        text = fh.read()
    with open(SUMMARY, encoding="utf-8") as fh:
        summary = {row["target"]: row for row in json.load(fh)}

    rows = ROW.findall(text)
    if not rows:
        print("FAIL the README has no results table this guard can read - if the table was "
              "reworded, update the pattern here rather than dropping the check",
              file=sys.stderr)
        return 1

    problems = 0
    for target, model, conf, att, unst, blk, rate, cfired, ctot in rows:
        row = summary.get(target)
        if not row:
            print("FAIL the README names %s, which is not in bench/results/summary.json"
                  % target, file=sys.stderr)
            problems += 1
            continue
        expected = {"confirmed": int(conf), "attacks": int(att), "unstable": int(unst),
                    "blocked": int(blk), "bypass_rate": float(rate),
                    "controls_fired": int(cfired), "controls": int(ctot)}
        for key, claimed in expected.items():
            actual = row.get(key)
            if actual != claimed:
                print("FAIL %s: the README says %s=%s and the committed run says %s"
                      % (target, key, claimed, actual), file=sys.stderr)
                problems += 1
    if problems:
        return 1
    print("ok  the README's results table matches bench/results/summary.json (%d target(s))"
          % len(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
