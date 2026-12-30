#!/usr/bin/env python3
"""vajra's palette has to be one palette, and it has to be readable.

Three pages carry the same colours by copying custom properties, and a colour changed on
one page and not the others is how a set starts to look like three projects. The pairs that
matter also have to clear WCAG AA for body text: a muted caption that measures 3.5:1 is a
caption half the readers skip.

    python3 scripts/check_palette.py
"""

from __future__ import annotations

import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGES = ["index.html", "console.html", "egress.html"]
# The README header is drawn, not styled: its colours are literal hex in an SVG, so it
# never inherited the set's palette and shipped a paper, an ink and an orange accent that
# appear on no page. It is held to the same set now.
HEADER = os.path.join("docs", "img", "vajra-header.svg")

# the pairs a reader actually reads: (foreground, background, what it is)
PAIRS = [
    ("--ink", "--paper", "body text on the ground"),
    ("--soft", "--paper", "secondary text on the ground"),
    ("--muted", "--paper", "captions and sources on the ground"),
    ("--accent", "--paper", "links and the accent on the ground"),
    ("--brick", "--paper", "a fired verdict on the ground"),
    ("--green", "--paper", "a clean verdict on the ground"),
    ("--ochre", "--paper", "section kickers on the ground"),
    ("--ink", "--card", "body text on a card"),
    ("--muted", "--card", "captions on a card"),
]

AA = 4.5


def _root_values(text):
    """The custom properties of the first :root block, which every page starts from."""
    block = re.search(r":root\{([^}]*)\}", text)
    if not block:
        return {}
    return dict(re.findall(r"(--[a-z0-9-]+):\s*(#[0-9a-fA-F]{3,8})", block.group(1)))


def _luminance(colour):
    colour = colour.lstrip("#")
    if len(colour) == 3:
        colour = "".join(c * 2 for c in colour)
    channels = [int(colour[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(a, b):
    high, low = max(_luminance(a), _luminance(b)), min(_luminance(a), _luminance(b))
    return (high + 0.05) / (low + 0.05)


FILL_CELL = re.compile(r"background:rgba\(\s*([0-9.]+)\s*,\s*([0-9.]+)\s*,\s*([0-9.]+)\s*,"
                       r"\s*([0-9.]+)\s*\);color:(#[0-9a-fA-F]{6}|inherit)")


def _hex_rgb(colour):
    colour = colour.lstrip("#")
    if len(colour) == 3:
        colour = "".join(c * 2 for c in colour)
    return tuple(int(colour[i:i + 2], 16) for i in (0, 2, 4))


def _over(fill, alpha, ground):
    """A translucent fill painted on a ground, as the reader sees it."""
    return tuple(round(alpha * f + (1 - alpha) * g) for f, g in zip(fill, ground))


def _rgb_hex(rgb):
    return "#%02x%02x%02x" % rgb


def fill_pairs(text, card):
    """Every text colour painted on a translucent fill, against that fill composited.

    The declared pairs above cannot see this one: the attack-class matrix painted white on
    rgba(110,31,54,0.58) over the card, measured 4.20:1, and every declared pair still passed.
    This reads the inline fills and composites each over the card it sits on.
    """
    ground = _hex_rgb(card)
    seen, pairs = {}, []
    for fill_r, fill_g, fill_b, alpha, colour in FILL_CELL.findall(text):
        fill = (round(float(fill_r)), round(float(fill_g)), round(float(fill_b)))
        painted = _over(fill, float(alpha), ground)
        if colour == "inherit":
            continue
        key = (painted, colour.lower())
        if key in seen:
            continue
        seen[key] = 1
        pairs.append((colour, _rgb_hex(painted), contrast(colour, _rgb_hex(painted)),
                      "rgba(%d,%d,%d,%s)" % (fill[0], fill[1], fill[2], alpha)))
    return pairs


def header_pairs(svg):
    """(text, foreground, background, ratio) for every text node in the drawing.

    The background is the last rectangle drawn before the text that contains its start
    point, which is how an SVG stacks: later shapes sit on earlier ones. A text node that
    no rectangle covers is read against the canvas, which is the first rectangle.
    """
    rects, pairs = [], []
    for match in re.finditer(r"<(rect|text)\b([^>]*)>", svg):
        tag, attrs = match.group(1), match.group(2)
        fill = re.search(r'fill="(#[0-9a-fA-F]{3,8})"', attrs)
        if not fill:
            continue
        def number(name):
            found = re.search(r'%s="([-0-9.]+)"' % name, attrs)
            return float(found.group(1)) if found else 0.0
        if tag == "rect":
            rects.append((number("x"), number("y"), number("width"), number("height"),
                          fill.group(1)))
            continue
        x, y = number("x"), number("y")
        background = None
        for rx, ry, width, height, colour in reversed(rects):
            if rx <= x <= rx + width and ry <= y <= ry + height:
                background = colour
                break
        if background is None:
            continue
        body = re.sub(r"<[^>]+>", "", svg[match.end():match.end() + 120]).split("<")[0].strip()
        pairs.append((body[:28], fill.group(1), background, contrast(fill.group(1), background)))
    return pairs


def main(argv=None) -> int:
    palettes = {}
    for page in PAGES:
        with open(os.path.join(ROOT, page), encoding="utf-8") as fh:
            palettes[page] = _root_values(fh.read())

    problems = []
    base = palettes[PAGES[0]]
    if not base:
        print("FAIL no :root palette found in %s" % PAGES[0], file=sys.stderr)
        return 1

    for page, values in palettes.items():
        if not values:
            problems.append("%s has no :root palette" % page)
            continue
        for name, colour in base.items():
            if name in values and values[name].lower() != colour.lower():
                problems.append("%s sets %s to %s, the set's palette says %s"
                                % (page, name, values[name], colour))

    for fg, bg, what in PAIRS:
        if fg not in base or bg not in base:
            problems.append("the palette no longer defines %s or %s for %r" % (fg, bg, what))
            continue
        ratio = contrast(base[fg], base[bg])
        if ratio < AA:
            problems.append("%s measures %.2f:1, under %.1f:1 (%s on %s)"
                            % (what, ratio, AA, base[fg], base[bg]))

    fills_checked = 0
    lowest_fill = None
    for page in PAGES:
        with open(os.path.join(ROOT, page), encoding="utf-8") as fh:
            text = fh.read()
        if "--line" not in base:
            break
        # These fills sit inside the matrix, whose own background is --line; the browser
        # composited them to rgb(226,217,206), which is --line, not the lighter --card.
        for colour, painted, ratio, fill in fill_pairs(text, base["--line"]):
            fills_checked += 1
            if lowest_fill is None or ratio < lowest_fill[0]:
                lowest_fill = (ratio, page, colour, painted, fill)
            if ratio < AA:
                problems.append("%s paints %s on %s (composited from %s over --line), %.2f:1, "
                                "under %.1f:1" % (page, colour, painted, fill, ratio, AA))

    # The page carries a second palette, selected by html[data-theme="dark"]. It was styled,
    # reachable only through devtools, and measured by nothing: a dark palette nobody can reach
    # and nobody measures is two faults. It is reachable now (a button with aria-pressed in
    # step, and the system preference when no choice is stored), so it is measured here, pair
    # by pair, against the same list.
    dark = dict(base)
    dark_note = ""
    dark_pages = 0
    for _page in PAGES:
        with open(os.path.join(ROOT, _page), encoding="utf-8") as _fh:
            _text = _fh.read()
        if 'id="sys-theme"' in _text and 'html[data-theme="dark"]' in _text:
            dark_pages += 1
    with open(os.path.join(ROOT, PAGES[0]), encoding="utf-8") as fh:
        page_text = fh.read()
    block = re.search(r'html\[data-theme="dark"\]\{([^}]*)\}', page_text)
    if block:
        dark.update(dict(re.findall(r"(--[a-z0-9-]+):\s*(#[0-9a-fA-F]{3,8})", block.group(1))))
        dark_ratios = []
        for fg, bg, what in PAIRS:
            if fg not in dark or bg not in dark:
                problems.append("the dark palette no longer defines %s or %s for %r"
                                % (fg, bg, what))
                continue
            ratio = contrast(dark[fg], dark[bg])
            dark_ratios.append(ratio)
            if ratio < AA:
                problems.append("dark theme: %s measures %.2f:1, under %.1f:1 (%s on %s)"
                                % (what, ratio, AA, dark[fg], dark[bg]))
        if dark_ratios:
            dark_note = (", and the dark theme's %d pair(s) on %d page(s) at %.2f:1 or better"
                         % (len(dark_ratios), dark_pages, min(dark_ratios)))
    else:
        problems.append("the page declares no dark palette, so the theme button switches to a "
                        "palette that does not exist")

    # A palette a visitor cannot reach is not a feature. The control has to be on the page,
    # say which state it is in, and the page has to read the stored choice before first paint
    # and fall back to the system preference when there is none.
    if 'id="sys-theme"' not in page_text:
        problems.append("index.html has no theme control, so the dark palette is unreachable")
    if 'aria-pressed' not in page_text:
        problems.append("the theme control never states its pressed state")
    if 'prefers-color-scheme: dark' not in page_text.split("</head>")[0]:
        problems.append("the page never reads the system colour preference before first paint")
    if 'localStorage.setItem("theme"' not in page_text:
        problems.append("the theme control does not store the choice it made")

    header_path = os.path.join(ROOT, HEADER)
    if os.path.exists(header_path):
        with open(header_path, encoding="utf-8") as fh:
            header = fh.read()
        drawn = set(re.findall(r"#[0-9a-fA-F]{6}", header))
        declared = {colour.lower() for colour in base.values()}
        for colour in sorted(drawn):
            if colour.lower() not in declared:
                problems.append("%s draws %s, which no page declares: the header is the "
                                "first thing a reader sees and it is not on the set's palette"
                                % (HEADER, colour))
        # Being on the palette is not the same as being readable. Each text node is read
        # against the rectangle it is drawn inside, so the pair measured is the pair a
        # reader sees - the accent numeral on its card, not the accent on some other ground.
        for drawn_text, fg, bg, ratio in header_pairs(header):
            if ratio < AA:
                problems.append("%s draws %r in %s on %s, %.2f:1, under %.1f:1"
                                % (HEADER, drawn_text, fg, bg, ratio, AA))

    # Every page a visitor can reach carries the same dark palette, because the choice is
    # stored under one key and follows them from page to page. The landing page had it and the
    # other two did not: a visitor who picked dark was handed a light console. A page with the
    # button and no palette switches to nothing, and a palette that drifts from the landing
    # page's is a different theme under the same name - both are failures here.
    with open(os.path.join(ROOT, PAGES[0]), encoding="utf-8") as fh:
        home_text = fh.read()
    home_block = re.search(r'html\[data-theme="dark"\]\{([^}]*)\}', home_text)
    home_dark = dict(re.findall(r"(--[a-z0-9-]+):\s*(#[0-9a-fA-F]{3,8})", home_block.group(1))) \
        if home_block else {}
    for page in PAGES:
        with open(os.path.join(ROOT, page), encoding="utf-8") as fh:
            text = fh.read()
        has_button = 'id="sys-theme"' in text
        page_block = re.search(r'html\[data-theme="dark"\]\{([^}]*)\}', text)
        if not has_button and not page_block:
            continue
        if has_button and not page_block:
            problems.append("%s has the theme button and no dark palette, so the button "
                            "switches to nothing" % page)
            continue
        if page_block and not has_button:
            problems.append("%s carries a dark palette with no way to reach it" % page)
            continue
        own = dict(re.findall(r"(--[a-z0-9-]+):\s*(#[0-9a-fA-F]{3,8})", page_block.group(1)))
        for name, colour in home_dark.items():
            if name in own and own[name].lower() != colour.lower():
                problems.append("%s sets the dark %s to %s, the landing page says %s"
                                % (page, name, own[name], colour))
        if len(own) < len(home_dark):
            missing = sorted(set(home_dark) - set(own))
            problems.append("%s's dark palette is missing %s" % (page, ", ".join(missing[:3])))
        merged = dict(base)
        merged.update(own)
        for fg, bg, what in PAIRS:
            if fg not in merged or bg not in merged:
                continue
            ratio = contrast(merged[fg], merged[bg])
            if ratio < AA:
                problems.append("%s dark: %s measures %.2f:1, under %.1f:1 (%s on %s)"
                                % (page, what, ratio, AA, merged[fg], merged[bg]))

    if problems:
        for problem in problems:
            print("FAIL " + problem, file=sys.stderr)
        return 1

    lowest = min(contrast(base[fg], base[bg]) for fg, bg, _ in PAIRS
                 if fg in base and bg in base)
    header_note = ""
    if os.path.exists(os.path.join(ROOT, HEADER)):
        with open(os.path.join(ROOT, HEADER), encoding="utf-8") as fh:
            drawn = header_pairs(fh.read())
        if drawn:
            header_note = (", and the README header's %d text node(s) at %.2f:1 or better"
                           % (len(drawn), min(ratio for _, _, _, ratio in drawn)))
    fill_note = ""
    if fills_checked:
        fill_note = (", and %d text-on-translucent-fill pair(s) at %.2f:1 or better"
                     % (fills_checked, lowest_fill[0]))
    print("ok  one palette across %d pages, every text pair at or above %.1f:1 "
          "(lowest %.2f:1)%s%s%s" % (len(PAGES), AA, lowest, fill_note, header_note,
                                     dark_note))
    return 0


if __name__ == "__main__":
    sys.exit(main())
