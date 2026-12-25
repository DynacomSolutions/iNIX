#!/usr/bin/env python3
"""13.INIX-905: the oras shim ends a stalled pull and keeps a slow one (python3 -I selftest_oras_idle.py; offline, about 30 s).

Run 45607976205 (PR #1046): one pull of three toolchain images took 11 min in one job and 1 min in the others. oras.real is a script that
writes into the -o folder as the case says. INIX_ORAS_PULL_IDLE is 2 s here. Cases:
  fast          a pull that ends at once: exit 0, one replica call, one log line "try 1 of 1, ok", no kill
  slow          a pull that writes a few bytes for 6 s (three times the idle time) is not killed
  stall-replica the replica writes a little, then hangs (with a child): killed after the idle time, the primary serves it. No process is left
  stall-primary the primary hangs once: the second try works ("try 2 of 2")
  stall-always  the primary hangs always: exit 124 after two tries
  fail          an ordinary failure is not retried by the watchdog (one try), the shim falls back as before
  blob-fetch    a blob fetch is watched by its --output file
  no-helper     a shim without the helper beside it runs the call as before (no log line)
  off           INIX_ORAS_PULL_IDLE=0 runs the call as before
  manifest      a manifest fetch is not watched
  group-kill    a SIGKILL to the whole group of the shim (as source_cache.py does) leaves no oras process behind
  term-shim     a SIGTERM to the PID of the shim stops the real oras too
  signal-code   oras that dies from a signal gives exit 137 as before
  bad-idle      INIX_ORAS_PULL_IDLE=2m (not a number) runs the call as before
"""
import os, shutil, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
PRIMARY, REPLICA = "reg.test:5000", "replica.test:5000"
FAKE = r"""#!/bin/sh
case "$*" in *replica.test*) h=replica ;; *) h=primary ;; esac
echo "$1 $h" >> "$FAKE_LOG"
n=$(grep -c "^$1 $h\$" "$FAKE_LOG")
mode=$(eval echo \${FAKE_$h:-ok})
[ "$1" = pull ] || [ "$1" = blob ] || exit 0
out=; prev=
for a in "$@"; do case $prev in -o | --output) out=$a ;; esac; prev=$a; done
[ "$1" != pull ] || mkdir -p "$out"
dest=$out; [ "$1" != pull ] || dest=$out/f
[ "$mode" != stall1 ] || { if [ "$n" -ge 2 ]; then mode=ok; else mode=stall; fi; }
case $mode in
ok) echo data > "$dest" ;;
sig) kill -9 $$ ;;
fail) echo "Error: not found" >&2; exit 1 ;;
slow) i=0; while [ $i -lt 12 ]; do echo x >> "$dest"; sleep 0.5; i=$((i + 1)); done ;;
stall) echo x > "$dest"; sleep 300 & echo "$!" >> "$FAKE_PIDS"; echo "$$" >> "$FAKE_PIDS"; wait ;;
esac
exit 0
"""


def alive(pid):
    try: os.kill(int(pid), 0)
    except (OSError, ValueError): return False
    try: return "Z" not in open(f"/proc/{int(pid)}/stat").read().rsplit(")", 1)[1].split()[0]
    except OSError: return False


def main():
    tmp = None
    try: return run_all()
    finally:
        if tmp_dir: shutil.rmtree(tmp_dir, ignore_errors=True)


tmp_dir = None


def run_all():
    global tmp_dir
    tmp = tmp_dir = tempfile.mkdtemp(prefix="selftest-oras-idle-", dir=os.environ.get("TMPDIR"))
    b = os.path.join(tmp, "bin"); os.makedirs(b)
    shutil.copy(os.path.join(HERE, "oras-replica.sh"), os.path.join(b, "oras")); os.chmod(os.path.join(b, "oras"), 0o755)
    shutil.copy(os.path.join(HERE, "oras-replica-idle.py"), os.path.join(b, "oras-replica-idle.py"))
    nb = os.path.join(tmp, "nobin"); os.makedirs(nb)
    shutil.copy(os.path.join(HERE, "oras-replica.sh"), os.path.join(nb, "oras")); os.chmod(os.path.join(nb, "oras"), 0o755)
    for d in (b, nb):
        real = os.path.join(d, "oras.real"); open(real, "w").write(FAKE); os.chmod(real, 0o755)
    scratch = os.path.join(tmp, "scratch"); os.makedirs(scratch)
    log, pids = os.path.join(tmp, "calls.log"), os.path.join(tmp, "pids")
    bad = []

    def run(args=None, shim=b, idle="2", **modes):
        open(log, "w").close(); open(pids, "w").close()
        out = os.path.join(tmp, "out"); shutil.rmtree(out, ignore_errors=True)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("INIX_", "RUNWARDEN_", "ACTIONS_", "REGISTRY_", "FAKE_"))}
        env.update({"HOME": tmp, "INIX_CI_REGISTRY": PRIMARY, "INIX_CI_REGISTRY_READ": modes.pop("read", REPLICA), "CI_SCRATCH": scratch, "TMPDIR": scratch,
                    "FAKE_LOG": log, "FAKE_PIDS": pids, "INIX_ORAS_PULL_IDLE": idle, **{f"FAKE_{k}": v for k, v in modes.items()}})
        a = args or ["pull", "--plain-http", f"{PRIMARY}/ci/x:k", "-o", out]
        t = time.monotonic()
        r = subprocess.run([os.path.join(shim, "oras")] + a, env=env, capture_output=True, text=True, timeout=120)
        calls = [l for l in open(log).read().splitlines() if l]
        lines = [l for l in r.stderr.splitlines() if l.startswith("ci: oras ") and ", try " in l]
        return r, calls, lines, time.monotonic() - t, out

    def case(name, ok, detail=""):
        print(("PASS " if ok else "FAIL ") + f"{name}: {detail}")
        if not ok: bad.append(name)

    r, c, l, t, _ = run()
    case("fast", r.returncode == 0 and c == ["pull replica"] and len(l) == 1 and "try 1 of 1, ok" in l[0] and "stalled" not in r.stderr, f"rc {r.returncode}, calls {c}, lines {l}")
    r, c, l, t, out = run(replica="slow")
    case("slow", r.returncode == 0 and c == ["pull replica"] and "stalled" not in r.stderr and len(l) == 1 and t >= 5.5, f"rc {r.returncode}, {t:.1f} s, calls {c}, lines {l}")
    r, c, l, t, out = run(replica="stall")
    p = open(pids).read().split(); time.sleep(0.5)
    case("stall-replica", r.returncode == 0 and c == ["pull replica", "pull primary"] and "try 1 of 1, stalled" in r.stderr and "try 1 of 2, ok" in r.stderr
         and len(p) == 2 and not any(alive(x) for x in p) and t < 20, f"rc {r.returncode}, {t:.1f} s, calls {c}, pids {p}, lines {l}")
    r, c, l, t, out = run(read="", primary="stall1")
    p = open(pids).read().split(); time.sleep(0.5)
    case("stall-primary", not any(alive(x) for x in p) and r.returncode == 0 and c == ["pull primary", "pull primary"] and "try 1 of 2, stalled" in r.stderr and "try 2 of 2, ok" in r.stderr and len(l) == 2,
         f"rc {r.returncode}, {t:.1f} s, calls {c}, lines {l}")
    r, c, l, t, out = run(read="", primary="stall")
    p = open(pids).read().split(); time.sleep(0.5)
    case("stall-always", r.returncode == 124 and c == ["pull primary", "pull primary"] and "try 2 of 2, stalled" in r.stderr and not any(alive(x) for x in p),
         f"rc {r.returncode}, {t:.1f} s, calls {c}, lines {l}")
    r, c, l, t, out = run(replica="fail")
    case("fail", r.returncode == 0 and c == ["pull replica", "pull primary"] and "try 1 of 1, failed" in r.stderr and "falling back to the primary" in r.stderr and "stalled" not in r.stderr,
         f"rc {r.returncode}, calls {c}, lines {l}")
    f = os.path.join(tmp, "blob.bin")
    r, c, l, t, out = run(args=["blob", "fetch", "--plain-http", "--output", f, f"{PRIMARY}/ci/x@sha256:aa"], replica="stall")
    case("blob-fetch", r.returncode == 0 and c == ["blob replica", "blob primary"] and "stalled" in r.stderr and os.path.isfile(f), f"rc {r.returncode}, calls {c}, lines {l}")
    r, c, l, t, out = run(shim=nb, replica="slow", idle="1")
    case("no-helper", r.returncode == 0 and not l and c == ["pull replica"], f"rc {r.returncode}, calls {c}, lines {l}")
    r, c, l, t, out = run(idle="0")
    case("off", r.returncode == 0 and not l and c == ["pull replica"], f"rc {r.returncode}, calls {c}, lines {l}")
    r, c, l, t, out = run(args=["manifest", "fetch", "--plain-http", f"{PRIMARY}/ci/x:k"])
    case("manifest", r.returncode == 0 and not l and c == ["manifest replica"], f"rc {r.returncode}, calls {c}, lines {l}")
    # a signal to the shim: the fake oras hangs after one write, so a leaked process would stay
    def spawn_hang(**kw):
        open(log, "w").close(); open(pids, "w").close()
        out = os.path.join(tmp, "out2"); shutil.rmtree(out, ignore_errors=True)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("INIX_", "RUNWARDEN_", "ACTIONS_", "REGISTRY_", "FAKE_"))}
        env.update({"HOME": tmp, "INIX_CI_REGISTRY": PRIMARY, "INIX_CI_REGISTRY_READ": "", "CI_SCRATCH": scratch, "TMPDIR": scratch, "FAKE_LOG": log,
                    "FAKE_PIDS": pids, "INIX_ORAS_PULL_IDLE": "60", "FAKE_primary": "stall"})
        pr = subprocess.Popen([os.path.join(b, "oras"), "pull", "--plain-http", f"{PRIMARY}/ci/x:k", "-o", out], env=env, stderr=subprocess.DEVNULL, **kw)
        for _ in range(100):
            if len(open(pids).read().split()) >= 2: break
            time.sleep(0.1)
        return pr, open(pids).read().split()
    pr, p = spawn_hang(start_new_session=True)
    os.killpg(pr.pid, 9); pr.wait(); time.sleep(1)
    case("group-kill", len(p) == 2 and not any(alive(x) for x in p), f"pids {p}, alive {[alive(x) for x in p]}")
    for x in p:
        try: os.kill(int(x), 9)
        except OSError: pass
    pr, p = spawn_hang(start_new_session=True)
    os.kill(pr.pid, 15); pr.wait(); time.sleep(1)
    case("term-shim", len(p) == 2 and pr.returncode == 143 and not any(alive(x) for x in p), f"rc {pr.returncode}, pids {p}, alive {[alive(x) for x in p]}")
    for x in p:
        try: os.kill(int(x), 9)
        except OSError: pass
    r, c, l, t, out = run(read="", primary="sig")
    case("signal-code", r.returncode == 137 and "failed" in r.stderr, f"rc {r.returncode}, lines {l}")
    r, c, l, t, out = run(idle="2m")
    case("bad-idle", r.returncode == 0 and c == ["pull replica"], f"rc {r.returncode}, calls {c}")
    print("selftest_oras_idle: " + (f"FAIL ({', '.join(bad)})" if bad else "PASS"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
