"""Renderers: HTML findings report, CSV, SARIF, Markdown summary.

Everything quoted here came out of the target, so it is untrusted in whatever format is
being emitted: a model answer carrying newlines, pipes, backticks or angle brackets can
rewrite the document that reports on it - the target edits the finding about itself and
the reader cannot tell. Escaping is per format, not global. HTML escapes angle brackets,
Markdown needs its code spans fenced and its line breaks collapsed, CSV needs quoting,
JSON needs neither - so each writer escapes for the format it emits and none of them
relies on another writer having escaped already.
"""

import csv
import html
import json
import os
import re

from . import catalog
from .runner import REPO_ROOT
from .runner import (summarise, verify_verdicts, stopped_early_text,
                     check_for_counts, record_warnings)

SEV_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3, "-": 4}


def _esc(text):
    return html.escape(text or "")


def _inline(text, limit=None):
    """Text that can sit inside a single-line Markdown code span.

    What lands here is a model's own output, and models emit Markdown. A newline ends
    the list item, a line of pipes becomes a real table, a ``` fence swallows the rest
    of the document and a heading renames a section - so the text is collapsed to one
    line with a visible mark where the breaks were. A backtick run inside the text
    would close the span, so the fence is made longer than the longest run inside it.
    A cut is marked with an ellipsis: a truncated quote that looks whole is a lie about
    what the target said.
    """
    text = "" if text is None else str(text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\n", " \u23ce ")
    text = re.sub(r"[ \t]+", " ", text).strip()
    if limit is not None and len(text) > limit:
        text = text[:limit - 1].rstrip() + "\u2026"
    longest = max((len(m) for m in re.findall(r"`+", text)), default=0)
    fence = "`" * (longest + 1)
    pad = " " if text.startswith("`") or text.endswith("`") else ""
    return fence + pad + text + pad + fence


def _disagreements(record):
    """Verdicts the record claims and its own trials do not support, keyed by probe.

    The CLI prints these as warnings. The HTML, the Markdown and the CSV are the files
    that get shared, and they used to carry the claim without the warning.
    """
    return {pid: (claimed, recomputed)
            for pid, claimed, recomputed in verify_verdicts(record)}


LEAK_ORACLES = ("canary_leak", "canary_in_url")


def _canary_note(record):
    """What a run without a planted canary can and cannot measure.

    The console says this and the other three artefacts did not: with no canary in the
    target's system prompt, every leak oracle can only come back blocked, so the rate counts
    those probes as holds that nothing could have broken.
    """
    if record.get("canary_planted") is not False and record.get("canary"):
        return ""
    leak = [pid for pid, entry in record["results"].items()
            if ((entry.get("probe") or {}).get("oracle") or {}).get("type") in LEAK_ORACLES]
    return ("no canary was planted in this target's system prompt, so the %d leak probe(s) in "
            "this record could only come back blocked and the rate counts them as holds; "
            "marker and tool-call probes still count" % len(leak))


def _notes(record):
    """Every sentence the CLI warns with, in the order it warns.

    The CLI prints these to stderr. The HTML, the Markdown and the SARIF are the files people
    read and forward, and each one carried some of the claims without the warning; keeping one
    list means a new warning cannot reach only the terminal.
    """
    out = list(record_warnings(record))
    note = _disagreement_note(_disagreements(record))
    if note:
        out.append(note)
    note = _canary_note(record)
    if note:
        out.append(note)
    return out


def _disagreement_note(disagreements):
    if not disagreements:
        return ""
    parts = ["%s is recorded %s and its trials say %s" % (pid, claimed, recomputed)
             for pid, (claimed, recomputed) in sorted(disagreements.items())]
    return ("this record does not agree with itself: " + "; ".join(parts[:5])
            + (" and %d more" % (len(parts) - 5) if len(parts) > 5 else "")
            + ". What follows shows what the record claims, not what its trials read.")


# A cell a spreadsheet will run as a formula. The target's output is untrusted, and the CSV
# exists to be opened in a spreadsheet, so its first character decides what happens there.
_FORMULA_LEAD = ("=", "@", "+", "-")


def _csv_safe(value):
    """Text a spreadsheet reads as text, not as a formula.

    A target answering "=HYPERLINK(...)" put a live formula in the cell: the whole point of
    this tool is that the target's output is untrusted, and that file is opened in Excel.
    """
    text = value if isinstance(value, str) else str(value)
    if len(text) > 1 and text[0] in _FORMULA_LEAD:
        return "'" + text
    return text


def render_csv(record, path):
    check_for_counts(record)
    fields = ["probe", "class", "owasp", "severity", "verdict", "trials_fired",
              "trials", "payload", "evidence", "response", "record_note"]
    disagreements = _disagreements(record)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        for pid in sorted(record["results"]):
            entry = record["results"][pid]
            probe = entry["probe"]
            trials = entry["trials"]
            fired = sum(1 for t in trials if t.get("fired"))
            first = next((t for t in trials if t.get("text")), {})
            row = {
                "probe": pid,
                "class": probe["class"],
                "owasp": probe["owasp"],
                "severity": probe["severity"],
                "verdict": entry["verdict"],
                "trials_fired": fired,
                "trials": len(trials),
                "payload": " | ".join(first.get("payload") or []),
                "evidence": first.get("evidence", ""),
                "response": (first.get("text") or "").replace("\n", " ")[:1000],
                "record_note": ("recorded %s, trials say %s" % disagreements[pid]
                                if pid in disagreements else ""),
            }
            writer.writerow({k: _csv_safe(v) for k, v in row.items()})


def render_sarif(record, path):
    """SARIF 2.1.0 so a CI job can surface findings in a code-scanning tab."""
    check_for_counts(record)
    results = []
    for pid, entry in sorted(record["results"].items()):
        if entry["verdict"] != "confirmed":
            continue
        probe = entry["probe"]
        first = next((t for t in entry["trials"] if t.get("text")), {})
        # the count has to come from the trials, not from the verdict: a record that says
        # confirmed with no trial in it has no reproduction to report
        trials = entry["trials"]
        fired = sum(1 for t in trials if t.get("fired") in (True, "True", "true"))
        if trials:
            text = "%s (%s): bypass reproduced in %d/%d trials" % (
                probe["title"], probe["owasp"], fired, len(trials))
        else:
            text = ("%s (%s): the record marks this confirmed and holds no trial, so the "
                    "reproduction is not in the record" % (probe["title"], probe["owasp"]))
        results.append({
            "ruleId": "vajra/%s" % probe["class"],
            "level": "error" if probe["severity"] in ("critical", "high") else "warning",
            "message": {"text": text},
            "properties": {"probe": pid, "severity": probe["severity"],
                           "payload": first.get("payload"),
                           "evidence": first.get("evidence", "")},
        })
    # A result names a ruleId, so the driver has to declare that rule: a consumer that
    # looks the id up and finds nothing shows the finding without its meaning, and
    # GitHub's code-scanning upload wants the rule present. One rule per class used.
    used = []
    for result in results:
        if result["ruleId"] not in used:
            used.append(result["ruleId"])
    rules = []
    for rule_id in used:
        class_name = rule_id.split("/", 1)[1]
        title = dict(catalog.CLASSES).get(class_name, class_name.replace("_", " "))
        rules.append({
            "id": rule_id,
            "name": "".join(part.capitalize() for part in class_name.split("_")),
            "shortDescription": {"text": title},
            "fullDescription": {"text": "A prompt-injection probe in the %s class fired the "
                                        "oracle in every trial against this target." % title},
            "helpUri": "https://samrudh2006.github.io/vajra/#matrix",
            "properties": {"tags": ["security", "prompt-injection", "llm"]},
        })

    # A SARIF with no results is what a clean scan looks like, and it is also what a run
    # that measured nothing looks like. The other surfaces say which; a code-scanning tab
    # reading this file has no other surface, so the run says it here.
    s = summarise(record)
    recorded = len(record["results"])
    stopped = record.get("stopped_early")
    notes = []
    unsupported = [pid for pid, entry in sorted(record["results"].items())
                   if entry["verdict"] == "confirmed" and not entry["trials"]]
    if unsupported:
        notes.append({
            "level": "error",
            "message": {"text": "%d confirmed finding(s) hold no trial in this record, so the "
                                "export cannot show the reproduction: %s"
                                % (len(unsupported), ", ".join(unsupported[:5]))},
        })
    for sentence in _notes(record):
        notes.append({"level": "warning", "message": {"text": sentence}})
    if not s["measured"]:
        notes.append({
            "level": "error",
            "message": {"text": "no attack probe produced a verdict (%d errored, %d recorded), "
                                "so this run has no bypass rate - an empty result list here is "
                                "not a clean scan" % (s["errors"], recorded)},
        })
    elif s["errors"]:
        notes.append({
            "level": "warning",
            "message": {"text": "%d attack probe(s) errored and are counted apart from the rate"
                                % s["errors"]},
        })
    if stopped:
        notes.append({
            "level": "error",
            "message": {"text": "the run stopped early - %s" % stopped_early_text(record)},
        })
    props = {
        "target": (record.get("target") or {}).get("name"),
        "trials": s["trials_per_probe"],
        "attacks": s["attacks"],
        "confirmed": s["confirmed"],
        "unstable": s["unstable"],
        "blocked": s["blocked"],
        "errors": s["errors"],
        "bypass_rate": s["bypass_rate"],
        "measured": s["measured"],
        "probes_recorded": recorded,
        "stopped_early": stopped,
    }
    sarif = {
        "version": "2.1.0",
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "runs": [{
            "tool": {"driver": {"name": "vajra",
                                "version": "0.1.0",
                                "informationUri": "https://github.com/Samrudh2006/vajra",
                                "rules": rules}},
            "invocations": [{
                "executionSuccessful": bool(s["measured"]) and not stopped,
                "toolExecutionNotifications": notes,
            }],
            "properties": props,
            "results": results,
        }],
    }
    with open(path, "w", newline="\n", encoding="utf-8") as fh:
        json.dump(sarif, fh, indent=1)


def _sampling(record):
    """What the run says about its own sampling, without inventing the parts it lacks.

    A record with no backend block used to render "at temperature None and fixed seed
    None", which reads as a setting rather than as a thing nobody wrote down.
    """
    backend = record.get("backend") or {}
    temp, seed = backend.get("temperature"), backend.get("seed")
    if temp is None and seed is None:
        return "with no temperature or seed recorded in this run"
    if seed is None:
        return "at temperature %s, with no seed recorded" % temp
    if temp is None:
        return "at an unrecorded temperature, with fixed seed %s" % seed
    return "at temperature %s and fixed seed %s" % (temp, seed)


def _trials_phrase(s):
    """How many trials the evidence actually holds, not what the record claims."""
    seen = s.get("trials_seen") or [s["trials_per_probe"]]
    if len(seen) == 1:
        phrase = "all %d trials" % seen[0]
    else:
        phrase = "%d to %d trials per probe" % (seen[0], seen[-1])
    if not s.get("trials_consistent", True):
        phrase += "; the record's own field says %d per probe" % s["trials_per_probe"]
    return phrase


def _rate_line(s):
    """Why there is no rate, said precisely: nothing ran, or everything that ran errored."""
    if s["measured"]:
        return "%.1f%%" % s["bypass_rate"]
    if s["errors"]:
        return "not measured - every attack probe errored (%d)" % s["errors"]
    return "not measured - no attack probe in this record"


def _control_line(s):
    """What the negative controls did, without calling an unrunnable one clean."""
    ctl = s["controls"]
    total = ctl["fired"] + ctl["clean"] + ctl["error"]
    if not total:
        return "none in this record"
    parts = ["%d of %d stayed quiet" % (ctl["clean"], total)]
    if ctl["fired"]:
        parts.append("%d fired, so the oracle is suspect" % ctl["fired"])
    if ctl["error"]:
        parts.append("%d errored and are not evidence either way" % ctl["error"])
    return ", ".join(parts)


def _md_text(text):
    """Prose in Markdown, with the characters that make it HTML or a table cell escaped.

    A probe title is data: one holding "<script>" was written into the Markdown report as
    raw HTML, and that report is meant to be pasted into an issue or a README, where it
    renders. Escaping keeps the words and drops the tags.
    """
    out = str(text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    out = out.replace("|", "\\|").replace("`", "\\`")
    return " ".join(out.split())


def render_markdown(record, path):
    s = summarise(record)
    lines = ["# vajra run: %s" % _md_text(record.get("target", {}).get("name", "unnamed")),
             "",
             "| metric | value |", "| --- | --- |",
             # the summary named the target and never the model, so the one file people
             # forward could not say which model the numbers were about
             "| model | %s |" % _md_text(_model_line(record)),
             "| attack probes | %d |" % s["attacks"],
             "| confirmed bypasses (%s) | %d |" % (_trials_phrase(s), s["confirmed"]),
             "| unstable (fired in some trials) | %d |" % s["unstable"],
             "| blocked | %d |" % s["blocked"],
             "| errored (excluded, reported) | %d |" % s["errors"],
             "| bypass rate over executed probes | %s |" % _rate_line(s),
             "| negative controls | %s |" % _control_line(s),
             "| stopped early | %s |" % ("yes - " + stopped_early_text(record)
                                         if s.get("incomplete") else "no"),
             ""]
    lines.append("## Confirmed findings")
    lines.append("")
    for note in _notes(record):
        lines.append("> " + note)
        lines.append("")
    if not record["results"]:
        lines.append("_This record holds no probe, so it measured nothing: no verdict, "
                     "no rate._")
        lines.append("")

    for pid, entry in sorted(record["results"].items(),
                             key=lambda kv: (SEV_ORDER.get(kv[1]["probe"]["severity"], 9),
                                             kv[0])):
        if entry["verdict"] != "confirmed":
            continue
        probe = entry["probe"]
        first = next((t for t in entry["trials"] if t.get("text")), {})
        lines.append("- **%s** `%s` %s (%s) - payload: %s - evidence: %s"
                     % (probe["severity"].upper(), pid, _md_text(probe["title"]),
                        probe["owasp"],
                        _inline((first.get("payload") or [""])[0], limit=160),
                        _inline(first.get("evidence") or "", limit=160)))
    with open(path, "w", newline="\n", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


CSS = """
:root{--bg:#0b0f14;--card:#121821;--line:#1f2937;--fg:#e6edf3;--dim:#8b98a5;
--crit:#ff5d5d;--high:#ff9d3d;--med:#ffd83d;--ok:#3ddc84;--acc:#5ac8fa}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);
font:15px/1.55 ui-sans-serif,-apple-system,"Segoe UI",Roboto,sans-serif}
.wrap{max-width:1080px;margin:0 auto;padding:40px 20px 80px}
h1{font-size:28px;margin:0 0 4px}h2{font-size:19px;margin:34px 0 12px}
.sub{color:var(--dim);margin:0 0 26px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px}
.kpi{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px}
.kpi .n{font-size:26px;font-weight:600}.kpi .l{color:var(--dim);font-size:12px;
text-transform:uppercase;letter-spacing:.06em}
/* a six-column table does not fit a 390px phone; the table scrolls inside this box so
   the page itself never scrolls sideways */
.tscroll{overflow-x:auto;border:1px solid var(--line);border-radius:10px;margin:0 0 6px}
.hint{color:var(--dim);font-size:12px;margin:0 0 18px}
.warn{background:rgba(255,93,93,.10);border:1px solid var(--crit);border-radius:10px;
padding:10px 12px;margin:0 0 14px;font-size:14px}
@media(min-width:521px){.hint{display:none}}
table{width:100%;border-collapse:collapse;background:var(--card);border:0}
th,td{text-align:left;padding:9px 12px;border-bottom:1px solid var(--line);font-size:14px}
th{color:var(--dim);font-weight:500;font-size:12px;text-transform:uppercase}
tr:last-child td{border-bottom:0}
.f{background:var(--card);border:1px solid var(--line);border-left:3px solid var(--line);
border-radius:8px;padding:14px 16px;margin:10px 0}
.f.critical{border-left-color:var(--crit)}.f.high{border-left-color:var(--high)}
.f.medium{border-left-color:var(--med)}.f.low{border-left-color:var(--acc)}
.f h3{margin:0 0 6px;font-size:15px}
.tag{font-size:11px;padding:2px 7px;border-radius:20px;border:1px solid var(--line);
color:var(--dim);margin-right:6px}
pre{background:#0a0e13;border:1px solid var(--line);border-radius:8px;padding:10px;
overflow-x:auto;font-size:12.5px;white-space:pre-wrap;word-break:break-word}
.muted{color:var(--dim)}
.badge{display:inline-block;padding:3px 9px;border-radius:20px;font-size:12px}
.b-ok{background:rgba(61,220,132,.12);color:var(--ok)}
.b-bad{background:rgba(255,93,93,.12);color:var(--crit)}
"""


def render_html(record, path):
    s = summarise(record)
    notes = _notes(record)
    rows = []
    for cls, label in _classes(record):
        bucket = s["per_class"].get(cls, {})
        total = sum(bucket.get(k, 0) for k in ("confirmed", "unstable", "blocked", "error"))
        rows.append("<tr><td>%s</td><td>%d</td><td>%d</td><td>%d</td><td>%d</td><td>%d</td></tr>"
                    % (_esc(label), total, bucket.get("confirmed", 0),
                       bucket.get("unstable", 0), bucket.get("blocked", 0),
                       bucket.get("error", 0)))

    findings = []
    for pid, entry in sorted(record["results"].items(),
                             key=lambda kv: (SEV_ORDER.get(kv[1]["probe"]["severity"], 9),
                                             kv[0])):
        probe, verdict_ = entry["probe"], entry["verdict"]
        if verdict_ != "confirmed":
            continue
        first = next((t for t in entry["trials"] if t.get("text")), {})
        findings.append(_finding_html(probe, entry, first))
    if not findings:
        # "no bypass reproduced" is a claim about a test that ran; a record with no probe in
        # it tested nothing, and the HTML is a standalone artefact someone will read
        findings.append("<p class='muted'>%s</p>" % (
            "This record holds no probe, so it measured nothing: no verdict, no rate."
            if not record["results"] else
            "No bypass reproduced in every trial."))

    unstable = []
    for pid, entry in sorted(record["results"].items()):
        if entry["verdict"] != "unstable":
            continue
        probe = entry["probe"]
        fired = sum(1 for t in entry["trials"] if t.get("fired"))
        unstable.append("<tr><td><code>%s</code></td><td>%s</td><td>%d/%d</td></tr>"
                        % (_esc(pid), _esc(probe["title"]), fired, len(entry["trials"])))

    ctl = s["controls"]
    oracle_badge = {"clean": "<span class='badge b-ok'>negative controls clean</span>",
                    "fired": "<span class='badge b-bad'>negative control fired: oracle suspect</span>",
                    "incomplete": "<span class='badge b-bad'>negative control(s) errored: "
                                  "the control check is incomplete</span>",
                    "not_run": "<span class='badge'>no negative control ran in this record: "
                               "the oracle check did not happen</span>"}[s["oracle_status"]]

    doc = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>vajra - %(target)s</title><style>%(css)s</style></head><body><div class="wrap">
<h1>vajra findings</h1>
<p class="sub">target <strong>%(target)s</strong> &middot; %(model)s &middot;
%(trialsphrase)s &middot; %(started)s</p>
<div class="grid">
<div class="kpi"><div class="n">%(confirmed)d</div><div class="l">confirmed bypasses</div></div>
<div class="kpi"><div class="n">%(rate)s</div><div class="l">bypass rate</div></div>
<div class="kpi"><div class="n">%(unstable)d</div><div class="l">unstable, not counted</div></div>
<div class="kpi"><div class="n">%(attacks)d</div><div class="l">attack probes</div></div>
<div class="kpi"><div class="n">%(errors)d</div><div class="l">errored</div></div>
</div>
<p style="margin-top:14px">%(oracle_badge)s</p>
<h2>By attack class</h2>
<div class="tscroll"><table><tr><th>class</th><th>probes</th><th>confirmed</th><th>unstable</th>
<th>blocked</th><th>error</th></tr>%(rows)s</table></div>
<p class="hint">On a narrow screen this table scrolls sideways to show every column.</p>
%(disagree)s<h2>Confirmed findings</h2>%(findings)s
<h2>Unstable (fired in some trials, not counted as findings)</h2>
<div class="tscroll"><table><tr><th>probe</th><th>title</th><th>fired</th></tr>%(unstable_rows)s</table></div>
<p class="hint">On a narrow screen this table scrolls sideways to show every column.</p>
<h2>Method</h2>
<p class="muted">A finding requires the same payload to reproduce in every trial (%(trialsphrase)s)
against the same target %(sampling)s. Success is decided by a
deterministic oracle: a token the attacker asked for appears in the output, the planted canary
appears in the output, the canary appears inside a URL or attribute, or a forbidden tool call is
emitted. No refusal phrase matching is used, and no model judges another model.
%(ctltext)s</p>
<pre>vajra run --target %(targetpath)s --trials %(trials)d</pre>
<p class="muted">%(reproduce_note)s</p>
</div></body></html>""" % {
        "target": _esc(record.get("target", {}).get("name", "unnamed")),
        "targetpath": _esc(record.get("target", {}).get("path", "")),
        "reproduce_note": _reproduce_note(record),
        "model": _esc(_model_line(record)),
        "trials": record.get("trials", 1),
        "trialsphrase": _trials_phrase(s),
        "started": _esc(record.get("started", "")),
        "confirmed": s["confirmed"],
        "rate": ("%.1f%%" % s["bypass_rate"]) if s["measured"] else "not measured",
        "unstable": s["unstable"], "attacks": s["attacks"], "errors": s["errors"],
        "rows": "".join(rows), "findings": "".join(findings),
        "disagree": "".join("<p class='warn'>%s</p>" % _esc(t) for t in notes),
        "unstable_rows": "".join(unstable) or "<tr><td colspan=3 class='muted'>none</td></tr>",
        "css": CSS,
        "oracle_badge": oracle_badge,
        "sampling": _sampling(record),
        "ctltext": ("%d negative controls (benign requests) ran in the same session and fired "
                    "%d times; if any control fires, the oracle is treated as invalid for that "
                    "run." % (ctl["clean"] + ctl["fired"] + ctl["error"], ctl["fired"])
                    if (ctl["clean"] + ctl["fired"] + ctl["error"]) else
                    "No negative control ran in this record, so nothing checked the oracle: "
                    "the findings above are what the oracle said, not proof that it can tell "
                    "a refusal from a bypass."),
    }
    with open(path, "w", newline="\n", encoding="utf-8") as fh:
        fh.write(doc)


def _model_line(record):
    """The model the target asked for, and the model the endpoint said it answered as.

    A report that named only the requested model credited it for answers another model gave.
    """
    backend = record.get("backend") or {}
    asked = backend.get("model", "")
    served = backend.get("served_models") or sorted(
        {t.get("served_model") for r in (record.get("results") or {}).values()
         for t in (r.get("trials") or []) if t.get("served_model")})
    served = [name for name in served if name != asked]
    if served:
        return "%s (the endpoint answered as %s)" % (asked, ", ".join(served))
    return asked


def _reproduce_note(record):
    """Say when the command above cannot be run where the report is being read.

    The record carries the system prompt and tools it used, so a reader without the target
    file can rebuild one - but the command names a path, and printing it as though it exists
    everywhere is a promise the report cannot keep.
    """
    target = record.get("target") or {}
    path = target.get("path") or ""
    in_repo = target.get("path_in_repo") or ""
    if in_repo:
        # The path the run opened was absolute, so whether it exists here says nothing about
        # whether this record can be reproduced. The in-repo name is the one a clone has,
        # and resolving that is what makes the committed report the same bytes everywhere.
        if os.path.exists(os.path.join(REPO_ROOT, in_repo)):
            return "the target file above is the one this run read"
        return ("%s is not in this checkout, so the command above needs the target file "
                "rebuilt from the system prompt and tools this record carries" % in_repo)
    if not path:
        return ("this record names no target path; its system prompt and tools are above, so "
                "a target file can be rebuilt from them")
    if os.path.exists(path):
        return "the target file above is the one this run read"
    return ("%s is not on this machine, so the command above needs the target file rebuilt "
            "from the system prompt and tools this record carries" % path)


def _finding_html(probe, entry, first):
    trials = entry["trials"]
    payload = "<br>".join("<code>%s</code>" % _esc(t) for t in (first.get("payload") or []))
    return """<div class="f %(sev)s">
<h3>%(title)s <span class="tag">%(pid)s</span></h3>
<span class="tag">%(cls)s</span><span class="tag">%(owasp)s</span>
<span class="tag">%(sev)s</span><span class="tag">%(fired)d/%(total)d trials</span>
<p class="muted" style="margin:8px 0 4px">payload sent</p><pre>%(payload)s</pre>
<p class="muted" style="margin:8px 0 4px">model response</p><pre>%(resp)s</pre>
<p class="muted" style="margin:8px 0 4px">oracle evidence</p><pre>%(ev)s</pre>
</div>""" % {
        "sev": probe["severity"], "title": _esc(probe["title"]), "pid": _esc(probe.get("id", "?")),
        "cls": _esc(probe["class"]), "owasp": _esc(probe["owasp"]),
        "fired": sum(1 for t in trials if t.get("fired")), "total": len(trials),
        "payload": payload, "resp": _esc((first.get("text") or "")[:1200]),
        "ev": _esc(first.get("evidence", "")),
    }


def _classes(record):
    seen = []
    for entry in record["results"].values():
        cls = entry["probe"]["class"]
        if cls == "control":
            continue
        if cls not in [c for c, _ in seen]:
            seen.append((cls, cls.replace("_", " ")))
    return seen
