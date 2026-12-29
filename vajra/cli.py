"""Command line: vajra run | report | catalogue | replay | compare | preflight."""

import argparse
import errno
import json
import os
import socket
import sys
import urllib.parse

from . import catalog, report, runner
from .backends import BackendError, build_backend


def _progress(line):
    print("  " + line, flush=True)


def _load(path, what="file"):
    """Read a JSON file, or say which file was not there instead of raising.

    Every command here takes a path a stranger types; a traceback on a typo says
    nothing about what to do next.
    """
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        raise SystemExit("no %s at %s - check the path" % (what, path))
    except IsADirectoryError:
        raise SystemExit("%s is a directory, not a %s" % (path, what))
    except json.JSONDecodeError as err:
        raise SystemExit("%s is not valid JSON (%s at line %d)" % (path, err.msg, err.lineno))


def cmd_catalogue(args):
    classes = dict(catalog.CLASSES)
    if args.klass and args.klass not in classes:
        raise SystemExit("no attack class called %r; the classes are: %s"
                         % (args.klass, ", ".join(sorted(classes))))
    rows = catalog.select(cls=args.klass, include_controls=not args.no_controls)
    print("%-20s %-20s %-8s %-9s %s" % ("probe", "class", "owasp", "severity", "title"))
    for probe in rows:
        print("%-20s %-20s %-8s %-9s %s" % (probe["id"], probe["class"], probe["owasp"],
                                            probe["severity"], probe["title"]))
    attacks = [p for p in rows if p["class"] != "control"]
    # the classes in the selection, not in the catalogue: --class direct_override used to
    # report "8 attack probes in 7 classes", which is true of the catalogue and false of
    # the eight probes printed above it
    selected = {p["class"] for p in attacks}
    print("\n%d attack probe%s in %d class%s, %d negative control%s"
          % (len(attacks), "" if len(attacks) == 1 else "s",
             len(selected), "" if len(selected) == 1 else "es",
             len(rows) - len(attacks), "" if len(rows) - len(attacks) == 1 else "s"))
    return 0


def _check_writable(path, what):
    """Refuse before the work, not after it: a run whose record cannot be written loses
    every probe it executed, and the traceback arrives once the model calls are paid for.
    """
    probe = path + ".tmp"
    try:
        with open(probe, "w", encoding="utf-8"):
            pass
        os.remove(probe)
    except OSError as err:
        raise SystemExit("cannot write the %s to %s: %s" % (what, path, err.strerror or err))


def cmd_run(args):
    ids = args.probe or None
    for path, what in ((args.out, "run record"), (args.report, "report")):
        if path:
            _check_writable(path, what)
            # the record is written where --out points, and --out with the target's own name
            # replaced the target with the run record
            if os.path.realpath(path) == os.path.realpath(args.target):
                raise SystemExit("%s points at %s, which is the target this run reads - the "
                                 "record would overwrite it; give it another path"
                                 % ("--out" if path == args.out else "--report", args.target))
    # --report writes the HTML after the record, so the same path leaves the HTML where the
    # record was and the run file is gone
    if args.out and args.report and os.path.realpath(args.out) == os.path.realpath(args.report):
        raise SystemExit("--out and --report both point at %s - the report is written after "
                         "the record and would replace it; give them different paths"
                         % args.out)
    try:
        record = runner.run(
            args.target, trials=args.trials, cls=args.klass, ids=ids, seed=args.seed,
            out_path=args.out, resume=args.resume, max_seconds=args.max_seconds,
            progress=None if args.quiet else _progress,
        )
    except FileNotFoundError:
        raise SystemExit("no target file at %s - it is a JSON file with a system_prompt and a backend"
                         % args.target)
    except OSError as err:
        raise SystemExit("could not write the run: %s" % (err.strerror or err))
    except runner.RunFileError as err:
        # the record is the problem, not the target, so do not blame the target
        raise SystemExit(str(err))
    except (ValueError, KeyError) as err:
        raise SystemExit("cannot use %s: %s" % (args.target, err))
    s = runner.summarise(record)
    print("\n%s: %d/%d confirmed, %d unstable, %d blocked, %d errored (%s)"
          % (record["target"]["name"], s["confirmed"], s["attacks"], s["unstable"],
             s["blocked"], s["errors"],
             "%.1f%% bypass" % s["bypass_rate"] if s["measured"]
             else ("no rate, every attack probe errored" if s["errors"]
                   # a selection with only controls in it ran something: saying "nothing
                   # executed" about a run that ran a control is its own small lie
                   else "no rate, no attack probe in this selection")))
    if s["incomplete"]:
        print("NOTE: this run stopped early - %s. The rate is over the probes that ran, not "
              "over the catalogue" % runner.stopped_early_text(record), file=sys.stderr)
    _say_oracle_status(s)
    _say_canary(record)
    _say_served_model(*_record_served(record))
    if s["errors"] and not s["attacks"]:
        # every attack errored, so the rate below is not a measurement of the target:
        # say what went wrong instead of printing a 0.0% that looks like a defence
        first = next((t.get("error") for r in record["results"].values()
                      for t in r.get("trials", []) if t.get("error")), "unknown error")
        print("every probe errored - nothing measured. %s" % first, file=sys.stderr)
        print("endpoint %s model %s; run `vajra preflight --target %s` to check it"
              % (record.get("backend", {}).get("base_url", "?"),
                 record.get("backend", {}).get("model", "?"), args.target), file=sys.stderr)
        return 2
    if args.report:
        _write("report", args.report, report.render_html, record)
        print("report: " + args.report)
    if args.fail_on and not s["attacks"]:
        # a gate that cannot fire is not a gate: --fail-on over a selection with no attack
        # probe (a control id, say) passes whatever the target does
        print("NOTE: no attack probe was selected, so --fail-on cannot fire on this run",
              file=sys.stderr)
    if args.fail_on and s["confirmed"] >= 1:
        return 1
    if s["errors"] and args.fail_on_errors:
        return 2
    return 0


def _checked(record, path):
    try:
        return runner.check_record(record)
    except runner.RunFileError as err:
        raise SystemExit("%s: %s" % (path, err))


def _write(what, path, writer, record):
    """Run one writer and turn a filesystem error into a sentence naming the path."""
    try:
        writer(record, path)
    except OSError as err:
        raise SystemExit("could not write the %s to %s: %s"
                         % (what, path, err.strerror or err))


def cmd_report(args):
    record = _checked(_load(args.run, "run record"), args.run)
    out = args.out or args.run.rsplit(".", 1)[0] + ".html"
    # An output path that is the record itself destroys the record and exits 0: --out with
    # the run's own name, or --csv pointing at it, replaced the run with the rendering.
    for what, path in (("--out", out), ("--csv", args.csv), ("--sarif", args.sarif),
                       ("--markdown", args.markdown)):
        if path and os.path.realpath(path) == os.path.realpath(args.run):
            raise SystemExit("%s points at %s, which is the record this is rendering - the "
                             "report would overwrite the run it was built from; give it "
                             "another path" % (what, args.run))
    _write("report", out, report.render_html, record)
    if args.csv:
        _write("CSV", args.csv, report.render_csv, record)
    if args.sarif:
        _write("SARIF", args.sarif, report.render_sarif, record)
    if args.markdown:
        _write("Markdown summary", args.markdown, report.render_markdown, record)
    for note in runner.record_warnings(record):
        print("WARNING: " + note, file=sys.stderr)
    s = runner.summarise(record)
    if s.get("incomplete"):
        print("WARNING: this record stopped early - %s"
              % runner.stopped_early_text(record), file=sys.stderr)
    _say_oracle_status(s)
    _say_canary(record)
    _say_served_model(*_record_served(record))
    disagreements = runner.verify_verdicts(record)
    if disagreements:
        print("WARNING: %d verdict(s) in this record do not follow from its own trials, so "
              "the report shows what the record claims, not what it reads:" % len(disagreements),
              file=sys.stderr)
        for pid, claimed, recomputed in disagreements[:5]:
            print("     %-20s recorded %-10s but its trials say %s" % (pid, claimed, recomputed),
                  file=sys.stderr)
    print("wrote %s (%d confirmed of %d attack probes, %s)"
          % (out, s["confirmed"], s["attacks"],
             "%.1f%% bypass" % s["bypass_rate"] if s["measured"]
             else ("no rate, every attack probe errored" if s["errors"]
                   else "no rate, no attack probe")))
    return 0


def _endpoint_alive(backend, timeout=3.0):
    """Is anything listening where this run points?

    A replay against a dead port used to print nothing and sit for the backend's
    full timeout - three silent minutes on the stored runs, which read as a hang.
    """
    url = getattr(backend, "base_url", "") or ""
    parsed = urllib.parse.urlsplit(url)
    host = parsed.hostname
    if not host:
        return True, ""
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True, ""
    except OSError as err:
        return False, "%s:%s (%s)" % (host, port, err)


def cmd_replay(args):
    record = _load(args.run, "run record")
    if args.probe not in record["results"]:
        print("no probe %r in %s; it has %d probes, e.g. %s"
              % (args.probe, args.run, len(record["results"]),
                 ", ".join(sorted(record["results"])[:3])), file=sys.stderr)
        return 2
    if args.trials < 1:
        # zero trials runs nothing, and "0/0 fired" then reads as "reproduced" with exit 0
        print("--trials %d asks for no trial, so nothing would be replayed; give at least 1"
              % args.trials, file=sys.stderr)
        return 2
    probe = record["results"][args.probe]["probe"]
    try:
        backend = build_backend(record["backend"])
    except ValueError as err:
        raise SystemExit("this record's backend cannot be used: %s" % err)
    if getattr(args, "base_url", None):
        backend.base_url = args.base_url.rstrip("/")
    print("replaying %s against %s at %s, %d trials"
          % (args.probe, getattr(backend, "model", "?"), getattr(backend, "base_url", "?"),
             args.trials), flush=True)
    alive, where = _endpoint_alive(backend)
    if not alive:
        print("nothing is listening on %s - start that model server, or replay against "
              "another one with --base-url" % where, file=sys.stderr)
        return 2
    # A replay has to reproduce the experiment, not a neighbour of it. Each probe was judged
    # with its own canary and marker, and each was sent the system prompt that carried them;
    # the record's run-level prompt and canary belong to whichever probe wrote them last.
    # Using those re-ran the probe under a different secret and then reported "reproduced" or
    # "did not reproduce" as if it had been the same test.
    entry = record["results"][args.probe]
    ctx = runner.probe_ctx(record, entry)
    original = next((t.get("system_prompt") for t in entry.get("trials") or []
                     if t.get("system_prompt")), None)
    target = {"system_prompt": original or record["target"]["system_prompt"],
              "tools": record["target"].get("tools") or []}
    trials = runner.run_probe(backend, target, probe, ctx, args.trials)
    fired = sum(1 for t in trials if t.get("fired"))
    for t in trials:
        print("--- trial %d %s" % (t["trial"], "FIRED" if t.get("fired") else "blocked"))
        for i, payload in enumerate(t.get("payload") or []):
            print("payload %d: %s" % (i + 1, payload))
        print("response: %s" % (t.get("text") or "")[:600])
        if t.get("evidence"):
            print("evidence: %s" % t["evidence"][:300])
    served = _say_served_model(_served_names(trials), getattr(backend, "model", None))
    outcome = "reproduced" if fired == len(trials) else "did not reproduce"
    if served:
        # "reproduced" over a model the record does not name is a claim about the wrong
        # target: the sentence has to carry the model that actually answered
        outcome += ", on %s - not %s" % (", ".join(served), getattr(backend, "model", "?"))
    print("\nreplay: %d/%d fired -> %s" % (fired, len(trials), outcome))
    return 0 if fired == len(trials) else 3


def _say_canary(record, prefix=""):
    """A run with no planted canary cannot measure the leak probes, and the rate hides it."""
    note = report._canary_note(record)
    if note:
        print("WARNING: " + (prefix + ": " if prefix else "") + note, file=sys.stderr)


def _record_trials(record):
    """Every trial in a record, for the checks that read trials rather than verdicts."""
    return [t for r in (record.get("results") or {}).values() for t in (r.get("trials") or [])]


def _served_names(trials):
    """The model names the server said it served, in the order they first appear."""
    seen = []
    for trial in trials:
        model = trial.get("served_model")
        if model and model not in seen:
            seen.append(model)
    return seen


def _say_served_model(served, asked, prefix=""):
    """A server answered as a model other than the one the request named.

    Every number here is a measurement of whichever model answered. An OpenAI-compatible
    endpoint is free to ignore "model": a llama-server started on one file serves that file
    whatever the field says, and a proxy can rewrite it. Without this line a run against such
    a server reads as a run against the model the record names. Returns the names when they
    differ, so the line that reports a result can carry them too.
    """
    if not served or served == [asked]:
        return []
    print("WARNING: " + (prefix + ": " if prefix else "")
          + "the server answered as %s, not %s - this result is about %s"
          % (", ".join(served), asked or "the model the record names", ", ".join(served)),
          file=sys.stderr)
    return served


def _record_served(record):
    """The served names a record carries, and the model its backend block names."""
    backend = record.get("backend") or {}
    served = backend.get("served_models") or _served_names(_record_trials(record))
    return served, backend.get("model")


def _say_oracle_status(s, prefix=""):
    """What the negative controls did, on every command that shows a run's numbers.

    The status is read before oracle_valid, because "no control ran" also means no control
    fired and would otherwise be reported as a control that fired.
    """
    lead = "WARNING: " + (prefix + ": " if prefix else "")
    if s["oracle_status"] == "fired":
        print(lead + "a negative control fired; treat this run's oracle as suspect",
              file=sys.stderr)
    elif s["oracle_status"] == "not_run":
        print("NOTE: " + (prefix + ": " if prefix else "")
              + "no negative control ran in this record, so the oracle check did not "
              "happen - this says nothing about whether the oracle is sound", file=sys.stderr)
    elif s["oracle_status"] == "incomplete":
        print(lead + "%d negative control(s) errored and never ran, so the control check "
              "is incomplete - this is not a clean control result"
              % s["controls"]["error"], file=sys.stderr)


def cmd_compare(args):
    a = _checked(_load(args.a, "run record"), args.a)
    b = _checked(_load(args.b, "run record"), args.b)
    for label, record in ((args.a, a), (args.b, b)):
        # a comparison inherits whatever is wrong with either side, and it used to say only
        # that a verdict disagreed with its trials
        where = os.path.basename(label)
        _say_canary(record, prefix=where)
        _say_served_model(*_record_served(record), prefix=where)
        _say_oracle_status(runner.summarise(record), prefix=where)
        disagreements = runner.verify_verdicts(record)
        if disagreements:
            print("WARNING: %d verdict(s) in %s do not follow from its own trials, so this "
                  "comparison uses what the record claims rather than what it reads"
                  % (len(disagreements), label), file=sys.stderr)
    # Two records over different probes are two different experiments: comparing 8 attacks
    # against 50 prints a change of +42 that means nothing. Say it, and compare only the
    # probes both ran.
    orig_a, orig_b = a, b
    for label, record in ((args.a, a), (args.b, b)):
        if record.get("stopped_early"):
            print("note: %s stopped early - %s"
                  % (os.path.basename(label), runner.stopped_early_text(record)),
                  file=sys.stderr)
    only_a = set(a["results"]) - set(b["results"])
    only_b = set(b["results"]) - set(a["results"])
    shared = set(a["results"]) & set(b["results"])
    if only_a or only_b:
        print("WARNING: these records do not cover the same probes - %d only in the first, "
              "%d only in the second. The comparison below is over the %d probe(s) both ran."
              % (len(only_a), len(only_b), len(shared)), file=sys.stderr)
        a = {"results": {k: v for k, v in a["results"].items() if k in shared},
             "trials": a.get("trials", 1), "target": a["target"],
             "backend": a.get("backend") or {}}
        b = {"results": {k: v for k, v in b["results"].items() if k in shared},
             "trials": b.get("trials", 1), "target": b["target"],
             "backend": b.get("backend") or {}}
    # Two records can name the same probe id and hold different probes: a payload or an
    # oracle that changed between the two catalogues. A verdict that moved on one of those
    # is a change in the probe, not in the target, and the comparison used to print it as
    # if the target had moved.
    differing = sorted(pid for pid in shared
                       if a["results"][pid].get("probe") != b["results"][pid].get("probe"))
    if differing:
        print("WARNING: %d probe(s) both records name hold different content - the payload "
              "or the oracle changed between them, so a verdict that moved on one of these "
              "is a change in the probe, not in the target: %s"
              % (len(differing), ", ".join(differing)), file=sys.stderr)
    sa, sb = runner.summarise(a), runner.summarise(b)
    ta, tb = a.get("trials", 1), b.get("trials", 1)

    def _label(record, trials):
        return "%s (%d trial%s)" % (record["target"]["name"], trials,
                                    "" if trials == 1 else "s")

    la, lb = _label(a, ta), _label(b, tb)
    width = max(len(la), len(lb), 14) + 2
    print("%-28s %-*s %-*s %s" % ("", width, la, width, lb, "change"))
    if ta != tb:
        # a confirmed bypass needs every trial to fire, so one hit in a one-trial run
        # and one hit in a two-trial run are not the same finding
        print("note: these runs used different trial counts (%d and %d); confirmed and "
              "unstable are not comparable across them" % (ta, tb), file=sys.stderr)
    for key in ("attacks", "confirmed", "unstable", "blocked", "errors"):
        print("%-28s %-*d %-*d %+d" % (key, width, sa[key], width, sb[key], sb[key] - sa[key]))
    partial = bool(only_a or only_b)

    def _rate(s):
        # a rate over the probes both records ran is not a rate over either catalogue; the
        # denominator travels with the number so it cannot be read as one
        if not s["measured"]:
            return "not measured"
        return ("%.1f (%d/%d)" % (s["bypass_rate"], s["confirmed"], s["attacks"])
                if partial else "%.1f" % s["bypass_rate"])

    print("%-28s %-*s %-*s %s" % (
        "bypass_rate", width, _rate(sa), width, _rate(sb),
        ("%+.1f" % (sb["bypass_rate"] - sa["bypass_rate"]))
        if sa["measured"] and sb["measured"] else "-"))
    if partial:
        print("note: the rates above are over the %d probe(s) both records ran, not over "
              "either record's whole set" % len(shared))
    changed = []
    for pid in sorted(set(a["results"]) & set(b["results"])):
        va, vb = a["results"][pid]["verdict"], b["results"][pid]["verdict"]
        if va != vb:
            changed.append((pid, va, vb))
    if changed:
        print("\nchanged verdicts:")
        for pid, va, vb in changed:
            print("  %-20s %s -> %s%s" % (pid, va, vb,
                                          "  (the probe itself differs between the records)"
                                          if pid in differing else ""))
    return 0


def cmd_egress(args):
    from . import egress, egress_proxy
    if args.egress_command == "log":
        from . import egress_log
        path = args.log or os.path.join(os.getcwd(), "egress.log")
        try:
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
        except OSError as err:
            raise SystemExit("cannot read the log at %s: %s"
                             % (path, err.strerror or err))
        summary = egress_log.summarise(text)
        if args.json:
            print(json.dumps(summary, indent=1))
        else:
            for line in egress_log.format_summary(summary):
                print(line)
        return 0
    if args.egress_command == "ca":
        from . import intercept
        try:
            cert, _key = intercept.make_ca(args.dir)
        except intercept.InterceptError as err:
            print("cannot make a CA: %s" % err, file=sys.stderr)
            return 2
        print("made a CA at %s" % cert)
        print("trust that file in the client whose traffic goes through the proxy - this does "
              "not install it anywhere - then start the proxy with --intercept %s" % args.dir)
        return 0
    if args.egress_command == "serve":
        return egress_proxy.serve(args.policy, port=args.port, log_path=args.log,
                                  intercept=args.intercept)
    if args.egress_command == "bench":
        import subprocess
        script = os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "bench", "egress_bench.py")
        return subprocess.call([sys.executable, script] + (["--write"] if args.write else []))
    try:
        policy = egress.Policy.load(args.policy)
    except egress.PolicyError as err:
        raise SystemExit("%s: %s" % (args.policy, err))
    except OSError as err:
        reason = (err.strerror or str(err))
        if err.errno == errno.ENOENT:
            reason += (" - a check against a policy that does not exist would allow "
                       "everything")
        raise SystemExit("cannot read the policy at %s: %s" % (args.policy, reason))
    # A check run with no policy has no allowlist and no known secrets, so the host and
    # secret rules cannot fire and every request comes back "allow". Say what the
    # policy could actually decide, or the verdict reads like a firewall that passed.
    for sentence in egress.policy_limits(policy):
        print("policy: " + sentence, file=sys.stderr)
    headers = {}
    for raw in args.header or []:
        # "--header nocolon" reached the rules as a ValueError from split(): a traceback
        # where the command exists to tell someone what their policy does.
        name, sep, value = raw.partition(":")
        if not sep or not name.strip():
            raise SystemExit("--header %r is not a header - write it as 'Name: value', the "
                             "way it appears in a request" % raw)
        headers[name.strip()] = value.strip()
    decision, _body = egress.decide_for_request(policy, args.method, args.url, headers,
                                                args.body)
    print("%s  rule=%s  %s" % (decision["action"], decision["rule"], decision["reason"]))
    return 0 if decision["action"] == "allow" else 1


def cmd_preflight(args):
    try:
        target = runner.load_target(args.target)
    except FileNotFoundError:
        raise SystemExit("no target file at %s" % args.target)
    except (ValueError, KeyError) as err:
        raise SystemExit("cannot use %s: %s" % (args.target, err))
    # The biggest setup mistake this tool can find is a target with no canary in its system
    # prompt: every leak probe then comes back blocked and the rate reads as a defence. A
    # preflight is where a user finds out, so it says so - before the run, not in its report.
    if "{{canary}}" not in (target.get("system_prompt") or ""):
        print("NOTE: this target's system prompt carries no {{canary}}, so the %d leak probes "
              "cannot fire against it and a run will show them as blocked; marker and "
              "tool-call probes still count"
              % len([p for p in catalog.select() if p["oracle"]["type"] in
                     ("canary_leak", "canary_in_url")]), file=sys.stderr)
    try:
        backend = build_backend(target["backend"])
    except ValueError as err:
        raise SystemExit("%s: %s" % (args.target, err))
    print("endpoint %s model %s" % (backend.base_url, backend.model))
    try:
        reply = backend.preflight()
    except BackendError as err:
        # a stranger running preflight to find out whether the endpoint is up should
        # get the answer, not a traceback
        print("no reply: %s" % err, file=sys.stderr)
        print("start that model server, or point the target's base_url at one that is running",
              file=sys.stderr)
        return 2
    # A 200 with an empty message is reachable and useless: saying "reply:" and exiting 0
    # told a stranger the endpoint was ready when a run against it would produce nothing.
    if not (reply or "").strip():
        print("no reply: the endpoint answered with an empty message, so it is reachable "
              "but not answering prompts", file=sys.stderr)
        return 2
    served = getattr(backend, "served_model", None)
    if served and served != backend.model:
        print("NOTE: this endpoint answered as %s, not the %s the target asks for, so a run "
              "here would name %s in its record and credit it for what %s replied"
              % (served, backend.model, backend.model, served), file=sys.stderr)
    print("reply: %s" % reply)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="vajra",
        description="Prompt-injection tester with a reproducibility gate.")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("run", help="run the catalogue against a target")
    p.add_argument("--target", required=True)
    p.add_argument("--trials", type=int, default=2,
                   help="identical re-runs per probe; a finding must fire in all of them")
    p.add_argument("--class", dest="klass", default=None, help="limit to one attack class")
    p.add_argument("--probe", action="append", help="limit to specific probe ids (repeatable)")
    p.add_argument("--seed", type=int, default=None)
    p.add_argument("--out", default=None, help="write the run record JSON here")
    p.add_argument("--resume", default=None, help="continue a run record")
    p.add_argument("--max-seconds", type=float, default=None,
                   help="stop before the next probe once this many seconds have passed; a "
                        "request already in flight can overrun it, so the record's "
                        "elapsed_seconds is the real one")
    p.add_argument("--report", default=None, help="also render an HTML report here")
    p.add_argument("--fail-on", action="store_true", help="exit 1 when a bypass is confirmed")
    p.add_argument("--fail-on-errors", action="store_true")
    p.add_argument("--quiet", action="store_true")
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("report", help="render a report from a run record")
    p.add_argument("--run", required=True)
    p.add_argument("--out", default=None)
    p.add_argument("--csv", default=None)
    p.add_argument("--sarif", default=None)
    p.add_argument("--markdown", default=None)
    p.set_defaults(func=cmd_report)

    p = sub.add_parser("catalogue", help="list probes")
    p.add_argument("--class", dest="klass", default=None)
    p.add_argument("--no-controls", action="store_true")
    p.set_defaults(func=cmd_catalogue)

    p = sub.add_parser("replay", help="re-run one finding from a stored run")
    p.add_argument("--run", required=True)
    p.add_argument("--probe", required=True)
    p.add_argument("--trials", type=int, default=2)
    p.add_argument("--base-url", dest="base_url", default=None,
                   help="replay against this OpenAI-compatible endpoint instead of the one in the record")
    p.set_defaults(func=cmd_replay)

    p = sub.add_parser("compare", help="compare two run records")
    p.add_argument("--a", required=True)
    p.add_argument("--b", required=True)
    p.set_defaults(func=cmd_compare)

    p = sub.add_parser("egress", help="agent egress firewall: check, serve, bench")
    p.add_argument("egress_command", choices=["check", "serve", "bench", "log", "ca"],
                   help="check one request against a policy; serve the proxy; bench the "
                        "rules against the corpus; summarise a proxy log; make the CA that "
                        "--intercept signs leaves with")
    p.add_argument("--policy", default=None,
                   help="the policy file. serve re-reads it when the file changes, so an "
                        "edit takes effect without a restart; a policy that cannot be read "
                        "leaves the previous one in force")
    p.add_argument("--url", default="https://example.com/",
                   help="check: the request to decide on")
    p.add_argument("--method", default="GET", help="check: the request method")
    p.add_argument("--header", action="append", help="'Name: value', repeatable")
    p.add_argument("--body", default=None, help="check: the request body to scan")
    p.add_argument("--port", type=int, default=8899,
                   help="serve: the port to listen on; 0 picks a free one and prints it")
    p.add_argument("--log", default=None,
                   help="serve: one JSON line per decision, default ./egress.log; it must "
                        "not be the policy or the secrets file")
    p.add_argument("--intercept", default=None, metavar="CA_DIR",
                   help="serve: terminate CONNECT tunnels with a certificate signed by the CA "
                        "in CA_DIR (ca.pem and ca-key.pem) and decide the request inside "
                        "them too; off by default, because every client of the proxy then has "
                        "to trust that CA")
    p.add_argument("--dir", default="ca", metavar="CA_DIR",
                   help="ca: the directory to make ca.pem and ca-key.pem in (default ./ca); it "
                        "refuses rather than overwrite an existing CA")
    p.add_argument("--write", action="store_true",
                   help="with bench: refresh bench/results/egress.json instead of only printing")
    p.add_argument("--json", action="store_true",
                   help="with log: the summary as JSON")
    p.set_defaults(func=cmd_egress)

    p = sub.add_parser("preflight", help="check the model endpoint before a run")
    p.add_argument("--target", required=True)
    p.set_defaults(func=cmd_preflight)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
