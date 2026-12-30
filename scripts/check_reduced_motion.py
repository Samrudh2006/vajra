#!/usr/bin/env python3
"""A visitor who asks for reduced motion still gets the whole page.

The landing page reveals its sections on scroll: `.mo` starts at zero opacity and the observer
adds `.in` as each one arrives. Under `prefers-reduced-motion: reduce` the page must not do that
at all - not "animate faster", but not hide anything and not set up the animation scaffolding -
because a visitor who has asked the system to stop moving things should get a static page that
is entirely visible.

Checked on the served page on 2026-12-31: with reduce emulated, `mo-done` is on the html
element, no `.mo` or `.mo-w` element exists, and the heading is at full opacity. This is the
same check in the gate, on a local copy, so it cannot drift back.

    python3 scripts/check_reduced_motion.py

Exits 3 with "unverified" when the browser or websocket-client is not here.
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
NEEDED = ["index.html", "mech.js", "fonts/index.css", "fonts/subset/Archivo.woff2",
          "fonts/subset/Fraunces-600.woff2", "fonts/subset/Mono.woff2",
          "docs/img/replay.webp", "docs/img/replay-390.webp"]

REPORT = """(() => {
  const animated = [...document.querySelectorAll('.mo, .mo-w')];
  const hidden = animated.filter(e => {
    const s = getComputedStyle(e);
    return parseFloat(s.opacity) < 0.99 || s.visibility === 'hidden';
  });
  const sections = [...document.querySelectorAll('section')];
  const invisible = sections.filter(e => parseFloat(getComputedStyle(e).opacity) < 0.99);
  return JSON.stringify({
    reduce: matchMedia('(prefers-reduced-motion: reduce)').matches,
    done: document.documentElement.classList.contains('mo-done'),
    animated: animated.length,
    hidden: hidden.length,
    sections: sections.length,
    invisible: invisible.length,
    h1: (() => { const h = document.querySelector('h1');
                 return h ? parseFloat(getComputedStyle(h).opacity) : null; })()
  });
})()"""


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


def measure(url: str, port: int) -> tuple:
    profile = tempfile.mkdtemp(prefix="vajra-reduce-")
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

        cmd("Page.enable")
        cmd("Runtime.enable")
        cmd("Emulation.setEmulatedMedia",
            features=[{"name": "prefers-reduced-motion", "value": "reduce"}])
        cmd("Page.navigate", url=url)
        deadline = time.time() + 30
        while time.time() < deadline:
            if js("document.readyState") == "complete":
                break
            time.sleep(0.05)
        time.sleep(1.2)
        raw = js(REPORT)
        if not raw:
            return None, "the page returned nothing"
        return json.loads(raw), None
    finally:
        proc.kill()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.parse_args(argv)
    try:
        import websocket  # noqa: F401,PLC0415
    except ImportError:
        print("unverified: websocket-client is not installed, so the page was not driven",
              file=sys.stderr)
        return 3
    if not (shutil.which("google-chrome") or shutil.which("chromium")):
        print("unverified: no Chrome on this machine, so the page was not driven", file=sys.stderr)
        return 3
    work = tempfile.mkdtemp(prefix="vajra-reduce-stage-")
    server = None
    try:
        missing = stage(work)
        if missing:
            print("FAIL the copy is missing %s" % ", ".join(missing), file=sys.stderr)
            return 1
        port = free_port()
        server = subprocess.Popen([sys.executable, "-m", "http.server", str(port),
                                   "--bind", "127.0.0.1"], cwd=work,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        base = "http://127.0.0.1:%d/" % port
        for _ in range(80):
            try:
                with urllib.request.urlopen(base + "index.html", timeout=1):
                    break
            except Exception:
                time.sleep(0.25)
        data, problem = measure(base + "index.html", 9705)
        if problem:
            print("FAIL the reduced-motion run did not measure anything: %s" % problem,
                  file=sys.stderr)
            return 1
        if not data["reduce"]:
            print("unverified: the browser did not accept the reduced-motion emulation, so "
                  "nothing about this page was checked")
            return 3
        problems = []
        if not data["done"]:
            problems.append("html does not carry mo-done, so the page is relying on the observer "
                            "under reduced motion")
        if data["hidden"]:
            problems.append("%d of %d animated element(s) are still hidden under reduced motion"
                            % (data["hidden"], data["animated"]))
        if data["invisible"]:
            problems.append("%d of %d section(s) are still invisible under reduced motion"
                            % (data["invisible"], data["sections"]))
        if data["h1"] is not None and data["h1"] < 0.99:
            problems.append("the heading is at %.2f opacity under reduced motion" % data["h1"])
        if problems:
            for problem in problems:
                print("FAIL " + problem, file=sys.stderr)
            return 1
        print("ok  reduced motion: %d section(s), %d animated element(s) and the heading are all "
              "visible, and mo-done is on the html element" % (data["sections"], data["animated"]))
        return 0
    finally:
        if server is not None:
            server.terminate()
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
