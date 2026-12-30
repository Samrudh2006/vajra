"""The ci profile and the parity guard that reads it.

A profile is the quietest way to lose a guard: it stops running and the run still says
"all guards pass". These tests pin the three things that keep it honest - an exclusion
must name a real guard, must say why and by which route, and the profile plus its
exclusions must still account for every guard in the repository. They also pin the
direction the ratio is about: no guard may exist that no workflow invokes.
"""

from __future__ import annotations

import contextlib
import io
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_all  # noqa: E402
import check_ci_parity  # noqa: E402


def run_profile(config: dict) -> tuple:
    """run_all under a doctored config, with stderr captured."""
    real = check_all._config
    check_all._config = lambda: config
    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = check_all.run_all(verbose=False, profile="ci")
    finally:
        check_all._config = real
    return code, err.getvalue()


class TheCIProfile(unittest.TestCase):
    def test_an_exclusion_naming_a_guard_that_does_not_exist_fails_the_run(self):
        config = dict(check_all._config())
        config["ci_exclusions"] = {"scripts/check_imaginary.py": {"why": "w", "route": "r"}}
        code, err = run_profile(config)
        self.assertEqual(code, 1)
        self.assertIn("not a guard in this repository", err)

    def test_an_exclusion_without_a_route_fails_the_run(self):
        config = dict(check_all._config())
        config["ci_exclusions"] = {"scripts/check_live.py": {"why": "w"}}
        code, err = run_profile(config)
        self.assertEqual(code, 1)
        self.assertIn("without saying why and which route", err)

    def test_every_real_exclusion_says_why_and_by_which_route(self):
        excluded = check_all._exclusions("ci")
        for name, entry in excluded.items():
            with self.subTest(guard=name):
                self.assertTrue(entry.get("why"), name)
                self.assertTrue(entry.get("route"), name)

    def test_the_profile_and_its_exclusions_account_for_every_guard(self):
        excluded = {os.path.basename(name)[:-3] for name in check_all._exclusions("ci")}
        invoked = set(check_ci_parity.runner_guards("ci"))
        every = {os.path.basename(path)[:-3] for path, _extra in check_all.guards()}
        self.assertEqual(invoked | excluded, every)
        self.assertFalse(invoked & excluded, "a guard both invoked and excluded")

    def test_every_exclusion_is_keyed_the_way_the_guards_are_named(self):
        # the separator bug: on Windows relpath hands back scripts\\x.py, so a forward-slash
        # key matched nothing and a real exclusion looked like a guard that does not exist.
        # This runs on the Windows job, which is where that was found.
        keys = set(check_all._exclusions("ci"))
        self.assertTrue(keys, "the ci profile is expected to exclude something")
        self.assertEqual(keys - check_all.guard_names(), set(),
                         "exclusion keys that name no guard by the runner's own naming")
        for name in keys:
            self.assertNotIn("\\", name)

    def test_the_local_profile_excludes_nothing(self):
        self.assertEqual(check_all._exclusions("local"), {})


class TheWorkflows(unittest.TestCase):
    def test_a_workflow_runs_the_runner_in_the_ci_profile(self):
        with open(os.path.join(ROOT, ".github", "workflows", "ci.yml"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("scripts/check_all.py --profile ci", text)

    def test_no_guard_is_left_uninvoked(self):
        missing = check_ci_parity.uninvoked(check_ci_parity.ci_checks(),
                                            check_ci_parity.runner_profiles())
        self.assertEqual(missing, [], "no workflow runs %s" % ", ".join(missing))


if __name__ == "__main__":
    unittest.main()
