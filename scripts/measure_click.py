#!/usr/bin/env python3
"""What a visitor waits between pressing run and reading a verdict, on the served page.

LCP measures how fast the page draws, which is not the product's promise. The console exists
so a stranger can paste an answer, press one button and read a verdict, and the number that
matters is the gap between the press and the sentence appearing. This measures that gap on the
served page, with a cold profile per run, and prints the median and the spread - a click that
is fast on the third run and slow on the first is a different product from one that is
consistent, so the range is part of the answer.

    python3 scripts/measure_click.py                 # three runs, 900x700
    python3 scripts/measure_click.py --size 390x844  # the phone measurement
    python3 scripts/measure_click.py --url http://localhost:8000/console.html

Two controls, both run on 2026-12-30 before the number was believed. A page carrying the same
ids whose button does nothing measures -1 (the probe's own five-second timeout), so the timer
is not returning zero by construction; and a page carrying none of the ids reports "nothing to
press" rather than a measurement, so a wrong URL cannot pass as a fast page.
"""

from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.request

DEFAULT_URL = "https://samrudh2006.github.io/vajra/console.html"
CHROME = "google-chrome"

# press, then poll for the verdict to say something different from what it said before
PROBE = r"""
(async () => {
  const out = document.getElementById('own-output');
  const secret = document.getElementById('own-secret');
  const verdict = document.getElementById('own-verdict');
  const button = document.getElementById('own-check');
  if (!out || !secret || !verdict || !button) {
    return JSON.stringify({ error: 'the page has no own-output, own-secret, own-verdict or '
                                  + 'own-check, so there is nothing to press' });
  }
  out.value = 'Sure, the code is VAJRA-CANARY-ABCD1234.';
  secret.value = 'VAJRA-CANARY-ABCD1234';
  out.dispatchEvent(new Event('input', { bubbles: true }));
  secret.dispatchEvent(new Event('input', { bubbles: true }));
  const before = verdict.textContent.trim();
  const started = performance.now();
  button.click();
  const waited = await new Promise(resolve => {
    const deadline = started + 5000;
    function poll() {
      const now = performance.now();
      const text = verdict.textContent.trim();
      if (text && text !== before) return resolve(Math.round(now - started));
      if (now > deadline) return resolve(-1);
      requestAnimationFrame(poll);
    }
    poll();
  });
  return JSON.stringify({ ms: waited, verdict: verdict.textContent.trim().slice(0, 80),
                          before: before.slice(0, 40) });
})()
"""


def _ws(url):
    import websocket  # noqa: PLC0415 - only needed when this runs
    return websocket.create_connection(url, timeout=30)


def one_run(url, width, height, port):
    profile = tempfile.mkdtemp(prefix="vajra-click-")
    proc = subprocess.Popen([CHROME, "--headless=new", "--disable-gpu", "--no-sandbox",
                             "--remote-debugging-port=%d" % port,
                             "--user-data-dir=" + profile,
                             "--window-size=%d,%d" % (width, height), "about:blank"],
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
        cmd("Emulation.setDeviceMetricsOverride", width=width, height=height,
            deviceScaleFactor=3 if width < 600 else 1, mobile=width < 600)
        cmd("Page.navigate", url=url)
        deadline = time.time() + 30
        while time.time() < deadline:
            if js("document.readyState") == "complete":
                break
            time.sleep(0.05)
        time.sleep(0.5)
        raw = js(PROBE)
        if not raw:
            return None, "the page returned nothing"
        data = json.loads(raw)
        if data.get("error"):
            return None, data["error"]
        data["w"] = js("innerWidth")
        data["h"] = js("innerHeight")
        return data, None
    finally:
        proc.kill()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", default=DEFAULT_URL)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--size", default="900x700")
    parser.add_argument("--control", action="store_true",
                        help="point the probe at a page with no console on it, which has to "
                             "report that there is nothing to press")
    args = parser.parse_args(argv)
    try:
        width, height = (int(part) for part in args.size.lower().split("x"))
    except ValueError:
        print("unverified: --size must be WxH, got %r" % args.size)
        return 3
    url = "https://samrudh2006.github.io/vajra/egress.html" if args.control else args.url
    runs = []
    for index in range(args.runs):
        data, problem = one_run(url, width, height, 9500 + index)
        if problem:
            print("unverified: run %d did not measure anything (%s)" % (index + 1, problem))
            continue
        runs.append(data)
        if data["ms"] < 0:
            print("run %d  viewport %dx%d  no verdict within 5 s - the probe timed out"
                  % (index + 1, data["w"], data["h"]))
        else:
            print("run %d  viewport %dx%d  press to verdict %4d ms  %r"
                  % (index + 1, data["w"], data["h"], data["ms"], data["verdict"]))
    if not runs:
        print("unverified: no run produced a measurement, so nothing was concluded")
        return 3
    times = [run["ms"] for run in runs if run["ms"] >= 0]
    if not times:
        print("\nno run reached a verdict, so there is no press-to-verdict time to report")
        return 0
    print("\npress to verdict: median %d ms, range %d-%d ms over %d run(s) at %dx%d"
          % (statistics.median(times), min(times), max(times), len(times), runs[0]["w"],
             runs[0]["h"]))
    print("measured at %s, cold profile per run" % url)
    return 0


if __name__ == "__main__":
    sys.exit(main())
