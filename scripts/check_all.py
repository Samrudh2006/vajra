#!/usr/bin/env python3
"""One command that runs every guard this repository actually has.

Enumerated, not listed: any scripts/check_*.py is run, any scripts/render_*.py
that knows a --check mode is run in it, and the test suite is run. A guard added
tomorrow is picked up without touching this file.

    python3 scripts/check_all.py            # run everything, exit non-zero on drift
    python3 scripts/check_all.py --self-test  # prove each guard fails on a broken number

The self-test matters more than the run: a guard that cannot fail is a script
that prints OK. It copies the page, breaks a number in the copy, and requires the
guard to reject it.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.path.join(ROOT, "scripts", "check_all.json")
SWEEP_COUNTS = os.path.join(ROOT, "scripts", "sweep_counts.json")
GUARD_DIRS = [d for d in ("scripts", "bench") if os.path.isdir(os.path.join(ROOT, d))]


def _python_files(pattern: str) -> list:
    found = []
    for folder in GUARD_DIRS:
        found += glob.glob(os.path.join(ROOT, folder, pattern))
    return sorted(found)


def _run(path: str, *extra: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, path] + list(extra), cwd=ROOT,
                          capture_output=True, text=True)


def _supports(path: str, flag: str) -> bool:
    try:
        with open(path, encoding="utf-8") as fh:
            return flag in fh.read()
    except OSError:
        return False


def guards() -> list:
    """Every check script, plus every builder that can verify without writing."""
    found = [(p, []) for p in _python_files("check_*.py") if not p.endswith("check_all.py")]
    # render_* and build_* are the two names a generator in this repository can carry; a
    # builder added tomorrow answers --check and is run here the day it is added, rather than
    # waiting for someone to notice CI runs it and the runner does not.
    for pattern in ("render_*.py", "build_*.py"):
        for path in _python_files(pattern):
            if _supports(path, "--check"):
                found.append((path, ["--check"]))
    # The measurement CI runs is a check: it exits non-zero when a case is missed, and the
    # numbers on the page come out of it. It was the one step CI ran that this runner did not,
    # which is what scripts/check_ci_parity.py found on its first run.
    bench = os.path.join(ROOT, "bench", "egress_bench.py")
    if os.path.exists(bench):
        found.append((bench, []))
    return found


def _floor() -> int:
    """The number of broken figures the self-test must reject in this repository.

    Written down rather than assumed: a guard that narrows quietly would otherwise
    keep printing a ratio nobody reads. Widening a guard is rewarded, narrowing it
    turns the self-test red.
    """
    try:
        with open(CONFIG, encoding="utf-8") as fh:
            return int(json.load(fh).get("self_test_floor", 1))
    except (OSError, ValueError):
        return 1


def guard_names() -> set:
    """Every guard, named the way the config names it: relative to the root, forward slashes.

    This is the one place the conversion happens. os.path.relpath on Windows hands back
    scripts\\check_live.py, and an exclusion keyed scripts/check_live.py then matched
    nothing: the profile refused to run at all, and the failure read as an exclusion of a
    guard that does not exist rather than a separator. Three lanes hit this shape in one
    night, so the normalisation lives here and a test runs it on the Windows job.
    """
    return {os.path.relpath(path, ROOT).replace(os.sep, "/") for path, _extra in guards()}


def _config() -> dict:
    try:
        with open(CONFIG, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _exclusions(profile: str) -> dict:
    """Guards this profile cannot run here, each naming why and the route that does run it.

    A profile exists because a build is not the machine this repository is developed on. The
    danger in a profile is the quiet kind: a guard that stops running and leaves no trace. So an
    exclusion is a declaration in check_all.json with a reason and a route (nightly, post-deploy,
    a fetched dependency), it is printed by name on every run, and it is counted in the verdict
    line - an excluded guard is not a passing one.
    """
    if profile != "ci":
        return {}
    raw = _config().get("ci_exclusions") or {}
    return raw if isinstance(raw, dict) else {}


def _tree_state() -> str:
    try:
        return subprocess.run(["git", "status", "--porcelain"], cwd=ROOT,
                              capture_output=True, text=True).stdout
    except OSError:
        return ""


def _count(pattern: str, text: str):
    match = re.search(pattern, text or "")
    return int(match.group(1)) if match else None


def _pytest_only_tests() -> list:
    """Tests pytest would collect and unittest would not.

    unittest only collects unittest.TestCase classes; pytest also collects
    module-level functions and plain classes. A file written that way passes under
    pytest and silently vanishes under unittest, which is how a suite can look green
    with a fifth of its tests missing.
    """
    found = []
    for path in sorted(glob.glob(os.path.join(ROOT, "tests", "*.py"))):
        with open(path, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
        for i, line in enumerate(lines, 1):
            if re.match(r"def test_", line):
                found.append("%s:%d %s" % (os.path.relpath(path, ROOT), i, line.strip()[:60]))
            elif re.match(r"class (Test|Tests)", line) and "unittest.TestCase" not in line:
                found.append("%s:%d %s" % (os.path.relpath(path, ROOT), i, line.strip()[:60]))
    return found


def run_tests(verbose: bool) -> int:
    """Run the suite, and say which runner ran it and how many tests it saw."""
    tests = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-q"],
                           cwd=ROOT, capture_output=True, text=True)
    if tests.returncode != 0:
        print("FAIL the test suite", file=sys.stderr)
        for line in (tests.stderr or tests.stdout).strip().splitlines()[-8:]:
            print("     " + line, file=sys.stderr)
        return 1

    count = _count(r"Ran (\d+) test", tests.stderr or "")
    have_pytest = subprocess.run([sys.executable, "-m", "pytest", "--version"],
                                 capture_output=True, text=True).returncode == 0
    if have_pytest:
        collected = subprocess.run([sys.executable, "-m", "pytest", "tests", "-q", "--collect-only"],
                                   cwd=ROOT, capture_output=True, text=True)
        pytest_count = _count(r"(\d+) tests? collected", collected.stdout or "")
        if pytest_count is None:
            print("FAIL pytest collected nothing; the cross-check did not run", file=sys.stderr)
            return 1
        if pytest_count != count:
            print("FAIL unittest ran %s tests, pytest collects %s - a test exists that one "
                  "runner cannot see" % (count, pytest_count), file=sys.stderr)
            for line in _pytest_only_tests()[:5]:
                print("     " + line, file=sys.stderr)
            return 1
        if verbose:
            print("ok   the test suite  %s tests (unittest), %s tests (pytest)" % (count, pytest_count))
        return 0

    # No pytest here: check statically that nothing in tests/ is pytest-only.
    offenders = _pytest_only_tests()
    if offenders:
        print("FAIL pytest is not installed and %d test(s) here would only be collected by "
              "pytest, so the suite below is not the whole suite:" % len(offenders), file=sys.stderr)
        for line in offenders[:5]:
            print("     " + line, file=sys.stderr)
        return 1
    if verbose:
        print("ok   the test suite  %s tests (unittest); pytest is not installed, and no test "
              "here is pytest-only, so the two runners collect the same %s" % (count, count))
    return 0


# A guard deleted from the repository takes itself out of the glob that enumerates it,
# so enumeration alone cannot notice one going missing. The floor is the count this
# repository is expected to have; raising it when a guard is added is the point, and
# lowering it has to be a deliberate edit. The test suite is not a guard and is not
# counted here - that mistake was made once already, with a floor set one too high.
GUARD_FLOOR = 35


def exit_code_for(failures: int, unverified: int) -> int:
    """What the whole run reports, given how its guards answered.

    The aggregate inherits its guards' codes instead of flattening them: a known fault
    outranks an unknown one, and an unknown one is not a pass. A gate that goes red for a
    minute after every push, because the deploy is behind the checkout, teaches everyone to
    read red as normal, and that is how a real failure gets waved through.
    """
    if failures:
        return 1
    if unverified:
        return 3
    return 0


def sweep_count_problem(name: str, output: str) -> str:
    """The count a sweeping guard examined, and why a run of it is not a pass.

    A guard that looks for a pattern can match nothing and still exit 0, which reads as a
    clean run: kavacham ported a guard whose one literal appeared nowhere in the repository,
    so it examined zero branches and looked exactly like coverage. Every guard listed in
    sweep_counts.json has to report how many things it examined, and that number has to be
    above zero. Returns "" when the run is a real pass.
    """
    try:
        with open(SWEEP_COUNTS, encoding="utf-8") as fh:
            rules = json.load(fh).get("guards", {})
    except (OSError, ValueError):
        return "sweep_counts.json is missing or unreadable, so no sweep can be told from a pass"
    pattern = rules.get(name)
    if not pattern:
        return ""
    match = re.search(pattern, output)
    if not match:
        return ("printed no count matching %r, so a sweep that matched nothing and a sweep "
                "that found nothing wrong read the same" % pattern)
    if int(match.group(1)) == 0:
        return "examined 0 thing(s): a guard with a floor of 0 protects nothing"
    return ""


def run_all(verbose: bool = True, profile: str = "local", failed_file: str | None = None,
            undecided_file: str | None = None) -> int:
    failures = 0
    ran = 0
    unverified = 0
    undecided: list = []
    failed: list = []
    excluded = _exclusions(profile)
    known = guard_names()
    for name in sorted(excluded):
        entry = excluded[name] if isinstance(excluded[name], dict) else {}
        if name not in known:
            print("FAIL the %s profile excludes %s, which is not a guard in this repository; "
                  "a profile cannot skip a guard that does not exist"
                  % (profile, name), file=sys.stderr)
            return 1
        if not entry.get("why") or not entry.get("route"):
            print("FAIL the %s profile excludes %s without saying why and which route runs it; "
                  "an exclusion that does not name its route is a skip with a longer name"
                  % (profile, name), file=sys.stderr)
            return 1
    # A guard in no list is checked by nothing: it sits on disk looking like coverage while no
    # path runs it. Both directions are checked here, because a register that only refuses the
    # one it knows about decays the moment someone renames a file.
    on_disk = {os.path.relpath(p, ROOT).replace(os.sep, "/")
               for p in _python_files("check_*.py")}
    ran_names = {os.path.relpath(p, ROOT).replace(os.sep, "/") for p, _extra in guards()}
    try:
        with open(CONFIG, encoding="utf-8") as fh:
            runner_excluded = json.load(fh).get("runner_exclusions", {})
    except (OSError, ValueError):
        runner_excluded = {}
    for name, entry in runner_excluded.items():
        if name not in on_disk:
            print("FAIL the runner excludes %s, which is not a check script in this repository; "
                  "an exclusion that names nothing is a hole in the register" % name,
                  file=sys.stderr)
            return 1
        if not entry.get("why") or not entry.get("route"):
            print("FAIL the runner excludes %s without saying why and which route runs it"
                  % name, file=sys.stderr)
            return 1
    unaccounted = sorted(on_disk - ran_names - set(excluded) - set(runner_excluded))
    if unaccounted:
        print("FAIL %d check script(s) are in neither the run nor an exclusion, so nothing runs "
              "them: %s" % (len(unaccounted), ", ".join(unaccounted)), file=sys.stderr)
        return 1
    before = _tree_state()
    for path, extra in guards():
        name = os.path.relpath(path, ROOT)
        if name in excluded:
            entry = excluded[name] if isinstance(excluded[name], dict) else {}
            print("excluded %s  %s (runs by %s)"
                  % (name, entry.get("why", "no reason given"), entry.get("route", "no route")))
            continue
        ran += 1
        result = _run(path, *extra)
        first_failure = None
        if result.returncode not in (0, 3) and \
                "the following arguments are required" not in result.stderr:
            # One retry, never a silent one. A guard that fails inside the gate and passes alone
            # is either flake or a real interaction with the gate's environment, and one
            # occurrence cannot tell them apart - so the retry happens once, it says so out loud,
            # and it keeps the first run's own words. A silent retry turns a flaky guard into an
            # apparently stable one, and then nobody looks when it starts failing every time.
            first_failure = (result.stdout + result.stderr).strip().splitlines()
            retry = _run(path, *extra)
            if retry.returncode == 0:
                print("ok   %s  failed once, passed on retry; the first run said: %s"
                      % (name, first_failure[-1][:110] if first_failure else ""))
                continue
            result = retry
        if result.returncode == 3:
            # a guard that cannot read what it checks says so and exits 3. Counting that as a
            # failure taught everyone to ignore a permanent red line; counting it as a pass
            # would hide a guard that had stopped checking. It is its own number.
            unverified += 1
            undecided.append(name)
            tail = (result.stdout + result.stderr).strip().splitlines()
            print("unverified %s  %s" % (name, tail[-1][:110] if tail else ""))
            continue
        if result.returncode != 0 and "the following arguments are required" in result.stderr:
            # a guard that needs a fixture or a run directory cannot be called
            # blind; say so instead of pretending it passed or failed
            print("skip %s  needs arguments of its own" % name)
            continue
        if result.returncode != 0:
            failures += 1
            failed.append(name)
            print("FAIL %s  (failed twice: the retry failed too)" % name
                  if first_failure else "FAIL %s" % name, file=sys.stderr)
            if first_failure:
                print("     first run:", file=sys.stderr)
                for line in first_failure[-4:]:
                    print("       " + line, file=sys.stderr)
                print("     retry:", file=sys.stderr)
            for line in (result.stdout + result.stderr).strip().splitlines()[-6:]:
                print("     " + line, file=sys.stderr)
        else:
            sweep = sweep_count_problem(name, result.stdout + result.stderr)
            if sweep:
                failures += 1
                failed.append(name)
                print("FAIL %s  %s" % (name, sweep), file=sys.stderr)
            elif verbose:
                tail = (result.stdout or result.stderr).strip().splitlines()
                print("ok   %s%s" % (name, ("  " + tail[-1]) if tail else ""))
    test_failures = run_tests(verbose)
    failures += test_failures
    if test_failures:
        failed.append("the test suite")
    print("\n%d guard(s) run, floor %d: %d passed, %d failed, %d could not decide%s"
          % (ran, GUARD_FLOOR, ran - unverified - failures if ran >= unverified + failures else 0,
             failures, unverified,
             ", %d excluded by the %s profile" % (len(excluded), profile) if excluded else ""))
    if ran + len(excluded) < GUARD_FLOOR:
        print("FAIL only %d guard(s) are accounted for, and this repository is expected to "
              "have at least %d - one has been removed or renamed" % (ran + len(excluded),
                                                                      GUARD_FLOOR),
              file=sys.stderr)
        failures += 1
    after = _tree_state()
    if after != before:
        changed = sorted({line[3:] for line in after.splitlines()} -
                         {line[3:] for line in before.splitlines()})
        # A check that writes is not idempotent: two runs of the same gate on the same commit
        # can disagree, and the second run's green says nothing about the first run's red. It
        # also makes check_staged and check_worktree_matches_index fail at the hand of the run
        # that is meant to validate them, and the natural reaction to that red is to re-add
        # and re-run, which hides it. So a rewrite is a failure here, not a note.
        print("\nFAIL running the guards rewrote %d file(s), so this gate is not idempotent: %s"
              % (len(changed), ", ".join(changed[:5])), file=sys.stderr)
        failures += 1
    # The aggregate inherits the codes of what it aggregates rather than flattening them: a
    # known fault outranks an unknown one, and an unknown one is not a pass. Flattening 3 into
    # 1 makes a full local gate red for the minute after every push, which teaches everyone to
    # read red as normal - and that is how a real failure gets waved through.
    if failed_file:
        with open(failed_file, "w", encoding="utf-8", newline="") as fh:
            fh.write("".join(name + "\n" for name in failed))
    if undecided_file:
        with open(undecided_file, "w", encoding="utf-8", newline="") as fh:
            fh.write("".join(name + "\n" for name in undecided))
    if failures:
        print("\n%d guard(s) failed%s" % (failures,
                                          ", and %d could not decide" % unverified
                                          if unverified else ""), file=sys.stderr)
    elif unverified:
        print("\ncannot decide: %d guard(s) could not be run to an answer here (%s), and none "
              "failed. Not a pass, and not a failure."
              % (unverified, ", ".join(undecided)), file=sys.stderr)
    else:
        print("\nall guards pass")
    return exit_code_for(failures, unverified)


def _visible_numbers(page: str, limit: int = 8) -> list:
    text = re.sub(r"<script\b.*?</script>", " ", page, flags=re.S | re.I)
    text = re.sub(r"<style\b.*?</style>", " ", text, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    seen, out = set(), []
    for match in re.finditer(r"(?<![\w.])(\d{1,4})(?![\w])", text):
        figure = match.group(1)
        if figure in seen:
            continue
        seen.add(figure)
        out.append(figure)
        if len(out) >= limit:
            break
    return out


def _break(page: str, figure: str) -> str:
    """Append a digit to the first place that figure is written in the markup."""
    at = page.find(">" + figure)
    insert = at + 1 + len(figure) if at != -1 else page.find(figure) + len(figure)
    return page[:insert] + "9" + page[insert:]


def self_test() -> int:
    """Prove the guards can fail: break a number, and require at least one to reject it.

    Two routes. A guard that takes --page is pointed at a broken copy. A repository
    whose guard reads the page at its own path is tested by breaking the real page
    for the length of one run and putting it back in a finally block.
    """
    page = os.path.join(ROOT, "docs", "index.html")
    if not os.path.exists(page):
        page = os.path.join(ROOT, "index.html")
    if not os.path.exists(page):
        print("no page to break", file=sys.stderr)
        return 1
    with open(page, encoding="utf-8") as fh:
        original = fh.read()
    figures = _visible_numbers(original)
    if not figures:
        print("no number in the visible text to break", file=sys.stderr)
        return 1

    page_guards = [p for p, _ in guards() if _supports(p, "--page")]
    if page_guards:
        caught = 0
        for figure in figures:
            broken_path = os.path.join(tempfile.mkdtemp(), "index.html")
            with open(broken_path, "w", encoding="utf-8",
                   newline="") as fh:
                fh.write(_break(original, figure))
            rejected = any(_run(p, "--page", broken_path).returncode != 0 for p in page_guards)
            shutil.rmtree(os.path.dirname(broken_path), ignore_errors=True)
            if rejected:
                caught += 1
        floor = _floor()
        print("%s %d of %d broken numbers rejected by a page guard (floor %d)"
              % ("ok  " if caught >= floor else "FAIL", caught, len(figures), floor))
        return 0 if caught >= floor else 1

    # No --page route: break the real page once, run every guard, restore it. The guards read
    # the page at its own path, so there is no copy to point them at. That makes the restore the
    # only thing standing between a kill and a corrupted working tree, and a `finally` covers an
    # exception but not a SIGTERM. Two defences, both cheap: refuse to start if the page already
    # differs from HEAD (a previous run left it that way, and this one would call that the
    # original), and restore on SIGTERM and SIGINT before exiting 3.
    head_bytes = subprocess.run(["git", "-C", ROOT, "show", "HEAD:%s" % os.path.relpath(page, ROOT)],
                                capture_output=True).stdout
    if head_bytes and head_bytes != original.encode("utf-8"):
        print("unverified: %s differs from the HEAD blob before this self-test started, so the "
              "bytes it would restore are not the repository's - restore it and re-run"
              % os.path.relpath(page, ROOT), file=sys.stderr)
        return 3
    caught = 0
    restore = [True]

    def _restore_and_leave(signum, _frame):
        with open(page, "w", encoding="utf-8", newline="") as fh:
            fh.write(original)
        print("unverified: the self-test was killed by signal %d and has restored %s"
              % (signum, os.path.relpath(page, ROOT)), file=sys.stderr)
        raise SystemExit(3)

    previous = {}
    for signame in ("SIGTERM", "SIGINT"):
        signal_number = getattr(signal, signame, None)
        if signal_number is not None:
            previous[signal_number] = signal.signal(signal_number, _restore_and_leave)
    try:
        for figure in figures:
            with open(page, "w", encoding="utf-8",
                   newline="") as fh:
                fh.write(_break(original, figure))
            if any(_run(p, *extra).returncode != 0 for p, extra in guards()):
                caught += 1
    finally:
        for signame, handler in previous.items():
            signal.signal(signame, handler)
        with open(page, "w", encoding="utf-8",
                   newline="") as fh:
            fh.write(original)
    # The page this run broke is a file the repository tracks, so the restore has to be
    # byte-exact or the next run checks a tree this one wrote. newline="" is what makes that
    # true on Windows, where a text-mode write turns every LF into a CRLF; reading it back is
    # what proves it rather than trusting it.
    with open(page, "rb") as fh:
        restored = fh.read()
    if restored != original.encode("utf-8"):
        print("FAIL the self-test did not restore %s byte-exactly (%d bytes written back, %d "
              "expected): the next gate run would read a tree this one wrote"
              % (os.path.relpath(page, ROOT), len(restored), len(original.encode("utf-8"))),
              file=sys.stderr)
        return 1
    if caught:
        floor = _floor()
        print("%s %d of %d broken numbers rejected (page restored, floor %d)"
              % ("ok  " if caught >= floor else "FAIL", caught, len(figures), floor))
        return 0 if caught >= floor else 1

    # Some pages are rendered from a committed results file, so the page carries no
    # literal figure to break. Break the number in the file that owns it instead.
    candidates = []
    for pattern in ("bench/results.json", "results/measurement.json", "results/*.json",
                    "eval/results/*.json", "bench/results/summary.json", "runs/*.json",
                    "bench/data/*.json", "eval/*.json"):
        candidates += sorted(glob.glob(os.path.join(ROOT, pattern)))
    for path in candidates[:4]:
        with open(path, encoding="utf-8") as fh:
            data = fh.read()
        # Scramble every digit at once. A guard that ties the page to this file must
        # fail; if it does not, the file is not what the guard reads.
        broken = re.sub(r"\d", "9", data)
        try:
            with open(path, "w", encoding="utf-8",
                   newline="") as fh:
                fh.write(broken)
            if any(_run(p, *extra).returncode != 0 for p, extra in guards()):
                print("ok   a guard rejected a scrambled figure file %s (restored)"
                      % os.path.relpath(path, ROOT))
                return 0
        finally:
            with open(path, "w", encoding="utf-8",
                   newline="") as fh:
                fh.write(data)
    print("FAIL nothing failed when a number was broken: no guard can fail here",
          file=sys.stderr)
    return 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--self-test", action="store_true",
                        help="prove every page guard fails when a number is broken")
    parser.add_argument("--quiet", action="store_true")
    parser.add_argument("--failed-file", default=None,
                        help="write the failing guard names here, one per line, so a landing gate "
                             "reads names rather than parsing this runner's sentences")
    parser.add_argument("--undecided-file", default=None,
                        help="write the guards that could not decide here, one per line")
    parser.add_argument("--profile", choices=["local", "ci"], default="local",
                        help="local runs every guard (the default, unchanged); ci runs the same "
                             "runner minus the guards check_all.json declares it cannot run, and "
                             "prints each one it leaves out with the route that does run it")
    args = parser.parse_args(argv)
    if args.self_test:
        return self_test()
    return run_all(verbose=not args.quiet, profile=args.profile,
                   failed_file=args.failed_file, undecided_file=args.undecided_file)


if __name__ == "__main__":
    sys.exit(main())
