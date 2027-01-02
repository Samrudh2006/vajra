#!/usr/bin/env python3
"""Two design facts, read from computed styles rather than from the stylesheet.

The roll-out's rule: "a transition is declared" is not evidence; "opacity went 0 to 1 at 120 ms on
element 3 and element 3 only" is. Four pages scored PRESENT on a reveal item while nothing moved
for a reader. So these two items are measured the same way:

  * micro - for each call to action, the computed background-color and transform before and after
    :hover is forced through CDP (CSS.forcePseudoState), so a rule that exists but computes to the
    same value is reported as no change;
  * accent - every painted chromatic colour on the page, converted to OKLCH, grouped by hue family
    (a 30-degree bucket on hue, with chroma above 0.03 counting as painted), so a second family
    cannot hide behind a variable name.

    python3 scripts/measure_design.py --url https://samrudh2006.github.io/vajra/
    python3 scripts/measure_design.py --url http://127.0.0.1:8000/ --size 390x844

Exit 0 both items within the standard (one chromatic family, every CTA changes on hover),
1 either item out of it, 3 nothing could be measured.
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

HOVER_PROBE = """(() => {
  const out = [];
  document.querySelectorAll('.btn').forEach((el, i) => {
    const cs = getComputedStyle(el);
    out.push({ index: i, tag: el.tagName.toLowerCase(),
               cls: (el.className || '').toString().slice(0, 40),
               bg: cs.backgroundColor, color: cs.color, transform: cs.transform,
               border: cs.borderTopColor });
  });
  return JSON.stringify(out);
})()"""

COLOUR_PROBE = """(() => {
  function toOklch(rgb) {
    const m = rgb.match(/[\\d.]+/g);
    if (!m) return null;
    const [r, g, b] = m.slice(0, 3).map(v => {
      const c = parseFloat(v) / 255;
      return c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
    });
    const l = 0.4122214708*r + 0.5363325363*g + 0.0514459929*b;
    const m2 = 0.2119034982*r + 0.6806995451*g + 0.1073969566*b;
    const s = 0.0883024619*r + 0.2817188376*g + 0.6299787005*b;
    const l_ = Math.cbrt(l), m_ = Math.cbrt(m2), s_ = Math.cbrt(s);
    const L = 0.2104542553*l_ + 0.7936177850*m_ - 0.0040720468*s_;
    const a = 1.9779984951*l_ - 2.4285922050*m_ + 0.4505937099*s_;
    const bb = 0.0259040371*l_ + 0.7827717662*m_ - 0.8086757660*s_;
    const C = Math.sqrt(a*a + bb*bb);
    let H = Math.atan2(bb, a) * 180 / Math.PI;
    if (H < 0) H += 360;
    return { L, C, H };
  }
  const seen = new Map();
  document.querySelectorAll('*').forEach(el => {
    const cs = getComputedStyle(el);
    [cs.color, cs.backgroundColor, cs.borderTopColor, cs.borderBottomColor,
     cs.outlineColor, cs.fill, cs.stroke].forEach(value => {
      if (!value || value === 'rgba(0, 0, 0, 0)' || value === 'none') return;
      const o = toOklch(value);
      if (!o || o.C < 0.03 || o.L > 0.97 || o.L < 0.06) return;
      const key = value;
      if (!seen.has(key)) seen.set(key, { value, C: o.C, H: o.H, L: o.L, count: 0 });
      seen.get(key).count++;
    });
  });
  return JSON.stringify([...seen.values()]);
})()"""




def _ws(url):
    import websocket  # noqa: PLC0415
    return websocket.create_connection(url, timeout=60)


def run(url: str, width: int, height: int, port: int):
    profile = tempfile.mkdtemp(prefix="vajra-design-")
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
                    return message.get("result", {})

        cmd("Page.enable")
        cmd("Runtime.enable")
        cmd("DOM.enable")
        cmd("CSS.enable")
        cmd("Page.navigate", url=url)
        time.sleep(3.0)
        plain = cmd("Runtime.evaluate", expression=HOVER_PROBE, returnByValue=True)
        before = json.loads(plain["result"]["value"])
        colours = json.loads(cmd("Runtime.evaluate", expression=COLOUR_PROBE,
                                 returnByValue=True)["result"]["value"])
        root = cmd("DOM.getDocument", depth=-1)
        nodes = cmd("DOM.querySelectorAll", nodeId=root["root"]["nodeId"], selector=".btn")
        hovered = []
        for node_id in nodes.get("nodeIds", []):
            cmd("CSS.forcePseudoState", nodeId=node_id, forcedPseudoClasses=["hover"])
        time.sleep(0.4)
        after = json.loads(cmd("Runtime.evaluate", expression=HOVER_PROBE,
                               returnByValue=True)["result"]["value"])
        ws.close()
        return {"before": before, "after": after, "colours": colours}, None
    finally:
        proc.terminate()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", default="https://samrudh2006.github.io/vajra/")
    parser.add_argument("--size", default="1440x900")
    parser.add_argument("--port", type=int, default=9333)
    args = parser.parse_args(argv)
    width, height = (int(v) for v in args.size.split("x"))
    data, err = run(args.url, width, height, args.port)
    if err:
        print("unverified: %s" % err, file=sys.stderr)
        return 3
    problems = []
    ctas = data["before"]
    if not ctas:
        print("unverified: no call to action was found on the page, so micro was not measured",
              file=sys.stderr)
        return 3
    for before, after in zip(ctas, data["after"]):
        changed = [name for name in ("bg", "color", "transform", "border")
                   if before[name] != after[name]]
        label = "%s.%s" % (before["tag"], before["cls"].split()[0] if before["cls"] else "")
        if changed:
            print("ok   %-22s changes on hover: %s" % (label, ", ".join(changed)))
        else:
            problems.append("%s computes the same background, colour, transform and border with "
                            ":hover forced, so a reader sees no response" % label)
    families = {}
    for entry in data["colours"]:
        bucket = int(entry["H"] // 30) * 30
        families.setdefault(bucket, []).append(entry)
    chromatic = {b: v for b, v in families.items() if len(v)}
    for bucket in sorted(chromatic):
        entries = sorted(chromatic[bucket], key=lambda e: -e["count"])
        total = sum(e["count"] for e in entries)
        print("     hue %3d-%3d deg: %3d paint(s)  %s" % (bucket, bucket + 30, total,
              ", ".join("%s x%d" % (e["value"], e["count"]) for e in entries[:3])))
    if len(chromatic) != 1:
        problems.append("%d chromatic hue families are painted where the standard allows one: %s"
                        % (len(chromatic), ", ".join("%ddeg" % b for b in sorted(chromatic))))
    else:
        print("ok   one chromatic family: %d paints in hue %d-%d deg"
              % (sum(e["count"] for e in list(chromatic.values())[0]),
                 list(chromatic)[0], list(chromatic)[0] + 30))
    for problem in problems:
        print("FAIL " + problem, file=sys.stderr)
    if problems:
        print("FAIL %d design problem(s) at %dx%d on %s" % (len(problems), width, height,
                                                            args.url), file=sys.stderr)
        return 1
    print("ok   micro and accent both within the standard at %dx%d on %s"
          % (width, height, args.url))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
