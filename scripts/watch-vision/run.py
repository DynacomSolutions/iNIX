#!/usr/bin/env python3
"""INIX-010: link minimal C, Objective-C and Swift executables (plus unsigned app bundles) for watchOS and visionOS, device and simulator, on Linux.

  systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M nice ionice -c3 \
    python3 -I scripts/watch-vision/run.py --data DATA --work WORK --repo REPO --out docs/research/evidence/inix-010-evidence.json --schema schemas/evidence-v1.schema.json

Two linkers per cell: "lld" (clang + ld64.lld, the xtool layout) and "ld64" (OSXCross cctools ld64, built by INIX-008). Nothing is executed on Apple hardware.
Reuses macos-cross' minimal Swift resource directory (INIX-008) and the -isysroot link rule of ios-xtool (INIX-007). Nothing is written into DATA/downloads.
"""
import argparse, hashlib, json, os, platform, plistlib, shutil, subprocess, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), "scripts/lib"))
import verify  # noqa: E402
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), "scripts/sdk"))
import xcode_images  # noqa: E402
from objc_stubs import objc_stub_flags  # noqa: E402

VER = "27.0"
PLATS = {  # id -> sdk dir, triple os, triple suffix, LC_BUILD_VERSION platform, CFBundleSupportedPlatforms, UIDeviceFamily, archs the SDK ships (SDKSettings.json Archs, minus armv7k/i386 noted in the doc), framework cell
    "watchos": ("WatchOS", "watchos", "", "watchos", "WatchOS", 4, ["arm64_32", "arm64", "arm64e"], ("hello_watchkit.m", "WatchKit")),
    "watchsim": ("WatchSimulator", "watchos", "-simulator", "watchossimulator", "WatchSimulator", 4, ["arm64"], ("hello_watchkit.m", "WatchKit")),   # 10.INIX-942: no x86_64 simulator
    "xros": ("XROS", "xros", "", "xros", "XROS", 7, ["arm64", "arm64e"], ("hello_uikit.m", "UIKit")),
    "xrsim": ("XRSimulator", "xros", "-simulator", "xrsimulator", "XRSimulator", 7, ["arm64"], ("hello_uikit.m", "UIKit")),
}
LANGS = {  # id -> (source, frameworks, expected dylib substrings)
    "c": ("hello.c", [], ["libSystem"]),
    "objc": ("hello_foundation.m", ["Foundation"], ["libSystem", "Foundation.framework", "libobjc"]),
    "swift": ("hello_foundation.swift", ["Foundation"], ["libSystem", "Foundation.framework", "libswiftCore"]),
    "framework": (None, [], ["libSystem", "libobjc"]),  # WatchKit on watchOS, UIKit on visionOS
    "swiftui": ("hello_swiftui.swift", ["SwiftUI"], ["libSystem", "SwiftUI.framework", "libswiftCore"]),
}
sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
now = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

def main():
    ap = argparse.ArgumentParser()
    for n in ("data", "work", "repo", "out"): ap.add_argument("--" + n, required=True)
    ap.add_argument("--schema"); ap.add_argument("--only", help="comma-separated platform ids (debugging)"); ap.add_argument("--skip-xtool-gap", action="store_true"); a = ap.parse_args()
    D, W = a.data, a.work; src = os.path.join(a.repo, "scripts/watch-vision/src"); DL = f"{D}/downloads"
    SDKS = f"{DL}/xcode-27-cirrus/sdks"; sdkpath = lambda n: f"{SDKS}/{n}.platform/Developer/SDKs/{n}{VER}.sdk"
    LLVM = f"{DL}/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"; SWROOT = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr"
    OX = f"{D}/scratch/20261017-inix-008/osxcross-target/bin"; XTOOL = f"{DL}/xtool-1.22.2/squashfs-root/AppRun"
    LLD_E = os.environ.get("INIX_LLD_ARM64E")  # INIX-205: patched ld64.lld (scripts/lld-arm64e/build.sh) for arm64e; stock lld cannot link arm64e Objective-C
    env = dict(os.environ, LD_LIBRARY_PATH=f"{DL}/swift-6.4.1/usr/lib/x86_64-linux-gnu")
    shutil.rmtree(W, ignore_errors=True); os.makedirs(f"{W}/logs"); os.makedirs(f"{W}/out")
    scrub = lambda s: s.replace(D, "$DATA").replace(W, "$WORK").replace(a.repo, "$REPO").replace(os.path.expanduser("~"), "$HOME")
    cmds, outs, cells, neg = [], [], {}, []
    def run(cid, argv, timeout=900, **kw):
        t = now(); t0 = time.time()
        try: p = subprocess.run(argv, capture_output=True, text=True, env=env, timeout=timeout, **kw)
        except subprocess.TimeoutExpired: p = subprocess.CompletedProcess(argv, 124, "", "timeout")
        log = scrub(p.stdout + p.stderr); open(f"{W}/logs/{cid}.log", "w").write(log)
        cmds.append({"id": cid, "argv": [scrub(x) for x in argv], "exit_code": p.returncode, "started_utc": t, "log_sha256": hashlib.sha256(log.encode()).hexdigest(), "log_sanitised": True})
        print(f"{cid}: exit {p.returncode} ({time.time() - t0:.0f}s)", flush=True); return p
    def output(oid, path): outs.append({"id": oid, "path": os.path.relpath(path, W), "sha256": sha(path)})
    tgt = lambda p, arch: f"{arch}-apple-{PLATS[p][1]}{VER}{PLATS[p][2]}"
    abi = lambda arch: [f"-DEXPECT_PTR={4 if arch == 'arm64_32' else 8}"] + (["-DEXPECT_PTRAUTH=1"] if arch == "arm64e" else [])
    def cc(tc, p, arch, sdk=None):
        ldp = f"--ld-path={LLD_E if arch == 'arm64e' and LLD_E else f'{LLVM}/ld64.lld'}" if tc == "lld" else f"--ld-path={OX}/aarch64-apple-darwin27-ld"
        return [f"{LLVM}/clang", "-target", tgt(p, arch), "-isysroot", sdk or sdkpath(PLATS[p][0]), "-mlinker-version=1000", ldp, *objc_stub_flags(arch)]
    # Minimal Swift resource dir from INIX-008 (see scripts/macos-cross/run.py): the Linux toolchain's lib/swift minus Darwin-shadowing modules, plus the SwiftShims modulemap.
    RES = f"{W}/swift-res/lib/swift"; os.makedirs(RES)
    for e in os.listdir(f"{SWROOT}/lib/swift"):
        if e not in ("CoreFoundation", "Block", "dispatch", "os", "_FoundationCShims", "_foundation_unicode"): os.symlink(f"{SWROOT}/lib/swift/{e}", f"{RES}/{e}")
    open(f"{RES}/module.modulemap", "w").write(open(f"{SWROOT}/lib/swift/shims/module.modulemap").read().replace('header "', 'header "shims/'))
    def swiftc(p, arch, sdk=None, target=None):
        return [f"{SWROOT}/bin/swiftc", "-target", target or tgt(p, arch), "-sdk", sdk or sdkpath(PLATS[p][0]), "-resource-dir", RES, "-Xcc", "-isystem", "-Xcc", f"{SWROOT}/lib/swift/clang/include",
                "-module-cache-path", f"{W}/mc-{p}-{arch}", "-Xcc", f"-fmodules-cache-path={W}/cmc-{p}-{arch}"]
    plats = a.only.split(",") if a.only else list(PLATS)
    for p in plats:
        sdk = sdkpath(PLATS[p][0]); fw_src, fw_name = PLATS[p][7]
        for arch in PLATS[p][6]:
            for tc in ("lld", "ld64"):
                for lang, (s, fws, want) in LANGS.items():
                    if tc == "ld64" and lang in ("framework", "swiftui"): continue
                    cid = f"{tc}-{p}-{arch}-{lang}"; o = f"{W}/out/{cid}.o"; exe = f"{W}/out/{cid}"
                    if lang == "framework": s, fws, want = fw_src, ["Foundation", fw_name], want + ["Foundation.framework", f"{fw_name}.framework"]
                    flags = [x for f in fws for x in ("-framework", f)]
                    if lang == "swiftui" and not cells.get(f"lld-{p}-{arch}-swift", {}).get("compile"): continue  # SwiftUI only after plain Swift compiled
                    if s.endswith(".swift"):
                        c = run(cid + "-compile", [*swiftc(p, arch), "-c", f"{src}/{s}", "-o", o])
                        link = lambda: run(cid + "-link", [*cc(tc, p, arch), o, f"-L{sdk}/usr/lib/swift", *flags, "-o", exe])
                    else:
                        c = run(cid + "-compile", [*cc(tc, p, arch), *abi(arch), *(["-fno-objc-msgsend-selector-stubs"] if tc == "ld64" and arch != "arm64_32" else []), "-c", f"{src}/{s}", "-o", o])  # cctools ld64 cannot synthesise objc_msgSend$sel stubs; lld can
                        link = lambda: run(cid + "-link", [*cc(tc, p, arch), o, *flags, "-o", exe])
                    cell = {"compile": c.returncode == 0, "link": False, "checks": {}}
                    if cell["compile"]:
                        l = link(); cell["link"] = l.returncode == 0 and os.path.exists(exe)
                    if cell["link"]:
                        output(cid, exe)
                        m = verify.inspect(exe, LLVM); cell["checks"] = verify.check(m, arch, PLATS[p][3], VER, VER, want); cell["macho"] = m
                    cell["ok"] = cell["compile"] and cell["link"] and bool(cell["checks"]) and all(cell["checks"].values())
                    cells[cid] = cell
    # Unsigned app bundles: the Objective-C executable of each platform's first arch that passed with lld.
    bundles = {}
    for p in plats:
        arch = next((x for x in PLATS[p][6] if cells.get(f"lld-{p}-{x}-objc", {}).get("ok")), None)
        if not arch: continue
        d = f"{W}/bundles/{p}/Hello.app"; os.makedirs(d); shutil.copy(f"{W}/out/lld-{p}-{arch}-objc", f"{d}/Hello")
        info = {"CFBundleExecutable": "Hello", "CFBundleIdentifier": "uk.co.dynacom.inix.hello", "CFBundleName": "Hello", "CFBundlePackageType": "APPL", "CFBundleVersion": "1", "CFBundleShortVersionString": "1.0",
                "CFBundleSupportedPlatforms": [PLATS[p][4]], "MinimumOSVersion": VER, "UIDeviceFamily": [PLATS[p][5]], "DTPlatformName": PLATS[p][4].lower(), "DTSDKName": f"{PLATS[p][4].lower()}{VER}", "DTPlatformVersion": VER}
        if PLATS[p][1] == "watchos": info.update({"WKApplication": True, "WKWatchOnly": True})
        plistlib.dump(info, open(f"{d}/Info.plist", "wb"), fmt=plistlib.FMT_XML)
        bundles[p] = (arch, d); output(f"bundle-{p}-exe", f"{d}/Hello"); output(f"bundle-{p}-plist", f"{d}/Info.plist")
    V = ["python3", "-I", f"{HERE}/verify.py"]
    vbase = lambda p, arch, d: [*V, f"{d}/Hello", "--llvm-bin", LLVM, "--arch", arch, "--platform", PLATS[p][3], "--minos", VER, "--sdk", VER, "--dylib", "libSystem", "--plist", f"{d}/Info.plist", "--bundle-id", "uk.co.dynacom.inix.hello", "--supported-platform", PLATS[p][4]]
    bundle_ok = {}
    for p, (arch, d) in bundles.items(): bundle_ok[p] = run(f"verify-bundle-{p}", vbase(p, arch, d)).returncode == 0
    def negative(nid, stage, desc, cid, expect_text, argv, **kw):
        p = run(cid, argv, **kw); log = open(f"{W}/logs/{cid}.log").read()
        ok = p.returncode != 0 and (not expect_text or expect_text in log)
        neg.append((nid, stage, desc, cid, expect_text, ok))
    # Negative tests. Compile/link negatives must fail with the quoted diagnostic; verify negatives must exit 1.
    f = lambda nid, st, d, cid, t, argv: negative(nid, st, d, cid, t, argv)
    if "watchsim" in plats and "xrsim" in plats:
        f("neg-watchos-webkit-objc", "compile", "Objective-C import of WebKit (iOS and visionOS only) on the watchOS SDK must fail", "neg-watchos-webkit-objc", "'WebKit/WebKit.h' file not found",
          [*cc("lld", "watchsim", "arm64"), "-c", f"{src}/bad_webkit.m", "-o", f"{W}/out/neg1.o"])
        f("neg-watchos-webkit-swift", "compile", "Swift import WebKit on the watchOS SDK must fail", "neg-watchos-webkit-swift", "no such module 'WebKit'",
          [*swiftc("watchsim", "arm64"), "-c", f"{src}/bad_webkit.swift", "-o", f"{W}/out/neg2.o"])
        f("neg-visionos-watchkit", "compile", "Objective-C import of WatchKit on the visionOS SDK must fail", "neg-visionos-watchkit", "'WatchKit/WatchKit.h' file not found",
          [*cc("lld", "xrsim", "arm64"), "-c", f"{src}/bad_watchkit.m", "-o", f"{W}/out/neg3.o"])
        f("neg-visionos-coretelephony", "compile", "Objective-C import of CoreTelephony (iOS only) on the visionOS SDK must fail", "neg-visionos-coretelephony", "file not found",
          [*cc("lld", "xrsim", "arm64"), "-c", f"{src}/bad_coretelephony.m", "-o", f"{W}/out/neg4.o"])
        f("neg-watchos-future-availability", "compile", "Swift call to an API available from watchOS 99 on the watchOS target must be diagnosed", "neg-watchos-future-availability", "only available in watchOS 99.0",
          [*swiftc("watchsim", "arm64"), "-c", f"{src}/bad_future_api.swift", "-o", f"{W}/out/neg5.o"])
        # wrong-platform and wrong-variant SDKs: the object compiles (C needs no SDK headers), so the failure must come from linking.
        o = f"{W}/out/lld-watchsim-arm64-c.o"; ph = sdkpath("iPhoneOS"); ws = sdkpath("WatchSimulator")
        for nid, p_, arch, sdk_, desc in (("neg-sdk-watchos-triple-iphoneos-sdk", "watchos", "arm64", ph, "watchOS triple linked against the iPhoneOS SDK"),
                                         ("neg-sdk-xros-triple-watchos-sdk", "xros", "arm64", sdkpath("WatchOS"), "xros triple linked against the WatchOS SDK"),
                                         ("neg-sdk-watchos-device-triple-watchsim-sdk", "watchos", "arm64", ws, "watchOS device triple linked against the WatchSimulator SDK"),
                                         ("neg-sdk-xrsim-triple-xros-sdk", "xrsim", "arm64", sdkpath("XROS"), "xrsimulator triple linked against the device XROS SDK")):
            oc = f"{W}/out/{nid}.o"; run(nid + "-compile", [*cc("lld", p_, arch, sdk_), *abi(arch), "-c", f"{src}/hello.c", "-o", oc])
            f(nid, "link", f"{desc} must fail", nid, "", [*cc("lld", p_, arch, sdk_), oc, "-o", f"{W}/out/{nid}"])
        oc = f"{W}/out/neg-arch32.o"; run("neg-arch32-compile", [*cc("lld", "watchsim", "arm64_32"), "-DEXPECT_PTR=4", "-c", f"{src}/hello.c", "-o", oc])
        f("neg-arch-arm64_32-in-watch-simulator-sdk", "link", "arm64_32 object (compiles anywhere) linked with the -simulator triple and the WatchSimulator SDK (no arm64_32 slice) must fail", "neg-arch32-link", "", [*cc("lld", "watchsim", "arm64_32"), oc, "-o", f"{W}/out/neg-arch32"])
        f("neg-ilp32-assert-on-arm64", "compile", "hello.c with EXPECT_PTR=4 on an LP64 arm64 target must fail the static assertion", "neg-ptrwidth", "pointer width",
          [*cc("lld", "watchsim", "arm64"), "-DEXPECT_PTR=4", "-c", f"{src}/hello.c", "-o", f"{W}/out/neg7.o"])
        f("neg-ptrauth-assert-on-arm64", "compile", "hello.c with EXPECT_PTRAUTH on plain arm64 must fail the static assertion", "neg-ptrauth", "must enable pointer authentication",
          [*cc("lld", "watchsim", "arm64"), "-DEXPECT_PTR=8", "-DEXPECT_PTRAUTH=1", "-c", f"{src}/hello.c", "-o", f"{W}/out/neg8.o"])
    for p, (arch, d) in bundles.items():
        wrong = {"watchos": "xros", "watchsim": "xrsim", "xros": "watchos", "xrsim": "watchsim"}[p]
        v = vbase(p, arch, d); v[v.index("--platform") + 1] = PLATS[wrong][3]
        f(f"neg-verify-{p}-wrong-platform", "link", f"verify.py must reject the {p} bundle when told it is {PLATS[wrong][3]}", f"neg-verify-{p}-platform", "FAIL LC_BUILD_VERSION platform", v)
        v = vbase(p, arch, d); v[v.index("--sdk") + 1] = "26.0"
        f(f"neg-verify-{p}-sdk26", "link", f"verify.py must reject the {p} bundle when told sdk 26.0", f"neg-verify-{p}-sdk", "FAIL LC_BUILD_VERSION sdk 26.0", v)
    # xtool gap probe: does `xtool sdk build` emit watch or visionOS triples when those platforms are present? (build only, never installs)
    gap = None
    if not a.skip_xtool_gap:
        X = f"{W}/xtool-xcode"; os.makedirs(f"{X}/Contents/Developer/Platforms")
        for n in ("WatchOS", "WatchSimulator", "XROS", "XRSimulator", "iPhoneOS", "iPhoneSimulator", "MacOSX"):
            shutil.copytree(f"{SDKS}/{n}.platform", f"{X}/Contents/Developer/Platforms/{n}.platform", symlinks=True)
        os.symlink(f"{xcode_images.tree('xcode-disk-26', DL)}/Xcode.app/Contents/Developer/Toolchains", f"{X}/Contents/Developer/Toolchains")
        xp = run("xtool-sdk-build-all-platforms", [XTOOL, "sdk", "build", X, f"{W}/xtool-sdk", "--arch", "x86_64"], timeout=1800)
        js = [os.path.join(r, "swift-sdk.json") for r, _, fs in os.walk(f"{W}/xtool-sdk") if "swift-sdk.json" in fs]
        gap = {"exit": xp.returncode, "triples": sorted(json.load(open(js[0]))["targetTriples"]) if js else [], "platform_dirs": sorted(os.listdir(next(r for r, ds, _ in os.walk(f"{W}/xtool-sdk") if "Platforms" in r.split("/")[-1:] or any(x.endswith(".platform") for x in ds)))) if js else []}
        shutil.rmtree(X, ignore_errors=True)
    # evidence
    ok_ids = lambda tc: [k for k, c in cells.items() if k.startswith(tc + "-") and c["ok"]]
    first = lambda p, lang: next((x for x in PLATS[p][6] if cells.get(f"lld-{p}-{x}-{lang}", {}).get("ok")), None)
    plat_ok = {p: all(first(p, l) for l in ("c", "objc", "swift")) for p in plats}
    S = lambda ok, c, o, why: {"status": "pass", "command_ids": c, "output_ids": o} if ok else {"status": "fail", "command_ids": [], "output_ids": [], "reason": why}
    pass_exes = [o["id"] for o in outs if o["id"] in cells and cells[o["id"]]["ok"]]
    bad = sorted(k for k, c in cells.items() if not c["ok"])
    na = lambda why: {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": why}
    nr = lambda why, s="not_run": {"status": s, "command_ids": [], "output_ids": [], "reason": why}
    def tool(name, argv, path):
        q = subprocess.run(argv, capture_output=True, text=True, env=env); return {"name": name, "version": (q.stdout or q.stderr).splitlines()[0].strip(), "sha256": sha(path)}
    inspect_json = json.load(open(f"{DL}/xcode-27-cirrus/inspect.json")); manifest = f"{DL}/xcode-27-cirrus/manifest.json"
    inputs = [{"id": f"{n.lower()}-sdk-{VER}", "kind": "sdk", "sha256": next(e["tree_sha256"] for e in inspect_json if e["sdk"].startswith(n + ".platform")), "produced_on": "linux-x86_64",
               "provenance": {"origin": f"Xcode 27.0 (27A266a) {n}.sdk extracted on Linux from the THIRD-PARTY Cirrus Labs tart image ghcr.io/cirruslabs/macos-tahoe-xcode:27 (docs/research/inix-006-sdk-extraction.md section 7); sha256 is the SDK tree hash from inspect.json; trust rests on the image digest, no Apple signature was checked",
                              "retrieved_utc": "2026-10-17T00:00:00Z", "authenticated": False, "archive_sha256": sha(manifest)}} for n in ("WatchOS", "WatchSimulator", "XROS", "XRSimulator", "iPhoneOS")]
    inputs.append({"id": "inix-010-sources", "kind": "source", "sha256": hashlib.sha256("".join(sha(f"{src}/{x}") for x in sorted(os.listdir(src))).encode()).hexdigest(), "produced_on": "linux-x86_64",
                   "provenance": {"origin": "scripts/watch-vision/src in this repository", "retrieved_utc": now(), "authenticated": False}})
    inputs.append({"id": "osxcross-27d21e4-ld64", "kind": "toolchain", "sha256": sha(f"{DL}/osxcross-27d21e4/tarballs/MacOSX27.0.sdk.tar.gz"), "produced_on": "linux-x86_64",
                   "provenance": {"origin": "OSXCross commit 27d21e4977c9751d01199c7a226a6faf494c3dd9 built in INIX-008 (cctools ld64 used as second linker); sha256 is its SDK tarball", "retrieved_utc": "2026-10-17T00:00:00Z", "authenticated": False}})
    ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-010", "created_utc": now(),
          "host": {"os": "Linux", "arch": "x86_64", "kernel": platform.release(), "apple_build_execution": False},
          "source": {"repository": "DynacomSolutions/iNIX", "revision": subprocess.run(["git", "-C", a.repo, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip(),
                     "dirty": bool(subprocess.run(["git", "-C", a.repo, "status", "--porcelain"], capture_output=True, text=True).stdout.strip())},
          "tools": [tool("clang-llvm-23.1.3", [f"{LLVM}/clang", "--version"], f"{LLVM}/clang"), tool("ld64.lld-23.1.3", [f"{LLVM}/ld64.lld", "--version"], f"{LLVM}/ld64.lld"), *([tool("ld64.lld-23.1.3-arm64e-patched", [LLD_E, "--version"], LLD_E)] if LLD_E else []),
                    tool("swiftc-6.4.1", [f"{SWROOT}/bin/swiftc", "--version"], f"{SWROOT}/bin/swiftc"), tool("xtool-1.22.2", [XTOOL, "--version"], f"{DL}/xtool-1.22.2/xtool-x86_64.AppImage"),
                    tool("osxcross-ld64", [f"{OX}/aarch64-apple-darwin27-ld", "-v"], os.path.realpath(f"{OX}/aarch64-apple-darwin27-ld")), tool("llvm-readobj-23.1.3", [f"{LLVM}/llvm-readobj", "--version"], f"{LLVM}/llvm-readobj")],
          "inputs": inputs, "commands": cmds, "outputs": outs,
          "stages": {"source_inspection": nr("this investigation builds; no source-only claim is made"),
                     "compile": S(plat_ok and all(plat_ok.values()), [c["id"] for c in cmds if c["id"].endswith("-compile") and c["id"].rsplit("-compile", 1)[0] in cells and cells[c["id"].rsplit("-compile", 1)[0]]["compile"]], pass_exes, "a platform lacks a passing C, Objective-C and Swift lld cell: " + str({k: v for k, v in plat_ok.items() if not v})),
                     "link": S(plat_ok and all(plat_ok.values()), [c["id"] for c in cmds if c["id"].endswith("-link") and c["id"].rsplit("-link", 1)[0] in cells and cells[c["id"].rsplit("-link", 1)[0]]["ok"]], pass_exes, "a platform lacks a passing C, Objective-C and Swift lld cell: " + str({k: v for k, v in plat_ok.items() if not v})),
                     "resource_processing": na("executables and Info.plist only; no asset catalogues, storyboards or models"),
                     "packaging": S(bool(bundle_ok) and all(bundle_ok.values()), [f"verify-bundle-{p}" for p in bundle_ok], [o["id"] for o in outs if o["id"].startswith("bundle-")], "a minimal bundle failed verification"),
                     "signing": nr("no signing attempted; bundles are unsigned"),
                     "runtime": nr("no Apple device, simulator or hardware host available; no output was executed", "unverified"),
                     "distribution": nr("no distribution identity or service used", "unverified")},
          "negative_tests": [{"id": i, "stage": st, "description": d, "command_id": c, "expected_failure": e or "non-zero exit", "result": "pass" if ok else "fail"} for i, st, d, c, e, ok in neg],
          "coverage": [], "conclusion": {"result": "partial", "statement": ""}}
    ev["conclusion"]["statement"] = (f"{len(ok_ids('lld'))}/{len([k for k in cells if k.startswith('lld-')])} lld cells and {len(ok_ids('ld64'))}/{len([k for k in cells if k.startswith('ld64-')])} ld64 cells compile, link and pass Mach-O inspection (cputype, cpusubtype, LC_BUILD_VERSION platform, minos 27.0, sdk 27.0, dylibs). "
        f"Cells not fully passing: {', '.join(bad) or 'none'}. Platforms with a passing C, Objective-C and Swift lld cell: {plat_ok}. xtool sdk build with the watch and vision platforms present: {gap}. Nothing was executed: runtime, signing and distribution are not demonstrated.")
    json.dump(ev, open(a.out, "w"), indent=1); open(a.out, "a").write("\n"); json.dump(cells, open(f"{W}/cells.json", "w"), indent=1)
    if a.schema:
        import jsonschema; jsonschema.Draft202012Validator(json.load(open(a.schema))).validate(ev); print("schema ok")
    for k, c in cells.items(): print(k, "OK" if c["ok"] else f"FAIL compile={c['compile']} link={c['link']} bad={[x for x, v in c['checks'].items() if not v]}")
    print("negatives:", [(n[0], n[5]) for n in neg]); print("bundles:", bundle_ok); print("xtool gap:", gap)

if __name__ == "__main__": main()
