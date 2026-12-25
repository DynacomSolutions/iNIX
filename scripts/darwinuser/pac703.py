#!/usr/bin/env python3
"""10.INIX-703: Xcode's arm64 (non-arm64e) tools under dxrun with their PAC keys off, against the Mac.

XNU runs a program whose cpusubtype is not arm64e with user JOP disabled (IMGPF_NOJOP); dxrun asks for the same with
prctl(PR_PAC_SET_ENABLED_KEYS). qemu-user 11.1.3 lacks that prctl; the pinned build of scripts/darwinuser/qemu/build.sh adds it
(local patch 0001). With it, dyld_info, vtool, otool and lipo run under DXRUN_NOPATCH on the PAC-kept, never-patched shared cache.

  python3 -I scripts/darwinuser/pac703.py extract RUNLOG OUTDIR    # a `gh run view --log` of codesign-verify-inix-206 (gone at 10.INIX-724; now xctest-oracle.yml with script=scripts/signing/oracle206.sh) (xcode27): the
                                                                    # results text (OUTDIR/mac-results.txt) and the Mac-built images
  python3 -I scripts/darwinuser/pac703.py tools OUTDIR [APPLEDIR]   # the Mac's inspect calls under dxrun (DXTRAP, DXRUN, DXROOT, QEMU):
                                                                    # OUTDIR/tools.txt. APPLEDIR: the Apple-linked images (default 206's)
  python3 -I scripts/darwinuser/pac703.py compare-tools DIR MACRESULTS   # offline: DIR/tools.txt against the Mac's inspect section
  python3 -I scripts/darwinuser/pac703.py probe OUTDIR PROBE...     # each probe with its tamper forms under dxrun: OUTDIR/probe.txt
  python3 -I scripts/darwinuser/pac703.py compare-probe DIR MACRESULTS   # offline: DIR/probe.txt against the Mac's INIX-703 section
  python3 -I scripts/darwinuser/pac703.py prctl OUTDIR QEMU...      # patch 0001's test (qemu/pacprctl.S) under each qemu-aarch64
  python3 -I scripts/darwinuser/pac703.py selftest                  # offline: the committed evidence and broken copies

The calls are the Mac job's (scripts/signing/vm_arm64e_pac.sh, "##### inspect") on 7.INIX-206's lld-linked and Apple-linked images,
less `objdump --macho --chained-fixups` (Xcode's llvm-objdump is not in the root). Black-box: Apple's tools run unchanged; nothing of
theirs is read beyond the Mach-O header's cpusubtype (by dxrun, as XNU does)."""
import base64, concurrent.futures, os, re, shutil, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
A = os.path.join(REPO, "docs", "research", "artifacts")
EVIDENCE = os.path.join(A, "inix-703")
TC = "/Applications/Xcode_27.app/Contents/Developer/Toolchains/XcodeDefault.xctoolchain/usr/bin"
TOOLPATH = {"lipo": TC + "/lipo", "otool": TC + "/llvm-otool", "vtool": TC + "/vtool", "dyld_info": TC + "/dyld_info"}
CALLS = [("lipo", ["-info"]), ("otool", ["-hv"]), ("vtool", ["-show-build"]), ("dyld_info", ["-fixups"]), ("dyld_info", ["-validate_only"]),
         ("otool", ["-l"]), ("otool", ["-tv", "-s", "__TEXT", "__auth_stubs"]), ("otool", ["-s", "__DATA_CONST", "__auth_got"]),
         ("otool", ["-s", "__DATA_CONST", "__auth_ptr"]), ("otool", ["-s", "__DATA", "__auth_ptr"]), ("otool", ["-s", "__DATA_CONST", "__cfstring"])]
LLD = "docs/research/artifacts/inix-206/lld"
NAMES = sorted(os.listdir(os.path.join(A, "inix-206", "lld")))
XCODE = re.compile(r"/(?:Applications|Volumes/Xcode)/Xcode[^/]*\.app")
CHECKOUT = re.compile(r"/Users/[^/\s]+/(?:[^/\s]+/)*?_work/iNIX/iNIX/")      # the Mac runner's checkout (A is made absolute there)
MACTMP = re.compile(r"(?:/private)?/var/folders/[^/\s]+/[^/\s]+/T/tmp\.\w+")  # the Mac job's mktemp -d

def inputs():
    return ["%s/%s" % (LLD, n) for n in NAMES] + ["$TMP/apple/%s" % n for n in NAMES]

def norm(l):
    return XCODE.sub("$XCODE.app", MACTMP.sub("$TMP", CHECKOUT.sub("", l)).replace("/private$TMP", "$TMP"))

def key(tool, args, path):
    return "xcrun %s %s %s" % (tool, " ".join(args), path)

def mac_inspect(path):
    """{call: (rc, lines)} for the Mac's inspect section (lines normalised)."""
    o = {}; cur = None; on = False
    for l in open(path, errors="replace").read().splitlines():
        if l.startswith("##### "): on = l == "##### inspect"; cur = None; continue
        if not on: continue
        m = re.match(r"--- (xcrun .*)$", l)
        if m: cur = norm(m[1]); o[cur] = [None, []]; continue
        if cur is None: continue
        m = re.match(r"rc=(-?\d+)$", l)
        if m: o[cur][0] = int(m[1]); cur = None; continue
        o[cur][1].append(norm(l))
    return o

KEEP_SECTIONS = ("##### host", "##### inspect", "##### INIX-703 arm64 tools and the PAC probe")

def extract(log, out):
    """Strip the `gh run view --log` prefixes; write the results text and decode the base64 images."""
    os.makedirs(out, exist_ok=True); body = []
    for l in open(log, errors="replace").read().splitlines():
        m = re.match(r"^[^\t]*\t[^\t]*\t\ufeff?\d{4}-\d\d-\d\dT[\d:.]+Z ?(.*)$", l)
        body.append(m[1] if m else l)
    txt = "\n".join(body)
    i = txt.find("\n=====INIX-206-RESULTS-BEGIN=====\n"); j = txt.find("\n=====INIX-206-RESULTS-END=====")
    res = txt[i + 34:j + 1] if i >= 0 and j > i else txt
    cut = re.split(r"\n=====INIX-206-BIN ", res, maxsplit=1)
    text = cut[0]
    text = re.sub(r"=====INIX-703-BIN [^\n]*=====\n.*?=====INIX-703-BIN-END=====\n?", "", text, flags=re.S)
    keep = []; on = False
    for l in text.splitlines():
        if l.startswith("##### "): on = l in KEEP_SECTIONS
        if on: keep.append(l)
    open(os.path.join(out, "mac-results.txt"), "w").write("\n".join(keep) + "\n")
    os.makedirs(os.path.join(out, "apple"), exist_ok=True); n = 0
    for name, size, b64 in re.findall(r"=====INIX-(?:206|703)-BIN (\S+) +(\d+)=====\n(.*?)(?=\n=====)", res, flags=re.S):
        data = base64.b64decode("".join(b64.split()))
        assert len(data) == int(size), name
        d = os.path.join(out, "apple") if not name.startswith("pac703") else out
        open(os.path.join(d, name), "wb").write(data); n += 1
    print("%s: %d images" % (os.path.join(out, "mac-results.txt"), n))

def run_one(rs, env, cwd, tool, args, path, host_path):
    p = subprocess.run(["sh", rs, "120", TOOLPATH[tool], *args, host_path], env=env, cwd=cwd, capture_output=True, text=True, errors="replace")
    rc = p.returncode if p.returncode >= 0 else 128 - p.returncode
    lines = [l for l in (p.stdout + p.stderr).splitlines() if not l.startswith(("dxrun:", "["))]
    diag = [l for l in p.stderr.splitlines() if l.startswith("dxrun:")][:6]
    return key(tool, args, path), rc, lines, diag

def tools(out, apple):
    for v in ("DXTRAP", "DXRUN", "DXROOT", "QEMU"):
        if not os.environ.get(v): sys.exit("tools needs DXTRAP, DXRUN, DXROOT and QEMU (the pinned qemu-aarch64 with patch 0001)")
    root = os.environ["DXROOT"]; rs = os.path.join(HERE, "run.sh")
    os.makedirs(os.path.join(root, "tmp"), exist_ok=True)
    w = tempfile.mkdtemp(prefix="inix703-", dir=os.path.join(root, "tmp")); dw = w[len(root.rstrip("/")):]
    try:
        os.makedirs(os.path.join(w, LLD)); os.makedirs(os.path.join(w, "T", "apple"))
        for n in NAMES:
            shutil.copy(os.path.join(A, "inix-206", "lld", n), os.path.join(w, LLD, n))
            shutil.copy(os.path.join(apple, n), os.path.join(w, "T", "apple", n))
        env = dict(os.environ); env["DXTRAP"] = env["DXTRAP"].split(",")[0]
        for k in ("DXRUN_NOPATCH", "DXRUN_PAC", "DXRUN_TRACE"): env.pop(k, None)
        env.setdefault("TZ", "PST8PDT")   # the Mac runner's zone: otool -l prints LC_LOAD_DYLIB time stamps in local time
        jobs = []
        for path in inputs():
            hp = path.replace("$TMP", dw + "/T")
            for tool, args in CALLS: jobs.append((tool, args, path, hp))
        with concurrent.futures.ThreadPoolExecutor(int(os.environ.get("JOBS", "8"))) as ex:
            res = list(ex.map(lambda j: run_one(rs, env, w, *j), jobs))
    finally:
        shutil.rmtree(w, ignore_errors=True)
    lines = []; diags = []
    for k, rc, ls, dg in res:
        lines.append("--- " + k); lines += [norm(l.replace(dw + "/T", "$TMP")) for l in ls]; lines.append("rc=%d" % rc)
        if dg: diags += ["--- %s rc=%d" % (k, rc)] + dg
    os.makedirs(out, exist_ok=True); f = os.path.join(out, "tools.txt")
    open(os.path.join(out, "dxrun-diag.txt"), "w").write("\n".join(diags) + "\n")
    open(f, "w").write("##### inspect\n" + "\n".join(lines) + "\n"); print(f)

def compare_text(ours, mac):
    """{tool: [equal, differ, missing]}, problems."""
    counts = {}; bad = []
    for path in inputs():
        for tool, args in CALLS:
            k = key(tool, args, path); c = counts.setdefault(tool, [0, 0, 0])
            if k not in mac or k not in ours: c[2] += 1; bad.append("%s: missing (%s)" % (k, "Mac" if k not in mac else "dxrun")); continue
            if tuple(ours[k]) == tuple(mac[k]): c[0] += 1
            else:
                c[1] += 1; o, m = ours[k], mac[k]
                d = next((i for i in range(max(len(o[1]), len(m[1]))) if o[1][i:i + 1] != m[1][i:i + 1]), None)
                bad.append("%s: dxrun rc %s, Mac rc %s; first differing line %s: dxrun %r, Mac %r" %
                           (k, o[0], m[0], d, o[1][d] if d is not None and d < len(o[1]) else None, m[1][d] if d is not None and d < len(m[1]) else None))
    return counts, bad

def compare_tools(d, macres):
    counts, bad = compare_text(mac_inspect(os.path.join(d, "tools.txt")), mac_inspect(macres))
    for b in bad: print("DIFFER", b)
    for t, (e, x, m) in counts.items(): print("pac703 %-9s %3d equal, %d differ, %d missing" % (t, e, x, m))
    tot = [sum(c[i] for c in counts.values()) for i in range(3)]
    print("pac703 compare-tools: %d of %d calls give the Mac's exit code and output exactly" % (tot[0], sum(tot)))
    if bad: sys.exit(1)

PROBE_ARGS = [[], ["x"], ["x", "y"]]
def probe(out, probes):
    for v in ("DXTRAP", "DXRUN", "DXROOT", "QEMU"):
        if not os.environ.get(v): sys.exit("probe needs DXTRAP, DXRUN, DXROOT and QEMU")
    root = os.environ["DXROOT"]; rs = os.path.join(HERE, "run.sh"); lines = []
    w = tempfile.mkdtemp(prefix="inix703-", dir=os.path.join(root, "tmp"))
    try:
        env = dict(os.environ); env["DXTRAP"] = env["DXTRAP"].split(",")[0]
        for k in ("DXRUN_NOPATCH", "DXRUN_PAC", "DXRUN_TRACE"): env.pop(k, None)
        for pr in probes:
            n = os.path.basename(pr); shutil.copy(pr, os.path.join(w, n)); os.chmod(os.path.join(w, n), 0o755)
            for a in PROBE_ARGS:
                p = subprocess.run(["sh", rs, "60", "./" + n, *a], env=env, cwd=w, capture_output=True, text=True, errors="replace")
                rc = p.returncode if p.returncode >= 0 else 128 - p.returncode
                lines.append("=== pac703 %s [%s]" % (n, " ".join(a)))
                lines += [l for l in p.stdout.splitlines()]
                lines += ["  err " + l for l in p.stderr.splitlines() if l.startswith("dxrun: pointer authentication failure")]
                lines.append("rc=%d" % rc)
    finally:
        shutil.rmtree(w, ignore_errors=True)
    os.makedirs(out, exist_ok=True); f = os.path.join(out, "probe.txt"); open(f, "w").write("\n".join(lines) + "\n"); print(f)

def probe_runs(txt):
    """{(image, args): (rc, stdout lines)} from a probe transcript or the Mac's INIX-703 section."""
    o = {}; cur = None
    for l in txt.splitlines():
        m = re.match(r"=== pac703 (\S+) \[(.*)\]$", l)
        if m: cur = (m[1], m[2]); o[cur] = [None, []]; continue
        if cur is None or l.startswith(("--- ", "  err ", "scripts/signing/")): continue
        m = re.match(r"rc=(-?\d+)$", l)
        if m: o[cur][0] = int(m[1]); cur = None; continue
        o[cur][1].append(l)
    return o

# The probe's forms: Mac (dynamic image, Apple clang) and dxrun. The tamper forms are combined instructions (blraa, retab). The Mac's CPU has
# FEAT_FPAC without FEAT_FPACCOMBINE, so they poison the pointer and the branch faults (SIGSEGV, rc 139, "possible pointer authentication
# failure"); qemu's Neoverse N2 has FPACCOMBINE, so they trap and dxrun reports EXC_ARM_PAC_FAIL / SIGBUS (rc 138), as 10.INIX-701 found.
PROBE_KNOWN = {("pac703-dyn", "x"): (138, 139), ("pac703-dyn", "x y"): (138, 139)}

def compare_probe_text(ours, mac):
    """(equal, known, problems) for the dynamic probe: stdout always as the Mac's; rc equal, or the known FPACCOMBINE pair."""
    o, m = probe_runs(ours), probe_runs(mac); eq, known, bad = [], [], []
    for a in PROBE_ARGS:
        k = ("pac703-dyn", " ".join(a))
        if k not in o or k not in m: bad.append("%r: missing" % (k,)); continue
        if o[k][1] != m[k][1]: bad.append("%r: dxrun %r, Mac %r" % (k, o[k][1], m[k][1])); continue
        if o[k][0] == m[k][0]: eq.append(k)
        elif PROBE_KNOWN.get(k) == (o[k][0], m[k][0]): known.append(k)
        else: bad.append("%r: dxrun rc %s, Mac rc %s" % (k, o[k][0], m[k][0]))
    return eq, known, bad

def compare_probe(d, macres):
    eq, known, bad = compare_probe_text(open(os.path.join(d, "probe.txt")).read(), open(macres).read())
    for b in bad: print("DIFFER", b)
    print("pac703 compare-probe: %d exact, %d known (FPACCOMBINE: dxrun 138, Mac 139), stdout equal throughout" % (len(eq), len(known)))
    if bad: sys.exit(1)

def prctl(out, qemus):
    """Build scripts/darwinuser/qemu/pacprctl.S (clang, lld) and run it under each qemu-aarch64: exit 0 = patch 0001's prctl works."""
    os.makedirs(out, exist_ok=True); b = os.path.join(out, "pacprctl"); lines = []
    subprocess.run(["clang", "--target=aarch64-linux-gnu", "-march=armv8.3-a", "-nostdlib", "-static", "-fuse-ld=lld", "-Wl,-e,_start", "-o", b,
                    os.path.join(HERE, "qemu", "pacprctl.S")], check=True)
    for q in qemus:
        v = subprocess.run([q, "--version"], capture_output=True, text=True).stdout.splitlines()[:1]
        for cpu in ("neoverse-n2,pauth-impdef=on", "cortex-a57"):
            p = subprocess.run(["timeout", "30", q, "-cpu", cpu, b], capture_output=True, text=True)
            lines.append("qemu %s (%s) -cpu %s: rc=%d" % (q, v[0] if v else "?", cpu, p.returncode))
    f = os.path.join(out, "prctl.txt"); open(f, "w").write("\n".join(lines) + "\n"); print(f); print("\n".join(lines))

LLDB = "/Applications/Xcode_27.app/Contents/Developer/usr/bin/lldb"
def lanes(out):
    """keys-host: dyld_info -validate_only under the host qemu (no prctl): refused, rc 127. keys-pinned: the same under $QEMU: runs, rc 0.
    lldb-version: lldb --version (stdout). lldb-launch: process launch of the 676 probe: debugserver needs another task's port."""
    for v in ("DXTRAP", "DXRUN", "DXROOT", "QEMU"):
        if not os.environ.get(v): sys.exit("lanes needs DXTRAP, DXRUN, DXROOT and QEMU")
    root = os.environ["DXROOT"]; rs = os.path.join(HERE, "run.sh"); lines = []
    w = tempfile.mkdtemp(prefix="inix703-", dir=os.path.join(root, "tmp"))
    try:
        shutil.copy(os.path.join(A, "inix-676", "dxrun", "pac676-probe"), os.path.join(w, "pac676-probe"))
        shutil.copy(os.path.join(A, "inix-206", "lld", "pac-ios.dylib"), os.path.join(w, "pac-ios.dylib"))
        for lane, q, argv in [("keys-host", "/usr/bin/qemu-aarch64", [TOOLPATH["dyld_info"], "-validate_only", "pac-ios.dylib"]),
                              ("keys-pinned", os.environ["QEMU"], [TOOLPATH["dyld_info"], "-validate_only", "pac-ios.dylib"]),
                              ("lldb-version", os.environ["QEMU"], [LLDB, "--version"]),
                              ("lldb-launch", os.environ["QEMU"], [LLDB, "-b", "-o", "process launch", "pac676-probe"])]:
            env = dict(os.environ); env["DXTRAP"] = env["DXTRAP"].split(",")[0]; env["QEMU"] = q
            p = subprocess.run(["sh", rs, "120", *argv], env=env, cwd=w, capture_output=True, text=True, errors="replace")
            lines.append("=== %s rc=%d" % (lane, p.returncode))
            lines += ["  out " + l.replace(w, "$W") for l in p.stdout.splitlines() if not l.startswith("[")][:12]
            lines += ["  err " + l for l in p.stderr.splitlines() if l.startswith(("dxrun: fatal", "error:"))][:4]
    finally:
        shutil.rmtree(w, ignore_errors=True)
    f = os.path.join(out, "lanes.txt"); open(f, "w").write("\n".join(lines) + "\n"); print(f)

def selftest():
    mac = os.path.join(EVIDENCE, "mac-results.txt"); mi = mac_inspect(mac)
    ours = mac_inspect(os.path.join(EVIDENCE, "tools.txt"))
    counts, bad = compare_text(ours, mi); assert not bad, bad[:3]
    assert sum(c[0] for c in counts.values()) == len(inputs()) * len(CALLS) == 220, counts
    tt = open(os.path.join(EVIDENCE, "tools.txt")).read()
    # broken copies: a changed fixup, a changed exit code, a dropped call, a time stamp in another zone, a lost trailing space
    for a, b in [("auth-rebase  0x00004018 (div=0x1234", "auth-rebase  0x00004018 (div=0x1235"), ("Non-fat file", "Fat file"),
                 ("   time stamp 2 Wed Dec 31 16:00:02 1969", "   time stamp 2 Thu Jan  1 07:00:02 1970"), ("8008d983 \n", "8008d983\n")]:
        assert a in tt, a
        assert compare_text(mac_inspect_text(tt.replace(a, b, 1)), mi)[1], a
    m = re.search(r"--- xcrun vtool -show-build \$TMP/apple/pac-ios.exe\n(.*?\n)?rc=0", tt, flags=re.S); assert m
    assert compare_text(mac_inspect_text(tt.replace(m[0], m[0][:-1] + "1", 1)), mi)[1]
    assert compare_text(mac_inspect_text(tt.split("--- xcrun dyld_info -fixups $TMP/apple/pacsw-macos.exe")[0]), mi)[1]
    # normalisation: the Mac runner's checkout, mktemp and Xcode paths
    assert norm("/Users/runner/work/_work/iNIX/iNIX/docs/x /var/folders/r4/ab_c/T/tmp.4alyMO74bp/apple/y /Volumes/Xcode/Xcode.app/z") == \
        "docs/x $TMP/apple/y $XCODE.app/z"
    # the probe: 1 exact, 2 known; a NOT caught tamper, a changed rc or stdout is caught
    pt = open(os.path.join(EVIDENCE, "probe.txt")).read(); mt = open(mac).read()
    eq, known, pb = compare_probe_text(pt, mt); assert not pb and len(eq) == 1 and len(known) == 2, (eq, known, pb)
    for a, b in [("rc=138", "rc=4"), ("pac676 ok", "pac676 FAIL sign"), ("rc=0", "rc=2")]:
        assert compare_probe_text(pt.replace(a, b, 1), mt)[2], a
    # the Mac evidence: Xcode 27, the four tools are arm64 (not arm64e), and the static probe is refused there (no strict signature)
    assert "Xcode 27.0" in mt and mt.count("Mach-O 64-bit executable arm64\n") >= 5, "Mac tool identities"
    assert re.search(r"=== pac703 pac676-probe \[\]\n.*?rc=137", mt, flags=re.S)
    # the lanes: the host qemu refuses the arm64 tool, the pinned one runs it; lldb --version as the Mac prints it; launch refused
    lt = open(os.path.join(EVIDENCE, "lanes.txt")).read()
    assert re.search(r"=== keys-host rc=127\n  err dxrun: fatal: DXRUN_NOPATCH: \S+/dyld_info is arm64, not arm64e; XNU runs it with its PAC keys disabled", lt)
    assert "=== keys-pinned rc=0\n  out pac-ios.dylib [arm64e]:\n" in lt
    v = re.search(r"--- xcrun lldb --version\n(.*?)\nrc=0", mt, flags=re.S)[1].splitlines()
    assert re.search(r"=== lldb-version rc=0\n((?:  out .*\n)*)", lt)[1].replace("  out ", "").splitlines() == v, v
    assert re.search(r"=== lldb-launch rc=1\n(  out .*\n)*  err error: failed to send the handshake ack", lt)
    pr = open(os.path.join(EVIDENCE, "prctl.txt")).read().splitlines()
    assert [l.rsplit("rc=", 1)[1] for l in pr] == ["0", "1", "1", "1"] and "toolchains/qemu-11.1.3-inix" in pr[0] and "/usr/bin/qemu-aarch64" in pr[2], pr
    print("pac703 selftest: %d of %d tool calls equal the Mac's (Xcode 27), 6 broken copies caught; probe 1 exact, 2 known, 3 broken copies "
          "caught; Mac tool identities and the static probe refusal hold" % (sum(c[0] for c in counts.values()), len(inputs()) * len(CALLS)))

def mac_inspect_text(txt):
    f = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False)
    try:
        f.write(txt); f.close(); return mac_inspect(f.name)
    finally:
        os.unlink(f.name)

def main(a):
    if a[:1] == ["extract"] and len(a) == 3: extract(a[1], a[2])
    elif a[:1] == ["tools"] and len(a) in (2, 3): tools(a[1], a[2] if len(a) == 3 else os.path.join(A, "inix-206", "apple"))
    elif a[:1] == ["compare-tools"] and len(a) == 3: compare_tools(a[1], a[2])
    elif a[:1] == ["probe"] and len(a) >= 3: probe(a[1], a[2:])
    elif a[:1] == ["compare-probe"] and len(a) == 3: compare_probe(a[1], a[2])
    elif a[:1] == ["prctl"] and len(a) >= 3: prctl(a[1], a[2:])
    elif a[:1] == ["lanes"] and len(a) == 2: lanes(a[1])
    elif a == ["selftest"]: selftest()
    else: sys.exit(__doc__)

if __name__ == "__main__": main(sys.argv[1:])
