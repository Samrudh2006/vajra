#!/usr/bin/env python3
"""The mechanisms HUD's stage count matches the section it counts.

The header read "stage <n> / 6" as a literal while the list under it has seven steps, and the
served page printed "stage 7 / 6" once a reader reached the last one. The count is derived from
the rows in mech.js now; this checks the three places that state it - the rows, the segments and
the printed total - still agree, so the header cannot claim a count the section does not have.

    python3 scripts/check_hud_count.py
"""

from __future__ import annotations

import argparse
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = "index.html"
SCRIPT = "mech.js"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.parse_args(argv)
    try:
        with open(os.path.join(ROOT, PAGE), encoding="utf-8") as fh:
            page = fh.read()
        with open(os.path.join(ROOT, SCRIPT), encoding="utf-8") as fh:
            script = fh.read()
    except OSError as exc:
        print("unverified: %s cannot be read (%s), so the count was not checked" % (PAGE, exc),
              file=sys.stderr)
        return 3
    block = re.search(r'<ol class="mech">(.*?)</ol>', page, re.S)
    hud = re.search(r'<div class="mech-hud" id="mech-hud">(.*?)</div>', page, re.S)
    if not block or not hud:
        print("unverified: the mechanisms list or the HUD was not found in %s" % PAGE,
              file=sys.stderr)
        return 3
    items = re.findall(r"<li([^>]*)>", block.group(1))
    rows = [tag for tag in items if "beat" not in tag]
    seg = re.search(r'<span class="seg"[^>]*>(.*?)</span>', hud.group(1), re.S)
    if not seg:
        print("unverified: the HUD draws no segment row, so the segment count was not read",
              file=sys.stderr)
        return 3
    segs = len(re.findall(r"<i", seg.group(1)))
    stated = re.search(r'id="hud-total">(\d+)<', hud.group(1))
    problems = []
    if not rows:
        problems.append("the list has no countable step")
    if stated is None:
        problems.append('the HUD states no total (no id="hud-total")')
    else:
        total = int(stated.group(1))
        if total != len(rows):
            problems.append("the HUD says / %d but the list has %d step(s)" % (total, len(rows)))
    if segs != len(rows):
        problems.append("the HUD draws %d segment(s) for %d step(s)" % (segs, len(rows)))
    if "rows.length" not in script:
        problems.append("%s does not derive the total from rows.length, so it can drift again"
                        % SCRIPT)
    if problems:
        for problem in problems:
            print("FAIL " + problem, file=sys.stderr)
        return 1
    print("ok  %d step(s): %d segment(s), the HUD states %d, and %s derives the total from the "
          "rows" % (len(rows), segs, int(stated.group(1)), SCRIPT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
