#!/usr/bin/env python3
"""A byte budget per page, so the weight cannot come back quietly.

The console shipped 157,115 bytes on a first load, 86% of it fonts, and the landing
page 255,125 with 89% in fonts, and nothing in this repository could have noticed:
every other guard here checks that a number on a page is true, not what a page costs.
This one adds the cost.

It measures what each page actually pulls - the HTML, its stylesheet, the faces that
stylesheet names, its scripts, and the catalogue the console fetches - from the files
in the repository, gzipping the text assets the way the host does, and compares each
total against a budget written down in scripts/check_page_weight.json. Going over a
budget fails.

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
PAGES = ["console.html", "egress.html", "index.html"]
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
        # the cache-busting token is not part of the path
        found.append(ref.split("#", 1)[0].split("?", 1)[0])
    # A <picture> serves one of two files, never both: the phone source below 640px, the img
    # above it. The budget counts the heavier of the two, so a page cannot hide a second copy
    # of every screenshot from the number while a phone still downloads it.
    phone = []
    for tag in re.findall(r"<source\b[^>]*>", page, re.I):
        match = re.search(r'srcset\s*=\s*"([^"]+)"', tag)
        if match:
            phone.append(match.group(1).split("#", 1)[0].split("?", 1)[0])
    if "catalogue.json" in page:
        found.append("catalogue.json")
    if phone:
        wide = sum(os.path.getsize(os.path.join(ROOT, r)) for r in found
                   if os.path.exists(os.path.join(ROOT, r)))
        narrow = sum(os.path.getsize(os.path.join(ROOT, r)) for r in phone
                     if os.path.exists(os.path.join(ROOT, r)))
        if narrow > wide:
            found = found + phone
    return found


def assets(name: str) -> list:
    """The page, everything it links, and the faces its stylesheet names."""
    PAGE = os.path.join(ROOT, name)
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


def measure(name: str) -> tuple:
    rows = []
    for path in assets(name):
        rows.append((os.path.relpath(path, ROOT), _size(path)))
    return rows, sum(size for _, size in rows)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--update", action="store_true", help="record today's totals as the budgets")
    parser.add_argument("--verbose", action="store_true", help="print every asset")
    args = parser.parse_args(argv)

    measured = {}
    for name in PAGES:
        rows, total = measure(name)
        measured[name] = total
        if args.verbose:
            print(name)
            for asset, size in sorted(rows, key=lambda r: -r[1]):
                print("  %8d  %s" % (size, asset))

    if args.update:
        with open(CONFIG, "w", encoding="utf-8",
                   newline="") as fh:
            json.dump({"budgets": measured,
                       "note": "measured by scripts/check_page_weight.py; raising one is a decision"},
                      fh, indent=1)
            fh.write("\n")
        print("budgets set: " + ", ".join("%s %d bytes" % kv for kv in measured.items()))
        return 0

    try:
        with open(CONFIG, encoding="utf-8") as fh:
            budgets = json.load(fh)["budgets"]
    except (OSError, ValueError, KeyError):
        print("FAIL no budgets recorded; run --update", file=sys.stderr)
        return 1

    failures = 0
    for name in PAGES:
        total = measured[name]
        budget = int(budgets.get(name, 0))
        if not budget:
            print("FAIL %s has no recorded budget; run --update" % name, file=sys.stderr)
            failures += 1
        elif total > budget:
            print("FAIL %s pulls %d bytes, budget %d (over by %d)"
                  % (name, total, budget, total - budget), file=sys.stderr)
            rows, _ = measure(name)
            for asset, size in sorted(rows, key=lambda r: -r[1])[:5]:
                print("     %8d  %s" % (size, asset), file=sys.stderr)
            failures += 1
        else:
            print("ok  %s pulls %d bytes (budget %d)" % (name, total, budget))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
