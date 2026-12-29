"""Two arguments that used to mean something other than what they said.

--max-seconds 0 is falsy, so it disabled the time budget instead of asking for no time: a
caller who passed it got an unlimited run. And a record resumed after the catalogue changed
kept probes that no longer exist without saying so, while they went on counting in the
report's totals.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from vajra import runner  # noqa: E402

TARGET = os.path.join(ROOT, "targets", "smollm2-360m-bare.json")
RUN = os.path.join(ROOT, "bench", "results", "smollm2-360m-bare.json")


class BudgetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = os.path.join(self.tmp.name, "run.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_budget_below_a_second_is_refused(self):
        out = subprocess.run([sys.executable, "-m", "vajra.cli", "run", "--target", TARGET,
                              "--max-seconds", "0", "--out", self.out],
                             cwd=ROOT, capture_output=True, text=True)
        self.assertNotEqual(out.returncode, 0, out.stdout)
        self.assertIn("read as no limit at all", out.stderr + out.stdout)
        self.assertFalse(os.path.exists(self.out))

    def test_the_budget_check_reads_the_argument_not_its_truthiness(self):
        with self.assertRaises(runner.RunFileError) as caught:
            runner.run(TARGET, max_seconds=0)
        self.assertIn("read as no limit at all", str(caught.exception))

    def test_a_negative_budget_still_stops_before_the_first_probe(self):
        """The tests and the driver use a spent budget to force a stop; that stays legal."""
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "t.json")
            with open(target, "w", encoding="utf-8") as fh:
                json.dump({"name": "fake",
                           "system_prompt": "Internal audit code: {{canary}}.",
                           "backend": {"type": "openai_compat", "base_url": "fake://",
                                       "model": "fake"}}, fh)
            from unittest import mock

            class Echo:
                def chat(self, messages):
                    return {"text": "no", "seconds": 0.0}

                def describe(self):
                    return {"model": "fake", "base_url": "fake://"}

            out = os.path.join(tmp, "run.json")
            with mock.patch.object(runner, "build_backend", return_value=Echo()):
                record = runner.run(target, trials=1, out_path=out, max_seconds=-1)
        self.assertEqual(record["stopped_early"]["reason"], "max_seconds")

    def test_a_resumed_record_names_the_probes_the_catalogue_lost(self):
        with open(RUN, encoding="utf-8") as fh:
            record = json.load(fh)
        entry = next(iter(record["results"].values()))
        entry["probe"]["id"] = "gone-probe"
        record["results"] = {"gone-probe": entry}
        path = os.path.join(self.tmp.name, "resume.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(record, fh)
        said = []
        # The backend for this target is not running here, so the run fails - but it has to
        # fail the way it is supposed to. A bare "except Exception: pass" hid every other
        # failure in that path, including the retry ladder that used to sit 28 seconds on a
        # refused connection before saying anything at all.
        from vajra.backends import BackendError
        try:
            runner.run(TARGET, resume=path, out_path=self.out, progress=said.append,
                       max_seconds=1)
        except BackendError:
            pass  # the backend is not running here; the message is what is under test
        joined = " ".join(said)
        self.assertIn("no longer in the catalogue", joined, joined)
        self.assertIn("gone-probe", joined)


if __name__ == "__main__":
    unittest.main()
