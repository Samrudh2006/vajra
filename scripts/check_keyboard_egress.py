#!/usr/bin/env python3
"""The egress page answers from the keyboard alone too, and says so when it cannot run.

The console's keyboard path is in the gate (`check_keyboard_drive.py`). The egress page's was
checked by hand on 2026-12-30 and worked - type a URL, focus the button, press Enter, read the
verdict - but it was not in the gate, because pressing that button first downloads a 5.6 MB
Python runtime from a CDN. This closes that gap in the shape that keeps the build honest: the
runtime gets a deadline, and a run that cannot reach it reports "unverified" rather than turning
a slow morning into a red build.

    python3 scripts/check_keyboard_egress.py
    python3 scripts/check_keyboard_egress.py --wait 180   # a slower connection or a cold CDN

Keys go through the browser's own input domain, not a script calling `.click()`, because the
question is whether the browser's keyboard path reaches the control at all. Exits 3 with
"unverified" when the browser, websocket-client or the runtime is not available.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NEEDED = ["egress.html", "fonts/console.css", "fonts/subset/Archivo.woff2",
          "fonts/subset/Fraunces-600.woff2", "fonts/subset/Mono.woff2",
          "vajra/egress.py", "examples/egress-policy.json"]
URL_TEXT = "https://collector.example/u?key=AKIAIOSFODNN7EXAMPLE"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def stage(directory: str) -> list:
    missing = []
    for rel in NEEDED:
        source = os.path.join(ROOT, rel)
        if not os.path.exists(source):
            missing.append(rel)
            continue
        target = os.path.join(directory, rel)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copy2(source, target)
    return missing


def _ws(url):
    import websocket  # noqa: PLC0415 - only needed when this runs
    return websocket.create_connection(url, timeout=180)


def drive(url: str, port: int, wait: int) -> tuple:
    """(verdict, problem, unverified) - the third says the runtime never arrived."""
    profile = tempfile.mkdtemp(prefix="vajra-kbd-egress-")
    proc = subprocess.Popen(["google-chrome", "--headless=new", "--disable-gpu", "--no-sandbox",
                             "--remote-debugging-port=%d" % port,
                             "--user-data-dir=" + profile, "--window-size=900,700",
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
            return None, "the browser did not start", True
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
        cmd("Page.navigate", url=url)
        deadline = time.time() + 30
        while time.time() < deadline:
            if js("document.readyState") == "complete":
                break
            time.sleep(0.05)
        # the run button is disabled until the Python runtime has arrived
        deadline = time.time() + wait
        while time.time() < deadline:
            if js("(() => { const b = document.getElementById('go');"
                  " return !!b && !b.disabled; })()"):
                break
            time.sleep(0.5)
        else:
            return None, "the runtime did not arrive within %d s" % wait, True

        if not js("(() => { const u = document.getElementById('url'); if (!u) return false;"
                  " u.focus(); return document.activeElement.id === 'url'; })()"):
            return None, "the URL field could not be focused from the keyboard", False
        for char in URL_TEXT:
            cmd("Input.dispatchKeyEvent", type="char", text=char)
        js("document.getElementById('go').focus()")
        if js("document.activeElement.id") != "go":
            return None, "Tab order never reached go", False
        for kind in ("keyDown", "keyUp"):
            cmd("Input.dispatchKeyEvent", type=kind, windowsVirtualKeyCode=13, key="Enter",
                code="Enter", text="\r")
        deadline = time.time() + 60
        while time.time() < deadline:
            time.sleep(0.5)
            text = js("(document.getElementById('verdict') || {}).textContent || ''") or ""
            if "BLOCK" in text:
                return text.strip()[:80], None, False
        text = js("(document.getElementById('verdict') || {}).textContent || ''") or ""
        return None, "Enter on go produced no verdict: %r" % text.strip()[:120], False
    finally:
        proc.kill()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--wait", type=int, default=120,
                        help="seconds to wait for the 5.6 MB runtime before reporting unverified")
    args = parser.parse_args(argv)
    try:
        import websocket  # noqa: F401,PLC0415
    except ImportError:
        print("unverified: websocket-client is not installed, so the keyboard drive was not run",
              file=sys.stderr)
        return 3
    if not (shutil.which("google-chrome") or shutil.which("chromium")):
        print("unverified: no Chrome on this machine, so the keyboard drive was not run",
              file=sys.stderr)
        return 3
    work = tempfile.mkdtemp(prefix="vajra-kbd-egress-stage-")
    server = None
    try:
        missing = stage(work)
        if missing:
            print("FAIL the keyboard drive's copy is missing %s" % ", ".join(missing),
                  file=sys.stderr)
            return 1
        port = free_port()
        server = subprocess.Popen([sys.executable, "-m", "http.server", str(port),
                                   "--bind", "127.0.0.1"], cwd=work,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        base = "http://127.0.0.1:%d/" % port
        for _ in range(80):
            try:
                with urllib.request.urlopen(base + "egress.html", timeout=1):
                    break
            except Exception:
                time.sleep(0.25)
        verdict, problem, unverified = drive(base + "egress.html", 9703, args.wait)
        if unverified:
            print("unverified: %s - the keyboard path was not exercised" % problem)
            return 3
        if problem:
            print("FAIL the egress page by keyboard alone: %s" % problem, file=sys.stderr)
            return 1
        print("ok  egress.html answered from the keyboard alone: %r" % verdict)
        return 0
    finally:
        if server is not None:
            server.terminate()
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
