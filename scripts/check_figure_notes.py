#!/usr/bin/env python3
"""Every published figure carries the sentence docs/MEASUREMENTS.md gives it, verbatim.

The hub prints a figure with its note beside it, and it checks the note is a substring of the
record it was told to read. That check is only worth anything if the record actually holds the
sentence - which it did not: all 25 notes were labels written in the generator ("the corpus the
bench runs, every case blocked"), and none of them appeared in any committed document. A label
is a comment about a figure; a condition says what the number is over.

This is the same rule, enforced here rather than at the hub: the note in results/figures.json
must be a substring of docs/MEASUREMENTS.md, so a note cannot drift from the sentence it claims
to quote, and a figure whose conditions nobody wrote down fails instead of publishing an empty
note.

    python3 scripts/check_figure_notes.py
"""

from __future__ import annotations

import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECORD = "docs/MEASUREMENTS.md"
FIGURES = "results/figures.json"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.parse_args(argv)
    with open(os.path.join(ROOT, RECORD), encoding="utf-8") as fh:
        record = fh.read()
    with open(os.path.join(ROOT, FIGURES), encoding="utf-8") as fh:
        figures = (json.load(fh) or {}).get("figures") or []
    if not figures:
        print("FAIL %s holds no figures, so nothing was checked" % FIGURES, file=sys.stderr)
        return 1
    problems = 0
    for figure in figures:
        note = (figure.get("note") or "").strip()
        name = figure.get("name", "?")
        if not note:
            print("FAIL %r publishes no note, so a reader gets the number with no conditions"
                  % name, file=sys.stderr)
            problems += 1
            continue
        if note not in record:
            print("FAIL %r carries a note that is not a sentence in %s: %r"
                  % (name, RECORD, note[:80]), file=sys.stderr)
            problems += 1
    hub = [figure.get("hub_name") for figure in figures if figure.get("hub_name")]
    if problems:
        print("FAIL %d of %d figure(s) publish a note the record does not carry"
              % (problems, len(figures)), file=sys.stderr)
        return 1
    print("ok  %d figure(s) examined, every note a verbatim sentence from %s (%d of them also "
          "named for the hub: %s)" % (len(figures), RECORD, len(hub), ", ".join(hub)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
