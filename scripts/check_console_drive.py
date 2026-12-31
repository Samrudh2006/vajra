#!/usr/bin/env python3
"""Run the console drive in the gate, against a copy of the page, with and without flags.

Why this exists: the drive is a script nobody runs in the gate, and it broke that way. A
tool-call loop added to it read a list built only inside one flag's branch, so a plain
invocation - the one a person makes - died with UnboundLocalError, and it stayed that way for
a fire because every run that night happened to pass --differential. A drive that only works
with the flags its author happened to use is the same fault as a check that cannot read its
subject.

It is hermetic: the files the page needs are copied into a temporary directory and served from
localhost, so this does not depend on the deployed site and does not go red when Pages is
publishing. Two runs, in the order a person would: no flags at all, then --differential.

    python3 scripts/check_console_drive.py

Exits 3 with "unverified" when the browser or websocket-client is not here, the way the other
browser drives do - a guard that cannot run its subject is not a pass.

Two different reds, and the difference matters when one of them appears:

  "unverified the drive with <label> could not run"  the drive itself exited 3 - it could not
      look (no browser, no websocket-client, the page would not load). The guard exits 3 only
      when every way it ran was unverified; one unverified run beside a passing one is reported
      and does not fail the build.
  "FAIL the drive with <label> exited 1"  the drive ran and the page answered wrongly. That is
      a failure of the page and the guard exits 1.
"""

from __future__ import annotations

import argparse
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DRIVE = os.path.join(ROOT, "scripts", "verify_live_console.py")
# everything the page asks for when it loads and when a visitor uses it
NEEDED = ["console.html", "index.html", "oracle.js", "mech.js", "catalogue.json",
          "fonts/console.css", "fonts/index.css", "fonts/subset/Archivo.woff2",
          "fonts/subset/Fraunces-600.woff2", "fonts/subset/Mono.woff2",
          "bench/results/summary.json", "bench/results/qwen2.5-0.5b-bare.json"]


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def stage(directory: str) -> list:
    missing = []
    for rel in NEEDED:
        source = os.path.join(ROOT, rel)
        if not os.path.exists(source):
            missing.append(rel)
            continue
        target = os.path.join(directory, rel)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copy2(source, target)
    return missing


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--keep", action="store_true", help="leave the staged copy behind")
    args = parser.parse_args(argv)
    try:
        import websocket  # noqa: F401,PLC0415
    except ImportError:
        print("unverified: websocket-client is not installed, so the drive was not run",
              file=sys.stderr)
        return 3
    if not (shutil.which("google-chrome") or shutil.which("chromium")):
        print("unverified: no Chrome on this machine, so the drive was not run", file=sys.stderr)
        return 3

    work = tempfile.mkdtemp(prefix="vajra-drive-")
    server = None
    try:
        missing = stage(work)
        if missing:
            print("FAIL the drive's copy is missing %s" % ", ".join(missing), file=sys.stderr)
            return 1
        port = free_port()
        server = subprocess.Popen([sys.executable, "-m", "http.server", str(port),
                                   "--bind", "127.0.0.1"], cwd=work,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        url = "http://127.0.0.1:%d/console.html" % port
        for _ in range(80):
            try:
                with urllib.request.urlopen(url, timeout=1):
                    break
            except Exception:
                time.sleep(0.1)
        else:
            print("FAIL the staged copy never answered on %s" % url, file=sys.stderr)
            return 1

        runs = [("no flags", []), ("--differential", ["--differential"])]
        problems = 0
        unverified = []
        for label, flags in runs:
            done = subprocess.run([sys.executable, DRIVE, "--url", url] + flags,
                                  capture_output=True, text=True, timeout=300)
            tail = [line for line in (done.stdout + done.stderr).splitlines() if line.strip()]
            if done.returncode == 3:
                # the drive says it could not run; that is not a failure of the page, and it is
                # not a pass either
                unverified.append(label)
                print("unverified the drive with %s could not run: %s"
                      % (label, (tail[-1] if tail else "")[:110]))
                continue
            if done.returncode != 0:
                problems += 1
                print("FAIL the drive with %s exited %d" % (label, done.returncode),
                      file=sys.stderr)
                for line in tail[-6:]:
                    print("     " + line[:150], file=sys.stderr)
            else:
                print("ok   the drive with %-14s passed  %s"
                      % (label, (tail[-1] if tail else "")[:110]))
        if problems:
            return 1
        if len(unverified) == len(runs):
            print("unverified: every way the drive was run reported that it could not run, so "
                  "the console was not driven")
            return 3
        print("ok   the console drive ran %d way(s) against a staged copy of the page: %s"
              % (len(runs), " and ".join(label for label, _flags in runs)))
        return 0
    finally:
        if server is not None:
            server.terminate()
            try:
                server.wait(timeout=10)
            except Exception:
                server.kill()
        if args.keep:
            print("staged copy left at %s" % work)
        else:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
