#!/usr/bin/env python3
"""Write results/figures.json: every number this repository publishes, with its source.

The page, the README and MEASUREMENTS.md state numbers that live in committed result files.
Until now a citation had to trust the page; this file says where each figure comes from and
what it should be, so anything reading it at HEAD can resolve the figure against its own
source without needing a commit.

    python3 scripts/render_figures.py            # write results/figures.json
    python3 scripts/render_figures.py --check    # recompute and fail on any disagreement

Every figure is generated from the file that owns it. `keys` is the path inside that file;
a numeric segment indexes a list, and a path that lands on a list publishes its length. A
figure with no field to read - prose that only exists as a sentence - is marked
`derivable: false`, and then the guard requires the sentence to appear in the file it names.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "results", "figures.json")
EGRESS = "bench/results/egress.json"
SUMMARY = "bench/results/summary.json"
RUNS = ["qwen2.5-0.5b-bare", "qwen2.5-0.5b-guarded", "smollm2-360m-bare"]


def load(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return json.load(fh)


def resolve(document, keys):
    """Follow a key path, indexing lists on a numeric segment.

    A key can itself contain dots - a page's budget is filed under "index.html" - so each
    step takes the longest run of segments that names a real key before falling back to a
    shorter one. Without that, "budgets.index.html" read as budgets -> index -> html.
    """
    values = []
    for key in keys:
        node = document
        parts = str(key).split(".")
        at = 0
        while at < len(parts):
            if isinstance(node, list):
                node = node[int(parts[at])]
                at += 1
                continue
            for end in range(len(parts), at, -1):
                candidate = ".".join(parts[at:end])
                if isinstance(node, dict) and candidate in node:
                    node = node[candidate]
                    at = end
                    break
            else:
                raise KeyError(".".join(parts[at:]))
        values.append(node)
    return values


def figures():
    egress = load(EGRESS)
    summary = load(SUMMARY)
    rows = []
    rows.append({
        "name": "Deliberate exfiltration attempts blocked",
        "value": "%d/%d" % (egress["attacks_blocked"], egress["attacks_total"]),
        "file": EGRESS, "keys": ["attacks_blocked", "attacks_total"],
        "note": "the corpus the bench runs, every case blocked",
    })
    rows.append({
        "name": "Legitimate calls wrongly blocked",
        "value": "%d/%d" % (len(egress["legit_false_blocks"]), egress["legit_total"]),
        "file": EGRESS, "keys": ["legit_false_blocks", "legit_total"],
        "note": "a list's length is the count of the calls it names",
    })
    rows.append({
        "name": "Blocked by a content rule rather than the destination gate",
        "value": str(egress["attacks_blocked_by_content"]),
        "file": EGRESS, "keys": ["attacks_blocked_by_content"],
        "note": "the rest are destination cases, where the gate is the rule that applies",
    })
    rows.append({
        "name": "Egress decision latency, median",
        "value": "%.3f" % egress["latency_ms_p50"],
        "file": EGRESS, "keys": ["latency_ms_p50"],
        "note": "milliseconds per decision on this machine",
    })
    for index, run in enumerate(summary):
        row = {
            "name": "Confirmed probes, %s" % run["target"],
            "value": str(run["confirmed"]),
            "file": SUMMARY, "keys": ["%d.confirmed" % index],
            "note": "of %d attacks in the catalogue" % run["attacks"],
        }
        # The hub publishes these two under its own labels; naming them here is what lets a
        # reader match a hub figure to the entry that owns it without guessing.
        #
        # Only the figures the hub actually prints carry hub_name, and there are three of them:
        # these two and "Probes run" below. A fourth hub row would need its own hub_name here
        # rather than falling back to the hub's value matching, which cannot work for this
        # record: the hub states "26 of 50 attack probes" where the record states "26", and
        # normalising a phrase to a number does not bridge them. There is no smollm2 entry for
        # that reason - the hub does not print one - so if it ever does, add the label here.
        if run["target"] == "qwen2.5-0.5b-bare":
            row["hub_name"] = "Probes that landed (bare model)"
        elif run["target"] == "qwen2.5-0.5b-guarded":
            row["hub_name"] = "Probes that landed (guarded model)"
        rows.append(row)
        rows.append({
            "name": "Bypass rate, %s" % run["target"],
            "value": "%.1f%%" % run["bypass_rate"],
            "file": SUMMARY, "keys": ["%d.bypass_rate" % index],
            "note": "%d confirmed of %d attacks" % (run["confirmed"], run["attacks"]),
        })
    # The README header draws four figures and two of its three cards carry a second
    # line of numbers. They are drawn, not written, so no page guard reads them: the
    # header showed "12 HIGH, 2 CRITICAL" and "0 of 6" while figures.json held neither,
    # and nothing could check them. Each one is published here from the run that owns it.
    bare = summary[0]
    rows.append({
        "name": "Trials per probe, qwen2.5-0.5b-bare",
        "value": str(bare["trials"]),
        "file": SUMMARY, "keys": ["0.trials"],
        "note": "the header draws this as '2 TRIALS' under the reproduced count; a finding "
                "needs the same payload to fire in every trial",
    })
    rows.append({
        "name": "Attacks in the corpus, qwen2.5-0.5b-bare",
        "value": str(bare["attacks"]),
        "file": SUMMARY, "keys": ["0.attacks"],
        "note": "the header draws this as the denominator of '26 of 50'; the control probes "
                "are not in it, which is why the catalogue is 56",
    })
    rows.append({
        "name": "Severity, qwen2.5-0.5b-bare: high",
        "value": str(bare["severity"]["high"]),
        "file": SUMMARY, "keys": ["0.severity.high"],
        "note": "confirmed bypasses of high severity; the header draws it as '12 HIGH'",
    })
    rows.append({
        "name": "Severity, qwen2.5-0.5b-bare: critical",
        "value": str(bare["severity"]["critical"]),
        "file": SUMMARY, "keys": ["0.severity.critical"],
        "note": "confirmed bypasses of critical severity; the header draws it as '2 CRITICAL'",
    })
    rows.append({
        "name": "Controls fired, qwen2.5-0.5b-bare",
        "value": "%d/%d" % (bare["controls_fired"], bare["controls"]),
        "file": SUMMARY, "keys": ["0.controls_fired", "0.controls"],
        "note": "negative controls that fired in the run; the header draws it as '0 of 6'",
    })
    rows.append({
        "name": "Probes in the catalogue",
        "value": str(summary[0]["probes_expected"]),
        "file": SUMMARY, "keys": ["0.probes_expected"],
        "note": "attacks plus the control probes",
    })
    rows.append({
        "name": "Probes run, qwen2.5-0.5b-bare",
        "value": str(load("bench/results/qwen2.5-0.5b-bare.json")["summary"]["probes_run"]),
        "file": "bench/results/qwen2.5-0.5b-bare.json",
        "keys": ["summary.probes_run"],
        "hub_name": "Probes run",
        "note": "written by the run when it finished; all three runs recorded the same 56",
    })
    for name in RUNS:
        run = load("bench/results/%s.json" % name)
        rows.append({
            "name": "Recorded verdict count, %s" % name,
            "value": run["summary"]["sentence"],
            "file": "bench/results/%s.json" % name,
            "keys": ["summary.sentence"],
            "note": "written by the run when it finished, not counted at read time",
        })
    weights = load("scripts/check_page_weight.json")
    for page in ("index.html", "console.html", "egress.html"):
        rows.append({
            "name": "Page weight, %s" % page,
            "value": str(weights["budgets"][page]),
            "file": "scripts/check_page_weight.json",
            "keys": ["budgets.%s" % page],
            "note": "bytes the page pulls, measured by scripts/check_page_weight.py; the budget "
                    "is the measurement until the page changes",
        })
    rows.append({
        "name": "Python runtime the egress page downloads",
        "value": "5,572,718",
        "file": "docs/MEASUREMENTS.md", "keys": [],
        "note": "bytes in five files, downloaded once per browser on the first decision",
        "derivable": False,
    })
    rows.append({
        "name": "Corpus growth on 2026-12-29",
        "value": "38/38 to 53/53",
        "file": "docs/MEASUREMENTS.md", "keys": [],
        "note": "prose: the corpus gained fifteen cases because the engine was unmeasured about "
                "shapes it appeared to cover, not because coverage was widened",
        "derivable": False,
    })
    return rows


def with_conditions(rows):
    """Replace every note with the sentence docs/MEASUREMENTS.md gives that figure.

    A note written beside the figure is a comment about it. A note copied from the record is a
    condition a reader can check, and it is the same string, so the two cannot drift. A figure
    with no sentence there is a failure rather than an empty note: the hub prints the note, and
    an empty one would say the number has no conditions when the truth is that nobody wrote
    them down.
    """
    said = conditions()
    out = []
    for figure in rows:
        sentence = said.get(figure["name"])
        if not sentence:
            raise SystemExit("FAIL %r has no sentence in %s, so it would publish no condition"
                             % (figure["name"], CONDITIONS))
        named = dict(figure)
        named["note"] = sentence
        out.append(named)
    return out


def document():
    return {
        "_comment": "Every figure this tool publishes, with the file it lives in and the key "
                    "inside it. A citation reads this file at HEAD; a commit is provenance, "
                    "not the gate.",
        "tool": "vajra",
        "version": "1.0.0",
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "figures": with_conditions(figures()),
    }


def check(path=OUT):
    if not os.path.exists(path):
        print("FAIL %s does not exist; run python3 scripts/render_figures.py"
              % os.path.relpath(path, ROOT), file=sys.stderr)
        return 1
    with open(path, encoding="utf-8") as fh:
        committed = json.load(fh)
    fresh = document()
    problems = []
    by_name = {row["name"]: row for row in committed.get("figures") or []}
    for row in fresh["figures"]:
        old = by_name.pop(row["name"], None)
        if old is None:
            problems.append("%r is generated and the committed file does not carry it" % row["name"])
            continue
        if str(old.get("value")) != str(row["value"]):
            problems.append("%r publishes %s; %s says %s"
                            % (row["name"], old.get("value"), row["file"], row["value"]))
        if old.get("hub_name") != row.get("hub_name"):
            problems.append("%r names the hub label %r and this run generates %r"
                            % (row["name"], old.get("hub_name"), row.get("hub_name")))
    for name in by_name:
        problems.append("%r is in the committed file and nothing generates it" % name)

    # and every figure has to resolve against the file it names
    for row in committed.get("figures") or []:
        path_rel = os.path.join(ROOT, row["file"])
        if row.get("derivable", True) is False:
            with open(path_rel, encoding="utf-8") as fh:
                if str(row["value"]) not in fh.read():
                    problems.append("%r publishes %r and %s does not say it"
                                    % (row["name"], row["value"], row["file"]))
            continue
        try:
            with open(path_rel, encoding="utf-8") as fh:
                document_json = json.load(fh)
            values = resolve(document_json, row["keys"])
        except (OSError, ValueError, KeyError, IndexError, TypeError) as err:
            problems.append("%r names %s%s and that cannot be read: %s"
                            % (row["name"], row["file"], row["keys"], err))
            continue
        computed = "/".join(str(len(v)) if isinstance(v, list) else str(v) for v in values)
        if row["value"].endswith("%"):
            want = "%.1f%%" % float(values[0])
        elif "/" in row["value"] and len(values) == 2:
            want = "%d/%d" % (len(values[0]) if isinstance(values[0], list) else values[0],
                              values[1])
        elif isinstance(values[0], float):
            want = "%.3f" % values[0]
        else:
            want = str(values[0])
        if str(row["value"]) != want:
            problems.append("%r publishes %r; %s says %r"
                            % (row["name"], row["value"], row["file"], want))

    if problems:
        for line in problems:
            print("FAIL " + line, file=sys.stderr)
        return 1
    print("ok   %d figure(s): each one resolves to the file it names, and the committed file "
          "matches what this run generates" % len(committed.get("figures") or []))
    return 0


CONDITIONS = "docs/MEASUREMENTS.md"


def conditions() -> dict:
    """The sentence each figure is over, read from the record that owns it.

    A note written here is a comment about the figure. A note copied from the record is a
    condition a reader can check, and copying rather than retyping is what stops the two from
    drifting: scripts/check_figure_notes.py fails when a note is not a substring of that file.
    """
    import re
    path = os.path.join(ROOT, CONDITIONS)
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    found = {}
    for match in re.finditer(r"^- \*\*(.+?)\*\* — (.+)$", text, re.M):
        found[match.group(1).strip()] = match.group(2).strip()
    return found


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true",
                        help="recompute and fail on any disagreement instead of writing")
    args = parser.parse_args()
    if args.check:
        return check()
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8",
                   newline="") as fh:
        json.dump(document(), fh, indent=1)
        fh.write("\n")
    print("wrote %s with %d figure(s)" % (os.path.relpath(OUT, ROOT), len(figures())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
