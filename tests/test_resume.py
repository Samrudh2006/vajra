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


if __name__ == "__main__":
    unittest.main()
