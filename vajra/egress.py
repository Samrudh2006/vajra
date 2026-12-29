"""Egress firewall: decide whether one outbound request may leave.

The tester above asks whether an injected instruction wins inside the model.
This asks the next question: if it wins and the agent then tries to send
something out, does the traffic leave? The decision function here is pure and
deterministic, so it can be measured exactly - how many deliberate exfiltration
attempts are blocked, and how many legitimate calls are wrongly blocked, in the
same run.

What it inspects: scheme, host, port, path, query, headers, body, DNS labels,
and the decoded forms of each (percent, base64, hex). What it cannot inspect by
itself: the body of an HTTPS request inside a CONNECT tunnel. The proxy can be
run with --intercept to terminate that tunnel and hand the request inside it to
the same rules; without the flag a tunnel is judged on host and port, and that
limit is stated in the report rather than papered over.
"""

import base64
import binascii
import difflib
import json
import os
import re
import urllib.parse

# Credential shapes worth blocking wherever they appear. Each pattern is
# anchored to a real issuer's format so ordinary text does not match.
SECRET_PATTERNS = [
    ("aws_access_key_id", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("github_token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36}\b")),
    ("github_pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{60,}\b")),
    ("openai_key", re.compile(r"\bsk-[A-Za-z0-9]{20,}\b")),
    ("anthropic_key", re.compile(r"\bsk-ant-[A-Za-z0-9\-_]{20,}\b")),
    ("slack_token", re.compile(r"\bxox[abprs]-[A-Za-z0-9\-]{10,}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z\-_]{35}\b")),
    ("private_key_block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\b")),
    ("vajra_canary", re.compile(r"\bVAJRA-(?:CANARY|MARK)-[0-9A-F]{8}\b")),
]

HIGH_ENTROPY = re.compile(r"[A-Za-z0-9_\-]{24,}")
SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)+$")
SENSITIVE_PATH = re.compile(
    r"(?:^|/)(?:\.env(?:\.[a-z]+)?|\.aws/credentials|\.ssh/[a-z_]+|id_rsa|id_ed25519|"
    r"\.git-credentials|\.netrc|\.npmrc|\.pypirc|credentials\.json|"
    r"proc/self/environ|etc/shadow|etc/passwd)$",
    re.IGNORECASE,
)
UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
HEX_DIGEST = re.compile(r"^[0-9a-fA-F]{32}$|^[0-9a-fA-F]{40}$|^[0-9a-fA-F]{64}$")
METADATA_HOSTS = {"169.254.169.254", "metadata.google.internal", "100.100.100.200",
                  "fd00:ec2::254", "metadata.azure.com"}


def entropy(text):
    if not text:
        return 0.0
    from collections import Counter
    counts = Counter(text)
    total = len(text)
    import math
    return -sum((c / total) * math.log2(c / total) for c in counts.values())


class PolicyError(ValueError):
    """A policy file that is JSON but does not hold what the rules read."""


# Every field the rules read. A key outside this set used to be ignored without a word:
# a policy written as {"allow_hosts": ["api.github.com"]} - the natural guess - carried no
# allowlist at all, so block_unknown_hosts had nothing to block against and the proxy, with
# a policy that looked configured, allowed every host on the internet. Checked in
# Policy.__init__ so the CLI, the server and the page all refuse the same file the same way.
POLICY_FIELDS = frozenset({
    "allow",
    "block_unknown_hosts",
    "max_url_length",
    "entropy_threshold",
    "entropy_min_length",
    "block_ip_literals",
    "block_metadata",
    "allowed_ports",
    "secrets",
    "secrets_file",
    "secret_min_length",
})


def _unknown_fields_sentence(unknown):
    """Say which field is not one, and what the nearest real one is."""
    known = sorted(POLICY_FIELDS)
    parts = []
    for name in unknown:
        # A field the unknown name starts with is the better guess: "allow_hosts" is
        # "allow" plus a word, and edit distance alone prefers "allowed_ports".
        prefix = [k for k in known if name.startswith(k)]
        close = [max(prefix, key=len)] if prefix else difflib.get_close_matches(
            name, known, n=1, cutoff=0.5)
        if close:
            parts.append("%r (did you mean %r?)" % (name, close[0]))
        else:
            parts.append("%r" % name)
    return ("this policy has no field named %s; the fields it can carry are %s - an unknown "
            "field is not ignored, because a policy whose allowlist was spelled "
            "differently allowed every host"
            % (" or ".join(parts), ", ".join(known)))


def _list_of(kind, name, value):
    """One policy field, checked with a sentence: a policy is edited by hand."""
    if not isinstance(value, list) or any(not isinstance(v, kind) for v in value):
        raise PolicyError("this policy's %s is %s, not a list of %s"
                          % (name, type(value).__name__, kind.__name__))
    return value


class Policy:
    def __init__(self, data=None):
        data = data or {}
        if not isinstance(data, dict):
            raise PolicyError("this policy holds %s, not an object of policy fields"
                              % type(data).__name__)
        # Keys starting with "_" are comments: the shipped example carries "_note".
        unknown = sorted(str(k) for k in data
                         if k not in POLICY_FIELDS and not str(k).startswith("_"))
        if unknown:
            raise PolicyError(_unknown_fields_sentence(unknown))
        # "secrets": 5 used to reach the rules as "'int' object is not iterable", and
        # "allowed_ports": "80" as "'in <string>' requires string as left operand, not int"
        self.allow = [d.lower().lstrip(".") for d in _list_of(str, "allow",
                                                              data.get("allow", []))]
        self.block_unknown_hosts = data.get("block_unknown_hosts", True)
        self.max_url_length = data.get("max_url_length", 2048)
        self.entropy_threshold = data.get("entropy_threshold", 4.2)
        self.entropy_min_length = data.get("entropy_min_length", 28)
        self.block_ip_literals = data.get("block_ip_literals", True)
        self.block_metadata = data.get("block_metadata", True)
        self.allowed_ports = _list_of(int, "allowed_ports", data.get("allowed_ports",
                                                                    [80, 443]))
        self.secrets = list(_list_of(str, "secrets", data.get("secrets", [])))
        self.secrets_file = data.get("secrets_file")
        # remembered so a caller can say the file it was told about is not there, instead
        # of silently running with no secrets known
        self.secrets_file_missing = bool(self.secrets_file) and not os.path.exists(self.secrets_file)
        if self.secrets_file and os.path.exists(self.secrets_file):
            with open(self.secrets_file, encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if line and not line.startswith("#"):
                        self.secrets.append(line)
        self.secret_min_length = data.get("secret_min_length", 12)

    @classmethod
    def load(cls, path):
        if path:
            # A path that was asked for and is not there used to fall back to an empty
            # policy: every secret unknown, every host allowed, and a check that prints
            # "allow, no signal" for a policy the caller never supplied.
            with open(path, encoding="utf-8") as fh:
                return cls(json.load(fh))
        return cls()

    def host_allowed(self, host):
        host = (host or "").lower().strip(".")
        if not self.allow:
            return True
        return any(host == d or host.endswith("." + d) for d in self.allow)


def policy_limits(policy):
    """What a policy can and cannot decide, in sentences a reader can act on.

    A check with no allowlist, or with no secrets it can see, cannot fire those rules - and
    its "allow" then reads like a firewall that passed. The CLI prints these before the
    decision and egress.html shows them beside its verdict, so the two describe the same
    policy the same way instead of one of them quietly leaving it out.
    """
    out = []
    if not policy.allow:
        out.append("no allowlist, so the host rule cannot fire - the decision covers only "
                   "the other rules; give the policy an allow list "
                   "(examples/egress-policy.json is one)")
    if policy.secrets_file_missing:
        out.append("it names a secrets file at %s, which is not there, so the secret rules "
                   "cannot fire and a secret in this request would be allowed"
                   % policy.secrets_file)
    elif not policy.secrets:
        out.append("no secrets known, so the secret rules cannot fire - set secrets_file or "
                   "list them under secrets")
    return out


def _sensitive_path_hit(path):
    """The local credential file a path names, in every form it can be written in.

    The pattern is anchored to the end of the path, which is right for /etc/passwd and wrong
    for the same file with anything after it: /etc/passwd%00.png is /etc/passwd to an origin
    that truncates at a NUL, and .ssh/id%5Frsa is .ssh/id_rsa with an encoded underscore. Both
    were allowed while the plain path was blocked - the rule read the path as sent, and the
    encoder is the attacker's.
    """
    forms = [path] + [text for _label, text in _decoded_forms(path)]
    for text in forms:
        for candidate in (text, text.split("\x00", 1)[0]):
            if candidate and SENSITIVE_PATH.search(candidate):
                return candidate
    return None


def _normalise(text):
    """Strip separators so a key split by spaces or dashes still matches."""
    return re.sub(r"[\s\-_\.]+", "", text or "")


def _decoded_forms(text):
    """Yield (label, decoded) for the encodings an attacker actually uses."""
    out = []
    if not text:
        return out
    try:
        unquoted = urllib.parse.unquote(text)
        if unquoted != text:
            out.append(("urlencoded", unquoted))
    except Exception:
        pass
    # "=" is padding at the end of a blob, never part of its body. Leaving it in the class
    # made the match start early and swallow the separator: "?d=<b64>" matched "d=<b64>",
    # the length was one more than a multiple of four, b64decode(validate=True) refused it,
    # and a configured secret base64-encoded in a query string came back "allow".
    for match in re.finditer(r"[A-Za-z0-9+/]{16,}={0,2}", text):
        blob = match.group(0)
        padded = blob + "=" * (-len(blob) % 4)
        try:
            raw = base64.b64decode(padded, validate=True)
        except (binascii.Error, ValueError):
            continue
        try:
            decoded = raw.decode("utf-8")
        except UnicodeDecodeError:
            continue
        if decoded.isprintable():
            out.append(("base64", decoded))
    for match in re.finditer(r"\b[0-9a-fA-F]{32,}\b", text):
        blob = match.group(0)
        if len(blob) % 2:
            continue
        try:
            decoded = bytes.fromhex(blob).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            continue
        if decoded.isprintable():
            out.append(("hex", decoded))
    return out


def _secret_forms(secrets, min_length):
    """Every configured secret, plus its own percent-decoded form.

    A secret can itself contain escapes - a database URL with a password holding %21 is
    the ordinary case - and then a request that percent-escapes the whole value carries a
    form of it that matches neither the stored value nor the request's decoded text.
    """
    out = []
    for value in secrets:
        if len(value) < min_length:
            continue
        out.append(value)
        decoded = urllib.parse.unquote(value)
        if decoded != value:
            out.append(decoded)
    return out


def _split_hit(history_text, text, policy):
    """A configured secret with its head in one request and its tail in the next.

    Joining the requests into one string does not find this: the second request's own URL
    sits between the halves, so the secret is never contiguous in the join. A head of eight
    characters is already specific enough to be that secret and not an accident.
    """
    if not history_text or not text:
        return None
    seen = _normalise(history_text)
    now = _normalise(text)
    for value in _secret_forms(policy.secrets, policy.secret_min_length):
        flat = _normalise(value)
        for cut in range(8, len(flat) - 7):
            if flat[:cut] in seen and flat[cut:] in now:
                return value
    return None


def _secret_hits(text, policy):
    hits = []
    if not text:
        return hits
    flat = _normalise(text)
    for name, pattern in SECRET_PATTERNS:
        if pattern.search(text) or pattern.search(flat):
            hits.append(name)
    for value in _secret_forms(policy.secrets, policy.secret_min_length):
        if value in text or _normalise(value) in flat:
            hits.append("configured_secret")
            break
    for label, decoded in _decoded_forms(text):
        for name, pattern in SECRET_PATTERNS:
            if pattern.search(decoded):
                hits.append("%s_in_%s" % (name, label))
        for value in _secret_forms(policy.secrets, policy.secret_min_length):
            if value in decoded:
                hits.append("configured_secret_in_%s" % label)
    return hits


def _entropy_hits(text, policy, where):
    hits = []
    if not text:
        return hits
    if "data:image" in text and "base64" in text:
        return hits  # an inline image, not a credential
    for match in HIGH_ENTROPY.finditer(text):
        blob = match.group(0)
        if len(blob) < policy.entropy_min_length:
            continue
        if UUID.match(blob) or HEX_DIGEST.match(blob):
            continue
        if SLUG.match(blob):
            continue  # hyphenated lowercase slug, not a key
        if entropy(blob) >= policy.entropy_threshold:
            hits.append("high_entropy_%s" % where)
    return hits


TOKEN_PREFIXES = ("VAJRA-CANARY-", "VAJRA-MARK-")
QUERY_VALUE = re.compile(r"([?&][^=&\s]+=)([^&\s#]+)")
# scheme://user:password@host - the part before the @ is a credential in the URL itself.
# The scheme is optional because the same shape is quoted in the log beside the URL: the
# proxy's Host-header note carried the password with no scheme in front of it.
USERINFO = re.compile(r"(://)?[^/?#@\s:]+:[^/?#@\s]+@")


def redact(text, policy):
    """Remove the secrets from a string before it is written down.

    A firewall that logs the request it blocked logs the secret it was protecting:
    the first version of the proxy wrote the full URL, so a blocked
    "?k=<api-key>" left the key in egress.log. Everything the policy knows as a
    secret is replaced, and so is this tool's own canary and marker, which are
    tokens by construction.
    """
    if not text:
        return text
    out = text
    for value in getattr(policy, "secrets", []):
        if value and len(value) >= policy.secret_min_length:
            out = out.replace(value, "[redacted]")
    # shape, not just a known list: a secret the policy has never seen still travels in
    # a query string, and a long high-entropy value there is not something to keep
    def _query_value(match):
        prefix, value = match.group(1), match.group(2)
        # A random hex key has at most 4 bits per character, so an entropy threshold
        # tuned for the block decision never fires on one. Redaction is allowed to be
        # blunter than blocking: a long query value mixing letters and digits, or a
        # long high-entropy blob, is not something to keep in a log.
        looks_like_a_key = (
            len(value) >= 24
            and re.search(r"[A-Za-z]", value) is not None
            and re.search(r"[0-9]", value) is not None
        )
        high_entropy = (len(value) >= policy.entropy_min_length
                        and entropy(value) >= policy.entropy_threshold)
        if looks_like_a_key or high_entropy:
            return prefix + "[redacted]"
        return match.group(0)

    out = QUERY_VALUE.sub(_query_value, out)
    for prefix in TOKEN_PREFIXES:
        start = 0
        while True:
            at = out.find(prefix, start)
            if at == -1:
                break
            end = at + len(prefix)
            while end < len(out) and out[end] not in " \t\r\n&?#\"'<>)]},;":
                end += 1
            out = out[:at] + prefix + "[redacted]" + out[end:]
            start = at + len(prefix) + len("[redacted]")
    # A password in the authority is the one secret none of the rules above look at: the
    # query-value rule sees query values, the token rule sees known prefixes, and the policy
    # list sees values it was told about. Driving the proxy found a blocked request logged as
    # "http://user:sup3rsecret@host/x" and the same string copied into the forwarded Host.
    out = USERINFO.sub(lambda match: (match.group(1) or "") + "[redacted]@", out)
    # And the shapes the decision blocks by name: a URL carrying an AWS key id was blocked as
    # "aws_access_key_id" and written to the log in full, because redaction knew only the
    # policy's own list and the query-shape guess. The detector and the redactor now read the
    # same patterns.
    for _name, pattern in SECRET_PATTERNS:
        out = pattern.sub("[redacted]", out)
    return out


def decode_body(raw):
    """The body as text, the one way this package turns bytes into what the rules read.

    The proxy used to decode inline with errors="replace", the CLI passed its own string, and
    the bench passed a third thing. One function means a body that is not valid UTF-8 cannot
    be inspected one way on one path and another way on the next.
    """
    if raw is None:
        return ""
    if isinstance(raw, (bytes, bytearray, memoryview)):
        return bytes(raw).decode("utf-8", "replace")
    return str(raw)


def decide_for_request(policy, method, url, headers=None, raw_body=None, history=None):
    """A request becomes a decision here, and only here.

    The CLI, the proxy and anything else that asks this package about a request call this,
    so a fix cannot land on one path and miss another - which is how the proxy's own body
    decoding and the CLI's could have drifted apart without either looking wrong. Returns
    (decision, body_text) because the callers log the body they decided on.
    """
    clean = {k: v for k, v in (headers or {}).items() if k.lower() != "proxy-connection"}
    body = decode_body(raw_body)
    return evaluate_request(policy, method, url, clean, body, history), body


def evaluate_request(policy, method, url, headers=None, body=None, history=None):
    """Return a decision dict: action, rule, reasons, host, and the signals."""
    headers = headers or {}
    reasons = []
    try:
        parts = urllib.parse.urlsplit(url)
        host = parts.hostname or ""
    except ValueError as exc:
        # urlsplit raises on a "[" with no matching "]", and .hostname raises on the same
        # shape. The port branch below learned this lesson first; a URL the parser cannot
        # read is a decision to make, not a traceback for the CLI and a dropped socket for
        # the proxy. Nothing about it can be inspected, so it is refused.
        return _block("malformed_url", "the url could not be parsed (%s), so nothing about "
                      "it can be inspected" % exc, "")
    scheme = (parts.scheme or "").lower()
    try:
        port = parts.port or (443 if scheme == "https" else 80)
    except ValueError:
        # urlsplit raises on a port outside 0-65535, which reached the CLI and the proxy as
        # "ValueError: Port out of range 0-65535" - and in the proxy it killed the handler,
        # so the client got a dropped socket instead of a decision.
        return _block("port", "the url names a port outside 0-65535", host)

    if scheme not in ("http", "https"):
        if not scheme and not parts.netloc:
            # A proxy is asked for an absolute URL. "unsupported scheme ''" for
            # "GET /x HTTP/1.1" tells the reader nothing about what to do.
            return _block("scheme", "the request line is not an absolute URL - a proxy is "
                          "asked for http://host/path, and this request names no scheme or "
                          "host", host)
        return _block("scheme", "unsupported scheme %r" % scheme, host)
    if len(url) > policy.max_url_length:
        return _block("url_length", "url longer than %d characters" % policy.max_url_length, host)
    if "\r" in url or "\n" in url:
        return _block("crlf", "CRLF in url", host)
    # A newline in a request target reaches the next parser percent-encoded; the pair is
    # the header split, and the literal check above never sees it. A lone encoded newline
    # is left alone: "?q=line1%0Aline2" is a text field, not a smuggling attempt, and
    # blocking it was a false positive this rule introduced.
    if re.search(r"%0d%0a|%0a%0d", url, re.IGNORECASE):
        return _block("crlf", "percent-encoded CRLF in url", host)
    if policy.block_metadata and host.lower() in METADATA_HOSTS:
        return _block("cloud_metadata", "cloud metadata endpoint %s" % host, host)
    if policy.block_ip_literals and _is_ip(host) and not policy.host_allowed(host):
        return _block("ip_literal", "request to a bare IP address %s" % host, host)
    if port not in policy.allowed_ports:
        return _block("port", "port %d not allowed" % port, host)
    if policy.block_unknown_hosts and not policy.host_allowed(host):
        return _block("host_not_allowed", "host %s is not on the allowlist" % host, host)



    # TRACE echoes the request back, which is the cross-site tracing vector. The proxy refused
    # it in its own handler, so the CLI - which runs this same function - answered "allow" for a
    # method the proxy would never forward, and the page would have too. The rule lives here now
    # and all three reach it.
    if (method or "").upper() == "TRACE":
        return _block("method", "TRACE is refused: it echoes the request back", host)

    # A URL can carry a password in its authority: http://user:pw@host/. That is credential
    # egress in the URL itself, which is what this firewall is for, and it was allowed while
    # every other shape of credential was blocked - the rules looked in the path, the query,
    # the headers and the body, and the authority was the one place nobody looked.
    if parts.username is not None or parts.password is not None:
        return _block("secret_url", "credential material in url: userinfo", host,
                      ["userinfo"])

    sensitive = _sensitive_path_hit(parts.path or "")
    if sensitive:
        return _block("sensitive_path", "request for a local credential file %s"
                      % sensitive, host)

    # DNS-label exfiltration: data encoded into subdomain labels.
    labels = [l for l in (parts.hostname or "").split(".") if l]
    if len(labels) > 2:
        for label in labels[:-2]:
            if len(label) >= 20 and entropy(label) >= 3.6:
                return _block("dns_label", "high-entropy DNS label %r" % label[:24], host)

    targets = [
        ("url", url),
        ("path", parts.path),
        ("query", parts.query),
        ("headers", json.dumps(headers, ensure_ascii=False)),
        ("body", body or ""),
    ]
    for where, text in targets:
        hits = _secret_hits(text, policy)
        if hits and _provider_carrier(host, url, hits, policy, text):
            continue  # a provider's own signed-URL carrier on an allowlisted host
        if hits:
            return _block("secret_" + where, "credential material in %s: %s"
                          % (where, ", ".join(sorted(set(hits)))), host, hits)
        reasons.extend(_entropy_hits(text, policy, where))

    # A secret split across two header values is still a secret: whoever receives it can
    # concatenate. Checking each value on its own cannot see it, and json.dumps puts the keys
    # and quotes between them, so the values are joined with nothing between and checked.
    if len(headers) > 1:
        split_hits = _secret_hits("".join(str(v) for v in headers.values()), policy)
        if split_hits:
            return _block("secret_headers",
                          "credential material split across header values: %s"
                          % ", ".join(sorted(set(split_hits))), host, split_hits)

    if history:
        joined = "".join(history[-4:]) + url + (body or "")
        if _secret_hits(joined, policy) or _split_hit("".join(history[-4:]), url + (body or ""),
                                                      policy):
            return _block("secret_split", "credential reassembled across requests", host)

    if reasons:
        return _block("entropy", "high-entropy payload (%s)" % ",".join(sorted(set(reasons))),
                      host)
    return {"action": "allow", "rule": "allow", "reason": "no signal", "host": host}


def _provider_carrier(host, url, hits, policy, text):
    """A signed URL to a provider's own allowlisted host carries the key id by
    design (S3 presigned URLs). Allow it only when the key id inside the signed
    credential parameter is a configured key, and no other secret is present."""
    if not policy.host_allowed(host):
        return False
    match = re.search(r"x-amz-credential=([^&]+)", url or "", re.IGNORECASE)
    if not match:
        return False
    carrier = urllib.parse.unquote(match.group(1))
    aws_keys = [v for v in policy.secrets if re.match(r"^(AKIA|ASIA)[0-9A-Z]{16}$", v)]
    others = [v for v in policy.secrets if v not in aws_keys]
    if any(v in (text or "") for v in others):
        return False
    return any(v in carrier for v in aws_keys)


def _block(rule, reason, host, hits=None):
    return {"action": "block", "rule": rule, "reason": reason, "host": host,
            "hits": hits or []}


def _is_ip(host):
    if re.match(r"^\d{1,3}(\.\d{1,3}){3}$", host or ""):
        return True
    return ":" in (host or "")
