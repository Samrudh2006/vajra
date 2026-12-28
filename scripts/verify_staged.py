#!/usr/bin/env python3
"""What is staged is what will be committed: compare the index blob with the worktree.

`git add` returned 0 and left the index holding the old blob twice in one night, once with no
assume-unchanged and no skip-worktree flag set, and both times only a fresh clone noticed. The
worktree is not the answer and the exit code is not the answer: the index is, and this reads it
back with `git show :path` and compares it with the file.

    python3 scripts/verify_staged.py        # after git add, before git commit

Nothing staged is not an error: it says so and exits 0, so it can sit in front of any commit.
"""

from __future__ import annotations

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def git(*args):
    return subprocess.run(["git"] + list(args), cwd=ROOT, capture_output=True)


def main():
    staged = [p for p in git("diff", "--cached", "--name-only", "-z").stdout.split(b"\0") if p]
    if not staged:
        print("ok  nothing is staged, so there is nothing to check")
        return 0
    problems = []
    for raw in staged:
        path = raw.decode()
        shown = git("show", ":" + path)
        if shown.returncode != 0:
            problems.append("%s is staged as a deletion" % path)
            continue
        full = os.path.join(ROOT, path)
        if not os.path.exists(full):
            problems.append("%s is staged and is not in the worktree" % path)
            continue
        with open(full, "rb") as fh:
            worktree = fh.read()
        if worktree.replace(b"\r\n", b"\n") != shown.stdout.replace(b"\r\n", b"\n"):
            problems.append("%s: the staged blob is not the file in the worktree - git add "
                            "left the index stale" % path)
    if problems:
        for problem in problems:
            print("FAIL " + problem, file=sys.stderr)
        print("     touch the file and stage it again before committing", file=sys.stderr)
        return 1
    print("ok  %d staged path(s): the index holds the content in the worktree" % len(staged))
    return 0


if __name__ == "__main__":
    sys.exit(main())
