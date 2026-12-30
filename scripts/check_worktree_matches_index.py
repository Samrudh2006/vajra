"""Git can call a tracked file unmodified when its content is not.

git decides whether a file changed by comparing its stat (size, ctime, mtime, inode)
against what the index recorded, and only hashes the content when that differs. An edit
that leaves the size alone and lands with a stat git has already recorded is therefore
skipped by git status and by git add -A, and the edit never reaches a commit while the
commit message can still claim it. That happened once, to GUARD_FLOOR.

This guard reads every tracked file and compares it with the blob git holds. A file that
git itself reports as modified is ordinary editing and is skipped; a file git calls clean
whose content differs is the fault.

Both sides are normalised from CRLF to LF before they are compared, because a checkout with
core.autocrlf=true (the default on Windows) hands the worktree CRLF for a blob that holds
LF, and git is right to call that clean. The cost of that normalisation, stated plainly: a
change to line endings alone is not caught by this guard; a change to content is.
"""

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def git(*args):
    return subprocess.run(["git"] + list(args), cwd=ROOT, capture_output=True, text=True)


def blobs(hashes):
    """The content git holds for each blob, in one call."""
    out = subprocess.run(["git", "cat-file", "--batch"], cwd=ROOT,
                         input=("\n".join(hashes) + "\n").encode(),
                         capture_output=True)
    if out.returncode != 0:
        return {}
    found, data, pos = {}, out.stdout, 0
    for sha in hashes:
        nl = data.index(b"\n", pos)
        header = data[pos:nl].decode(errors="replace").split()
        pos = nl + 1
        if len(header) < 3 or header[1] != "blob":
            continue
        size = int(header[2])
        found[sha] = data[pos:pos + size]
        pos += size + 1
    return found


def normalise(data):
    return data.replace(b"\r\n", b"\n")


def differs(worktree, blob):
    """True when the worktree content is not the content git holds.

    A line-ending-only difference is not a difference here, on purpose: a Windows checkout
    hands CRLF for a blob that holds LF and git calls that clean.
    """
    return normalise(worktree) != normalise(blob)


def main(argv=None):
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

    candidates = [p for p in tracked if p not in dirty and p in index]
    held = blobs([index[p] for p in candidates])

    hidden = []
    for path in candidates:
        blob = held.get(index[path])
        if blob is None:
            continue
        try:
            with open(os.path.join(ROOT, path), "rb") as fh:
                worktree = fh.read()
        except OSError:
            hidden.append((path, "cannot be read"))
            continue
        if differs(worktree, blob):
            hidden.append((path, "its content is not the blob git has (%s)"
                           % index[path][:12]))

    if hidden:
        for path, why in hidden:
            print("FAIL %s: git calls it unmodified and %s, so git add will skip it"
                  % (path, why), file=sys.stderr)
        print("     touch the file and stage it again, or the edit will not reach a commit",
              file=sys.stderr)
        return 1
    print("ok  %d tracked file(s) that git calls unmodified hold the content git has"
          % len(candidates))
    return 0


if __name__ == "__main__":
    sys.exit(main())
