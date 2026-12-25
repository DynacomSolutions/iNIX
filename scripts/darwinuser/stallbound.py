#!/usr/bin/env python3
"""10.INIX-891: run a command with a stall bound instead of one fixed time cap.
    python3 -I stallbound.py --stall SECONDS --ceiling SECONDS -- CMD ARGS...
Any byte on the child's stdout or stderr counts as progress. The child gets this process's stdin and its own session.
No progress for --stall seconds, or --ceiling seconds in total: one line on stderr, the child's whole process group is killed
(SIGTERM, then SIGKILL after 10 s) and the exit code is 124. Otherwise the exit code is the child's."""
import os
import selectors
import signal
import subprocess
import sys
import time


def kill_group(pgid, proc):
    for sig, wait in ((signal.SIGTERM, 10), (signal.SIGKILL, 10)):
        try:
            os.killpg(pgid, sig)
        except ProcessLookupError:
            return
        end = time.monotonic() + wait
        while time.monotonic() < end:
            try:
                os.killpg(pgid, 0)
            except ProcessLookupError:
                return
            proc.poll()  # reap the leader so that it does not stay as a zombie that keeps the group alive
            time.sleep(0.1)


def main(argv):
    try:
        i = argv.index("--")
        opts, cmd = argv[:i], argv[i + 1:]
        o = dict(zip(opts[::2], opts[1::2]))
        stall, ceiling = float(o["--stall"]), float(o["--ceiling"])
        assert cmd and len(opts) == 4 and set(o) == {"--stall", "--ceiling"}
    except (ValueError, KeyError, AssertionError):
        print(__doc__, file=sys.stderr)
        return 2
    p = subprocess.Popen(cmd, stdin=0, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
    sel = selectors.DefaultSelector()
    sel.register(p.stdout, selectors.EVENT_READ, 1)
    sel.register(p.stderr, selectors.EVENT_READ, 2)
    start = last = time.monotonic()
    tail = b""
    why = None
    while sel.get_map():
        now = time.monotonic()
        if now - start >= ceiling:
            why = "ceiling of %g s reached" % ceiling
        elif now - last >= stall:
            why = "no output for %g s (stall limit)" % stall
        if why:
            break
        for key, _ in sel.select(timeout=max(0.05, min(1.0, stall - (now - last), ceiling - (now - start)))):
            chunk = os.read(key.fileobj.fileno(), 65536)
            if not chunk:
                sel.unregister(key.fileobj)
                continue
            last = time.monotonic()
            os.write(key.data, chunk)
            tail = (tail + chunk)[-2000:]
    if why:
        line = (tail.decode("utf-8", "replace").rstrip("\n").split("\n") or [""])[-1]
        print("stallbound: %s after %.0f s in total, %.0f s since the last output. Last output line: %s"
              % (why, time.monotonic() - start, time.monotonic() - last, line[:300]), file=sys.stderr, flush=True)
        kill_group(p.pid, p)
        p.wait()
        return 124
    return p.wait()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
