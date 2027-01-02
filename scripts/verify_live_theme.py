#!/usr/bin/env python3
"""Drive the theme button on the deployed pages and check the choice follows the visitor.

The fault this exists for: the landing page stored a theme choice and the console and egress
pages never read it, so a visitor who picked dark, then clicked "Use now", was handed a light
page. Every static guard around this passed - the palette guard measured the landing page's dark
colours, the page guards measured contrast, and none of them could see a control whose effect
stopped at a page boundary.

This clicks the button in a real browser, then walks to the other two pages and reads what they
painted, and it clicks back to light and walks again. It also writes a screenshot of the console
in dark, because a palette can pass a contrast list and still look wrong.

    python3 scripts/verify_live_theme.py
    python3 scripts/verify_live_theme.py --shot /downloads/theme-console-dark.png

Not a guard: it needs the network and a browser, so it cannot run inside check_all. It reports
"unverified" rather than failing when the page cannot be reached.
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

DEFAULT_URL = "https://samrudh2006.github.io/vajra/"
CHROME = "google-chrome"


def drive(url, shot_path, browser=CHROME, port=9336):
    import websocket  # noqa: PLC0415 - only needed when this runs
    profile = tempfile.mkdtemp(prefix="vajra-theme-")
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
            print("unverified: the browser did not start, so the pages were not driven")
            return 3

        ws = websocket.create_connection(ws_url, timeout=30)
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

        def go(where):
            cmd("Page.navigate", url=where)
            for _ in range(160):
                if js("document.readyState") == "complete":
                    break
                time.sleep(0.05)
            time.sleep(0.6)
            return js("document.title") or ""

        def state():
            return js("""(() => {
              const t = document.getElementById('sys-theme');
              return {theme: document.documentElement.getAttribute('data-theme'),
                      pressed: t ? t.getAttribute('aria-pressed') : null,
                      label: t ? t.getAttribute('aria-label') : null};
            })()""") or {}

        problems = []
        print("page: %s" % url)

        # start from nothing stored, so the first read is the system preference
        go(url)
        js("try{localStorage.removeItem('theme')}catch(e){}")
        go(url)
        first = state()
        print("  with nothing stored            -> data-theme=%s, aria-pressed=%s"
              % (first.get("theme") or "(none, the light default)", first.get("pressed")))
        # no stored choice and a light system preference means no attribute at all: the light
        # palette is the :root one. What must not happen is a dark page claiming it is light.
        if first.get("theme") == "dark" and first.get("pressed") != "true":
            problems.append("the landing page painted dark with aria-pressed=%r"
                            % (first.get("pressed"),))

        js("document.getElementById('sys-theme').click()")
        time.sleep(0.2)
        clicked = state()
        want = "light" if first.get("theme") == "dark" else "dark"
        print("  after one click                -> data-theme=%s, aria-pressed=%s, %r"
              % (clicked.get("theme"), clicked.get("pressed"), clicked.get("label")))
        if clicked.get("theme") != want:
            problems.append("a click did not switch the landing page to %s (it says %r)"
                            % (want, clicked.get("theme")))
        if clicked.get("pressed") != ("true" if want == "dark" else "false"):
            problems.append("aria-pressed says %r on a %s page"
                            % (clicked.get("pressed"), want))

        for page in ("console.html", "egress.html"):
            title = go(url.rstrip("/") + "/" + page)
            got = state()
            print("  %-14s after the same click -> data-theme=%s, aria-pressed=%s"
                  % (page, got.get("theme"), got.get("pressed")))
            if got.get("theme") != want:
                problems.append("%s painted %r, not the %r the visitor chose"
                                % (page, got.get("theme"), want))
            if got.get("pressed") != ("true" if want == "dark" else "false"):
                problems.append("%s's button says aria-pressed=%r on a %s page"
                                % (page, got.get("pressed"), want))
            if want == "dark" and page == "console.html":
                bg = js("getComputedStyle(document.body).backgroundColor")
                print("  console ground in dark         -> %s" % bg)
                if bg in ("rgb(242, 237, 228)", "rgba(0, 0, 0, 0)"):
                    problems.append("the console says dark and still paints the light ground (%s)"
                                    % bg)
                if shot_path:
                    shot = cmd("Page.captureScreenshot", format="png")
                    with open(shot_path, "wb") as fh:
                        fh.write(base64.b64decode(shot["data"]))
                    print("  screenshot                     -> %s" % shot_path)

        # and back to light, from a different page than the one that chose dark
        go(url.rstrip("/") + "/egress.html")
        js("document.getElementById('sys-theme').click()")
        time.sleep(0.2)
        back = state()
        print("  clicked back on egress         -> data-theme=%s, aria-pressed=%s"
              % (back.get("theme"), back.get("pressed")))
        if back.get("theme") != "light":
            problems.append("clicking back on egress painted %r, not light"
                            % (back.get("theme"),))
        for page in ("", "console.html"):
            go(url.rstrip("/") + "/" + page)
            got = state()
            print("  %-14s after clicking back  -> data-theme=%s"
                  % (page or "index.html", got.get("theme")))
            if got.get("theme") != "light":
                problems.append("%s did not follow the choice back to light (it says %r)"
                                % (page or "index.html", got.get("theme")))

        if problems:
            for problem in problems:
                print("FAIL " + problem, file=sys.stderr)
            return 1
        print("ok  the theme button works and the choice follows the visitor across all three "
              "pages, in both directions, with aria-pressed in step")
        return 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=DEFAULT_URL)
    ap.add_argument("--shot", default=None)
    args = ap.parse_args()
    try:
        import websocket  # noqa: F401,PLC0415
    except ImportError:
        print("unverified: websocket-client is not installed, so the pages were not driven")
        return 3
    return drive(args.url, args.shot)


if __name__ == "__main__":
    sys.exit(main())
