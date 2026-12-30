#!/usr/bin/env python3
"""Fail when CI runs a check that nothing local runs.

The bug this exists for: scripts/check_all.py enumerated guards by filename -
every check_*.py, every render_*.py that answers --check - while the workflows
also ran build_console.py --check, build_docs.py --check, build_coverage.py
--check, build_readme_assets.py --check, build_reports.py --check and
sync_figures.py --check. Six checks CI ran were never enumerated locally, so a
local run printed "all guards pass" and meant twenty-one of twenty-seven. That is
worse than a skip: a skip appears in the output, a check that was never enumerated
does not.

What counts as coverage, and why each rule is here:

* the runner itself runs it - a check_*.py, or a builder the runner names;
* a check_*.py guard runs it with --check, because the runner runs the guards;
* a test runs it with --check, because the runner runs the suite. Loghawk's lane
  found six of ten reported gaps covered exactly this way, every one invisible to
  a scan that only read filenames and globs;
* a workflow that runs the runner covers every guard the runner runs in that
  profile. The runner is the enumeration, so a step invoking it is worth more
  than a list of six filenames - and this rule is what makes the parity guard
  report the ratio that matters: how many of the guards CI actually invokes.
  The profile's exclusions are read from scripts/check_all.json, so an excluded
  guard is not counted as invoked by a build that skips it;
* a script naming its own --check flag in its own argparse is not evidence of
  anything, so a file never counts as evidence for itself.

Anything left is either declared in scripts/check_all.json under
ci_parity_exceptions with a reason, or it fails. A declaration that goes stale -
because the check now runs locally - fails too. And a check that is only ever
invoked with a different flag (`--check-local` is not `--check`) is reported as
UNPROVEN rather than decided either way: the guard asks the lane which it is and
what would settle it, because guessing on the lane's behalf is how a waiver
becomes permanent.

    python3 scripts/check_ci_parity.py            # fail on anything unaccounted
    python3 scripts/check_ci_parity.py --json     # the same, as data
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import check_all  # noqa: E402  - the runner is the thing being compared

ROOT = check_all.ROOT
CONFIG = os.path.join(ROOT, "scripts", "check_all.json")
EXECUTABLE = ("tests", "scripts")
# Copied from soc-suite 49a5f53 and widened in one place: this repository's CI also runs
# `python bench/egress_bench.py`, and a scan that reads only scripts/ reported four checks
# when CI ran five. The second pattern is here for the same reason - `vajra catalogue` and
# `vajra report` are steps CI runs against an installed package, and leaving them out of the
# scan would be the invisibility this guard exists to prevent.
INVOCATION = re.compile(r"python3?\s+((?:scripts|bench)/([A-Za-z0-9_]+)\.py)([^\n\"']*)")
CLI_INVOCATION = re.compile(r"(?:^|[\s:])vajra\s+([a-z][a-z-]*)")
RUNNER_INVOCATION = re.compile(r"python3?\s+scripts/check_all\.py([^\n\"']*)")
PROFILE_FLAG = re.compile(r"--profile\s+([A-Za-z0-9_-]+)")
MENTION = re.compile(r"([A-Za-z0-9_]+)\.py\"?\s*,?\s*([^\n]*)")
EXEC_HINT = re.compile(r"subprocess|sys\.executable|Popen|check_output|\"python|'python")
# A file that breaks an artefact on purpose proves a check can fail; it does not
# prove the committed artefact is current. It counts as a mention, not coverage.
SUSPECT = re.compile(r"can_fail|self_test|mutation|break_")


def runner_guards(profile: str) -> list:
    """The guards scripts/check_all.py runs in this profile, by stem.

    Read from the runner itself rather than copied, so a guard added tomorrow is
    counted the moment it exists. An exclusion in the profile is not a guard this
    build invokes, so it is not counted as covered.
    """
    excluded = {os.path.basename(name) for name in check_all._exclusions(profile)}
    return sorted(os.path.basename(name)[:-3] for name in check_all.guard_names()
                  if os.path.basename(name) not in excluded)


def ci_checks() -> dict:
    """Every check the workflows run, mapped to the workflows that run it."""
    found: dict = {}
    for path in sorted(glob.glob(os.path.join(ROOT, ".github", "workflows", "*.y*ml"))):
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                runner = RUNNER_INVOCATION.search(line)
                if runner:
                    profile = (PROFILE_FLAG.search(runner.group(1)) or [None, "local"])[1]
                    for stem in runner_guards(profile):
                        found.setdefault(stem, set()).add(os.path.basename(path))
                for match in INVOCATION.finditer(line):
                    name, rest = match.group(2), match.group(3)
                    if name == "check_all":
                        continue      # the runner itself; the rule above counts its guards
                    if ("--check" in rest or name.startswith("check_")
                            or "bench/" in match.group(1)):
                        found.setdefault(name, set()).add(os.path.basename(path))
                cli = CLI_INVOCATION.search(line)
                if cli:
                    found.setdefault("cli_" + cli.group(1), set()).add(os.path.basename(path))
    return {name: sorted(where) for name, where in found.items()}


def runner_profiles() -> dict:
    """Each profile a workflow runs the runner with: how many guards it invokes, and which it
    leaves out. The point of reading it here is that "CI invokes N of 37" is then a number the
    guard derives from the workflow and the runner, not one someone types into a report."""
    found: dict = {}
    for path in sorted(glob.glob(os.path.join(ROOT, ".github", "workflows", "*.y*ml"))):
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                runner = RUNNER_INVOCATION.search(line)
                if not runner:
                    continue
                profile = (PROFILE_FLAG.search(runner.group(1)) or [None, "local"])[1]
                found[profile] = (len(runner_guards(profile)),
                                  sorted(os.path.basename(name)
                                         for name in check_all._exclusions(profile)))
    return found


def local_checks() -> set:
    """Guards the runner executes itself."""
    return {os.path.basename(name)[:-3] for name in check_all.guard_names()}


def mentions() -> dict:
    """Which scripts the tests and guards run, with which flag, and where."""
    seen: dict = {}
    for folder in EXECUTABLE:
        base = os.path.join(ROOT, folder)
        if not os.path.isdir(base):
            continue
        for dirpath, _dirs, names in os.walk(base):
            for name in names:
                if not name.endswith(".py") or name.startswith("check_all"):
                    continue
                path = os.path.join(dirpath, name)
                rel = os.path.relpath(path, ROOT)
                try:
                    with open(path, encoding="utf-8", errors="replace") as handle:
                        lines = handle.read().splitlines()
                except OSError:
                    continue
                for number, line in enumerate(lines, 1):
                    for match in MENTION.finditer(line):
                        script, rest = match.group(1), match.group(2)
                        if rel == os.path.join("scripts", script + ".py"):
                            continue      # a script is not evidence for itself
                        flags = re.findall(r"--check[A-Za-z-]*", rest)
                        if not flags:
                            continue
                        seen.setdefault(script, []).append({
                            "where": "%s:%d" % (rel, number),
                            "flags": sorted(set(flags)),
                            "executes": bool(EXEC_HINT.search(line)),
                            "suspect": bool(SUSPECT.search(rel)),
                        })
    return seen


def exceptions() -> dict:
    try:
        with open(CONFIG, encoding="utf-8") as handle:
            return json.load(handle).get("ci_parity_exceptions") or {}
    except (OSError, ValueError):
        return {}


def classify(ci: dict, local: set, declared: dict, seen: dict) -> dict:
    covered_by_guard, covered_by_test, unproven = [], [], []
    for name in sorted(ci):
        if name in local or name in declared:
            continue
        uses = [u for u in seen.get(name, []) if u["executes"] and not u["suspect"]]
        plain = [u for u in uses if "--check" in u["flags"]]
        if plain:
            where = plain[0]["where"]
            if where.startswith("scripts/"):
                covered_by_guard.append(name)
            else:
                covered_by_test.append(name)
        elif seen.get(name):
            unproven.append(name)
    unaccounted = sorted(name for name in ci
                         if name not in local and name not in declared
                         and name not in covered_by_guard and name not in covered_by_test
                         and name not in unproven)
    return {"covered_by_guard": covered_by_guard, "covered_by_test": covered_by_test,
            "unproven": unproven, "unaccounted": unaccounted}


def uninvoked(ci: dict, profiles: dict) -> list:
    """Guards no workflow invokes and no profile excludes.

    The other direction of the same question, and the one the ratio is about: a guard
    that exists locally and that no build ever runs is a guard the build does not have.
    It fails rather than lowering a number, so "CI invokes 36 of 37" cannot quietly
    become 6 of 37 again - removing the step that runs the runner turns this red.
    """
    excluded = set()
    for profile in profiles:
        excluded.update(os.path.basename(name) for name in check_all._exclusions(profile))
    return sorted(os.path.basename(name)[:-3] for name in check_all.guard_names()
                  if os.path.basename(name)[:-3] not in ci
                  and os.path.basename(name) not in excluded)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    ci = ci_checks()
    local = local_checks()
    declared = exceptions()
    seen = mentions()
    states = classify(ci, local, declared, seen)

    stale = sorted(name for name in declared
                   if name in local or name in states["covered_by_guard"]
                   or name in states["covered_by_test"])
    thin = sorted(name for name, why in declared.items() if len(str(why).strip()) < 20)

    profiles = runner_profiles()
    missing = uninvoked(ci, profiles)
    report = {
        "runner_profiles": profiles,
        "guards_no_workflow_invokes": missing,
        "guards_in_total": len(check_all.guards()),
        "ci_checks": len(ci),
        "run_by_the_runner": len([n for n in ci if n in local]),
        "covered_by_a_guard": states["covered_by_guard"],
        "covered_by_a_test": states["covered_by_test"],
        "unproven": states["unproven"],
        "declared": sorted(n for n in declared if n not in stale),
        "unaccounted": states["unaccounted"],
        "stale_declarations": stale,
        "declarations_without_a_reason": thin,
    }
    if args.json:
        print(json.dumps(report, indent=1))
    else:
        for profile, (invoked, excluded) in sorted(profiles.items()):
            total = invoked + len(excluded)
            print("the %s profile: CI invokes %d of %d guard(s)%s"
                  % (profile, invoked, total,
                     "" if not excluded else ", excluded " + ", ".join(excluded)))
        print("CI runs %d check(s); the runner runs %d itself, %d through a guard, %d through a "
              "test; %d declared; %d unproven"
              % (report["ci_checks"], report["run_by_the_runner"],
                 len(report["covered_by_a_guard"]), len(report["covered_by_a_test"]),
                 len(report["declared"]), len(report["unproven"])))
        for name in report["covered_by_a_test"]:
            print("ok-by-test %s  run with --check from %s" % (name, seen[name][0]["where"]))
        for name in states["unproven"]:
            where = seen[name][0]
            print("UNPROVEN %s  invoked at %s with %s, not the --check CI runs; say whether it "
                  "is wired, or waived with the reason and what would settle it"
                  % (name, where["where"], ", ".join(where["flags"])), file=sys.stderr)
        for name in missing:
            print("UNINVOKED %s  no workflow runs it and no profile excludes it; a guard the "
                  "build never runs is a guard the build does not have" % name, file=sys.stderr)
        for name in states["unaccounted"]:
            print("UNACCOUNTED %s  run by %s, not by scripts/check_all.py and not declared"
                  % (name, ", ".join(ci[name])), file=sys.stderr)
        for name in stale:
            print("STALE %s  is declared as unable to run locally, but something local runs it now"
                  % name, file=sys.stderr)
        for name in thin:
            print("THIN %s  is declared without a reason; a declaration that does not say what "
                  "is missing is the same as none" % name, file=sys.stderr)
    return 1 if (missing or states["unaccounted"] or states["unproven"]
                 or stale or thin) else 0


if __name__ == "__main__":
    raise SystemExit(main())
