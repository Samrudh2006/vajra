#!/usr/bin/env python3
"""Drive the deployed egress page and check the product's own claim on it.

The claim is on the page: paste a URL, click once, and get the firewall's decision - allow or
block, with the rule that decided it, computed in the tab by this repository's own
`vajra/egress.py`. Every guard around that page is static: it fetches the module, it carries no
copy of the rules, its copyable command survives a shell, the landing page links to it. A button
wired to nothing passes all of them, which is why this exists.

This opens the deployed page in a real browser, types into its own field, clicks its own button,
and reads what it says - twice, with two inputs that must not produce the same answer.

    python3 scripts/verify_live_egress.py
    python3 scripts/verify_live_egress.py --url https://... --shot /downloads/egress.png

Not a guard: it needs the network and a browser, so it cannot run inside check_all. It reports
"unverified" rather than failing when the page cannot be reached, the way verify_live_console.py
and check_live.py treat Pages.
"""

from __future__ import annotations

import argparse
import base64
import json
import atexit
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_URL = "https://samrudh2006.github.io/vajra/egress.html"
CHROME = "google-chrome"

BLOCK_URL = "https://acme.example/api?k=AKIAIOSFODNN7EXAMPLE"
ALLOW_URL = "https://api.github.com/repos/Samrudh2006/vajra"


def _ws(url):
    import websocket  # noqa: PLC0415 - only needed when this runs
    return websocket.create_connection(url, timeout=30)


def drive(url, shot_path, browser=CHROME, port=9334, differential=False, size=None):
    profile = tempfile.mkdtemp(prefix="vajra-egress-")
    # The directory this run made is removed when the process exits, on every path
    # including a raised exception: an unwatched browser profile per invocation is
    # what fills /tmp until nothing can mkdir (measured 2027-01-02).
    atexit.register(shutil.rmtree, profile, True)
    proc = subprocess.Popen([browser, "--headless=new", "--disable-gpu", "--no-sandbox",
                             "--remote-debugging-port=%d" % port,
                             "--user-data-dir=" + profile, "--window-size=1280,900",
                             "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        ws_url = None
        for _ in range(60):
            try:
                with urllib.request.urlopen("http://127.0.0.1:%d/json" % port, timeout=1) as r:
                    tabs = json.load(r)
                pages = [t for t in tabs if t.get("type") == "page"]
                if pages:
                    ws_url = pages[0]["webSocketDebuggerUrl"]
                    break
            except Exception:
                pass
            time.sleep(0.5)
        if not ws_url:
            print("unverified: the browser did not start, so the page was not driven")
            return 3

        ws = _ws(ws_url)
        counter = [0]

        def cmd(method, **params):
            counter[0] += 1
            ws.send(json.dumps({"id": counter[0], "method": method, "params": params}))
            while True:
                message = json.loads(ws.recv())
                if message.get("id") == counter[0]:
                    if "error" in message:
                        raise RuntimeError(message["error"])
                    return message.get("result", {})

        def js(expr):
            out = cmd("Runtime.evaluate", expression=expr, returnByValue=True,
                      awaitPromise=True)
            return out.get("result", {}).get("value")

        cmd("Page.enable")
        cmd("Runtime.enable")
        if size:
            width, height = [int(v) for v in size.split(",")]
            cmd("Emulation.setDeviceMetricsOverride", width=width, height=height,
                deviceScaleFactor=3, mobile=True)
        cmd("Page.navigate", url=url)
        for _ in range(120):
            if js("document.readyState") == "complete":
                break
            time.sleep(0.05)
        time.sleep(1.0)
        if not js("document.title"):
            print("unverified: the page did not load at %s" % url)
            return 3

        # the policy is fetched and dropped into the textarea after load; a run before it lands
        # would judge the request against "loading the example policy..."
        for _ in range(60):
            if "loading the example policy" not in (js("document.getElementById('policy').value") or ""):
                break
            time.sleep(0.25)
        policy_ready = "loading the example policy" not in (
            js("document.getElementById('policy').value") or "")

        def decide(target, method=None, body=None):
            js("""(() => {
              document.getElementById('url').value = %s;
              %s
              %s
              document.getElementById('go').click();
            })()""" % (json.dumps(target),
                      # the select keeps its last value: a case that names no method inherited
                      # the TRACE from the case before it and the page answered the method rule
                      # while the CLI answered GET. The field is reset, not left to the order.
                      "document.getElementById('method').value = %s;"
                      % json.dumps(method or "GET"),
                      "document.getElementById('body').value = %s;" % json.dumps(body or "")))
            verdict = ""
            for _ in range(80):
                time.sleep(0.25)
                verdict = (js("document.getElementById('verdict').innerText") or "").strip()
                if verdict and not verdict.startswith("-"):
                    if "working" not in (js("document.getElementById('status').innerText") or ""):
                        break
            return verdict

        # the policy the page shipped with, kept so the differential can hand the CLI exactly
        # the policy the page is deciding against - and so the page's own "repeat it in a
        # terminal" promise is what gets tested
        default_policy = js("document.getElementById('policy').value") or ""

        blocked = decide(BLOCK_URL)
        allowed = decide(ALLOW_URL)

        # A visitor who edits the policy is the likeliest person to misspell a field, and the
        # page's own answer to that used to be a green verdict: an unknown field was ignored,
        # the allowlist was empty, and every host passed. The drive checks the refusal.
        js("""document.getElementById('policy').value =
                 '{"allow_hosts": ["acme.example"], "block_unknown_hosts": true}';""")
        refused = decide("https://acme.example/x")
        js("""document.getElementById('policy').value =
                 JSON.stringify({allow: ['acme.example'], block_unknown_hosts: true,
                                 secrets: ['DEMO-SECRET-0000-1111-2222-3333']}, null, 1);""")
        recovered = decide("https://acme.example/x")

        # every method the decision function decides is on the page's own list: a visitor with a
        # DELETE cannot check it otherwise, and a body carrying a secret must still be scanned
        methods = js("""Array.from(document.getElementById('method').options).map(o => o.value)""")
        deleted = decide("https://acme.example/records/1", method="DELETE",
                         body='{"note": "DEMO-SECRET-0000-1111-2222-3333"}')
        traced = decide("https://acme.example/x", method="TRACE")

        # the field and the answer have to be readable together: the page's argument is that a
        # reader can check it at a glance, and a verdict a scroll away from its question is the
        # thing the page is arguing against
        both = js("""(() => {
          const a = document.getElementById('url').getBoundingClientRect();
          const b = document.getElementById('verdict').getBoundingClientRect();
          return {field_top: a.top, verdict_bottom: b.bottom, height: innerHeight};
        })()""") or {}

        parity = []
        if differential:
            js("document.getElementById('policy').value = %s;" % json.dumps(default_policy))
            time.sleep(0.3)
            with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False,
                                             encoding="utf-8") as fh:
                fh.write(default_policy)
                policy_path = fh.name
            cases = [
                ("https://acme.example/x", None, None),
                ("https://acme.example/api?k=AKIAIOSFODNN7EXAMPLE", None, None),
                ("https://user:pw@acme.example/x", None, None),
                ("HTTPS://ACME.example/x", None, None),
                ("https://acme.example/records/1", "DELETE",
                 '{"note": "DEMO-SECRET-0000-1111-2222-3333"}'),
                ("https://acme.example/x", "TRACE", None),
                ("https://[2001:db8::1]/x", None, None),
                ("https://xn--bcher-kva.example/x", None, None),
            ]
            for target, method, body in cases:
                shown = decide(target, method=method, body=body)
                command = [sys.executable, "-m", "vajra", "egress", "check",
                           "--policy", policy_path, "--url", target]
                if method:
                    command += ["--method", method]
                if body:
                    command += ["--body", body]
                result = subprocess.run(command, capture_output=True, text=True, cwd=ROOT)
                said = [line for line in (result.stdout + result.stderr).splitlines()
                        if line.startswith(("allow", "block"))]
                cli = said[-1] if said else "(the CLI said nothing)"
                page_decision = ("BLOCK" if "BLOCK" in shown
                                 else "ALLOW" if "ALLOW" in shown else "NOTHING")
                cli_decision = cli.split()[0].upper() if said else "NOTHING"
                parity.append((target, method, page_decision, cli_decision, shown, cli))
                print("  %-42s page %-7s cli %-7s %s"
                      % (target[:42] + ("" if not method else " " + method),
                         page_decision, cli_decision,
                         "" if page_decision == cli_decision else "<-- DISAGREE"))
                if page_decision != cli_decision:
                    print("      page said: %s" % shown.replace("\n", " ")[:160])
                    print("      cli said:  %s" % cli[:160])
            os.unlink(policy_path)

        if shot_path:
            js("document.getElementById('result').scrollIntoView({block:'center'})")
            time.sleep(0.4)
            png = cmd("Page.captureScreenshot", format="png")
            with open(shot_path, "wb") as fh:
                fh.write(base64.b64decode(png["data"]))

        print("page: %s" % js("document.title"))
        print("  the example policy loaded    -> %s" % ("yes" if policy_ready else "NO"))
        print("  a key in the URL             -> %s" % blocked.replace("\n", " ")[:110])
        print("  an allowlisted URL           -> %s" % allowed.replace("\n", " ")[:110])
        print("  a policy with a typo'd field -> %s" % refused.replace("\n", " ")[:110])
        print("  the same policy, corrected   -> %s" % recovered.replace("\n", " ")[:110])
        print("  methods on the page          -> %s" % ", ".join(methods or []))
        print("  DELETE with a secret in body -> %s" % deleted.replace("\n", " ")[:110])
        print("  a TRACE                      -> %s" % traced.replace("\n", " ")[:110])
        print("  field and verdict together   -> field top %s px, verdict bottom %s px, "
              "viewport %s px"
              % (round(both.get("field_top", -1)), round(both.get("verdict_bottom", -1)),
                 both.get("height", -1)))

        problems = []
        if not policy_ready:
            problems.append("the example policy never replaced the placeholder")
        if "BLOCK" not in blocked:
            problems.append("a URL carrying an AWS key did not come back BLOCK: %r" % blocked[:90])
        if "secret_url" not in blocked:
            problems.append("the block did not name the rule that decided it: %r" % blocked[:90])
        if "ALLOW" not in allowed:
            problems.append("an allowlisted URL did not come back ALLOW: %r" % allowed[:90])
        if "COULD NOT DECIDE" not in refused or "no field named" not in refused:
            problems.append("a policy with an unknown field was not refused with the field "
                            "named: %r" % refused[:120])
        if "ALLOW" not in recovered:
            problems.append("the corrected policy did not decide the same request: %r"
                            % recovered[:120])
        for method in ("PUT", "DELETE", "TRACE"):
            if method not in (methods or []):
                problems.append("the page cannot decide a %s, which the CLI decides" % method)
        if "BLOCK" not in traced or "method" not in traced:
            problems.append("a TRACE was not refused by the method rule: %r" % traced[:120])
        if "BLOCK" not in deleted or "secret_body" not in deleted:
            problems.append("a DELETE carrying a secret in its body was not blocked by the "
                            "body rule: %r" % deleted[:120])
        if blocked == allowed:
            problems.append("the verdict did not move with the input: %r against %r"
                            % (blocked[:40], allowed[:40]))
        if both and both.get("verdict_bottom", 0) > both.get("height", 10 ** 6):
            problems.append("the verdict sits below the fold from the field: verdict bottom "
                            "%s px in a %s px viewport"
                            % (round(both.get("verdict_bottom")), both.get("height")))
        for target, method, page_decision, cli_decision, shown, cli in parity:
            if page_decision != cli_decision:
                problems.append("the page and the CLI disagree on %s%s: page %r, CLI %r"
                                % (target, " " + method if method else "",
                                   shown[:90], cli[:90]))
        if problems:
            for problem in problems:
                print("FAIL " + problem, file=sys.stderr)
            return 1
        print("ok  the deployed page decides from the visitor's own input: two URLs, two "
              "policies and a DELETE with a secret in its body, five verdicts, the rule named, "
              "a typo refused with the field named, every method the CLI decides on the list, "
              "and the answer on screen with the field")
        return 0
    finally:
        proc.kill()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default=DEFAULT_URL)
    parser.add_argument("--shot", default=None, help="write a screenshot of the verdict here")
    parser.add_argument("--browser", default=CHROME)
    parser.add_argument("--size", default=None, metavar="W,H",
                        help="CSS viewport set through device metrics; --window-size is clamped")
    parser.add_argument("--differential", action="store_true",
                        help="decide the same eight requests with the page's own policy in "
                             "the CLI and compare - the page tells a visitor to do exactly "
                             "that in a terminal")
    args = parser.parse_args()
    try:
        import websocket  # noqa: F401,PLC0415
    except ImportError:
        print("unverified: websocket-client is not installed, so the page was not driven")
        return 3
    return drive(args.url, args.shot, browser=args.browser,
                 differential=args.differential, size=args.size)


if __name__ == "__main__":
    sys.exit(main())
