#!/usr/bin/env python3
"""This repository lands with its own copy of the fleet's landing script, and the copy is checked.

`scripts/push.sh` is byte-identical to the canonical file in soc-suite at `tools/push.sh`, whose
sha256 is recorded below. The point is that a clone can land itself: a landing path that calls a
file outside the repository - `/workspace/push.sh`, or worse a wrapper in `/tmp` - dies after its
gate has already passed when the box is rebuilt, and nobody is told. vajra's path named
`/tmp/land_push.sh` until 2027-01-02, and that file no longer existed.

Drift is a red rather than a surprise: change the canonical file, update the constant here, and
every copy that was not updated says so by name.
"""
from __future__ import annotations

import hashlib
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COPY = os.path.join(ROOT, "scripts", "push.sh")

# sha256 of soc-suite's tools/push.sh, which is the record of the fleet's landing script.
CANONICAL_SHA256 = "cf2e9862399fa3a3c0b75a8ab0d1ed1598db6dcfb8b3d92591bc2d53e3721111"


def main(argv=None) -> int:
    """`argv` is accepted and ignored: every guard here is callable from a test without sys.argv."""

    try:
        with open(COPY, "rb") as handle:
            digest = hashlib.sha256(handle.read()).hexdigest()
    except OSError as exc:
        print("PROBLEM scripts/push.sh is not readable: %s" % exc)
        return 1
    if digest != CANONICAL_SHA256:
        print("PROBLEM scripts/push.sh hashes to %s, not to the canonical %s in soc-suite's "
              "tools/push.sh: a copy that has drifted lands differently from every other repo, "
              "and the difference is invisible until a landing behaves unlike the rest"
              % (digest[:16], CANONICAL_SHA256[:16]))
        return 1
    print("ok    scripts/push.sh is the canonical landing script (%s)" % digest[:16])
    return 0


if __name__ == "__main__":
    sys.exit(main())
