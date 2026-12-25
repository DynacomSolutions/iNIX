#!/usr/bin/env python3
"""INIX-011: compiler, linker and debug-metadata validation for macOS, iOS, tvOS, watchOS and visionOS on x86-64 Linux.

  systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M nice ionice -c3 \
    python3 -I scripts/metadata/run.py --data DATA --work WORK --repo REPO --out docs/research/evidence/inix-011-evidence.json --schema schemas/evidence-v1.schema.json

Per platform and variant (device, simulator; macOS arm64 only, 10.INIX-939: no x86_64 macOS or universal binary) and per deployment target (27.0 and a legacy one) one cell builds a mixed
Swift/Objective-C fixture: a dynamic Core.framework (Swift, -enable-library-evolution, install name @rpath) and an app that reaches it through its
.swiftinterface only, with a bridging header, ObjC<->Swift calls and System.Stat (new in the 27 SDKs). Then it asserts load commands, Info.plist
deployment keys, the .swiftinterface typecheck, dSYMs (dsymutil, UUID, dwarfdump --verify) and symbolication (llvm-symbolizer). Finally it probes
unsupported flags and formats. Reuses the Swift resource-directory workaround of INIX-008 and the lld layout of INIX-007/009/010. Nothing is executed on Apple hardware.
"""
import argparse, concurrent.futures as cf, hashlib, json, os, platform, plistlib, re, shutil, subprocess, sys, threading, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(os.path.dirname(HERE), "lib"))
from objc_stubs import objc_stub_flags  # noqa: E402
from lld_path import ld64_lld  # noqa: E402

VER = "27.0"
# id -> (sdk device, sdk sim, triple os, LC platform dev, LC platform sim, CFBundleSupportedPlatforms dev, sim, UIDeviceFamily, requested legacy min OS)
# Probed with ld64.lld 23.1.3 (C object per triple): LC_DYLD_CHAINED_FIXUPS from device iOS 13.4, tvOS 14.0, macOS 13.0, simulator iOS 16.0, tvOS 15.0, watchOS 8.0; always on watchOS device and visionOS. The compiler clamps arm64 minima below.
THRESH = {("ios", "device"): (13, 4), ("tvos", "device"): (14, 0), ("macos", "device"): (13, 0), ("ios", "sim"): (16, 0), ("tvos", "sim"): (15, 0), ("watchos", "sim"): (8, 0)}
CLAMP = {("ios", "sim"): "14.0", ("tvos", "sim"): "14.0", ("watchos", "device"): "26.0"}  # first OS with that arm64 slice; recorded as LC_BUILD_VERSION minos
vt = lambda v: tuple(int(x) for x in v.split("."))
PLATS = {
    "ios": ("iPhoneOS", "iPhoneSimulator", "ios", "ios", "iossimulator", "iPhoneOS", "iPhoneSimulator", [1, 2], "13.0"),
    "tvos": ("AppleTVOS", "AppleTVSimulator", "tvos", "tvos", "tvossimulator", "AppleTVOS", "AppleTVSimulator", [3], "13.0"),
    "watchos": ("WatchOS", "WatchSimulator", "watchos", "watchos", "watchossimulator", "WatchOS", "WatchSimulator", [4], "7.0"),
    "xros": ("XROS", "XRSimulator", "xros", "xros", "xrsimulator", "XROS", "XRSimulator", [7], "1.0"),
    "macos": ("MacOSX", None, "macos", "macos", None, "MacOSX", None, None, "11.0"),
}
# Calls made under a single lock; thread-pool workers share the command log.
sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
now = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

def main():
    ap = argparse.ArgumentParser()
    for n in ("data", "work", "repo", "out"): ap.add_argument("--" + n, required=True)
    ap.add_argument("--schema"); ap.add_argument("--only", help="comma-separated cell ids (debugging)"); ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--skip-probes", action="store_true")
    # INIX-090: with --darwin-rt ROOT (the install tree of scripts/compilerrt) the rt_shim.c workaround and -runtime-compatibility-version none are not used:
    # the Darwin compiler-rt and libswiftCompatibility*.a are overlaid on the resource directory and found by the clang link (-resource-dir) and the ld64.lld -L search.
    ap.add_argument("--darwin-rt"); ap.add_argument("--investigation", default="INIX-011"); a = ap.parse_args()
    D, W, REPO = a.data, os.path.abspath(a.work), os.path.abspath(a.repo); src = f"{REPO}/scripts/metadata/src"; DL = f"{D}/downloads"
    sys.path.insert(0, f"{REPO}/scripts/lib"); import downloads; downloads.ensure(DL, ["swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr", "swift-6.4.1/usr/lib/x86_64-linux-gnu", "llvm-23.1.3/LLVM-23.1.3-Linux-X64", "xcode-27-cirrus/sdks"])  # 10.INIX-946: fetch any missing entry from INIX_DOWNLOADS_HOST
    SDKS = f"{DL}/xcode-27-cirrus/sdks"; sdkp = lambda n: f"{SDKS}/{n}.platform/Developer/SDKs/{n}{VER}.sdk"
    LLVM = f"{DL}/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"; SW = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr"
    LLD_E = os.environ.get("INIX_LLD_ARM64E")
    OX = f"{D}/scratch/20261017-inix-008/osxcross-target/bin"
    env = dict(os.environ, LD_LIBRARY_PATH=f"{DL}/swift-6.4.1/usr/lib/x86_64-linux-gnu")
    shutil.rmtree(W, ignore_errors=True); os.makedirs(f"{W}/logs")
    RT = os.path.abspath(a.darwin_rt) if a.darwin_rt else None
    scrub = lambda s: s.replace(D, "$DATA").replace(W, "$WORK").replace(REPO, "$REPO").replace(os.path.expanduser("~"), "$HOME")
    cmds, outs, cells, neg, probes = [], [], {}, [], []
    lock = threading.Lock()
    def run(cid, argv, timeout=900, cwd=None, env2=None):
        t = now(); t0 = time.time()
        try: p = subprocess.run(argv, capture_output=True, text=True, errors="replace", env=env2 or env, timeout=timeout, cwd=cwd)
        except subprocess.TimeoutExpired: p = subprocess.CompletedProcess(argv, 124, "", "timeout")
        log = scrub(p.stdout + p.stderr); open(f"{W}/logs/{cid}.log", "w").write(log)
        with lock:
            cmds.append({"id": cid, "argv": [scrub(x) for x in argv], "exit_code": p.returncode, "started_utc": t, "log_sha256": hashlib.sha256(log.encode()).hexdigest(), "log_sanitised": True})
            print(f"{cid}: exit {p.returncode} ({time.time() - t0:.0f}s)", flush=True)
        return p
    def output(oid, path):
        with lock: outs.append({"id": oid, "path": os.path.relpath(path, W), "sha256": sha(path)})
    def negative(nid, stage, desc, cid, text, argv, **kw):
        p = run(cid, argv, **kw); log = open(f"{W}/logs/{cid}.log").read()
        with lock: neg.append((nid, stage, desc, cid, text, p.returncode != 0 and (not text or text in log)))
    first_err = lambda cid: next((l.strip() for l in open(f"{W}/logs/{cid}.log").read().splitlines() if re.search(r"error|unknown|not supported|unsupported|undefined symbol|no such", l, re.I)), "") or (open(f"{W}/logs/{cid}.log").read().strip().splitlines() or [""])[0]

    # Minimal Swift resource dir (INIX-008): Linux lib/swift minus Darwin-shadowing modules, plus the SwiftShims modulemap.
    RES = f"{W}/swift-res/lib/swift"; os.makedirs(RES)
    for e in os.listdir(f"{SW}/lib/swift"):
        if e not in ("CoreFoundation", "Block", "dispatch", "os", "_FoundationCShims", "_foundation_unicode"): os.symlink(f"{SW}/lib/swift/{e}", f"{RES}/{e}")
    open(f"{RES}/module.modulemap", "w").write(open(f"{SW}/lib/swift/shims/module.modulemap").read().replace('header "', 'header "shims/'))
    if RT:
        sys.path.insert(0, f"{REPO}/scripts/swiftbuild"); import make_compat_sdk; make_compat_sdk.overlay(RES, RT, "21")
    SPLAT = {("ios", False): "iphoneos", ("ios", True): "iphonesimulator", ("tvos", False): "appletvos", ("tvos", True): "appletvsimulator", ("watchos", False): "watchos", ("watchos", True): "watchsimulator",
             ("xros", False): "xros", ("xros", True): "xrsimulator", ("macos", False): "macosx"}
    ln = lambda f, pat: next(i + 1 for i, l in enumerate(open(f"{src}/{f}").read().splitlines()) if pat in l)
    LINES = {"coreAnswer": ("Core.swift", ln("Core.swift", "public func coreAnswer")), "helloSwiftEntry": ("main.swift", ln("main.swift", "public func helloSwiftEntry")),
             "ObjCThing greeting": ("ObjCThing.m", ln("ObjCThing.m", "+ (NSString *)greeting"))}

    def build(cid, p, var, dep):
        sdkd, sdks, osn, lcd, lcs, spd, sps, fam, legacy = PLATS[p]; sim = var == "sim"; mac = p == "macos"
        arch = var if mac or var == "arm64e" else "arm64"; sdkn = sdks if sim else sdkd; sdk = sdkp(sdkn)
        T = f"{arch}-apple-{osn}{dep}" + ("-simulator" if sim else ""); mod = f"{arch}-apple-{osn}" + ("-simulator" if sim else "")
        lc = lcs if sim else lcd; req = dep; dep = max([dep, CLAMP.get((p, "sim" if sim else "device"), "0")], key=vt); fix = "chained" if arch == "arm64e" or vt(dep) >= THRESH.get((p, "sim" if sim else "device"), (0,)) else "dyldinfo"  # arm64e (pointer authentication) always uses chained fixups
        C = f"{W}/cells/{cid}"; os.makedirs(f"{C}/gen"); os.makedirs(f"{C}/fw/Core.framework/Modules/Core.swiftmodule"); os.makedirs(f"{C}/fw/Core.framework/Headers")
        SC = [f"{SW}/bin/swiftc", "-target", T, "-sdk", sdk, "-resource-dir", RES, "-Xcc", "-isystem", "-Xcc", f"{SW}/lib/swift/clang/include", "-module-cache-path", f"{C}/mc", "-Xcc", f"-fmodules-cache-path={C}/cmc"]
        CC = [f"{LLVM}/clang", "-target", T, "-isysroot", sdk, "-mlinker-version=1000", f"--ld-path={LLD_E if arch == 'arm64e' else LLVM + '/ld64.lld'}", *objc_stub_flags(T)]  # INIX-314: arm64e needs the patched linker (INIX-155)
        FW = f"{C}/fw/Core.framework"; fwi = f"{FW}/Modules/Core.swiftmodule"
        inst = "@rpath/Core.framework/Versions/A/Core" if mac else "@rpath/Core.framework/Core"; rpath = "@executable_path/../Frameworks" if mac else "@executable_path/Frameworks"
        chk = {}; ok = lambda r: r.returncode == 0
        # Below the back-deployment thresholds swiftc autolinks libswiftCompatibility*.a, which the Linux toolchain does not ship (Xcode toolchains do): opt out for legacy targets.
        compat = [] if (req == VER or RT) else ["-runtime-compatibility-version", "none"]
        r = run(f"{cid}-core-compile", [*SC, "-module-name", "Core", "-parse-as-library", "-enable-library-evolution", "-language-mode", "6", *compat, "-g", "-emit-module", "-emit-module-path", f"{fwi}/{mod}.swiftmodule",
                                       "-emit-module-interface-path", f"{fwi}/{mod}.swiftinterface", "-emit-objc-header", "-emit-objc-header-path", f"{FW}/Headers/Core-Swift.h", "-c", f"{src}/Core.swift", "-o", f"{C}/Core.o"])
        chk["Core.swift compiles with -enable-library-evolution and emits .swiftinterface"] = ok(r) and os.path.exists(f"{fwi}/{mod}.swiftinterface")
        rtobj = [] if RT else [f"{C}/rt.o"]
        rtl = ["-resource-dir", f"{RES}/clang", f"-L{RES}/{SPLAT[(p, sim)]}"] if RT else []  # compiler-rt and libswiftCompatibility*.a from the overlay
        if RT: chk["Darwin compiler-rt for this platform comes from the overlay (no rt_shim.c)"] = os.path.exists(f"{RES}/clang/lib/darwin/libclang_rt.{'osx' if mac else p + ('sim' if sim else '')}.a")
        else: r = run(f"{cid}-rt-compile", [*CC, "-c", f"{src}/rt_shim.c", "-o", f"{C}/rt.o"]); chk["compiler-rt availability shim compiles"] = ok(r)
        if cid == "ios-sim-legacy":  # record what happens without the opt-out
            d0 = run(f"{cid}-nocompat-compile", [*SC, "-module-name", "Core", "-parse-as-library", "-language-mode", "6", "-c", f"{src}/Core.swift", "-o", f"{C}/Core-nocompat.o"])
            d1 = run(f"{cid}-nocompat-link", [*CC, "-dynamiclib", "-o", f"{C}/Core-nocompat", f"{C}/Core-nocompat.o", *rtobj, *rtl, f"-L{sdk}/usr/lib/swift", "-framework", "Foundation"])
            with lock: probes.append({"group": "swiftc-driver", "tool": "ld64.lld", "flag": f"Swift object with deployment target {dep} and default -runtime-compatibility-version", "exit": d1.returncode, "error": first_err(f"{cid}-nocompat-link") if d1.returncode else "", "cid": f"{cid}-nocompat-link"})
        ld = lambda extra: [*CC, "-dynamiclib", "-install_name", inst, "-o", f"{FW}/Core", f"{C}/Core.o", *rtobj, *rtl, f"-L{sdk}/usr/lib/swift", "-framework", "Foundation", *extra]
        if chk["Core.swift compiles with -enable-library-evolution and emits .swiftinterface"]:
            r = run(f"{cid}-core-link", ld([])); chk["Core.framework links as a dylib"] = ok(r) and os.path.exists(f"{FW}/Core")
        if not chk.get("Core.framework links as a dylib"): return dict(ctx=None, checks=chk, ok=False, var=var, dep=dep, p=p)
        itf = f"{fwi}/{mod}.swiftinterface"
        tc = lambda sc, t: [sc[0], "-frontend", "-typecheck-module-from-interface", t, "-module-name", "Core", *sc[1:]]  # the swiftc driver rejects the flag; swift-frontend accepts it
        d = run(f"{cid}-iface-typecheck-driver", [*SC, "-typecheck-module-from-interface", itf, "-module-name", "Core"])
        with lock: probes.append({"group": "swiftc-driver", "tool": "swiftc", "flag": "-typecheck-module-from-interface (driver form)", "exit": d.returncode, "error": first_err(f"{cid}-iface-typecheck-driver") if d.returncode else "", "cid": f"{cid}-iface-typecheck-driver"}) if cid == "ios-sim-27" else None
        r = run(f"{cid}-iface-typecheck", tc(SC, itf)); chk["swiftc -typecheck-module-from-interface accepts the .swiftinterface"] = ok(r)
        txt = open(itf).read()
        chk["swiftinterface records -enable-library-evolution and the 27 availability of rootSize()"] = "-enable-library-evolution" in txt and re.search(r"@available\([^)]*27\.0[^)]*\)\s*\n\s*public func rootSize", txt) is not None
        # distribution copy: binary plus .swiftinterface only (no .swiftmodule), so the app rebuilds the module from the interface (module stability)
        DIST = f"{C}/dist/Core.framework"; os.makedirs(f"{DIST}/Modules/Core.swiftmodule"); shutil.copy(itf, f"{DIST}/Modules/Core.swiftmodule/"); shutil.copy(f"{FW}/Core", DIST)
        r = run(f"{cid}-app-swift", [*SC, "-module-name", "Hello", "-language-mode", "6", *compat, "-g", "-wmo", "-import-objc-header", f"{src}/Bridge.h", "-emit-objc-header", "-emit-objc-header-path", f"{C}/gen/Hello-Swift.h",
                                    "-F", f"{C}/dist", "-c", f"{src}/main.swift", f"{src}/Namer.swift", "-o", f"{C}/Hello_swift.o"])
        chk["app Swift imports Core from the .swiftinterface alone, uses the bridging header and System.Stat"] = ok(r)
        r = run(f"{cid}-app-objc", [*CC, "-fobjc-arc", "-fmodules", f"-fmodules-cache-path={C}/cmc", "-g", f"-I{C}/gen", "-c", f"{src}/ObjCThing.m", "-o", f"{C}/ObjCThing.o"])
        chk["ObjC uses the generated Hello-Swift.h (Swift @objc class)"] = ok(r)
        linkapp = lambda cc, extra, out: [*cc, "-o", out, f"{C}/Hello_swift.o", f"{C}/ObjCThing.o", *rtobj, *rtl, f"-F{C}/dist", "-framework", "Core", "-framework", "Foundation", f"-L{sdk}/usr/lib/swift", "-rpath", rpath, *extra]
        if all(chk.values()):
            r = run(f"{cid}-app-link", linkapp(CC, [], f"{C}/Hello")); chk["app links against Core.framework and Foundation"] = ok(r) and os.path.exists(f"{C}/Hello")
        if not chk.get("app links against Core.framework and Foundation"): return dict(ctx=None, checks=chk, ok=False, var=var, dep=dep, p=p)
        # bundles and Info.plist
        pl = {"CFBundleIdentifier": "uk.co.dynacom.inix.metadata", "CFBundleName": "Hello", "CFBundleVersion": "1", "CFBundleShortVersionString": "1.0", "CFBundleSupportedPlatforms": [sps if sim else spd],
              "DTPlatformName": (sps if sim else spd).lower(), "DTSDKName": f"{(sps if sim else spd).lower()}{VER}", "DTPlatformVersion": VER}
        if mac: pl["LSMinimumSystemVersion"] = dep
        else: pl.update({"MinimumOSVersion": dep, "UIDeviceFamily": fam}); pl.update({"WKApplication": True, "WKWatchOnly": True} if p == "watchos" else {})
        app = f"{C}/Hello.app"; bdir = f"{app}/Contents" if mac else app
        exe = f"{bdir}/MacOS/Hello" if mac else f"{bdir}/Hello"; fwd = f"{bdir}/Frameworks/Core.framework"
        os.makedirs(os.path.dirname(exe)); shutil.copy(f"{C}/Hello", exe)
        plistlib.dump({**pl, "CFBundleExecutable": "Hello", "CFBundlePackageType": "APPL"}, open(f"{bdir}/Info.plist", "wb"))
        fpl = {**pl, "CFBundleExecutable": "Core", "CFBundleIdentifier": "uk.co.dynacom.inix.metadata.core", "CFBundleName": "Core", "CFBundlePackageType": "FMWK"}
        for k in ("UIDeviceFamily", "WKApplication", "WKWatchOnly"): fpl.pop(k, None)
        if mac:
            os.makedirs(f"{fwd}/Versions/A/Resources"); shutil.copy(f"{FW}/Core", f"{fwd}/Versions/A/Core"); plistlib.dump(fpl, open(f"{fwd}/Versions/A/Resources/Info.plist", "wb"))
            os.symlink("A", f"{fwd}/Versions/Current"); os.symlink("Versions/Current/Core", f"{fwd}/Core"); os.symlink("Versions/Current/Resources", f"{fwd}/Resources")
            fwbin, fwplist = f"{fwd}/Versions/A/Core", f"{fwd}/Versions/A/Resources/Info.plist"
        else:
            os.makedirs(fwd); shutil.copy(f"{FW}/Core", f"{fwd}/Core"); plistlib.dump(fpl, open(f"{fwd}/Info.plist", "wb")); fwbin, fwplist = f"{fwd}/Core", f"{fwd}/Info.plist"
        dkey = "LSMinimumSystemVersion" if mac else "MinimumOSVersion"
        pk = lambda extra=(), pt="APPL": [x for k, v in (("CFBundlePackageType", pt), ("CFBundleSupportedPlatforms", sps if sim else spd), (dkey, dep), ("DTPlatformName", (sps if sim else spd).lower()), ("DTSDKName", f"{(sps if sim else spd).lower()}{VER}"), *extra) for x in ("--plist-key", f"{k}={v}")]
        M = ["python3", "-I", f"{HERE}/macho.py"]
        base = lambda b, kind, fx=fix, pf=None, plat=lc, sdkv=VER, minos=dep: [*M, "image", b, "--llvm-bin", LLVM, "--arch", arch, "--kind", kind, "--platform", plat, "--minos", minos, "--sdk", sdkv, "--fixups", fx]
        appchk = lambda **k: [*base(exe, "exe", **k), "--rpath", rpath, "--dylib", inst.split("@rpath/")[1], "--dylib", "Foundation.framework", "--dylib", "libobjc", "--dylib", "libSystem", "--dylib", "libswiftCore",
                              "--install-name", inst, "--plist", f"{bdir}/Info.plist", *pk([("UIDeviceFamily", ",".join(map(str, fam)))] if fam else [])]
        fwchk = lambda **k: [*base(fwbin, "dylib", **k), "--install-name", inst, "--dylib", "Foundation.framework", "--dylib", "libSystem", "--dylib", "libswiftCore", "--dylib", "libswiftSystem", "--plist", fwplist, *pk(pt="FMWK")]
        chk["app Mach-O and Info.plist assertions"] = ok(run(f"{cid}-chk-app", appchk()))
        chk["Core.framework Mach-O and Info.plist assertions"] = ok(run(f"{cid}-chk-fw", fwchk()))
        import macho
        mi = macho.inspect(f"{C}/Hello", LLVM); mf = macho.inspect(f"{FW}/Core", LLVM); lcs_ = lambda m: sorted({c["cmd"] for c in m["cmds"] if not c["cmd"].startswith("LC_SEGMENT")})
        facts = {"requested_min": req, "effective_min": dep, "fixups": fix, "app_signature": mi["signature"], "fw_signature": mf["signature"], "app_load_commands": lcs_(mi), "fw_load_commands": lcs_(mf),
                 "build_version_tool": next((c.get("minos") and c for c in mi["cmds"] if c["cmd"] == "LC_BUILD_VERSION"), {}).get("platform")}
        nm = run(f"{cid}-nm-fw-undef", [f"{LLVM}/llvm-nm", "-u", fwbin]).stdout
        chk["SDK 27 interface use: Core.framework imports System.Stat symbols"] = "$s6System4StatV" in nm
        # dSYMs: dsymutil reads the debug map (N_OSO) from the linked image and the .o files in the cell directory
        for tag, binp, nm_ in (("app", f"{C}/Hello", "Hello"), ("fw", f"{FW}/Core", "Core")):
            r = run(f"{cid}-dsymutil-{tag}", [f"{LLVM}/dsymutil", binp, "-o", f"{C}/{nm_}.dSYM"]); chk[f"dsymutil produces {nm_}.dSYM"] = ok(r) and os.path.isdir(f"{C}/{nm_}.dSYM")
        sy = lambda sym, key: ["--symbolize", f"{sym}={LINES[key][0]}:{LINES[key][1]}"]
        if chk["dsymutil produces Hello.dSYM"]:
            chk["app dSYM: UUID match, dwarfdump --verify, symbolication"] = ok(run(f"{cid}-chk-dsym-app", [*M, "dsym", f"{C}/Hello", f"{C}/Hello.dSYM", "--llvm-bin", LLVM, "--arch", arch, *sy("helloSwiftEntry", "helloSwiftEntry"), *sy("[ObjCThing greeting]", "ObjCThing greeting")]))
        if chk["dsymutil produces Core.dSYM"]:
            chk["Core.framework dSYM: UUID match, dwarfdump --verify, symbolication"] = ok(run(f"{cid}-chk-dsym-fw", [*M, "dsym", f"{FW}/Core", f"{C}/Core.dSYM", "--llvm-bin", LLVM, "--arch", arch, *sy("coreAnswer", "coreAnswer")]))
        return dict(ctx=dict(C=C, SC=SC, CC=CC, sdk=sdk, arch=arch, T=T, FW=FW, fwbin=fwbin, exe=exe, DIST=DIST, linkapp=linkapp, fwchk=fwchk, appchk=appchk, itf=itf, inst=inst, mod=mod, fix=fix, lc=lc, dep=dep, sim=sim, p=p, var=var),
                    checks=chk, ok=False, var=var, dep=dep, p=p, facts=facts)

    ids = [(f"{p}-{var}-{'27' if dep == VER else 'legacy'}", p, var, dep) for p, t in PLATS.items() for var in (("arm64",) if p == "macos" else ("device", "sim")) for dep in (VER, t[8])]
    # INIX-314: arm64e device slices (cpusubtype 2, chained fixups) at the 27.0 target; needs the patched linker, so they are skipped without INIX_LLD_ARM64E.
    if LLD_E: ids += [(f"{p}-arm64e-27", p, "arm64e", VER) for p in PLATS if p != "macos"]
    if a.only: ids = [i for i in ids if i[0] in a.only.split(",")]
    def work(i):
        cid, p, var, dep = i; r = build(cid, p, var, dep)
        r["ok"] = bool(r["checks"]) and all(r["checks"].values()); return cid, r
    with cf.ThreadPoolExecutor(a.jobs) as ex:
        for cid, r in ex.map(work, ids):
            cells[cid] = r
            if r["ctx"]:
                c = r["ctx"]; output(f"{cid}-app-exe", c["exe"]); output(f"{cid}-fw", c["fwbin"]); output(f"{cid}-swiftinterface", c["itf"])
                for tag, d in (("app-dwarf", "Hello"), ("fw-dwarf", "Core")):
                    if os.path.exists(f"{c['C']}/{d}.dSYM/Contents/Resources/DWARF/{d}"): output(f"{cid}-{tag}", f"{c['C']}/{d}.dSYM/Contents/Resources/DWARF/{d}")

    # Negative tests (verification and compile) on finished cells.
    M = ["python3", "-I", f"{HERE}/macho.py"]
    for cid, r in cells.items():
        c = r["ctx"]
        if not c: continue
        C = c["C"]
        if c["dep"] == VER and c["var"] in ("device", "arm64"):
            # tamper with the interface: append an undeclared type use; the typecheck must fail
            t = f"{C}/tampered.swiftinterface"; open(t, "w").write(open(c["itf"]).read() + "\npublic func broken() -> NoSuchType\n")
            negative(f"neg-{c['p']}-tampered-swiftinterface", "compile", f"{c['p']}: a .swiftinterface with an undeclared type must fail -typecheck-module-from-interface", f"neg-{cid}-tamper", "cannot find type 'NoSuchType'",
                     [c["SC"][0], "-frontend", "-typecheck-module-from-interface", t, "-module-name", "Core", *c["SC"][1:]])
            # Swift emits the runtime availability call only where the platform needs it (observed: iOS); elsewhere the object has no such reference and the negative does not apply.
            if "__isPlatformVersionAtLeast" in subprocess.run([f"{LLVM}/llvm-nm", "-u", f"{C}/Core.o"], capture_output=True, text=True).stdout: negative(f"neg-{c['p']}-no-compiler-rt", "link", f"{c['p']}: Core.o (uses #available) linked without the compiler-rt shim must fail: the Linux LLVM archive has no Darwin libclang_rt", f"neg-{cid}-no-rt", "undefined symbol: __isPlatformVersionAtLeast",
                     [*c["CC"], "-dynamiclib", "-o", f"{C}/Core-nort", f"{C}/Core.o", f"-L{c['sdk']}/usr/lib/swift", "-framework", "Foundation"])
            wrong = "xros" if c["p"] != "xros" else "ios"
            negative(f"neg-{c['p']}-wrong-platform", "link", f"{c['p']}: app asserted with another platform must be rejected", f"neg-{cid}-platform", f"FAIL LC_BUILD_VERSION platform {wrong}",
                     [*c["appchk"](plat=wrong)])
            negative(f"neg-{c['p']}-sdk26", "link", f"{c['p']}: app asserted with LC_BUILD_VERSION sdk 26.0 must be rejected", f"neg-{cid}-sdk", "FAIL LC_BUILD_VERSION sdk 26.0", [*c["appchk"](sdkv="26.0")])
            other = "dyldinfo" if c["fix"] == "chained" else "chained"
            negative(f"neg-{c['p']}-fixups-kind", "link", f"{c['p']}: asserting the other fixups format ({other}) must be rejected", f"neg-{cid}-fixups", "FAIL LC_DYLD", [*c["appchk"](fx=other)])
            negative(f"neg-{c['p']}-uuid-mismatch", "link", f"{c['p']}: app binary against the framework dSYM must fail the UUID comparison", f"neg-{cid}-uuid", "FAIL UUID of binary equals UUID of dSYM",
                     [*M, "dsym", c["exe"], f"{C}/Core.dSYM", "--llvm-bin", LLVM, "--arch", c["arch"], "--name", "Core"])
            negative(f"neg-{c['p']}-symbolize-wrong-line", "link", f"{c['p']}: symbolication expectation with a wrong line must fail", f"neg-{cid}-symline", "FAIL symbolize",
                     [*M, "dsym", f"{C}/Hello", f"{C}/Hello.dSYM", "--llvm-bin", LLVM, "--arch", c["arch"], "--symbolize", "[ObjCThing greeting]=ObjCThing.m:999"])
        if c["var"] == "arm64e":
            negative(f"neg-{c['p']}-arm64e-asserted-as-arm64", "link", f"{c['p']}: arm64e app asserted as plain arm64 (cpusubtype ALL) must be rejected", f"neg-{cid}-subtype", "FAIL cputype ARM64 subtype ALL",
                     [*c["appchk"](), "--arch", "arm64"])
        if c["dep"] != VER and c["var"] in ("device", "arm64"):
            bad = f"{C}/bad_unguarded.swift"; open(bad, "w").write("import Core\n_ = try rootSize()\n")
            osname = {"ios": "iOS", "tvos": "tvOS", "watchos": "watchOS", "xros": "visionOS", "macos": "macOS"}[c["p"]]
            negative(f"neg-{c['p']}-system-stat-unguarded", "compile", f"{c['p']}: unguarded call of the 27-only rootSize() with deployment target {c['dep']} must be diagnosed", f"neg-{cid}-api27", f"only available in {osname} 27.0",
                     [*c["SC"], "-module-name", "Bad", "-F", f"{C}/dist", "-c", bad, "-o", f"{C}/bad.o"])

    # 10.INIX-939: no universal macOS binary, so no lipo and dsymutil-on-fat check; `lipo` stays an empty record in cells.json.
    lipo = {}
    # Second linker (OSXCross cctools ld64) on the macOS arm64 app: records where ld64 and lld differ.
    ld64 = {}
    m = cells.get("macos-arm64-27", {}).get("ctx")
    if m and os.path.exists(f"{OX}/aarch64-apple-darwin27-ld"):
        o2 = f"{m['C']}/ObjCThing-ld64.o"
        r = run("ld64-objc-compile", [*m["CC"], "-fobjc-arc", "-fmodules", f"-fmodules-cache-path={m['C']}/cmc", "-g", f"-I{m['C']}/gen", "-fno-objc-msgsend-selector-stubs", "-c", f"{src}/ObjCThing.m", "-o", o2])
        cc2 = [x for x in m["CC"] if not x.startswith("--ld-path")] + [f"--ld-path={OX}/aarch64-apple-darwin27-ld"]
        out = f"{m['C']}/Hello-ld64"
        r = run("ld64-app-link", [*cc2, "-o", out, f"{m['C']}/Hello_swift.o", o2, *([] if RT else [f"{m['C']}/rt.o"]), *(["-resource-dir", f"{RES}/clang", f"-L{RES}/macosx"] if RT else []), f"-F{m['C']}/dist", "-framework", "Core", "-framework", "Foundation", f"-L{m['sdk']}/usr/lib/swift", "-rpath", "@executable_path/../Frameworks"])
        ld64 = {"link exit": r.returncode, "error": first_err("ld64-app-link") if r.returncode else ""}
        if r.returncode == 0:
            k = run("ld64-chk-app", ["python3", "-I", f"{HERE}/macho.py", "image", out, "--llvm-bin", LLVM, "--arch", "arm64", "--kind", "exe", "--platform", "macos", "--minos", VER, "--sdk", VER, "--fixups", "chained",
                                     "--rpath", "@executable_path/../Frameworks", "--dylib", "Core.framework/Versions/A/Core", "--dylib", "libobjc", "--dylib", "libswiftCore"])
            ld64["lines"] = [l for l in open(f"{W}/logs/ld64-chk-app.log").read().splitlines() if l.startswith("FAIL")]; ld64["assertions_ok"] = k.returncode == 0

    # Unsupported-flag and format probes on the iOS simulator 27.0 cell (macOS cell for ld64-only formats).
    pr = {}
    i = cells.get("ios-sim-27", {}).get("ctx")
    if i and not a.skip_probes:
        C = i["C"]; P = f"{C}/probe"; os.makedirs(P)
        open(f"{P}/probe.txt", "w").write("probe\n"); open(f"{P}/order.txt", "w").write("_main\n")
        import macho
        def probe(group, tool, flag, argv, effect=None, out=None):
            n = len(probes); cid = f"probe-{group}-{n:03d}"; p = run(cid, argv, timeout=300)
            e = {"group": group, "tool": tool, "flag": flag, "exit": p.returncode, "error": first_err(cid) if p.returncode else "", "cid": cid}
            w = next((l.strip() for l in open(f"{W}/logs/{cid}.log").read().splitlines() if "warning" in l), "")
            if p.returncode == 0 and w: e["warning"] = w[:200]
            if p.returncode == 0 and effect and out:
                m = macho.inspect(out, LLVM); lc = {c["cmd"] for c in m["cmds"]}; secs = {s for c in m["cmds"] for s in c.get("sections", [])}
                e["effect"] = "honoured" if effect(m, lc, secs) else "accepted but ignored"
            probes.append(e)
        has = lambda c: (lambda m, lc, s: c in lc); no = lambda c: (lambda m, lc, s: c not in lc)
        EFFECT = {"-no_adhoc_codesign": no("LC_CODE_SIGNATURE"), "-adhoc_codesign": has("LC_CODE_SIGNATURE"), "-no_fixup_chains": lambda m, lc, s: "LC_DYLD_INFO_ONLY" in lc and "LC_DYLD_CHAINED_FIXUPS" not in lc,
                  "-fixup_chains": has("LC_DYLD_CHAINED_FIXUPS"), "-no_uuid": no("LC_UUID"), "-random_uuid": has("LC_UUID"), "-no_function_starts": no("LC_FUNCTION_STARTS"), "-no_data_in_code_info": no("LC_DATA_IN_CODE"),
                  "-application_extension": lambda m, lc, s: "APP_EXTENSION_SAFE" in m["header"]["flags"], "-sectcreate": lambda m, lc, s: "__probe" in s, "-rename_section": lambda m, lc, s: "__text2" in s,
                  "-no_compact_unwind": lambda m, lc, s: "__unwind_info" not in s, "-needed_framework": has("LC_LOAD_DYLIB"), "-weak_framework": lambda m, lc, s: True}
        lk = lambda x: [*i["linkapp"](i["CC"], x, f"{P}/out")]
        for f in ("-ld_classic", "-no_adhoc_codesign", "-adhoc_codesign", "-dead_strip", "-fixup_chains", "-no_fixup_chains", f"-add_ast_path,{P}/probe.txt", f"-dependency_info,{P}/dep.dat", f"-object_path_lto,{P}/lto.o",
                  f"-order_file,{P}/order.txt", "-bitcode_bundle", "-no_deduplicate", "-reproducible", "-random_uuid", "-no_uuid", "-application_extension", "-ObjC", "-all_load", "-export_dynamic", "-interposable",
                  "-allow_dead_duplicates", f"-sectcreate,__TEXT,__probe,{P}/probe.txt", "-headerpad_max_install_names", "-no_warn_duplicate_libraries", "-oso_prefix,/", "-debug_variant",
                  "-rename_section,__TEXT,__text,__TEXT,__text2", "-segprot,__TEXT,rx,rx", "-pagezero_size,0x4000", "-stack_size,0x100000", f"-map,{P}/map.txt", "-dead_strip_dylibs", "-needed_framework,Foundation",
                  "-weak_framework,Foundation", "-undefined,dynamic_lookup", "-final_output,x", "-mark_dead_strippable_dylib", "-platform_version,ios-simulator,27.0,27.0", "-no_compact_unwind", "-no_function_starts", "-no_data_in_code_info",
                  "-sdk_version,27.0", "-allowable_client,x", "-exported_symbols_list," + P + "/order.txt", "-ignore_optimization_hints"):
            probe("ld", "ld64.lld", "-Wl," + f, lk(["-Wl," + f]), EFFECT.get(f.split(",")[0]), f"{P}/out")
        for f in ("-fsanitize=address", "-fsanitize=undefined", "-fprofile-instr-generate", "--coverage", "-flto=thin", "-fembed-bitcode", "-static", "-nostdlib", "-dynamiclib", "-bundle", "-all_load"):
            probe("ld-driver", "clang (link driver)", f, lk([f]))
        cc = lambda x: [*i["CC"], "-fobjc-arc", "-fmodules", f"-fmodules-cache-path={C}/cmc", f"-I{C}/gen", *x, "-c", f"{src}/ObjCThing.m", "-o", f"{P}/o.o"]
        for f in ("-fembed-bitcode", "-fsanitize=address", "-fsanitize=undefined", "-fsanitize=thread", "-fprofile-instr-generate", "--coverage", "-flto=thin", "-flto", "-gdwarf-4", "-gdwarf-5", "-gmodules", "-fapplication-extension",
                  "-fobjc-weak", "-fno-objc-msgsend-selector-stubs", "-fptrauth-calls", "-fstack-protector-strong", "-ffile-prefix-map=/=/", "-fdebug-prefix-map=/=/", "-gline-tables-only", "-fobjc-runtime=ios-27.0"):
            probe("cc", "clang", f, cc([f]))
        for f in (["-sanitize=address"], ["-sanitize=thread"], ["-profile-generate", "-profile-coverage-mapping"], ["-embed-bitcode"], ["-static-stdlib"], ["-static-executable"], ["-emit-tbd"],
                  ["-explicit-module-build"], ["-cxx-interoperability-mode=default"], ["-strict-concurrency=complete"], ["-package-name", "p"], ["-lto=llvm-thin"], ["-Osize"], ["-whole-module-optimization", "-O"],
                  ["-enable-testing"], ["-debug-info-format=codeview"], ["-gdwarf-types"], ["-index-store-path", f"{P}/idx"], ["-save-optimization-record"], ["-emit-sib"], ["-enable-experimental-feature", "Embedded"],
                  ["-Xfrontend", "-enable-ossa-modules"], ["-Xlinker", "-ld_classic"]):
            probe("swiftc", "swiftc", " ".join(f), [*i["SC"], "-module-name", "Probe", "-language-mode", "6", "-parse-as-library", *f, "-c", f"{src}/Namer.swift", "-o", f"{P}/s.o"])
        for f in (["--flat"], ["--linker", "parallel"], ["--linker", "classic"], ["--num-threads", "2"], ["--minimize"], ["--statistics"], ["--verify"], ["--no-swiftmodule-timestamp"], ["--keep-function-for-static"], ["--symbol-map", f"{P}/probe.txt"], ["--update"], ["--dsym-hint", "x"]):
            probe("dsymutil", "dsymutil", " ".join(f), [f"{LLVM}/dsymutil", *f, f"{C}/Hello", "-o", f"{P}/d{len(probes)}.dSYM"])
        probe("dsymutil", "osxcross dsymutil", "(wrapper binary)", [f"{OX}/aarch64-apple-darwin27-dsymutil", f"{C}/Hello", "-o", f"{P}/d2.dSYM"])
        for f in (["--verify", "--error-display=full"], ["--verify", "--verify-num-threads=2"], ["--statistics"]):
            probe("dwarfdump", "llvm-dwarfdump", " ".join(f), [f"{LLVM}/llvm-dwarfdump", *f, f"{C}/Hello.dSYM"])
        probe("format", "llvm-symbolizer", "--obj=<Mach-O with debug map, no dSYM>", [f"{LLVM}/llvm-symbolizer", f"--obj={C}/Hello", "0x100000dc0"])
        # watchOS arm64_32 and arm64e known limits (INIX-010): one ObjC compile+link each.
        for plat, arch in (("watchos", "arm64_32"), ("ios", "arm64e")):
            sdkn = {"watchos": "WatchOS", "ios": "iPhoneOS"}[plat]; T = f"{arch}-apple-{plat}{VER}"; cc2 = [f"{LLVM}/clang", "-target", T, "-isysroot", sdkp(sdkn), "-mlinker-version=1000", f"--ld-path={os.environ.get('INIX_LLD_ARM64E') or f'{LLVM}/ld64.lld'}" if arch == "arm64e" else f"--ld-path={ld64_lld(LLVM, T)}", *objc_stub_flags(T)]  # INIX-205: the patched arm64e linker (scripts/lld-arm64e/build.sh) when INIX_LLD_ARM64E is set
            o = f"{P}/{arch}.o"; r = run(f"probe-{arch}-compile", [*cc2, "-fobjc-arc", "-c", f"{HERE}/../watch-vision/src/hello_foundation.m", "-o", o])
            if r.returncode == 0: probe("abi", "ld64.lld", f"{T} Objective-C link", [*cc2, o, "-framework", "Foundation", "-o", f"{P}/{arch}.out"])
            else: probes.append({"group": "abi", "tool": "clang", "flag": f"{T} Objective-C compile", "exit": r.returncode, "error": first_err(f"probe-{arch}-compile"), "cid": f"probe-{arch}-compile"})
        probes.append({"group": "format", "tool": "(none)", "flag": ".xcframework create/slice selection", "exit": 127, "error": "no xcodebuild -create-xcframework equivalent exists in the Linux toolchain; the directory layout is plain files (INIX-015 covers it)", "cid": ""})

    # Evidence
    ok_cells = [k for k, c in cells.items() if c["ok"]]
    for k, c in cells.items(): c.pop("ctx", None)
    json.dump({"cells": cells, "lipo": lipo, "ld64": ld64, "probes": probes}, open(f"{W}/cells.json", "w"), indent=1)
    rel_inputs = []
    inspect_json = json.load(open(f"{DL}/xcode-27-cirrus/inspect.json")); manifest = f"{DL}/xcode-27-cirrus/manifest.json"
    names = sorted({n for p in PLATS.values() for n in p[:2] if n})
    for n in names:
        rel_inputs.append({"id": f"{n.lower()}-sdk-{VER}", "kind": "sdk", "sha256": next(e["tree_sha256"] for e in inspect_json if e["sdk"].startswith(n + ".platform")), "produced_on": "linux-x86_64",
                           "provenance": {"origin": f"Xcode 27.1 (27A9275) {n}.sdk extracted on Linux from the THIRD-PARTY Cirrus Labs tart image ghcr.io/cirruslabs/macos-tahoe-xcode:27.1 (docs/research/inix-006-sdk-extraction.md section 7); sha256 is the SDK tree hash from inspect.json; trust rests on the image digest, no Apple signature was checked",
                                          "retrieved_utc": "2026-10-17T00:00:00Z", "authenticated": False, "archive_sha256": sha(manifest)}})
    rel_inputs.append({"id": "inix-011-sources", "kind": "source", "sha256": hashlib.sha256("".join(sha(f"{src}/{x}") for x in sorted(os.listdir(src))).encode()).hexdigest(), "produced_on": "linux-x86_64",
                       "provenance": {"origin": "scripts/metadata/src in this repository", "retrieved_utc": now(), "authenticated": False}})
    if RT:
        h = hashlib.sha256()
        for r, _, fs in sorted(os.walk(RT)):
            for f in sorted(fs): h.update(os.path.relpath(f"{r}/{f}", RT).encode() + bytes.fromhex(sha(f"{r}/{f}")))
        rel_inputs.append({"id": "darwin-rt-install-tree", "kind": "dependency", "sha256": h.hexdigest(), "produced_on": "linux-x86_64",
                           "provenance": {"origin": "scripts/compilerrt build of swiftlang/llvm-project and swiftlang/swift swift-6.4.1-RELEASE (INIX-090); sha256 over relative paths and file hashes of the install tree", "retrieved_utc": now(), "authenticated": False}})
    def tool(name, argv, path):
        q = subprocess.run(argv, capture_output=True, text=True, env=env); return {"name": name, "version": ((q.stdout or q.stderr).strip().splitlines() or ["?"])[0].strip(), "sha256": sha(os.path.realpath(path))}
    git = lambda *x: subprocess.run(["git", "-C", REPO, *x], capture_output=True, text=True).stdout.strip()
    tools = [tool("clang-llvm-23.1.3", [f"{LLVM}/clang", "--version"], f"{LLVM}/clang"), tool("ld64.lld-23.1.3", [f"{LLVM}/ld64.lld", "--version"], f"{LLVM}/ld64.lld"), tool("swiftc-6.4.1", [f"{SW}/bin/swiftc", "--version"], f"{SW}/bin/swiftc"),
             tool("dsymutil-23.1.3", [f"{LLVM}/dsymutil", "--version"], f"{LLVM}/dsymutil"), tool("llvm-dwarfdump-23.1.3", [f"{LLVM}/llvm-dwarfdump", "--version"], f"{LLVM}/llvm-dwarfdump"),
             tool("llvm-symbolizer-23.1.3", [f"{LLVM}/llvm-symbolizer", "--version"], f"{LLVM}/llvm-symbolizer"), tool("llvm-objdump-23.1.3", [f"{LLVM}/llvm-objdump", "--version"], f"{LLVM}/llvm-objdump"),
             tool("llvm-lipo-23.1.3", [f"{LLVM}/llvm-lipo", "--version"], f"{LLVM}/llvm-lipo"), tool("llvm-nm-23.1.3", [f"{LLVM}/llvm-nm", "--version"], f"{LLVM}/llvm-nm")]
    if os.environ.get("INIX_LLD_ARM64E"): tools.append(tool("ld64.lld-23.1.3-arm64e-patched", [os.environ["INIX_LLD_ARM64E"], "--version"], os.environ["INIX_LLD_ARM64E"]))  # INIX-209
    if os.path.exists(f"{OX}/aarch64-apple-darwin27-ld"): tools.append(tool("osxcross-ld64", [f"{OX}/aarch64-apple-darwin27-ld", "-v"], f"{OX}/aarch64-apple-darwin27-ld"))
    plat_ok = {p: all(cells[k]["ok"] for k in cells if k.startswith(p + "-")) and any(k.startswith(p + "-") for k in cells) for p in PLATS}
    S = lambda ok, c, o, why: {"status": "pass", "command_ids": c, "output_ids": o} if ok else {"status": "fail", "command_ids": [], "output_ids": [], "reason": why}
    nr = lambda why, s="not_run": {"status": s, "command_ids": [], "output_ids": [], "reason": why}
    allok = bool(cells) and all(c["ok"] for c in cells.values()); cid_of = lambda suf: [c["id"] for c in cmds if c["id"].endswith(suf) and c["exit_code"] == 0 and c["id"][:-len(suf)] in ok_cells]
    plat_names = {"ios": "iOS", "tvos": "tvOS", "watchos": "watchOS", "xros": "visionOS", "macos": "macOS"}
    ev = {"schema_version": "evidence-v1", "investigation_id": a.investigation, "created_utc": now(), "host": {"os": "Linux", "arch": "x86_64", "kernel": platform.release(), "apple_build_execution": False},
          "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain"))}, "tools": tools, "inputs": rel_inputs, "commands": cmds, "outputs": outs,
          "stages": {"source_inspection": nr("this investigation builds; no source-only claim is made"),
                     "compile": S(allok, cid_of("-core-compile") + cid_of("-app-swift") + cid_of("-app-objc"), [o["id"] for o in outs if o["id"].endswith("-app-exe")], "a cell failed: " + ", ".join(k for k, c in cells.items() if not c["ok"])),
                     "link": S(allok, cid_of("-core-link") + cid_of("-app-link") + cid_of("-chk-app") + cid_of("-chk-fw"), [o["id"] for o in outs if o["id"].endswith(("-app-exe", "-fw"))], "a cell failed: " + ", ".join(k for k, c in cells.items() if not c["ok"])),
                     "resource_processing": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "Info.plist files are written by the harness; no asset catalogue, storyboard or model"},
                     "packaging": S(allok, cid_of("-chk-app"), [o["id"] for o in outs if o["id"].endswith("-app-exe")], "a cell failed: " + ", ".join(k for k, c in cells.items() if not c["ok"])),
                     "signing": nr("only the linker's own ad-hoc, linker-signed code signature is asserted; no certificate or entitlements"),
                     "runtime": nr("no Apple device, simulator or hardware host; nothing was executed", "unverified"), "distribution": nr("no distribution identity or service used", "unverified")},
          "negative_tests": [{"id": i, "stage": st, "description": d, "command_id": c, "expected_failure": e or "non-zero exit", "result": "pass" if ok else "fail"} for i, st, d, c, e, ok in neg],
          "coverage": [{"csv_id": "system-stat", "platform": plat_names[p], "assertion": x, "result": ("pass" if plat_ok[p] else "fail") if x != "runtime" else "not_run"} for p in PLATS for x in ("compile", "link", "package", "runtime")],
          "conclusion": {"result": "partial", "statement": ""}}
    bad = [k for k, c in cells.items() if not c["ok"]]
    fails = {k: [x for x, v in c["checks"].items() if not v] for k, c in cells.items() if not c["ok"]}
    ev["conclusion"]["statement"] = (f"{len(ok_cells)}/{len(cells)} cells (platform, variant, deployment target) pass every assertion; failing: {fails or 'none'}. Per platform: {plat_ok}. "
        f"Negative tests passing {sum(1 for n in neg if n[5])}/{len(neg)}. {len(probes)} flag and format probes summarised in the research note. Nothing was executed on Apple hardware: runtime, real signing and distribution are not demonstrated."
        + (" Re-run of the INIX-011 matrix with the Darwin compiler-rt and libswiftCompatibility libraries of INIX-090 overlaid on the resource directory: rt_shim.c and -runtime-compatibility-version none were not used." if RT else ""))
    json.dump(ev, open(a.out, "w"), indent=1); open(a.out, "a").write("\n")
    if a.schema:
        import jsonschema; jsonschema.Draft202012Validator(json.load(open(a.schema))).validate(ev); print("schema ok")
    for k, c in cells.items(): print(k, "OK" if c["ok"] else f"FAIL {[x for x, v in c['checks'].items() if not v]}")
    print("negatives:", [(n[0], n[5]) for n in neg]); print("lipo:", lipo); print("ld64:", ld64)

if __name__ == "__main__": main()
