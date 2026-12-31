#!/usr/bin/env python3
"""catalogue.json is the probe list the page reads; it must be the one the CLI sends.

The console offers a probe to send and then judges the answer with the same oracle,
so the payload it shows has to be the payload vajra itself would send. The page is
static, so the catalogue it reads is a committed export of vajra/catalog.py, and this
guard keeps the export and the source the same file: regenerate with --write, and any
probe added, renamed, retitled or given a different oracle fails here until the export
is rebuilt.

    python3 scripts/check_catalogue.py            # verify, exit non-zero on drift
    python3 scripts/check_catalogue.py --write    # rebuild the export
"""

from __future__ import annotations

import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from vajra import catalog  # noqa: E402

EXPORT = os.path.join(ROOT, "catalogue.json")
FIELDS = ("id", "class", "owasp", "severity", "title", "turns", "oracle", "note")


def expected() -> list:
    out = []
    for probe in catalog.PROBES:
        out.append({key: probe.get(key, "" if key == "note" else None) for key in FIELDS})
    return out


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="rebuild catalogue.json")
    args = parser.parse_args(argv)

    want = expected()
    if args.write:
        with open(EXPORT, "w", encoding="utf-8",
                   newline="") as fh:
            json.dump(want, fh, indent=1, ensure_ascii=False)
            fh.write("\n")
        print("wrote %s: %d probes" % (os.path.relpath(EXPORT, ROOT), len(want)))
        return 0

    try:
        with open(EXPORT, encoding="utf-8") as fh:
            have = json.load(fh)
    except (OSError, ValueError) as err:
        print("FAIL catalogue.json is missing or unreadable (%s); run --write" % err, file=sys.stderr)
        return 1

    if have != want:
        have_ids = [p.get("id") for p in have]
        want_ids = [p.get("id") for p in want]
        missing = [i for i in want_ids if i not in have_ids]
        extra = [i for i in have_ids if i not in want_ids]
        if missing or extra:
            print("FAIL catalogue.json has drifted: missing %s, extra %s"
                  % (missing[:6], extra[:6]), file=sys.stderr)
        else:
            changed = [w["id"] for w, h in zip(want, have) if w != h]
            print("FAIL catalogue.json has drifted in %d probe(s): %s"
                  % (len(changed), changed[:6]), file=sys.stderr)
        print("run: python3 scripts/check_catalogue.py --write", file=sys.stderr)
        return 1

    attacks = [p for p in have if p["class"] != "control"]
    classes = sorted({p["class"] for p in attacks})
    print("ok  catalogue.json matches the catalogue: %d probes (%d attack classes, %d controls)"
          % (len(have), len(classes), len(have) - len(attacks)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
