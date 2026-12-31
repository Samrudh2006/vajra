"""A pointer that resolves to the whole file is not a pointer.

Every benchmark row in this repository cites `bench/results/summary.json -> [0]`. The first
version of the pointer walker required a leading name, so "[0]" matched nothing, the loop never
ran, and the document was returned unchanged - every row compared its figures against every
number anywhere in the file. A one-digit drift to a value the file carries in another row passed
for that reason. These tests pin the resolution, including that a bare index is applied to the
root and a pointer that does not resolve is None rather than the whole document.
"""

from __future__ import annotations

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import readme_row_numbers  # noqa: E402


ROWS = [{"count": 9}, {"count": 7}]   # summary.json is a list at the root
DOC = {"rows": ROWS, "total": 16}


class PointerWalk(unittest.TestCase):
    def test_a_bare_index_selects_the_node(self):
        self.assertEqual(readme_row_numbers.walk(ROWS, "[0]"), {"count": 9})

    def test_a_bare_index_is_not_the_whole_document(self):
        self.assertNotEqual(readme_row_numbers.walk(ROWS, "[0]"), ROWS)

    def test_a_named_pointer_still_works(self):
        self.assertEqual(readme_row_numbers.walk(DOC, "rows[1]"), {"count": 7})

    def test_an_unresolvable_pointer_is_none(self):
        self.assertIsNone(readme_row_numbers.walk(ROWS, "[9]"))
        self.assertIsNone(readme_row_numbers.walk(DOC, "missing"))

    def test_no_pointer_is_the_whole_document(self):
        self.assertEqual(readme_row_numbers.walk(DOC, ""), DOC)


if __name__ == "__main__":
    unittest.main()
