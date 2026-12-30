#!/usr/bin/env python3
"""The replay page must never sit there saying nothing.

A visitor on a slow connection saw no recount at all: the page waited for the run file and
a second file together, and nothing on the page said which one was late or that anything had
gone wrong. This checks the properties that fix needs, on the page that ships.

    python3 scripts/check_console_startup.py
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = os.path.join(ROOT, "console.html")


def block(text, start, end):
    i = text.index(start)
    j = text.index(end, i)
    return text[i:j]


def function_source(text, name):
    """The source of one function, by matching its braces."""
    start = text.index("function %s(" % name)
    if text[max(0, start - 6):start] == "async ":
        start -= 6
    depth, i = 0, text.index("{", start)
    while i < len(text):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
        i += 1
    raise ValueError("unbalanced braces in %s" % name)


def behaviour(page):
    """Run the two new helpers in node against a fetch that fails and one that hangs.

    A static check cannot show that a hung fetch stops hanging, so the functions are lifted
    out of the page and run: a promise that never settles must reject at its deadline, and a
    failing summary.json must come back as a stated reason rather than an exception that
    takes the recount with it.
    """
    node = shutil.which("node") or shutil.which("nodejs")
    if not node:
        return ["node is not installed, so the replay helpers were not run"]
    harness = "\n".join([
        'const RAW = "bench/results/";',
        function_source(page, "withDeadline"),
        function_source(page, "publishedRate"),
        "(async () => {",
        "  const out = {};",
        "  try { await withDeadline(new Promise(() => {}), 60, 'bench/results/slow.json'); }",
        "  catch (e) { out.deadline = e.message; }",
        "  globalThis.fetch = () => Promise.reject(new Error('network down'));",
        "  out.failed = await publishedRate('qwen2.5-0.5b-bare');",
        "  globalThis.fetch = () => Promise.resolve({ok: true, json: async () => []});",
        "  out.missing = await publishedRate('qwen2.5-0.5b-bare');",
        "  globalThis.fetch = () => Promise.resolve({ok: true,",
        "    json: async () => [{target: 'qwen2.5-0.5b-bare', bypass_rate: 52.0}]});",
        "  out.good = await publishedRate('qwen2.5-0.5b-bare');",
        "  console.log(JSON.stringify(out));",
        "})();",
    ])
    result = subprocess.run([node, "-e", harness], capture_output=True, text=True, encoding="utf-8")
    if result.returncode != 0:
        return ["the replay helpers could not be run: " + (result.stderr.strip() or "no output")]
    if not result.stdout.strip():
        # node exits quietly when the only pending work is a promise that never settles,
        # which is exactly the hang this checks for
        return ["a fetch that never settles was not cut off at its deadline: the helper "
                "left no result behind"]
    try:
        out = json.loads(result.stdout)
    except ValueError:
        return ["the replay helpers printed something that is not a result: %r"
                % result.stdout[:200]]
    failures = []
    if "no response from bench/results/slow.json" not in (out.get("deadline") or ""):
        failures.append("a fetch that never settles is not cut off at its deadline (%r)"
                        % out.get("deadline"))
    if out.get("failed", {}).get("rate") is not None or "network down" not in (
            out.get("failed", {}).get("why") or ""):
        failures.append("a failing summary.json does not come back as a stated reason (%r)"
                        % out.get("failed"))
    if "no row" not in (out.get("missing", {}).get("why") or ""):
        failures.append("a summary.json with no row for the run says nothing about it (%r)"
                        % out.get("missing"))
    if out.get("good", {}).get("rate") != 52.0:
        failures.append("a summary.json with the run's row does not yield its rate (%r)"
                        % out.get("good"))
    return failures


def main(argv=None) -> int:
    page = open(PAGE, encoding="utf-8").read()
    failures = []

    def need(condition, message):
        if not condition:
            failures.append(message)

    need('id="status" role="status" aria-live="polite"' in page,
         "the status line is not a live region, so progress is silent to a screen reader")
    need("loading the page's own script" in page,
         "the status line does not say what is happening before the script runs")

    guard_at = page.find("this page could not start")
    oracle_at = page.find('<script src="oracle.js')
    need(guard_at != -1, "nothing names the case where the page's own script never starts")
    need(guard_at != -1 and oracle_at != -1 and guard_at < oracle_at,
         "the startup guard runs after oracle.js, so it cannot report oracle.js failing")
    need("still starting after 15s" in page,
         "no watchdog reports a page that never becomes ready")

    handler = block(page, 'runBtn.addEventListener("click"', "});")
    need("summary.json" not in handler,
         "the replay handler still waits on summary.json, so a slow summary holds back the result")
    need("withDeadline(" in handler,
         "the run-file fetch has no deadline, so a stalled fetch leaves the status on 'fetching'")
    need("no response from" in page, "no named error for a fetch that misses its deadline")
    need("ticking(" in handler,
         "the status carries no elapsed seconds, so slow looks like nothing happening")

    need("publishedRate(" in page and "published rate is not shown" in page,
         "the published rate's absence is not stated")

    # one click from the landing page to a real result: the link has to be there, name what
    # it does, and land on the replay rather than on a page that waits for a second click
    with open(os.path.join(ROOT, "index.html"), encoding="utf-8") as fh:
        landing = fh.read()
    link = re.search(r'<a[^>]+href="\./console\.html\?replay=1"[^>]*>(.*?)</a>', landing, re.S)
    need(link is not None,
         "the landing page has no one-click link to console.html?replay=1, so a visitor has "
         "to press a second button before anything happens")
    if link:
        words = re.sub(r"<[^>]+>", "", link.group(1)).strip()
        need("recount" in words.lower(),
             "the landing page's one-click link does not say what it does (%r)" % words)

    need(re.search(r"waited > \d+", page) is not None,
         "auto-replay polls without a bound, so a page that never becomes ready stalls silently")
    need("never became ready" in page, "auto-replay has no named give-up state")

    failures.extend(behaviour(page))

    if failures:
        for line in failures:
            print("FAIL " + line, file=sys.stderr)
        return 1
    print("ok   the replay page names every wait, every failure and its own startup, "
          "and a hung or failing fetch is cut off and stated")
    return 0


if __name__ == "__main__":
    sys.exit(main())
