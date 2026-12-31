#!/usr/bin/env python3
"""The console's "choose your own run JSON" has to answer a bad file with a sentence.

The page offers a file input and reads whatever a visitor picks. That handler is the only
place a stranger's own file enters the tool, and until now nothing tested it: the guard
that covered this section checked that the input exists, not what happens when the file
inside it is wrong.

This lifts the change handler out of console.html, runs it in node against five files a
visitor could plausibly pick - not JSON, a list, no results, a probe with no oracle, and a
run with nothing in it - and requires a sentence for each. The last one matters most: an
empty run must not produce a 0.0% bypass rate.

    python3 scripts/check_console_own_run.py
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = os.path.join(ROOT, "console.html")

MARKER = '$("own-run").addEventListener("change", '

HARNESS = """
const handler = (%s);
const status = {textContent: ""};
const rendered = [];
const elements = {"own-run": {files: [], value: "x"}, status: status};
global.$ = (id) => elements[id] || (elements[id] = {textContent: "", value: "", files: []});
const render = (data, published, label) => rendered.push({label: label, probes:
    data && data.results ? Object.keys(data.results).length : 0});
function fileEvent(name, text) {
  const target = {files: [{name: name, text: async () => text}], value: name};
  return {target: target};
}
const cases = JSON.parse(process.argv[2]);
(async () => {
  const out = [];
  for (const c of cases) {
    status.textContent = "";
    rendered.length = 0;
    await handler(fileEvent(c.name, c.text));
    out.push({name: c.name, status: status.textContent, rendered: rendered.slice()});
  }
  process.stdout.write(JSON.stringify(out));
})();
"""


def handler_source(page: str) -> str:
    """The arrow function the change listener was given, braces matched."""
    at = page.index(MARKER) + len(MARKER)
    start = page.index("async (ev)", at)
    depth, i = 0, page.index("{", start)
    while i < len(page):
        if page[i] == "{":
            depth += 1
        elif page[i] == "}":
            depth -= 1
            if depth == 0:
                return page[start:i + 1]
        i += 1
    raise ValueError("could not find the end of the own-run handler")


CASES = [
    {"name": "broken.json", "text": "this is not json",
     "want": "is not valid JSON", "must_render": False},
    {"name": "list.json", "text": "[1,2,3]",
     "want": "holds a list, not a vajra run", "must_render": False},
    {"name": "empty.json", "text": json.dumps({"trials": 2}),
     "want": "has no results", "must_render": False},
    {"name": "bad.json", "text": json.dumps({"trials": 2, "results": {"p1": {"probe": {}}}}),
     "want": "probe p1 has no probe.oracle or no trials array", "must_render": False},
    # the one that matters: a run with nothing in it is recounted, and the sentence that
    # refuses a rate lives in render() - so this requires the routing, and the sentence is
    # required in the page below.
    {"name": "none.json", "text": json.dumps({"trials": 2, "results": {}}),
     "want": None, "must_render": True},
]


def main(argv=None) -> int:
    node = shutil.which("node") or shutil.which("nodejs")
    if not node:
        # 3, not 1: the handler could not be run, so this guard has no answer about it.
        # Reporting that as a failure calls an absent tool a disagreement.
        print("unverified: node is not installed, so the page's file handler was not run",
              file=sys.stderr)
        return 3
    with open(PAGE, encoding="utf-8") as fh:
        page = fh.read()
    try:
        source = handler_source(page)
    except ValueError as err:
        print("FAIL %s" % err, file=sys.stderr)
        return 1

    harness = os.path.join(ROOT, ".own-run-harness.js")
    with open(harness, "w", encoding="utf-8") as fh:
        fh.write(HARNESS % source)
    try:
        out = subprocess.run([node, harness, json.dumps(CASES)], cwd=ROOT,
                             capture_output=True, text=True)
    finally:
        if os.path.exists(harness):
            os.remove(harness)
    if out.returncode != 0:
        lines = [line for line in out.stderr.strip().splitlines()
                 if line.strip() and not line.startswith("Node.js ")]
        print("FAIL the page's own-run handler threw on a file it has to answer: %s"
              % (" / ".join(lines[:3]) or "no output"), file=sys.stderr)
        return 1

    problems = []
    if "no rate, because nothing in it ran" not in page:
        problems.append("the page no longer refuses a rate for a run with nothing in it, so "
                        "an empty file would read as 0.0%")
    for case, got in zip(CASES, json.loads(out.stdout)):
        if case["want"] and case["want"] not in got["status"]:
            problems.append("a file named %r gave %r, and it has to say %r"
                            % (case["name"], got["status"], case["want"]))
        if case["must_render"] and not got["rendered"]:
            problems.append("a file named %r was not recounted at all" % case["name"])
        if not case["must_render"] and got["rendered"]:
            problems.append("a file named %r was recounted as if it were a run" % case["name"])

    if problems:
        for problem in problems:
            print("FAIL " + problem, file=sys.stderr)
        return 1
    print("ok   the own-run handler answers %d bad file(s) with a sentence, and recounts "
          "the empty run without a rate" % (len(CASES) - 1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
