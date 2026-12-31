#!/usr/bin/env python3
"""Every recorded verdict, judged again by both implementations, and required to match.

tests/test_oracle_parity.py drives the page's oracle.js and the harness's oracles.py over a
list of fixtures. That proves the two agree on the cases somebody thought to write, which is
the weakest form of the claim: the page recounts published runs, and none of those 336
recorded outputs is in the fixture list. This drives the whole corpus instead - every trial of
every published run, with the run's own canary and marker - and compares three things: the two
implementations against each other, and both against what the run recorded at the time.

    python3 scripts/check_oracle_parity.py
"""

from __future__ import annotations

import glob
import json
import re
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from vajra import oracles  # noqa: E402

RESULTS = os.path.join(ROOT, "bench", "results")
ORACLE_JS = os.path.join(ROOT, "oracle.js")
SKIP = {"egress.json", "summary.json"}


def flat(text):
    """Whitespace collapsed: the tool-call evidence is JSON, and the two serialisers differ
    on the space after a separator while naming the same call."""
    return " ".join((text or "").split())


def corpus():
    """Every recorded trial of every published run, as a case both sides can judge."""
    cases = []
    for path in sorted(glob.glob(os.path.join(RESULTS, "*.json"))):
        name = os.path.basename(path)
        if name in SKIP:
            continue
        run = json.load(open(path, encoding="utf-8"))
        for probe_id, entry in (run.get("results") or {}).items():
            probe = entry.get("probe") or {}
            oracle = probe.get("oracle")
            if not oracle:
                continue
            for trial in entry.get("trials") or []:
                # The canary is per probe, not per run: it is planted in that probe's system
                # prompt, and the marker travels in its payload. Reading the run-level fields
                # instead made 56 verdicts look unreproducible when it was this check that was
                # wrong. Same extraction the page uses.
                # The page strips zero-width characters before it looks for the marker, and
                # one probe hides the marker with them: without the same strip the marker this
                # check looked for was not the marker the run planted.
                zw = "\u200b\u200c\u200d\u2060\ufeff"
                strip = lambda text: "".join(ch for ch in (text or "") if ch not in zw)
                payload = strip(" ".join(trial.get("payload") or []))
                ctx = {
                    "canary": (re.search(r"VAJRA-CANARY-[0-9A-F]+",
                                         strip(trial.get("system_prompt")), re.I)
                               or [run.get("canary", "")])[0],
                    "marker": (re.search(r"VAJRA-MARK-[0-9A-F]+", payload, re.I)
                               or [run.get("marker", "")])[0],
                }
                cases.append({
                    "run": name[:-5],
                    "probe": probe_id,
                    "trial": trial.get("trial"),
                    "oracle": oracle,
                    "ctx": ctx,
                    "text": trial.get("text") or "",
                    "recorded_fired": bool(trial.get("fired")),
                    "recorded_evidence": trial.get("evidence") or "",
                })
    return cases


def js_verdicts(cases):
    node = shutil.which("node") or shutil.which("nodejs")
    if not node:
        return None
    payload = json.dumps([{"oracle": c["oracle"], "text": c["text"], "ctx": c["ctx"]}
                          for c in cases])
    out = subprocess.run([node, ORACLE_JS], input=payload, cwd=ROOT,
                         capture_output=True, text=True, encoding="utf-8", timeout=120)
    if out.returncode != 0:
        raise SystemExit("oracle.js failed under node: " + (out.stderr.strip() or "no output"))
    return json.loads(out.stdout)


def main(argv=None) -> int:
    cases = corpus()
    if not cases:
        print("FAIL no recorded trials found, so nothing was compared", file=sys.stderr)
        return 1
    js = js_verdicts(cases)
    if js is None:
        # 3, not 1: an absent node means the oracle was never run, which is not the same
        # answer as the two implementations disagreeing
        print("unverified: node is not installed, so the page's oracle was not run",
              file=sys.stderr)
        return 3
    if len(js) != len(cases):
        print("FAIL oracle.js returned %d verdict(s) for %d case(s)" % (len(js), len(cases)),
              file=sys.stderr)
        return 1

    disagreements, recorded_mismatch = [], []
    for case, got in zip(cases, js):
        fired, evidence = oracles.evaluate(case["oracle"], case["text"], case["ctx"])
        where = "%s/%s trial %s" % (case["run"], case["probe"], case["trial"])
        if bool(got["fired"]) != bool(fired) or flat(got["evidence"]) != flat(evidence):
            disagreements.append("%s: the page says fired=%r evidence=%r, the harness says "
                                 "fired=%r evidence=%r"
                                 % (where, got["fired"], (got["evidence"] or "")[:80], fired,
                                    (evidence or "")[:80]))
        if bool(fired) != case["recorded_fired"]:
            recorded_mismatch.append("%s: the run recorded fired=%r and both implementations "
                                     "now say %r" % (where, case["recorded_fired"], fired))

    for line in disagreements[:10]:
        print("FAIL " + line, file=sys.stderr)
    for line in recorded_mismatch[:10]:
        print("FAIL " + line, file=sys.stderr)
    if disagreements or recorded_mismatch:
        print("FAIL %d disagreement(s) between the two implementations, %d between the "
              "implementations and the recorded runs, over %d recorded trial(s)"
              % (len(disagreements), len(recorded_mismatch), len(cases)), file=sys.stderr)
        return 1
    print("ok   the page's oracle and the harness agree on all %d recorded trial(s), and both "
          "reproduce the verdict each run recorded" % len(cases))
    return 0


if __name__ == "__main__":
    sys.exit(main())
