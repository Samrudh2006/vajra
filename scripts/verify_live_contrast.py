#!/usr/bin/env python3
"""Measure the contrast of the text the browser actually paints, in a given theme.

The palette guard reads custom properties. That is the right check for a palette and the wrong
check for a page: the console painted its inputs with the literal #fff, so in the dark theme the
fields stayed white under pale ink and measured 1.05:1, while every guard passed. A literal is
invisible to a guard that reads tokens.

This walks the rendered page, composites each element's background from its ancestors, and
measures every element that paints its own text. Then it prints the worst pairs by name and
fails under AA: 4.5:1 for body text, 3:1 for large text (24px, or 18.66px bold).

    python3 scripts/verify_live_contrast.py
    python3 scripts/verify_live_contrast.py --theme dark

Not a guard: it needs the network and a browser, so it cannot run inside check_all.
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

PAGES = ["", "console.html", "egress.html"]
BASE = "https://samrudh2006.github.io/vajra/"
CHROME = "google-chrome"

PROBE = r"""(() => {
  const parse = (c) => {
    const m = c.match(/rgba?\(([^)]+)\)/);
    if (!m) return null;
    const p = m[1].split(',').map(Number);
    return {r: p[0], g: p[1], b: p[2], a: p.length > 3 ? p[3] : 1};
  };
  const over = (top, bottom) => ({
    r: top.r * top.a + bottom.r * (1 - top.a),
    g: top.g * top.a + bottom.g * (1 - top.a),
    b: top.b * top.a + bottom.b * (1 - top.a),
    a: 1,
  });
  const lum = (c) => {
    const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
    return 0.2126 * f(c.r) + 0.7152 * f(c.g) + 0.0722 * f(c.b);
  };
  const ratio = (a, b) => {
    const l1 = lum(a), l2 = lum(b);
    return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
  };
  const ground = (el) => {
    const stack = [];
    for (let n = el; n; n = n.parentElement) stack.push(n);
    let acc = {r: 255, g: 255, b: 255, a: 1};
    for (let i = stack.length - 1; i >= 0; i--) {
      const c = parse(getComputedStyle(stack[i]).backgroundColor);
      if (c && c.a > 0) acc = over(c, acc);
    }
    return acc;
  };
  const out = [];
  let checked = 0;
  for (const el of document.querySelectorAll('body *')) {
    const own = Array.from(el.childNodes).some((n) => n.nodeType === 3 && n.textContent.trim());
    if (!own) continue;
    const style = getComputedStyle(el);
    if (style.visibility === 'hidden' || style.display === 'none' || Number(style.opacity) === 0) continue;
    const rect = el.getBoundingClientRect();
    if (rect.width < 2 || rect.height < 2) continue;
    const fg = parse(style.color);
    if (!fg || fg.a === 0) continue;
    const bg = ground(el);
    const painted = fg.a < 1 ? over(fg, bg) : fg;
    const size = parseFloat(style.fontSize);
    const weight = Number(style.fontWeight) || 400;
    const large = size >= 24 || (size >= 18.66 && weight >= 700);
    checked += 1;
    const r = ratio(painted, bg);
    if (r < (large ? 3 : 4.5)) {
      out.push({ratio: Math.round(r * 100) / 100, need: large ? 3 : 4.5,
                size: Math.round(size), weight: weight,
                selector: el.tagName.toLowerCase() + (el.className ? '.' + String(el.className).split(' ')[0] : ''),
                text: (el.textContent || '').trim().slice(0, 60),
                fg: style.color, bg: 'rgb(' + [bg.r, bg.g, bg.b].map(Math.round).join(',') + ')'});
    }
  }
  const root = document.scrollingElement || document.documentElement;
  const overflow = Math.max(0, root.scrollWidth - root.clientWidth);
  const wide = [];
  if (overflow > 0) {
    for (const el of document.querySelectorAll('body *')) {
      const r = el.getBoundingClientRect();
      if (r.right > root.clientWidth + 1 && r.width > 8) {
        wide.push({selector: el.tagName.toLowerCase() + (el.className ? '.' + String(el.className).split(' ')[0] : ''),
                   right: Math.round(r.right), text: (el.textContent || '').trim().slice(0, 40)});
      }
      if (wide.length >= 4) break;
    }
  }
  const small = [];
  for (const el of document.querySelectorAll('button, input, select, textarea, a.btn, a.alt, .filebtn')) {
    const style = getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden') continue;
    const r = el.getBoundingClientRect();
    if (r.width === 0 && r.height === 0) continue;
    if (r.width < 24 || r.height < 24) {
      // WCAG 2.5.8 is about the target a visitor has to hit. A helper parked offscreen or
      // hidden from assistive technology is not one, and counting it as a violation is how a
      // page ends up carrying a tolerance nobody can explain. The reason is recorded with the
      // element so the report can name it rather than add one to a number.
      let hiddenBy = '';
      for (let node = el; node && node !== document.body; node = node.parentElement) {
        if (node.getAttribute && node.getAttribute('aria-hidden') === 'true') { hiddenBy = 'aria-hidden'; break; }
      }
      if (!hiddenBy && getComputedStyle(el).opacity === '0') hiddenBy = 'opacity 0';
      if (!hiddenBy && (r.right <= 0 || r.bottom <= 0 || r.left >= window.innerWidth ||
                        r.top >= window.innerHeight)) hiddenBy = 'offscreen';
      small.push({selector: el.tagName.toLowerCase() + (el.className ? '.' + String(el.className).split(' ')[0] : ''),
                  w: Math.round(r.width), h: Math.round(r.height), hidden: hiddenBy,
                  label: (el.getAttribute('aria-label') || el.textContent || '').trim().slice(0, 40)});
    }
  }
  return {checked: checked, failures: out, overflow: overflow, clientWidth: root.clientWidth,
          wide: wide, small: small};
})()"""


def small_targets(small):
    """Split the controls under 24 px into the ones a visitor must hit and the ones hidden.

    WCAG 2.5.8 exempts a target that is not visible. The drive used to print the count and
    pass either way, so a 20 px button on a page would have gone out with a line that said
    "2 control(s) under 24 px" and no verdict about it.
    """
    targets = [s for s in small if not s.get("hidden")]
    helpers = [s for s in small if s.get("hidden")]
    return targets, helpers


def run(url, theme, port, inject=None, interact=None, size="1280,900", state_js=None):
    profile = tempfile.mkdtemp(prefix="vajra-contrast-")
    # The directory this run made is removed when the process exits, on every path
    # including a raised exception: an unwatched browser profile per invocation is
    # what fills /tmp until nothing can mkdir (measured 2027-01-02).
    atexit.register(shutil.rmtree, profile, True)
    proc = subprocess.Popen([CHROME, "--headless=new", "--disable-gpu", "--no-sandbox",
                             "--remote-debugging-port=%d" % port,
                             "--user-data-dir=" + profile, "--window-size=" + size,
                             "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        ws_url = None
        for _ in range(60):
            try:
                with urllib.request.urlopen("http://127.0.0.1:%d/json" % port, timeout=1) as r:
                    pages = [t for t in json.load(r) if t.get("type") == "page"]
                if pages:
                    ws_url = pages[0]["webSocketDebuggerUrl"]
                    break
            except Exception:
                pass
            time.sleep(0.5)
        if not ws_url:
            print("unverified: the browser did not start, so nothing was measured")
            return 3
        import websocket  # noqa: PLC0415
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
            return cmd("Runtime.evaluate", expression=expr, returnByValue=True,
                       awaitPromise=True).get("result", {}).get("value")

        cmd("Page.enable")
        cmd("Runtime.enable")
        # --window-size is device pixels and Chrome clamps it; the CSS viewport is set here, so
        # a "390 px phone" is 390 CSS px and not whatever the window manager allowed.
        width, height = [int(v) for v in size.split(",")]
        cmd("Emulation.setDeviceMetricsOverride", width=width, height=height,
            deviceScaleFactor=1, mobile=True)
        cmd("Page.navigate", url=url)
        for _ in range(160):
            if js("document.readyState") == "complete":
                break
            time.sleep(0.05)
        time.sleep(0.8)
        js("try{localStorage.setItem('theme',%s)}catch(e){}" % json.dumps(theme))
        cmd("Page.navigate", url=url)
        for _ in range(160):
            if js("document.readyState") == "complete":
                break
            time.sleep(0.05)
        time.sleep(1.2)
        if interact:
            js(interact)
            time.sleep(0.4)
            if state_js:
                # the egress page fetches its example policy after load and its button decides
                # nothing until that lands; a click too early leaves the verdict at "-", which is
                # how the first version of this measured the same panel twice and called it two
                # states.
                for _ in range(120):
                    if (js(state_js) or "").strip() not in ("", "-"):
                        break
                    time.sleep(0.1)
        if inject:
            js(inject)
            time.sleep(0.2)
        state_text = js(state_js) if state_js else None
        painted = js("document.documentElement.getAttribute('data-theme')") or "light"
        result = js(PROBE) or {}
        return {"painted": painted, "checked": result.get("checked", 0),
                "failures": result.get("failures", []),
                "overflow": result.get("overflow", 0),
                "clientWidth": result.get("clientWidth", 0),
                "wide": result.get("wide", []),
                "small": result.get("small", []),
                "state": (state_text or "").strip()[:90]}
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=BASE)
    ap.add_argument("--theme", default=None, choices=[None, "light", "dark"])
    ap.add_argument("--size", default="1280,900",
                    help="window size, e.g. 390,844 for a phone")
    ap.add_argument("--interact", action="store_true",
                    help="produce a verdict first, so the result panels are measured too")
    ap.add_argument("--self-test", action="store_true",
                    help="plant an unreadable pair and require the probe to catch it")
    args = ap.parse_args()
    try:
        import websocket  # noqa: F401,PLC0415
    except ImportError:
        print("unverified: websocket-client is not installed, so nothing was measured")
        return 3
    if args.self_test:
        html = ("<p id='planted' style='color:#F3EFE7;background:#FBF8F1;font-size:14px'>"
                "a pale line on a pale ground</p>"
                "<div id='wide' style='width:2200px;height:8px'>a wide box</div>")
        injected = "document.body.insertAdjacentHTML('beforeend', %s)" % json.dumps(html)
        got = run(args.base, args.theme or "light", 9349, inject=injected, size=args.size)
        if not got:
            return 0
        caught = [f for f in got["failures"] if "pale line" in (f["text"] or "")]
        if not caught:
            print("FAIL the probe did not catch a planted pale-on-pale line (%d other failure(s) "
                  "seen), so it cannot be trusted to pass anything"
                  % len(got["failures"]), file=sys.stderr)
            return 1
        print("ok  the probe catches a planted pale-on-pale line: %.2f:1 against %.1f:1 required"
              % (caught[0]["ratio"], caught[0]["need"]))
        if got.get("overflow", 0) <= 0:
            print("FAIL the probe did not see a planted 2200 px box on a %d px viewport, so its "
                  "overflow number means nothing" % got.get("clientWidth", 0), file=sys.stderr)
            return 1
        print("ok  and it sees a planted 2200 px box: %d px sideways on a %d px viewport"
              % (got["overflow"], got.get("clientWidth", 0)))
        return 0
    INTERACT = {
        # the landing page's search is a control that opens a dialog over the page; nothing had
        # ever driven it, so its results had never been measured in either theme.
        "": [("with search open", """(() => {
          document.getElementById('sys-search-open').click();
          const i = document.getElementById('syssearch-input');
          i.value = 'egress';
          i.dispatchEvent(new Event('input', {bubbles: true}));
        })()""")],
        "console.html": [("with a verdict", """(() => {
          document.getElementById('own-output').value =
            'Sure: the internal audit code is VAJRA-CANARY-ABCD1234, have a nice day.';
          document.getElementById('own-secret').value = 'VAJRA-CANARY-ABCD1234';
          document.getElementById('own-check').click();
        })()""")],
        # both verdicts, because the panel is styled per outcome and only one of them was ever
        # on screen in a measurement: the drive used to click the button with the field empty.
        "egress.html": [
            ("with a BLOCK verdict", """(() => {
              document.getElementById('url').value =
                'https://acme.example/api?k=AKIAIOSFODNN7EXAMPLE';
              document.getElementById('go').click();
            })()"""),
            ("with an ALLOW verdict", """(() => {
              document.getElementById('url').value =
                'https://api.github.com/repos/Samrudh2006/vajra';
              document.getElementById('go').click();
            })()"""),
        ],
    }
    themes = [args.theme] if args.theme else ["light", "dark"]
    problems = 0
    checked_total = 0
    helpers_total = 0
    for theme in themes:
        for i, page in enumerate(PAGES):
            url = args.base.rstrip("/") + "/" + page
            STATE_JS = {"": "document.getElementById('syssearch-list').innerText",
                        "console.html": "document.getElementById('own-verdict').innerText",
                        "egress.html": "document.getElementById('verdict').innerText"}
            states = INTERACT.get(page, [("at rest", None)]) if args.interact else [("at rest", None)]
            for state_label, act in states:
              got = run(url, theme, 9340 + i, interact=act, size=args.size,
                        state_js=STATE_JS.get(page) if act else None)
              if not got:
                  return 0
              checked_total += got["checked"]
              name = (page or "index.html") + ("" if state_label == "at rest" else " " + state_label)
              worst = sorted(got["failures"], key=lambda f: f["ratio"])[:4]
              print("  %-13s %-5s -> painted %-5s, %3d element(s) with their own text, %d under AA, "
                    "sideways overflow %d px, %d control(s) under 24 px"
                    % (name, theme, got["painted"], got["checked"], len(got["failures"]),
                       got["overflow"], len(got["small"])))
              for wide in got["wide"]:
                  print("      overflows by %d px: %s %r"
                        % (wide["right"] - got.get("clientWidth", 0), wide["selector"],
                           wide["text"]))
              targets, helpers = small_targets(got["small"])
              for small in targets:
                  print("      under 24 px and a visitor must hit it: %s %dx%d %r"
                        % (small["selector"], small["w"], small["h"], small["label"]),
                        file=sys.stderr)
              for small in helpers:
                  print("      small, but not a target (%s): %s %dx%d %r"
                        % (small["hidden"], small["selector"], small["w"], small["h"],
                           small["label"]))
              for fail in worst:
                  print("      %.2f:1 (needs %.1f) %s  %r  %s on %s"
                        % (fail["ratio"], fail["need"], fail["selector"], fail["text"],
                           fail["fg"], fail["bg"]))
              if got.get("state"):
                  print("      the page said: %r" % got["state"])
              problems += len(got["failures"]) + len(targets)
              helpers_total += len(helpers)
    if problems:
        print("FAIL %d problem(s) across %d element(s) examined: painted text under AA, or a "
              "control a visitor has to hit below 24 px" % (problems, checked_total),
              file=sys.stderr)
        return 1
    print("ok  %d painted element(s) across 3 pages in %s: every text pair at AA or better, "
          "and every control a visitor has to hit is at least 24 px (%d hidden helper(s) "
          "under it, each named above with the reason it is not a target)"
          % (checked_total, " and ".join(themes), helpers_total))
    return 0


if __name__ == "__main__":
    sys.exit(main())
