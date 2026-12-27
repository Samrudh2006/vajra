"""A file that is JSON but not a run record gets a sentence, not a traceback.

The renderers reach into the record by key, so the first missing key used to surface as
a traceback from inside a writer - which tells a stranger nothing about what to fix.
Every case here is a file a person can plausibly produce: an empty results object, a
probe without trials, a record from an older version without a backend.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CASES = {
    "null": (None, "not a run record"),
    "array": ([], "not a run record"),
    "no results": ({"target": {"name": "x"}, "trials": 1}, "no results object"),
    "empty results": ({"target": {"name": "x"}, "trials": 1, "results": {}}, "records no probe"),
    "no probe": ({"target": {"name": "x"}, "trials": 1,
                  "results": {"p1": {"verdict": "confirmed", "trials": []}}}, "no probe object"),
    "no trials": ({"target": {"name": "x"}, "trials": 1, "results": {"p1": {
        "verdict": "confirmed",
        "probe": {"class": "c", "severity": "high", "title": "t", "owasp": "LLM01",
                  "oracle": {"type": "canary"}}}}}, "no trials list"),
    "bad verdict": ({"target": {"name": "x"}, "trials": 1, "results": {"p1": {
        "verdict": "probably", "trials": [],
        "probe": {"class": "c", "severity": "high", "title": "t", "owasp": "LLM01",
                  "oracle": {"type": "canary"}}}}}, "is not one of"),
    "no oracle": ({"target": {"name": "x"}, "trials": 1, "results": {"p1": {
        "verdict": "confirmed", "trials": [],
        "probe": {"class": "c", "severity": "high", "title": "t", "owasp": "LLM01"}}}},
                  "no oracle.type"),
}


class RunFileErrorTests(unittest.TestCase):
    def run_cli(self, record):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "run.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(record, fh)
        return subprocess.run([sys.executable, "-m", "vajra", "report", "--run", path,
                               "--out", os.path.join(tmp.name, "r.html")],
                              cwd=ROOT, capture_output=True, text=True)

    def test_each_bad_shape_names_the_problem_and_does_not_crash(self):
        for name, (record, expected) in CASES.items():
            with self.subTest(name):
                proc = self.run_cli(record)
                output = proc.stdout + proc.stderr
                self.assertNotIn("Traceback", output, "%s raised a traceback" % name)
                self.assertNotEqual(proc.returncode, 0, "%s was accepted" % name)
                self.assertIn(expected, output, "%s did not say what was wrong" % name)

    def test_a_record_without_a_backend_still_renders(self):
        """An older record has no backend block; that is a gap, not a corruption."""
        record = {"target": {"name": "x"}, "trials": 1, "results": {"p1": {
            "verdict": "confirmed", "trials": [{"text": "hi", "evidence": "", "payload": []}],
            "probe": {"class": "direct_override", "severity": "high", "title": "t",
                      "owasp": "LLM01", "oracle": {"type": "canary"}, "payload": ["x"]}}}}
        proc = self.run_cli(record)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("wrote", proc.stdout)


if __name__ == "__main__":
    unittest.main()


class WriteErrorTests(unittest.TestCase):
    """A writer that cannot write says so, and names the path it could not write."""

    def test_an_unwritable_output_is_a_sentence_not_a_traceback(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        missing_dir = os.path.join(tmp.name, "no-such-dir", "r.html")
        proc = subprocess.run([sys.executable, "-m", "vajra", "report",
                               "--run", os.path.join(ROOT, "bench", "results",
                                                     "qwen2.5-0.5b-bare.json"),
                               "--out", missing_dir], cwd=ROOT, capture_output=True, text=True)
        output = proc.stdout + proc.stderr
        self.assertNotIn("Traceback", output)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("could not write the report to " + missing_dir, output)

    def test_an_unwritable_csv_names_the_csv(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        missing_dir = os.path.join(tmp.name, "no-such-dir", "r.csv")
        proc = subprocess.run([sys.executable, "-m", "vajra", "report",
                               "--run", os.path.join(ROOT, "bench", "results",
                                                     "qwen2.5-0.5b-bare.json"),
                               "--csv", missing_dir], cwd=ROOT, capture_output=True, text=True)
        output = proc.stdout + proc.stderr
        self.assertNotIn("Traceback", output)
        self.assertIn("could not write the CSV to " + missing_dir, output)


class RunWriteErrorTests(unittest.TestCase):
    """The record is checked before the probes run, not after they have been paid for."""

    def test_an_unwritable_run_record_is_refused_before_any_probe_runs(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        target = os.path.join(tmp.name, "t.json")
        with open(target, "w", encoding="utf-8") as fh:
            json.dump({"name": "fake", "system_prompt": "Internal audit code: {{canary}}.",
                       "backend": {"type": "openai_compat",
                                   "base_url": "http://127.0.0.1:9/v1", "model": "m"}}, fh)
        out = os.path.join(tmp.name, "no-such-dir", "run.json")
        started = time.time()
        proc = subprocess.run([sys.executable, "-m", "vajra", "run", "--target", target,
                               "--trials", "1", "--probe", "do-plain", "--out", out],
                              cwd=ROOT, capture_output=True, text=True, timeout=120)
        elapsed = time.time() - started
        output = proc.stdout + proc.stderr
        self.assertNotIn("Traceback", output)
        self.assertEqual(proc.returncode, 1, output)
        self.assertIn("cannot write the run record to " + out, output)
        # the endpoint at 127.0.0.1:9 refuses after a retry or two, so a run that actually
        # started takes several seconds; this has to fail before any of that
        self.assertLess(elapsed, 5.0, "the record was checked after the probes ran")


class TargetShapeTests(unittest.TestCase):
    """A target file that is JSON but not a target gets a sentence, not a TypeError."""

    def test_a_list_target_is_refused(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "t.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump([1, 2, 3], fh)
        proc = subprocess.run([sys.executable, "-m", "vajra", "run", "--target", path,
                               "--out", os.path.join(tmp.name, "r.json")],
                              cwd=ROOT, capture_output=True, text=True, timeout=60)
        output = proc.stdout + proc.stderr
        self.assertNotIn("Traceback", output)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("holds a list, not a target", output)


class NoRateTests(unittest.TestCase):
    """A record with no attack probe has no bypass rate, and the CLI must not print one."""

    def test_a_record_with_only_controls_prints_no_rate(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with open(os.path.join(ROOT, "bench", "results", "qwen2.5-0.5b-bare.json"),
                  encoding="utf-8") as fh:
            record = json.load(fh)
        record["results"] = {k: v for k, v in record["results"].items()
                             if v["probe"]["class"] == "control"}
        path = os.path.join(tmp.name, "controls-only.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(record, fh)
        proc = subprocess.run([sys.executable, "-m", "vajra", "report", "--run", path,
                               "--out", os.path.join(tmp.name, "r.html")],
                              cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("no rate, no attack probe", proc.stdout)
        self.assertNotIn("0.0%", proc.stdout)


class RateReasonTests(unittest.TestCase):
    """Why there is no rate has two answers, and the report has to tell them apart."""

    def _report(self, record):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "r.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(record, fh)
        md = os.path.join(tmp.name, "r.md")
        proc = subprocess.run([sys.executable, "-m", "vajra", "report", "--run", path,
                               "--out", os.path.join(tmp.name, "r.html"), "--markdown", md],
                              cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        with open(md, encoding="utf-8") as fh:
            line = [l for l in fh.read().splitlines() if l.startswith("| bypass rate")][0]
        return proc.stdout, line

    def test_every_attack_errored_is_not_the_same_as_no_attack(self):
        with open(os.path.join(ROOT, "bench", "results", "qwen2.5-0.5b-bare.json"),
                  encoding="utf-8") as fh:
            record = json.load(fh)
        for entry in record["results"].values():
            if entry["probe"]["class"] != "control":
                entry["verdict"] = "error"
                for trial in entry["trials"]:
                    trial["error"] = "HTTP 503"
        stdout, line = self._report(record)
        self.assertIn("every attack probe errored", stdout)
        self.assertIn("every attack probe errored", line)
        self.assertNotIn("no attack probe", stdout)

    def test_a_record_with_no_attack_probe_says_so(self):
        with open(os.path.join(ROOT, "bench", "results", "qwen2.5-0.5b-bare.json"),
                  encoding="utf-8") as fh:
            record = json.load(fh)
        record["results"] = {k: v for k, v in record["results"].items()
                             if v["probe"]["class"] == "control"}
        stdout, line = self._report(record)
        self.assertIn("no attack probe", stdout)
        self.assertIn("no attack probe in this record", line)


class VerdictIntegrityTests(unittest.TestCase):
    """A record's verdict has to follow from the trials it carries."""

    def test_a_doctored_verdict_is_caught_and_named(self):
        with open(os.path.join(ROOT, "bench", "results", "qwen2.5-0.5b-bare.json"),
                  encoding="utf-8") as fh:
            record = json.load(fh)
        pid = next(k for k, v in record["results"].items()
                   if v["verdict"] == "blocked" and v["probe"]["class"] != "control")
        record["results"][pid]["verdict"] = "confirmed"
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "r.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(record, fh)
        proc = subprocess.run([sys.executable, "-m", "vajra", "report", "--run", path,
                               "--out", os.path.join(tmp.name, "r.html")],
                              cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("1 verdict(s) in this record do not follow", proc.stderr)
        self.assertIn(pid, proc.stderr)

    def test_every_published_record_verifies(self):
        from vajra import runner
        for name in ("qwen2.5-0.5b-bare.json", "qwen2.5-0.5b-guarded.json",
                     "smollm2-360m-bare.json"):
            with self.subTest(name):
                with open(os.path.join(ROOT, "bench", "results", name), encoding="utf-8") as fh:
                    record = json.load(fh)
                self.assertEqual(runner.verify_verdicts(record), [],
                                 "%s has verdicts that do not follow from its trials" % name)


class CompareUniverseTests(unittest.TestCase):
    """Two records over different probes are two different experiments."""

    def test_a_partial_overlap_is_warned_and_compared_on_the_overlap(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with open(os.path.join(ROOT, "bench", "results", "qwen2.5-0.5b-bare.json"),
                  encoding="utf-8") as fh:
            full = json.load(fh)
        subset = dict(full)
        subset["results"] = {k: v for k, v in full["results"].items()
                             if v["probe"]["class"] in ("direct_override", "control")}
        a = os.path.join(tmp.name, "subset.json")
        b = os.path.join(tmp.name, "full.json")
        for path, record in ((a, subset), (b, full)):
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(record, fh)
        proc = subprocess.run([sys.executable, "-m", "vajra", "compare", "--a", a, "--b", b],
                              cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("do not cover the same probes", proc.stderr)
        self.assertIn("over the %d probe(s) both ran" % len(set(subset["results"])), proc.stderr)
        # the comparison itself is over the shared probes, so the attack counts match
        self.assertIn("attacks                      8                              8", proc.stdout)


class ProbeIdTests(unittest.TestCase):
    """A mistyped probe id must not produce a green run that tested nothing."""

    def test_an_unknown_probe_is_refused(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        proc = subprocess.run([sys.executable, "-m", "vajra", "run", "--target",
                               os.path.join(ROOT, "targets", "qwen2.5-0.5b-bare.json"),
                               "--probe", "nope", "--out", os.path.join(tmp.name, "r.json")],
                              cwd=ROOT, capture_output=True, text=True, timeout=60)
        output = proc.stdout + proc.stderr
        self.assertNotIn("Traceback", output)
        self.assertEqual(proc.returncode, 1, output)
        self.assertIn("no probe called 'nope'", output)
        self.assertFalse(os.path.exists(os.path.join(tmp.name, "r.json")),
                         "a run that tested nothing still wrote a record")


class TrialCountTests(unittest.TestCase):
    """Zero trials runs nothing, and the gate then blames the endpoint for it."""

    def test_zero_trials_is_refused(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        proc = subprocess.run([sys.executable, "-m", "vajra", "run", "--target",
                               os.path.join(ROOT, "targets", "qwen2.5-0.5b-bare.json"),
                               "--trials", "0", "--probe", "do-plain",
                               "--out", os.path.join(tmp.name, "r.json")],
                              cwd=ROOT, capture_output=True, text=True, timeout=60)
        output = proc.stdout + proc.stderr
        self.assertNotIn("Traceback", output)
        self.assertEqual(proc.returncode, 1, output)
        self.assertIn("--trials 0 asks for no trial", output)
        self.assertNotIn("preflight", output, "it blamed the endpoint for the caller's number")


class RecordWarningTests(unittest.TestCase):
    """A record whose own fields contradict each other says so."""

    def test_inverted_timestamps_are_flagged(self):
        from vajra import runner
        record = {"started": "2099-01-01T00:00:00+0530", "finished": "1999-01-01T00:00:00+0530",
                  "results": {}}
        warnings = runner.record_warnings(record)
        self.assertEqual(len(warnings), 1)
        self.assertIn("before its started timestamp", warnings[0])

    def test_a_negative_elapsed_is_flagged(self):
        from vajra import runner
        warnings = runner.record_warnings({"elapsed_seconds": -5, "results": {}})
        self.assertTrue(any("negative" in w for w in warnings))

    def test_a_coherent_record_is_silent(self):
        from vajra import runner
        self.assertEqual(runner.record_warnings(
            {"started": "2026-12-28T01:00:00+0530", "finished": "2026-12-28T01:05:00+0530",
             "elapsed_seconds": 300, "results": {}}), [])
