#!/usr/bin/env python3
"""The served build record describes the bytes the site actually serves, and names this commit.

A push that succeeded is not a deploy. The record is the site's own statement of what it is
serving, and until something reads it back against the bytes, "deployed" means "the workflow
finished". This guard reads it with a cache-buster - the host serves HTML with max-age, so an
uncached read is the only one that answers - and checks three things:

  * the record carries commit, generated and files in the fleet's spelling;
  * every file the record lists is served with the sha256 the record states, so the record
    describes what a reader downloads rather than what it was written beside;
  * the commit it names is this checkout's HEAD, or an ancestor of it (the deploy is one or more
    commits behind, which is a cannot-decide, not a fault), or it is neither, which is a fault.

Exit 0 verified, 1 the site serves something the record contradicts, 3 cannot decide (no network,
no record, a deploy behind this checkout).

    python3 scripts/check_deploy_evidence.py
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# The site is the deployed one; VAJRA_SITE points the guard at a local server so the fault it
# exists for can be planted and fired without touching the deployed record.
SITE = os.environ.get("VAJRA_SITE", "https://samrudh2006.github.io/vajra/")
ISO = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")


def fetch(url: str):
    request = urllib.request.Request(url, headers={"Cache-Control": "no-cache",
                                                   "User-Agent": "vajra-deploy-evidence"})
    with urllib.request.urlopen(request, timeout=20) as response:
        return response.read()


def head_sha() -> str:
    return subprocess.run(["git", "-C", ROOT, "rev-parse", "HEAD"], capture_output=True,
                          text=True).stdout.strip()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.parse_args(argv)
    cache_buster = "%d" % os.getpid()
    try:
        raw = fetch(SITE + "build.json?cb=" + cache_buster)
    except (urllib.error.URLError, OSError) as err:
        print("unverified: could not fetch the served build record (%s), so the deploy was not "
              "checked" % err, file=sys.stderr)
        return 3
    try:
        record = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        print("FAIL the served build.json is not JSON, so the site states nothing about itself",
              file=sys.stderr)
        return 1
    problems = []
    commit = record.get("commit")
    if not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}", commit or ""):
        problems.append("the served record's commit is %r; the standard is the full 40-hex sha"
                        % (commit,))
    generated = record.get("generated")
    if not isinstance(generated, str) or not ISO.match(generated or ""):
        problems.append("the served record's generated is %r, not a UTC ISO-8601 timestamp"
                        % (generated,))
    files = record.get("files")
    if not isinstance(files, dict) or not files:
        problems.append("the served record's files is %r, not an object of path -> sha256"
                        % (files,))
        files = {}
    if problems:
        for problem in problems:
            print("FAIL " + problem, file=sys.stderr)
        return 1
    for name in sorted(files):
        if not SHA256.match(files[name] or ""):
            problems.append("%s is recorded with %r, which is not a sha256" % (name, files[name]))
            continue
        try:
            served = fetch(SITE + name + "?cb=" + cache_buster)
        except (urllib.error.URLError, OSError) as err:
            print("unverified: %s could not be fetched (%s), so the record was not checked "
                  "against the bytes" % (name, err), file=sys.stderr)
            return 3
        digest = hashlib.sha256(served).hexdigest()
        if digest != files[name]:
            problems.append("%s is served with sha256 %s and the record says %s"
                            % (name, digest[:12], files[name][:12]))
            continue
        # And the digest has to be the bytes of that path AT THE COMMIT THE RECORD NAMES, not
        # only the bytes served beside it. A stamp that runs before the commit carrying the
        # change names one commit while hashing another's bytes, and every other comparison
        # still passes: the served file and the record agree, and the record's commit is the
        # HEAD it was written for. Comparing against the named commit is what sees it.
        if commit and re.fullmatch(r"[0-9a-f]{40}", commit):
            blob = subprocess.run(["git", "-C", ROOT, "show", "%s:%s" % (commit, name)],
                                  capture_output=True)
            if blob.returncode == 0:
                at_commit = hashlib.sha256(blob.stdout).hexdigest()
                if at_commit != files[name]:
                    problems.append("%s is recorded with sha256 %s, and the blob at the commit "
                                    "the record names (%s) hashes to %s: the record describes a "
                                    "tree that commit does not carry"
                                    % (name, files[name][:12], commit[:12], at_commit[:12]))
    if problems:
        for problem in problems:
            print("FAIL " + problem, file=sys.stderr)
        print("FAIL the served record, the served bytes and the named commit's tree disagree in "
              "%d place(s)" % len(problems), file=sys.stderr)
        return 1
    local = head_sha()
    if commit == local:
        print("ok  the site serves %d file(s) matching the record, and the record names this "
              "checkout's HEAD %s" % (len(files), commit[:12]))
        return 0
    known = subprocess.run(["git", "-C", ROOT, "merge-base", "--is-ancestor", commit, local],
                           capture_output=True).returncode == 0
    if known:
        print("unverified: the site serves commit %s and this checkout is %s - the deploy is "
              "behind the checkout, so this is not a fault and not a pass"
              % (commit[:12], local[:12]), file=sys.stderr)
        return 3
    print("FAIL the site serves commit %s, which is not this checkout's HEAD %s and not an "
          "ancestor of it: the deploy is serving a commit this repository does not carry"
          % (commit[:12], local[:12]), file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
