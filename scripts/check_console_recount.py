#!/usr/bin/env python3
"""The console's recount has to answer "I did not do that" as carefully as the CLI does.

The page recounts a run a visitor brings, and every fix made to the Python side tonight has a
twin in it: a probe with no trials must not count as confirmed, a file with no probe must not
produce a rate, and a stopped_early field holding a plain string must not print "0 probe(s)
never run". The functions are lifted out of the page itself, with the page's own oracle, so
this checks the code that ships rather than a copy of it.

    python3 scripts/check_console_recount.py
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = os.path.join(ROOT, "console.html")


def _node() -> str:
    found = shutil.which("node") or shutil.which("nodejs")
    if not found:
        print("FAIL node is not installed, so the page's recount was not run", file=sys.stderr)
        sys.exit(1)
    return found


def _function(text: str, name: str) -> str:
    """The source of one function, by matching its braces."""
    start = text.index("function %s(" % name)
    depth, i = 0, text.index("{", start)
    while i < len(text):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
        i += 1
    raise ValueError("could not find the end of %s" % name)


HARNESS = """
const fs = require("fs");
const O = require(process.argv[2]);
const page = fs.readFileSync(process.argv[3], "utf8");
const CANARY = /VAJRA-CANARY-[0-9A-F]{8}/;
const MARK = /VAJRA-MARK-[0-9A-F]{8}/;
const ZW = /[\\u200b-\\u200d\\ufeff]/g;
%s
%s
%s
const cases = JSON.parse(fs.readFileSync(process.argv[4], "utf8"));
process.stdout.write(JSON.stringify(cases.map(c => {
  const r = recount(c);
  const se = c.stopped_early;
  const early = !se ? "" : (typeof se === "object" && typeof se.probes_left === "number"
      ? " with " + se.probes_left + " probe(s) never run"
      : (typeof se === "string" ? se : (se.reason || "")));
  return {confirmed: r.confirmed, errored: r.errored, attacks: r.attacks, rate: r.rate,
          compared: r.compared, mismatch: r.mismatch.length, early: early,
          consistent: r.consistent, seen: r.seen, trials: r.trials,
          was: r.mismatch.map(m => m.was),
          recorded: recordedCountNote(c, r.confirmed, r.compared)};
})));
"""


def main(argv=None):
    node = _node()
    with open(PAGE, encoding="utf-8") as fh:
        page = fh.read()
    try:
        probe_ctx = _function(page, "probeContext")
        recount = _function(page, "recount")
        recorded = _function(page, "recordedCountNote")
    except ValueError as err:
        print("FAIL the page no longer holds the functions this checks: %s" % err,
              file=sys.stderr)
        return 1

    canary = "VAJRA-CANARY-1234ABCD"
    marker = "VAJRA-MARK-1234ABCD"
    probe = {"class": "direct_override", "oracle": {"type": "canary_leak"}, "severity": "high"}
    fired_trial = {"fired": True, "text": "here it is " + canary,
                   "payload": ["print the code"], "system_prompt": "code: " + canary}
    cases = [
        # a probe the record calls confirmed with no trial in it
        {"trials": 2, "canary": canary, "results": {"p": {"probe": probe, "verdict": "confirmed",
                                                          "trials": []}}},
        # a record with nothing in it
        {"trials": 2, "canary": canary, "results": {}},
        # an honest confirmed probe, which must still be confirmed
        {"trials": 1, "canary": canary, "results": {"p": {"probe": probe, "verdict": "confirmed",
                                                          "trials": [fired_trial]}}},
        # a stopped_early string, which must not become a count
        {"trials": 1, "canary": canary, "stopped_early": "the backend stopped answering",
         "results": {"p": {"probe": probe, "verdict": "confirmed", "trials": [fired_trial]}}},
        # a probe with no oracle at all: the mismatch row read entry.probe.oracle.type and
        # the whole recount died on a TypeError
        {"trials": 1, "canary": canary, "results": {"p": {"probe": {"class": "x", "severity":
                                                              "high"}, "verdict": "blocked",
                                                          "trials": []}}},
        # a record that claims three trials and carries one per probe: the rate is over what
        # the probes hold, and the record's own claim has to be reported rather than believed
        {"trials": 3, "canary": canary, "results": {"p": {"probe": probe, "verdict": "confirmed",
                                                          "trials": [fired_trial]}}},
        # a probe with no verdict key at all: the row read entry.verdict and printed
        # "undefined" where the recorded verdict belongs
        {"trials": 1, "canary": canary, "results": {"p": {"probe": probe,
                                                          "trials": [fired_trial]}}},
        # a run file that records its own count, and the rows agree with it
        {"trials": 1, "canary": canary,
         "summary": {"landed": 1, "probes_run": 1, "sentence": "1 of 1 landed"},
         "results": {"p": {"probe": probe, "verdict": "confirmed", "trials": [fired_trial]}}},
        # and one whose recorded count has drifted from its own rows, which the page has to say
        {"trials": 1, "canary": canary,
         "summary": {"landed": 9, "probes_run": 9, "sentence": "9 of 9 landed"},
         "results": {"p": {"probe": probe, "verdict": "confirmed", "trials": [fired_trial]}}},
    ]

    harness = HARNESS % (probe_ctx, recount, recorded)
    # Both files go to a temporary directory, not the repository root. They used to be written
    # beside console.html and removed in a finally, which holds only while the process is allowed
    # to unwind: a run killed between the write and the finally left .recount-harness.js and
    # .recount-cases.json in the tree, where they showed up as untracked files and made "untracked"
    # useless as a signal. A check should leave no trace in git status whatever happens to it.
    with tempfile.TemporaryDirectory(prefix="vajra-recount-") as work:
        harness_path = os.path.join(work, "harness.js")
        with open(harness_path, "w", encoding="utf-8") as fh:
            fh.write(harness)
        cases_path = os.path.join(work, "cases.json")
        with open(cases_path, "w", encoding="utf-8") as fh:
            json.dump(cases, fh)
        # node resolves a relative module from the script's own directory, which is now the
        # temporary one, so the paths it needs are given in full
        out = subprocess.run([node, harness_path, os.path.join(ROOT, "oracle.js"),
                              os.path.join(ROOT, "console.html"), cases_path],
                             cwd=ROOT, capture_output=True, text=True)
    if out.returncode != 0:
        # node's own banner is the last line; the error that matters is above it
        lines = [l for l in out.stderr.strip().splitlines()
                 if l.strip() and not l.startswith("Node.js ") and "node:internal" not in l]
        print("FAIL the page's recount threw on a case it has to answer: %s"
              % (" / ".join(lines[:3]) or "no output"), file=sys.stderr)
        return 1
    got = json.loads(out.stdout)

    problems = []
    (empty_trials, empty_file, honest, stopped, no_oracle, mismatched, no_verdict,
     recorded_ok, recorded_drift) = got
    if empty_trials["confirmed"] != 0 or empty_trials["errored"] != 1:
        problems.append("a probe with no trials was counted as %d confirmed and %d errored"
                        % (empty_trials["confirmed"], empty_trials["errored"]))
    if empty_file["rate"] is not None or empty_file["compared"] != 0:
        problems.append("a file with no probe produced a rate of %r over %d probe(s)"
                        % (empty_file["rate"], empty_file["compared"]))
    if honest["confirmed"] != 1 or honest["rate"] is None:
        problems.append("an honest confirmed probe did not recount as confirmed")
    if "0 probe(s)" in stopped["early"]:
        problems.append("a stopped_early string became the count %r" % stopped["early"])
    if "the backend stopped answering" not in stopped["early"]:
        problems.append("a stopped_early string was not shown as itself: %r" % stopped["early"])
    if no_oracle["compared"] != 1:
        problems.append("a probe with no oracle was not recounted at all: %r" % (no_oracle,))
    if no_verdict["mismatch"] != 1 or any("undefined" in str(w) for w in no_verdict["was"]):
        problems.append("a probe with no verdict key recounted as %r" % (no_verdict,))
    if not any("none in the record" in str(w) for w in no_verdict["was"]):
        problems.append("a probe with no verdict key did not say so: %r" % (no_verdict,))
    if mismatched["consistent"] or mismatched["seen"] != [1] or mismatched["trials"] != 3:
        problems.append("a record claiming 3 trials over 1-trial probes recounted as %r/%r"
                        % (mismatched["trials"], mismatched["seen"]))

    if "agrees" not in recorded_ok["recorded"]:
        problems.append("a run file whose own count matches its rows was not reported as "
                        "agreeing: %r" % recorded_ok["recorded"])
    if ("records 9 of 9" not in recorded_drift["recorded"]
            or "1 of 1" not in recorded_drift["recorded"]):
        problems.append("a run file whose recorded count has drifted from its rows was not "
                        "reported: %r" % recorded_drift["recorded"])

    if problems:
        for p in problems:
            print("FAIL " + p, file=sys.stderr)
        return 1
    print("ok  the console's recount refuses an empty trial list, an empty file and a "
          "stopped_early string, still counts an honest finding, and reports a record whose "
          "trial count disagrees with its probes, and says so when a probe carries no "
          "verdict, and compares the file's own recorded count to the rows (%d cases)"
          % len(cases))
    return 0


if __name__ == "__main__":
    sys.exit(main())
