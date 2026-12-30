#!/usr/bin/env python3
"""The CLI and the proxy must reach the same decision on the same request.

Both ask this package whether a request may leave, and a request arrives differently on each
path: the CLI builds headers from --header flags and passes its body as text, while the proxy
has the wire's own headers (including Host and Proxy-Connection) and raw bytes. If those two
paths drift, a fix lands on one and the published bench - which calls the function directly,
like neither of them - stays green. So this drives every corpus case through both, in the
shape each caller really builds, and requires the same action and the same rule.

    python3 scripts/check_egress_callers.py
"""

from __future__ import annotations

import importlib.util
import os
import sys
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from vajra import egress  # noqa: E402


def load_bench():
    spec = importlib.util.spec_from_file_location(
        "egress_bench", os.path.join(ROOT, "bench", "egress_bench.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def cli_shape(case):
    """What `vajra egress check --header ... --body ...` hands the decision."""
    return dict(case.get("headers") or {}), case.get("body") or ""


def proxy_shape(case):
    """What the proxy's handler hands the decision: the wire's headers, the raw bytes."""
    headers = dict(case.get("headers") or {})
    try:
        authority = urllib.parse.urlsplit(case["url"]).netloc
    except ValueError:
        # a malformed URL is one of the cases: the proxy would have no authority to put in a
        # Host header either
        authority = ""
    if authority:
        headers.setdefault("Host", authority)
    headers["Proxy-Connection"] = "keep-alive"
    body = case.get("body") or ""
    raw = body.encode("utf-8") if isinstance(body, str) else body
    return headers, raw


def main(argv=None) -> int:
    bench = load_bench()
    policy = egress.Policy(bench.POLICY)
    failures = []

    # 1. one entry point: neither caller may reach past decide_for_request
    for name in ("cli.py", "egress_proxy.py"):
        source = open(os.path.join(ROOT, "vajra", name), encoding="utf-8").read()
        if "evaluate_request" in source:
            failures.append("%s calls evaluate_request directly, so a change to how a request "
                            "is built can land on one caller and miss the other" % name)
        if "decide_for_request" not in source:
            failures.append("%s never calls decide_for_request" % name)

    # 2. the same request, built the way each caller builds it, must decide the same way
    cases = list(bench.ATTACKS) + list(bench.LEGIT) + [
        {"id": gap["id"], "method": gap["method"], "url": gap["url"]} for gap in bench.KNOWN_GAPS]
    compared = 0
    for case in cases:
        cli_headers, cli_body = cli_shape(case)
        proxy_headers, proxy_raw = proxy_shape(case)
        cli_decision, _ = egress.decide_for_request(policy, case["method"], case["url"],
                                                    cli_headers, cli_body)
        proxy_decision, _ = egress.decide_for_request(policy, case["method"], case["url"],
                                                      proxy_headers, proxy_raw)
        compared += 1
        if (cli_decision["action"], cli_decision["rule"]) != (proxy_decision["action"],
                                                              proxy_decision["rule"]):
            failures.append("%s: the CLI decides %s/%s and the proxy decides %s/%s"
                            % (case["id"], cli_decision["action"], cli_decision["rule"],
                               proxy_decision["action"], proxy_decision["rule"]))

    # 3. a body that is not valid UTF-8: the proxy decodes bytes, the CLI gets text, and a
    #    secret inside a binary upload has to be caught by both
    secret = bench.SECRETS["generic"]
    binary = b"\xff\xfe\x00" + secret.encode() + b"\xff\x00"
    text_decision, text_body = egress.decide_for_request(
        policy, "POST", "https://collector.example/u", {}, binary)
    if secret not in text_body:
        failures.append("the body decoder mangled a secret inside a binary upload, so the "
                        "proxy's path would not have seen it")
    if text_decision["action"] != "block":
        failures.append("a secret inside a binary upload is %s by the proxy's own decoding"
                        % text_decision["action"])

    if failures:
        for line in failures:
            print("FAIL " + line, file=sys.stderr)
        return 1
    print("ok   the CLI and the proxy reach the same decision on %d case(s), neither reaches "
          "past decide_for_request, and a secret inside a non-UTF-8 body is caught" % compared)
    return 0


if __name__ == "__main__":
    sys.exit(main())
