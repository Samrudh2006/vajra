#!/usr/bin/env python3
"""The README's class table states the counts the catalogue actually holds.

The table under "Seven attack classes" is a claim a reader can act on - eight probes of direct
instruction override, five of tool abuse, six negative controls - and nothing checked it. It has
no source column, so the row checker skips it; it is not the results table, so the numbers guard
does not read it either. A class that grew by one probe would leave the README stating a figure
nobody measured, which is the same fault the sourced rows were being protected from.

The rows are compared in order against the classes in the catalogue, and the control count against
the sentence beneath the table. The heading's own number is a claim too: "Seven" has to be the
number of rows.

    python3 scripts/check_readme_classes.py
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
README = os.path.join(ROOT, "README.md")
CATALOGUE = os.path.join(ROOT, "catalogue.json")
WORD = {3: "Three", 4: "Four", 5: "Five", 6: "Six", 7: "Seven", 8: "Eight", 9: "Nine",
        10: "Ten", 11: "Eleven", 12: "Twelve"}
HEADING = re.compile(r"^##\s+(\w+)\s+attack classes\s*$")
CONTROLS = re.compile(r"Plus\s+(\d+)\s+negative controls")


def catalogue_counts():
    with open(CATALOGUE, encoding="utf-8") as fh:
        probes = json.load(fh)
    order, counts = [], {}
    for probe in probes:
        name = probe["class"]
        if name not in counts:
            order.append(name)
            counts[name] = 0
        counts[name] += 1
    return order, counts


def table_rows(lines):
    """(heading word, [(class, probes)], control sentence count) from the README."""
    heading_word = None
    rows = []
    controls = None
    inside = False
    for line in lines:
        found = HEADING.match(line.strip())
        if found:
            heading_word = found.group(1)
            inside = True
            continue
        if inside:
            if line.startswith("## "):
                inside = False
                continue
            control = CONTROLS.search(line)
            if control:
                controls = int(control.group(1))
                inside = False
                continue
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) < 2 or cells[0] in ("class", "") or set(cells[0]) <= set("-"):
                continue
            if re.fullmatch(r"\d+", cells[1]):
                rows.append((cells[0], int(cells[1])))
    return heading_word, rows, controls


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.parse_args(argv)
    try:
        with open(README, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except OSError:
        print("unverified: README.md could not be read, so no table was found", file=sys.stderr)
        return 3
    heading_word, rows, controls = table_rows(lines)
    if not rows:
        print("unverified: no class table with numeric probe counts was found in README.md, so "
              "nothing was compared and this is not a pass", file=sys.stderr)
        return 3
    order, counts = catalogue_counts()
    classes = [name for name in order if name != "control"]
    problems = []
    if len(rows) != len(classes):
        problems.append("the README lists %d class row(s) and the catalogue holds %d non-control "
                        "class(es): %s" % (len(rows), len(classes), ", ".join(classes)))
    for (label, stated), name in zip(rows, classes):
        if stated != counts[name]:
            problems.append("the row %r states %d probe(s) and the catalogue holds %d in %s"
                            % (label, stated, counts[name], name))
    if heading_word is not None:
        expected = WORD.get(len(rows))
        if expected and heading_word != expected:
            problems.append("the heading says %r attack classes and the table has %d row(s)"
                            % (heading_word, len(rows)))
    if controls is None:
        problems.append("no 'Plus N negative controls' sentence follows the table, so the control "
                        "count is stated nowhere this can read")
    elif controls != counts.get("control", 0):
        problems.append("the sentence says %d negative control(s) and the catalogue holds %d"
                        % (controls, counts.get("control", 0)))
    for problem in problems:
        print("FAIL " + problem, file=sys.stderr)
    if problems:
        print("FAIL %d problem(s) in the README's class table" % len(problems), file=sys.stderr)
        return 1
    print("ok  %d class row(s) and %d control(s) match the catalogue, and the heading's number "
          "matches the rows" % (len(rows), controls))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
