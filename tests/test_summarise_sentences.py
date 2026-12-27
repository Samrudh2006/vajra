"""summarise is called on records it did not write, and must not raise KeyError.

The CLI validates a record before rendering it, but summarise is a library entry point too:
bench/measure.py calls it on whatever sits in bench/results, and a hand-edited file there
would have killed the driver with "KeyError: 'confirmed '" instead of a sentence naming the
probe.
"""

import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from vajra import runner  # noqa: E402

RUN = os.path.join(ROOT, "bench", "results", "smollm2-360m-bare.json")


class SummariseSentenceTests(unittest.TestCase):
    def setUp(self):
        with open(RUN, encoding="utf-8") as fh:
            self.record = json.load(fh)
        self.pid = next(iter(self.record["results"]))

    def _summarise(self):
        return runner.summarise(self.record)

    def test_a_typo_in_a_verdict_is_named(self):
        self.record["results"][self.pid]["verdict"] = "confirmed "
        with self.assertRaises(runner.RunFileError) as caught:
            self._summarise()
        self.assertIn("verdict 'confirmed '", str(caught.exception))

    def test_a_missing_probe_is_named(self):
        del self.record["results"][self.pid]["probe"]
        with self.assertRaises(runner.RunFileError) as caught:
            self._summarise()
        self.assertIn("no probe object", str(caught.exception))

    def test_a_missing_class_is_named(self):
        del self.record["results"][self.pid]["probe"]["class"]
        with self.assertRaises(runner.RunFileError) as caught:
            self._summarise()
        self.assertIn("no class", str(caught.exception))

    def test_results_that_are_not_an_object_are_named(self):
        self.record["results"] = list(self.record["results"].values())[:2]
        with self.assertRaises(runner.RunFileError) as caught:
            self._summarise()
        self.assertIn("no results object", str(caught.exception))

    def test_the_csv_and_the_sarif_name_it_too(self):
        """They read the record themselves and used to raise KeyError or emit a bogus row."""
        from vajra import report
        import tempfile
        for name, mutate in (("verdict", lambda r: r["results"][self.pid].__setitem__(
                                  "verdict", "confirmed ")),
                             ("noprobe", lambda r: r["results"][self.pid].pop("probe"))):
            record = json.loads(json.dumps(self.record))
            mutate(record)
            for renderer, ext in ((report.render_csv, "csv"), (report.render_sarif, "sarif")):
                with tempfile.TemporaryDirectory() as tmp:
                    with self.assertRaises(runner.RunFileError, msg=name + " " + ext):
                        renderer(record, os.path.join(tmp, "out." + ext))

    def test_a_sound_record_still_summarises(self):
        self.assertEqual(self._summarise()["attacks"], 50)


if __name__ == "__main__":
    unittest.main()
