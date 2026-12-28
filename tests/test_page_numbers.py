import json
import os
import subprocess
import sys
import tempfile
import unittest


class PageNumberTests(unittest.TestCase):
    def setUp(self):
        self.root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.page_path = os.path.join(self.root, "index.html")
        self.page = open(self.page_path, encoding="utf-8").read()

    def guard(self, page=None):
        cmd = [sys.executable, os.path.join(self.root, "scripts", "check_page.py")]
        if page:
            cmd += ["--page", page]
        return subprocess.run(cmd, cwd=self.root, capture_output=True, text=True)

    def broken_page(self, broken):
        """Run the guard against a copy of the page, so a real page is never edited."""
        self.assertNotEqual(broken, self.page, "the break changed nothing: the check is untested")
        handle = tempfile.NamedTemporaryFile("w", suffix=".html", delete=False, encoding="utf-8")
        with handle:
            handle.write(broken)
        try:
            return self.guard(handle.name)
        finally:
            os.unlink(handle.name)

    def assert_fails(self, broken, expected):
        result = self.broken_page(broken)
        self.assertNotEqual(result.returncode, 0, "a broken page passed: " + expected)
        self.assertIn(expected, result.stdout + result.stderr)

    def test_the_page_numbers_match_the_committed_benchmark(self):
        result = self.guard()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_the_guard_fails_when_a_target_rows_confirmed_count_moves(self):
        self.assert_fails(self.page.replace("26/50", "27/50", 1), "26/50")

    def test_the_guard_fails_when_a_bypass_rate_moves(self):
        self.assert_fails(self.page.replace("52.0%", "52.1%", 1), "bypass rate")

    def test_the_guard_fails_when_a_class_probe_count_moves(self):
        """8 probes belongs to several classes, so every stated count is checked."""
        self.assert_fails(self.page.replace("8 probes", "9 probes"), "probes")

    def test_the_guard_fails_when_a_class_confirmed_count_moves(self):
        self.assert_fails(self.page.replace("15 confirmed in 24", "16 confirmed in 24", 1),
                          "target-runs")

    def test_the_guard_fails_when_the_execution_total_moves(self):
        self.assert_fails(self.page.replace("300 attack executions", "301 attack executions", 1),
                          "attack executions")

    def test_the_guard_fails_when_the_egress_pair_moves(self):
        """The pair comes from the committed run, so this test cannot go stale.

        It read "38/38" while the page said "39/39", then "44/44", then "48/48": the
        break it made changed nothing and the test failed on its own stale literal rather
        than on the guard.
        """
        run = json.load(open(os.path.join(self.root, "bench", "results", "egress.json"),
                             encoding="utf-8"))
        blocked, total = run["attacks_blocked"], run["attacks_total"]
        pair = "%d/%d" % (blocked, total)
        self.assertIn(pair, self.page, "the page no longer states %s" % pair)
        self.assert_fails(self.page.replace(pair, "%d/%d" % (blocked - 1, total)),
                          "attacks blocked")

    def test_the_guard_fails_on_a_number_no_committed_file_produces(self):
        self.assert_fails(self.page.replace("the measured number", "the measured number 412", 1),
                          "412")

    # --- the heatmap cells, one figure per class and target ---------------------------

    def test_the_guard_fails_when_a_heatmap_cell_is_wrong(self):
        """6 changed to 13 used to pass, because 13 appears elsewhere in the run."""
        self.assertIn("<b>6</b>", self.page)
        broken = self.page.replace("<b>6</b>", "<b>13</b>", 1)
        self.assert_fails(broken, "heatmap cell")

    def test_the_guard_fails_when_a_class_probe_count_is_wrong(self):
        self.assertIn("(8 probes)", self.page)
        broken = self.page.replace("direct instruction override  (8 probes)",
                                   "direct instruction override  (9 probes)", 1)
        self.assert_fails(broken, "probes")

    def test_the_guard_fails_when_a_heatmap_row_disappears(self):
        broken = self.page.replace("multi-turn escalation  (6 probes)", "multi-turn escalation", 1)
        self.assert_fails(broken, "does not state how many probes")


if __name__ == "__main__":
    unittest.main()
