"""The commit script sets the identity itself, refuses a wrong one, and reads the commit back.

The fault this exists for: the identity was passed on every commit as `git -c user.name=...`, so
only the pre-commit hook stood between a typo and the remote - and a hook is switched off by
`-c core.hooksPath=/dev/null` on the command line, which beats `.git/config`. These tests run the
script in a scratch repository, so they exercise the real commit path without touching this one.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NAME = "Venkata Satya Samrudh Dwivedula"
EMAIL = "samrudhdwivedula12@gmail.com"


class CommitScriptTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = os.path.join(self.tmp.name, "repo")
        os.makedirs(os.path.join(self.repo, "scripts"))
        for name in ("commit.py", "check_commit_identity.py", "check_staged.py"):
            shutil.copy(os.path.join(ROOT, "scripts", name),
                        os.path.join(self.repo, "scripts", name))
        self.git("init", "-q")
        with open(os.path.join(self.repo, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("one\n")
        self.git("add", "-A")
        # A first commit as somebody else, so the repository has a HEAD for the staging check to
        # compare against and so the identity this script writes is visibly its own.
        self.git("-c", "user.name=Fixture Author", "-c", "user.email=fixture@example.com",
                 "commit", "-q", "-m", "fixture")
        with open(os.path.join(self.repo, "b.txt"), "w", encoding="utf-8") as fh:
            fh.write("two\n")
        self.git("add", "-A")

    def git(self, *args, env=None):
        return subprocess.run(["git", "-C", self.repo] + list(args), capture_output=True,
                              text=True, env=env)

    def commit(self, *args, env=None):
        return subprocess.run([sys.executable, os.path.join(self.repo, "scripts", "commit.py")]
                              + list(args), cwd=self.repo, capture_output=True, text=True,
                              env=env, timeout=120)

    def load_script(self):
        """The commit script, loaded against the scratch repository, for a wrong constant."""
        import importlib.util
        path = os.path.join(self.repo, "scripts", "commit.py")
        spec = importlib.util.spec_from_file_location("commit_script_under_test", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_it_commits_as_him_with_no_identity_configured(self):
        """A clone with no user.name and no user.email still gets the right identity."""
        done = self.commit("-m", "a subject")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        identity = self.git("log", "-1", "--format=%an|%ae|%cn|%ce").stdout.strip()
        self.assertEqual(identity, "|".join([NAME, EMAIL, NAME, EMAIL]))
        self.assertIn("a subject", self.git("log", "-1", "--format=%s").stdout)

    def test_it_refuses_a_wrong_identity_before_committing(self):
        """The refusal is the point: a wrong name must not reach a commit at all.

        The identity is not a value a caller can type here - that is the fix - so the wrong name is
        put where a wrong name would really come from: the constant this script reads. The module
        is loaded against the scratch repository and its name is changed before the commit is
        attempted.
        """
        module = self.load_script()
        module.NAME = "Instinct Agent"
        code = module.main(["-m", "a subject"])
        self.assertEqual(code, 1)
        self.assertNotIn("a subject", self.git("log", "-1", "--format=%s").stdout,
                         "a refused commit exists")

    def test_it_refuses_when_nothing_is_staged(self):
        self.git("reset", "-q")
        done = self.commit("-m", "a subject")
        self.assertEqual(done.returncode, 1)
        self.assertIn("nothing is staged", done.stderr)

    def test_it_refuses_an_unstaged_edit_the_status_output_hides(self):
        """check_staged's whole reason for existing, run from the commit path itself."""
        with open(os.path.join(self.repo, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("edited after the fixture commit\n")
        done = self.commit("-m", "a subject")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("refusing to commit", done.stderr)
        self.assertIn("not staged", done.stderr)
        self.assertNotIn("a subject", self.git("log", "-1", "--format=%s").stdout)

    def test_the_hook_off_switch_does_not_remove_this_scripts_own_check(self):
        """`--no-hook` is the shape of the fault: with no hook, the script still refuses."""
        module = self.load_script()
        module.NAME = "Claude"
        code = module.main(["-m", "a subject", "--no-hook"])
        self.assertEqual(code, 1)
        self.assertNotIn("a subject", self.git("log", "-1", "--format=%s").stdout)


if __name__ == "__main__":
    unittest.main()

class ThePrePushHook(unittest.TestCase):
    """A guard that only runs at commit time misses what a rebase rewrites.

    On 2026-12-30 a commit went out with an agent identity as its committer: `git am` had
    been given the identity flags in a fresh clone, the rebase that followed had not, and
    the pre-commit hook never ran there at all. The identity guard said so after the push.
    """

    def test_the_hook_exists_is_executable_and_calls_the_guard(self):
        path = os.path.join(ROOT, ".githooks", "pre-push")
        self.assertTrue(os.path.exists(path), ".githooks/pre-push does not exist")
        self.assertTrue(os.access(path, os.X_OK), ".githooks/pre-push is not executable")
        with open(path, encoding="utf-8") as fh:
            body = fh.read()
        self.assertIn("check_commit_identity.py", body)

    def test_git_records_it_as_executable(self):
        out = subprocess.run(["git", "-C", ROOT, "ls-files", "-s", ".githooks/pre-push"],
                             capture_output=True, text=True).stdout.strip()
        self.assertTrue(out, ".githooks/pre-push is not tracked")
        self.assertEqual(out.split()[0], "100755",
                         "a clone would get a file git will not execute")

class WhatThePassLineMayClaim(unittest.TestCase):
    """The build's checkout is fifty commits deep, and the pass line said "the whole
    history's 50 commits" - a window described as the history."""

    def test_a_shallow_clone_says_it_is_one(self):
        from scripts.check_commit_identity import window_phrase  # noqa: F401
        self.assertIn("shallow", window_phrase(0, 50, True))

    def test_a_full_clone_claims_the_history(self):
        import sys
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        import check_commit_identity
        self.assertEqual(check_commit_identity.window_phrase(0, 458, False),
                         "whole history's 458")

    def test_a_limit_is_named_as_a_limit(self):
        import sys
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        import check_commit_identity
        self.assertEqual(check_commit_identity.window_phrase(50, 50, False), "last 50")

