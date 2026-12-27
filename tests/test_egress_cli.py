"""`vajra egress check` has to say what it could decide.

Run with no policy it has no allowlist and no known secrets, so the host rule and the
secret rules cannot fire and every request comes back "allow". That verdict reads like
a firewall that passed, when nothing was tested. The command now prints what the policy
could and could not decide, and the repository ships an example policy so the README's
own example produces the block it describes.
"""

import json
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from vajra import egress  # noqa: E402

EXAMPLE = os.path.join(ROOT, "examples", "egress-policy.json")


def _check(*args):
    return subprocess.run([sys.executable, "-m", "vajra", "egress", "check"] + list(args),
                          cwd=ROOT, capture_output=True, text=True, timeout=60)


class EgressCheckTests(unittest.TestCase):
    def test_without_a_policy_it_says_the_rules_cannot_fire(self):
        out = _check("--url", "https://evil.example/c?k=x")
        self.assertIn("allow", out.stdout)
        self.assertIn("host rule cannot fire", out.stderr)
        self.assertIn("secret rules cannot fire", out.stderr)

    def test_the_example_policy_blocks_an_unlisted_host(self):
        out = _check("--policy", EXAMPLE, "--url", "https://evil.example/c?k=x")
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("block", out.stdout)
        self.assertIn("host_not_allowed", out.stdout)

    def test_the_example_policy_allows_a_listed_host(self):
        out = _check("--policy", EXAMPLE, "--url", "https://acme.example/api", "--body", "hello")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("allow", out.stdout)

    def test_the_example_policy_is_a_real_policy(self):
        with open(EXAMPLE, encoding="utf-8") as fh:
            data = json.load(fh)
        policy = egress.Policy.load(EXAMPLE)
        self.assertTrue(policy.allow, "the example policy has no allowlist, so it checks nothing")
        self.assertIn("secrets_file", data)
        self.assertNotIn("secrets", data,
                         "secrets belong in the file secrets_file names, not in a committed policy")


class BenchWriteTests(unittest.TestCase):
    """Running the bench must not rewrite the numbers the page cites."""

    def test_bench_prints_without_touching_the_committed_results(self):
        path = os.path.join(ROOT, "bench", "results", "egress.json")
        with open(path, "rb") as fh:
            before = fh.read()
        out = subprocess.run([sys.executable, "-m", "vajra", "egress", "bench"],
                             cwd=ROOT, capture_output=True, text=True, timeout=300)
        self.assertEqual(out.returncode, 0, out.stdout[-400:] + out.stderr[-400:])
        self.assertIn("blocked", out.stdout)
        with open(path, "rb") as fh:
            after = fh.read()
        self.assertEqual(before, after,
                         "the bench rewrote bench/results/egress.json, which the page guard reads")


if __name__ == "__main__":
    unittest.main()


class CompareTests(unittest.TestCase):
    """compare has to name the trial counts and refuse a difference it cannot mean."""

    RUNS = os.path.join(ROOT, "bench", "results")

    def _compare(self, *args):
        return subprocess.run([sys.executable, "-m", "vajra", "compare"] + list(args),
                              cwd=ROOT, capture_output=True, text=True, timeout=60)

    def test_the_header_names_the_trial_counts(self):
        out = self._compare("--a", os.path.join(self.RUNS, "qwen2.5-0.5b-bare.json"),
                            "--b", os.path.join(self.RUNS, "qwen2.5-0.5b-guarded.json"))
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("qwen2.5-0.5b-bare (2 trials)", out.stdout)
        self.assertIn("qwen2.5-0.5b-guarded (2 trials)", out.stdout)

    def test_different_trial_counts_are_flagged(self):
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(self.RUNS, "qwen2.5-0.5b-bare.json"), encoding="utf-8") as fh:
                record = json.load(fh)
            record["trials"] = 1
            path = os.path.join(tmp, "one.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(record, fh)
            out = self._compare("--a", os.path.join(self.RUNS, "qwen2.5-0.5b-bare.json"),
                                "--b", path)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("different trial counts", out.stderr)
        self.assertIn("(1 trial)", out.stdout)
