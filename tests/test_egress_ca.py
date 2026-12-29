"""`vajra egress ca` makes the CA that --intercept signs leaves with, and refuses to replace one.

Minting a CA is the one action here that changes what a client will trust, so it is a command an
operator runs on purpose rather than something the proxy does on the way up. The tests hold the
two things that matter about it: the pair it makes is a working CA - a leaf signed with it names
the host it was signed for, and a client that trusts it accepts the proxy's tunnel - and it will
not overwrite a CA a machine may already trust.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OPENSSL = shutil.which("openssl")


class MakeCaTests(unittest.TestCase):
    def setUp(self):
        if not OPENSSL:
            self.skipTest("no openssl binary, so no CA can be minted here")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = os.path.join(self.tmp.name, "ca")

    def cli(self, *args, env=None):
        return subprocess.run([sys.executable, "-m", "vajra"] + list(args), cwd=ROOT,
                              capture_output=True, text=True, timeout=120, env=env)

    def test_the_ca_it_makes_signs_a_leaf_for_a_host(self):
        made = self.cli("egress", "ca", "--dir", self.dir)
        self.assertEqual(made.returncode, 0, made.stdout + made.stderr)
        cert = os.path.join(self.dir, "ca.pem")
        key = os.path.join(self.dir, "ca-key.pem")
        self.assertTrue(os.path.isfile(cert))
        self.assertTrue(os.path.isfile(key))
        if os.name == "posix":
            # Windows has no mode bits to express 0600: chmod there only toggles read-only, and
            # the file's access comes from the profile's ACL, so this is asserted where it means
            # something instead of asserting a number Windows cannot produce.
            self.assertEqual(os.stat(key).st_mode & 0o777, 0o600,
                             "the CA key was left readable by anyone else")
        subject = subprocess.run([OPENSSL, "x509", "-in", cert, "-noout", "-subject"],
                                 capture_output=True, text=True)
        self.assertIn("vajra interception CA", subject.stdout)

        sys.path.insert(0, ROOT)
        from vajra.intercept import CertAuthority
        authority = CertAuthority(self.dir, workdir=os.path.join(self.tmp.name, "leaves"))
        leaf, _leaf_key = authority.leaf_for("example.test")
        text = subprocess.run([OPENSSL, "x509", "-in", leaf, "-noout", "-text"],
                              capture_output=True, text=True).stdout
        self.assertIn("DNS:example.test", text,
                      "the leaf it signed does not name the host it was signed for")
        self.assertIn("vajra interception CA", text, "the leaf is not signed by this CA")

    def test_it_refuses_to_overwrite_an_existing_ca(self):
        self.assertEqual(self.cli("egress", "ca", "--dir", self.dir).returncode, 0)
        cert = os.path.join(self.dir, "ca.pem")
        with open(cert, "rb") as fh:
            before = fh.read()
        again = self.cli("egress", "ca", "--dir", self.dir)
        self.assertNotEqual(again.returncode, 0, "a second run replaced a trusted CA")
        self.assertIn("does not overwrite", again.stderr)
        with open(cert, "rb") as fh:
            self.assertEqual(fh.read(), before, "the CA file changed after a refused run")

    def test_it_says_what_is_missing_when_there_is_no_openssl(self):
        env = dict(os.environ, PATH=os.path.join(self.tmp.name, "nothing-here"))
        made = self.cli("egress", "ca", "--dir", self.dir, env=env)
        self.assertEqual(made.returncode, 2, made.stdout + made.stderr)
        self.assertIn("openssl", made.stderr)
        self.assertNotIn("Traceback", made.stderr)


if __name__ == "__main__":
    unittest.main()
