"""A summary row is a claim about a whole run.

bench/measure.py --report writes one row per target from whatever the run file holds. A run
that stopped early leaves a row that looks exactly like a finished one: same columns, a rate
over the probes it reached. This guard refuses such a row, so a partial run cannot be
published as a measurement of the catalogue.
"""

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUMMARY = os.path.join(ROOT, "bench", "results", "summary.json")


def main(argv=None):
    if not os.path.exists(SUMMARY):
        print("FAIL bench/results/summary.json is not in the repository", file=sys.stderr)
        return 1
    with open(SUMMARY, encoding="utf-8") as fh:
        rows = json.load(fh)
    if not rows:
        print("FAIL summary.json holds no rows", file=sys.stderr)
        return 1
    problems = []
    for row in rows:
        name = row.get("target", "?")
        if not row.get("complete", False):
            problems.append("%s is a partial run: %s of %s probes%s"
                            % (name, row.get("probes_recorded"), row.get("probes_expected"),
                               (", " + str(row["stopped_early"])) if row.get("stopped_early") else ""))
        elif row.get("probes_recorded") != row.get("probes_expected"):
            problems.append("%s says complete but holds %s of %s probes"
                            % (name, row.get("probes_recorded"), row.get("probes_expected")))
        elif row.get("stopped_early"):
            problems.append("%s says complete but also says it stopped early: %s"
                            % (name, row["stopped_early"]))
        elif row.get("bypass_rate") is None:
            problems.append("%s is complete and has no bypass_rate" % name)
    if problems:
        for p in problems:
            print("FAIL " + p, file=sys.stderr)
        return 1
    print("ok  every summary row covers the whole catalogue (%d row(s), %s probes)"
          % (len(rows), rows[0].get("probes_expected")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
