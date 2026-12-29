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


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sha", default=None)
    args = ap.parse_args()
    sha = args.sha or head_sha()
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if not token:
        print("unverified: no GITHUB_TOKEN in the environment, so CI was not read")
        return 3
    try:
        found = runs(token, sha)
    except Exception as exc:  # network, rate limit, bad token
        print("unverified: could not ask GitHub for the run on %s: %s" % (sha, exc))
        return 3
    if not found:
        print("FAIL no ci run for %s yet - a commit with no run is not a green commit" % sha,
              file=sys.stderr)
        return 1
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
