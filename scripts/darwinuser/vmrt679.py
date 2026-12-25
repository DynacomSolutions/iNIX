#!/usr/bin/env python3
"""9.INIX-679: the checks of .github/workflows/vm-runtime.yml (4.INIX-117, 4.INIX-126) under dxrun on Linux, compared with the Mac's log.

  python3 -I scripts/darwinuser/vmrt679.py run OUT.log [--llvm DIR]    # run every check under dxrun (scripts/darwinuser/run.sh; DXRUN and DXROOT
                                                                       # as there) and write the log in the Mac job's BEGIN/END form; then compare
                                                                       # it with the committed Mac log. --llvm: a bin directory with llvm-profdata
                                                                       # and llvm-cov that read the fixtures' raw profiles (Swift 6.4.1's)
  python3 -I scripts/darwinuser/vmrt679.py compare OURS.log MAC.log    # compare two logs section by section
  python3 -I scripts/darwinuser/vmrt679.py sig FILE...                 # the `codesign -dv` lines of each file, recomputed, and its page hashes checked
  python3 -I scripts/darwinuser/vmrt679.py selftest                    # offline checks of the parsers and comparison rules

Inputs are the committed fixtures of examples/vm-runtime-fixtures: bin/ (Linux-built asan, ubsan, cov-c, cov-swift, backdeploy, the two
compiler-rt dylibs, and loader, which build.sh compiles from src/loader.swift), files/ (Linux-built metallib, .mom, .mlmodelc) and the Apple-built
control files of docs/research/artifacts/inix-021/oracle. The Mac log is docs/research/artifacts/inix-679/mac-39911729207.txt.

What is compared, per section (the Mac printed with otool and codesign; here the same lines are recomputed from the Mach-O load commands):
  signatures-as-committed  every line equal; here the page hashes of each CodeDirectory are also checked against the bytes
  asan      error class, access, region, the non-dyld frames (function, module base name, offset), the summary, the otool -L lines, exit code
  ubsan     the report, the program's output and the exit code
  coverage-c, coverage-swift   program output, exit code, raw profile sizes
  backdeploy               LC_BUILD_VERSION lines, otool -L lines, output, exit code
  asan-from-other-directory   the dyld refusal (library, image UUID, the paths tried, by base name) and the exit code
  load-linux-built, load-apple-built-control   the mom and mlmodelc lines equal. The metallib line is METAL-ELSEWHERE: there is no Metal device
            under dxrun; Metal on Linux is 4.INIX-598 (scripts/metal-linux), and the library bytes equal Xcode's (appletools-selftest, 4.INIX-414)
Sections only one side has (host, the negative loads, coverage reports) are printed, not compared. Exit 0 when nothing differs."""
import hashlib, os, re, shutil, struct, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
FX = os.path.join(REPO, "examples/vm-runtime-fixtures")
ORACLE = os.path.join(REPO, "docs/research/artifacts/inix-021/oracle")
MAC_LOG = os.path.join(REPO, "docs/research/artifacts/inix-679/mac-39911729207.txt")
BINS = ["asan", "ubsan", "cov-c", "cov-swift", "backdeploy", "libclang_rt.asan_osx_dynamic.dylib", "libclang_rt.ubsan_osx_dynamic.dylib"]
CPU_ARM64 = 0x0100000C
LC_LOAD_DYLIB, LC_LOAD_WEAK_DYLIB, LC_CODE_SIGNATURE, LC_BUILD_VERSION, LC_UUID = 0xC, 0x80000018, 0x1D, 0x32, 0x1B
CD_FLAGS = [(0x1, "host"), (0x2, "adhoc"), (0x4, "forced"), (0x100, "kill"), (0x200, "hard"), (0x800, "restrict"), (0x1000, "enforcement"),
            (0x2000, "library-validation"), (0x10000, "runtime"), (0x20000, "linker-signed")]


# ---- Mach-O ----
def arm64_slice(b):
    """(offset, bytes) of the arm64 slice of a thin or fat Mach-O."""
    magic = struct.unpack_from(">I", b, 0)[0]
    if magic in (0xCAFEBABE, 0xCAFEBABF):
        n = struct.unpack_from(">I", b, 4)[0]; wide = magic == 0xCAFEBABF
        for i in range(n):
            if wide: cpu, _, off, size = struct.unpack_from(">iiQQ", b, 8 + i * 32)
            else: cpu, _, off, size = struct.unpack_from(">iiII", b, 8 + i * 20)
            if cpu == CPU_ARM64: return off, b[off:off + size]
        raise ValueError("no arm64 slice")
    if struct.unpack_from("<I", b, 0)[0] != 0xFEEDFACF: raise ValueError("not a 64-bit Mach-O")
    return 0, b


def load_commands(m):
    ncmds = struct.unpack_from("<I", m, 16)[0]; q = 32
    for _ in range(ncmds):
        cmd, size = struct.unpack_from("<II", m, q)
        yield cmd, m[q:q + size]; q += size


def version(v, short=False):
    a, b, c = v >> 16, (v >> 8) & 0xFF, v & 0xFF
    return f"{a}.{b}" if short and c == 0 else f"{a}.{b}.{c}"


def otool_L(path):
    """The lines of `otool -L` (an executable: its name, then each dylib it loads)."""
    m = arm64_slice(open(path, "rb").read())[1]; out = [f"{os.path.basename(path)}:"]
    for cmd, lc in load_commands(m):
        if cmd in (LC_LOAD_DYLIB, LC_LOAD_WEAK_DYLIB):
            off, _, cur, compat = struct.unpack_from("<IIII", lc, 8)
            name = lc[off:].split(b"\0", 1)[0].decode()
            out.append(f"\t{name} (compatibility version {version(compat)}, current version {version(cur)}{', weak' if cmd == LC_LOAD_WEAK_DYLIB else ''})")
    return out


def build_version(path):
    """The five lines `otool -l | grep -A4 LC_BUILD_VERSION` prints."""
    m = arm64_slice(open(path, "rb").read())[1]
    for cmd, lc in load_commands(m):
        if cmd == LC_BUILD_VERSION:
            plat, minos, sdk = struct.unpack_from("<III", lc, 8)
            return ["      cmd LC_BUILD_VERSION", f"  cmdsize {len(lc)}", f" platform {plat}", f"    minos {version(minos, True)}", f"      sdk {version(sdk, True)}"]
    return []


def code_directory(path):
    """(codesign -dv lines, list of problems) for the arm64 slice: the CodeDirectory line and Signature=adhoc, its page hashes checked."""
    off, m = arm64_slice(open(path, "rb").read()); name = os.path.basename(path); bad = []
    sig = next((lc for cmd, lc in load_commands(m) if cmd == LC_CODE_SIGNATURE), None)
    if sig is None: return [f"{name}: code object is not signed at all"], []
    dataoff, datasize = struct.unpack_from("<II", sig, 8); sb = m[dataoff:dataoff + datasize]
    if struct.unpack_from(">I", sb, 0)[0] != 0xFADE0CC0: return [f"{name}: bad superblob"], ["bad superblob magic"]
    count = struct.unpack_from(">I", sb, 8)[0]; cds, cms = [], False
    for i in range(count):
        typ, o = struct.unpack_from(">II", sb, 12 + i * 8)
        if typ == 0 or 0x1000 <= typ < 0x1005: cds.append(o)
        if typ == 0x10000 and struct.unpack_from(">I", sb, o + 4)[0] > 8: cms = True
    lines = []
    for o in cds[:1]:
        magic, length, ver, flags, hoff, _ident, nspecial, ncode, limit, hsize, htype, _plat, pshift = struct.unpack_from(">IIIIIIIIIBBBB", sb, o)
        if magic != 0xFADE0C02: bad.append("bad CodeDirectory magic"); continue
        names = ",".join(n for f, n in CD_FLAGS if flags & f)
        lines.append(f"{name}: CodeDirectory v={ver:x} size={length} flags={flags:#x}({names}) hashes={ncode}+{nspecial} location=embedded")
        h = {1: hashlib.sha1, 2: hashlib.sha256}.get(htype)
        if h is None: bad.append(f"hash type {htype}"); continue
        ps = 1 << pshift if pshift else limit
        for i in range(ncode):
            want = sb[o + hoff + i * hsize:o + hoff + (i + 1) * hsize]
            got = h(m[i * ps:min((i + 1) * ps, limit)]).digest()[:hsize]
            if want != got: bad.append(f"page {i} hash differs"); break
        if limit != dataoff: bad.append(f"code limit {limit} is not the signature offset {dataoff}")
    lines.append(f"{name}: Signature={'adhoc' if not cms else 'signed'}")
    return lines, bad


# ---- logs ----
def sections(text):
    """{name: [lines]} of a log in BEGIN/END form."""
    out, cur = {}, None
    for line in text.splitlines():
        m = re.match(r"^=== (BEGIN|END) (\S+)", line)
        if m and m.group(1) == "BEGIN": cur = m.group(2); out[cur] = []
        elif m: cur = None
        elif cur: out[cur].append(line)
    return out


def exit_code(lines):
    return next((l for l in reversed(lines) if re.match(r"^exit \d+$", l)), None)


def facts_asan(lines):
    t = "\n".join(lines); f = {}
    f["otool"] = [l for l in lines if l.startswith("\t") or l == "asan:"]
    for k, rx in (("error", r"ERROR: AddressSanitizer: (\S+)"), ("access", r"\n(WRITE|READ) of size (\d+)"), ("region", r"is located (\d+ bytes \w+ \d+-byte region)"),
                  ("summary", r"SUMMARY: AddressSanitizer: (\S+) \((?:[^()]*/)?([^/():]+:arm64\+0x[0-9a-f]+)\) in (\w+)")):
        m = re.search(rx, t); f[k] = m.groups() if m else None
    f["frames"] = [(fn, mod, o) for fn, mod, o in re.findall(r"#\d+ 0x[0-9a-f]+ in (\w+)(?:\+0x[0-9a-f]+)? \((?:[^()]*/)?([^/():]+):arm64\+(0x[0-9a-f]+)\)", t) if mod != "dyld"]
    f["exit"] = exit_code(lines)
    return f


def facts_dyld(lines):
    t = "\n".join(lines); f = {}
    m = re.search(r"Library not loaded: (\S+)", t); f["library"] = m and m.group(1)
    m = re.search(r"Referenced from: <([0-9A-F-]+)>", t); f["uuid"] = m and m.group(1)
    m = re.search(r"Reason: tried: (.*)", t); f["tried"] = m and [os.path.basename(p) + ": " + r for p, r in re.findall(r"'([^']+)' \(([^)]+)\)", m.group(1))]
    f["exit"] = exit_code(lines)
    return f


def facts_plain(lines):
    """Program output and exit code; ls -l lines reduced to size and name; sanitiser pid prefixes dropped."""
    out = []
    for l in lines:
        m = re.match(r"^[-rwx]{10}\S*\s+\d+\s+\S+\s+\S+\s+(\d+)\s+.*?(\S+\.profraw)$", l)
        if m: out.append(f"size {m.group(1)} {os.path.basename(m.group(2))}"); continue
        if re.match(r"^==\d+==WARN", l): continue
        out.append(l)
    return out


def facts_load(lines):
    out = {}
    for l in lines:
        m = re.match(r"^LOAD (\w+): (.*)$", l)
        if m: out[m.group(1)] = m.group(2)
    return out


def compare(ours, mac):
    """[(section, status, detail)]; status EQ, DIFF, METAL-ELSEWHERE, MISSING."""
    a, b = sections(ours), sections(mac); res = []
    for s in ["signatures-as-committed", "asan", "ubsan", "coverage-c", "coverage-swift", "backdeploy", "asan-from-other-directory", "load-linux-built", "load-apple-built-control"]:
        if s not in a or s not in b: res.append((s, "MISSING", "only in " + ("ours" if s in a else "the Mac log" if s in b else "neither"))); continue
        if s == "signatures-as-committed":
            x, y = [l for l in a[s] if not l.startswith("CHECK ")], b[s]
            bad = [l for l in a[s] if l.startswith("CHECK ") and not l.endswith(" ok")]
            res.append((s, "EQ" if x == y and not bad else "DIFF", "; ".join(bad) or ("" if x == y else f"{x} != {y}")))
        elif s == "asan": x, y = facts_asan(a[s]), facts_asan(b[s]); res.append((s, "EQ" if x == y else "DIFF", "" if x == y else f"{x} != {y}"))
        elif s == "asan-from-other-directory": x, y = facts_dyld(a[s]), facts_dyld(b[s]); res.append((s, "EQ" if x == y else "DIFF", "" if x == y else f"{x} != {y}"))
        elif s.startswith("load-"):
            x, y = facts_load(a[s]), facts_load(b[s]); bad = [k for k in ("mom", "mlmodelc") if x.get(k) != y.get(k) or not (x.get(k) or "").startswith("ACCEPT")]
            res.append((s, "DIFF" if bad else "EQ", "; ".join(f"{k}: {x.get(k)} != {y.get(k)}" for k in bad)))
            res.append((s + "/metallib", "METAL-ELSEWHERE", f"ours: {x.get('metallib')}; Mac: {y.get('metallib')}"))
        else: x, y = facts_plain(a[s]), facts_plain(b[s]); res.append((s, "EQ" if x == y else "DIFF", "" if x == y else f"{x} != {y}"))
    return res


# ---- run ----
def run(out, llvm=None):
    if not os.environ.get("DXRUN") or not os.environ.get("DXROOT"): sys.exit("set DXRUN (the dxrun build) and DXROOT (the Darwin root)")
    runsh = os.path.join(HERE, "run.sh"); log = []; os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    w = tempfile.mkdtemp(prefix="vmrt679-"); bindir = os.path.join(w, "bin"); shutil.copytree(os.path.join(FX, "bin"), bindir)
    for f in os.listdir(bindir): os.chmod(os.path.join(bindir, f), 0o755)

    def dx(argv, cwd, env=None, limit=180, head=None):
        p = subprocess.run(["sh", runsh, str(limit), *argv], cwd=cwd, env=dict(os.environ, **(env or {})), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        lines = p.stdout.decode("utf-8", "replace").splitlines()
        lines = [l.replace(w, "$W").replace(REPO, "$REPO") for l in lines if not l.startswith("dxrun:")]  # dxrun's own trace lines dropped
        # A signal is reported the way the Mac job's shell did: 128 + the signal number (SIGABRT: 134).
        return (lines[:head] if head else lines), (128 - p.returncode if p.returncode < 0 else p.returncode)

    def sec(name, lines):
        log.append(f"=== BEGIN {name}"); log.extend(lines); log.append(f"=== END {name}")

    root = os.environ["DXROOT"]; sv = os.path.join(root, "System/Library/CoreServices/SystemVersion.plist")
    import plistlib; v = plistlib.load(open(sv, "rb")) if os.path.exists(sv) else {}
    sec("host", [f"dxrun {os.environ['DXRUN']} on Linux {os.uname().release} {os.uname().machine}", f"ProductName:\t\t{v.get('ProductName')}",
                 f"ProductVersion:\t\t{v.get('ProductVersion')}", f"BuildVersion:\t\t{v.get('ProductBuildVersion')}"])
    sig, checks = [], []
    for f in BINS:
        lines, bad = code_directory(os.path.join(bindir, f)); sig += lines; checks.append(f"CHECK {f} page hashes " + ("; ".join(bad) if bad else "ok"))
    sec("signatures-as-committed", sig + checks)
    lines, rc = dx(["./asan"], bindir, head=30); sec("asan", otool_L(os.path.join(bindir, "asan")) + lines + [f"exit {rc}"])
    lines, rc = dx(["./ubsan"], bindir, head=20); sec("ubsan", lines + [f"exit {rc}"])
    ls = lambda: [f"-rw-r--r--  1 dxrun  dxrun  {os.path.getsize(os.path.join(bindir, p))} - ./{p}" for p in sorted(os.listdir(bindir)) if p.endswith(".profraw")]
    lines, rc = dx(["./cov-c"], bindir, {"LLVM_PROFILE_FILE": "cov-c.profraw"}); sec("coverage-c", lines + [f"exit {rc}"] + ls())
    lines, rc = dx(["./cov-swift"], bindir, {"LLVM_PROFILE_FILE": "cov-swift.profraw"}); sec("coverage-swift", lines + [f"exit {rc}"] + ls())
    if llvm:
        rep = []
        for b in ("cov-c", "cov-swift"):
            pd = os.path.join(w, b + ".profdata")
            p = subprocess.run([os.path.join(llvm, "llvm-profdata"), "merge", "-o", pd, os.path.join(bindir, b + ".profraw")], capture_output=True, text=True)
            q = subprocess.run([os.path.join(llvm, "llvm-cov"), "report", os.path.join(bindir, b), "-instr-profile=" + pd], capture_output=True, text=True) if p.returncode == 0 else p
            rep += [f"--- {b}"] + [re.sub(r"^\S*/(src/)", r"\1", l) for l in (q.stdout + q.stderr).splitlines() if l.strip("-")]
        sec("coverage-report", rep)
    lines, rc = dx(["./backdeploy"], bindir); sec("backdeploy", build_version(os.path.join(bindir, "backdeploy")) + otool_L(os.path.join(bindir, "backdeploy")) + lines + [f"exit {rc}"])
    other = os.path.join(w, "elsewhere"); os.makedirs(other); shutil.copy2(os.path.join(bindir, "asan"), other)
    lines, rc = dx([os.path.join(other, "asan")], w, head=3); sec("asan-from-other-directory", lines + [f"exit {rc}"])
    loader = os.path.join(bindir, "loader")
    lines, rc = dx([loader, "files/shader-macosx.metallib", "files/Fixture.momd/Fixture 2.mom", "files/Tiny.mlmodelc"], FX); sec("load-linux-built", [l for l in lines if l.startswith("LOAD ")] + [f"exit {rc}"])
    o = os.path.relpath(ORACLE, FX)
    lines, rc = dx([loader, f"{o}/shader-macosx.metallib", f"{o}/Fixture.momd/Fixture 2.mom", f"{o}/Tiny.mlmodelc"], FX); sec("load-apple-built-control", [l for l in lines if l.startswith("LOAD ")] + [f"exit {rc}"])
    # Negative control: a C source as the model and the source directory as the compiled Core ML model must both be refused.
    lines, rc = dx([loader, "files/shader-macosx.metallib", "src/cov.c", "src"], FX); sec("load-negative-control", [l for l in lines if l.startswith("LOAD ")] + [f"exit {rc}"])
    shutil.rmtree(w)
    open(out, "w").write("\n".join(log).replace(os.environ["DXRUN"], "$DXRUN") + "\n")
    return report(open(out).read(), open(MAC_LOG).read())


def report(ours, mac):
    res = compare(ours, mac)
    for s, st, d in res: print(f"{st:15} {s}" + (f"  {d}" if d else ""))
    neg = facts_load(sections(ours).get("load-negative-control", []))
    for k in ("mom", "mlmodelc"):
        if k in neg: print(f"{'REFUSED' if neg[k].startswith('REJECT') else 'NOT-REFUSED':15} load-negative-control/{k}  {neg[k][:160]}")
    bad = [r for r in res if r[1] in ("DIFF", "MISSING")] + [k for k in ("mom", "mlmodelc") if k in neg and not neg[k].startswith("REJECT")]
    print(f"{len(res) - sum(1 for r in res if r[1] in ('DIFF', 'MISSING'))} of {len(res)} sections EQ or METAL-ELSEWHERE; {len(bad)} failing")
    return 1 if bad else 0


# ---- self-test ----
def selftest():
    ok = 0
    def check(c, what):
        nonlocal ok
        if not c: sys.exit(f"FAIL {what}")
        ok += 1
    mac = open(MAC_LOG).read(); s = sections(mac)
    check(set(s) >= {"host", "asan", "ubsan", "coverage-c", "coverage-swift", "backdeploy", "asan-from-other-directory", "load-linux-built", "load-apple-built-control"}, "Mac log sections")
    check(compare(mac, mac) and all(st in ("EQ", "METAL-ELSEWHERE") for _, st, _ in compare(mac, mac)), "the Mac log equals itself")
    fa = facts_asan(s["asan"])
    check(fa["error"] == ("heap-buffer-overflow",) and fa["access"] == ("WRITE", "1") and fa["exit"] == "exit 134", "asan facts")
    check(fa["frames"] == [("main", "asan", "0x100000938"), ("malloc", "libclang_rt.asan_osx_dynamic.dylib", "0x3e568"), ("main", "asan", "0x1000008d4")], "asan frames")
    # The dladdr form (no offset, full path) reads the same as the atos form.
    alt = [l.replace("in main+0x90 (asan:", "in main (/x/y/asan:").replace("in malloc+0x6c (", "in malloc (/x/") for l in s["asan"]]
    check(facts_asan(alt)["frames"] == fa["frames"], "frame forms")
    bad = [l.replace("WRITE of size 1", "READ of size 1") for l in s["asan"]]
    check(facts_asan(bad) != fa, "negative: another access")
    bad = [l.replace("exit 134", "exit 0") for l in s["asan"]]
    check(facts_asan(bad) != fa, "negative: no abort")
    d = facts_dyld(s["asan-from-other-directory"])
    check(d["library"] == "@rpath/libclang_rt.asan_osx_dynamic.dylib" and d["uuid"] == "4C4C4404-5555-3144-A1AF-54EF9E0422D8" and d["exit"] == "exit 134", "dyld facts")
    check(facts_plain(s["coverage-swift"]) == ["1 24", "exit 0", "size 224 cov-c.profraw", "size 616 cov-swift.profraw"], "coverage facts")
    check(facts_plain(["==1==WARN: x", "few", "exit 0"]) == ["few", "exit 0"], "pid warnings dropped")
    # A refused mom fails the load section; a refused metallib is only reported.
    swap = mac.replace('LOAD mom: ACCEPT entities=["Author", "Book"]\nLOAD mlmodelc', 'LOAD mom: REJECT x\nLOAD mlmodelc', 1)
    check(dict((s_, st) for s_, st, _ in compare(swap, mac))["load-linux-built"] == "DIFF", "negative: refused mom")
    nometal = mac.replace("LOAD metallib: ACCEPT device=Apple Paravirtual device", "LOAD metallib: REJECT no device")
    check(all(st in ("EQ", "METAL-ELSEWHERE") for _, st, _ in compare(nometal, mac)), "metallib refusal is not a failure")
    # Recomputed load commands and signatures equal what otool and codesign printed on the Mac for the committed binaries.
    b = os.path.join(FX, "bin")
    check(otool_L(os.path.join(b, "asan")) == [l for l in s["asan"] if l.startswith("\t") or l == "asan:"], "otool -L asan")
    bd = s["backdeploy"]
    check(build_version(os.path.join(b, "backdeploy")) == bd[:5] and otool_L(os.path.join(b, "backdeploy")) == bd[5:5 + len(otool_L(os.path.join(b, "backdeploy")))], "backdeploy load commands")
    sig = []
    for f in BINS:
        lines, probs = code_directory(os.path.join(b, f)); sig += lines; check(not probs, f"page hashes {f}: {probs}")
    check(sig == s["signatures-as-committed"], "codesign -dv lines")
    raw = bytearray(open(os.path.join(b, "ubsan"), "rb").read()); raw[0x4000] ^= 1
    t = tempfile.NamedTemporaryFile(delete=False); t.write(raw); t.close()
    check(code_directory(t.name)[1] == ["page 4 hash differs"], "negative: a changed byte breaks a page hash"); os.unlink(t.name)
    if os.path.exists(os.path.join(REPO, "docs/research/artifacts/inix-679/dxrun.log")):
        ours = open(os.path.join(REPO, "docs/research/artifacts/inix-679/dxrun.log")).read()
        check(report(ours, mac) == 0, "the committed dxrun log equals the Mac log")
    print(f"vmrt679 selftest: {ok} checks ok")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["run"] and len(a) in (2, 4): sys.exit(run(a[1], a[3] if len(a) == 4 and a[2] == "--llvm" else None))
    elif a[:1] == ["compare"] and len(a) == 3: sys.exit(report(open(a[1]).read(), open(a[2]).read()))
    elif a[:1] == ["sig"] and len(a) > 1:
        rc = 0
        for f in a[1:]:
            lines, bad = code_directory(f); print("\n".join(lines)); rc |= bool(bad); print(f"{f}: page hashes " + ("; ".join(bad) if bad else "ok"))
        sys.exit(rc)
    elif a == ["selftest"]: selftest()
    else: sys.exit(__doc__)
