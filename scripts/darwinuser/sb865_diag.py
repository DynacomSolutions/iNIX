#!/usr/bin/env python3
"""Diagnostic block for a failed sb865 lane. Offline, stdlib only. Each line starts with "sb865-diag: ".
  python3 -I scripts/darwinuser/sb865_diag.py LAUNCH_LOG SIM_LAUNCH_OUT [EVIDENCE_DIR]
  python3 -I scripts/darwinuser/sb865_diag.py --self-test
The block holds: the simbridge lines of sim-launch.out; the lshost process life lines of the launch log (long paths cut to their basename);
the last 80 launch log lines without the noise prefixes and sfb[ lines; the last 40 lines of every ps.txt under the evidence folder.
At most 400 lines in all, each cut to 300 characters. Every read is best effort: a missing file gives a note, never an error."""
import glob, os, re, shutil, sys, tempfile

PREFIX = "sb865-diag: "
MAX_LINES, MAX_CHARS, TAIL_LOG, TAIL_PS = 400, 300, 80, 40
LIFE = ("lshost: spawned ", " recorded (process-type", " exited status 0x", " ended (status", "lshost: ending ", "still up after SIGTERM", "lshost: jobreply ")
NOISE = ("lshost: msg id ", "lshost: unknown ", "lshost: look-up ", "sfb[")


def read_lines(path):
    try:
        with open(path, "rb") as f:
            return [l.decode("utf-8", "replace").rstrip("\r\n") for l in f]
    except OSError as e:
        return None


def shorten(line):
    """Cut each absolute path in the line to its basename."""
    return re.sub(r"/[^\s]+", lambda m: os.path.basename(m.group(0).rstrip("/")) or m.group(0), line)


def diag_lines(launch_log, sim_out, evidence_dir=None):
    out = []
    sim = read_lines(sim_out) if sim_out else None
    out.append("simbridge lines of %s" % (os.path.basename(sim_out) if sim_out else "-"))
    out += ["  " + l for l in sim if l.startswith("simbridge: ")] if sim is not None else ["  (cannot read %s)" % sim_out]
    log = read_lines(launch_log) if launch_log else None
    if log is None:
        out.append("launch log: cannot read %s" % launch_log)
    else:
        out.append("lshost process life lines of %s (%d lines in all)" % (os.path.basename(launch_log), len(log)))
        life = [shorten(l) for l in log if any(k in l for k in LIFE)]
        out += ["  " + l for l in life[:200]]
        if len(life) > 200: out.append("  (%d more life lines left out)" % (len(life) - 200))
        keep = [l for l in log if not l.startswith(NOISE)]
        out.append("last %d launch log lines without noise" % TAIL_LOG)
        out += ["  " + l for l in keep[-TAIL_LOG:]]
    if evidence_dir:
        for p in sorted(glob.glob(os.path.join(evidence_dir, "**", "ps.txt"), recursive=True)):
            ps = read_lines(p) or []
            out.append("last %d lines of %s" % (TAIL_PS, os.path.relpath(p, evidence_dir)))
            out += ["  " + l for l in ps[-TAIL_PS:]]
    if len(out) > MAX_LINES:
        out = out[:MAX_LINES - 1] + ["(%d lines left out)" % (len(out) - MAX_LINES + 1)]
    return [(PREFIX + l)[:MAX_CHARS] for l in out]


def self_test():
    t = tempfile.mkdtemp(prefix="sb865-diag-st-", dir=os.environ.get("TMPDIR"))
    try:
        ll, so, ev = os.path.join(t, "launch.log"), os.path.join(t, "sim-launch.out"), os.path.join(t, "ev")
        L = ["lshost: spawned /a/very/long/path/to/RuntimeRoot/usr/libexec/installd pid 11",
             "lshost: job com.apple.installd pid 11 recorded (process-type 1536)",
             "lshost: jobreply t=12345.678 routine 0x3e8 job UIKitApplication:x[931d] result 0 pid 12 done 0 wait4 0x0 keys 3 bytes 120 endpoints 0",
             "lshost: jobreply t=12345.912 routine 0x3f1 job UIKitApplication:x[931d] result 0 pid 12 done 0 wait4 0x0 keys 1 bytes 900 endpoints 0"]
        for i in range(500):
            L += ["lshost: msg id %d" % i, "lshost: unknown key %d" % i, "lshost: look-up x%d" % i, "sfb[7] noise %d" % i, "plain line %d" % i]
        L += ["lshost: job UIKitApplication:x pid 12 exited status 0x0", "lshost: job y pid 13 ended (status 9)", "lshost: ending job z",
              "lshost: z still up after SIGTERM",
              "last line " + "x" * 400]
        open(ll, "w").write("\n".join(L) + "\n")
        open(so, "w").write("other\nsimbridge: open answered after 83 s\nsimbridge: opened pid 0\nsim-launch: x\n")
        os.makedirs(os.path.join(ev, "d1"))
        open(os.path.join(ev, "d1", "ps.txt"), "w").write("\n".join("ps %d" % i for i in range(100)) + "\n")
        r = diag_lines(ll, so, ev)
        assert r and all(x.startswith(PREFIX) for x in r), r[:3]
        assert all(len(x) <= MAX_CHARS for x in r) and len(r) <= MAX_LINES, (len(r), max(map(len, r)))
        j = "\n".join(r)
        assert "simbridge: open answered after 83 s" in j and "simbridge: opened pid 0" in j and "sim-launch: x" not in j and "other" not in j, j
        for k in ("spawned installd pid 11", "recorded (process-type 1536)", "exited status 0x0", "ended (status 9)", "lshost: ending job z", "still up after SIGTERM",
                  "lshost: jobreply t=12345.678 routine 0x3e8 job UIKitApplication:x[931d] result 0 pid 12", "lshost: jobreply t=12345.912 routine 0x3f1"):
            assert k in j, k
        assert "/a/very/long" not in j, "path not shortened"
        for k in ("lshost: msg id", "lshost: unknown", "lshost: look-up", "sfb[7]"):
            assert k not in j, k   # the noise is out of the tail (and the life filter takes none of it)
        assert "plain line 499" in j and "plain line 425" in j and "plain line 424" not in j, "tail"
        assert sum(1 for x in r if "plain line" in x) == TAIL_LOG - 5, "tail size"   # 80 lines: 5 are the closing life lines and the long line
        assert "last line xxx" in j, "last line kept, cut"
        assert "ps 99" in j and "ps 60" in j and "ps 59" not in j, "ps tail 40"
        # caps: 1000 life lines (200 shown) and ten more ps.txt files push the block over 400 lines; then a missing log and evidence dir
        for i in range(10):
            os.makedirs(os.path.join(ev, "e%d" % i)); open(os.path.join(ev, "e%d" % i, "ps.txt"), "w").write("\n".join("ps %d" % k for k in range(100)) + "\n")
        open(ll, "w").write("\n".join("lshost: spawned /p/q/d%d pid %d" % (i, i) for i in range(1000)) + "\n")
        r = diag_lines(ll, so, ev)
        assert len(r) == MAX_LINES and "left out" in r[-1], (len(r), r[-1])
        r = diag_lines(os.path.join(t, "none"), os.path.join(t, "none2"))
        assert len(r) >= 2 and all(x.startswith(PREFIX) for x in r) and "cannot read" in "\n".join(r), r
        print("sb865_diag: self-test ok")
    finally:
        shutil.rmtree(t, ignore_errors=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        self_test()
    elif 3 <= len(sys.argv) <= 4:
        print("\n".join(diag_lines(*sys.argv[1:])))
    else:
        sys.exit(__doc__)
