"""What a proxy log says, without opening it in an editor.

`vajra egress serve` writes one JSON line per decision, and until now nothing in the tool
read that file back: an operator with a day of traffic had a wall of JSONL and no answer to
"what did it block". This summarises a log: how many decisions of each action, which rule
decided them, which hosts were refused most, and how many lines could not be read.

A line that does not parse is counted and named, never skipped quietly - a log with three
unreadable lines is a log whose totals are not the totals.
"""

from __future__ import annotations

import collections
import json


def summarise(text):
    """Summarise log text. Returns a dict; every count is derived from the lines here."""
    actions = collections.Counter()
    rules = collections.Counter()
    hosts = collections.Counter()
    blocked_hosts = collections.Counter()
    malformed = []
    total = 0
    tunnels = 0

    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            malformed.append(number)
            continue
        if not isinstance(entry, dict):
            malformed.append(number)
            continue
        total += 1
        action = entry.get("action") or "unknown"
        actions[action] += 1
        rules[entry.get("rule") or "unknown"] += 1
        # A tunnel is a decision of its own, and with interception on the request inside it is a
        # second one for the same client request. Counted apart so the total can say so: a
        # reader who takes the decision count for the request count is out by the tunnels.
        if (entry.get("method") or "").upper() == "CONNECT":
            tunnels += 1
        host = entry.get("host")
        if not host:
            # the log records the redacted URL, not a host field, for HTTP requests
            url = entry.get("url") or ""
            if "://" in url:
                host = url.split("://", 1)[1].split("/", 1)[0]
            else:
                # A CONNECT line carries "host:port" and no scheme. Read against real
                # output, this case was dropping every tunnel out of the host counts,
                # because the scheme test found no "://" and left the host empty.
                host = url.split("/", 1)[0]
        # A CONNECT line names host:port, so the same host would be counted twice - once
        # as api.github.com and once as api.github.com:443 - and "refused most" would
        # split the answer between them.
        if host.startswith("["):
            host = host.split("]", 1)[0] + "]"
        elif ":" in host and host.rsplit(":", 1)[1].isdigit():
            host = host.rsplit(":", 1)[0]
        if host:
            hosts[host] += 1
            if action == "block":
                blocked_hosts[host] += 1

    return {
        "decisions": total,
        "tunnels": tunnels,
        "by_action": dict(actions.most_common()),
        "by_rule": dict(rules.most_common()),
        "hosts": dict(hosts.most_common()),
        "blocked_hosts": dict(blocked_hosts.most_common()),
        "malformed_lines": malformed,
    }


def format_summary(summary, top=5):
    """The summary as lines of text, the way an operator reads it in a terminal."""
    if not summary["decisions"]:
        out = ["no decisions in this log"]
        if summary["malformed_lines"]:
            out.append("%d line(s) could not be read: %s"
                       % (len(summary["malformed_lines"]),
                          ", ".join(str(n) for n in summary["malformed_lines"][:10])))
        return out

    out = ["%d decision(s)" % summary["decisions"]]
    if summary.get("tunnels"):
        # With --intercept every HTTPS request is two decisions: the tunnel, then the request
        # inside it. Said here, in the first line, because that is the number a reader takes
        # for the traffic.
        out.append("  %d of them CONNECT tunnel(s) - with TLS interception on, the request "
                   "inside a tunnel is a second decision, so this total is not the number of "
                   "requests" % summary["tunnels"])
    for action, count in summary["by_action"].items():
        out.append("  %-7s %d" % (action, count))
    out.append("by rule:")
    for rule, count in summary["by_rule"].items():
        out.append("  %-24s %d" % (rule, count))
    if summary["blocked_hosts"]:
        out.append("hosts refused most:")
        for host, count in list(summary["blocked_hosts"].items())[:top]:
            out.append("  %-32s %d" % (host, count))
    if summary["malformed_lines"]:
        out.append("%d line(s) could not be read: %s - the totals above are of the lines "
                   "that could"
                   % (len(summary["malformed_lines"]),
                      ", ".join(str(n) for n in summary["malformed_lines"][:10])))
    return out
