#!/usr/bin/env python3
"""Every run file states the counts a reader cites, and the rows agree with them.

The page published "26 of 56 landed" while no committed file said 26 or 56: the figure was
counted from the rows at read time, which leaves the page as the only witness of its own
number. Each run now carries a summary block written when the run finishes. This checks the
block is there and that a recount of the file's own rows still produces it, so a hand-edited
row cannot leave a sentence behind that the rows no longer support.

    python3 scripts/check_run_summary.py
"""

from __future__ import annotations

import glob
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESULTS = os.path.join(ROOT, "bench", "results")
SKIP = {"egress.json", "summary.json"}


def main(argv=None) -> int:
    failures = []
    files = sorted(f for f in glob.glob(os.path.join(RESULTS, "*.json"))
                   if os.path.basename(f) not in SKIP)
    for path in files:
        name = os.path.basename(path)
        record = json.load(open(path, encoding="utf-8"))
        rows = record.get("results") or {}
        block = record.get("summary")
        # A latency measurement has no probe rows to recount, so a summary block here
        # would be a block of zeroes dressed as a count. It says so with its own "kind",
        # and it has to have no rows at all: a probe run that claimed to be a latency
        # measurement would be skipping the check it most needs.
        if record.get("kind") == "latency":
            if record.get("results"):
                failures.append("%s says it is a latency measurement and holds probe rows, "
                                "so it is a run file skipping its own summary" % name)
            continue
        if not block:
            failures.append("%s has no summary block, so anything citing it is the witness "
                            "of its own figure" % name)
            continue
        landed = sum(1 for e in rows.values() if e.get("verdict") == "confirmed")
        run = len(rows)
        for key, want in (("landed", landed), ("probes_run", run)):
            if block.get(key) != want:
                failures.append("%s summary says %s %r, its rows give %r"
                                % (name, key, block.get(key), want))
        if block.get("sentence") != "%d of %d landed" % (landed, run):
            failures.append("%s summary sentence %r does not match its rows (%d of %d)"
                            % (name, block.get("sentence"), landed, run))
        if not block.get("counted_by"):
            failures.append("%s summary does not say who counted it" % name)

    summary_path = os.path.join(RESULTS, "summary.json")
    if os.path.exists(summary_path):
        for row in json.load(open(summary_path, encoding="utf-8")):
            path = os.path.join(RESULTS, row["target"] + ".json")
            if not os.path.exists(path):
                failures.append("summary.json carries %s and no run file exists" % row["target"])
                continue
            block = json.load(open(path, encoding="utf-8")).get("summary") or {}
            if row.get("confirmed") != block.get("landed"):
                failures.append("summary.json says %s confirmed %r, its run file says %r"
                                % (row["target"], row.get("confirmed"), block.get("landed")))

    if failures:
        for line in failures:
            print("FAIL " + line, file=sys.stderr)
        return 1
    print("ok   %d run file(s) state their own counts, and the rows still produce them"
          % len(files))
    return 0


if __name__ == "__main__":
    sys.exit(main())
