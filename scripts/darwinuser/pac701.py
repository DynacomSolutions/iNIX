#!/usr/bin/env python3
"""10.INIX-701: dxrun reports a trapped PAC failure as the Mac does (SIGBUS, rc 138), and traps Darwin's svc with Linux syscall user dispatch.

  python3 -I scripts/darwinuser/pac701.py run OUTDIR       # the lanes below (DXTRAP=dxtrap.so, DXRUN, DXROOT = an extract-only root): OUTDIR/transcript.txt
  python3 -I scripts/darwinuser/pac701.py check DIR        # offline: every lane of DIR/transcript.txt gives what it must
  python3 -I scripts/darwinuser/pac701.py tools OUTDIR     # Apple's arm64e codesign (-dv, -s - -f, --verify) on 7.INIX-206's executables: OUTDIR/tools.txt
  python3 -I scripts/darwinuser/pac701.py compare-tools DIR  # offline: DIR/tools.txt against the Mac's codesign transcript (206 mac-vm-results.txt)
  python3 -I scripts/darwinuser/pac701.py selftest         # offline: the checker on good and bad transcripts, the committed evidence

The fixtures run with `pac676.py run-fixtures OUT nopatch` and compare with `pac676.py compare OUT exact`.

The lanes (the probes are 10.INIX-676's and 10.INIX-686's, written for those rows, with no Apple code in them):
  dxtrap-pac   pac676-probe under the dxtrap plugin: the seven checks pass; both tamper forms die of a PAC failure that dxrun reports as XNU
               does, EXC_BAD_ACCESS / EXC_ARM_PAC_FAIL, so SIGBUS and rc 138 (the exception class of the frame's ESR record says FPAC)
  sud-pac      the same with DXRUN_NOPATCH=sud and no plugin: syscall user dispatch sends the probe's svc to dxrun (qemu-user emulates
               PR_SET_SYSCALL_USER_DISPATCH), so the PAC probe runs with nothing rewritten and no plugin
  sud-trap     trap686-probe with DXRUN_NOPATCH=sud: its system call checks pass and its first mrs TPIDRRO_EL0 check fails (rc 2), because
               nothing handles mrs in that mode: AArch64 Linux keeps TPIDRRO_EL0 at 0 for user tasks
  sud-cache    swb-s1_print on the PAC-kept shared cache with DXRUN_NOPATCH=sud: dyld dies at its first TSD read (SIGSEGV, fault address
               a small TSD slot offset), the same gap on Apple code
  noplugin     DXRUN_NOPATCH=1 with neither plugin nor sud: refused, rc 127 (10.INIX-686's rule)
  arm64-tool   Xcode's dyld_info (arm64, not arm64e) under the plugin: refused, rc 127. XNU runs it with its PAC keys disabled (IMGPF_NOJOP);
               dxrun asks Linux for the same (PR_PAC_SET_ENABLED_KEYS), which qemu-user does not implement"""
import os, re, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import pac676 as P
A = os.path.join(REPO, "docs", "research", "artifacts")
EVIDENCE = os.path.join(A, "inix-701", "dxrun")
PAC_PROBE = os.path.join(A, "inix-676", "dxrun", "pac676-probe")
TRAP_PROBE = os.path.join(A, "inix-686", "dxrun", "trap686-probe")
CACHE_FX = os.path.join(A, "inix-429", "lld", "swb-s1_print")
PAC_OK = ["sign", "strip", "auth", "call", "modifier", "pacga", "ldraa"]
LANES = ["dxtrap-pac", "dxtrap-pac-call", "dxtrap-pac-ret", "sud-pac", "sud-pac-call", "sud-pac-ret", "sud-trap", "sud-cache", "noplugin", "arm64-tool"]
DYLD_INFO = "/Applications/Xcode_27.app/Contents/Developer/Toolchains/XcodeDefault.xctoolchain/usr/bin/dyld_info"
PACFAIL = re.compile(r"dxrun: pointer authentication failure \(ESR 0x([0-9a-f]+), FPAC\): Darwin EXC_BAD_ACCESS EXC_ARM_PAC_FAIL, SIGBUS$")
SUD = re.compile(r"dxrun: syscall user dispatch: first Darwin svc, return address 0x[0-9a-f]+$")
KEEP = re.compile(r"^dxrun: (pointer authentication failure|syscall user dispatch|Darwin process got signal|fatal: DXRUN_NOPATCH)")

def run(out):
    trap = os.environ.get("DXTRAP")
    if not trap or not os.environ.get("DXROOT"): sys.exit("run needs DXTRAP=dxtrap.so and DXROOT=an extract-only root (docs/research/inix-686-dxrun-runtime-traps.md)")
    os.makedirs(out, exist_ok=True); rs = os.path.join(HERE, "run.sh"); lines = []
    q = subprocess.run(["qemu-aarch64", "--version"], capture_output=True, text=True).stdout.splitlines()[:1]
    lines.append("host %s qemu %s" % (os.uname().machine, q[0] if q else "none"))
    with tempfile.TemporaryDirectory(dir=out) as t:
        fx = os.path.join(t, "swb-s1_print"); open(fx, "wb").write(open(CACHE_FX, "rb").read()); os.chmod(fx, 0o755)
        for lane in LANES:
            env = dict(os.environ)
            for k in ("DXTRAP", "DXRUN_NOPATCH", "DXRUN_PAC", "DXRUN_TRACE", "QEMU_ONE_INSN_PER_TB"): env.pop(k, None)
            if lane.startswith(("dxtrap", "arm64")): env["DXTRAP"] = trap.split(",")[0]
            elif lane.startswith("sud"): env["DXRUN_NOPATCH"] = "sud"; env["DXRUN_TRACE"] = "1"
            else: env["DXRUN_NOPATCH"] = "1"
            if lane.startswith("dxtrap"): env["DXRUN_TRACE"] = "1"
            prog = {"sud-trap": [TRAP_PROBE], "sud-cache": [fx], "noplugin": [PAC_PROBE], "arm64-tool": [DYLD_INFO, "-fixups", PAC_PROBE]}.get(lane) or \
                [PAC_PROBE] + {"call": ["x"], "ret": ["x", "y"]}.get(lane.rsplit("-", 1)[-1], [])
            p = subprocess.run(["sh", rs, "90", *prog], env=env, capture_output=True, text=True)
            lines.append("=== %s rc=%d" % (lane, P.rcof(p)))
            lines += ["  out " + l for l in p.stdout.splitlines() if not l.startswith("[")][:10]
            lines += ["  err " + l for l in p.stderr.splitlines() if KEEP.match(l)][:4]
    f = os.path.join(out, "transcript.txt"); open(f, "w").write("\n".join(lines) + "\n"); print(f)

# 7.INIX-206's executables that the Mac job signed and verified (vm_arm64e_pac.sh: codesign -dv, codesign -s - -f, codesign --verify), in its order
TOOL_EXES = ["%s-%s.exe" % (w, n) for w in ("lld", "apple") for n in ("pac-ios", "pac-iossim", "pac-macos", "pacsw-ios", "pacsw-macos")]
CODESIGN = [["-dv"], ["-s", "-", "-f"], ["--verify", "--strict", "--verbose=2"]]

def mac_codesign():
    """{"codesign ARGS $TMP/signed/NAME": (rc, lines)} from the Mac's 206 transcript, paths as the Mac printed them less /private."""
    o = {}; cur = None
    for l in open(os.path.join(A, "inix-206", "mac-vm-results.txt")).read().splitlines():
        m = re.match(r"--- (codesign .*\$TMP/signed/\S+)$", l)
        if m: cur = m[1]; o[cur] = [None, []]; continue
        if cur is None: continue
        m = re.match(r"rc=(\d+)$", l)
        if m: o[cur][0] = int(m[1]); cur = None; continue
        o[cur][1].append(l.replace("/private$TMP", "$TMP"))
    return o

def tools(out):
    """Run Apple's codesign (arm64e, from the macOS system volume) under dxrun on the PAC-kept, never-patched root, exactly as the Mac job did."""
    trap = os.environ.get("DXTRAP")
    if not trap or not os.environ.get("DXROOT"): sys.exit("tools needs DXTRAP=dxtrap.so and DXROOT=an extract-only root with /usr/bin/codesign")
    os.makedirs(out, exist_ok=True); rs = os.path.join(HERE, "run.sh"); lines = []
    with tempfile.TemporaryDirectory(dir=out) as t:
        sd = os.path.join(t, "signed"); os.makedirs(sd)
        for n in TOOL_EXES:
            w, rest = n.split("-", 1)
            f = os.path.join(sd, n); open(f, "wb").write(open(os.path.join(A, "inix-206", w, rest), "rb").read()); os.chmod(f, 0o755)
            for args in CODESIGN:
                env = dict(os.environ); env["DXTRAP"] = trap.split(",")[0]
                for k in ("DXRUN_NOPATCH", "DXRUN_PAC", "DXRUN_TRACE"): env.pop(k, None)
                p = subprocess.run(["sh", rs, "120", "/usr/bin/codesign", *args, f], env=env, capture_output=True, text=True)
                lines.append("=== codesign %s $TMP/signed/%s rc=%d" % (" ".join(args), n, P.rcof(p)))
                lines += ["  out " + l.replace(t, "$TMP") for l in (p.stdout + p.stderr).splitlines()]
    f = os.path.join(out, "tools.txt"); open(f, "w").write("\n".join(lines) + "\n"); print(f)

def compare_tools_text(txt, mac):
    """(equal, problems): each codesign call's rc and output against the Mac's."""
    runs = parse(txt); eq, bad = [], []
    want = ["codesign %s $TMP/signed/%s" % (" ".join(a), n) for n in TOOL_EXES for a in CODESIGN]
    got = {}
    for l in txt.splitlines():
        m = re.match(r"=== (codesign .*) rc=(-?\d+)$", l)
        if m: got[m[1]] = [int(m[2]), []]; cur = m[1]; continue
        if l.startswith("  out ") and got: got[cur][1].append(l[6:])
    if sorted(got) != sorted(want): bad.append("calls run: %d, want %d" % (len(got), len(want)))
    for k in want:
        if k not in got or k not in mac: continue
        if got[k][0] == mac[k][0] and got[k][1] == mac[k][1]: eq.append(k)
        else: bad.append("%s: dxrun rc %d %r, Mac rc %r %r" % (k, got[k][0], got[k][1][:3], mac[k][0], mac[k][1][:3]))
    return eq, bad

def compare_tools(d):
    eq, bad = compare_tools_text(open(os.path.join(d, "tools.txt")).read(), mac_codesign())
    for k in eq: print("EQUAL", k)
    for b in bad: print("DIFFER", b)
    if bad or len(eq) != len(TOOL_EXES) * len(CODESIGN): sys.exit(1)
    print("pac701 compare-tools: %d of %d codesign calls (arm64e codesign, PAC kept, nothing rewritten) give the Mac's exit code and output exactly" % (len(eq), len(eq)))

def parse(txt):
    runs = {}; cur = None
    for l in txt.splitlines():
        m = re.match(r"=== (\S+) rc=(-?\d+)$", l)
        if m: cur = m[1]; runs[cur] = [int(m[2]), [], []]; continue
        if cur and l.startswith("  out "): runs[cur][1].append(l[6:])
        if cur and l.startswith("  err "): runs[cur][2].append(l[6:])
    return runs

def check_text(txt):
    """Problems with a transcript (empty: each lane gave exactly what the docstring says)."""
    runs = parse(txt); bad = []
    for lane in LANES:
        if lane not in runs: bad.append("%s: missing" % lane); continue
        rc, out, err = runs[lane]
        sud = any(SUD.match(e) for e in err); pf = [PACFAIL.match(e) for e in err]; pf = [m for m in pf if m]
        if lane.startswith("sud") and not sud: bad.append("%s: no system call went through syscall user dispatch" % lane)
        if not lane.startswith("sud") and sud: bad.append("%s: syscall user dispatch was used" % lane)
        if lane in ("dxtrap-pac", "sud-pac"):
            got = [o.split(":")[0].split()[-1] for o in out if ":" in o]
            if rc != 0 or got != PAC_OK or out[-1:] != ["pac676 ok"]: bad.append("%s: rc %d, out %r" % (lane, rc, out))
        elif lane.endswith(("-call", "-ret")):
            # a failed blraa or retab: the CPU traps it (FEAT_FPAC), the frame's ESR has class 0x1c, dxrun gives Darwin SIGBUS (rc 138)
            if rc != 138 or len(pf) != 1 or int(pf[0][1], 16) >> 26 != 0x1c or any("NOT caught" in o for o in out):
                bad.append("%s: rc %d, PAC failure lines %d (want rc 138 and one EXC_ARM_PAC_FAIL line)" % (lane, rc, len(pf)))
        elif lane == "sud-trap":
            got = [o.split(":")[0].split()[-1] for o in out if ":" in o]
            if rc != 2 or got != ["regs", "errno"] or out[-1:] != ["trap686 FAIL tsd"]:
                bad.append("sud-trap: rc %d, out %r (want the two system call checks, then FAIL tsd, rc 2)" % (rc, out))
        elif lane == "sud-cache":
            m = [re.match(r"dxrun: Darwin process got signal 11 \(Darwin 11\) code \d+ at pc 0x[0-9a-f]+, fault address (0x[0-9a-f]+)", e) for e in err]
            m = [x for x in m if x]
            if rc != 139 or len(m) != 1 or not 0 < int(m[0][1], 16) < 0x1000:
                bad.append("sud-cache: rc %d, want SIGSEGV at a TSD slot of a 0 thread pointer" % rc)
        elif lane == "noplugin":
            if rc != 127 or not any("needs the dxtrap qemu plugin" in e for e in err): bad.append("noplugin: rc %d, not refused" % rc)
        elif lane == "arm64-tool":
            if rc != 127 or not any("is arm64, not arm64e; XNU runs it with its PAC keys disabled" in e for e in err):
                bad.append("arm64-tool: rc %d, not refused for its PAC keys" % rc)
        if not lane.endswith(("-call", "-ret")) and pf: bad.append("%s: an unexpected PAC failure" % lane)
    return bad

def check(d):
    bad = check_text(open(os.path.join(d, "transcript.txt")).read())
    for b in bad: print("FAIL", b)
    if bad: sys.exit(1)
    print("pac701 check: PAC failures give Darwin SIGBUS (rc 138) under dxtrap and under syscall user dispatch; the PAC probe passes with sud and no "
          "plugin; sud leaves mrs TPIDRRO_EL0 at 0 (probe and dyld); DXRUN_NOPATCH=1 without the plugin is refused")

def selftest():
    pac = ["  out pac676 %s: x" % c for c in PAC_OK] + ["  out pac676 ok"]
    sud = "  err dxrun: syscall user dispatch: first Darwin svc, return address 0x100004010"
    pf = ["  err dxrun: Darwin process got signal 4 (Darwin 10) code 1 at pc 0x1000040ec, fault address 0x1000040ec, insn 0xd73f0ab8",
          "  err dxrun: pointer authentication failure (ESR 0x72000000, FPAC): Darwin EXC_BAD_ACCESS EXC_ARM_PAC_FAIL, SIGBUS"]
    good = "\n".join(["host x", "=== dxtrap-pac rc=0"] + pac + ["=== dxtrap-pac-call rc=138", "  out pac676 tamper call: x"] + pf +
                     ["=== dxtrap-pac-ret rc=138"] + pf + ["=== sud-pac rc=0"] + pac + [sud] + ["=== sud-pac-call rc=138", sud] + pf +
                     ["=== sud-pac-ret rc=138", sud] + pf +
                     ["=== sud-trap rc=2", "  out trap686 regs: x", "  out trap686 errno: x", "  out trap686 FAIL tsd", sud,
                      "=== sud-cache rc=139", sud, "  err dxrun: Darwin process got signal 11 (Darwin 11) code 1 at pc 0x7f0000001000, fault address 0x8, insn 0x0",
                      "=== noplugin rc=127", "  err dxrun: fatal: DXRUN_NOPATCH=1 needs the dxtrap qemu plugin (x): it answered -38",
                      "=== arm64-tool rc=127", "  err dxrun: fatal: DXRUN_NOPATCH: x is arm64, not arm64e; XNU runs it with its PAC keys disabled, and this kernel cannot disable them (x)"]) + "\n"
    assert check_text(good) == [], check_text(good)
    for a, b in [("=== dxtrap-pac-call rc=138", "=== dxtrap-pac-call rc=132"),        # the old SIGILL
                 ("=== sud-pac-ret rc=138", "=== sud-pac-ret rc=135"),              # Linux's SIGBUS number
                 ("ESR 0x72000000", "ESR 0x02000000"),                              # not the FPAC class
                 ("=== sud-pac rc=0\n" + "\n".join(pac) + "\n" + sud + "\n", "=== sud-pac rc=0\n" + "\n".join(pac) + "\n"),  # no dispatch seen
                 ("=== dxtrap-pac rc=0\n", "=== dxtrap-pac rc=0\n" + sud + "\n"),   # sud in the plugin lane
                 ("  out trap686 FAIL tsd", "  out trap686 tsd: x"),                # mrs suddenly handled: the doc would be wrong
                 ("fault address 0x8,", "fault address 0x18000000,"), ("=== noplugin rc=127", "=== noplugin rc=0"),
                 ("  out pac676 ldraa: x\n", ""), ("=== arm64-tool rc=127", "=== arm64-tool rc=138")]:
        assert good.count(a) >= 1 and check_text(good.replace(a, b, 1)), (a, b)
    assert check_text("")
    # the committed evidence: the lanes, and the fixtures with exact exit codes
    bad = check_text(open(os.path.join(EVIDENCE, "transcript.txt")).read()); assert not bad, bad
    fx = open(os.path.join(EVIDENCE, "fixtures-nopatch.txt")).read(); orc = P.mac_oracle()
    agree, known, bad = P.compare_exact_text(fx, orc); assert not bad and len(agree) == len(P.FIXTURES) - 1 and known == list(P.COMBINED_PAC), (agree, known, bad)
    assert P.PAC_FALSE_PASS <= set(agree)
    agree2, bad2 = P.compare_nopatch_text(fx, orc); assert not bad2 and len(agree2) == len(P.FIXTURES), bad2
    # the exact comparison catches the 686 exit code coming back, Linux's SIGBUS number, and a changed known difference
    for k, rc in [("inix-429/lld/swb-s2_final", 132), ("inix-206/apple/pacsw-macos.exe", 135), ("inix-429/lld/swb-s5_closure", 139), ("inix-429/lld/swb-s6_objc", 0)]:
        m = re.search(r"=== %s rc=\d+" % re.escape(k), fx); assert m
        assert P.compare_exact_text(fx.replace(m[0], "=== %s rc=%d" % (k, rc)), orc)[2], k
    # the Mac's crash reports for the three former false passes name EXC_ARM_PAC_FAIL / SIGBUS (the oracle this mapping follows)
    mac = open(os.path.join(A, "inix-429", "mac-vm-results.txt")).read()
    for n in ("s2_final", "s3_vtable", "s6_objc"):
        m = re.search(r"DiagnosticReports/swb-apple-%s-\S+\nexception \{[^\n]*'type': 'EXC_BAD_ACCESS', 'signal': 'SIGBUS', 'subtype': 'EXC_ARM_PAC_FAIL" % n, mac); assert m, n
    assert re.search(r"swb-apple-s5_closure-\S+\nexception \{[^\n]*'signal': 'SIGSEGV', 'subtype': 'KERN_INVALID_ADDRESS[^\n]*possible pointer authentication failure", mac)
    # the codesign comparison: the committed run is exact; a changed line, rc or missing call is caught
    tt = open(os.path.join(EVIDENCE, "tools.txt")).read(); mc = mac_codesign()
    eq, tb = compare_tools_text(tt, mc); assert not tb and len(eq) == len(TOOL_EXES) * len(CODESIGN), tb
    for a, b in [("satisfies its Designated Requirement", "does not satisfy its Designated Requirement"), ("hashes=13+0", "hashes=12+0"),
                 ("=== codesign -dv $TMP/signed/lld-pac-ios.exe rc=1", "=== codesign -dv $TMP/signed/lld-pac-ios.exe rc=0")]:
        assert a in tt and compare_tools_text(tt.replace(a, b, 1), mc)[1], a
    assert compare_tools_text(tt.split("=== codesign -dv $TMP/signed/apple-pac-ios.exe")[0], mc)[1]
    print("pac701 selftest: checker (good and 10 bad transcripts), the codesign comparison (%d calls, 4 broken copies caught)," % len(eq),
          "the committed lanes, the exact fixture comparison (%d exact, %d known, 4 broken copies caught) "
          "and the Mac crash reports it follows pass" % (len(agree), len(known)))

def main(a):
    if a[:1] == ["run"] and len(a) == 2: run(a[1])
    elif a[:1] == ["check"] and len(a) == 2: check(a[1])
    elif a[:1] == ["tools"] and len(a) == 2: tools(a[1])
    elif a[:1] == ["compare-tools"] and len(a) == 2: compare_tools(a[1])
    elif a == ["selftest"]: selftest()
    else: sys.exit(__doc__)
if __name__ == "__main__": main(sys.argv[1:])
