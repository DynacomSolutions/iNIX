#!/usr/bin/env python3
"""10.INIX-676: arm64e pointer authentication honoured under dxrun (DXRUN_PAC=1), with a probe written for this row.

  python3 -I scripts/darwinuser/pac676.py build OUTDIR             # llvm-mc probe.s, then wrap __text into a static arm64e MH_EXECUTE (OUTDIR/pac676-probe)
  python3 -I scripts/darwinuser/pac676.py run PROBE OUTDIR         # run it under dxrun (DXRUN, run.sh's qemu) with and without DXRUN_PAC=1: OUTDIR/transcript.txt
  python3 -I scripts/darwinuser/pac676.py run-fixtures OUTDIR [pac|nopatch]  # the committed 429/448/206 arm64e executables under dxrun: OUTDIR/fixtures-{stripped,pac,nopatch}.txt
  python3 -I scripts/darwinuser/pac676.py check DIR                # offline: DIR/transcript.txt shows PAC honoured with DXRUN_PAC=1 and stripped without
  python3 -I scripts/darwinuser/pac676.py compare DIR [nopatch|exact]  # offline: DIR/fixtures-stripped.txt (or -nopatch.txt) against the Mac transcripts;
                                                                   # exact (10.INIX-701): equal exit codes, rc 138 for a PAC failure
  python3 -I scripts/darwinuser/pac676.py selftest                 # offline: the wrapper on a synthetic text, the checker on good and bad transcripts, the committed evidence

The probe (scripts/darwinuser/pac676/probe.s) has no Apple code and needs neither dyld nor the shared cache, so it runs on any dxrun root. What it shows
is the CPU side: qemu-aarch64 -cpu neoverse-n2,pauth-impdef=on (run.sh) implements FEAT_PAuth with per-process keys enabled, and dxrun with
DXRUN_PAC=1 hands PACIA, AUTIA, XPACI, BLRAA, RETAB, PACGA and LDRAA to it unchanged: right codes authenticate, a wrong modifier or another sp faults.
Without DXRUN_PAC=1 dxrun rewrites them as the keys-disabled forms (macho.c unpac), so signing is a no-op and tampering is not caught.
A shared cache with PAC kept is not built here: see docs/research/inix-676-arm64e-pac-execution.md.

10.INIX-686: `nopatch` runs the fixtures with DXRUN_PAC=1 and DXTRAP (the dxtrap qemu plugin, scripts/darwinuser/dxtrap) on a root whose
shared cache is a plain `mkroot.py extract`: no Apple instruction is rewritten, in the files or in memory. DXRUN_PAC=1 with DXTRAP also
applies to `run`, so the probe's own svc #0x80 go through the plugin. `compare DIR nopatch` wants all 19 fixtures to agree with the Mac,
the three PAC false passes of the stripped lane included (docs/research/inix-686-dxrun-runtime-traps.md)."""
import os, re, struct, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
SRC = os.path.join(HERE, "pac676", "probe.s")
EVIDENCE = os.path.join(REPO, "docs", "research", "artifacts", "inix-676")
TEXT_VM, PAGE = 0x100004000, 0x4000
CPU_ARM64, SUB_ARM64E = 0x0100000c, 0x80000002  # arm64e, ptrauth ABI version 0 (the cpusubtype word Apple ld writes for a program)

def rcof(p):
    """The shell's form of an exit status: 128 + N for a death by signal N (timeout(1) passes the child's signal on)."""
    return p.returncode if p.returncode >= 0 else 128 - p.returncode

def text_of(obj):
    """The __text bytes of an MH_OBJECT, refusing one with relocations (the probe must be position-independent and self-contained)."""
    magic, ct, st, ft, nc, sc = struct.unpack_from("<IIIIII", obj, 0)
    if magic != 0xfeedfacf or ft != 1: raise ValueError("not a 64-bit Mach-O object")
    p = 32
    for _ in range(nc):
        cmd, cs = struct.unpack_from("<II", obj, p)
        if cmd == 0x19:
            for j in range(struct.unpack_from("<I", obj, p + 64)[0]):
                s = p + 72 + 80 * j
                if obj[s:s + 16].rstrip(b"\0") == b"__text":
                    sz, off = struct.unpack_from("<QI", obj, s + 40)
                    nrel = struct.unpack_from("<I", obj, s + 60)[0]
                    if nrel: raise ValueError("__text has %d relocations" % nrel)
                    return obj[off:off + sz]
        p += cs
    raise ValueError("no __text")

def wrap(text, subtype=SUB_ARM64E):
    """A static arm64 MH_EXECUTE: __PAGEZERO, __TEXT (r-x, __text at TEXT_VM), LC_UNIXTHREAD (ARM_THREAD_STATE64, pc = TEXT_VM)."""
    if len(text) > PAGE: raise ValueError("text larger than a page")
    seg = lambda name, vm, vs, fo, fs, mx, ip, ns: struct.pack("<II16sQQQQIIII", 0x19, 72 + 80 * ns, name, vm, vs, fo, fs, mx, ip, ns, 0)
    pz = seg(b"__PAGEZERO", 0, 0x100000000, 0, 0, 0, 0, 0)
    tx = seg(b"__TEXT", 0x100000000, 2 * PAGE, 0, 2 * PAGE, 5, 5, 1)
    tx += struct.pack("<16s16sQQIIIIIIII", b"__text", b"__TEXT", TEXT_VM, len(text), PAGE, 2, 0, 0, 0x80000400, 0, 0, 0)
    state = [0] * 33; state[32] = TEXT_VM                     # x0..x28, fp, lr, sp, pc
    th = struct.pack("<IIII", 5, 16 + 272, 6, 68) + struct.pack("<33QII", *state, 0, 0)
    cmds = pz + tx + th
    hdr = struct.pack("<IIIIIIII", 0xfeedfacf, CPU_ARM64, subtype, 2, 3, len(cmds), 1, 0)  # MH_EXECUTE, MH_NOUNDEFS
    img = bytearray(2 * PAGE); img[:len(hdr) + len(cmds)] = hdr + cmds; img[PAGE:PAGE + len(text)] = text
    return bytes(img)

def build(out):
    os.makedirs(out, exist_ok=True)
    with tempfile.TemporaryDirectory() as t:
        o = os.path.join(t, "probe.o")
        subprocess.run([os.environ.get("LLVM_MC", "llvm-mc"), "-triple", "arm64e-apple-macos26.0", "-filetype=obj", SRC, "-o", o], check=True)
        img = wrap(text_of(open(o, "rb").read()))
    p = os.path.join(out, "pac676-probe"); open(p, "wb").write(img); os.chmod(p, 0o755); print(p); return p

# the probe's forms, what each must give with PAC honoured, and with the keys-disabled rewrite
CASES = [("probe", [], "pac676 ok", 0, "pac676 FAIL sign", 2),
         ("tamper-call", ["x"], None, "signal", "pac676 tamper NOT caught", 3),
         ("tamper-ret", ["x", "y"], None, "signal", "pac676 tamper return NOT caught", 4)]

def run(probe, out):
    os.makedirs(out, exist_ok=True); rs = os.path.join(HERE, "run.sh"); lines = []
    q = subprocess.run(["qemu-aarch64", "--version"], capture_output=True, text=True).stdout.splitlines()[:1]
    lines.append("host %s qemu %s" % (os.uname().machine, q[0] if q else "none"))
    for mode in ("pac", "unpac"):
        for name, args, *_ in CASES:
            env = dict(os.environ); env.pop("DXRUN_PAC", None)
            if mode == "pac": env["DXRUN_PAC"] = "1"
            else: env.pop("DXTRAP", None)                                    # the control: rewritten, PAC stripped
            p = subprocess.run(["sh", rs, "30", probe, *args], env=env, capture_output=True, text=True)
            lines.append("=== %s %s rc=%d" % (mode, name, rcof(p)))
            lines += ["  out " + l for l in p.stdout.splitlines()]
            lines += ["  err " + l for l in p.stderr.splitlines() if l.strip()][:6]
    t = os.path.join(out, "transcript.txt"); open(t, "w").write("\n".join(lines) + "\n"); print(t)

def check_text(txt):
    """Problems with a transcript (empty list: PAC honoured with DXRUN_PAC=1, not without)."""
    runs = {}; cur = None
    for l in txt.splitlines():
        m = re.match(r"=== (pac|unpac) (\S+) rc=(-?\d+)$", l)
        if m: cur = (m[1], m[2]); runs[cur] = (int(m[3]), []); continue
        if cur and l.startswith("  out "): runs[cur][1].append(l[6:])
    bad = []
    for name, _, pok, prc, uok, urc in CASES:
        if ("pac", name) not in runs or ("unpac", name) not in runs: bad.append("%s: missing a run" % name); continue
        rc, out = runs["pac", name]
        if prc == "signal":
            if rc in (0, 2, 3, 4) or any("NOT caught" in o for o in out): bad.append("pac %s: tampering not caught (rc %d)" % (name, rc))
        elif rc != prc or pok not in out or any("FAIL" in o for o in out): bad.append("pac %s: rc %d, out %r" % (name, rc, out))
        rc, out = runs["unpac", name]
        if rc != urc or not any(uok in o for o in out): bad.append("unpac %s: rc %d, out %r (the control must show PAC stripped)" % (name, rc, out))
    rc, out = runs.get(("pac", "probe"), (None, []))
    want = ["sign", "strip", "auth", "call", "modifier", "pacga", "ldraa"]
    got = [o.split(":")[0].split()[-1] for o in out if ":" in o]
    if rc == 0 and got != want: bad.append("pac probe: checks %r, want %r" % (got, want))
    return bad

def check(d):
    bad = check_text(open(os.path.join(d, "transcript.txt")).read())
    for b in bad: print("FAIL", b)
    if bad: sys.exit(1)
    print("pac676 check: PAC honoured with DXRUN_PAC=1 (sign, strip, auth, blraa, retab, pacga, ldraa; tampering faults), stripped without")

A = os.path.join(REPO, "docs", "research", "artifacts")
FIXTURES = [("inix-429", "lld", "swb-s%d_%s" % x) for x in [(1, "print"), (2, "final"), (3, "vtable"), (4, "witness"), (5, "closure"), (6, "objc")]] + \
    [("inix-448", "lld", "fixed-" + n) for n in ["objc_closure", "part_objc", "part_subclass", "part_witness", "s2_final", "s3_vtable", "s4_witness", "s5_closure", "s6_objc"]] + \
    [("inix-429", "lld", "exe-macos11"), ("inix-429", "lld", "exe-macos14"), ("inix-206", "apple", "pac-macos.exe"), ("inix-206", "apple", "pacsw-macos.exe")]
# the arm64e executables whose PAC defects the Mac reports and a PAC-stripped dxrun does not: 4.INIX-429's plain Linux swiftc objects
PAC_FALSE_PASS = {"inix-429/lld/swb-s2_final", "inix-429/lld/swb-s3_vtable", "inix-429/lld/swb-s6_objc"}
TS = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d+ \S+\[\d+:\d+\] ")

def run_fixtures(out, mode="stripped"):
    pac = mode in ("pac", "nopatch")
    if mode == "nopatch" and not os.environ.get("DXTRAP"): sys.exit("run-fixtures nopatch needs DXTRAP=path of dxtrap.so (scripts/darwinuser/dxtrap/build.sh)")
    os.makedirs(out, exist_ok=True); rs = os.path.join(HERE, "run.sh"); lines = []
    with tempfile.TemporaryDirectory(dir=out) as t:
        for row, who, n in FIXTURES:
            d = os.path.join(t, "%s-%s-%s" % (row, who, n)); open(d, "wb").write(open(os.path.join(A, row, who, n), "rb").read()); os.chmod(d, 0o755)
            env = dict(os.environ); env.pop("DXRUN_PAC", None)
            if mode != "nopatch": env.pop("DXTRAP", None)
            if pac: env["DXRUN_PAC"] = "1"
            p = subprocess.run(["sh", rs, "90", d], env=env, capture_output=True, text=True)
            lines.append("=== %s/%s/%s rc=%d" % (row, who, n, rcof(p)))
            body = [l for l in (p.stdout + p.stderr).splitlines() if not l.startswith("dxtrap: ")]
            lines += ["  out " + TS.sub("<ts> ", l) for l in body[:2]]
            lines += ["  " + l for l in (p.stdout + p.stderr).splitlines() if l.startswith("dxtrap: ") and "Darwin svc" in l]  # with DXTRAP=...,verbose=on
    f = os.path.join(out, "fixtures-%s.txt" % mode); open(f, "w").write("\n".join(lines) + "\n"); print(f)

def parse_runs(txt):
    r = {}; cur = None
    for l in txt.splitlines():
        m = re.match(r"=== (\S+) rc=(-?\d+)$", l)
        if m: cur = m[1]; r[cur] = [int(m[2]), []]; continue
        if cur and l.startswith("  out "): r[cur][1].append(l[6:])
    return r

def mac_oracle():
    """The Mac's rc and first output line per fixture: 4.INIX-429's and 7.INIX-206's committed mac-vm-results.txt, and run 40248528137 (7.INIX-448)."""
    o = {}
    def scan(path, pat, key):
        cur = None
        for l in open(path).read().splitlines():
            m = re.match(pat, l)
            if m: cur = key(m); o[cur] = [None, []]; continue
            if cur is None: continue
            m = re.match(r"rc=(\d+)$", l)
            if m: o[cur][0] = int(m[1]); cur = None; continue
            m = re.search(r"line \d+: +\d+ (Bus error|Segmentation fault|Killed)", l)
            o[cur][1].append({"Bus error": "<bus error>", "Segmentation fault": "<segmentation fault>", "Killed": "<killed>"}[m[1]] if m else TS.sub("<ts> ", l))
    scan(os.path.join(A, "inix-429", "mac-vm-results.txt"), r"--- \$TMP/abisigned/(?:swb-)?lld-(\S+)$", lambda m: "inix-429/lld/" + ("swb-" + m[1] if m[1].startswith("s") else m[1]))
    scan(os.path.join(A, "inix-206", "mac-vm-results.txt"), r"--- \$TMP/signed/apple-(\S+)$", lambda m: "inix-206/apple/" + m[1])
    for l in open(os.path.join(EVIDENCE, "oracle-mac-448.txt")).read().splitlines():
        m = re.match(r"=== mac 448 run \d+ (\S+)$", l)
        if m: cur = "inix-448/lld/" + m[1]; o[cur] = [None, []]; continue
        m = re.match(r"  rc=(\d+)$", l)
        if m: o[cur][0] = int(m[1]); continue
        if l.startswith("  out ") and not l.startswith("  out --- "): o[cur][1].append(l[6:])
    return o

def compare_text(txt, oracle, honoured=False):
    """(agree, pac false passes, other differences) of a fixture run against the Mac: PAC stripped, or (honoured) PAC kept under dxtrap."""
    agree, fp, other = [], [], []
    # EXC_BAD_ACCESS is SIGBUS or SIGSEGV on macOS, by fault kind; dxrun reports SIGSEGV. With PAC honoured, qemu's FEAT_FPAC also raises
    # SIGILL at a failing authenticated branch or AUT (10.INIX-676): the same verdict, the process dies of a pointer authentication failure.
    faults = (132, 138, 139) if honoured else (138, 139)
    for k, (rc, out) in sorted(parse_runs(txt).items()):
        mrc, mout = oracle[k]
        fault = lambda r: "fault" if r in faults else r
        if fault(rc) == fault(mrc) and (rc != 0 or out[:1] == mout[:1]): agree.append(k)
        elif rc == 0 and mrc in (138, 139) and k in PAC_FALSE_PASS: fp.append(k)
        else: other.append("%s: dxrun rc %d %r, Mac rc %d %r" % (k, rc, out[:1], mrc, mout[:1]))
    return agree, fp, other

def compare(d, mode="stripped"):
    if mode == "nopatch": return compare_nopatch(d)
    if mode == "exact": return compare_exact(d)
    agree, fp, other = compare_text(open(os.path.join(d, "fixtures-stripped.txt")).read(), mac_oracle())
    for k in agree: print("AGREE", k)
    for k in fp: print("PAC FALSE PASS", k, "(the Mac kills it with a pointer authentication failure; a PAC-stripped dxrun runs it)")
    for k in other: print("DIFFER", k)
    if other or set(fp) != PAC_FALSE_PASS or len(agree) + len(fp) != len(FIXTURES): sys.exit(1)
    print("pac676 compare: %d of %d agree with the Mac; %d PAC false passes, as expected while the shared cache has PAC stripped" % (len(agree), len(FIXTURES), len(fp)))

def compare_nopatch_text(txt, oracle):
    """Problems with a DXRUN_NOPATCH=1 fixture run: every fixture must agree with the Mac, with no PAC false pass left."""
    runs = parse_runs(txt); agree, fp, other = compare_text(txt, oracle, True); bad = list(other)
    if set(runs) != {"/".join(f) for f in FIXTURES}: bad.append("fixtures run: %s" % sorted(runs))
    bad += ["%s: still a PAC false pass" % k for k in fp]
    for k in sorted(PAC_FALSE_PASS):
        if k in runs and runs[k][0] not in (132, 138, 139): bad.append("%s: rc %d, the Mac dies of a PAC failure" % (k, runs[k][0]))
    return agree, bad

# 10.INIX-701: dxrun reports a PAC failure the CPU trapped (FEAT_FPAC, ESR class 0x1c) as XNU does, EXC_BAD_ACCESS / EXC_ARM_PAC_FAIL, so
# SIGBUS and rc 138. One fixture still differs, for a known reason: swb-s5_closure fails a combined authenticate-and-branch (its own code,
# linked by lld). The Mac's CPU has FEAT_FPAC but not FEAT_FPACCOMBINE (XNU's sleh.c user_fault_matches_pac_error_code), so there the
# branch goes to the poisoned address and the fetch fault is KERN_INVALID_ADDRESS, SIGSEGV, rc 139 (its crash report: "possible pointer
# authentication failure"). qemu's Neoverse N2 has FEAT_FPACCOMBINE and no qemu CPU model has FPAC without it, so the branch itself traps.
# Telling the two apart would mean classifying the trapped instruction, which this work does not do (docs/research/inix-701-dxrun-pac-native.md).
COMBINED_PAC = {"inix-429/lld/swb-s5_closure": (138, 139)}  # fixture: (dxrun rc on an FPACCOMBINE CPU, Mac rc)

def compare_exact_text(txt, oracle):
    """(agree, known, problems) of a DXRUN_NOPATCH=1 fixture run with exact exit codes: rc and first line equal to the Mac's."""
    runs = parse_runs(txt); agree, known, bad = [], [], []
    if set(runs) != {"/".join(f) for f in FIXTURES}: bad.append("fixtures run: %s" % sorted(runs))
    for k, (rc, out) in sorted(runs.items()):
        mrc, mout = oracle[k]
        if k in COMBINED_PAC:
            if (rc, mrc) == COMBINED_PAC[k]: known.append(k)
            else: bad.append("%s: dxrun rc %d, Mac rc %d, want %r" % (k, rc, mrc, COMBINED_PAC[k]))
        elif rc == mrc and (rc != 0 or out[:1] == mout[:1]): agree.append(k)
        else: bad.append("%s: dxrun rc %d %r, Mac rc %d %r" % (k, rc, out[:1], mrc, mout[:1]))
    return agree, known, bad

def compare_exact(d):
    agree, known, bad = compare_exact_text(open(os.path.join(d, "fixtures-nopatch.txt")).read(), mac_oracle())
    for k in agree: print("EXACT", k, "(PAC false pass of the stripped lane: now the Mac's rc 138)" if k in PAC_FALSE_PASS else "")
    for k in known: print("KNOWN", k, "dxrun rc %d, Mac rc %d: a combined authenticate-and-branch; the Mac's CPU lacks FEAT_FPACCOMBINE" % COMBINED_PAC[k])
    for b in bad: print("DIFFER", b)
    if bad or len(agree) + len(known) != len(FIXTURES): sys.exit(1)
    print("pac676 compare exact: %d of %d give the Mac's exit code and first line exactly, the 3 former PAC false passes included; %d known (FPACCOMBINE)"
          % (len(agree), len(FIXTURES), len(known)))

def compare_nopatch(d):
    agree, bad = compare_nopatch_text(open(os.path.join(d, "fixtures-nopatch.txt")).read(), mac_oracle())
    for k in agree: print("AGREE", k, "(PAC false pass of the stripped lane, now caught)" if k in PAC_FALSE_PASS else "")
    for b in bad: print("DIFFER", b)
    if bad or len(agree) != len(FIXTURES): sys.exit(1)
    print("pac676 compare nopatch: %d of %d agree with the Mac on an unpatched shared cache with PAC kept (dxtrap); no PAC false pass" % (len(agree), len(FIXTURES)))

def selftest():
    # the wrapper: a synthetic object with one __text and no relocations
    text = struct.pack("<4I", 0xd503233f, 0xd50323ff, 0xd65f0fff, 0xd503201f)
    sect = struct.pack("<16s16sQQIIIIIIII", b"__text", b"__TEXT", 0, len(text), 32 + 152, 2, 0, 0, 0x80000400, 0, 0, 0)
    seg = struct.pack("<II16sQQQQIIII", 0x19, 152, b"", 0, len(text), 32 + 152, len(text), 7, 7, 1, 0) + sect
    obj = struct.pack("<IIIIIIII", 0xfeedfacf, CPU_ARM64, SUB_ARM64E, 1, 1, len(seg), 0, 0) + seg + text
    assert text_of(obj) == text
    img = wrap(text_of(obj))
    assert struct.unpack_from("<III", img, 0) == (0xfeedfacf, CPU_ARM64, SUB_ARM64E) and img[PAGE:PAGE + 16] == text
    nc, sc = struct.unpack_from("<II", img, 16); p = 32; seen = {}
    for _ in range(nc):
        cmd, cs = struct.unpack_from("<II", img, p); seen[cmd] = p; p += cs
    assert set(seen) == {0x19, 5} and p == 32 + sc
    assert struct.unpack_from("<Q", img, seen[5] + 16 + 32 * 8)[0] == TEXT_VM  # where dxrun's loader reads the pc
    rel = bytearray(obj); struct.pack_into("<I", rel, 32 + 72 + 60, 1)
    try: text_of(bytes(rel)); raise AssertionError("relocations accepted")
    except ValueError: pass
    # the checker: a good transcript, and each way it must fail
    good = "\n".join(["=== pac probe rc=0"] + ["  out pac676 %s: x" % w for w in ["sign", "strip", "auth", "call", "modifier", "pacga", "ldraa"]] +
                     ["  out pac676 ok", "=== pac tamper-call rc=132", "  out pac676 tamper call: x", "=== pac tamper-ret rc=139",
                      "=== unpac probe rc=2", "  out pac676 FAIL sign: x", "=== unpac tamper-call rc=3", "  out pac676 tamper NOT caught",
                      "=== unpac tamper-ret rc=4", "  out pac676 tamper return NOT caught"]) + "\n"
    assert check_text(good) == [], check_text(good)
    for a, b in [("=== pac tamper-call rc=132", "=== pac tamper-call rc=3"), ("=== pac probe rc=0", "=== pac probe rc=2"),
                 ("=== unpac probe rc=2", "=== unpac probe rc=0"), ("  out pac676 ldraa: x\n", ""), ("=== unpac tamper-ret rc=4", "=== unpac tamper-ret rc=139")]:
        assert a in good and check_text(good.replace(a, b)), (a, b)
    assert check_text("") and check_text(good.replace("=== pac tamper-ret rc=139\n", ""))
    # the committed evidence
    d = os.path.join(EVIDENCE, "dxrun")
    bad = check_text(open(os.path.join(d, "transcript.txt")).read()); assert not bad, bad
    pr = open(os.path.join(d, "pac676-probe"), "rb").read()
    assert struct.unpack_from("<III", pr, 0) == (0xfeedfacf, CPU_ARM64, SUB_ARM64E), "committed probe is not the arm64e static image"
    orc = mac_oracle(); assert all(orc[k][0] is not None for k in ["/".join(f) for f in FIXTURES]), "a fixture without a Mac rc"
    assert orc["inix-429/lld/swb-s2_final"][0] == 138 and orc["inix-448/lld/fixed-objc_closure"][1][:1] == ["inix448 [9] square obj obj m.Obj"]
    st = open(os.path.join(d, "fixtures-stripped.txt")).read(); agree, fp, other = compare_text(st, orc)
    assert not other and set(fp) == PAC_FALSE_PASS and len(agree) == len(FIXTURES) - 3, (agree, fp, other)
    # DXRUN_PAC=1 on today's PAC-stripped cache: dyld (PAC kept) signs a pointer into the cache, the cache's stripped code branches to it
    # with a plain br, and the process faults at that pc: a cache address (0x180000000 up, low 48 bits) with a code in the high bits
    pr = parse_runs(open(os.path.join(d, "fixtures-pac.txt")).read()); assert set(pr) == {"/".join(f) for f in FIXTURES}, sorted(pr)
    for k, (rc, out) in pr.items():
        m = re.search(r"signal 11 .* at pc (0x[0-9a-f]+)", out[0] if out else ""); pc = int(m[1], 16) if m else 0
        assert rc == 139 and pc >> 48 and 0x180000000 <= pc & 0xffffffffffff < 0x300000000, (k, rc, out[:1])
    # a fixture run that loses an agreement, or reports a PAC false pass for a fixture the Mac also runs, is caught
    bad = st.replace("=== inix-448/lld/fixed-s5_closure rc=0", "=== inix-448/lld/fixed-s5_closure rc=139"); assert compare_text(bad, orc)[2]
    bad = st.replace("=== inix-429/lld/swb-s1_print rc=0\n  out hi", "=== inix-429/lld/swb-s1_print rc=0\n  out ho"); assert compare_text(bad, orc)[2]
    print("pac676 selftest: wrapper, checker (good and 6 bad transcripts), the committed transcript, and the fixture comparison (%d agree, %d PAC false passes) pass" % (len(agree), len(fp)))

def main(a):
    if a[:1] == ["build"] and len(a) == 2: build(a[1])
    elif a[:1] == ["run"] and len(a) == 3: run(a[1], a[2])
    elif a[:1] == ["run-fixtures"] and len(a) in (2, 3) and a[2:] in ([], ["pac"], ["nopatch"]): run_fixtures(a[1], a[2] if a[2:] else "stripped")
    elif a[:1] == ["check"] and len(a) == 2: check(a[1])
    elif a[:1] == ["compare"] and len(a) in (2, 3) and a[2:] in ([], ["nopatch"], ["exact"]): compare(a[1], a[2] if a[2:] else "stripped")
    elif a == ["selftest"]: selftest()
    else: sys.exit(__doc__)
if __name__ == "__main__": main(sys.argv[1:])
