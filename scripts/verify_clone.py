#!/usr/bin/env python3
"""What a stranger gets: clone the pushed repository and compare it with this checkout.

Twice tonight a commit claimed an edit it did not contain, because git's stat cache answered
"unmodified" for a file whose content had changed and `git add -A` skipped it. Both times a
fresh clone caught it and nothing local did. This does that check on demand, against the
remote, without touching the working tree.

    python3 scripts/verify_clone.py

It is not a guard: it needs the network, so it cannot run inside check_all. It reports
"unverified" rather than failing when the remote cannot be reached, the same way
check_live.py treats Pages.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def git(*args, **kw):
    return subprocess.run(["git"] + list(args), cwd=kw.pop("cwd", ROOT),
                          capture_output=True, text=True, **kw)


def main():
    remote = git("remote", "get-url", "origin").stdout.strip()
    if not remote:
        print("FAIL this checkout has no origin remote, so there is nothing to compare",
              file=sys.stderr)
        return 1
    head = git("rev-parse", "HEAD").stdout.strip()
    tree = git("rev-parse", "HEAD^{tree}").stdout.strip()
    branch = git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip() or "main"

    tmp = tempfile.mkdtemp(prefix="vajra-clone-")
    try:
        clone = subprocess.run(["git", "clone", "--quiet", "--depth", "1", remote,
                                os.path.join(tmp, "c")], capture_output=True, text=True)
        if clone.returncode != 0:
            print("unverified: could not clone %s - %s"
                  % (remote, (clone.stderr.strip().splitlines() or ["no output"])[-1]))
            return 0
        path = os.path.join(tmp, "c")
        theirs = subprocess.run(["git", "rev-parse", "HEAD"], cwd=path,
                                capture_output=True, text=True).stdout.strip()
        their_tree = subprocess.run(["git", "rev-parse", "HEAD^{tree}"], cwd=path,
                                    capture_output=True, text=True).stdout.strip()
        if theirs != head:
            print("FAIL the clone of %s/%s is at %s and this checkout is at %s - the branch "
                  "on the remote does not hold what is here" % (remote, branch, theirs[:7],
                                                                head[:7]), file=sys.stderr)
            return 1
        if their_tree != tree:
            print("FAIL the clone's tree is %s and this checkout's is %s"
                  % (their_tree[:12], tree[:12]), file=sys.stderr)
            return 1
        # the commit is the same object, so compare what the files hold, not the ids: a
        # committed file that git stopped reporting as modified would look identical by id
        files = git("ls-files").stdout.split()
        differing = []
        for name in files:
            mine = git("hash-object", "--", name).stdout.strip()
            theirs_hash = subprocess.run(["git", "hash-object", "--", name], cwd=path,
                                         capture_output=True, text=True).stdout.strip()
            if mine != theirs_hash:
                differing.append(name)
        if differing:
            for name in differing:
                print("FAIL %s differs between this checkout and the clone" % name,
                      file=sys.stderr)
            return 1
        print("ok  a fresh clone of %s holds commit %s and %d file(s) identical to this "
              "checkout" % (remote, head[:7], len(files)))
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
