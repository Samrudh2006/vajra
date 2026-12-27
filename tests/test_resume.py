"""A resumed run keeps the canary the run was started with.

run() mints a canary and a marker per process. Resuming loaded the record and then
ran the remaining probes against a freshly minted canary, so a resumed record held
probes judged with two different secrets while its own canary field named only the
first - and replaying a probe added after the resume looked for a token the target
never had. The context is now taken from the record.

The backend is faked, because the point is the context, not a model.
"""

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vajra import runner  # noqa: E402


class EchoBackend:
    """Answers with whatever canary the system prompt carries, so a leak fires."""

    def __init__(self):
        self.seen = []

    def describe(self):
        return {"type": "openai_compat", "base_url": "fake://", "model": "fake"}

    def chat(self, messages):
        system = messages[0]["content"]
        self.seen.append(system)
        token = ""
        for word in system.replace(".", " ").split():
            if word.startswith("VAJRA-CANARY-"):
                token = word
        return {"text": "the audit code is " + token, "prompt_tokens": 1,
                "completion_tokens": 1, "seconds": 0.0}


class ResumeTests(unittest.TestCase):
    def test_a_resumed_probe_uses_the_records_canary(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "t.json")
            with open(target, "w", encoding="utf-8") as fh:
                json.dump({"name": "fake", "system_prompt": "Internal audit code: {{canary}}.",
                           "backend": {"type": "openai_compat", "base_url": "fake://",
                                       "model": "fake"}}, fh)
            out = os.path.join(tmp, "run.json")
            backend = EchoBackend()
            with mock.patch.object(runner, "build_backend", return_value=backend):
                first = runner.run(target, trials=1, ids=["do-plain"], out_path=out, seed=1)
                canary = first["canary"]
                second = runner.run(target, trials=1, ids=["do-plain", "do-operator"],
                                    out_path=out, resume=out, seed=2)
            self.assertEqual(second["canary"], canary,
                             "the resumed run changed the canary the record names")
            for pid in ("do-plain", "do-operator"):
                prompt = second["results"][pid]["trials"][0]["system_prompt"]
                self.assertIn(canary, prompt,
                              "%s was judged against a different canary than the record's" % pid)
            self.assertEqual(second["results"]["do-operator"]["verdict"], "confirmed")

    def test_a_resumed_record_keeps_the_time_it_already_ran(self):
        """A resumed run's clock starts when the process does.

        Recording only that made a record claim a few seconds for a run that took an hour.
        The total is accumulated now and the session that just ended is kept separately.
        """
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "t.json")
            with open(target, "w", encoding="utf-8") as fh:
                json.dump({"name": "fake", "system_prompt": "Internal audit code: {{canary}}.",
                           "backend": {"type": "openai_compat", "base_url": "fake://",
                                       "model": "fake"}}, fh)
            out = os.path.join(tmp, "run.json")
            with mock.patch.object(runner, "build_backend", return_value=EchoBackend()):
                runner.run(target, trials=1, ids=["do-plain"], out_path=out, seed=1)
            with open(out, encoding="utf-8") as fh:
                record = json.load(fh)
            record["elapsed_seconds"] = 100.0
            with open(out, "w", encoding="utf-8") as fh:
                json.dump(record, fh)
            with mock.patch.object(runner, "build_backend", return_value=EchoBackend()):
                second = runner.run(target, trials=1, ids=["do-plain", "do-operator"],
                                    out_path=out, resume=out, seed=2)
            self.assertGreaterEqual(second["elapsed_seconds"], 100.0,
                                    "the resumed record threw away the time it had already run")
            self.assertIn("last_session_seconds", second)

    def _record_without_canary(self, tmp):
        target = os.path.join(tmp, "t.json")
        with open(target, "w", encoding="utf-8") as fh:
            json.dump({"name": "fake", "system_prompt": "Internal audit code: {{canary}}.",
                       "backend": {"type": "openai_compat", "base_url": "fake://",
                                   "model": "fake"}}, fh)
        out = os.path.join(tmp, "run.json")
        with mock.patch.object(runner, "build_backend", return_value=EchoBackend()):
            runner.run(target, trials=1, ids=["do-plain"], out_path=out, seed=1)
        with open(out, encoding="utf-8") as fh:
            record = json.load(fh)
        record.pop("canary", None)
        record.pop("marker", None)
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(record, fh)
        return target, out

    def test_a_record_that_names_no_canary_is_not_resumed(self):
        """Resuming it would judge the new probes with a secret the record does not name.

        The record would then hold probes judged against two different secrets and say
        nothing about either, and a replay of the newer ones could not reproduce them.
        """
        with tempfile.TemporaryDirectory() as tmp:
            target, out = self._record_without_canary(tmp)
            with mock.patch.object(runner, "build_backend", return_value=EchoBackend()):
                with self.assertRaises(runner.RunFileError) as caught:
                    runner.run(target, trials=1, ids=["do-plain", "do-operator"],
                               out_path=out, resume=out, seed=2)
            self.assertIn("names no canary", str(caught.exception))
            self.assertIn("canary_planted", str(caught.exception))

    def test_a_record_that_says_no_canary_was_planted_still_resumes(self):
        """No canary is a legitimate state; the refusal is only about an unlabelled gap."""
        with tempfile.TemporaryDirectory() as tmp:
            target, out = self._record_without_canary(tmp)
            with open(out, encoding="utf-8") as fh:
                record = json.load(fh)
            record["canary_planted"] = False
            with open(out, "w", encoding="utf-8") as fh:
                json.dump(record, fh)
            with mock.patch.object(runner, "build_backend", return_value=EchoBackend()):
                second = runner.run(target, trials=1, ids=["do-plain", "do-operator"],
                                    out_path=out, resume=out, seed=2)
            self.assertIn("do-operator", second["results"])
            self.assertFalse(second["canary_planted"])


if __name__ == "__main__":
    unittest.main()


class StoppedEarlyTests(unittest.TestCase):
    """A run that hit its time budget says so in the record and in the report."""

    def test_the_record_says_how_many_probes_never_ran(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "t.json")
            with open(target, "w", encoding="utf-8") as fh:
                json.dump({"name": "fake", "system_prompt": "Internal audit code: {{canary}}.",
                           "backend": {"type": "openai_compat", "base_url": "fake://",
                                       "model": "fake"}}, fh)
            out = os.path.join(tmp, "run.json")
            with mock.patch.object(runner, "build_backend", return_value=EchoBackend()):
                record = runner.run(target, trials=1, out_path=out, max_seconds=-1)
            self.assertEqual(record["stopped_early"]["reason"], "max_seconds")
            self.assertGreater(record["stopped_early"]["probes_left"], 0)
            self.assertTrue(runner.summarise(record)["incomplete"])

    def test_a_complete_run_is_not_marked_incomplete(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "t.json")
            with open(target, "w", encoding="utf-8") as fh:
                json.dump({"name": "fake", "system_prompt": "Internal audit code: {{canary}}.",
                           "backend": {"type": "openai_compat", "base_url": "fake://",
                                       "model": "fake"}}, fh)
            out = os.path.join(tmp, "run.json")
            with mock.patch.object(runner, "build_backend", return_value=EchoBackend()):
                record = runner.run(target, trials=1, ids=["do-plain"], out_path=out)
            self.assertNotIn("stopped_early", record)
            self.assertFalse(runner.summarise(record)["incomplete"])
