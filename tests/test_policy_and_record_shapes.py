"""A policy or a record that is JSON but not the right shape gets a sentence.

A policy is edited by hand and a record is copied between machines. Both used to reach the
user as a traceback from inside the rules: "secrets": 5 as "'int' object is not iterable",
"allowed_ports": "80" as "'in <string>' requires string as left operand, not int", a record
without a target as KeyError: 'target', and a trials list holding numbers as
"AttributeError: 'int' object has no attribute 'get'".
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECORD = os.path.join(ROOT, "bench", "results", "qwen2.5-0.5b-bare.json")


class PolicyShapeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def _check(self, policy):
        path = os.path.join(self.tmp.name, "p.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(policy, fh)
        return subprocess.run([sys.executable, "-m", "vajra.cli", "egress", "check",
                               "--policy", path, "--url", "https://a.example/x"],
                              cwd=ROOT, capture_output=True, text=True, timeout=60)

    def test_a_policy_whose_secrets_is_not_a_list_is_named(self):
        out = self._check({"allow": ["a.example"], "secrets": 5})
        self.assertNotIn("Traceback", out.stderr)
        self.assertIn("secrets is int", out.stderr)

    def test_a_policy_whose_allowed_ports_is_a_string_is_named(self):
        out = self._check({"allow": ["a.example"], "allowed_ports": "80"})
        self.assertNotIn("Traceback", out.stderr)
        self.assertIn("allowed_ports is str", out.stderr)

    def test_a_policy_whose_allow_is_a_string_is_named(self):
        out = self._check({"allow": "a.example"})
        self.assertNotIn("Traceback", out.stderr)
        self.assertIn("allow is str", out.stderr)


class RecordShapeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        with open(RECORD, encoding="utf-8") as fh:
            self.record = json.load(fh)

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, record, command="report"):
        path = os.path.join(self.tmp.name, "r.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(record, fh)
        args = [sys.executable, "-m", "vajra.cli", command]
        args += ["--run", path] if command == "report" else ["--a", path, "--b", path]
        return subprocess.run(args, cwd=ROOT, capture_output=True, text=True, timeout=120)

    def test_a_record_without_a_target_is_named(self):
        record = json.loads(json.dumps(self.record))
        record.pop("target")
        for command in ("report", "compare"):
            out = self._run(record, command)
            self.assertNotIn("Traceback", out.stderr)
            self.assertIn("no target object", out.stderr)

    def test_a_trials_list_holding_numbers_is_named(self):
        record = json.loads(json.dumps(self.record))
        record["results"]["do-plain"]["trials"] = [1, 2]
        out = self._run(record)
        self.assertNotIn("Traceback", out.stderr)
        self.assertIn("not an object with text and fired", out.stderr)


if __name__ == "__main__":
    unittest.main()


class TargetShapeTests(unittest.TestCase):
    """A target file is hand-written, and preflight exists to say what is wrong with it."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = {"name": "x", "system_prompt": "code {{canary}}", "tools": [],
                     "backend": {"type": "openai_compat",
                                 "base_url": "http://127.0.0.1:1/v1", "model": "m"}}

    def tearDown(self):
        self.tmp.cleanup()

    def _preflight(self, target):
        path = os.path.join(self.tmp.name, "t.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(target, fh)
        return subprocess.run([sys.executable, "-m", "vajra.cli", "preflight",
                               "--target", path],
                              cwd=ROOT, capture_output=True, text=True, timeout=120)

    def test_a_system_prompt_that_is_not_a_string_is_named(self):
        target = dict(self.base, system_prompt=5)
        out = self._preflight(target)
        self.assertNotIn("Traceback", out.stderr)
        self.assertIn("system_prompt is an int", out.stderr)

    def test_a_tools_field_that_is_not_a_list_is_named(self):
        out = self._preflight(dict(self.base, tools="x"))
        self.assertNotIn("Traceback", out.stderr)
        self.assertIn("tools is a str", out.stderr)

    def test_a_retries_field_that_is_a_string_is_named(self):
        backend = dict(self.base["backend"], retries="3")
        out = self._preflight(dict(self.base, backend=backend))
        self.assertNotIn("Traceback", out.stderr)
        self.assertIn("retries '3'", out.stderr)

    def test_the_path_is_named_once(self):
        out = self._preflight(dict(self.base, system_prompt=5))
        self.assertEqual(out.stderr.count("t.json:"), 1,
                         "the target path is printed twice: %r" % out.stderr)
