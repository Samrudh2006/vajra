"""Git can call a tracked file unmodified when its content is not.

git decides whether a file changed by comparing its stat (size, ctime, mtime, inode)
against what the index recorded, and only hashes the content when that differs. An edit
that leaves the size alone and lands with a stat git has already recorded is therefore
skipped by git status and by git add -A, and the edit never reaches a commit while the
commit message can still claim it. That happened once, to GUARD_FLOOR.

This guard hashes every tracked file and compares it with the blob git holds. A file that
git itself reports as modified is ordinary editing and is skipped; a file git calls clean
whose content differs is the fault.
"""

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def git(*args, **kw):
    return subprocess.run(["git"] + list(args), cwd=ROOT, capture_output=True, text=True, **kw)


def main():
    listing = git("ls-files", "-z")
    if listing.returncode != 0:
        print("FAIL not a git checkout: %s" % listing.stderr.strip(), file=sys.stderr)
        return 1
    tracked = [p for p in listing.stdout.split("\0") if p]
    if not tracked:
        print("FAIL git lists no tracked file", file=sys.stderr)
        return 1

    # paths git already calls dirty are being edited; nothing to say about those
    status = git("status", "--porcelain", "-z")
    dirty = set()
    for entry in status.stdout.split("\0"):
        if len(entry) > 3:
            dirty.add(entry[3:])

    index = {}
    for line in git("ls-files", "-s", "-z").stdout.split("\0"):
        if not line.strip():
            continue
        meta, path = line.split("\t", 1)
        index[path] = meta.split()[1]

    hidden = []
    for path in tracked:
        if path in dirty or path not in index:
            continue
        blob = git("hash-object", "--", path).stdout.strip()
        if blob != index[path]:
            hidden.append(path)

    if hidden:
        for path in hidden:
            print("FAIL %s: git calls it unmodified and its content is not the blob git has "
                  "(%s), so git add will skip it" % (path, index[path][:12]), file=sys.stderr)
        print("     touch the file and stage it again, or the edit will not reach a commit",
              file=sys.stderr)
        return 1
    print("ok  %d tracked file(s) that git calls unmodified hold the content git has"
          % (len(tracked) - len(dirty)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
