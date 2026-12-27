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
