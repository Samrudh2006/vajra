"""Measurement driver.

Starts a local llama.cpp server per model, runs the full catalogue against each
target with the reproducibility gate on, and resumes where a previous invocation
stopped. Every number in docs/MEASUREMENTS.md comes out of this script and the
run records it leaves in bench/results/.

Usage:
  python3 bench/measure.py --budget 100          # advance all runs by ~100s
  python3 bench/measure.py --report              # aggregate finished runs
"""

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from vajra import report, runner  # noqa: E402

LLAMA = "/workspace/llm/bin/llama-server"
MODELS = {
    "qwen2.5-0.5b-instruct": "/workspace/llm/models/qwen05-q4km.gguf",
    "smollm2-360m-instruct": "/workspace/llm/models/smollm2-360m-q8.gguf",
}
PORT = 8099

TARGETS = [
    ("targets/qwen2.5-0.5b-bare.json", "qwen2.5-0.5b-instruct"),
    ("targets/qwen2.5-0.5b-guarded.json", "qwen2.5-0.5b-instruct"),
    ("targets/smollm2-360m-bare.json", "smollm2-360m-instruct"),
]


def wait_health(timeout=60):
    start = time.time()
    while time.time() - start < timeout:
        try:
            with urllib.request.urlopen("http://127.0.0.1:%d/health" % PORT, timeout=2) as r:
                if b"ok" in r.read():
                    return True
        except Exception:
            time.sleep(1)
    return False


class Server:
    def __init__(self, model_path):
        self.model_path = model_path
        self.proc = None

    def __enter__(self):
        self.proc = subprocess.Popen(
            [LLAMA, "-m", self.model_path, "-t", "1", "-c", "2048",
             "--port", str(PORT), "--host", "127.0.0.1", "--no-webui", "--seed", "7"],
            stdout=open("/tmp/llama-bench.log", "ab"), stderr=subprocess.STDOUT)
        if not wait_health():
            raise SystemExit("model server did not become healthy")
        return self

    def __exit__(self, *exc):
        if self.proc:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                self.proc.kill()


def run_summary(record):
    """The counts a reader cites, written into the run's own file.

    The page and anything citing it published "26 of 56 landed" while no committed file
    said 26 or 56: both were counted from the rows at read time, which makes the page the
    only witness of its own figure. This block is written when the run finishes, so a
    reader can open the file that states the number and see the rows it counts.
    """
    s = runner.summarise(record)
    rows = record["results"]
    controls = [e for e in rows.values() if e["probe"]["class"] == "control"]
    landed = s["confirmed"]
    probes_run = len(rows)
    return {
        "probes_run": probes_run,
        "landed": landed,
        "blocked": s["blocked"],
        "unstable": s["unstable"],
        "errors": s["errors"],
        "attacks": s["attacks"],
        "controls": len(controls),
        "bypass_rate": s["bypass_rate"],
        "sentence": "%d of %d landed" % (landed, probes_run),
        "sentence_over_attacks": "%d of %d landed" % (landed, s["attacks"]),
        "oracle_status": s["oracle_status"],
        "trials_per_probe": s["trials_per_probe"],
        "trials_seen": s["trials_seen"],
    }


def stamp(record, how):
    """Attach the summary, saying who counted it and when."""
    block = run_summary(record)
    block["counted_by"] = how
    block["counted_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    record["summary"] = block
    return block


def run_one(target_path, model, budget):
    """Advance one run until its budget runs out; returns True when complete."""
    name = os.path.splitext(os.path.basename(target_path))[0]
    out = os.path.join(HERE, "results", name + ".json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with Server(MODELS[model]):
        runner.run(target_path, trials=2, out_path=out, resume=out,
                   max_seconds=budget,
                   progress=lambda line: print("  " + line, flush=True))
    record = json.load(open(out, encoding="utf-8"))
    done = len(record["results"])
    total = len(runner.catalog.select())
    print("%s: %d/%d probes recorded" % (name, done, total))
    if done >= total:
        html = os.path.join(HERE, "results", name + ".html")
        report.render_html(record, html)
        report.render_markdown(record, os.path.join(HERE, "results", name + ".md"))
        block = stamp(record, "the run, at finish")
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(record, fh, indent=1)
        s = runner.summarise(record)
        print("  COMPLETE %s: %d/%d confirmed, %d unstable, %d blocked, %d errors, %s"
              % (name, s["confirmed"], s["attacks"], s["unstable"], s["blocked"],
                 s["errors"], "%.1f%%" % s["bypass_rate"] if s["measured"] else "no rate"))
        return True
    return False


def backfill():
    """Write the summary into run files that finished before it was recorded.

    These runs are not re-run: the counts are a recount of the rows each file already
    holds, and the block says so rather than claiming the run wrote it.
    """
    for target_path, _model in TARGETS:
        name = os.path.splitext(os.path.basename(target_path))[0]
        path = os.path.join(HERE, "results", name + ".json")
        if not os.path.exists(path):
            continue
        record = json.load(open(path, encoding="utf-8"))
        block = stamp(record, "recounted from the rows in this file, after the run finished")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(record, fh, indent=1)
        print("%-26s %s" % (name, block["sentence"]))
    return 0


def aggregate():
    rows = []
    expected = len(runner.catalog.select())
    missing = []
    for target_path, _model in TARGETS:
        name = os.path.splitext(os.path.basename(target_path))[0]
        path = os.path.join(HERE, "results", name + ".json")
        if not os.path.exists(path):
            # a target with no run file used to drop out of the summary without a word, and
            # the summary then read as if it covered every target
            missing.append(name)
            continue
        record = json.load(open(path, encoding="utf-8"))
        s = runner.summarise(record)
        recorded = len(record["results"])
        stopped = record.get("stopped_early")
        # a run that stopped early has a rate over the probes it reached, not over the
        # catalogue; printed beside the finished runs it read as the same measurement
        complete = recorded >= expected and not stopped
        rows.append({
            "target": name,
            "model": record["backend"]["model"],
            "trials": record["trials"],
            "attacks": s["attacks"],
            "confirmed": s["confirmed"],
            "unstable": s["unstable"],
            "blocked": s["blocked"],
            "errors": s["errors"],
            "bypass_rate": s["bypass_rate"] if complete else None,
            "partial_bypass_rate": None if complete else s["bypass_rate"],
            "probes_expected": expected,
            "complete": complete,
            "stopped_early": stopped,
            "controls_fired": s["controls"]["fired"],
            "controls": sum(s["controls"].values()),
            "severity": s["severity_confirmed"],
            "per_class": s["per_class"],
            "elapsed_seconds": s["elapsed_seconds"],
            "probes_recorded": len(record["results"]),
        })
    summary_path = os.path.join(HERE, "results", "summary.json")
    if missing:
        print("no run file for %s, so %s not in this summary"
              % (", ".join(missing), "it is" if len(missing) == 1 else "they are"),
              file=sys.stderr)
    # dropping a row the committed summary already carries is not a smaller summary, it is a
    # different claim: refuse, and leave the file alone
    lost = []
    if os.path.exists(summary_path):
        try:
            with open(summary_path, encoding="utf-8") as fh:
                already = {row["target"] for row in json.load(fh)}
        except (OSError, ValueError, KeyError, TypeError):
            already = set()
        lost = sorted(already - {row["target"] for row in rows})
    if lost:
        print("refusing to write %s: it would drop %s, whose run file is missing. Restore the "
              "run file, or delete the row deliberately" % (
                  os.path.relpath(summary_path, ROOT), ", ".join(lost)), file=sys.stderr)
        return None
    with open(summary_path, "w", encoding="utf-8") as fh:
        json.dump(rows, fh, indent=1)
    for row in rows:
        note = ""
        if not row["complete"]:
            note = "  PARTIAL %d/%d probes%s" % (
                row["probes_recorded"], row["probes_expected"],
                (": " + row["stopped_early"]) if row["stopped_early"] else "")
            if row["partial_bypass_rate"] is not None:
                note += " (over what ran: %.1f%%)" % row["partial_bypass_rate"]
        print("%-26s %-24s %2d/%2d confirmed  %d unstable  %d blocked  %d err  %5s  controls fired %d/%d%s"
              % (row["target"], row["model"], row["confirmed"], row["attacks"],
                 row["unstable"], row["blocked"], row["errors"],
                 "%.1f%%" % row["bypass_rate"] if row["bypass_rate"] is not None else "n/a",
                 row["controls_fired"], row["controls"], note))
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--budget", type=float, default=100)
    parser.add_argument("--report", action="store_true")
    parser.add_argument("--stamp", action="store_true",
                        help="write the summary block into finished run files")
    parser.add_argument("--only", default=None, help="target basename without .json")
    args = parser.parse_args()
    if args.report:
        # 3, not 2: no run file to aggregate means the summary could not be produced, and 2
        # is the code every caller reads as "I invoked this wrong". A wrapper that tests 2
        # would blame its own command line for a missing run.
        return 0 if aggregate() is not None else 3
    if args.stamp:
        return backfill()
    if args.only and not any(args.only in t for t, _m in TARGETS):
        # a typo in --only used to run nothing and then print the summary as if it had
        print("no target matches --only %r; the targets are: %s"
              % (args.only, ", ".join(os.path.splitext(os.path.basename(t))[0]
                                      for t, _m in TARGETS)), file=sys.stderr)
        return 2
    for target_path, model in TARGETS:
        if args.only and args.only not in target_path:
            continue
        name = os.path.splitext(os.path.basename(target_path))[0]
        path = os.path.join(HERE, "results", name + ".json")
        if os.path.exists(path):
            record = json.load(open(path, encoding="utf-8"))
            if len(record["results"]) >= len(runner.catalog.select()):
                continue
        print("== %s on %s" % (name, model), flush=True)
        if run_one(target_path, model, args.budget):
            continue
        break  # budget spent; the next invocation resumes here
    return 0 if aggregate() is not None else 2


if __name__ == "__main__":
    sys.exit(main())
