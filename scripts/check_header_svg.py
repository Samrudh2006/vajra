#!/usr/bin/env python3
"""The figures drawn into the README header must be the figures a result file owns.

docs/img/vajra-header.svg is the first thing anyone sees on the repository page. Its
numbers are drawn as text nodes inside the SVG, so no page guard reads them and no token
sweep sees them. The header drew "12 HIGH, 2 CRITICAL" and "0 of 6" while
results/figures.json held no entry for either: two figures nobody could check, on the
image that opens the README.

This reads the numbers out of the SVG's own text nodes, matches each to the label it is
drawn above, resolves the label's figures in results/figures.json, and compares the
digits. Any text node carrying a digit that this check does not know about fails, so a
figure added to the drawing cannot go unchecked.

Ported from chainfish's scripts/check_header_svg.py (commit 8e18946), where the same
check caught a header that drew "210 of 29" over an eval that said 29 of 29.

    python3 scripts/check_header_svg.py
"""

from __future__ import annotations

import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SVG = os.path.join(ROOT, "docs", "img", "vajra-header.svg")
README = os.path.join(ROOT, "README.md")
FIGURES = os.path.join(ROOT, "results", "figures.json")

# What each drawn figure is, by the label drawn under it. A figure is checked against the
# figures.json entries named here, in order: their digits, read left to right, have to be
# the digits the header draws. A label the header no longer carries fails, so a card cannot
# be removed from the drawing and take its check with it.
LABELS = (
    ("INJECTIONS REPRODUCED",
     ("Confirmed probes, qwen2.5-0.5b-bare", "Attacks in the corpus, qwen2.5-0.5b-bare")),
    ("BYPASS RATE", ("Bypass rate, qwen2.5-0.5b-bare",)),
    ("CONTROLS FIRED", ("Controls fired, qwen2.5-0.5b-bare",)),
)

# The second line under a card is a figure too. It is named by the label above it, because
# nothing else in the drawing says what it counts.
SUBLINES = (
    ("BYPASS RATE", ("Severity, qwen2.5-0.5b-bare: high",
                     "Severity, qwen2.5-0.5b-bare: critical")),
)

# Text nodes that carry digits and are not figures. Each one says what it is.
ALLOWED = {
    "qwen2.5-0.5b, 2 TRIALS": "the model name, and the trial count the run recorded",
    "every figure comes from a committed result file in this repository · "
    "samrudh2006.github.io/vajra/": "the footer sentence and the site address; its digits are "
                                    "in the URL",
}

NUMBER = re.compile(r"\d+(?:\.\d+)?")


def digits(text):
    """The numbers in a piece of text, in the order they are drawn."""
    return tuple(NUMBER.findall(text))


def texts_in(svg):
    return [text.strip() for text in re.findall(r">([^<>]{1,200})<", svg) if text.strip()]


def main(argv=None) -> int:
    with open(SVG, encoding="utf-8") as fh:
        svg = fh.read()
    with open(README, encoding="utf-8") as fh:
        readme = fh.read()
    with open(FIGURES, encoding="utf-8") as fh:
        published = {row["name"]: row["value"] for row in json.load(fh)["figures"]}

    texts = texts_in(svg)
    problems = []
    checked = []

    def figure_digits(names, where):
        values = []
        for name in names:
            if name not in published:
                problems.append("%s needs the figure %r, and results/figures.json has no "
                                "entry for it" % (where, name))
                return None
            values.append(published[name])
        return digits(" ".join(values))

    for label, names in LABELS:
        if label not in texts:
            problems.append("the header no longer draws %r, so its figure cannot be checked"
                            % label)
            continue
        at = texts.index(label)
        drawn = texts[at - 1] if at else ""
        expected = figure_digits(names, label)
        if expected is None:
            continue
        checked.append(drawn)
        if digits(drawn) != expected:
            problems.append("the header draws %r above %r; %s give %s"
                            % (drawn, label, ", ".join(names), " ".join(expected)))
        if drawn not in readme:
            problems.append("the README alt text does not state %r, the figure the header "
                            "draws for %r" % (drawn, label))

    for label, names in SUBLINES:
        if label not in texts:
            continue
        at = texts.index(label)
        drawn = texts[at + 1] if at + 1 < len(texts) else ""
        expected = figure_digits(names, label + " sub-line")
        if expected is None:
            continue
        checked.append(drawn)
        if digits(drawn) != expected:
            problems.append("the header draws %r under %r; %s give %s"
                            % (drawn, label, ", ".join(names), " ".join(expected)))
        if drawn not in readme:
            problems.append("the README alt text does not state %r, the figure the header "
                            "draws under %r" % (drawn, label))

    # "NONE OF THE SIX FIRED" is a sentence about the controls, so it is checked against
    # them: a header that drew one fired control and kept the sentence would be saying two
    # things at once.
    if "NONE OF THE SIX FIRED" in texts:
        controls = published.get("Controls fired, qwen2.5-0.5b-bare")
        if controls is None:
            problems.append("the header says NONE OF THE SIX FIRED and figures.json holds no "
                            "controls figure to check it against")
        elif digits(controls)[0] != "0":
            problems.append("the header says NONE OF THE SIX FIRED and the run recorded %s "
                            "controls fired" % controls)

    # Every text node with a digit in it is either a figure this check read, a label it
    # knows, or one of the allowed non-figures above. Anything else is a drawn number
    # nobody can resolve.
    known = set(checked) | {label for label, _ in LABELS} | {label for label, _ in SUBLINES}
    known.add("NONE OF THE SIX FIRED")
    for text in texts:
        if not digits(text) or text in known or text in ALLOWED:
            continue
        problems.append("the header draws %r, which is not a figure this check knows about; "
                        "publish it in results/figures.json and name it here, or take it out"
                        % text)

    if problems:
        for problem in problems:
            print("header: " + problem, file=sys.stderr)
        return 1
    print("header: %d drawn figure(s) match results/figures.json, and the README alt text "
          "states them" % len(checked))
    return 0


if __name__ == "__main__":
    sys.exit(main())
