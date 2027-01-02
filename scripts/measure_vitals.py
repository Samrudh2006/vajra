#!/usr/bin/env python3
"""What a stranger's browser measures on the served page: LCP, CLS, long tasks, bytes.

Every performance claim in docs/SCORES.md so far is a navigate-to-complete figure or a byte
count. Neither is a Core Web Vital, and "the page feels fast" is the kind of sentence this
repository exists to avoid. This drives the served URL in a real browser with the observers
installed before the first byte arrives, and prints what the browser itself recorded:

    LCP   largest contentful paint, the moment the biggest thing above the fold is drawn
    CLS   cumulative layout shift, excluding shifts within 500 ms of a real click
    long  total long-task time, the main-thread work that blocks input
    bytes what crossed the wire, navigation plus every resource

    python3 scripts/measure_vitals.py                       # three runs against the served page
    python3 scripts/measure_vitals.py --url http://localhost:8000/ --runs 1
    python3 scripts/measure_vitals.py --size 390x844         # the phone measurement

Each run gets a cold browser profile, because the point is the first visit. One run is a
sample, not a number: the default is three and the report prints the median and the range, so
a reader can see how much of the figure is the machine.

Not a guard: it needs the network and a browser, so it cannot run inside check_all. It prints
"unverified" rather than failing when the page cannot be reached, the way check_live.py treats
Pages.
"""

from __future__ import annotations

import argparse
import json
import atexit
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.request

DEFAULT_URL = "https://samrudh2006.github.io/vajra/"
CHROME = "google-chrome"

# installed before the document exists, so the LCP observer sees the first paint
OBSERVERS = r"""
window.__vitals = { lcp: 0, lcpEl: '', cls: 0, shifts: 0, long: 0, longCount: 0 };
try {
  new PerformanceObserver(function (list) {
    var entries = list.getEntries(), last = entries[entries.length - 1];
    if (!last) return;
    window.__vitals.lcp = Math.round(last.startTime);
    var el = last.element;
    window.__vitals.lcpEl = el ? el.tagName.toLowerCase() + (
      el.className && typeof el.className === 'string'
        ? '.' + el.className.trim().split(/\s+/).slice(0, 2).join('.') : '') : '';
  }).observe({ type: 'largest-contentful-paint', buffered: true });
} catch (e) {}
try {
  new PerformanceObserver(function (list) {
    list.getEntries().forEach(function (entry) {
      if (entry.hadRecentInput) return;
      window.__vitals.cls += entry.value;
      window.__vitals.shifts += 1;
    });
  }).observe({ type: 'layout-shift', buffered: true });
} catch (e) {}
try {
  new PerformanceObserver(function (list) {
    list.getEntries().forEach(function (entry) {
      window.__vitals.long += entry.duration;
      window.__vitals.longCount += 1;
    });
  }).observe({ type: 'longtask', buffered: true });
} catch (e) {}
"""

READ = r"""
(function () {
  var v = window.__vitals || {};
  var nav = (performance.getEntriesByType('navigation') || [])[0] || {};
  var res = performance.getEntriesByType('resource') || [];
  var bytes = (nav.transferSize || 0);
  for (var i = 0; i < res.length; i++) bytes += (res[i].transferSize || 0);
  var fcp = 0;
  performance.getEntriesByType('paint').forEach(function (p) {
    if (p.name === 'first-contentful-paint') fcp = Math.round(p.startTime);
  });
  return JSON.stringify({
    lcp: v.lcp || 0, lcpEl: v.lcpEl || '', cls: Math.round((v.cls || 0) * 1000) / 1000,
    shifts: v.shifts || 0, long: Math.round(v.long || 0), longCount: v.longCount || 0,
    fcp: fcp, bytes: bytes, resources: res.length,
    w: innerWidth, h: innerHeight,
    complete: Math.round(nav.duration || 0)
  });
})()
"""


def _ws(url):
    import websocket  # noqa: PLC0415 - only needed when this runs
    return websocket.create_connection(url, timeout=30)


def one_run(url, size, settle, port):
    profile = tempfile.mkdtemp(prefix="vajra-vitals-")
    # The directory this run made is removed when the process exits, on every path
    # including a raised exception: an unwatched browser profile per invocation is
    # what fills /tmp until nothing can mkdir (measured 2027-01-02).
    atexit.register(shutil.rmtree, profile, True)
    width, height = size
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
        # --window-size is device pixels and Chrome clamps it, so a "390 px phone" measured that
        # way was 485 CSS px the first time this lane tried it. The viewport is set here instead,
        # and the first run of this script measured a phone at the desktop width before the fix.
        cmd("Emulation.setDeviceMetricsOverride", width=width, height=height,
            deviceScaleFactor=3 if width < 600 else 1, mobile=width < 600)
        cmd("Page.addScriptToEvaluateOnNewDocument", source=OBSERVERS)
        cmd("Page.navigate", url=url)
        deadline = time.time() + 30
        while time.time() < deadline:
            if js("document.readyState") == "complete":
                break
            time.sleep(0.05)
        else:
            return None, "the page did not finish loading in 30 s"
        time.sleep(settle)
        raw = js(READ)
        if not raw:
            return None, "the page returned no measurements"
        data = json.loads(raw)
        data["url"] = js("location.href")
        return data, None
    finally:
        proc.kill()


def _verdict_lcp(ms):
    if not ms:
        return "unmeasured"
    if ms <= 2500:
        return "good"
    return "needs work" if ms <= 4000 else "poor"


def _verdict_cls(value):
    if value <= 0.1:
        return "good"
    return "needs work" if value <= 0.25 else "poor"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", default=DEFAULT_URL)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--size", default="900x700", help="viewport as WxH")
    parser.add_argument("--settle", type=float, default=3.0,
                        help="seconds to keep observing after load, so late shifts are counted")
    args = parser.parse_args(argv)
    try:
        width, height = (int(part) for part in args.size.lower().split("x"))
    except ValueError:
        print("unverified: --size must be WxH, got %r" % args.size)
        return 3
    runs = []
    for index in range(args.runs):
        data, problem = one_run(args.url, (width, height), args.settle, 9400 + index)
        if problem:
            print("unverified: run %d did not measure anything (%s)" % (index + 1, problem))
            continue
        runs.append(data)
        print("run %d  viewport %dx%d  LCP %5d ms %-14s  CLS %.3f over %d shift(s)  long %4d ms "
              "in %d task(s)  FCP %5d ms  %7d bytes in %d request(s)  complete %5d ms"
              % (index + 1, data["w"], data["h"], data["lcp"],
                 "(%s)" % data["lcpEl"] if data["lcpEl"] else "",
                 data["cls"], data["shifts"], data["long"], data["longCount"], data["fcp"],
                 data["bytes"], data["resources"], data["complete"]))
    if not runs:
        print("unverified: no run produced a measurement, so nothing was concluded")
        return 3
    if len(runs) == 1:
        print("one run is a sample, not a number: %s %s" % (runs[0]["url"], args.size))
    lcp = [r["lcp"] for r in runs]
    cls = [r["cls"] for r in runs]
    long_ms = [r["long"] for r in runs]
    print("")
    print("LCP  median %d ms, range %d-%d ms  -> %s (Web Vitals: <=2500 good, <=4000 needs work)"
          % (statistics.median(lcp), min(lcp), max(lcp), _verdict_lcp(statistics.median(lcp))))
    print("CLS  median %.3f, range %.3f-%.3f  -> %s (<=0.1 good, <=0.25 needs work)"
          % (statistics.median(cls), min(cls), max(cls), _verdict_cls(statistics.median(cls))))
    print("long tasks  median %d ms across the runs, %d task(s) in the worst run"
          % (statistics.median(long_ms), max(r["longCount"] for r in runs)))
    print("bytes  %d, identical on every run: %s"
          % (runs[0]["bytes"], "yes" if len({r["bytes"] for r in runs}) == 1 else "no"))
    print("measured at %s, viewport %dx%d as the page reported it, %d run(s), cold profile each "
          "time" % (runs[0]["url"], runs[0]["w"], runs[0]["h"], len(runs)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
