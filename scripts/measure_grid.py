#!/usr/bin/env python3
"""The twelve-column grid, read from computed grid-template-columns at both widths.

Two traps make a track count lie, and both were found the hard way in a sibling lane:

  * a child with `grid-column: span 12` inside `grid-template-columns: minmax(0,1fr)` produces
    twelve RESOLVED tracks holding one column of content - it reads as a twelve-column grid to
    anything counting tracks and as a collapsed column to a reader. So the count at the phone width
    is taken with the spans still in force, which is the state a reader meets;
  * a twelve-track grid whose children all span twelve is a one-column layout wearing a grid. So at
    the desktop width the spans are read too, and a grid whose every child runs full width fails.

    python3 scripts/measure_grid.py --url https://samrudh2006.github.io/vajra/
    python3 scripts/measure_grid.py --url http://127.0.0.1:8000/ --desktop 1440x900 --phone 390x844

Exit 0 the grid meets the standard, 1 it does not, 3 no grid was found to measure.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import time
import urllib.request
import atexit
import shutil

CHROME = "google-chrome"
PROBE = """(() => {
  const out = [];
  document.querySelectorAll('section, main, .grid').forEach((el, i) => {
    const cs = getComputedStyle(el);
    if (!(cs.display || '').includes('grid')) return;
    const tracks = (cs.gridTemplateColumns || '').trim().split(/\\s+/).filter(Boolean).length;
    const spans = [...el.children].map(c => {
      const s = getComputedStyle(c);
      return s.gridColumnStart + '/' + s.gridColumnEnd;
    });
    out.push({ i, cls: (el.className || el.tagName).toString().slice(0, 24), tracks,
               children: el.children.length, spans: spans.slice(0, 8) });
  });
  return JSON.stringify(out);
})()"""


def measure(url: str, width: int, height: int, port: int):
    profile = tempfile.mkdtemp(prefix="vajra-grid-")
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
        import websocket  # noqa: PLC0415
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
        ws = websocket.create_connection(ws_url, timeout=60)
        counter = [0]

        def cmd(method, **params):
            counter[0] += 1
            ws.send(json.dumps({"id": counter[0], "method": method, "params": params}))
            while True:
                message = json.loads(ws.recv())
                if message.get("id") == counter[0]:
                    return message.get("result", {})

        cmd("Page.enable")
        cmd("Runtime.enable")
        cmd("Page.navigate", url=url)
        time.sleep(3.0)
        value = cmd("Runtime.evaluate", expression=PROBE, returnByValue=True)["result"]["value"]
        ws.close()
        return json.loads(value), None
    finally:
        proc.terminate()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", default="https://samrudh2006.github.io/vajra/")
    parser.add_argument("--desktop", default="1440x900")
    parser.add_argument("--phone", default="390x844")
    parser.add_argument("--port", type=int, default=9334)
    args = parser.parse_args(argv)
    problems = []
    results = {}
    for label, size in (("desktop", args.desktop), ("phone", args.phone)):
        width, height = (int(v) for v in size.split("x"))
        found, err = measure(args.url, width, height, args.port)
        if err:
            print("unverified: %s" % err, file=sys.stderr)
            return 3
        results[label] = found
        print("%-8s %s: %d grid container(s)" % (label, size, len(found)))
        for entry in found[:6]:
            print("     %-16s %2d track(s), %2d child(ren), spans %s"
                  % (entry["cls"], entry["tracks"], entry["children"], entry["spans"][:4]))
    desktop = results["desktop"]
    phone = results["phone"]
    if not desktop:
        print("unverified: no grid container was found at the desktop width, so nothing was "
              "measured", file=sys.stderr)
        return 3
    wide = [e for e in desktop if e["tracks"] == 12]
    if not wide:
        problems.append("no container resolves twelve tracks at %s: %s"
                        % (args.desktop, sorted({e["tracks"] for e in desktop})))
    # a grid whose every child runs full width is a one-column layout wearing a grid
    for entry in wide:
        if entry["children"] and all(s.startswith("1/") or s.endswith("/-1") for s in entry["spans"]):
            problems.append("the %s grid resolves twelve tracks and every child spans all of "
                            "them, so it is one column wearing a grid" % entry["cls"])
    for entry in phone:
        if entry["tracks"] != 1:
            problems.append("%s resolves %d track(s) at %s with the spans still in force, so the "
                            "collapse did not happen - a span on a one-track grid creates implicit "
                            "tracks and reads as a grid while a reader sees one column"
                            % (entry["cls"], entry["tracks"], args.phone))
    for problem in problems:
        print("FAIL " + problem, file=sys.stderr)
    if problems:
        print("FAIL %d grid problem(s) on %s" % (len(problems), args.url), file=sys.stderr)
        return 1
    print("ok  %d container(s) resolve twelve tracks at %s and one at %s, and the content names "
          "its spans rather than filling the whole grid" % (len(wide), args.desktop, args.phone))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
