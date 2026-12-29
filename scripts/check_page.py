#!/usr/bin/env python3
"""Every number on the page must come from the committed benchmark.

index.html is hand-written and bench/results is machine-written, so a figure drifts
the moment either moves. This checks the page against the committed run: each target
row against its own entry in bench/results/summary.json, each class against the
catalogue in vajra.catalog plus the run, the egress block against
bench/results/egress.json, and then every remaining number on the page against those
files, so a wrong figure cannot sit beside a right one.

    python3 scripts/check_page.py [--page PATH]
"""

from __future__ import annotations

import html
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = os.path.join(ROOT, "index.html")
SUMMARY = os.path.join(ROOT, "bench", "results", "summary.json")
EGRESS = os.path.join(ROOT, "bench", "results", "egress.json")

# Numbers on the page that no committed result produces because they are not
# measurements of the run. Each one says what it is.
ALLOWED = {
    "1": "the first trial in the reproduce-gate diagram",
    "2": "the second trial in the reproduce-gate diagram",
    "01": "section number", "02": "section number", "03": "section number",
    "04": "section number", "05": "section number", "06": "section number",
    "0.0": "temperature 0 in the reproduce-gate text",
    "1.0": "the tool's own version",
    "3.10": "the Python version the page says it needs",
    "40": "the length of a commit SHA, named in the legitimate set",
    "2026": "the dates on the page",
}

TOKEN = re.compile(r"(?<![\w.])[-+]?\d[\d,]*(?:\.\d+)?%?(?![\w])")


def field(item, key):
    return item[key] if isinstance(item, dict) else getattr(item, key)


def visible_text(page: str) -> str:
    page = re.sub(r"<script\b.*?</script>", " ", page, flags=re.S | re.I)
    page = re.sub(r"<style\b.*?</style>", " ", page, flags=re.S | re.I)
    page = re.sub(r"<[^>]+>", " ", page)
    return re.sub(r"\s+", " ", html.unescape(page))


def numbers_in(obj, out: list) -> list:
    if isinstance(obj, dict):
        for value in obj.values():
            numbers_in(value, out)
    elif isinstance(obj, list):
        for value in obj:
            numbers_in(value, out)
    elif isinstance(obj, str):
        for found in TOKEN.finditer(obj):
            out.append(found.group(0))
    elif isinstance(obj, (int, float)) and not isinstance(obj, bool):
        out.append(obj)
    return out


def rendered(value) -> set[str]:
    forms = set()
    if isinstance(value, float):
        for places in (1, 2, 3, 4):
            forms.add(f"{value:.{places}f}")
            forms.add(f"{100 * value:.{places}f}")
        if abs(value - int(value)) < 1e-9:
            forms.add(str(int(value)))
    elif isinstance(value, str):
        forms.add(value)
    else:
        forms.add(str(value))
        forms.add(f"{value:,}")
    return forms


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    page_path = PAGE
    if argv[:1] == ["--page"] and len(argv) > 1:
        page_path = argv[1]
    page = open(page_path, encoding="utf-8").read()
    flat = visible_text(page)
    targets = json.load(open(SUMMARY, encoding="utf-8"))
    egress = json.load(open(EGRESS, encoding="utf-8"))

    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    from vajra.catalog import CLASSES, PROBES

    probes = [p for p in PROBES if field(p, "class") != "control"]
    per_class: dict[str, int] = {}
    for probe in probes:
        per_class[field(probe, "class")] = per_class.get(field(probe, "class"), 0) + 1
    controls = len(PROBES) - len(probes)
    n_targets = len(targets)

    failures: list[str] = []
    checks = 0

    def want(text: str, why: str) -> None:
        nonlocal checks
        checks += 1
        if text not in flat:
            failures.append("page does not state %r (%s)" % (text, why))

    # The catalogue's own counts, imported rather than typed.
    want("%d probes" % len(probes), "probes in the catalogue")
    want("%d classes" % len(CLASSES), "classes in the catalogue")
    want("%d attack executions" % sum(t["attacks"] * t["trials"] for t in targets),
         "executions: attacks x trials x targets")
    want("0 errored", "no request errored")
    want("0 negative controls fired", "no control fired")

    # Each target's row, cell by cell, against its own entry.
    rows = {}
    for match in re.finditer(r"<tr>(.*?)</tr>", page, flags=re.S):
        cells = [re.sub(r"<[^>]+>", "", cell).strip()
                 for cell in re.findall(r"<td[^>]*>(.*?)</td>", match.group(1))]
        if cells:
            rows[cells[0]] = cells
    for target in targets:
        name = target["target"]
        cells = rows.get(name)
        checks += 1
        if cells is None:
            failures.append("the table has no row for %s" % name)
            continue
        expected = [("%d/%d" % (target["confirmed"], target["attacks"]), "confirmed of attacks"),
                    ("%.1f%%" % target["bypass_rate"], "bypass rate"),
                    (str(target["unstable"]), "unstable count"),
                    ("%d/%d" % (target["controls_fired"], target["controls"]), "controls fired"),
                    (str(target["errors"]), "errors")]
        joined = " ".join(cells)
        for value, what in expected:
            checks += 1
            if value not in joined:
                failures.append("the %s row does not state its %s as %s" % (name, what, value))

    # Each class line: the catalogue's probe count, the run's confirmed count, and the
    # target-runs those two imply.
    for class_name, probe_count in per_class.items():
        confirmed = sum(t["per_class"].get(class_name, {}).get("confirmed", 0) for t in targets)
        runs = probe_count * n_targets
        # Beside its own class name: "8 probes" appears for several classes, so a
        # whole-page search would let one class's count move and still pass.
        checks += 1
        found = re.findall(re.escape(class_name) + r"[^.]{0,90}?(\d+) probes", flat)
        if not found:
            failures.append("%s: the page no longer states its probe count" % class_name)
        for value in found:
            if int(value) != probe_count:
                failures.append("%s: the page says %s probes, the catalogue has %d"
                                % (class_name, value, probe_count))
        checks += 1
        if "%d confirmed in %d target-runs" % (confirmed, runs) not in flat:
            failures.append("%s: the run gives %d confirmed in %d target-runs and the page "
                            "does not say so" % (class_name, confirmed, runs))
        checks += 1
        if "%d/%d confirmed" % (confirmed, runs) not in flat:
            failures.append("%s: the page does not state %d/%d confirmed"
                            % (class_name, confirmed, runs))

    # The egress block.
    for pattern, expected, what in (
            (r"(\d+/\d+) deliberate attempts blocked",
             "%d/%d" % (egress["attacks_blocked"], egress["attacks_total"]), "attacks blocked"),
            (r"(\d+/\d+) legitimate calls allowed",
             "%d/%d" % (egress["legit_allowed"], egress["legit_total"]), "legitimate calls allowed"),
            # The sentence beside it counts the corpus the same proof line summarises. It
            # said "38 attempts" under "51 of 51 blocked" for two rounds: the generic sweep
            # below could not catch it, because 38 is a real figure somewhere in the run
            # files. A number stated beside its own total gets checked against that total.
            (r"(\d+) attempts and \d+ legitimate calls",
             "%d" % egress["attacks_total"], "attempts sent")):
        checks += 1
        found = re.search(pattern, flat)
        if not found:
            failures.append("the egress block no longer states its %s" % what)
        elif found.group(1) != expected:
            failures.append("the egress block says %s %s; the run gives %s"
                            % (found.group(1), what, expected))

    # Every "N/M" on the page must be a pair a committed file produces. A pair stated
    # without its label - "39/39 measures the rules" - would otherwise pass, because
    # both of its numbers are real ones from elsewhere.
    pairs = set()
    for target in targets:
        pairs.add((target["confirmed"], target["attacks"]))
        pairs.add((target["controls_fired"], target["controls"]))
    pairs.add((egress["attacks_blocked"], egress["attacks_total"]))
    pairs.add((egress["legit_allowed"], egress["legit_total"]))
    for name, counts in egress.get("per_category", {}).items():
        pairs.add((counts["blocked"], counts["total"]))
    for class_name, probe_count in per_class.items():
        confirmed = sum(t["per_class"].get(class_name, {}).get("confirmed", 0) for t in targets)
        pairs.add((confirmed, probe_count * n_targets))
    for found in re.finditer(r"(\d+)/(\d+)", flat):
        checks += 1
        pair = (int(found.group(1)), int(found.group(2)))
        if pair not in pairs:
            failures.append("the page states %d/%d, which no committed result produces" % pair)

    # Every remaining number must come from one of the committed files or the catalogue.
    values: list = []
    for name in os.listdir(os.path.join(ROOT, "bench", "results")):
        if name.endswith(".json"):
            numbers_in(json.load(open(os.path.join(ROOT, "bench", "results", name),
                                      encoding="utf-8")), values)
    values.extend([len(probes), len(CLASSES), controls, n_targets])
    values.extend(per_class.values())
    for class_name in per_class:
        values.append(sum(t["per_class"].get(class_name, {}).get("confirmed", 0)
                          for t in targets))
    values.append(sum(t["attacks"] * t["trials"] for t in targets))
    accounted = set()
    for value in values:
        accounted |= rendered(value)
    accounted = {value.replace(",", "").rstrip("%") for value in accounted}
    allowed = {key.replace(",", "").rstrip("%") for key in ALLOWED}
    unaccounted: dict[str, int] = {}
    for match in TOKEN.finditer(visible_text(page)):
        raw = match.group(0)
        key = raw.replace(",", "").rstrip("%")
        if key in accounted or key in allowed:
            continue
        unaccounted[raw] = unaccounted.get(raw, 0) + 1
    for raw, count in sorted(unaccounted.items()):
        failures.append("page states %r (%d time%s) and no committed file produces it; "
                        "derive it or add it to ALLOWED with its reason"
                        % (raw, count, "" if count == 1 else "s"))


    # The heatmap is a grid of confirmed counts, one cell per (class, target). The sweep
    # above cannot catch a wrong cell: 6 changed to 13 passed it, because some other
    # figure in the committed files happens to be 13. So each cell is checked against
    # its own entry, and the "(N probes)" label against the catalogue that defines it.
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    from vajra import catalog
    runs = json.load(open(SUMMARY, encoding="utf-8"))
    order = [r["target"] for r in runs]
    page_html = open(page_path, encoding="utf-8").read()
    chart = re.search(r'<div class="cx-mx".*?</div></div>', page_html, re.S)
    if not chart:
        failures.append("the confirmed-bypass heatmap is gone from the page")
    else:
        cells = re.split(r'<div class="c rh">', chart.group(0))[1:]
        if len(cells) != len(catalog.CLASSES):
            failures.append("the heatmap has %d class rows and the catalogue defines %d"
                            % (len(cells), len(catalog.CLASSES)))
        for segment, (key, label) in zip(cells, catalog.CLASSES):
            found = re.findall(r"<b>(\d+)</b>", segment)
            probes = re.search(r"\((\d+) probes\)", segment)
            checks += 1
            if not probes:
                failures.append("the %s row does not state how many probes it covers" % label)
            else:
                expected_probes = sum(1 for probe in catalog.PROBES if probe["class"] == key)
                if int(probes.group(1)) != expected_probes:
                    failures.append("the heatmap says %s has %s probes, the catalogue defines %d"
                                    % (label, probes.group(1), expected_probes))
            if len(found) != len(order):
                failures.append("the %s row has %d cells and the run has %d targets"
                                % (label, len(found), len(order)))
                continue
            for value, target in zip(found, order):
                run = next(r for r in runs if r["target"] == target)
                expected = run["per_class"][key]["confirmed"]
                checks += 1
                if int(value) != expected:
                    failures.append("the heatmap cell for %s on %s says %s; the run recorded %d"
                                    % (label, target, value, expected))

    for failure in failures:
        print("FAIL " + failure)
    if failures:
        print("%d of %d checks failed" % (len(failures), checks))
        return 1
    print("page numbers match the committed benchmark (%d checks)" % (checks + len(accounted)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
