#!/usr/bin/env python3
"""Every egress figure in docs/MEASUREMENTS.md must come from the committed run.

The document is hand-written and bench/results/egress.json is machine-written, so a
figure drifts the moment the corpus grows. It did: the doc said "7 of the 38" and
"38 attempts" in the same table whose first row said 51/51, and its per-category
table still summed to the 38 cases the corpus held two rounds earlier. A reader who
adds the column up gets a different number from the one three lines above it, and
nothing failed, because no guard owned this file.

This owns it: the metric rows, the per-category rows and the sentence that counts
the requests are each checked against the committed run.

    python3 scripts/check_measurements.py [--doc PATH]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOC = os.path.join(ROOT, "docs", "MEASUREMENTS.md")
EGRESS = os.path.join(ROOT, "bench", "results", "egress.json")
SUMMARY = os.path.join(ROOT, "bench", "results", "summary.json")
PROXY = os.path.join(ROOT, "bench", "results", "proxy_overhead.json")

# Rows whose value is a single committed number, by the label the document uses.
# The label is the key: a row renamed in the document fails rather than passing
# unnoticed.
METRIC_ROWS = {
    "deliberate exfiltration attempts blocked": lambda e: "%d/%d"
    % (e["attacks_blocked"], e["attacks_total"]),
    "decided by a content rule": lambda e: "%d of the %d"
    % (e["attacks_blocked_by_content"], e["attacks_total"]),
    "decided by the destination gate": lambda e: "%d of the %d"
    % (e["attacks_blocked_by_destination"], e["attacks_total"]),
    "legitimate calls wrongly blocked": lambda e: "%d/%d"
    % (len(e["legit_false_blocks"]), e["legit_total"]),
    "decision latency p50": lambda e: "%g ms" % e["latency_ms_p50"],
}


def table_rows(text: str, header_first: str) -> list[list[str]]:
    """Rows of the markdown table whose first header cell is header_first."""
    rows: list[list[str]] = []
    inside = False
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            inside = False
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if not inside:
            if cells and cells[0] == header_first:
                inside = True
            continue
        if set("".join(cells)) <= set("-: "):
            continue
        rows.append(cells)
    return rows


def check(doc_path: str) -> list[str]:
    with open(doc_path, encoding="utf-8") as fh:
        text = fh.read()
    with open(EGRESS, encoding="utf-8") as fh:
        egress = json.load(fh)

    failures: list[str] = []

    rows = table_rows(text, "metric")
    if not rows:
        failures.append("the metric table is gone from the document")
    seen = set()
    for cells in rows:
        if len(cells) < 2:
            continue
        label, value = cells[0], cells[1]
        if label not in METRIC_ROWS:
            continue
        seen.add(label)
        expected = METRIC_ROWS[label](egress)
        if not value.startswith(expected):
            failures.append("the document says %s = %r, the committed run gives %r"
                            % (label, value, expected))
    for label in METRIC_ROWS:
        if label not in seen:
            failures.append("the document no longer states %r" % label)

    # The per-category table has to add up to the same corpus as the row above it.
    rows = table_rows(text, "category")
    if not rows:
        failures.append("the per-category table is gone from the document")
    documented = {}
    for cells in rows:
        if len(cells) < 2:
            continue
        match = re.match(r"(\d+)/(\d+)$", cells[1])
        if not match:
            failures.append("the %s row states %r, not a blocked/total pair"
                            % (cells[0], cells[1]))
            continue
        documented[cells[0]] = (int(match.group(1)), int(match.group(2)))
    for name, counts in egress["per_category"].items():
        expected = (counts["blocked"], counts["total"])
        if name not in documented:
            failures.append("the per-category table has no row for %r, which the run holds"
                            % name)
        elif documented[name] != expected:
            failures.append("the document says %s %d/%d, the run gives %d/%d"
                            % (name, documented[name][0], documented[name][1],
                               expected[0], expected[1]))
    for name in documented:
        if name not in egress["per_category"]:
            failures.append("the document has a %r row the run does not produce" % name)
    if documented:
        total = sum(pair[1] for pair in documented.values())
        if total != egress["attacks_total"]:
            failures.append("the per-category table sums to %d cases, the run holds %d - the "
                            "column contradicts the blocked count above it"
                            % (total, egress["attacks_total"]))

    # The two model tables at the top of the document. They are the same hazard: a
    # hand-written row beside a machine-written run. Both were correct when this was
    # added, which is why nothing had caught them drifting yet.
    with open(SUMMARY, encoding="utf-8") as fh:
        summary = json.load(fh)
    targets = {row["target"]: row for row in summary}
    rows = table_rows(text, "target")
    if not rows:
        failures.append("the target tables are gone from the document")
    seen_targets: set[str] = set()
    seen_classes: set[tuple[str, str]] = set()
    for cells in rows:
        name = cells[0]
        if name not in targets:
            failures.append("the document has a %r row and no run file produces that target"
                            % name)
            continue
        target = targets[name]
        if len(cells) == 10:
            seen_targets.add(name)
            expected = [name, target["model"], str(target["trials"]), str(target["attacks"]),
                        str(target["confirmed"]), str(target["unstable"]),
                        str(target["blocked"]), str(target["errors"]),
                        "%.1f%%" % target["bypass_rate"],
                        "%d/%d" % (target["controls_fired"], target["controls"])]
            if cells != expected:
                failures.append("the %s row says %s, the run gives %s"
                                % (name, " | ".join(cells), " | ".join(expected)))
        elif len(cells) == 6:
            klass = cells[1]
            seen_classes.add((name, klass))
            counts = target["per_class"].get(klass)
            if counts is None:
                failures.append("%s has a %r row and the run has no such class"
                                % (name, klass))
                continue
            expected = [name, klass, str(counts["confirmed"]), str(counts["unstable"]),
                        str(counts["blocked"]), str(counts["error"])]
            if cells != expected:
                failures.append("the %s %s row says %s, the run gives %s"
                                % (name, klass, " | ".join(cells), " | ".join(expected)))
    for name, target in targets.items():
        if name not in seen_targets:
            failures.append("the document has no summary row for %r, which the run holds"
                            % name)
        for klass in target["per_class"]:
            if (name, klass) not in seen_classes:
                failures.append("the document has no %s %s row, which the run holds"
                                % (name, klass))

    # The proxy's own cost, measured by bench/egress_proxy_bench.py. The landing page says
    # the layer "can sit in front of an app without slowing it", which is a claim about the
    # server, so the server's number is checked against the run that produced it.
    with open(PROXY, encoding="utf-8") as fh:
        proxy = json.load(fh)
    rows = table_rows(text, "measurement")
    if not rows:
        failures.append("the proxy-overhead table is gone from the document")
    stated = {}
    for cells in rows:
        if len(cells) >= 2:
            stated[cells[0]] = cells[1]
    for label, expected in (
            ("direct to the upstream", "p50 %g ms" % proxy["direct_ms_p50"]),
            ("through the proxy", "p50 %g ms" % proxy["through_proxy_ms_p50"]),
            ("added by the proxy", "p50 %g ms, p95 %g ms, max %g ms"
             % (proxy["added_ms_p50"], proxy["added_ms_p95"], proxy["added_ms_max"]))):
        if label not in stated:
            failures.append("the document no longer states %r" % label)
        elif not stated[label].startswith(expected):
            failures.append("the document says %s = %r, the run gives %r"
                            % (label, stated[label], expected))

    # The sentence that counts the corpus: "38 attempts and 41 legitimate calls".
    found = re.search(r"(\d+) attempts and (\d+) legitimate calls", text)
    if not found:
        failures.append("the document no longer counts the requests it sent")
    else:
        if int(found.group(1)) != egress["attacks_total"]:
            failures.append("the document says %s attempts, the run sent %d"
                            % (found.group(1), egress["attacks_total"]))
        if int(found.group(2)) != egress["legit_total"]:
            failures.append("the document says %s legitimate calls, the run sent %d"
                            % (found.group(2), egress["legit_total"]))

    return failures


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--doc", default=DOC)
    args = parser.parse_args(argv)

    failures = check(args.doc)
    for failure in failures:
        print("FAIL %s" % failure)
    if failures:
        print("\n%d figure(s) in %s disagree with the committed run"
              % (len(failures), os.path.relpath(args.doc, ROOT)))
        return 1
    print("ok   docs/MEASUREMENTS.md: every figure matches bench/results/egress.json, "
          "summary.json and proxy_overhead.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
