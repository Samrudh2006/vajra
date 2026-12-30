#!/usr/bin/env python3
"""Every backend shape the code accepts is documented, and every shape a target asks for exists.

`build_backend` used to accept one wire shape and answer anything else with "unknown backend
type: ... (supported: openai_compat)". A second shape turns that sentence into a list, and a
list in three places - the registry, the README, the targets - is three places to drift: a
type added to the code and left out of the docs is invisible to the reader who needs it, and a
target naming a type the code does not have is a run that dies at its first request.

What this checks, all of it from the live code rather than from a copy of it:

* every type in `vajra.backends.BACKENDS` builds a backend whose `describe()` names that type,
  so a registry entry cannot be a name with nothing behind it;
* the unknown-type sentence lists every one of them, so the error a user reads is the whole
  truth about what the tool accepts;
* the README carries a backend block for each type - the example a reader copies;
* every `targets/*.json` names a type that exists.

    python3 scripts/check_backend_types.py
"""

from __future__ import annotations

import glob
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from vajra import backends  # noqa: E402  (after the path insert, from the tree under test)


def readme() -> str:
    path = os.path.join(ROOT, "README.md")
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except OSError as exc:
        raise SystemExit("UNVERIFIED cannot read README.md: %s" % exc)


def targets() -> list:
    found = []
    for path in sorted(glob.glob(os.path.join(ROOT, "targets", "*.json"))):
        try:
            with open(path, encoding="utf-8") as fh:
                spec = json.load(fh)
        except (OSError, ValueError) as exc:
            found.append((path, None, "cannot be read: %s" % exc))
            continue
        found.append((path, ((spec or {}).get("backend") or {}).get("type", "openai_compat"),
                      None))
    return found


def main(argv=None) -> int:
    kinds = sorted(backends.BACKENDS)
    if not kinds:
        print("FAIL the backend registry is empty, so no target can be built",
              file=sys.stderr)
        return 1
    problems = []

    for kind in kinds:
        example = backends.EXAMPLES.get(kind)
        if not example:
            problems.append("%s is in the registry with no example, so a reader has no "
                            "backend block to copy" % kind)
            continue
        spec = json.loads(example)
        try:
            built = backends.build_backend(spec)
        except Exception as exc:  # a registry entry that cannot build is the bug itself
            problems.append("%s cannot be built from its own example (%s): %s"
                            % (kind, example, exc))
            continue
        described = built.describe()
        if described.get("type") != kind:
            problems.append("%s builds a backend that describes itself as %r, so a record "
                            "would name a shape the target did not ask for"
                            % (kind, described.get("type")))
        if kind not in readme():
            problems.append("%s is a backend type the code accepts and README.md never names, "
                            "so a reader cannot find it" % kind)
        elif re.search(r'"type"\s*:\s*"%s"' % re.escape(kind), readme()) is None:
            problems.append("README.md names %s but carries no backend block for it, and the "
                            "block is what a reader copies" % kind)

    try:
        backends.build_backend({"type": "nope", "base_url": "http://x", "model": "m"})
    except ValueError as exc:
        said = str(exc)
        for kind in kinds:
            if kind not in said:
                problems.append("the unknown-type sentence leaves out %s, so a user told their "
                                "type is wrong is not told the one that works: %r" % (kind, said))
    else:
        problems.append("an unknown backend type was accepted instead of refused")

    found = targets()
    for path, kind, problem in found:
        name = os.path.relpath(path, ROOT)
        if problem:
            problems.append("%s %s" % (name, problem))
        elif kind not in kinds:
            problems.append("%s asks for backend type %r, which build_backend does not accept "
                            "(it has: %s)" % (name, kind, ", ".join(kinds)))

    if problems:
        for problem in problems:
            print("FAIL " + problem, file=sys.stderr)
        return 1
    print("ok   %d backend type(s) documented and buildable (%s), %d target(s) name one of them"
          % (len(kinds), ", ".join(kinds), len(found)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
