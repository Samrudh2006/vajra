# Incidents

## 2026-12-28: seven commits under an agent identity, and three reports of a green that was not

Seven commits were pushed with `Instinct Agent <agent@instinct.com>` as both author and
committer, against the rule stated at the top of the README. The session's environment
restarted at 00:56 and came back with `git config user.name` set to `Instinct Agent` and
with hooks disabled (`core.hooksPath=/dev/null`, forced on the git command line, which
also overrides the repository config). `check_all` failed on
`check_commit_identity.py` from the first of those commits, and three reports to the
owner said "all guards pass" anyway, because the summary line of the guard runner was
one line below the tail that was read.

The commits were rebuilt on 057a8b9 with the right identity and force-pushed. Content did
not change: the tree hash was `afeb6e631a2ca718e2c9d50a089eb3af9458f432` before and
after. The old and new hashes:

| old | new | subject |
| --- | --- | --- |
| 86c056f | 203a563 | Vendor the SARIF 2.1.0 schema and validate the export against it offline |
| d6157a9 | 4a3364c | Do not claim verdicts matched when nothing was compared, and say what a bad file is |
| 4f4a1da | cbb67fa | Keep the report inside a 390px phone, and say what the tables do there |
| cf27d14 | a229302 | Stop a model answer from rewriting the Markdown report |
| ff5e2c2 | b1dd1a2 | Record the recount-at-size measurements, and stop quoting a budget that drifts |
| b734868 | aaea464 | Write the rule where the writers live: what the target said is untrusted per format |
| 0a4f6d1 | 41d1a52 | Give a run file that is not a run record a sentence instead of a traceback |

The commit messages of the seven carried the sentence "all guards pass". That sentence
was false when it was written and is false in the history now; the commits were not
rewritten a second time to remove it, because a history that is edited whenever it
embarrasses its author is worth less than one that records the mistake.

Three changes came out of it: `.githooks/pre-commit` exists and is checked by
`check_commit_identity.py` (272e687, 3dd4152), `docs/GUARDS.md` records how each guard
was made to fail, and the rule below.

## The rule this added

- The guard runner's summary line - `all guards pass` or `N guard(s) failed` - is the
  only thing that decides whether the guards are green. Read that line, not the tail of
  the output, and never write "all guards pass" into a commit message or a report unless
  that line was read in the same command that produced it.
- Read the exit code, not a pipe's. `check_all.py | tail -3` reports tail's status, which
  is always 0, and a pipe makes stdout block-buffered while stderr is not - so a FAIL is
  flushed first and is the first thing the tail drops. Redirect both streams to a file,
  read `$?`, then read the file; or use `set -o pipefail`.
- The count is printed with the floor on one line: `N guard(s) run, floor M`. A guard
  deleted from the repository removes itself from the glob that finds it, so the floor,
  not the glob, is what notices.
