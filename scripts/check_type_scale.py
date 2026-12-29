#!/usr/bin/env python3
"""One type scale, held to seven sizes.

The landing page carried 24 distinct rendered font sizes: 9.5, 10, 10.5, 11, 11.5, 12, 12.5,
13, 13.5, 14, 14.5, 15, 15.5, 16, 18, 18.72, 21, 24, 25, 27, 30, 33, 44, plus an em value
that resolved differently under each parent. Sizes that close together read as noise: the eye
sees no hierarchy, only inconsistency. openai.com's front page, measured the same way, uses
seven: 48, 28, 24, 20, 16, 14, 13.

This guard holds the page to seven, and to the seven it declares:

    11   mono labels, tags, table meta
    13   secondary text, captions, dense tables
    14   small body
    16   body, h3
    20   h2 lead-ins, card titles
    28   section headings
    44   the hero statement

    python3 scripts/check_type_scale.py
    python3 scripts/check_type_scale.py --page console.html

A size outside the set fails: that is how the scale came apart the first time.
"""

from __future__ import annotations

import argparse
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCALE = {11, 13, 14, 16, 20, 28, 44}

SIZE_PX = re.compile(r"font-size:\s*([0-9.]+)px")
FONT_SHORT = re.compile(r"font:\s*(?:\d{3}\s+)?([0-9.]+)px/")
SIZE_EM = re.compile(r"font-size:\s*([0-9.]+)(?:em|rem)")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--page", default="index.html")
    ap.add_argument("--root", default=ROOT)
    args = ap.parse_args(argv)

    path = os.path.join(args.root, args.page)
    with open(path, encoding="utf-8") as fh:
        text = fh.read()

    found = {}
    for pattern in (SIZE_PX, FONT_SHORT):
        for value in pattern.findall(text):
            size = float(value)
            found[size] = found.get(size, 0) + 1
    ems = SIZE_EM.findall(text)
    if ems:
        print("FAIL %s declares %d size(s) in em/rem (%s): a size that scales with its parent "
              "is a size nobody chose" % (args.page, len(ems), ", ".join(sorted(set(ems)))))
        return 1

    declarations = sum(found.values())
    stray = sorted(size for size in found if size not in SCALE)
    if not declarations:
        print("FAIL %s declares no font size at all - this run examined nothing" % args.page)
        return 1
    if stray:
        print("FAIL %s uses %d size(s) outside the scale: %s (the scale is %s)"
              % (args.page, len(stray), ", ".join("%gpx" % s for s in stray),
                 "/".join("%d" % s for s in sorted(SCALE))))
        return 1
    print("ok   %s: %d font size(s), every one on the scale %s, across %d declaration(s)"
          % (args.page, len(found), "/".join(str(int(s)) for s in sorted(SCALE)), declarations))
    return 0


if __name__ == "__main__":
    sys.exit(main())
