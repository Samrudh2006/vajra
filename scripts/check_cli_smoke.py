#!/usr/bin/env python3
"""The commands CI runs against the installed package, run here against the source tree.

CI installs vajra and runs `vajra catalogue` and `vajra report`. The local runner never
installs anything, so those two steps used to be the only work CI did that nothing here did.
This runs the same commands through `python -m vajra`, which exercises the same argument
parsing and the same code paths without a wheel. It does not cover the console-script wiring
that `pip install` provides - that is declared in scripts/check_all.json as a thing this runner
cannot do, with the reason.

    python3 scripts/check_cli_smoke.py
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUN = os.path.join(ROOT, "bench", "results", "qwen2.5-0.5b-bare.json")


def _run(*args):
    return subprocess.run([sys.executable, "-m", "vajra"] + list(args), cwd=ROOT,
                          capture_output=True, text=True, timeout=120)


def main(argv=None) -> int:
    failures = []

    catalogue = _run("catalogue")
    if catalogue.returncode != 0:
        failures.append("`vajra catalogue` exited %d: %s"
                        % (catalogue.returncode, (catalogue.stderr or "").strip()[:200]))
    elif "probe" not in catalogue.stdout.lower():
        failures.append("`vajra catalogue` printed nothing that looks like a catalogue")

    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "report.html")
        report = _run("report", "--run", RUN, "--out", out)
        if report.returncode != 0:
            failures.append("`vajra report` exited %d: %s"
                            % (report.returncode, (report.stderr or "").strip()[:200]))
        elif not os.path.exists(out) or os.path.getsize(out) < 1000:
            failures.append("`vajra report` wrote no report to %s" % out)
        else:
            with open(out, encoding="utf-8", errors="replace") as fh:
                html = fh.read(4000)
            if "vajra" not in html.lower():
                failures.append("the report `vajra report` wrote does not mention vajra")

    if failures:
        for line in failures:
            print("FAIL " + line, file=sys.stderr)
        return 1
    print("ok   `vajra catalogue` and `vajra report` run from the source tree, the way CI runs "
          "them from an installed package")
    return 0


if __name__ == "__main__":
    sys.exit(main())
