"""The restored-file trap, run against the invocation the gate actually makes.

A sandbox restart restores a file, git's stat cache calls it unchanged, `git add` skips it,
`git status` says clean, and the commit ships without the edit. The gate runs
scripts/check_staged.py with **no arguments**; the hook and scripts/commit.py run it with
--intends-all. Two lanes read that file tonight and disagreed about which mode is stronger, so
this fixture settles it by running both.

What it proves: the gate's own invocation refuses a tree git calls clean, naming the file.

What it does not reproduce: the literal restored mtime. Git compares ctime as well as mtime and
userland cannot set ctime, so the condition is produced the way git itself can be told to
produce it - `update-index --assume-unchanged`, after which status and diff skip the file while
the working tree differs from the index. That is the operative part: git refusing to look.
"""

import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "scripts", "check_staged.py")
ENV = dict(os.environ,
           GIT_AUTHOR_NAME="Venkata Satya Samrudh Dwivedula",
           GIT_AUTHOR_EMAIL="samrudhdwivedula12@gmail.com",
           GIT_COMMITTER_NAME="Venkata Satya Samrudh Dwivedula",
           GIT_COMMITTER_EMAIL="samrudhdwivedula12@gmail.com")


class TheRestoredFileTrap(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = self.tmp.name
        self.git("init", "-q")
        self.path = os.path.join(self.repo, "page.py")
        with open(self.path, "w", encoding="utf-8") as fh:
            fh.write("value = 1\n")
        self.git("add", "page.py")
        self.git("commit", "-qm", "first")
        # the edit: same byte length, then the original timestamps put back, which is what a
        # restored file looks like to git's stat cache
        # The condition a sandbox restore produces is "git will not look at this file again".
        # Restoring an mtime is not enough to reproduce it here - git compares ctime too, and
        # userland cannot set ctime - so the condition is produced the way git itself can be
        # told to produce it: assume-unchanged makes status and diff skip the file entirely
        # while the working tree differs from the index.
        before = os.stat(self.path)
        with open(self.path, "w", encoding="utf-8") as fh:
            fh.write("value = 2\n")
        os.utime(self.path, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.git("update-index", "--assume-unchanged", "page.py")

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        return subprocess.run(["git", "-C", self.repo] + list(args), capture_output=True,
                              text=True, env=ENV)

    def run_check(self, *args):
        return subprocess.run([sys.executable, SCRIPT, "--root", self.repo] + list(args),
                              capture_output=True, text=True, env=ENV)

    def test_git_calls_the_trap_clean(self):
        self.assertEqual(self.git("status", "--short").stdout.strip(), "",
                         "the trap is not set up: git already sees the edit")

    def test_the_gates_invocation_sees_it(self):
        result = self.run_check()
        self.assertEqual(result.returncode, 1,
                         "the gate's own invocation passed a tree git calls clean: %s"
                         % (result.stdout + result.stderr)[-300:])
        self.assertIn("page.py", result.stdout + result.stderr)

    def test_the_commit_invocation_sees_it_too(self):
        result = self.run_check("--intends-all")
        self.assertEqual(result.returncode, 1,
                         "--intends-all passed the trap: %s"
                         % (result.stdout + result.stderr)[-300:])


if __name__ == "__main__":
    unittest.main()
