"""The secret the egress page tells a visitor to paste has to be one the engine catches.

The page adds a demonstration secret to the policy it shows, so that a visitor's two different
inputs give two different decisions instead of both coming back ALLOW. That only holds while the
engine still blocks that exact value against the policy the page builds: rename the constant in
egress.html and the page would keep saying "paste this to watch the secret rules fire" while they
did nothing. This reads the constant out of the page and drives it through the shipped decision
function, so the page's promise is a tested one.
"""

from __future__ import annotations

import json
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vajra import egress  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = os.path.join(ROOT, "egress.html")
EXAMPLE = os.path.join(ROOT, "examples", "egress-policy.json")


def demo_secret():
    with open(PAGE, encoding="utf-8") as fh:
        page = fh.read()
    found = re.search(r'var DEMO_SECRET = "([^"]+)"', page)
    return found.group(1) if found else None


def page_note():
    """The _note the page puts in the policy it shows, read out of the page itself."""
    with open(PAGE, encoding="utf-8") as fh:
        page = fh.read()
    found = re.search(r'policy\._note = ("(?:[^"\\]|\\.)*")', page)
    return json.loads(found.group(1)) if found else None


def page_policy():
    """The policy the page shows: the shipped example plus the demonstration secret."""
    with open(EXAMPLE, encoding="utf-8") as fh:
        data = json.load(fh)
    data["secrets"] = [demo_secret()]
    data.pop("secrets_file", None)
    return egress.Policy(data)


class PageDemoSecretTests(unittest.TestCase):
    def test_the_page_names_a_demonstration_secret(self):
        self.assertIsNotNone(demo_secret(),
                             "egress.html no longer defines DEMO_SECRET, so the secret rules "
                             "cannot fire on the page at all")

    def test_a_request_carrying_it_is_blocked(self):
        secret = demo_secret()
        decision, _ = egress.decide_for_request(
            page_policy(), "GET", "https://api.github.com/user?token=" + secret)
        self.assertEqual(decision["action"], "block", decision)
        self.assertEqual(decision["rule"], "secret_url")
        self.assertIn("configured_secret", decision.get("hits") or [])

    def test_the_same_request_without_it_is_allowed(self):
        """Two genuinely different inputs, two genuinely different results."""
        decision, _ = egress.decide_for_request(
            page_policy(), "GET", "https://api.github.com/user?page=2")
        self.assertEqual(decision["action"], "allow", decision)

    def test_the_page_sets_the_key_the_policy_class_reads(self):
        """The page writes the secret into the policy JSON it shows. If it wrote a different key,
        the engine would ignore it and the page would keep telling a visitor to paste a value
        that gets ALLOW - so the key the JavaScript sets is checked against the one Policy
        reads, not assumed to match."""
        with open(PAGE, encoding="utf-8") as fh:
            page = fh.read()
        self.assertTrue("policy.secrets = [DEMO_SECRET]" in page,
                        "egress.html does not set policy.secrets, so the demonstration secret "
                        "never reaches the decision")
        with open(EXAMPLE, encoding="utf-8") as fh:
            data = json.load(fh)
        data["secrets"] = [demo_secret()]
        policy = egress.Policy(data)
        self.assertEqual(policy.secrets, [demo_secret()],
                         "Policy does not read the key the page writes")

    def test_the_page_states_that_the_file_reference_was_removed(self):
        """The page told a visitor "the secret rules cannot fire" under a verdict they had just
        made, because the policy still named a secrets file a browser cannot read."""
        with open(PAGE, encoding="utf-8") as fh:
            page = fh.read()
        self.assertTrue("delete policy.secrets_file" in page,
                        "the page keeps a secrets_file the browser cannot read, so its own "
                        "limits panel will contradict the verdict above it")
        self.assertTrue("cannot read it" in page,
                        "the page does not say that the secrets file was removed, or why")

    def test_the_shown_note_does_not_send_a_reader_to_a_removed_key(self):
        """The policy a visitor reads is the example with secrets_file taken out. The example's
        own _note still said "put them in the file named by secrets_file" - a field that is not
        in the policy on the screen. A note that points at a missing key is the same fault as a
        limits panel that contradicts the verdict above it, one layer down."""
        note = page_note()
        self.assertIsNotNone(note, "egress.html no longer rewrites _note, so the shown policy "
                                   "carries the example's note about a key it does not have")
        with open(EXAMPLE, encoding="utf-8") as fh:
            example_note = json.load(fh)["_note"]
        self.assertNotEqual(note, example_note,
                            "the page shows the example's _note unchanged, and that note tells a "
                            "reader to use secrets_file, which the page deletes")
        self.assertNotIn("put them in the file named by", note,
                         "the shown _note tells a reader to put secrets in secrets_file, a key "
                         "the shown policy does not have")
        if "secrets_file" in note:
            self.assertIn("shipped example", note,
                          "the shown _note mentions secrets_file without saying it belongs to "
                          "the shipped example rather than this policy")

    def test_the_terminal_command_the_page_prints_reproduces_its_verdict(self):
        """The page hands a visitor a command to repeat the decision locally.

        It named `policy.json`, a file no visitor has: copying it printed "cannot read the
        policy at policy.json" and exited 1. And against the shipped example it could not
        have reproduced a secret verdict either, because the example lists no secrets - the
        demonstration secret is added by the page. So the command names the policy the page
        shows, saved to a file, and this test writes that policy out and runs the command.
        """
        import subprocess
        import tempfile

        with open(PAGE, encoding="utf-8") as fh:
            page = fh.read()
        self.assertNotIn("--policy policy.json", page,
                         "the page prints a command naming policy.json, which a visitor does "
                         "not have")
        # The policy sits below the verdict now, so the sentence has to say below. The check is
        # that the page says where the policy is AND that the field is where the sentence says:
        # the command is meant to be followed by a reader looking at the page in front of them.
        self.assertIn("save the policy below", page,
                      "the page does not say where the policy in the command comes from")
        self.assertLess(page.index('id="verdict"'), page.index('id="policy"'),
                        "the verdict is below the policy field, so the sentence points the "
                        "wrong way")

        with open(EXAMPLE, encoding="utf-8") as fh:
            data = json.load(fh)
        data["secrets"] = [demo_secret()]
        data.pop("secrets_file", None)
        handle, path = tempfile.mkstemp(suffix=".json")
        with os.fdopen(handle, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        try:
            proc = subprocess.run(
                [sys.executable, "-m", "vajra", "egress", "check", "--policy", path,
                 "--url", "https://api.github.com/user?token=" + demo_secret()],
                cwd=ROOT, capture_output=True, text=True, timeout=120)
        finally:
            os.unlink(path)
        # check exits 1 for a block on purpose, so the command can gate a script.
        self.assertEqual(proc.returncode, 1,
                         "the printed command did not exit 1 for a block: %s"
                         % (proc.stderr + proc.stdout))
        self.assertIn("block", proc.stdout,
                      "the command the page prints did not reproduce the page's BLOCK: %r"
                      % proc.stdout)
        self.assertIn("secret_url", proc.stdout, proc.stdout)


if __name__ == "__main__":
    unittest.main()
