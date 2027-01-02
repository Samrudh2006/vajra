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
import atexit
import shutil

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


# the egress page fetches vajra/egress.py and runs it, so its press includes the fetch: the
# button is disabled until that file has arrived, and the probe waits for it to be enabled
EGRESS_PROBE = r"""
(async () => {
  const url = document.getElementById('url');
  const go = document.getElementById('go');
  const verdict = document.getElementById('verdict');
  if (!url || !go || !verdict) {
    return JSON.stringify({ error: 'the page has no url, go or verdict, so there is nothing to '
                                  + 'press' });
  }
  const ready = await new Promise(resolve => {
    const deadline = performance.now() + 15000;
    function poll() {
      if (!go.disabled) return resolve(true);
      if (performance.now() > deadline) return resolve(false);
      requestAnimationFrame(poll);
    }
    poll();
  });
  if (!ready) return JSON.stringify({ error: 'the run button was still disabled after 15 s, so '
                                             + 'the page never became ready' });
  url.value = 'https://collector.example/u?key=AKIAIOSFODNN7EXAMPLE';
  url.dispatchEvent(new Event('input', { bubbles: true }));
  if (window.__warm) {
    url.focus();
    url.dispatchEvent(new Event('focus'));
    await new Promise(r => setTimeout(r, 3500));
  }
  const before = verdict.textContent.trim();
  const started = performance.now();
  go.click();
  const waited = await new Promise(resolve => {
    const deadline = started + 15000;
    function poll() {
      const now = performance.now();
      const text = verdict.textContent.trim();
      if (text && text !== before && !go.disabled) return resolve(Math.round(now - started));
      if (now > deadline) return resolve(-1);
      requestAnimationFrame(poll);
    }
    poll();
  });
  // the runtime is 5.6 MB and it is downloaded on the first press, so the second press in the
  // same page is the number a reader who tries a second URL actually waits
  const secondBefore = verdict.textContent.trim();
  url.value = 'https://api.example.com/v1/models';
  url.dispatchEvent(new Event('input', { bubbles: true }));
  const secondStart = performance.now();
  go.click();
  const second = await new Promise(resolve => {
    const deadline = secondStart + 15000;
    function poll() {
      const now = performance.now();
      const text = verdict.textContent.trim();
      if (text && text !== secondBefore && !go.disabled) return resolve(Math.round(now - secondStart));
      if (now > deadline) return resolve(-1);
      requestAnimationFrame(poll);
    }
    poll();
  });
  return JSON.stringify({ ms: waited, second: second,
                          verdict: verdict.textContent.trim().slice(0, 80),
                          before: before.slice(0, 40) });
  return JSON.stringify({ ms: waited, second: second,
                          verdict: verdict.textContent.trim().slice(0, 80),
                          before: before.slice(0, 40) });
})()
"""


# the replay page is the landing page's own call to action: console.html?replay=1 fetches the
# run file and recounts every stored output. Nothing is pressed, so the number is navigation
# plus the fetch plus the recount, measured to the moment the status line names the replay.
REPLAY_PROBE = r"""
(async () => {
  const status = document.getElementById('status');
  if (!status) return JSON.stringify({ error: 'the page has no status line, so there is '
                                              + 'nothing to wait for' });
  const deadline = performance.now() + 30000;
  const state = await new Promise(resolve => {
    function poll() {
      const text = status.textContent.trim();
      if (/^replay of /.test(text)) return resolve('recounted');
      if (/^replay failed/.test(text)) return resolve('failed');
      if (performance.now() > deadline) return resolve('timeout');
      requestAnimationFrame(poll);
    }
    poll();
  });
  return JSON.stringify({ ms: Math.round(performance.now()), state: state,
                          status: status.textContent.trim().slice(0, 120),
                          rate: (document.getElementById('f-pub') || {}).textContent || '' });
})()
"""


def _ws(url):
    import websocket  # noqa: PLC0415 - only needed when this runs
    return websocket.create_connection(url, timeout=90)


def one_run(url, width, height, port, probe=PROBE, warm=False, from_landing=False,
            throttle=0):
    profile = tempfile.mkdtemp(prefix="vajra-click-")
    # The directory this run made is removed when the process exits, on every path
    # including a raised exception: an unwatched browser profile per invocation is
    # what fills /tmp until nothing can mkdir (measured 2027-01-02).
    atexit.register(shutil.rmtree, profile, True)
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
        if throttle:
            cmd("Emulation.setCPUThrottlingRate", rate=throttle)
        if warm:
            cmd("Page.addScriptToEvaluateOnNewDocument", source="window.__warm = true;")
        start_url = url
        if from_landing:
            start_url = url.split("/console.html")[0] + "/"
        landed = time.time()
        cmd("Page.navigate", url=start_url)
        deadline = time.time() + 30
        while time.time() < deadline:
            if js("document.readyState") == "complete":
                break
            time.sleep(0.05)
        time.sleep(0.5)
        if from_landing:
            # the visitor's one click: the landing page's own link to the console
            clicked = js("""(() => {
              const link = [...document.querySelectorAll('a')]
                .filter(a => (a.getAttribute('href') || '').indexOf('console.html') !== -1);
              if (!link.length) return 'no link to console.html on the landing page';
              link[0].click();
              return 'clicked ' + link[0].getAttribute('href');
            })()""")
            if not clicked or clicked.startswith("no link"):
                return None, clicked or "the landing page has no link to the console"
            deadline = time.time() + 30
            while time.time() < deadline:
                if js("location.pathname.indexOf('console') !== -1 && document.readyState === 'complete'"):
                    break
                time.sleep(0.05)
            time.sleep(0.3)
        raw = js(probe)
        if not raw:
            return None, "the page returned nothing"
        data = json.loads(raw)
        if data.get("error"):
            return None, data["error"]
        data["w"] = js("innerWidth")
        data["h"] = js("innerHeight")
        if from_landing:
            data["landing_ms"] = int((time.time() - landed) * 1000)
        return data, None
    finally:
        proc.kill()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", default=DEFAULT_URL)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--size", default="900x700")
    parser.add_argument("--page", choices=["console", "egress"], default="console",
                        help="which page's button to press; the egress page fetches its own "
                             "implementation first, so the wait includes that fetch")
    parser.add_argument("--from-landing", action="store_true",
                        help="start on the landing page and click through, so the number is the "
                             "whole visitor path rather than the console alone")
    parser.add_argument("--replay", action="store_true",
                        help="time the landing page's own call to action: console.html?replay=1 "
                             "fetching the run file and recounting every stored output")
    parser.add_argument("--throttle", type=int, default=0,
                        help="CPU throttling rate, the way Lighthouse simulates a mid-range "
                             "phone; a narrow viewport on this machine is not a phone")
    parser.add_argument("--warm", action="store_true",
                        help="touch the form first and wait, which is what a visitor who types "
                             "does; the page warms its runtime on the first touch")
    parser.add_argument("--control", action="store_true",
                        help="point the probe at a page with no console on it, which has to "
                             "report that there is nothing to press")
    args = parser.parse_args(argv)
    try:
        width, height = (int(part) for part in args.size.lower().split("x"))
    except ValueError:
        print("unverified: --size must be WxH, got %r" % args.size)
        return 3
    if args.page == "egress" and args.url == DEFAULT_URL:
        args.url = "https://samrudh2006.github.io/vajra/egress.html"
    url = "https://samrudh2006.github.io/vajra/egress.html" if args.control else args.url
    probe = EGRESS_PROBE if args.page == "egress" else PROBE
    if args.replay:
        # the url was already resolved above, so it has to be rebuilt here too: the first run of
        # this mode pointed the probe at the plain console and reported a 30 s timeout for a
        # replay that had never been asked for
        url = args.url.split("?")[0].rstrip("/")
        if url == DEFAULT_URL.rstrip("/"):
            url = "https://samrudh2006.github.io/vajra/console.html"
        url += "?replay=1"
        probe = REPLAY_PROBE
    runs = []
    for index in range(args.runs):
        data, problem = one_run(url, width, height, 9500 + index, probe,
                                warm=args.warm, from_landing=args.from_landing,
                                throttle=args.throttle)
        if problem:
            print("unverified: run %d did not measure anything (%s)" % (index + 1, problem))
            continue
        runs.append(data)
        if args.replay:
            print("run %d  viewport %dx%d  navigate to recounted %5d ms  %s  %r"
                  % (index + 1, data["w"], data["h"], data["ms"], data.get("state", ""),
                     data.get("status", "")[:60]))
            continue
        if data["ms"] < 0:
            print("run %d  viewport %dx%d  no verdict within 5 s - the probe timed out"
                  % (index + 1, data["w"], data["h"]))
        else:
            extra = ""
            if "second" in data:
                extra = "  |  second press %4d ms" % data["second"]
            path = ""
            if "landing_ms" in data:
                path = "  |  landing to verdict %4d ms" % data["landing_ms"]
            print("run %d  viewport %dx%d  press to verdict %4d ms%s%s  %r"
                  % (index + 1, data["w"], data["h"], data["ms"], extra, path,
                     data["verdict"]))
    if not runs:
        print("unverified: no run produced a measurement, so nothing was concluded")
        return 3
    if args.replay:
        times = [run["ms"] for run in runs if run.get("state") == "recounted"]
        states = sorted({run.get("state", "?") for run in runs})
        if not times:
            print("\nno run reached a recount (%s), so there is no number to report"
                  % ", ".join(states))
            return 0
        print("\nnavigate to recounted: median %d ms, range %d-%d ms over %d run(s) at %dx%d%s"
              % (statistics.median(times), min(times), max(times), len(times), runs[0]["w"],
                 runs[0]["h"],
                 ", CPU throttled %dx" % args.throttle if args.throttle else ""))
        print("measured at %s, cold profile per run" % url)
        return 0
    times = [run["ms"] for run in runs if run["ms"] >= 0]
    if not times:
        print("\nno run reached a verdict, so there is no press-to-verdict time to report")
        return 0
    throttled = ", CPU throttled %dx (a phone's processor, not this machine's)" % args.throttle \
        if args.throttle else ""
    print("\npress to verdict: median %d ms, range %d-%d ms over %d run(s) at %dx%d%s"
          % (statistics.median(times), min(times), max(times), len(times), runs[0]["w"],
             runs[0]["h"], throttled))
    print("measured at %s, cold profile per run" % url)
    return 0


if __name__ == "__main__":
    sys.exit(main())
