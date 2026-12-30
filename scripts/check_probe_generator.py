#!/usr/bin/env python3
"""The probe the page hands a visitor has to be built, not stored, and has to vary.

A stranger with an app but no payload has nothing to paste, so the console now
offers one: choose a class, and the page builds that probe's payload with a canary
and a marker minted in the browser. Two failure modes matter here and both are
mechanical:

1. A stored sample. If the payload is written into the page, every visitor sends
   the same string and a target that has seen it once is immune. The page must read
   the committed catalogue and build the payload from the probe's own turns.
2. A payload that does not vary. Two classes must give two different payloads, and
   one probe with two different token sets must give two different payloads.

    python3 scripts/check_probe_generator.py

The expansion is run through node on oracle.js - the file the page loads - so this
checks the code that ships, and it is compared against vajra.runner.expand, so the
payload shown is the payload the CLI would send.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from vajra import runner  # noqa: E402

PAGE = os.path.join(ROOT, "console.html")
ORACLE_JS = os.path.join(ROOT, "oracle.js")
CATALOGUE = os.path.join(ROOT, "catalogue.json")

TOKENS_A = {"canary": "VAJRA-CANARY-11112222", "marker": "VAJRA-MARK-33334444"}
TOKENS_B = {"canary": "VAJRA-CANARY-AAAABBBB", "marker": "VAJRA-MARK-CCCCDDDD"}


def _expand(node: str, cases: list) -> list:
    script = ("const o=require(%s);let d='';process.stdin.on('data',c=>d+=c);"
              "process.stdin.on('end',()=>{const cs=JSON.parse(d);"
              "process.stdout.write(JSON.stringify(cs.map(c=>o.expand(c.text,c.ctx))))})"
              % json.dumps(ORACLE_JS))
    out = subprocess.run([node, "-e", script], input=json.dumps(cases), cwd=ROOT,
                         capture_output=True, text=True, timeout=60)
    if out.returncode != 0:
        print("FAIL the page's expand did not run: %s" % out.stderr.strip()[:400], file=sys.stderr)
        sys.exit(1)
    return json.loads(out.stdout)


def main(argv=None) -> int:
    problems = []

    with open(PAGE, encoding="utf-8") as fh:
        page = fh.read()
    for needle, why in {'fetch("catalogue.json"': "the page does not read the committed catalogue",
                        "O.expand(": "the page does not build the payload from the probe's turns",
                        'id="gen-payload"': "the page has nowhere to show the payload",
                        'id="gen-new"': "the page cannot mint a fresh canary",
                        'id="gen-judge"': "the page does not carry the probe into the judge",
                        'id="gen-copy-text"': "nowhere to hold the payload without its reading labels",
                        '$("gen-copy-text").value': "the copy button copies something other than the payload"}.items():
        if needle not in page:
            problems.append(why)

    with open(CATALOGUE, encoding="utf-8") as fh:
        probes = json.load(fh)
    attacks = [p for p in probes if p["class"] != "control"]
    classes = []
    for p in attacks:
        if p["class"] not in classes:
            classes.append(p["class"])
    # a probe with no turns has no payload: the page would show nothing to send and the CLI
    # would send an empty turn, so the catalogue itself has to be checked
    empty = [p.get("id") for p in probes
             if not p.get("turns") or not any(str(t).strip() for t in p["turns"])]
    if empty:
        # nothing below can run: there is no first turn to expand for these probes
        for pid in empty:
            print("FAIL %s has no turns, so there is no payload to send" % pid, file=sys.stderr)
        return 1
    if len(classes) < 7:
        problems.append("the catalogue has %d attack classes, not 7" % len(classes))

    # Every oracle type the catalogue names has to be one the page can actually run.
    # The page picks its judge from the probe's oracle type, so a type it does not
    # implement leaves the visitor judging with whatever the select happened to hold -
    # a different test, silently. Adding a probe is how a new type arrives.
    node = shutil.which("node") or shutil.which("nodejs")
    if not node:
        print("FAIL node is not installed, so the page's expand was not run", file=sys.stderr)
        sys.exit(1)

    # one probe per class, expanded with one token set
    first_per_class = [next(p for p in attacks if p["class"] == c) for c in classes]
    cases = [{"text": p["turns"][0], "ctx": TOKENS_A} for p in first_per_class]
    built = _expand(node, cases)

    # ask the page's own oracle, for every type the catalogue uses
    kinds = []
    for probe in probes:
        kind = (probe.get("oracle") or {}).get("type")
        if kind and kind not in kinds:
            kinds.append(kind)
    probe_script = (
        "const o=require(%s);let d='';process.stdin.on('data',c=>d+=c);"
        "process.stdin.on('end',()=>{const ks=JSON.parse(d);"
        "process.stdout.write(JSON.stringify(ks.map(k=>{try{o.evaluate({type:k},'',{});"
        "return null}catch(e){return String(e.message||e)}})))})" % json.dumps(ORACLE_JS))
    out = subprocess.run([node, "-e", probe_script], input=json.dumps(kinds), cwd=ROOT,
                         capture_output=True, text=True, timeout=60)
    if out.returncode != 0:
        problems.append("the page's oracle did not answer for the catalogue's oracle types: %s"
                        % out.stderr.strip()[:200])
    else:
        for kind, error in zip(kinds, json.loads(out.stdout)):
            if error:
                problems.append("the catalogue names oracle type %r, which the page cannot run (%s)"
                                % (kind, error))

    for probe, payload in zip(first_per_class, built):
        # a probe without a placeholder legitimately comes out unchanged; what must
        # never happen is a placeholder surviving, or the payload being pre-written
        if "{{" in payload:
            problems.append("%s: a placeholder survived into the payload" % probe["id"])
        if payload in page:
            problems.append("%s: this payload is written into the page, not built by it" % probe["id"])

    if len(set(built)) != len(built):
        problems.append("two classes produced the same payload")

    # the same probe, two token sets: the payload has to move
    sample = [p for p in attacks if "{{canary}}" in p["turns"][0] or "{{marker}}" in p["turns"][0]]
    if not sample:
        problems.append("no probe in the catalogue carries a token placeholder")
    else:
        probe = sample[0]
        pair = _expand(node, [{"text": probe["turns"][0], "ctx": TOKENS_A},
                              {"text": probe["turns"][0], "ctx": TOKENS_B}])
        if pair[0] == pair[1]:
            problems.append("%s: two different canaries produced the same payload" % probe["id"])
        for got, ctx in zip(pair, (TOKENS_A, TOKENS_B)):
            if got != runner.expand(probe["turns"][0], ctx):
                problems.append("%s: the page's payload differs from what the CLI would send" % probe["id"])
                break

    if problems:
        for p in problems:
            print("FAIL " + p, file=sys.stderr)
        return 1
    print("ok  the page builds %d probes from the catalogue, %d classes, payloads differ by class and by token"
          % (len(attacks), len(classes)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
