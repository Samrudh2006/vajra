#!/usr/bin/env python3
"""Read the CI conclusion for the commit that is deployed, and refuse a red or missing run.

The gap this exists for: every commit pushed tonight passed the suite on this machine and CI was
red on the Windows legs. The local run cannot see a platform it does not have, so "all guards
pass" was true and the build was broken. This asks the thing that knows.

    GITHUB_TOKEN=... python3 scripts/check_ci_status.py            # HEAD
    GITHUB_TOKEN=... python3 scripts/check_ci_status.py --sha abc1234

Exit 0 when the newest `ci` run for that commit succeeded, 1 when it failed or the commit has no
run, 3 when it cannot ask (no token, no network) - the same "unverified" convention the font
guard uses, so a check that could not run never reads as a pass.

Not a guard: it needs the network and a token, so it cannot run inside check_all.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request

REPO = "Samrudh2006/vajra"


def head_sha() -> str:
    return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True,
                          text=True, check=True).stdout.strip()


def runs(token: str, sha: str) -> list:
    url = "https://api.github.com/repos/%s/actions/runs?per_page=40" % REPO
    request = urllib.request.Request(url, headers={
        "Authorization": "Bearer " + token,
        "Accept": "application/vnd.github+json",
        "User-Agent": "vajra-ci-status",
    })
    with urllib.request.urlopen(request, timeout=30) as response:
        payload = json.load(response)
    return [run for run in payload.get("workflow_runs", [])
            if run.get("name") == "ci" and str(run.get("head_sha", "")).startswith(sha)]


def check_runs(token: str, sha: str) -> list:
    """Every check run GitHub has for this commit, whatever its state.

    The list endpoint is filtered by workflow name and paged, so a run that has just been
    created can be missing from it for a few seconds. This asks about the commit itself, which
    is the only way to tell "the run exists and is queued" from "no run was ever created" -
    the difference between a push that has not been read yet and a push that failed.
    """
    url = "https://api.github.com/repos/%s/commits/%s/check-runs" % (REPO, sha)
    request = urllib.request.Request(url, headers={
        "Authorization": "Bearer " + token,
        "Accept": "application/vnd.github+json",
        "User-Agent": "vajra-ci-status",
    })
    with urllib.request.urlopen(request, timeout=30) as response:
        payload = json.load(response)
    return payload.get("check_runs", []) or []


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sha", default=None)
    args = ap.parse_args()
    head = head_sha()
    candidates = [args.sha] if args.sha else [head]
    if not args.sha:
        # Pages commits its own build stamp with [skip ci], so HEAD often has no run by
        # design. Walk back to the newest commit that has one rather than reporting a red
        # build for a commit that was never meant to be tested.
        for back in range(1, 6):
            candidates.append(subprocess.run(["git", "rev-parse", "--short", "HEAD~%d" % back],
                                             capture_output=True, text=True).stdout.strip())
    sha = None
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if not token:
        print("unverified: no GITHUB_TOKEN in the environment, so CI was not read")
        return 3
    found = []
    for candidate in candidates:
        if not candidate:
            continue
        try:
            found = runs(token, candidate)
        except Exception as exc:  # network, rate limit, bad token
            print("unverified: could not ask GitHub for the run on %s: %s" % (candidate, exc))
            return 3
        if found:
            sha = candidate
            break
    if not found:
        # A run created seconds ago is not in the list yet, and reporting that as "no run" is a
        # false negative in the check that says whether a push landed. Ask about the commit
        # itself, twice, before calling it missing.
        noted = False
        for attempt in range(2):
            for candidate in candidates[:1]:
                if not candidate:
                    continue
                try:
                    checks = check_runs(token, candidate)
                except Exception as exc:  # network, rate limit, bad token
                    print("unverified: could not ask GitHub about %s: %s" % (candidate, exc))
                    return 3
                pending = [c for c in checks if str(c.get("status")) != "completed"]
                if pending:
                    states = sorted({str(c.get("status")) for c in pending})
                    print("unverified: %s has %d check run(s) still %s, so its conclusion is not "
                          "known yet" % (candidate, len(pending), ", ".join(states)))
                    return 3
                if checks and not noted:
                    noted = True
                    print("note: %s has %d check run(s) and every one is finished, but none of "
                          "them is the ci workflow" % (candidate, len(checks)))
            if attempt == 0:
                time.sleep(8)
                for candidate in candidates:
                    if candidate and not found:
                        found = runs(token, candidate)
                if found:
                    break
        if not found:
            asked = args.sha or head
            walked = "" if args.sha else " or the four commits before it"
            if args.sha:
                # one commit was asked about: a commit with no run is not a green commit, but it
                # is also not proof the build broke, and a fresh push looks like this for a
                # minute. Say unverified and let the lane look again.
                print("unverified: no ci run has appeared for %s%s, after two looks eight "
                      "seconds apart - a fresh push can take longer than that to trigger one, so "
                      "look again before treating this as a failure" % (asked, walked))
                return 3
            print("FAIL no ci run for %s or the four commits before it, after two looks eight "
                  "seconds apart - the workflow is not producing runs" % asked, file=sys.stderr)
            return 1
    if not args.sha and sha != head:
        print("note: %s has no run of its own; reading the run for %s, the newest commit that "
              "does" % (head, sha))
    newest = max(found, key=lambda run: run.get("created_at", ""))
    status = newest.get("status")
    conclusion = newest.get("conclusion")
    if status != "completed":
        print("unverified: the ci run for %s is %s, so its conclusion is not known yet"
              % (sha, status))
        return 3
    if conclusion != "success":
        print("FAIL the ci run for %s finished %s: %s"
              % (sha, conclusion, newest.get("html_url", "")), file=sys.stderr)
        return 1
    print("ok  ci on %s: %s (%s)" % (sha, conclusion, newest.get("html_url", "")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
