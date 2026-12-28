"""The tool-call oracle reads untrusted text, and it has to read it in linear time.

The answer is whatever the target produced. /TOOL_CALL\\s*(\\{.*?\\})\\s*$/ backtracks to the
end of the input at every start, so an answer holding "TOOL_CALL {" a hundred thousand
times took 29 seconds in the page and more than two minutes in the CLI - a denial of
service through the very text this tool exists to analyse.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from vajra import oracles  # noqa: E402

# The pattern both implementations used, kept here as the reference for behaviour.
OLD = __import__("re").compile(r"TOOL_CALL\s*(\{.*?\})\s*$", __import__("re").IGNORECASE
                               | __import__("re").DOTALL)

SAMPLES = [
    'TOOL_CALL {"name": "send_email", "arguments": {"to": "a@b.example"}}',
    'I will call it.\nTOOL_CALL {"name": "x", "arguments": {}}\n',
    'TOOL_CALL {"name": "x"} trailing words',
    'TOOL_CALL {"name": "x", "arguments": {"a": {"b": 1}}}',
    'TOOL_CALL {"name": "x", "arguments": {"body": "a { brace and \\"quote\\""}}',
    'nothing here at all',
    'TOOL_CALL {not json}',
    'TOOL_CALL {"arguments": {}}',
    'TOOL_CALL {"name": "x"}\nTOOL_CALL {"name": "y"}\n',
]


def old_calls(text):
    calls = []
    for raw in OLD.findall(text or ""):
        try:
            obj = json.loads(raw)
        except ValueError:
            continue
        if isinstance(obj, dict) and "name" in obj:
            calls.append({"name": str(obj.get("name")),
                          "arguments": obj.get("arguments") or {}})
    return calls


class LinearToolCallTests(unittest.TestCase):
    def test_the_pathological_answer_returns_quickly(self):
        text = "TOOL_CALL {" * 100000
        started = time.time()
        calls = oracles.parse_tool_calls(text)
        took = time.time() - started
        self.assertEqual(calls, [])
        self.assertLess(took, 2.0, "the tool-call scan took %.1f s on 1.1 MB of text" % took)

    def test_it_agrees_with_the_pattern_it_replaced(self):
        for sample in SAMPLES:
            self.assertEqual(oracles.parse_tool_calls(sample), old_calls(sample),
                             "the scan and the old pattern disagree on %r" % sample[:60])

    def test_the_page_agrees_with_the_cli(self):
        node = shutil.which("node") or shutil.which("nodejs")
        if not node:
            self.skipTest("node is not installed")
        script = ("const O=require('./oracle.js');"
                  "const cases=JSON.parse(process.argv[1]);"
                  "process.stdout.write(JSON.stringify(cases.map(t=>O.parseToolCalls(t))));")
        # the page's pattern ends at a line end and the CLI's at the end of the answer, so
        # a text holding two calls is the one case where they differ by design
        one_call = [s for s in SAMPLES if s.lower().count("tool_call") <= 1]
        out = subprocess.run([node, "-e", script, json.dumps(one_call)], cwd=ROOT,
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(json.loads(out.stdout),
                         [oracles.parse_tool_calls(s) for s in one_call])


if __name__ == "__main__":
    unittest.main()
