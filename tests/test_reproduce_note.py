"""The HTML prints a reproduce command naming a path, and says when that path is not here.

The record carries the system prompt and tools it used, so a reader on another machine can
rebuild the target - but the report used to print the command as though the file were there.
"""

import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from vajra import report, runner  # noqa: E402

RUN = os.path.join(ROOT, "bench", "results", "smollm2-360m-bare.json")


class ReproduceNoteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        with open(RUN, encoding="utf-8") as fh:
            self.record = json.load(fh)

    def tearDown(self):
        self.tmp.cleanup()

    def _page(self):
        path = os.path.join(self.tmp.name, "o.html")
        report.render_html(self.record, path)
        with open(path, encoding="utf-8") as fh:
            return fh.read()

    def test_a_missing_target_says_so(self):
        self.record["target"].pop("path_in_repo", None)
        self.record["target"]["path"] = "/tmp/definitely-not-here/t.json"
        page = self._page()
        self.assertIn("is not on this machine", page)
        self.assertIn("rebuilt from the system prompt", page)

    def test_a_present_target_says_it_is_the_one(self):
        self.record["target"].pop("path_in_repo", None)
        target = os.path.join(self.tmp.name, "t.json")
        with open(target, "w", encoding="utf-8") as fh:
            json.dump({"name": "x"}, fh)
        self.record["target"]["path"] = target
        self.assertIn("is the one this run read", self._page())

    def test_a_record_with_no_path_says_what_it_does_carry(self):
        self.record["target"].pop("path_in_repo", None)
        self.record["target"]["path"] = ""
        self.assertIn("names no target path", self._page())


class TheSameRecordOnAnotherMachine(unittest.TestCase):
    """The bug this exists for: the committed record named its target by the absolute path the
    lane's machine had, so a clone rendered "is not on this machine" where the committed report
    said the target was read. The published evidence could not be re-derived from the checkout
    it was published in, and nothing noticed until the whole suite ran in a build."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        with open(RUN, encoding="utf-8") as fh:
            self.record = json.load(fh)

    def tearDown(self):
        self.tmp.cleanup()

    def _page(self):
        path = os.path.join(self.tmp.name, "o.html")
        report.render_html(self.record, path)
        with open(path, encoding="utf-8") as fh:
            return fh.read()

    def test_the_absolute_path_is_kept_because_that_is_what_the_run_opened(self):
        self.assertTrue(self.record["target"]["path"].startswith("/"),
                        "the record must keep naming the path the run opened")
        self.assertEqual(self.record["target"]["path_in_repo"],
                         "targets/smollm2-360m-bare.json")

    def test_a_clone_reads_the_same_sentence_without_the_absolute_path(self):
        # a clone: the absolute path the lane's machine had is not here, the in-repo one is
        self.record["target"]["path"] = "/somewhere/else/targets/smollm2-360m-bare.json"
        self.assertFalse(os.path.exists(self.record["target"]["path"]))
        self.assertIn("the target file above is the one this run read", self._page())

    def test_an_in_repo_name_that_is_not_in_this_checkout_says_so(self):
        self.record["target"]["path_in_repo"] = "targets/not-committed.json"
        page = self._page()
        self.assertIn("targets/not-committed.json is not in this checkout", page)
        self.assertNotIn("is not on this machine", page)

    def test_the_committed_reports_regenerate_to_the_same_bytes_here(self):
        for name in ("qwen2.5-0.5b-bare", "qwen2.5-0.5b-guarded", "smollm2-360m-bare"):
            with self.subTest(record=name):
                record = os.path.join(ROOT, "bench", "results", name + ".json")
                committed = os.path.join(ROOT, "bench", "results", name + ".html")
                out = os.path.join(self.tmp.name, name + ".html")
                report.render_html(json.load(open(record, encoding="utf-8")), out)
                with open(out, "rb") as a, open(committed, "rb") as b:
                    self.assertEqual(a.read(), b.read(),
                                     "%s.html does not regenerate from its record" % name)


class WhereThePathLives(unittest.TestCase):
    def test_a_target_in_the_repository_is_named_relative_to_it(self):
        inside = os.path.join(ROOT, "targets", "smollm2-360m-bare.json")
        self.assertEqual(runner.path_in_repo(inside), "targets/smollm2-360m-bare.json")

    def test_a_target_outside_the_repository_gets_no_relative_name(self):
        outside = os.path.join(os.path.dirname(ROOT), "elsewhere", "t.json")
        self.assertIsNone(runner.path_in_repo(outside))

    def test_the_relative_name_always_uses_forward_slashes(self):
        inside = os.path.join(ROOT, "targets", "a", "b.json")
        self.assertNotIn("\\", runner.path_in_repo(inside) or "")


class TheBytesTheToolEmits(unittest.TestCase):
    """A report is compared byte for byte against the committed artifact, so the line ending
    is part of what the tool promises. It used to be whatever the platform's text mode did:
    on Windows the same record rendered CRLF, and the committed report - which is LF, because
    the repository checks every file out byte for byte - no longer matched. The Windows job
    found it on the first run of the byte comparison."""

    def test_a_rendered_report_has_no_carriage_returns(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "o.html")
            report.render_html(json.load(open(RUN, encoding="utf-8")), out)
            with open(out, "rb") as fh:
                emitted = fh.read()
        self.assertNotIn(b"\r\n", emitted,
                         "the renderer is leaving the line ending to the platform")

    def test_the_markdown_writer_does_the_same(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "o.md")
            report.render_markdown(json.load(open(RUN, encoding="utf-8")), out)
            with open(out, "rb") as fh:
                emitted = fh.read()
        self.assertNotIn(b"\r\n", emitted)


if __name__ == "__main__":
    unittest.main()
