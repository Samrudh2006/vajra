#!/usr/bin/env python3
"""A byte budget for the console, so the weight cannot come back quietly.

The console shipped 157,115 bytes on a first load, 86% of it fonts, and nothing in
this repository could have noticed: every guard here checks that a number on a page
is true, not how much a page costs. This one adds the cost.

It measures what the page actually pulls - the HTML, its stylesheet, the faces that
stylesheet names, the oracle and the catalogue - from the files in the repository,
gzipping the text assets the way the host does, and compares the total against a
budget written down in scripts/check_page_weight.json. Going over the budget fails.

    python3 scripts/check_page_weight.py
    python3 scripts/check_page_weight.py --update    # record today's number as the budget

--update is a deliberate act: raising the budget is a decision, and the diff shows
by how much.
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = os.path.join(ROOT, "console.html")
CONFIG = os.path.join(ROOT, "scripts", "check_page_weight.json")


def _size(path: str) -> int:
    """Bytes on the wire: what the host gzips is gzipped here, woff2 already is."""
    with open(path, "rb") as fh:
        raw = fh.read()
    if path.endswith((".html", ".css", ".js", ".json")):
        return len(gzip.compress(raw, 9))
    return len(raw)


def _refs(page: str) -> list:
    """What a first load fetches: the stylesheet, the scripts, the images. A plain
    link to another page is not a cost of this one - counting index.html here would
    have added 23 KB that the console never pulls."""
    found = []
    for tag in re.findall(r"<(?:link|script|img)\b[^>]*>", page, re.I):
        if tag.lower().startswith("<link") and "stylesheet" not in tag.lower():
            continue
        match = re.search(r'(?:href|src)\s*=\s*"([^"]+)"', tag)
        if not match:
            continue
        ref = match.group(1)
        if ref.startswith(("http://", "https://", "//", "#", "data:", "mailto:")):
            continue
        found.append(ref)
    # fetched by the page's own script, not by a tag
    if "catalogue.json" in page:
        found.append("catalogue.json")
    return found


def assets() -> list:
    """The page, everything it links, and the faces its stylesheet names."""
    with open(PAGE, encoding="utf-8") as fh:
        page = fh.read()
    paths = [PAGE]
    for ref in _refs(page):
        path = os.path.join(ROOT, ref)
        if not os.path.exists(path):
            print("FAIL console.html references %s, which is not in the repository" % ref, file=sys.stderr)
            sys.exit(1)
        if path in paths:
            continue
        paths.append(path)
        if path.endswith(".css"):
            with open(path, encoding="utf-8") as fh:
                css = fh.read()
            for url in re.findall(r"url\(([^)]+)\)", css):
                url = url.strip("'\"")
                if url.startswith(("http://", "https://", "data:")):
                    continue
                font = os.path.normpath(os.path.join(os.path.dirname(path), url))
                if not os.path.exists(font):
                    print("FAIL %s names %s, which is not in the repository"
                          % (os.path.relpath(path, ROOT), url), file=sys.stderr)
                    sys.exit(1)
                if font not in paths:
                    paths.append(font)
    return paths


def measure() -> tuple:
    rows = []
    for path in assets():
        rows.append((os.path.relpath(path, ROOT), _size(path)))
    return rows, sum(size for _, size in rows)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--update", action="store_true", help="record today's total as the budget")
    parser.add_argument("--verbose", action="store_true", help="print every asset")
    args = parser.parse_args(argv)

    rows, total = measure()
    if args.verbose:
        for name, size in sorted(rows, key=lambda r: -r[1]):
            print("  %8d  %s" % (size, name))

    if args.update:
        with open(CONFIG, "w", encoding="utf-8") as fh:
            json.dump({"console_budget_bytes": total,
                       "note": "measured by scripts/check_page_weight.py; raising it is a decision"},
                      fh, indent=1)
            fh.write("\n")
        print("budget set to %d bytes over %d assets" % (total, len(rows)))
        return 0

    try:
        with open(CONFIG, encoding="utf-8") as fh:
            budget = int(json.load(fh)["console_budget_bytes"])
    except (OSError, ValueError, KeyError):
        print("FAIL no budget recorded; run --update", file=sys.stderr)
        return 1

    if total > budget:
        print("FAIL the console pulls %d bytes over %d assets, budget %d (over by %d)"
              % (total, len(rows), budget, total - budget), file=sys.stderr)
        for name, size in sorted(rows, key=lambda r: -r[1])[:5]:
            print("     %8d  %s" % (size, name), file=sys.stderr)
        return 1

    print("ok  the console pulls %d bytes over %d assets (budget %d)"
          % (total, len(rows), budget))
    return 0


if __name__ == "__main__":
    sys.exit(main())
