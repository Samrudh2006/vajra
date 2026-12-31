"""Every commit on this repository carries his identity and nothing else.

The rule is his: author *and* committer are Venkata Satya Samrudh Dwivedula
<samrudhdwivedula12@gmail.com>, with no agent, bot or tool name in either field.
It was broken twice by accident - once by a clone with no identity configured,
once by a co-author trailer - and both times it was caught by reading the commit
back rather than by anything in the repository.

This is that reading, in three places: a test that runs on every `python -m
unittest`, a CI step that runs on every push, and a pre-commit hook for a clone
that has `git config core.hooksPath .githooks`.

    python scripts/check_commit_identity.py                  # the last 50 commits
    python scripts/check_commit_identity.py --limit 500      # a longer history
    python scripts/check_commit_identity.py --staged-identity # what a commit would use now
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from typing import List, Tuple

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

NAME = "Venkata Satya Samrudh Dwivedula"
EMAIL = "samrudhdwivedula12@gmail.com"

# Other names that are still him, each valid only with EMAIL below - the name check
# is separate from the email check, and the email check is unconditional, so a
# commit that uses one of these with any other address still fails.
#   Samrudh2006  the GitHub handle, which the web editor writes as the author name
#   Samrudh      his first name alone; seven commits on 25 Dec between 01:27 and
#                02:08 used it as the committer, in the same hours the sandbox was
#                committing under an identity nobody had set. It is his name and his
#                address, so it passes; it is here rather than widened further,
#                because the next variant after a first name is somebody else.
ALSO_HIS_NAMES = ("Samrudh2006", "Samrudh")

# GitHub's own web-flow identity, which is the committer on every pull-request
# merge made in the browser. It is the forge recording a merge, not a person or
# a tool taking credit for the work, and rewriting merge history to remove it
# would be a worse change than allowing it. Allowed as a committer only: an
# author line with this identity is still refused.
MERGE_COMMITTER = ("GitHub", "noreply@github.com")

# Names that mean something other than him wrote the commit. A word-boundary
# match, so "agent" in a subject line is fine and "Instinct Agent" is not.
FORBIDDEN_NAME = re.compile(r"\b(instinct|agent|claude|copilot|openai|anthropic|bot|gpt|llm)\b", re.I)


def identity_problems(name: str, email: str, role: str, ref: str = "") -> List[str]:
    """Everything wrong with one identity, as sentences a person can act on."""
    problems = []
    where = (" (%s)" % ref) if ref else ""
    if role == "committer" and (name.strip(), email.strip().lower()) == MERGE_COMMITTER:
        return problems
    if email.strip().lower() != EMAIL:
        problems.append(
            "%s email%s is %r, and every commit on this repository must be %s"
            % (role, where, email, EMAIL)
        )
    if FORBIDDEN_NAME.search(name or ""):
        problems.append(
            "%s name%s is %r, which names an agent or a bot; it must be %r"
            % (role, where, name, NAME)
        )
    if (name or "").strip() not in (NAME,) + ALSO_HIS_NAMES and not FORBIDDEN_NAME.search(name or ""):
        problems.append(
            "%s name%s is %r, and every commit on this repository must be %r or %s"
            % (role, where, name, NAME, " or ".join(repr(n) for n in ALSO_HIS_NAMES))
        )
    return problems


def history(limit: int = 0) -> List[Tuple[str, str, str, str, str]]:
    """(ref, author name, author email, committer name, committer email) per commit.

    limit 0 means the whole history. A window was the wrong default: in a long session
    the commits it skips are the newest ones, which are exactly the ones a restarted
    environment writes with an identity nobody set.
    """
    args = ["git", "-C", ROOT, "log", "--format=%h%x00%an%x00%ae%x00%cn%x00%ce"]
    if limit > 0:
        args = ["git", "-C", ROOT, "log", "-n", str(limit),
                "--format=%h%x00%an%x00%ae%x00%cn%x00%ce"]
    out = subprocess.run(args, capture_output=True, text=True)
    if out.returncode != 0:
        return []
    commits = []
    for line in out.stdout.splitlines():
        parts = line.split("\x00")
        if len(parts) == 5:
            commits.append(tuple(parts))
    return commits


def check_history(limit: int = 50) -> List[str]:
    problems: List[str] = []
    commits = history(limit)
    if not commits:
        return problems
    for ref, an, ae, cn, ce in commits:
        problems += identity_problems(an, ae, "author", ref)
        problems += identity_problems(cn, ce, "committer", ref)
    return problems


def staged_identity() -> List[str]:
    """What the next commit would record, before it is made.

    A clone where git cannot resolve an identity at all is the case that produced
    the first bad commit, so it is a problem rather than a reason to skip: git
    falls back to whatever the environment offers, and that fallback is what put
    a tool name on the author line. CI therefore sets the identity before it runs
    this, instead of this passing because nothing could be read.
    """
    problems = []
    for role, var in (("author", "GIT_AUTHOR_IDENT"), ("committer", "GIT_COMMITTER_IDENT")):
        out = subprocess.run(["git", "-C", ROOT, "var", var], capture_output=True, text=True)
        if out.returncode != 0:
            problems.append(
                "%s identity: git cannot resolve one in this clone, so a commit here would "
                "record whatever the environment falls back to. Set user.name and user.email "
                "to %s <%s>." % (role, NAME, EMAIL))
            continue
        # "Name <email> 1700000000 +0000"
        text = out.stdout.strip()
        match = re.match(r"^(.*?)\s*<([^>]*)>", text)
        if not match:
            continue
        problems += identity_problems(match.group(1), match.group(2), role, "about to be committed")
    return problems


def is_shallow() -> bool:
    out = subprocess.run(["git", "-C", ROOT, "rev-parse", "--is-shallow-repository"],
                         capture_output=True, text=True)
    return (out.stdout or "").strip() == "true"


def window_phrase(limit: int, count: int, shallow: bool) -> str:
    """How many commits the pass line may claim to have read.

    It said "the whole history's 50 commits" in the build, where the checkout is a shallow
    clone fifty commits deep: the sentence claimed the repository's history for a window of
    it, which is the one thing a verdict may not do. The clone's depth is not the
    repository's, so it is named.
    """
    if limit > 0:
        return "last %d" % limit
    if shallow:
        return "%d (this is a shallow clone, so older commits were not read)" % count
    return "whole history's %d" % count


def hook_problems() -> List[str]:
    """The README tells a clone to enable .githooks; that directory has to exist.

    It did not for as long as the sentence did, so every clone that followed the README
    got a core.hooksPath pointing at nothing and no pre-commit check at all - which is
    how seven commits landed under an identity nobody had set.
    """
    problems = []
    # pre-commit catches a bad identity at the commit; pre-push catches what a rebase,
    # an amend or a `git am` in a clone with no config rewrote afterwards. The second one
    # exists because on 2026-12-30 a commit was published with an agent identity as its
    # committer and this guard said so only once it was on the remote.
    for name in ("pre-commit", "pre-push"):
        rel = ".githooks/" + name
        hook = os.path.join(ROOT, ".githooks", name)
        if not os.path.exists(hook):
            problems.append("%s does not exist, so the README's core.hooksPath .githooks "
                            "enables nothing for it" % rel)
            continue
        if not os.access(hook, os.X_OK):
            problems.append("%s is not executable, so git will not run it" % rel)
        with open(hook, encoding="utf-8") as fh:
            body = fh.read()
        if "check_commit_identity" not in body:
            problems.append("%s does not call check_commit_identity.py" % rel)
        # The working tree is not what a stranger clones. The mode git records decides
        # whether a clone can execute the hook at all, and pre-commit was committed 100644
        # once: every fresh clone then failed this guard with "not executable".
        tracked = subprocess.run(["git", "-C", ROOT, "ls-files", "-s", rel],
                                 capture_output=True, text=True)
        entry = (tracked.stdout or "").strip()
        if not entry:
            problems.append("%s is not tracked by git, so a clone does not get it; fix "
                            "with: git add %s" % (rel, rel))
        else:
            mode = entry.split()[0]
            if mode != "100755":
                problems.append("%s is committed as mode %s, so a clone gets a file git "
                                "will not execute; fix with: git update-index --chmod=+x %s"
                                % (rel, mode, rel))
    return problems


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="fail when a commit is not his")
    parser.add_argument("--limit", type=int, default=0,
                        help="commits to read; 0 (the default) reads the whole history. "
                             "A window means the newest commits - the ones that matter "
                             "most in a long session - are the ones it does not read.")
    parser.add_argument("--staged-identity", action="store_true")
    args = parser.parse_args(argv)

    if not args.staged_identity and is_shallow():
        print("REFUSED: this clone is shallow, so the history this check reads is a window "
              "of it. Naming the window in the pass line is not the same as reading the "
              "history: a shallow clone answers with the commits it has and reads green "
              "while seeing one. Fetch the full history - actions/checkout with "
              "fetch-depth: 0, or git fetch --unshallow - and run again.", file=sys.stderr)
        return 3
    problems = staged_identity() if args.staged_identity else check_history(args.limit)
    if not args.staged_identity:
        problems += hook_problems()
    if problems:
        for problem in problems:
            print("FAIL: %s" % problem, file=sys.stderr)
        if args.staged_identity:
            print("\nSet it before committing:\n  git config user.name \"%s\"\n  git config user.email %s"
                  % (NAME, EMAIL), file=sys.stderr)
        return 1
    if args.staged_identity:
        print("identity ok: %s <%s>" % (NAME, EMAIL))
    else:
        read = history(args.limit)
        # The sentence used to say "as author and committer" for every commit, while five
        # merges made in the browser carry GitHub as the committer - allowed here on
        # purpose, and the claim did not mention them.
        merges = sum(1 for ref, _an, _ae, cn, ce in read
                     if (cn.strip(), ce.strip().lower()) == MERGE_COMMITTER)
        tail = (" (the committer on %d browser-made merge(s) is GitHub, as allowed above)"
                % merges) if merges else ""
        print("every one of the %s commits is %s <%s> as author and committer%s"
              % (window_phrase(args.limit, len(read), is_shallow()), NAME, EMAIL, tail))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
