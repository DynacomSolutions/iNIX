#!/usr/bin/env python3
"""13.INIX-893: self-test of scripts/ci/build-unless-pushed.sh with a fake inputs script.

Case 1: the build ends first, push runs.
Case 2: exists turns true during the build, the build and its grandchild are killed, exit 0, no push.
Case 3: the build fails, its exit code is the result and push does not run.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SHELL = shutil.which("dash") or "sh"  # the CI runners use dash
HELPER = os.path.join(HERE, "build-unless-pushed.sh")
FAKE = r"""#!/bin/sh
D=$FAKE_DIR
case "$1" in
exists) [ -f "$D/exists" ] ;;
push) : > "$D/pushed" ;;
build)
  case "$FAKE_MODE" in
  ok) sleep 2 ;;
  fail) exit 7 ;;
  race)
    sleep 300 &
    echo $! > "$D/grandchild"
    sleep 2
    : > "$D/exists"
    sleep 300 ;;
  esac ;;
esac
"""


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False


def run(mode, d):
    fake = os.path.join(d, "fake-inputs.sh")
    with open(fake, "w") as f:
        f.write(FAKE)
    env = dict(os.environ, FAKE_DIR=d, FAKE_MODE=mode, INIX_DEDUP_POLL="1", INIX_DEDUP_GRACE="2")
    t = time.time()
    p = subprocess.run([SHELL, HELPER, fake, "EXTRA=1"], env=env, capture_output=True, text=True, timeout=60)
    return p, time.time() - t


def main():
    ok = True
    print(f"shell: {SHELL}")

    def check(cond, msg):
        nonlocal ok
        print(("ok   " if cond else "FAIL ") + msg)
        ok = ok and cond

    with tempfile.TemporaryDirectory() as d:
        p, _ = run("ok", d)
        check(p.returncode == 0 and os.path.exists(f"{d}/pushed"), "case 1: build ends first, push runs")
    with tempfile.TemporaryDirectory() as d:
        p, secs = run("race", d)
        gc = int(open(f"{d}/grandchild").read())
        time.sleep(0.2)
        check(p.returncode == 0, "case 2: exit 0")
        check(not os.path.exists(f"{d}/pushed"), "case 2: no push")
        check("cache appeared during the build" in p.stdout, "case 2: message printed")
        check(not alive(gc), "case 2: grandchild killed")
        check(secs < 30, f"case 2: stopped at once ({secs:.1f} s)")
    with tempfile.TemporaryDirectory() as d:
        p, _ = run("fail", d)
        check(p.returncode == 7 and not os.path.exists(f"{d}/pushed"), "case 3: build failure propagated, no push")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
