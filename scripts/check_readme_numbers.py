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

# The README also publishes the egress firewall's results, in a second table, and that table
# had no owner: two corpus changes moved the committed run from 51/51 to 53/53 and the README
# still said 51/51, 0/41 and p50 0.078 ms, with every guard green. It is checked here now.
EGRESS = os.path.join(ROOT, "bench", "results", "egress.json")
EGRESS_PAIRS = {
    "deliberate exfiltration attempts blocked": lambda e: "%d/%d" % (e["attacks_blocked"],
                                                                     e["attacks_total"]),
    "legitimate calls wrongly blocked": lambda e: "%d/%d" % (len(e["legit_false_blocks"]),
                                                             e["legit_total"]),
    "decision latency": lambda e: "p50 %s ms, max %s ms" % (e["latency_ms_p50"],
                                                             e["latency_ms_max"]),
}
EGRESS_CONTENT = re.compile(r"(\d+) of the (\d+) were decided by a content rule and "
                            r"(\d+) by the destination gate")

ROW = re.compile(r"\|\s*`([\w.\-]+)`\s*\|\s*([^|]+?)\s*\|\s*\*\*(\d+)/(\d+)\*\*\s*\|\s*"
                 r"(\d+)\s*\|\s*(\d+)\s*\|\s*([\d.]+)%\s*\|\s*(\d+)/(\d+)\s*\|")


def summary_problems(summary) -> int:
    """The summary has to be the runs it claims to summarise.

    Every published number flows from summary.json, so a summary that drifted from the run
    files would make the README, the page and the report consistently wrong together.
    """
    sys.path.insert(0, ROOT)
    from vajra import runner
    problems = 0
    for target, row in sorted(summary.items()):
        path = os.path.join(ROOT, "bench", "results", target + ".json")
        if not os.path.exists(path):
            print("FAIL summary.json names %s, which has no run file" % target, file=sys.stderr)
            problems += 1
            continue
        with open(path, encoding="utf-8") as fh:
            s = runner.summarise(json.load(fh))
        actual = {"confirmed": s["confirmed"], "attacks": s["attacks"],
                  "unstable": s["unstable"], "blocked": s["blocked"], "errors": s["errors"],
                  "bypass_rate": s["bypass_rate"],
                  "controls_fired": s["controls"]["fired"],
                  "controls": sum(s["controls"].values())}
        for key, value in actual.items():
            if row.get(key) != value:
                print("FAIL summary.json says %s %s=%r and its own run file says %r"
                      % (target, key, row.get(key), value), file=sys.stderr)
                problems += 1
    return problems


def egress_problems(text, egress):
    """The README's egress table and the sentence under it, against the committed run."""
    problems = 0
    checked = 0
    for label, value in EGRESS_PAIRS.items():
        found = re.search(r"\|\s*%s\s*\|\s*\*{0,2}([^|*]+?)\*{0,2}\s*\|"
                          % re.escape(label), text)
        if not found:
            print("FAIL the README no longer states %r - if the row was reworded, update the "
                  "label here rather than dropping the check" % label, file=sys.stderr)
            problems += 1
            continue
        checked += 1
        claimed = found.group(1).strip()
        actual = value(egress)
        if claimed != actual:
            print("FAIL the README says %s = %r and the committed run gives %r"
                  % (label, claimed, actual), file=sys.stderr)
            problems += 1
    sentence = EGRESS_CONTENT.search(text)
    if not sentence:
        print("FAIL the README no longer says how many egress cases a content rule decided",
              file=sys.stderr)
        problems += 1
    else:
        checked += 1
        content, total, gate = (int(group) for group in sentence.groups())
        if content != egress["attacks_blocked_by_content"]:
            print("FAIL the README says %d cases were decided by a content rule and the run "
                  "gives %d" % (content, egress["attacks_blocked_by_content"]), file=sys.stderr)
            problems += 1
        if gate != egress["attacks_blocked_by_destination"]:
            print("FAIL the README says %d cases were decided by the destination gate and the "
                  "run gives %d" % (gate, egress["attacks_blocked_by_destination"]),
                  file=sys.stderr)
            problems += 1
        if total != egress["attacks_total"]:
            print("FAIL the README sums the egress corpus to %d cases and the run holds %d"
                  % (total, egress["attacks_total"]), file=sys.stderr)
            problems += 1
    return problems, checked


def main(argv=None) -> int:
    with open(README, encoding="utf-8") as fh:
        text = fh.read()
    with open(SUMMARY, encoding="utf-8") as fh:
        summary = {row["target"]: row for row in json.load(fh)}

    problems = summary_problems(summary)

    rows = ROW.findall(text)
    if not rows:
        print("FAIL the README has no results table this guard can read - if the table was "
              "reworded, update the pattern here rather than dropping the check",
              file=sys.stderr)
        return 1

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
    with open(EGRESS, encoding="utf-8") as fh:
        egress = json.load(fh)
    egress_count, egress_checked = egress_problems(text, egress)
    problems += egress_count

    if problems:
        return 1
    print("ok  the README's results table matches bench/results/summary.json (%d target(s)), "
          "and its egress figures match bench/results/egress.json (%d figure(s))"
          % (len(rows), egress_checked))
    return 0


if __name__ == "__main__":
    sys.exit(main())
