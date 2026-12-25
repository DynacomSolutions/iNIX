#!/usr/bin/env python3
"""13.INIX-905: run one oras read with an idle watchdog (python3 -I oras-replica-idle.py IDLE PATH LABEL TRIES -- CMD...). Used by oras-replica.sh.

Run 45607976205 (PR #1046): `oras pull` of three toolchain images took 11 min in one job (22 s of CPU) and about 1 min in the other jobs of the run. The reads had
no limit, so a stalled transfer held the job until TCP gave up. Here CMD runs as a child in the group of the caller, not in a new session. So a kill of the
caller's group (source_cache.py does this) also ends CMD. The shim runs this helper with exec, so a signal to the shim's PID reaches the helper.
Every second the bytes below PATH (the -o folder of `oras pull`, or the --output file of `oras blob fetch`) are counted. If they do not change for IDLE seconds
(also from the start: no first byte), CMD and its children are killed and the try counts as a stall. A stall is tried again, up to TRIES tries in all.
Any other failure ends at once with the exit code of CMD, as without this helper. A slow transfer that keeps writing bytes is never killed.
  exit code   0 or the code of the last try of CMD (128 plus the number for a signal); 124 when the last try stalled.
  One line on stderr: "ci: oras LABEL: N s, try K of TRIES, ok|failed|stalled".
IDLE of 0 or less, or a value that is not a number, switches the watch off (CMD runs once, still logged). Test: scripts/ci/selftest_oras_idle.py.
"""
import ctypes, os, signal, subprocess, sys, time

STALL = 124


def size(path):
    """All bytes below path (a file or a folder). A path that is not there yet counts as 0."""
    try:
        if os.path.isfile(path): return os.stat(path).st_size
        total = 0
        for root, _dirs, files in os.walk(path):
            for f in files:
                try: total += os.lstat(os.path.join(root, f)).st_size
                except OSError: pass
        return total
    except OSError:
        return 0


def children(pid):
    """The PIDs of all descendants of pid (Linux /proc)."""
    kids = {}
    try:
        for e in os.listdir("/proc"):
            if not e.isdigit(): continue
            try: kids.setdefault(int(open(f"/proc/{e}/stat").read().rsplit(")", 1)[1].split()[1]), []).append(int(e))
            except (OSError, ValueError, IndexError): pass
    except OSError: return []
    out, todo = [], [pid]
    while todo:
        for k in kids.get(todo.pop(), []): out.append(k); todo.append(k)
    return out


def kill(p):
    """Kill CMD and its descendants and reap CMD."""
    if p is None: return
    for k in children(p.pid):
        try: os.kill(k, signal.SIGKILL)
        except OSError: pass
    try: p.kill()
    except OSError: pass
    try: p.wait(timeout=10)
    except subprocess.SubprocessError: pass


def die_with_parent():
    """In the child: SIGKILL it when this helper dies (Linux), so a kill of the caller's group leaves no orphan."""
    try: ctypes.CDLL(None).prctl(1, signal.SIGKILL)
    except (OSError, AttributeError): pass


def attempt(cmd, path, idle):
    """One try. Returns the exit code of CMD, or STALL after idle seconds with no change in the bytes below path."""
    box = [None]

    def term(signum, _frame):
        kill(box[0]); sys.exit(128 + signum)
    signal.signal(signal.SIGTERM, term); signal.signal(signal.SIGINT, term)
    p = box[0] = subprocess.Popen(cmd, preexec_fn=die_with_parent)
    tick = max(0.05, min(1.0, idle / 4)) if idle > 0 else None
    last, seen = time.monotonic(), -1
    try:
        while True:
            try: rc = p.wait(timeout=tick); break
            except subprocess.TimeoutExpired: pass
            n = size(path)
            if n != seen: seen, last = n, time.monotonic()
            elif time.monotonic() - last > idle:
                kill(p); return STALL
    except BaseException:
        kill(p); raise
    box[0] = None
    return 128 - rc if rc < 0 else rc


def num(v):
    try: return float(v)
    except ValueError: return 0.0


def main(argv):
    if len(argv) < 7 or argv[5] != "--":
        print("usage: oras-replica-idle.py IDLE PATH LABEL TRIES -- CMD...", file=sys.stderr); return 2
    idle, path, label, tries, cmd = num(argv[1]), argv[2], argv[3], max(1, int(argv[4])), argv[6:]
    rc = STALL
    for k in range(1, tries + 1):
        t = time.monotonic()
        rc = attempt(cmd, path, idle)
        secs = int(time.monotonic() - t + 0.5)
        state = "stalled" if rc == STALL else "ok" if rc == 0 else "failed"
        print(f"ci: oras {label}: {secs} s, try {k} of {tries}, {state}" + (f" (no new bytes for {idle:g} s, killed)" if rc == STALL else ""), file=sys.stderr, flush=True)
        if rc != STALL: break
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv))
