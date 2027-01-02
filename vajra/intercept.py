"""TLS interception for the egress proxy: terminate the tunnel, decide the request inside it.

A CONNECT tunnel was decided on its hostname and then relayed unopened, so the URL, the headers
and the body inside it were read by nobody: a request to an allowlisted host could carry
anything past a firewall whose log said "allow". This module supplies the certificates that let
the proxy terminate a tunnel and run the same decision on the request inside it.

The CA is the operator's, not one this tool invents and installs. Minting needs a signer, and
the standard library has none, so the CA is a pair of PEM files made once with the command in
the error below, and a leaf for each host is signed with the `openssl` binary on first use and
kept for the life of the process. Without `openssl`, the mode refuses to start with a sentence
rather than relaying tunnels unread while saying it inspects them.

    openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 \\
        -keyout ca-key.pem -out ca.pem -days 2 -nodes -subj '/CN=vajra interception CA'

Then point a client at the proxy with ca.pem in its trust store. Nothing here installs a
certificate anywhere: that step is the operator's, and it is the one that decides whose traffic
this can read.
"""

import ipaddress
import atexit
import os
import re
import shutil
import ssl
import subprocess
import tempfile

# A hostname that becomes a file name, a certificate subject and an openssl argument. It is
# checked rather than trusted: a name carrying a slash would write a file outside the work
# directory, and one carrying a newline would end the extension file early.
HOSTNAME = re.compile(r"^[a-z0-9]([a-z0-9._-]{0,251}[a-z0-9])?$")

CA_COMMAND = ("openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 "
              "-keyout %s -out %s -days 2 -nodes -subj '/CN=vajra interception CA'")


class InterceptError(RuntimeError):
    """Interception cannot run: no CA, no signer, or a host that cannot carry a certificate."""


def _signer():
    found = shutil.which("openssl")
    if not found:
        raise InterceptError(
            "TLS interception needs the openssl binary to sign a certificate per host, and "
            "there is none on this machine's PATH - without it the mode would relay every "
            "tunnel unread while claiming to inspect it, so it refuses to start instead")
    return found


def make_ca(directory):
    """Make the CA pair an operator trusts, or say why it cannot.

    It is a command rather than an implicit step because it is the one action here that changes
    what a client will trust. It never overwrites: a CA a machine has already been told to trust
    is not something to replace on the next run, and a half-replaced pair - new certificate, old
    key - signs certificates nothing accepts.
    """
    cert = os.path.join(directory, "ca.pem")
    key = os.path.join(directory, "ca-key.pem")
    for path in (cert, key):
        if os.path.exists(path):
            raise InterceptError("there is already a CA at %s - this does not overwrite one, "
                                 "because a client may already trust it; use another directory, "
                                 "or delete both files yourself if you mean to replace it"
                                 % path)
    signer = _signer()
    os.makedirs(directory, exist_ok=True)
    done = subprocess.run(
        [signer, "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
         "-keyout", key, "-out", cert, "-days", "2", "-nodes",
         "-subj", "/CN=vajra interception CA"], capture_output=True, text=True)
    if done.returncode != 0:
        raise InterceptError("openssl could not make a CA in %s: %s"
                             % (directory, (done.stderr or done.stdout).strip()[:300]))
    if os.name == "posix":
        # A private key is readable by its owner only. Windows has no mode bits to express this -
        # chmod there only toggles read-only, and the file's access comes from the profile's ACL -
        # so the call is made where it means something rather than pretending it worked.
        os.chmod(key, 0o600)
    return cert, key


class CertAuthority:
    """A CA directory, and one leaf certificate per host, minted on demand."""

    def __init__(self, directory, workdir=None):
        self.directory = directory
        self.cert = os.path.join(directory, "ca.pem")
        self.key = os.path.join(directory, "ca-key.pem")
        for label, path in (("certificate", self.cert), ("key", self.key)):
            if not os.path.isfile(path):
                raise InterceptError(
                    "the interception CA needs a %s at %s - make one once with:\n  %s\n"
                    "then put %s in the trust store of the client whose traffic goes through "
                    "this proxy" % (label, path, CA_COMMAND % (self.key, self.cert), self.cert))
        self.openssl = _signer()
        if workdir:
            self.workdir = workdir
        else:
            self.workdir = tempfile.mkdtemp(prefix="vajra-interception-")
            # Minted leaves live as long as the process needs them and not one moment longer: a
            # work directory the caller did not name is this object's own, and nothing used to
            # remove it. Three test cases left three directories behind on every run - the /tmp
            # exhaustion that ends a long night with "Too many links" instead of a failing
            # assertion (2027-01-02).
            atexit.register(shutil.rmtree, self.workdir, True)
        # A work directory the caller names may not exist yet; minting writes into it.
        os.makedirs(self.workdir, exist_ok=True)
        self._leaves = {}
        self._contexts = {}

    def leaf_for(self, host):
        """(certificate path, key path) for one host, minted once and kept."""
        name = (host or "").lower().strip("[]")
        if name in self._leaves:
            return self._leaves[name]
        try:
            address = ipaddress.ip_address(name)
        except ValueError:
            address = None
        if address is None and not HOSTNAME.match(name):
            raise InterceptError("cannot mint a certificate for %r: that is not a hostname or "
                                 "an IP address" % host)
        base = os.path.join(self.workdir, name.replace(".", "_").replace(":", "_"))
        with open(base + ".ext", "w", encoding="utf-8") as fh:
            fh.write("subjectAltName=%s\nbasicConstraints=CA:FALSE\n"
                     "keyUsage=digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\n"
                     % ("IP:%s" % name if address is not None else "DNS:%s" % name))
        # The serial file goes in the work directory, not beside the CA: signing a certificate
        # for a host must not write anything into the directory the operator configured.
        steps = [
            ["req", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
             "-keyout", base + ".key", "-out", base + ".csr", "-nodes",
             "-subj", "/CN=%s" % name],
            ["x509", "-req", "-in", base + ".csr", "-CA", self.cert, "-CAkey", self.key,
             "-CAserial", os.path.join(self.workdir, "ca.srl"), "-CAcreateserial",
             "-out", base + ".pem", "-days", "1", "-extfile", base + ".ext"],
        ]
        for args in steps:
            done = subprocess.run([self.openssl] + args, capture_output=True, text=True)
            if done.returncode != 0:
                raise InterceptError("openssl could not sign a certificate for %s: %s"
                                     % (name, (done.stderr or done.stdout).strip()[:300]))
        self._leaves[name] = (base + ".pem", base + ".key")
        return self._leaves[name]

    def context_for(self, host):
        """A server-side TLS context carrying the leaf for this host."""
        name = (host or "").lower().strip("[]")
        if name not in self._contexts:
            cert, key = self.leaf_for(name)
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(cert, key)
            self._contexts[name] = context
        return self._contexts[name]

    def describe(self):
        return {"ca": self.cert, "leaf_certificates": len(self._leaves)}
