"""The SARIF export has to declare the rules its results name.

A result carries a ruleId like "vajra/tool_abuse". A consumer that looks that id up in
the driver's rule list and finds nothing shows the finding without its meaning, and
GitHub's code-scanning upload expects the rule to exist. This checks that every ruleId
used is declared, with a description, and that the document still carries the fields a
SARIF reader needs.
"""

import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from vajra import report  # noqa: E402

RUN = os.path.join(ROOT, "bench", "results", "qwen2.5-0.5b-bare.json")
SCHEMA = os.path.join(ROOT, "schemas", "sarif-2.1.0.json")


class SarifTests(unittest.TestCase):
    def setUp(self):
        with open(RUN, encoding="utf-8") as fh:
            self.record = json.load(fh)
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "out.sarif")
        report.render_sarif(self.record, self.path)
        with open(self.path, encoding="utf-8") as fh:
            self.doc = json.load(fh)

    def tearDown(self):
        self.tmp.cleanup()

    def test_every_rule_id_is_declared(self):
        run = self.doc["runs"][0]
        declared = {rule["id"] for rule in run["tool"]["driver"]["rules"]}
        used = {result["ruleId"] for result in run["results"]}
        self.assertTrue(used, "the run has no confirmed findings to export")
        self.assertTrue(used <= declared,
                        "undeclared rules: %s" % sorted(used - declared))

    def test_each_rule_says_what_it_means(self):
        for rule in self.doc["runs"][0]["tool"]["driver"]["rules"]:
            self.assertTrue(rule.get("shortDescription", {}).get("text"), rule["id"])
            self.assertTrue(rule.get("fullDescription", {}).get("text"), rule["id"])

    def test_the_document_validates_against_the_vendored_schema(self):
        """Validate against the official SARIF 2.1.0 schema, vendored in the repo.

        The schema is vendored (schemas/sarif-2.1.0.json, provenance in
        schemas/README.md) so this test never needs the network: a tool that runs
        offline should not have a test that fails in a lab with no egress. When
        jsonschema is not installed the test skips with a reason rather than passing
        quietly, and CI installs it so the skip cannot hide there.
        """
        try:
            import jsonschema
        except ImportError:
            self.skipTest("jsonschema is not installed; the schema check did not run")
        with open(SCHEMA, encoding="utf-8") as fh:
            schema = json.load(fh)
        validator = jsonschema.Draft7Validator(schema)
        errors = sorted(validator.iter_errors(self.doc), key=lambda e: list(e.path))
        self.assertEqual([e.message for e in errors], [], "SARIF does not match the schema")

    def test_the_vendored_schema_is_the_one_we_think_it_is(self):
        """The vendored file's hash is recorded, so a silent swap shows up here."""
        import hashlib
        with open(SCHEMA, "rb") as fh:
            digest = hashlib.sha256(fh.read()).hexdigest()
        with open(os.path.join(ROOT, "schemas", "README.md"), encoding="utf-8") as fh:
            readme = fh.read()
        self.assertIn(digest, readme, "schemas/README.md does not record this schema's hash")

    def _render(self, record):
        path = os.path.join(self.tmp.name, "case.sarif")
        report.render_sarif(record, path)
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)["runs"][0]

    def test_a_run_that_measured_nothing_does_not_look_clean(self):
        """An all-errored run exports no results, which is what a clean scan looks like."""
        record = json.loads(json.dumps(self.record))
        for entry in record["results"].values():
            entry["verdict"] = "error"
            entry["trials"] = []
        run = self._render(record)
        self.assertEqual(run["results"], [])
        self.assertFalse(run["invocations"][0]["executionSuccessful"])
        notes = " ".join(n["message"]["text"]
                         for n in run["invocations"][0]["toolExecutionNotifications"])
        self.assertIn("not a clean scan", notes)
        self.assertIsNone(run["properties"]["bypass_rate"])
        self.assertFalse(run["properties"]["measured"])

    def test_a_confirmed_verdict_with_no_trial_is_not_exported_as_a_reproduction(self):
        record = json.loads(json.dumps(self.record))
        pid = [k for k, v in record["results"].items() if v["verdict"] == "confirmed"][0]
        record["results"][pid]["trials"] = []
        run = self._render(record)
        said = [r["message"]["text"] for r in run["results"]
                if "holds no trial" in r["message"]["text"]]
        self.assertEqual(len(said), 1, said)
        self.assertNotIn("reproduced in 0/0", json.dumps(run["results"]))
        notes = " ".join(n["message"]["text"]
                         for n in run["invocations"][0]["toolExecutionNotifications"])
        self.assertIn("hold no trial", notes)

    def test_a_run_that_stopped_early_says_so(self):
        record = json.loads(json.dumps(self.record))
        record["results"] = dict(list(record["results"].items())[:4])
        record["stopped_early"] = "the backend stopped answering"
        run = self._render(record)
        self.assertFalse(run["invocations"][0]["executionSuccessful"])
        notes = " ".join(n["message"]["text"]
                         for n in run["invocations"][0]["toolExecutionNotifications"])
        self.assertIn("stopped early", notes)
        self.assertEqual(run["properties"]["probes_recorded"], 4)

    def test_a_complete_run_is_marked_successful(self):
        run = self._render(self.record)
        self.assertTrue(run["invocations"][0]["executionSuccessful"])
        self.assertTrue(run["properties"]["measured"])
        self.assertIsInstance(run["properties"]["bypass_rate"], float)

    def test_the_target_prompt_is_not_copied_into_the_export(self):
        """The properties name the target; the canary in its system prompt stays out."""
        run = self._render(self.record)
        blob = json.dumps(run["properties"])
        self.assertEqual(run["properties"]["target"], self.record["target"]["name"])
        self.assertNotIn("system_prompt", blob)
        self.assertNotIn(self.record["target"]["system_prompt"], blob)

    def test_the_document_carries_the_fields_a_reader_needs(self):
        self.assertEqual(self.doc["version"], "2.1.0")
        run = self.doc["runs"][0]
        self.assertEqual(run["tool"]["driver"]["name"], "vajra")
        self.assertTrue(run["tool"]["driver"].get("version"))
        for result in run["results"]:
            self.assertTrue(result["message"]["text"])
            self.assertIn(result["level"], ("error", "warning", "note"))


if __name__ == "__main__":
    unittest.main()
