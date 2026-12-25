#!/usr/bin/env python3
"""10.INIX-686: dxrun traps Darwin system calls and thread-pointer reads at run time (the dxtrap qemu plugin), so no Apple code is rewritten.

  python3 -I scripts/darwinuser/trap686.py build OUTDIR       # llvm-mc trap686/probe.s, wrapped like the 676 probe: OUTDIR/trap686-probe
  python3 -I scripts/darwinuser/trap686.py run PROBE OUTDIR   # run it in three lanes (DXTRAP=dxtrap.so needed): OUTDIR/transcript.txt
  python3 -I scripts/darwinuser/trap686.py check DIR          # offline: every lane of DIR/transcript.txt passes, with the plugin's counts
  python3 -I scripts/darwinuser/trap686.py selftest           # offline: the checker on good and bad transcripts, the committed evidence

The lanes:
  rewritten        stock qemu, dxrun's default: svc #0x80 and mrs TPIDR* of the loaded image are rewritten (macho.c dx_patch_text)
  dxtrap           qemu -plugin dxtrap.so, DXRUN_NOPATCH=1: nothing is rewritten; the plugin sends each svc to dxrun and fixes each mrs
  dxtrap-1insn     the same with QEMU_ONE_INSN_PER_TB=1: every mrs ends its translation block, so the plugin's other path is used
All three must print the same lines (the probe's checks are in trap686/probe.s). In the dxtrap lanes the plugin reports how many Darwin svc
it redirected and how many mrs it fixed after the instruction or replaced at a block end (DXTRAP=...,verbose=on): the probe makes 11 calls
and runs 3 mrs, so the counts show the plugin, not a rewrite, did the work.
The probe and the 19 fixtures of 10.INIX-676 run on a shared cache that was extracted and never patched: pac676.py run-fixtures OUT nopatch."""
import os, re, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import pac676 as P
SRC = os.path.join(HERE, "trap686", "probe.s")
EVIDENCE = os.path.join(REPO, "docs", "research", "artifacts", "inix-686")
CHECKS = ["regs", "errno", "tsd", "cpu", "indirect"]
SVC, MRS = 11, 3                       # svc #0x80 executed (5 calls and 6 writes) and mrs TPIDR*_EL0 executed by the probe
LANES = ["rewritten", "dxtrap", "dxtrap-1insn"]

def build(out):
    os.makedirs(out, exist_ok=True)
    with tempfile.TemporaryDirectory() as t:
        o = os.path.join(t, "probe.o")
        subprocess.run([os.environ.get("LLVM_MC", "llvm-mc"), "-triple", "arm64e-apple-macos26.0", "-filetype=obj", SRC, "-o", o], check=True)
        img = P.wrap(P.text_of(open(o, "rb").read()))
    p = os.path.join(out, "trap686-probe"); open(p, "wb").write(img); os.chmod(p, 0o755); print(p); return p

def run(probe, out):
    trap = os.environ.get("DXTRAP")
    if not trap: sys.exit("run needs DXTRAP=path of dxtrap.so (scripts/darwinuser/dxtrap/build.sh)")
    os.makedirs(out, exist_ok=True); rs = os.path.join(HERE, "run.sh"); lines = []
    q = subprocess.run(["qemu-aarch64", "--version"], capture_output=True, text=True).stdout.splitlines()[:1]
    lines.append("host %s qemu %s" % (os.uname().machine, q[0] if q else "none"))
    for lane in LANES:
        env = dict(os.environ)
        for k in ("DXTRAP", "DXRUN_NOPATCH", "DXRUN_PAC", "QEMU_ONE_INSN_PER_TB"): env.pop(k, None)
        if lane != "rewritten": env["DXTRAP"] = trap.split(",")[0] + ",verbose=on"
        if lane == "dxtrap-1insn": env["QEMU_ONE_INSN_PER_TB"] = "1"
        p = subprocess.run(["sh", rs, "30", probe], env=env, capture_output=True, text=True)
        lines.append("=== %s rc=%d" % (lane, P.rcof(p)))
        lines += ["  out " + l for l in p.stdout.splitlines()]
        lines += ["  err " + l for l in p.stderr.splitlines() if l.strip()][:6]
    t = os.path.join(out, "transcript.txt"); open(t, "w").write("\n".join(lines) + "\n"); print(t)

def check_text(txt):
    """Problems with a transcript (empty: the three lanes print every check, and the plugin did the dxtrap lanes' work)."""
    runs = {}; cur = None
    for l in txt.splitlines():
        m = re.match(r"=== (\S+) rc=(-?\d+)$", l)
        if m: cur = m[1]; runs[cur] = [int(m[2]), [], []]; continue
        if cur and l.startswith("  out "): runs[cur][1].append(l[6:])
        if cur and l.startswith("  err "): runs[cur][2].append(l[6:])
    bad = []
    for lane in LANES:
        if lane not in runs: bad.append("%s: missing" % lane); continue
        rc, out, err = runs[lane]
        got = [o.split(":")[0].split()[-1] for o in out if ":" in o]
        if rc != 0 or got != CHECKS or out[-1:] != ["trap686 ok"] or any("FAIL" in o for o in out): bad.append("%s: rc %d, out %r" % (lane, rc, out))
        st = [re.match(r"dxtrap: (\d+) Darwin svc, (\d+) mrs fixed after, (\d+) mrs replaced at a block end$", e) for e in err]
        st = [tuple(map(int, m.groups())) for m in st if m]
        if lane == "rewritten":
            if st: bad.append("rewritten: the plugin was loaded")
        elif len(st) != 1: bad.append("%s: no dxtrap counts" % lane)
        else:
            svc, after, tail = st[0]
            if svc != SVC: bad.append("%s: %d Darwin svc redirected, want %d" % (lane, svc, SVC))
            if after + tail != MRS: bad.append("%s: %d mrs fixed, want %d" % (lane, after + tail, MRS))
            if lane == "dxtrap-1insn" and tail != MRS: bad.append("dxtrap-1insn: %d mrs at a block end, want all %d" % (tail, MRS))
    if all(l in runs for l in LANES) and len({tuple(runs[l][1]) for l in LANES}) != 1: bad.append("the lanes print different lines")
    return bad

def check(d):
    bad = check_text(open(os.path.join(d, "transcript.txt")).read())
    for b in bad: print("FAIL", b)
    if bad: sys.exit(1)
    print("trap686 check: rewritten, dxtrap and dxtrap-1insn print the same %d checks; the plugin redirected %d svc and fixed %d mrs" % (len(CHECKS), SVC, MRS))

def selftest():
    out = ["  out trap686 %s: x" % c for c in CHECKS] + ["  out trap686 ok"]
    good = "\n".join(["host x", "=== rewritten rc=0"] + out +
                     ["=== dxtrap rc=0"] + out + ["  err dxtrap: 11 Darwin svc, 3 mrs fixed after, 0 mrs replaced at a block end"] +
                     ["=== dxtrap-1insn rc=0"] + out + ["  err dxtrap: 11 Darwin svc, 0 mrs fixed after, 3 mrs replaced at a block end"]) + "\n"
    assert check_text(good) == [], check_text(good)
    for a, b in [("=== dxtrap rc=0", "=== dxtrap rc=2"), ("11 Darwin svc, 3 mrs", "10 Darwin svc, 3 mrs"),
                 ("0 mrs fixed after, 3", "1 mrs fixed after, 2"), ("3 mrs fixed after, 0", "2 mrs fixed after, 0"),
                 ("  out trap686 cpu: x\n", "  out trap686 FAIL cpu\n"), ("=== rewritten rc=0\n", "=== rewritten rc=0\n  err dxtrap: 1 Darwin svc, 0 mrs fixed after, 0 mrs replaced at a block end\n")]:
        assert good.count(a) >= 1 and check_text(good.replace(a, b, 1)), (a, b)
    assert check_text(good.replace("  err dxtrap: 11 Darwin svc, 3 mrs fixed after, 0 mrs replaced at a block end\n", ""))
    assert check_text("")
    # the probe source has the 3 mrs it claims (its 11 svc: getpid, close, the platform call, syscall(2), exit and 6 writes)
    s = open(SRC).read()
    assert len(re.findall(r"^\s+mrs\s+x\d+, tpidr(ro)?_el0", s, re.M)) == MRS
    # the committed evidence
    bad = check_text(open(os.path.join(EVIDENCE, "dxrun", "transcript.txt")).read()); assert not bad, bad
    pr = open(os.path.join(EVIDENCE, "dxrun", "trap686-probe"), "rb").read()
    import struct
    assert struct.unpack_from("<III", pr, 0) == (0xfeedfacf, P.CPU_ARM64, P.SUB_ARM64E)
    agree, bad = P.compare_nopatch_text(open(os.path.join(EVIDENCE, "dxrun", "fixtures-nopatch.txt")).read(), P.mac_oracle()); assert not bad, bad
    # the nopatch comparison catches a PAC false pass coming back, and a lost agreement
    nt = open(os.path.join(EVIDENCE, "dxrun", "fixtures-nopatch.txt")).read()
    m = re.search(r"=== inix-429/lld/swb-s2_final rc=\d+", nt); assert m
    assert P.compare_nopatch_text(nt.replace(m[0], "=== inix-429/lld/swb-s2_final rc=0"), P.mac_oracle())[1]
    m = re.search(r"=== inix-448/lld/fixed-s5_closure rc=\d+", nt); assert m
    assert P.compare_nopatch_text(nt.replace(m[0], "=== inix-448/lld/fixed-s5_closure rc=139"), P.mac_oracle())[1]
    print("trap686 selftest: checker (good and 8 bad transcripts), the committed probe transcript, and the nopatch fixture comparison (%d agree) pass" % len(agree))

def main(a):
    if a[:1] == ["build"] and len(a) == 2: build(a[1])
    elif a[:1] == ["run"] and len(a) == 3: run(a[1], a[2])
    elif a[:1] == ["check"] and len(a) == 2: check(a[1])
    elif a == ["selftest"]: selftest()
    else: sys.exit(__doc__)
if __name__ == "__main__": main(sys.argv[1:])
