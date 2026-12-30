#!/usr/bin/env python3
"""Every character a page shows must be in the font files that page loads.

The subsets in fonts/subset/ are cut by hand with pyftsubset, and a hand-cut subset
has one failure mode that no other guard here can see: a character the page shows
but the file does not carry renders in the browser's fallback face, which looks
almost right and is wrong. It only appears when someone edits the copy.

This reads each page's own text, resolves the stylesheet it loads and the faces that
stylesheet names, and checks the union of their character maps covers every
character the page displays. It also prints the coverage, so a page that stops being
scanned shows up as a number rather than as a pass.

    python3 scripts/check_font_coverage.py
"""

from __future__ import annotations

import html
import os
import re
import sys

# fontTools needs brotli to read a woff2. Where it is not installed this guard cannot read the
# subsets at all, and it used to die with an ImportError that every run printed as a FAIL - a
# red line I had learned to ignore, which is the worst state a check can be in. It says
# "unverified" and exits 3 now, and check_all counts those separately from passes and failures.
try:
    from fontTools.ttLib import TTFont
except ImportError as _exc:  # pragma: no cover - depends on the machine
    print("unverified: %s - this guard cannot read the woff2 subsets here, so the fonts were "
          "not checked (install fontTools with brotli to run it)" % _exc, file=sys.stderr)
    sys.exit(3)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGES = ["index.html", "console.html"]

# Characters a page shows that none of its own faces carry, and that have never come
# from one. Written down rather than skipped, so a new gap is still a failure.
ALLOWED = {
    0x25D1: "the theme-toggle glyph; no face this page loads has ever carried it, so it comes from the system font by design",
    0x2192: "the arrow in the call-to-action links; the Archivo subset is cut to ASCII, Latin-1 and "
             "general punctuation, and the source font is not in this repository, so re-cutting it "
             "is not a change this repository can make - the arrow renders in system-ui, which is "
             "the same shape at the same weight",
}


def visible_text(page: str) -> str:
    page = re.sub(r"<script\b.*?</script>", " ", page, flags=re.S | re.I)
    page = re.sub(r"<style\b.*?</style>", " ", page, flags=re.S | re.I)
    page = re.sub(r"<[^>]+>", " ", page)
    return html.unescape(page)


def fonts_for(page_path: str) -> list:
    """The font files the page's stylesheets name, resolved from disk."""
    with open(page_path, encoding="utf-8") as fh:
        page = fh.read()
    found = []
    for sheet in re.findall(r'<link[^>]+rel="stylesheet"[^>]+href="([^"]+)"', page, re.I):
        sheet = sheet.split("#", 1)[0].split("?", 1)[0]
        path = os.path.join(ROOT, sheet)
        if not os.path.exists(path):
            print("FAIL %s loads %s, which is not in the repository"
                  % (os.path.relpath(page_path, ROOT), sheet), file=sys.stderr)
            sys.exit(1)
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
            if font not in found:
                found.append(font)
    return found


def covered(paths: list) -> set:
    chars = set()
    for path in paths:
        font = TTFont(path, fontNumber=0)
        for table in font["cmap"].tables:
            chars.update(table.cmap.keys())
    return chars


def main(argv=None) -> int:
    problems = []
    examined = 0
    characters = set()
    for name in PAGES:
        path = os.path.join(ROOT, name)
        if not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as fh:
            text = visible_text(fh.read())
        fonts = fonts_for(path)
        if not fonts:
            problems.append("%s loads no font of its own, so its subsets were not checked" % name)
            continue
        try:
            have = covered(fonts)
        except ImportError as exc:
            # fontTools imports fine without brotli and only fails when it opens a woff2, so the
            # import guard above is not enough: this is where the machine says it cannot read.
            print("unverified: %s - this guard cannot read the woff2 subsets here, so the fonts "
                  "were not checked (install brotli to run it)" % exc, file=sys.stderr)
            return 3
        wanted = {ord(ch) for ch in text if not ch.isspace()}
        examined += 1
        characters |= wanted
        missing = sorted(wanted - have - set(ALLOWED))
        if missing:
            problems.append("%s shows %d character(s) its fonts do not carry: %s"
                            % (name, len(missing),
                               ", ".join("U+%04X %r" % (c, chr(c)) for c in missing[:8])))
        print("%-13s %5d characters shown, %d font files, %d uncovered, %d allowed from the system font"
              % (name, len(wanted), len(fonts), len(missing),
                 len(wanted & set(ALLOWED))))

    if problems:
        for p in problems:
            print("FAIL " + p, file=sys.stderr)
        print("add the missing characters to the subset, or use a face that carries them",
              file=sys.stderr)
        return 1
    if not examined:
        # A guard that read no page has not checked anything. It used to print ok for a tree with
        # no pages in it, which is the one green a reader cannot tell from a real one.
        print("FAIL no page was found to check (%s), so this is not a pass"
              % ", ".join(PAGES), file=sys.stderr)
        return 1
    print("ok  %d page(s), %d distinct character(s): each is in the fonts its page loads"
          % (examined, len(characters)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
