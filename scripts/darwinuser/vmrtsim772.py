#!/usr/bin/env python3
"""10.INIX-772: the checks of the runtime-sim.yml cell `vm-runtime-sim-run` (scripts/vm-runtime-sim/run.py, 4.INIX-245) under dxrun on Linux,
compared with the Mac's record of that cell.

  python3 -I scripts/darwinuser/vmrtsim772.py run OUT.json PLATFORM... [--llvm DIR]   # PLATFORM: ios tvos watchos xros. Runs the Linux-built
                                                      # sanitizer, coverage and back-deployment binaries of each platform's arm64 variant under dxrun
                                                      # through scripts/darwinuser/simrun.sh (the way `simctl spawn` starts them), then compares
  python3 -I scripts/darwinuser/vmrtsim772.py compare OURS.json [MAC.json]             # compare a record with the Mac record
  python3 -I scripts/darwinuser/vmrtsim772.py static                                   # offline: the load commands and symbols of every committed
                                                      # fixture binary against the Mac record
  python3 -I scripts/darwinuser/vmrtsim772.py selftest                                 # offline checks of the rules, with negative cases

Environment of `run`: DXRUN, DXROOT (as for scripts/darwinuser/run.sh), and INIX_WORK (a writable host path outside /tmp and /var/tmp); VMRTSIM_ROOTS="ios=RuntimeRoot,tvos=RuntimeRoot,..." names each platform's
simulator RuntimeRoot (a `.simruntime/Contents/Resources/RuntimeRoot` path), and SIMROOT is the iOS one when that is left out; VMRTSIM_HOME is a
folder for the devices' data directories (default: a new folder under INIX_WORK). VMRTSIM_PLATFORM selects one of the listed platforms for a split CI run.
`--llvm DIR` is a bin directory with llvm-profdata and llvm-cov (Swift
6.4.1's) for the coverage totals.

The Mac record is docs/research/artifacts/inix-245/run-39728130146.json, the output of run.py on the Mac (macOS 26.0, Xcode 26.0, 26.0 simulator
runtimes): for each variant the Linux-built binary and the Xcode 26 build of the same sources, run with `xcrun simctl spawn`. Here the runtime is
the 27.0 one of the public Cirrus Xcode 27 image, so only what the runtime version cannot change is compared:
  asan      error class, access, region, summary function, exit code, and the frames outside dyld (function, module, offset)
  ubsan     report location, message, whether the program goes on, exit code
  cov-c, cov-swift   exit code, program output, raw profile header (magic, version, size), the totals and file list of `llvm-cov export`
  backdeploy   exit code and output, the load commands (libraries, compatibility symbols, LC_BUILD_VERSION): these are in the binary, so the same
               bytes give the same lines on both sides; they are also compared in the offline `static` check
A section the Mac record has for the Linux-built binary is compared with it; a section it lacks (visionOS has no Linux-built sanitizer result in the
record) is compared with the Mac's Xcode-built binary. Each result is also set beside the Xcode build's, as run.py did.
There is no macos-x86_64 and no iossim-x86_64 variant: iNIX builds arm64 only (10.INIX-919, 10.INIX-942).
Also not covered: what the Mac's run.py did with Xcode itself (the Xcode build is the Mac's own record).
Exit 0 when nothing differs."""
import importlib.util, json, os, re, shutil, struct, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import vmrt679 as V  # Mach-O readers

_spec = importlib.util.spec_from_file_location("vm_runtime_sim_run", os.path.join(REPO, "scripts/vm-runtime-sim/run.py"))
R = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(R)  # the Mac harness's own normalisers

FX = os.path.join(REPO, "examples/vm-runtime-sim-fixtures")
MAC_JSON = os.path.join(REPO, "docs/research/artifacts/inix-245/run-39728130146.json")
# platform: (variant, Mac runtime name in the record, SIM_VERSION, SIM_BUILD, SIM_PRODUCT_CLASS, SIM_DEVICE_NAME, SIM_MODEL)
PLATFORMS = {
    "ios": ("iossim-arm64", "iOS 26.0", "27.0", "24A434", "D94", "iPhone 17 Pro", "iPhone18,1"),
    "tvos": ("tvossim-arm64", "tvOS 26.0", "27.0", "24J360", "", "Apple TV 4K (3rd generation)", "AppleTV14,1"),
    "watchos": ("watchossim-arm64", "watchOS 26.0", "27.0", "24R362", "", "Apple Watch Series 11 (46mm)", "Watch7,18"),
    "xros": ("xrossim-arm64", "visionOS 26.0", "27.0", "24M362", "", "Apple Vision Pro", "RealityDevice14,1"),
}
# platform: (target triple, SDK env var, platform dir, compiler-rt suffix, swift resource platform, ld platform, minos)
BUILD_SPECS = {
    "ios": ("arm64-apple-ios14.0-simulator", "INIX_SDK_IPHONESIMULATOR", "iPhoneSimulator", "iossim", "iphonesimulator", "ios-simulator", "14.0"),
    "tvos": ("arm64-apple-tvos13.0-simulator", "INIX_SDK_APPLETVSIMULATOR", "AppleTVSimulator", "tvossim", "appletvsimulator", "tvos-simulator", "14.0"),
    "watchos": ("arm64-apple-watchos7.0-simulator", "INIX_SDK_WATCHSIMULATOR", "WatchSimulator", "watchossim", "watchsimulator", "watchos-simulator", "7.0"),
    "xros": ("arm64-apple-xros1.0-simulator", "INIX_SDK_XRSIMULATOR", "XRSimulator", "xrossim", "xrsimulator", "xros-simulator", "1.0"),
}
SKIP_SWIFT_RES = frozenset(("CoreFoundation", "Block", "dispatch", "os", "_FoundationCShims", "_foundation_unicode"))
NOT_RUN = {}   # variant -> why dxrun does not run it; empty since 10.INIX-942 (no x86_64 variant)
SANITISERS = ("asan", "ubsan"); COVERAGE = ("cov-c", "cov-swift")


# ---- facts from the committed binaries (load commands and symbols) ----
def static_facts(path):
    """The libraries (sorted), the Swift compatibility force-load symbols and the first three LC_BUILD_VERSION lines of a fixture binary:
    what run.py read with otool -L, nm and otool -l."""
    raw = open(path, "rb").read()
    m = V.arm64_slice(raw)[1]; libs = []; bv = []
    for cmd, lc in V.load_commands(m):
        if cmd in (V.LC_LOAD_DYLIB, V.LC_LOAD_WEAK_DYLIB):
            off = struct.unpack_from("<I", lc, 8)[0]; libs.append(lc[off:].split(b"\0", 1)[0].decode())
        elif cmd == V.LC_BUILD_VERSION:
            plat, minos, sdk = struct.unpack_from("<III", lc, 8)
            bv = [f" platform {plat}", f"    minos {V.version(minos, True)}", f"      sdk {V.version(sdk, True)}"]
    return {"libs": sorted(libs), "compat_symbols": R.compat_symbols(m.decode("latin1")), "build_version": bv}


def asan_frames(lines):
    """(function, module, offset) of each non-dyld frame in an ASan report, from the Mac's form `in main+0x90 (asan:arm64+0x100000930)` and
    dxrun's `in main (/path/asan:arm64+0x100000930)`."""
    out = []
    for l in lines:
        if "allocated by" in l or "freed by" in l: break  # the report's own frames only
        m = re.search(r"#\d+ 0x[0-9a-f]+ in (\w+)(?:\+0x[0-9a-f]+)? \((?:[^()]*/)?([^/():]+):arm64\+(0x[0-9a-f]+)\)", l)
        if m and not m[2].startswith("dyld"): out.append(m.groups())
    return out


def coverage_facts(binary, raw, llvm, cwd):
    """Raw profile header and `llvm-cov export` totals and files, as R.coverage but with the tools of DIR (Swift 6.4.1's)."""
    r = {"profraw": R.profraw_header(raw)}
    if not r["profraw"]: return r
    prof = raw + ".profdata"
    p = subprocess.run([os.path.join(llvm, "llvm-profdata"), "merge", "-o", prof, raw], capture_output=True, text=True)
    r["merge"] = "ok" if p.returncode == 0 else (p.stdout + p.stderr).strip()[:300]
    if p.returncode == 0:
        q = subprocess.run([os.path.join(llvm, "llvm-cov"), "export", "-summary-only", binary, f"-instr-profile={prof}"], capture_output=True, text=True, cwd=cwd)
        try: r["totals"], r["files"] = R.cov_totals(q.stdout), R.cov_files(q.stdout)
        except (ValueError, KeyError, IndexError): r["totals"] = "llvm-cov export failed: " + (q.stdout + q.stderr).strip()[:300]
    return r


# ---- comparison ----
def mac_record(mac, variant, runtime):
    return mac["runs"][variant][runtime]


def norm_cov(c):
    """What of a coverage record is compared: the header, the merge result, the totals (as lists) and the files."""
    if not isinstance(c, dict): return c
    t = c.get("totals")
    return {"profraw": c.get("profraw"), "merge": c.get("merge"), "totals": [list(t[k]) for k in ("functions", "lines", "regions")] if isinstance(t, dict) else t, "files": c.get("files")}


def results_of(rec):
    """A record's per-section values in the comparable form: {section: value}."""
    out = {}
    for n in SANITISERS:
        r = rec.get(n)
        if not isinstance(r, dict) or "sig" not in r: continue
        out[n] = dict(r["sig"], **({"frames": [list(f) for f in asan_frames(r.get("head", []))]} if n == "asan" else {}))
    for n in COVERAGE:
        r = rec.get(n)
        if isinstance(r, dict) and "exit" in r: out[n] = {"exit": r["exit"], "stdout": r["stdout"], "coverage": norm_cov(r.get("coverage"))}
    b = rec.get("backdeploy")
    if isinstance(b, dict) and "exit" in b: out["backdeploy"] = {"exit": b["exit"], "stdout": re.sub(r"dyld\[\d+\]", "dyld[N]", b["stdout"]), "libs": b["libs"], "compat_symbols": b["compat_symbols"], "build_version": b["build_version"]}
    return out


def mac_results(mac, variant, runtime):
    """The Mac's sections for a variant: from the Linux-built binary, and from the Xcode build for what the Linux-built one lacks."""
    m = mac_record(mac, variant, runtime)
    lin = results_of(m["linux"])
    xc = results_of(m["xcode"])
    # the Mac's asan head holds six lines, enough for the frames outside dyld; keep them as the Mac printed
    return lin, xc


def layout_free(v):
    """A section value without what depends on the build that made the binary: the offset of each ASan frame (the Mac's Xcode and Linux-built
    binaries of one fixture differ there, tvOS 0x930 and 0x9c8) and the directory of each coverage file (the Mac's Xcode build holds an absolute path)."""
    v = dict(v)
    if "frames" in v: v["frames"] = [list(f[:2]) for f in v["frames"]]
    c = v.get("coverage")
    if isinstance(c, dict) and isinstance(c.get("files"), list): v["coverage"] = dict(c, files=[os.path.basename(f) for f in c["files"]])
    return v


def compare_variant(variant, runtime, ours, mac):
    """[(variant, section, status, detail)]: EQ when our result equals the Mac's for the Linux-built binary (or, where the Mac has none for it, for the
    Xcode build); a difference of the Mac's own two builds is shown as a note, not a verdict."""
    lin, xc = mac_results(mac, variant, runtime); mine = results_of(ours); rows = []
    for n in ("asan", "ubsan", "cov-c", "cov-swift", "backdeploy"):
        if n not in mine: rows.append((variant, n, "MISSING", "our run has no result for it")); continue
        want, ref = (lin[n], "Mac, Linux-built") if n in lin else (xc.get(n), "Mac, Xcode build")
        if want is None: rows.append((variant, n, "MISSING", "the Mac record has no result for it")); continue
        a, b = mine[n], want
        if ref == "Mac, Xcode build" or (ours.get("built_from_source") and n == "asan"):
            a, b = layout_free(a), layout_free(b)  # our binary is Linux-built against a different reference or built on the fly: compare what layout does not decide
        if a == b:
            note = "" if n not in xc or xc[n] == lin.get(n) else " (the Mac's Xcode build differs from its Linux-built one here too)"
            rows.append((variant, n, "EQ", f"as {ref}{note}"))
        else:
            diff = [k for k in sorted(set(a) | set(b)) if a.get(k) != b.get(k)]
            rows.append((variant, n, "DIFF", f"vs {ref}: " + "; ".join(f"{k}: ours {json.dumps(a.get(k))[:160]} / Mac {json.dumps(b.get(k))[:160]}" for k in diff)))
    return rows


def compare(rec, mac):
    rows = []
    runs = rec.get("runs", {})
    for v in runs:  # a variant this harness does not know is an error, not a skipped result
        if v not in {p[0] for p in PLATFORMS.values()}: rows.append((v, "all", "DIFF", "unknown variant in the record"))
    for plat, (variant, runtime, *_rest) in PLATFORMS.items():
        r = runs.get(variant)
        if r is None: rows.append((variant, "all", "GAP", "no result in this record: not run")); continue
        rows += compare_variant(variant, runtime, r, mac)
    for variant, why in NOT_RUN.items(): rows.append((variant, "all", "GAP", why))
    if not any(st == "EQ" for _, _, st, _ in rows): rows.append(("-", "all", "DIFF", "nothing was compared"))
    return rows


def report(rec, mac):
    rows = compare(rec, mac)
    for v, s, st, d in rows: print(f"{st:8} {v:18} {s:11} {d}")
    for variant, sections in rec.get("runs", {}).items():
        for section, value in sections.items():
            if isinstance(value, dict) and value.get("diagnostic"):
                print(f"DIAGNOSTIC {variant} {section}: {json.dumps(value['diagnostic'])}")
    bad = [r for r in rows if r[2] in ("DIFF", "MISSING")]
    print("note: ASan under dxrun also prints 'WARN: Invalid dyld module map detected' (no dyld image info for the shared cache); the Mac does not. It is not compared.")
    gaps = [r for r in rows if r[2] == "GAP"]
    n = len(rows) - len(gaps)
    print(f"{sum(1 for r in rows if r[2] == 'EQ')} of {n} compared sections EQ; {len(bad)} failing; {len(gaps)} GAP ({', '.join(g[0] for g in gaps)})")
    return 1 if bad else 0


# ---- run ----
def roots_from_env():
    roots = {}
    for kv in filter(None, os.environ.get("VMRTSIM_ROOTS", "").split(",")):
        k, _, v = kv.partition("="); roots[k] = v
    if "ios" not in roots and os.environ.get("SIMROOT"): roots["ios"] = os.environ["SIMROOT"]
    return roots


def diagnostic_tail(raw, paths=()):
    """Keep a bounded, plain-text child diagnostic for an unexpected exit."""
    raw = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", raw)
    for path, label in paths:
        if path: raw = raw.replace(path, label)
    raw = "".join(c for c in raw if c in "\n\t" or ord(c) >= 32 and ord(c) != 127)
    return raw[-1000:].strip()


def safe_work_path(path, name):
    if not path: raise ValueError(f"set {name} to a writable host path outside /tmp and /var/tmp")
    path = os.path.realpath(path)
    if any(os.path.commonpath((path, p)) == p for p in ("/tmp", "/var/tmp")):
        raise ValueError(f"{name} must be outside /tmp and /var/tmp because dxrun maps those Darwin paths")
    return path


# ---- on-the-fly fixture build (when examples/vm-runtime-sim-fixtures/bin/<variant> is absent) ----
def _sdks_root_from_env(env):
    for var, pdir in (("INIX_SDK_IPHONESIMULATOR", "iPhoneSimulator"), ("INIX_SDK_MACOSX", "MacOSX"), ("INIX_SDK_IPHONEOS", "iPhoneOS")):
        val = env.get(var, "")
        if not val: continue
        suffix = f"/{pdir}.platform/Developer/SDKs/{pdir}.sdk"
        if val.endswith(suffix):
            return val[:-len(suffix)]
        # Also handle versioned SDK paths like .../iPhoneSimulator27.0.sdk
        marker = f"/{pdir}.platform/Developer/SDKs/"
        if marker in val:
            return val.split(marker, 1)[0]
    home = env.get("INIX_HOME", "")
    if home:
        cand = os.path.join(home, "xcode-inputs/downloads/xcode-27-cirrus/sdks")
        if os.path.isdir(cand): return cand
    return None


def resolve_sdk(plat, env=None):
    """Locate the simulator SDK directory for plat (ios, tvos, watchos, xros)."""
    env = os.environ if env is None else env
    _triple, sdk_env, pdir, _rs, _sp, _ldp, _minos = BUILD_SPECS[plat]
    explicit = env.get(sdk_env, "")
    if explicit and os.path.isdir(explicit):
        return explicit
    sdks_root = _sdks_root_from_env(env)
    checked = [explicit] if explicit else []
    if sdks_root:
        for name in (f"{pdir}.sdk", f"{pdir}27.0.sdk"):
            cand = os.path.join(sdks_root, f"{pdir}.platform", "Developer", "SDKs", name)
            checked.append(cand)
            if os.path.isdir(cand):
                return cand
    raise RuntimeError(f"simulator SDK for {plat} not found (set {sdk_env}; checked: {', '.join(checked) or 'none'})")


def _find_clang_rt_darwin(env, sdks_root):
    explicit = env.get("INIX_CLANG_RT_DARWIN", "")
    if explicit and os.path.isdir(explicit):
        return explicit
    roots = []
    if sdks_root:
        roots.append(os.path.join(os.path.dirname(sdks_root), "toolchain/usr/lib/clang"))
    sdk_bundle = env.get("INIX_SWIFT_SDKS_PATH", "")
    if sdk_bundle:
        roots.append(os.path.join(sdk_bundle, "darwin.artifactbundle/Developer/Toolchains/XcodeDefault.xctoolchain/usr/lib/clang"))
    for r in roots:
        if not os.path.isdir(r): continue
        for ver in sorted(os.listdir(r), reverse=True):
            cand = os.path.join(r, ver, "lib", "darwin")
            if os.path.isdir(cand):
                return cand
    return None


def _find_xcode_swift_lib(env, rt_darwin, sdks_root):
    cands = []
    if rt_darwin:
        # .../usr/lib/clang/<ver>/lib/darwin -> .../usr/lib/swift
        cands.append(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(rt_darwin)))), "swift"))
    if sdks_root:
        cands.append(os.path.join(os.path.dirname(sdks_root), "toolchain/usr/lib/swift"))
    sdk_bundle = env.get("INIX_SWIFT_SDKS_PATH", "")
    if sdk_bundle:
        cands.append(os.path.join(sdk_bundle, "darwin.artifactbundle/Developer/Toolchains/XcodeDefault.xctoolchain/usr/lib/swift"))
    for c in cands:
        if os.path.isdir(c):
            return c
    return None


def _realdir(path):
    """Turn a symlinked directory into a real directory of symlinks so overlays never write into the toolchain."""
    if os.path.islink(path):
        target = os.path.realpath(path)
        os.unlink(path)
        os.makedirs(path)
        for e in sorted(os.listdir(target)):
            os.symlink(os.path.join(target, e), os.path.join(path, e))
    else:
        os.makedirs(path, exist_ok=True)


def _overlay_entries(dst_dir, src_dir, drop_prefixes=(), only_filter=None):
    _realdir(dst_dir)
    for e in sorted(os.listdir(dst_dir)):
        if drop_prefixes and e.startswith(drop_prefixes):
            os.unlink(os.path.join(dst_dir, e))
    for e in sorted(os.listdir(src_dir)):
        if only_filter is not None and not only_filter(e):
            continue
        d = os.path.join(dst_dir, e)
        if os.path.lexists(d): os.unlink(d)
        os.symlink(os.path.abspath(os.path.join(src_dir, e)), d)


def prepare_resource_dir(res_dir, sw_usr, rt_darwin, xcode_swift_lib):
    """Build a writable Swift resource dir in work/ with Xcode's Darwin compiler-rt and compatibility libraries overlaid."""
    rt_overlay = os.path.join(res_dir, "clang", "lib", "darwin")
    if os.path.isdir(res_dir) and os.path.isdir(rt_overlay):
        return res_dir, rt_overlay
    os.makedirs(res_dir, exist_ok=True)
    sw_lib = os.path.join(sw_usr, "lib", "swift")
    for e in sorted(os.listdir(sw_lib)):
        if e in SKIP_SWIFT_RES: continue
        dst = os.path.join(res_dir, e)
        if not os.path.lexists(dst):
            os.symlink(os.path.join(sw_lib, e), dst)
    modmap = os.path.join(sw_lib, "shims", "module.modulemap")
    if os.path.isfile(modmap):
        with open(modmap) as fh:
            text = fh.read().replace('header "', 'header "shims/')
        with open(os.path.join(res_dir, "module.modulemap"), "w") as fh:
            fh.write(text)
    if xcode_swift_lib and os.path.isdir(xcode_swift_lib):
        for _triple, _se, _pd, _rs, swift_plat, _ldp, _minos in BUILD_SPECS.values():
            src_plat = os.path.join(xcode_swift_lib, swift_plat)
            if os.path.isdir(src_plat):
                _overlay_entries(
                    os.path.join(res_dir, swift_plat),
                    src_plat,
                    ("libswiftCompatibility",),
                    only_filter=lambda e: e.startswith("libswiftCompatibility") and e.endswith(".a"),
                )
    clang_dir = os.path.join(res_dir, "clang")
    _realdir(clang_dir)
    _realdir(os.path.join(clang_dir, "lib"))
    _overlay_entries(rt_overlay, rt_darwin, ("libclang_rt.",))
    return res_dir, rt_overlay


def build_fixtures(plat, bindir, work, env=None, llvm_dir=None, runner=subprocess.run):
    """Compile the 5 simulator runtime fixtures (backdeploy, asan, ubsan, cov-c, cov-swift) and stage sanitizer dylibs into bindir."""
    env = os.environ if env is None else env
    triple, _sdk_env, _pdir, rt_suffix, _swift_plat, ld_plat, minos = BUILD_SPECS[plat]
    sdk = resolve_sdk(plat, env)
    sdks_root = _sdks_root_from_env(env)
    swift_bin = env.get("INIX_SWIFT_BIN") or (llvm_dir if llvm_dir and os.path.isfile(os.path.join(llvm_dir, "swiftc")) else "")
    if not swift_bin:
        raise RuntimeError("set INIX_SWIFT_BIN to build vmrtsim fixtures from source")
    sw_usr = os.path.dirname(os.path.abspath(swift_bin))
    swiftc = os.path.join(swift_bin, "swiftc")
    # Prefer Swift 6.4.1's clang (matching examples/vm-runtime-sim-fixtures/build.sh for profraw v10 and ASan offsets); fall back to INIX_CLANG.
    sw_clang = os.path.join(swift_bin, "clang")
    clang = sw_clang if os.path.isfile(sw_clang) else env.get("INIX_CLANG", "")
    if not clang:
        raise RuntimeError("neither $INIX_SWIFT_BIN/clang nor INIX_CLANG is available to build vmrtsim fixtures")
    llvm_bin = env.get("INIX_LLVM_BIN") or (os.path.dirname(env["INIX_CLANG"]) if env.get("INIX_CLANG") else "")
    ld64 = env.get("INIX_LD64_LLD") or (os.path.join(llvm_bin, "ld64.lld") if llvm_bin else "")
    if not ld64:
        raise RuntimeError("set INIX_LD64_LLD or INIX_LLVM_BIN to build vmrtsim fixtures from source")
    rt_darwin = _find_clang_rt_darwin(env, sdks_root)
    if not rt_darwin:
        raise RuntimeError("Darwin compiler-rt directory not found (set INIX_CLANG_RT_DARWIN)")
    xcode_swift_lib = _find_xcode_swift_lib(env, rt_darwin, sdks_root)
    res_dir, rt_overlay = prepare_resource_dir(os.path.join(work, "res"), sw_usr, rt_darwin, xcode_swift_lib)
    os.makedirs(bindir, exist_ok=True)

    clang_res = os.path.join(res_dir, "clang")
    src_rel = "../vm-runtime-fixtures/src"
    cc = [clang, f"--target={triple}", "-isysroot", sdk, "-mlinker-version=1000", f"--ld-path={ld64}", "-resource-dir", clang_res]
    sc = [swiftc, "-target", triple, "-sdk", sdk, "-resource-dir", res_dir,
          "-Xcc", "-isystem", "-Xcc", os.path.join(sw_usr, "lib/swift/clang/include"),
          "-module-cache-path", os.path.join(work, "mc245"), "-language-mode", "6",
          f"-use-ld={ld64}", "-Xclang-linker", "-mlinker-version=1000",
          "-Xclang-linker", "-isysroot", "-Xclang-linker", sdk,
          "-Xclang-linker", "-resource-dir", "-Xclang-linker", clang_res,
          "-Xclang-linker", f"-Wl,-platform_version,{ld_plat},{minos},27.0"]

    def run_build(label, argv):
        p = runner(argv, cwd=FX, env=dict(env), capture_output=True, text=True)
        if p.returncode != 0:
            detail = (p.stdout + p.stderr).strip()[-1000:]
            raise RuntimeError(f"vmrtsim772 build {plat}/{label} failed (rc {p.returncode}): {detail}")

    run_build("backdeploy", sc + [f"{src_rel}/backdeploy.swift", "-o", os.path.join(bindir, "backdeploy")])
    fds = ["-mllvm", "-asan-force-dynamic-shadow"] if plat == "xros" else []
    # Apple's Xcode libclang_rt.asan_*_dynamic.dylib exports ___asan_version_mismatch_check_apple_clang_*
    # and omits ___asan_version_mismatch_check_v8, which open-source clang emits. Provide a tiny C shim
    # object linked after asan.o so _main stays first and ld64.lld resolves the sentinel cleanly.
    asan_obj = os.path.join(work, f"asan-{plat}.o")
    shim_c = os.path.join(work, "asan_version_shim.c")
    shim_obj = os.path.join(work, f"asan-shim-{plat}.o")
    with open(shim_c, "w", encoding="utf-8") as fh:
        fh.write("void __asan_version_mismatch_check_v8(void) {}\n")
    run_build("asan-obj", cc + ["-fsanitize=address", *fds, "-c", f"{src_rel}/asan.c", "-o", asan_obj])
    run_build("asan-shim", cc + ["-c", shim_c, "-o", shim_obj])
    run_build("asan", cc + ["-fsanitize=address", *fds, asan_obj, shim_obj, "-o", os.path.join(bindir, "asan")])
    run_build("ubsan", cc + ["-fsanitize=undefined", f"{src_rel}/ubsan.c", "-o", os.path.join(bindir, "ubsan")])
    run_build("cov-c", cc + ["-fprofile-instr-generate", "-fcoverage-mapping", "-fcoverage-compilation-dir=.", f"{src_rel}/cov.c", "-o", os.path.join(bindir, "cov-c")])
    run_build("cov-swift", sc + ["-profile-generate", "-profile-coverage-mapping", "-file-prefix-map", f"{FX}=.", f"{src_rel}/backdeploy.swift", "-o", os.path.join(bindir, "cov-swift")])

    for san in ("asan", "ubsan"):
        dname = f"libclang_rt.{san}_{rt_suffix}_dynamic.dylib"
        src_dylib = os.path.join(rt_overlay, dname)
        if not os.path.exists(src_dylib):
            raise RuntimeError(f"missing sanitizer runtime dylib: {src_dylib}")
        dst_dylib = os.path.join(bindir, dname)
        shutil.copyfile(src_dylib, dst_dylib)
        os.chmod(dst_dylib, 0o755)

    intool = next(
        (p for p in (
            os.path.join(llvm_bin, "llvm-install-name-tool") if llvm_bin else "",
            os.path.join(os.path.dirname(ld64), "llvm-install-name-tool") if ld64 else "",
            os.path.join(swift_bin, "llvm-install-name-tool") if swift_bin else "",
        ) if p and os.path.isfile(p)),
        "",
    )
    if not intool:
        raise RuntimeError("llvm-install-name-tool not found (needed to strip build-time compiler-rt rpath)")
    for b in ("asan", "ubsan"):
        # Drop the build-time compiler-rt rpath so dyld_sim loads the dylib staged beside the binary (@executable_path).
        run_build(f"{b}-delete-rpath", [intool, "-delete_rpath", rt_overlay, os.path.join(bindir, b)])


def run(out, plats, llvm):
    for k in ("DXRUN", "DXROOT"):
        if not os.environ.get(k): sys.exit(f"set {k} (the dxrun build and the Darwin root, as for scripts/darwinuser/run.sh)")
    try:
        parent = safe_work_path(os.environ.get("INIX_WORK"), "INIX_WORK")
        home = safe_work_path(os.environ["VMRTSIM_HOME"], "VMRTSIM_HOME") if os.environ.get("VMRTSIM_HOME") else None
    except ValueError as e: sys.exit(str(e))
    roots = roots_from_env(); simrun = os.path.join(HERE, "simrun.sh")
    miss = [p for p in plats if p not in roots]
    if miss: sys.exit("no RuntimeRoot for: " + ", ".join(miss) + " (VMRTSIM_ROOTS=ios=PATH,tvos=PATH,...)")
    os.makedirs(parent, exist_ok=True)
    work = tempfile.mkdtemp(prefix="vmrtsim772-", dir=parent)
    home = home or os.path.join(work, "devices")
    rec = {"host": {"dxrun": os.path.basename(os.environ["DXRUN"]), "linux": os.uname().release, "arch": os.uname().machine}, "runs": {}}
    static_rc = 0
    try:
        os.makedirs(home, exist_ok=True)
        for plat in plats:
            variant, _rt, ver, build, pclass, dname, model = PLATFORMS[plat]
            bindir = os.path.join(work, "bin", variant)
            prebuilt = os.path.join(FX, "bin", variant)
            built_from_source = False
            if os.path.isdir(prebuilt) and os.path.isfile(os.path.join(prebuilt, "backdeploy")):
                shutil.copytree(prebuilt, bindir)
            else:
                build_fixtures(plat, bindir, work, llvm_dir=llvm)
                built_from_source = True
            for f in os.listdir(bindir): os.chmod(os.path.join(bindir, f), 0o755)

            def spawn(name, extra=None, limit=300):
                env = dict(os.environ, SIMROOT=roots[plat], SIMHOME=os.path.join(home, plat), SIM_VERSION=ver, SIM_BUILD=build, SIM_PRODUCT_CLASS=pclass,
                           SIM_DEVICE_NAME=dname, SIM_MODEL=model, SIM_EXTRA_ENV=" ".join(f"{k}={v}" for k, v in (extra or {}).items()))
                env.pop("DXRUN_SESSION", None)
                p = subprocess.run(["sh", simrun, str(limit), os.path.join(bindir, name)], cwd=bindir, env=env, capture_output=True, text=True, errors="replace")
                raw = p.stdout + p.stderr
                text = "".join(l + "\n" for l in raw.splitlines() if not l.startswith(("dxrun:", "qemu:", "timeout:")))
                text = text.replace(bindir, "$BIN")
                diagnostic = diagnostic_tail(raw, ((bindir, "$BIN"), (work, "$WORK")))
                rc = p.returncode
                return (128 - rc if rc < 0 else rc), text, diagnostic

            r = rec["runs"][variant] = {"runtime": f"{plat} {ver} ({build})"}
            if built_from_source:
                r["built_from_source"] = True
            linux, xcode = mac_results(json.load(open(MAC_JSON)), variant, _rt)
            for n, sig in (("asan", R.asan_sig), ("ubsan", R.ubsan_sig)):
                if not os.path.exists(os.path.join(bindir, n)): r[n] = {"missing": "no such binary"}; continue
                rc, text, diagnostic = spawn(n); r[n] = {"sig": sig(text, rc), "head": text.strip().splitlines()[:40]}
                want = linux.get(n) or xcode.get(n)
                if want and rc != want["exit"] and diagnostic: r[n]["diagnostic"] = diagnostic
            for n in COVERAGE:
                raw = os.path.join(bindir, n + ".profraw")
                rc, text, diagnostic = spawn(n, {"LLVM_PROFILE_FILE": raw}); r[n] = {"exit": rc, "stdout": text.strip()[:200]}
                want = linux.get(n) or xcode.get(n)
                if want and rc != want["exit"] and diagnostic: r[n]["diagnostic"] = diagnostic
                r[n]["coverage"] = coverage_facts(os.path.join(bindir, n), raw, llvm, FX) if os.path.exists(raw) and llvm else ("no .profraw written" if not os.path.exists(raw) else "no --llvm")
            rc, text, diagnostic = spawn("backdeploy"); r["backdeploy"] = dict({"exit": rc, "stdout": text.strip()[:200]}, **static_facts(os.path.join(bindir, "backdeploy")))
            want = linux.get("backdeploy") or xcode.get("backdeploy")
            if want and rc != want["exit"] and diagnostic: r["backdeploy"]["diagnostic"] = diagnostic
        static_rc = static(os.path.join(work, "bin"))
        open(out, "w").write(json.dumps(rec, indent=1, sort_keys=True) + "\n")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return 1 if (static_rc or report(rec, json.load(open(MAC_JSON)))) else 0


# ---- static check and self-test ----
def static(bin_root=None):
    """The load commands and symbols of each arm64 fixture binary against the Mac record of the Linux-built binary."""
    mac = json.load(open(MAC_JSON)); bad = 0; n = 0; skipped = 0
    root = bin_root or os.path.join(FX, "bin")
    for plat, (variant, runtime, *_r) in PLATFORMS.items():
        path = os.path.join(root, variant, "backdeploy")
        if not os.path.isfile(path):
            skipped += 1
            print("SKIP", variant, "backdeploy not prebuilt (built from source at run time)")
            continue
        m = mac_record(mac, variant, runtime)["linux"]["backdeploy"]
        got = static_facts(path)
        want = {k: m[k] for k in ("libs", "compat_symbols", "build_version")}
        ok = got == want; n += 1; bad += not ok
        print(("EQ  " if ok else "DIFF"), variant, "backdeploy load commands" + ("" if ok else f": ours {got} / Mac {want}"))
        rt_suffix = BUILD_SPECS[plat][3]
        for san in SANITISERS:
            san_path = os.path.join(root, variant, san)
            if not os.path.isfile(san_path):
                continue
            want_dylib = f"libclang_rt.{san}_{rt_suffix}_dynamic.dylib"
            san_libs = static_facts(san_path)["libs"]
            san_ok = any(lib.endswith(want_dylib) for lib in san_libs)
            n += 1; bad += not san_ok
            print(("EQ  " if san_ok else "DIFF"), variant, f"{san} runtime dylib" + ("" if san_ok else f": missing {want_dylib} in {san_libs}"))
    print(f"{n - bad} of {n} EQ ({skipped} skipped)")
    return 1 if bad else 0


def selftest():
    ok = 0
    def check(c, what):
        nonlocal ok
        if not c: sys.exit(f"FAIL {what}")
        ok += 1
    mac = json.load(open(MAC_JSON))
    check(static() == 0, "prebuilt binaries (when present) equal the Mac's load commands")
    # on-the-fly fixture builder checks (offline, fake toolchain in a temp dir; never writes into FX)
    with tempfile.TemporaryDirectory() as td:
        sdks = os.path.join(td, "xcode/sdks")
        for _t, _se, pdir, _rs, _sp, _ldp, _minos in BUILD_SPECS.values():
            os.makedirs(os.path.join(sdks, f"{pdir}.platform/Developer/SDKs/{pdir}.sdk"))
        sw_bin = os.path.join(td, "swift/usr/bin"); os.makedirs(sw_bin)
        sw_lib = os.path.join(td, "swift/usr/lib/swift")
        os.makedirs(os.path.join(sw_lib, "shims"))
        os.makedirs(os.path.join(sw_lib, "clang/lib/darwin"))
        os.makedirs(os.path.join(sw_lib, "CoreFoundation"))
        open(os.path.join(sw_lib, "shims/module.modulemap"), "w").write('header "Foo.h"\n')
        for tool in ("swiftc", "clang"): open(os.path.join(sw_bin, tool), "w").close()
        llvm_bin = os.path.join(td, "llvm/bin"); os.makedirs(llvm_bin)
        for tool in ("clang", "ld64.lld", "llvm-install-name-tool"): open(os.path.join(llvm_bin, tool), "w").close()
        rt_dir = os.path.join(td, "xcode/toolchain/usr/lib/clang/17/lib/darwin"); os.makedirs(rt_dir)
        for _t, _se, _pd, rs, sp, _ldp, _minos in BUILD_SPECS.values():
            os.makedirs(os.path.join(td, "xcode/toolchain/usr/lib/swift", sp), exist_ok=True)
            open(os.path.join(td, "xcode/toolchain/usr/lib/swift", sp, "libswiftCompatibility56.a"), "wb").write(b"compat")
            open(os.path.join(td, "xcode/toolchain/usr/lib/swift", sp, "libswiftCore.dylib"), "wb").write(b"not-compat")
            for san in ("asan", "ubsan"):
                open(os.path.join(rt_dir, f"libclang_rt.{san}_{rs}_dynamic.dylib"), "wb").write(b"dylib")
        fake_env = {
            "INIX_SDK_IPHONESIMULATOR": os.path.join(sdks, "iPhoneSimulator.platform/Developer/SDKs/iPhoneSimulator.sdk"),
            "INIX_SWIFT_BIN": sw_bin,
            "INIX_LLVM_BIN": llvm_bin,
            "INIX_CLANG": os.path.join(llvm_bin, "clang"),
            "INIX_LD64_LLD": os.path.join(llvm_bin, "ld64.lld"),
            "INIX_CLANG_RT_DARWIN": rt_dir,
        }
        for plat, (_t, _se, pdir, _rs, _sp, _ldp, _minos) in BUILD_SPECS.items():
            check(resolve_sdk(plat, fake_env).endswith(f"{pdir}.sdk"), f"resolve_sdk derives {plat} SDK from INIX_SDK_IPHONESIMULATOR")
        check(BUILD_SPECS["ios"][0] == "arm64-apple-ios14.0-simulator", "ios target triple is arm64-apple-ios14.0-simulator")
        explicit_tv = os.path.join(td, "custom-tvos.sdk"); os.makedirs(explicit_tv)
        check(resolve_sdk("tvos", dict(fake_env, INIX_SDK_APPLETVSIMULATOR=explicit_tv)) == explicit_tv, "resolve_sdk honours explicit INIX_SDK_APPLETVSIMULATOR")
        for plat in ("ios", "tvos", "watchos", "xros"):
            calls = []
            def fake_run(argv, cwd=None, env=None, capture_output=True, text=True):
                calls.append((argv, cwd))
                if "-o" in argv:
                    open(argv[argv.index("-o") + 1], "wb").write(b"macho")
                return subprocess.CompletedProcess(argv, 0, "", "")
            w = os.path.join(td, f"work-{plat}"); b = os.path.join(w, "bin", PLATFORMS[plat][0])
            build_fixtures(plat, b, w, env=fake_env, runner=fake_run)
            check(all(c[1] == FX for c in calls), f"build_fixtures({plat}) runs with cwd=FX for relative coverage paths")
            check(not os.path.exists(os.path.join(FX, "bin", PLATFORMS[plat][0])), f"build_fixtures({plat}) never writes into FX/bin")
            rs = BUILD_SPECS[plat][3]
            ld_plat, minos = BUILD_SPECS[plat][5], BUILD_SPECS[plat][6]
            for name in ("backdeploy", "asan", "ubsan", "cov-c", "cov-swift", f"libclang_rt.asan_{rs}_dynamic.dylib", f"libclang_rt.ubsan_{rs}_dynamic.dylib"):
                check(os.path.isfile(os.path.join(b, name)), f"build_fixtures({plat}) produces {name} in work bindir")
            bd_call = [a for a, _ in calls if os.path.join(b, "backdeploy") in a][0]
            check(f"-Wl,-platform_version,{ld_plat},{minos},27.0" in bd_call, f"build_fixtures({plat}) pins LC_BUILD_VERSION sdk to 27.0")
            asan_link = [a for a, _ in calls if os.path.join(b, "asan") in a][0]
            asan_obj = os.path.join(w, f"asan-{plat}.o")
            shim_obj = os.path.join(w, f"asan-shim-{plat}.o")
            check(asan_obj in asan_link and shim_obj in asan_link and asan_link.index(asan_obj) < asan_link.index(shim_obj), f"build_fixtures({plat}) links asan.o before asan shim")
            check(("-asan-force-dynamic-shadow" in asan_link) == (plat == "xros"), f"build_fixtures({plat}) sets dynamic ASan shadow only on xros")
            check(any("llvm-install-name-tool" in a[0] and "-delete_rpath" in a for a, _ in calls), f"build_fixtures({plat}) strips build-time compiler-rt rpath")
            check(os.path.exists(os.path.join(w, "res", BUILD_SPECS[plat][4], "libswiftCompatibility56.a")), f"build_fixtures({plat}) overlays libswiftCompatibility*.a")
            check(not os.path.exists(os.path.join(w, "res", BUILD_SPECS[plat][4], "libswiftCore.dylib")), f"build_fixtures({plat}) overlays only libswiftCompatibility*.a")
            check(not os.path.exists(os.path.join(w, "res", "CoreFoundation")), f"build_fixtures({plat}) excludes Linux overlay headers from Swift resource dir")
        # negative: failing llvm-install-name-tool must raise RuntimeError
        def fail_intool(argv, cwd=None, env=None, capture_output=True, text=True):
            if "llvm-install-name-tool" in argv[0]:
                return subprocess.CompletedProcess(argv, 1, "", "bad rpath")
            if "-o" in argv:
                open(argv[argv.index("-o") + 1], "wb").write(b"macho")
            return subprocess.CompletedProcess(argv, 0, "", "")
        try:
            w_fail = os.path.join(td, "work-fail-intool")
            build_fixtures("tvos", os.path.join(w_fail, "bin", "tvossim-arm64"), w_fail, env=fake_env, runner=fail_intool)
        except RuntimeError as e:
            check("delete-rpath" in str(e), "failing llvm-install-name-tool raises RuntimeError")
        else:
            check(False, "failing llvm-install-name-tool raises RuntimeError")
        # negative: missing llvm-install-name-tool must raise RuntimeError
        os.unlink(os.path.join(llvm_bin, "llvm-install-name-tool"))
        try:
            w_miss = os.path.join(td, "work-miss-intool")
            build_fixtures("tvos", os.path.join(w_miss, "bin", "tvossim-arm64"), w_miss, env=fake_env, runner=fake_run)
        except RuntimeError as e:
            check("llvm-install-name-tool" in str(e), "missing llvm-install-name-tool raises RuntimeError")
        else:
            check(False, "missing llvm-install-name-tool raises RuntimeError")
    # the Mac record equals itself: build a record of each platform from the Mac's own Linux-built side
    mine = {"runs": {PLATFORMS[p][0]: mac_record(mac, PLATFORMS[p][0], PLATFORMS[p][1])["linux"] for p in ("ios", "tvos", "watchos")}}
    rows = compare(mine, mac)
    check(all(st in ("EQ", "GAP") for _, _, st, _ in rows), "the Mac's Linux-built side equals itself: " + str([r for r in rows if r[2] not in ("EQ", "GAP")]))
    check({v for v, _, st, _ in rows if st == "GAP"} == set(NOT_RUN) | {"xrossim-arm64"}, "the platform not run is a GAP")
    # visionOS has no Linux-built sanitizer in the record: compared with the Xcode build
    xros = mac_record(mac, "xrossim-arm64", "visionOS 26.0")
    rec = {"runs": {"xrossim-arm64": {"asan": xros["xcode"]["asan"], "ubsan": xros["xcode"]["ubsan"], "cov-c": xros["xcode"]["cov-c"], "cov-swift": xros["xcode"]["cov-swift"], "backdeploy": xros["linux"]["backdeploy"]}}}
    check(all(st == "EQ" for _, _, st, _ in compare_variant("xrossim-arm64", "visionOS 26.0", rec["runs"]["xrossim-arm64"], mac)), "visionOS compares with the Xcode build where the Linux-built result is missing")
    # a Linux-built visionOS run differs from the Mac's Xcode build in the frame offset and the coverage directory only (10.INIX-918, CI run 46223005417)
    def xmut(f):
        r = json.loads(json.dumps(rec["runs"]["xrossim-arm64"])); f(r)
        return {x[1]: x[2] for x in compare_variant("xrossim-arm64", "visionOS 26.0", r, mac)}
    def layout(r):
        r["asan"]["head"] = [l.replace("+0x1000008b8", "+0x100000830") for l in r["asan"]["head"]]
        for sec in ("cov-c", "cov-swift"): r[sec]["coverage"]["files"] = ["../vm-runtime-fixtures/src/" + os.path.basename(f) for f in r[sec]["coverage"]["files"]]
    check(set(xmut(layout).values()) == {"EQ"}, "visionOS: another frame offset and a relative coverage path still equal the Xcode build")
    check(xmut(lambda r: r["asan"].update(head=[l.replace("in main", "in other") for l in r["asan"]["head"]]))["asan"] == "DIFF", "negative: visionOS asan frame of another function")
    check(xmut(lambda r: r["cov-c"]["coverage"].update(files=["other.c"]))["cov-c"] == "DIFF", "negative: visionOS coverage of another file")
    check(xmut(lambda r: r["cov-c"]["coverage"]["totals"].update(lines=[4, 2]))["cov-c"] == "DIFF", "negative: visionOS coverage totals")
    # negatives: each change must be a DIFF in the right section
    def mutate(f):
        rec = json.loads(json.dumps(mine["runs"]["iossim-arm64"])); f(rec)
        return {r[1]: r[2] for r in compare_variant("iossim-arm64", "iOS 26.0", rec, mac)}
    check(mutate(lambda r: r["asan"]["sig"].update(access="READ of size 1"))["asan"] == "DIFF", "negative: another access")
    check(mutate(lambda r: r["asan"]["sig"].update(exit=0))["asan"] == "DIFF", "negative: asan did not abort")
    check(mutate(lambda r: r["ubsan"]["sig"].update(continues=False))["ubsan"] == "DIFF", "negative: ubsan stopped the program")
    check(mutate(lambda r: r["cov-c"]["coverage"]["profraw"].update(size=1))["cov-c"] == "DIFF", "negative: another raw profile size")
    check(mutate(lambda r: r["cov-swift"]["coverage"]["totals"].update(lines=[7, 6]))["cov-swift"] == "DIFF", "negative: other line totals")
    check(mutate(lambda r: r["backdeploy"].update(stdout="1 25"))["backdeploy"] == "DIFF", "negative: other program output")
    check(mutate(lambda r: r["backdeploy"]["libs"].pop())["backdeploy"] == "DIFF", "negative: a library missing")
    check(mutate(lambda r: r.pop("ubsan"))["ubsan"] == "MISSING", "negative: no ubsan result")
    check(mutate(lambda r: r["asan"].update(head=["#0 0x1 in main (/x/asan:arm64+0x100000938)"]) or r["asan"]["sig"])["asan"] == "DIFF", "negative: a frame at another offset")
    # on-the-fly built binaries tolerate shifted ASan frame hex offsets while still checking function/module
    check(mutate(lambda r: (r.update(built_from_source=True), r["asan"].update(head=["#0 0x1 in main (/x/asan:arm64+0x100000938)"])))["asan"] == "EQ", "built_from_source: shifted asan frame offset is EQ")
    check(mutate(lambda r: (r.update(built_from_source=True), r["asan"].update(head=["#0 0x1 in other (/x/asan:arm64+0x100000938)"])))["asan"] == "DIFF", "negative: built_from_source asan frame of another function")
    check(mutate(lambda r: r["ubsan"]["sig"].update(location="x.c:1:1"))["ubsan"] == "DIFF" if "location" in mine["runs"]["iossim-arm64"]["ubsan"]["sig"] else True, "negative: ubsan location")
    for sec, key in (("asan", k) for k in mine["runs"]["iossim-arm64"]["asan"]["sig"] if k not in ("exit",)):
        check(mutate(lambda r, key=key: r["asan"]["sig"].update({key: "changed"}))["asan"] == "DIFF", f"negative: asan {key}")
    for key in mine["runs"]["iossim-arm64"]["ubsan"]["sig"]:
        check(mutate(lambda r, key=key: r["ubsan"]["sig"].update({key: "changed"}))["ubsan"] == "DIFF", f"negative: ubsan {key}")
    for sec in ("cov-c", "cov-swift"):
        for key in ("exit", "stdout"):
            check(mutate(lambda r, sec=sec, key=key: r[sec].update({key: "changed"}))[sec] == "DIFF", f"negative: {sec} {key}")
        for key in ("merge", "files"):
            check(mutate(lambda r, sec=sec, key=key: r[sec]["coverage"].update({key: "changed"}))[sec] == "DIFF", f"negative: {sec} coverage {key}")
    for key in ("exit", "compat_symbols", "build_version"):
        check(mutate(lambda r, key=key: r["backdeploy"].update({key: "changed"}))["backdeploy"] == "DIFF", f"negative: backdeploy {key}")
    # an empty record, a record of an unknown variant and a record of one platform
    check(any(st == "DIFF" for _, _, st, _ in compare({"runs": {}}, mac)), "negative: an empty record fails")
    check(any(st == "DIFF" for _, _, st, _ in compare({"runs": {"iossim-armv7": mine["runs"]["iossim-arm64"]}}, mac)), "negative: an unknown variant fails")
    one = compare({"runs": {"iossim-arm64": mine["runs"]["iossim-arm64"]}}, mac)
    check({v for v, _, st, _ in one if st == "GAP"} == {"tvossim-arm64", "watchossim-arm64", "xrossim-arm64"} | set(NOT_RUN), "a platform not run is a GAP")
    # the frame forms of the Mac and of dxrun read the same, and dyld frames are left out
    f1 = asan_frames(["    #0 0x000104470930 in main+0x90 (asan:arm64+0x100000930)", "    #1 0x0001045213cc in start_sim+0x10 (dyld_sim:arm64+0x13cc)"])
    f2 = asan_frames(["    #0 0x000100000930 in main (/a/b/asan:arm64+0x100000930)", "    #1 0x0003000bc34c  (/usr/lib/dyld:arm64+0x1034c)"])
    check(f1 == f2 == [("main", "asan", "0x100000930")], "frame forms")
    check(coverage_facts("/nonexistent", "/nonexistent.profraw", "/nonexistent", ".") == {"profraw": None}, "no profile, no coverage record")
    check(diagnostic_tail("\x1b[31mfailed\x1b[0m\x00\n" + "x" * 1100, (("failed", "$BIN"),)).endswith("x" * 1000), "child diagnostics are plain text and bounded")
    old_work = os.environ.get("INIX_WORK")
    try:
        check(safe_work_path(REPO, "INIX_WORK") == os.path.realpath(REPO), "runner work path outside Darwin temp is accepted")
        for blocked in ("/tmp", "/var/tmp"):
            try: safe_work_path(blocked, "INIX_WORK")
            except ValueError: pass
            else: check(False, f"runner work path {blocked} is refused")
            try: safe_work_path(blocked, "VMRTSIM_HOME")
            except ValueError: pass
            else: check(False, f"device home path {blocked} is refused")
    finally:
        if old_work is None: os.environ.pop("INIX_WORK", None)
        else: os.environ["INIX_WORK"] = old_work
    # the committed dxrun records equal the Mac record (when they are committed)
    d = os.path.join(REPO, "docs/research/artifacts/inix-772"); recs = [f for f in sorted(os.listdir(d)) if f.startswith("dxrun-") and f.endswith(".json")] if os.path.isdir(d) else []
    check(recs, "a committed dxrun record exists")
    for f in recs:
        rows = compare(json.load(open(os.path.join(d, f))), mac)
        check(not [r for r in rows if r[2] in ("DIFF", "MISSING")] and sum(r[2] == "EQ" for r in rows) >= 5, f"committed record {f} equals the Mac record")
    print(f"vmrtsim772 selftest: {ok} checks ok")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["run"] and len(a) >= 3:
        llvm = None
        if "--llvm" in a: i = a.index("--llvm"); llvm = a[i + 1]; a = a[:i] + a[i + 2:]
        plats = a[2:]
        if not plats or any(p not in PLATFORMS for p in plats): sys.exit(__doc__)
        selected = os.environ.get("VMRTSIM_PLATFORM")
        if selected is not None:
            if selected not in plats:
                sys.exit(f"VMRTSIM_PLATFORM {selected!r} is not in the requested platforms: {', '.join(plats)}")
            plats = [selected]
        sys.exit(run(a[1], plats, llvm))
    elif a[:1] == ["compare"] and len(a) in (2, 3): sys.exit(report(json.load(open(a[1])), json.load(open(a[2] if len(a) == 3 else MAC_JSON))))
    elif a[:1] == ["static"] and len(a) in (1, 2): sys.exit(static(a[1] if len(a) == 2 else None))
    elif a == ["selftest"]: selftest()
    else: sys.exit(__doc__)
