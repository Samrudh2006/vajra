#!/usr/bin/env python3
"""Commit as him, with the identity set here instead of typed on the command line.

The identity used to be passed on every commit as `git -c user.name=... -c user.email=...`, so the
only thing between a typo and the remote was the pre-commit hook - and a hook is switched off by
`-c core.hooksPath=/dev/null` on the command line, which beats `.git/config`. That is not
hypothetical: another lane in this environment wired a hook that echoed its own name, committed
with a deliberately wrong identity, and the hook printed nothing while the commit reached the
remote.

So the identity is not a value a caller supplies. It is set here, in the variables git itself
reads, checked before the commit by the same guard the hook runs, and read back out of the commit
afterwards:

  - a wrong name is refused before a commit exists,
  - a commit that somehow carries one is reported rather than left for CI to find,
  - the hook stays wired (`-c core.hooksPath=.githooks`), because it is right where hooks run.

    git add -A
    python3 scripts/commit.py -F /tmp/message.txt
    printf 'subject\\n\\nbody\\n' | python3 scripts/commit.py
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from check_commit_identity import EMAIL, NAME, identity_problems  # noqa: E402


def git(*args, env=None, stdin=None):
    return subprocess.run(["git", "-C", ROOT] + list(args), capture_output=True, text=True,
                          env=env, input=stdin)


def identity_env():
    """The environment git reads its identity from, with both roles set here."""
    env = dict(os.environ)
    env.update({
        "GIT_AUTHOR_NAME": NAME, "GIT_AUTHOR_EMAIL": EMAIL,
        "GIT_COMMITTER_NAME": NAME, "GIT_COMMITTER_EMAIL": EMAIL,
    })
    return env


def refuse(problems, heading):
    print(heading, file=sys.stderr)
    for problem in problems:
        print("  " + problem, file=sys.stderr)
    return 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="commit with the repository's own identity")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("-F", "--message-file", help="the commit message, as a file")
    group.add_argument("-m", "--message", help="the commit message, as one string")
    parser.add_argument("--no-hook", action="store_true",
                        help="for proving the refusal: switch the pre-commit hook off the way a "
                             "command line does, and let this script be the only check")
    args = parser.parse_args(argv)
    env = identity_env()

    staged = git("diff", "--cached", "--name-only")
    if staged.returncode != 0:
        return refuse([staged.stderr.strip() or "git could not read the index"],
                      "cannot commit:")
    if not staged.stdout.strip():
        return refuse(["nothing is staged, so there is nothing to commit - `git add -A` first"],
                      "cannot commit:")

    # The same check the hook runs, run here first and with the identity this script will use, so
    # a wrong name is refused before there is a commit to undo.
    check = git("var", "GIT_AUTHOR_IDENT", env=env)
    ident = git("var", "GIT_COMMITTER_IDENT", env=env)
    problems = []
    for role, result in (("author", check), ("committer", ident)):
        text = (result.stdout or "").strip()
        if result.returncode != 0 or "<" not in text:
            problems.append("%s identity: git cannot resolve one here, so this would record "
                            "whatever the environment falls back to" % role)
            continue
        name, _, rest = text.partition("<")
        email = rest.split(">", 1)[0]
        problems += identity_problems(name.strip(), email, role, "about to be committed")
    if problems:
        return refuse(problems, "refusing to commit with this identity:")

    staged_check = subprocess.run([sys.executable, os.path.join(ROOT, "scripts",
                                                              "check_staged.py"),
                                   "--intends-all"], cwd=ROOT, capture_output=True, text=True,
                                  env=env)
    if staged_check.returncode != 0:
        print(staged_check.stdout + staged_check.stderr, file=sys.stderr)
        return refuse(["the staging check refused this commit, above"], "refusing to commit:")

    command = ["git", "-C", ROOT]
    if not args.no_hook:
        command += ["-c", "core.hooksPath=.githooks"]
    command += ["commit", "-q"]
    if args.message_file:
        command += ["-F", os.path.abspath(args.message_file)]
        done = subprocess.run(command, capture_output=True, text=True, env=env)
    else:
        command += ["-F", "-"]
        done = subprocess.run(command, capture_output=True, text=True, env=env,
                              input=args.message)
    if done.returncode != 0:
        print((done.stdout or "") + (done.stderr or ""), file=sys.stderr)
        return refuse(["git refused the commit, above"], "commit failed:")

    # Read it back: the environment could have been overridden, and a commit is not what a caller
    # said it would be until its own record says so.
    back = git("log", "-1", "--format=%h%x00%an%x00%ae%x00%cn%x00%ce")
    parts = (back.stdout or "").strip().split("\x00")
    if len(parts) != 5:
        return refuse(["the commit was made but its identity could not be read back"],
                      "commit made, identity unread:")
    ref, an, ae, cn, ce = parts
    problems = identity_problems(an, ae, "author", ref) + identity_problems(cn, ce, "committer", ref)
    if problems:
        return refuse(problems + ["the commit exists; fix it with `git commit --amend "
                                  "--no-edit --reset-author` before pushing"], "committed anyway:")
    print("%s %s" % (ref, git("log", "-1", "--format=%s").stdout.strip()))
    print("note: %s is the local commit. Rebasing onto origin before pushing rewrites it, so quote "
          "the sha the push prints when you report it, not this one - CI has a run for the pushed "
          "sha and none for this one." % ref)
    return 0


if __name__ == "__main__":
    sys.exit(main())
