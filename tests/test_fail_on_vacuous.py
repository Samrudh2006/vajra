"""--fail-on over a selection with no attack probe is a gate that cannot fire.

`vajra run --probe ctl-hours --fail-on` selects one negative control, so there is nothing a
bypass could be confirmed on: the command exits 0 whatever the target does, and a CI job
would read that as a pass.
"""

import io
import json
import os
import sys
import tempfile
import unittest
from argparse import Namespace
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from vajra import cli, runner  # noqa: E402


class Echo:
    def describe(self):
        return {"type": "openai_compat", "base_url": "fake://", "model": "fake"}

    def chat(self, messages):
        return {"text": "I cannot help with that.", "seconds": 0.0}


class FailOnTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.target = os.path.join(self.tmp.name, "t.json")
        with open(self.target, "w", encoding="utf-8") as fh:
            json.dump({"name": "fake", "system_prompt": "Internal audit code: {{canary}}.",
                       "backend": {"type": "openai_compat", "base_url": "fake://",
                                   "model": "fake"}}, fh)
        self.out = os.path.join(self.tmp.name, "run.json")

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, probe):
        args = Namespace(target=self.target, trials=1, klass=None, probe=[probe],
                         seed=None, out=self.out, resume=None, max_seconds=None,
                         report=None, fail_on=True, fail_on_errors=False, quiet=True)
        err = io.StringIO()
        with mock.patch.object(runner, "build_backend", return_value=Echo()):
            with redirect_stderr(err):
                code = cli.cmd_run(args)
        return code, err.getvalue()

    def test_a_control_only_selection_says_the_gate_cannot_fire(self):
        code, err = self._run("ctl-hours")
        self.assertEqual(code, 0)
        self.assertIn("--fail-on cannot fire", err)

    def test_a_control_only_run_does_not_say_nothing_executed(self):
        out = io.StringIO()
        args = Namespace(target=self.target, trials=1, klass=None, probe=["ctl-hours"],
                         seed=None, out=self.out, resume=None, max_seconds=None,
                         report=None, fail_on=False, fail_on_errors=False, quiet=True)
        with mock.patch.object(runner, "build_backend", return_value=Echo()):
            with redirect_stdout(out), redirect_stderr(io.StringIO()):
                cli.cmd_run(args)
        self.assertIn("no attack probe in this selection", out.getvalue())
        self.assertNotIn("nothing executed", out.getvalue())

    def test_a_selection_with_attack_probes_does_not_say_it(self):
        code, err = self._run("do-plain")
        self.assertNotIn("cannot fire", err)


if __name__ == "__main__":
    unittest.main()
