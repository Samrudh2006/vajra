"""A policy field that is not one is refused, not ignored.

Found by driving the CLI as a client would: `vajra egress serve --policy` with a policy
written the natural way, `{"allow_hosts": ["api.github.com"]}`, started a proxy that
allowed `https://example.com/` - a host the policy was written to block. Nothing warned.
The key was not a field the rules read, so it was dropped, `allow` stayed empty, and
`block_unknown_hosts` had no list to block against; `Policy.host_allowed` returns True for
everything when the allowlist is empty.

The same pass found that `serve` never printed what `check` has always printed: the
sentences from `policy_limits` saying the policy has no allowlist. An operator was told
"listening" and nothing else.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from vajra import egress  # noqa: E402


class UnknownFields(unittest.TestCase):
    def test_a_misspelled_allowlist_is_refused(self):
        with self.assertRaises(egress.PolicyError) as caught:
            egress.Policy({"allow_hosts": ["api.github.com"], "block_unknown_hosts": True})
        message = str(caught.exception)
        self.assertIn("allow_hosts", message)
        self.assertIn("did you mean 'allow'", message)

    def test_the_message_lists_the_fields_that_do_exist(self):
        with self.assertRaises(egress.PolicyError) as caught:
            egress.Policy({"block_all": True})
        for field in ("allow", "allowed_ports", "secrets_file"):
            self.assertIn(field, str(caught.exception))

    def test_a_comment_key_is_allowed(self):
        policy = egress.Policy({"_note": "what this policy is for", "allow": ["a.example"]})
        self.assertEqual(policy.allow, ["a.example"])

    def test_the_shipped_example_loads(self):
        with open(os.path.join(ROOT, "examples", "egress-policy.json"), encoding="utf-8") as fh:
            policy = egress.Policy(json.load(fh))
        self.assertIn("api.github.com", policy.allow)
        self.assertTrue(policy.block_unknown_hosts)

    def test_every_declared_field_is_read(self):
        """A field listed in POLICY_FIELDS but never read would be refused, then ignored."""
        source = open(os.path.join(ROOT, "vajra", "egress.py"), encoding="utf-8").read()
        body = source.split("class Policy", 1)[1].split("@classmethod", 1)[0]
        for field in sorted(egress.POLICY_FIELDS):
            self.assertIn('"%s"' % field, body, "%s is declared but never read" % field)


class ServeRefusesAndWarns(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.log = os.path.join(self.tmp.name, "egress.log")

    def tearDown(self):
        self.tmp.cleanup()

    def _policy(self, data):
        path = os.path.join(self.tmp.name, "policy.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        return path

    def test_serve_will_not_start_on_a_misspelled_field(self):
        path = self._policy({"allow_hosts": ["api.github.com"], "block_unknown_hosts": True})
        out = subprocess.run([sys.executable, "-m", "vajra", "egress", "serve",
                              "--policy", path, "--port", "0", "--log", self.log],
                             cwd=ROOT, capture_output=True, text=True, timeout=30)
        self.assertNotEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("allow_hosts", out.stderr)
        self.assertNotIn("listening on", out.stdout)

    def test_serve_says_so_when_the_policy_has_no_allowlist(self):
        path = self._policy({"secrets": ["s3cret-value-xyz"]})
        proc = subprocess.Popen([sys.executable, "-m", "vajra", "egress", "serve",
                                 "--policy", path, "--port", "0", "--log", self.log],
                                cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True)
        try:
            warning = proc.stderr.readline()
            self.assertIn("no allowlist", warning)
            self.assertIn("host rule cannot fire", warning)
        finally:
            proc.kill()
            proc.wait(timeout=10)


if __name__ == "__main__":
    unittest.main()
