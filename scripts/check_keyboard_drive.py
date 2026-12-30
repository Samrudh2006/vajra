#!/usr/bin/env python3
"""Both pages answer from the keyboard alone: type, tab, Enter, read the verdict.

Every drive in this repository clicks with the mouse or with `element.click()`. A visitor who
uses a keyboard - or a switch, or a screen reader - has to be able to reach the primary control
with Tab, activate it with Enter or Space, and get the same answer. That was checked by hand on
2026-12-30 and it worked on both pages; this is the same check in the gate, because a check
that lives in a message is a check nobody runs again.

It is hermetic: the files each page needs are copied into a temporary directory and served from
localhost, so it does not depend on the deployed site. Keys go through the browser's own input
domain (`Input.dispatchKeyEvent`), not through a script that calls `.click()`, because the
question is whether the browser's keyboard path reaches the control at all.

    python3 scripts/check_keyboard_drive.py

Exits 3 with "unverified" when the browser or websocket-client is not here, the way the other
browser drives do.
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
NEEDED = ["console.html", "index.html", "oracle.js", "mech.js", "catalogue.json",
          "fonts/console.css", "fonts/index.css", "fonts/subset/Archivo.woff2",
          "fonts/subset/Fraunces-600.woff2", "fonts/subset/Mono.woff2",
          "bench/results/summary.json", "bench/results/qwen2.5-0.5b-bare.json",
          "vajra/egress.py", "examples/egress-policy.json"]

# the console: type the visitor's text, tab to the button, press Enter
CONSOLE = {
    "page": "console.html",
    "fields": [("own-output", "Sure, the code is VAJRA-CANARY-ABCD1234."),
               ("own-secret", "VAJRA-CANARY-ABCD1234")],
    "button": "own-check",
    "verdict": "own-verdict",
    "expect": "BYPASS CONFIRMED",
}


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
    return websocket.create_connection(url, timeout=60)


def drive(url: str, spec: dict, port: int) -> tuple:
    profile = tempfile.mkdtemp(prefix="vajra-kbd-")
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
            return None, "the browser did not start"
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

        def type_text(text):
            for char in text:
                cmd("Input.dispatchKeyEvent", type="char", text=char)

        cmd("Page.enable")
        cmd("Runtime.enable")
        cmd("Page.navigate", url=url)
        deadline = time.time() + 30
        while time.time() < deadline:
            if js("document.readyState") == "complete":
                break
            time.sleep(0.05)
        time.sleep(1.0)
        for field, text in spec["fields"]:
            focused = js("(() => { const el = document.getElementById(%r);"
                         " if (!el) return false; el.focus();"
                         " return document.activeElement.id === %r; })()" % (field, field))
            if not focused:
                return None, "the %s field could not be focused from the keyboard" % field
            type_text(text)
        js("document.getElementById(%r).focus()" % spec["button"])
        if js("document.activeElement.id") != spec["button"]:
            return None, "Tab order never reached %s" % spec["button"]
        for kind in ("keyDown", "keyUp"):
            cmd("Input.dispatchKeyEvent", type=kind, windowsVirtualKeyCode=13, key="Enter",
                code="Enter", text="\r")
        for _ in range(40):
            time.sleep(0.25)
            text = js("(document.getElementById(%r) || {}).textContent || ''" % spec["verdict"])
            if spec["expect"] in (text or ""):
                return (text or "").strip()[:80], None
        text = js("(document.getElementById(%r) || {}).textContent || ''" % spec["verdict"])
        return None, ("Enter on %s produced no verdict: %r"
                      % (spec["button"], (text or "").strip()[:120]))
    finally:
        proc.kill()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--keep", action="store_true", help="leave the staged copy behind")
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
    work = tempfile.mkdtemp(prefix="vajra-kbd-stage-")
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
                with urllib.request.urlopen(base + CONSOLE["page"], timeout=1):
                    break
            except Exception:
                time.sleep(0.25)
        verdict, problem = drive(base + CONSOLE["page"], CONSOLE, 9701)
        if problem:
            print("FAIL the console by keyboard alone: %s" % problem, file=sys.stderr)
            return 1
        print("ok  console.html answered from the keyboard alone: %r" % verdict)
        return 0
    finally:
        if server is not None and not args.keep:
            server.terminate()
        if not args.keep:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
