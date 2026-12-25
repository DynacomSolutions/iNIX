#!/usr/bin/env python3
"""4.INIX-640: compare a pre-bound shared cache with what dyld itself writes when it rebases the original cache under dxrun.

  python3 -I scripts/darwinuser/prebind_check.py DXRUN ORIG_ROOT PREBOUND_ROOT [OUT]

Runs `lipo -info FIFO` under dxrun with ORIG_ROOT (unpatched by prebind), waits until it blocks opening the fifo (dyld has rebased the
cache and libSystem is initialised), and reads every slid data mapping from /proc/PID/mem. The process is this script's child, so a
Yama ptrace_scope of 1 allows the read. Each mapping is compared, word by word, with the same range of PREBOUND_ROOT's files:
a read-only mapping must be equal; a writable one (or the TPRO one dyld writes its state to) may differ only where the program wrote at run time (reported, not judged).
Exit 1 when a read-only mapping differs. qemu-aarch64 is used on a host that is not arm64, as in run.sh."""
import os, platform, struct, subprocess, sys, tempfile, time
U = struct.unpack_from
LIPO = "/Applications/Xcode_27.app/Contents/Developer/Toolchains/XcodeDefault.xctoolchain/usr/bin/lipo"
D = "/System/Library/dyld/"

def slid(root):
    """(file, address, size, file offset, writable at start) of every mapping that has slide info."""
    out = []
    for n in sorted(os.listdir(root + D)):
        with open(root + D + n, "rb") as f: h = f.read(0x4000)
        if not h.startswith(b"dyld_v1") or len(h) < 0x140: continue
        mo, mc = U("<II", h, 0x138)
        for i in range(mc):
            a, sz, fo, so, ss, fl, mp, ip = U("<QQQQQQII", h, mo + 56 * i)
            # DYLD_CACHE_MAPPING_CONST_TPRO_DATA (0x40): read-only at start, but dyld unlocks it to keep its own state there
            if ss: out.append((n, a, sz, fo, bool(ip & 2 or fl & 0x40)))
    return out

def main(a):
    if len(a) not in (3, 4): sys.exit(__doc__)
    dx, orig, pre = a[:3]; work = a[3] if len(a) > 3 else tempfile.mkdtemp(prefix="prebind-check-")
    os.makedirs(work, exist_ok=True); fifo = os.path.join(work, "fifo")
    if not os.path.exists(fifo): os.mkfifo(fifo)
    env = dict(os.environ, __CFPREFERENCES_AVOID_DAEMON="1")
    cmd = [dx, "-r", orig, LIPO, "-info", fifo]
    if platform.machine() != "aarch64":
        env["DXRUN_QEMU"] = "/usr/bin/qemu-aarch64"; env["QEMU_LD_PREFIX"] = "/"; cmd = ["qemu-aarch64", "-cpu", "neoverse-n2,pauth-impdef=on"] + cmd
    p = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL)
    bad = 0
    try:
        for _ in range(1200):
            time.sleep(0.25)
            try:
                if open("/proc/%d/wchan" % p.pid).read() == "wait_for_partner": break
            except OSError: pass
            if p.poll() is not None: sys.exit("lipo exited %d before it blocked" % p.returncode)
        else: sys.exit("lipo never blocked on the fifo")
        mem = open("/proc/%d/mem" % p.pid, "rb")
        for n, addr, sz, fo, w in slid(orig):
            mem.seek(addr); live = mem.read(sz)
            with open(pre + D + n, "rb") as f: f.seek(fo); disk = f.read(sz)
            diff = 0
            for pg in range(0, sz, 0x4000) if live != disk else ():
                if live[pg:pg + 0x4000] != disk[pg:pg + 0x4000]:
                    diff += sum(1 for i in range(pg, min(pg + 0x4000, sz), 8) if live[i:i + 8] != disk[i:i + 8])
            verdict = "EQ" if not diff else ("RUNTIME" if w else "DIFF")
            bad += verdict == "DIFF"
            print("%s %#x %s %d bytes: %d words differ %s" % (n, addr, "rw" if w else "ro", sz, diff, verdict), flush=True)
    finally:
        p.kill(); p.wait()
    print("read-only mappings that differ:", bad)
    sys.exit(1 if bad else 0)

if __name__ == "__main__": main(sys.argv[1:])
