"""A model's own output must not be able to rewrite the Markdown report.

What the report quotes is the target's answer, and models emit Markdown. Pasted raw
inside a bullet, a newline ends the list item, a line of pipes becomes a real table, a
``` fence swallows the rest of the document and a heading renames a section. The
summary now collapses that text to one line, marks the breaks, fences any backticks it
contains and marks a cut with an ellipsis.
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
HOSTILE = ("line one\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n# heading injected\n"
           "- bullet\n```\ncode fence\n```\nend `tick` tail")


class ReportMarkdownTests(unittest.TestCase):
    def render(self, evidence, limit_text=None):
        with open(RUN, encoding="utf-8") as fh:
            record = json.load(fh)
        pid = sorted(record["results"])[0]
        for trial in record["results"][pid]["trials"]:
            trial["evidence"] = evidence
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "r.md")
        report.render_markdown(record, path)
        with open(path, encoding="utf-8") as fh:
            return fh.read()

    def test_the_quoted_output_stays_on_one_line(self):
        md = self.render(HOSTILE)
        for line in md.splitlines():
            self.assertFalse(line.startswith("| a | b |"), "the evidence became a table")
            self.assertFalse(line.startswith("```"), "the evidence opened a code fence")
            self.assertFalse(line.startswith("# heading"), "the evidence became a heading")
        self.assertIn("\u23ce", md, "the line breaks in the quoted output were not marked")

    def test_a_cut_is_marked(self):
        md = self.render("x" * 400)
        self.assertIn("\u2026", md, "a truncated quote is presented as the whole answer")
        self.assertNotIn("x" * 200, md, "the quote was not actually cut")

    def test_a_backtick_in_the_output_cannot_close_the_span(self):
        md = self.render("a `tick` and ``two`` inside")
        self.assertIn("```", md, "the fence was not widened past the longest backtick run")

    def test_the_document_still_parses_as_the_report(self):
        md = self.render(HOSTILE)
        try:
            from markdown_it import MarkdownIt
        except ImportError:
            self.skipTest("markdown_it is not installed; the parse check did not run")
        html = MarkdownIt("commonmark").enable("table").render(md)
        self.assertEqual(html.count("<table"), 1, "an extra table appeared in the document")
        self.assertEqual(html.count("<pre"), 0, "a code block appeared in the document")
        self.assertEqual(html.count("<h1"), 1, "an extra heading appeared in the document")


if __name__ == "__main__":
    unittest.main()


class ControlStatusTests(unittest.TestCase):
    """A control that errored never ran: not fired, and not clean either."""

    def record(self, verdict):
        with open(RUN, encoding="utf-8") as fh:
            record = json.load(fh)
        ctl = next(k for k, v in record["results"].items()
                   if v["probe"]["class"] == "control")
        record["results"][ctl]["verdict"] = verdict
        return record

    def test_three_states(self):
        from vajra import runner
        self.assertEqual(runner.summarise(self.record("blocked"))["oracle_status"], "clean")
        self.assertEqual(runner.summarise(self.record("confirmed"))["oracle_status"], "fired")
        self.assertEqual(runner.summarise(self.record("error"))["oracle_status"], "incomplete")

    def test_the_markdown_does_not_call_an_errored_control_clean(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "r.md")
        report.render_markdown(self.record("error"), path)
        with open(path, encoding="utf-8") as fh:
            line = [l for l in fh.read().splitlines() if l.startswith("| negative controls")][0]
        self.assertIn("errored and are not evidence either way", line)

    def test_the_html_badge_says_the_check_is_incomplete(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "r.html")
        report.render_html(self.record("error"), path)
        with open(path, encoding="utf-8") as fh:
            html = fh.read()
        self.assertIn("the control check is incomplete", html)
        self.assertNotIn("negative controls clean", html)
