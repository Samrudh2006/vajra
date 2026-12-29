#!/usr/bin/env python3
"""vajra's palette has to be one palette, and it has to be readable.

Three pages carry the same colours by copying custom properties, and a colour changed on
one page and not the others is how a set starts to look like three projects. The pairs that
matter also have to clear WCAG AA for body text: a muted caption that measures 3.5:1 is a
caption half the readers skip.

    python3 scripts/check_palette.py
"""

from __future__ import annotations

import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGES = ["index.html", "console.html", "egress.html"]
# The README header is drawn, not styled: its colours are literal hex in an SVG, so it
# never inherited the set's palette and shipped a paper, an ink and an orange accent that
# appear on no page. It is held to the same set now.
HEADER = os.path.join("docs", "img", "vajra-header.svg")

# the pairs a reader actually reads: (foreground, background, what it is)
PAIRS = [
    ("--ink", "--paper", "body text on the ground"),
    ("--soft", "--paper", "secondary text on the ground"),
    ("--muted", "--paper", "captions and sources on the ground"),
    ("--accent", "--paper", "links and the accent on the ground"),
    ("--brick", "--paper", "a fired verdict on the ground"),
    ("--green", "--paper", "a clean verdict on the ground"),
    ("--ochre", "--paper", "section kickers on the ground"),
    ("--ink", "--card", "body text on a card"),
    ("--muted", "--card", "captions on a card"),
]

AA = 4.5


def _root_values(text):
    """The custom properties of the first :root block, which every page starts from."""
    block = re.search(r":root\{([^}]*)\}", text)
    if not block:
        return {}
    return dict(re.findall(r"(--[a-z0-9-]+):\s*(#[0-9a-fA-F]{3,8})", block.group(1)))


def _luminance(colour):
    colour = colour.lstrip("#")
    if len(colour) == 3:
        colour = "".join(c * 2 for c in colour)
    channels = [int(colour[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(a, b):
    high, low = max(_luminance(a), _luminance(b)), min(_luminance(a), _luminance(b))
    return (high + 0.05) / (low + 0.05)


def main() -> int:
    palettes = {}
    for page in PAGES:
        with open(os.path.join(ROOT, page), encoding="utf-8") as fh:
            palettes[page] = _root_values(fh.read())

    problems = []
    base = palettes[PAGES[0]]
    if not base:
        print("FAIL no :root palette found in %s" % PAGES[0], file=sys.stderr)
        return 1

    for page, values in palettes.items():
        if not values:
            problems.append("%s has no :root palette" % page)
            continue
        for name, colour in base.items():
            if name in values and values[name].lower() != colour.lower():
                problems.append("%s sets %s to %s, the set's palette says %s"
                                % (page, name, values[name], colour))

    for fg, bg, what in PAIRS:
        if fg not in base or bg not in base:
            problems.append("the palette no longer defines %s or %s for %r" % (fg, bg, what))
            continue
        ratio = contrast(base[fg], base[bg])
        if ratio < AA:
            problems.append("%s measures %.2f:1, under %.1f:1 (%s on %s)"
                            % (what, ratio, AA, base[fg], base[bg]))

    header_path = os.path.join(ROOT, HEADER)
    if os.path.exists(header_path):
        with open(header_path, encoding="utf-8") as fh:
            drawn = set(re.findall(r"#[0-9a-fA-F]{6}", fh.read()))
        declared = {colour.lower() for colour in base.values()}
        for colour in sorted(drawn):
            if colour.lower() not in declared:
                problems.append("%s draws %s, which no page declares: the header is the "
                                "first thing a reader sees and it is not on the set's palette"
                                % (HEADER, colour))

    if problems:
        for problem in problems:
            print("FAIL " + problem, file=sys.stderr)
        return 1

    lowest = min(contrast(base[fg], base[bg]) for fg, bg, _ in PAIRS
                 if fg in base and bg in base)
    print("ok  one palette across %d pages, every text pair at or above %.1f:1 "
          "(lowest %.2f:1)" % (len(PAGES), AA, lowest))
    return 0


if __name__ == "__main__":
    sys.exit(main())
