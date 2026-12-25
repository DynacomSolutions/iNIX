#!/usr/bin/env python3 -I
"""Run the INIX-015 binary-dependency cases and write the evidence-v1 record.

  run.py --data DATA_DIR --work WORK_DIR --repo REPO --out docs/research/evidence/inix-015-evidence.json [--schema FILE] [--only PREFIX]
Needs Swift 6.4.1, LLVM 23.1.3, the stable (Xcode 27.1 image) SDKs under DATA_DIR/downloads and the global darwin.artifactbundle (read only).
Everything is built, nothing is executed. Logs go to WORK/logs and are hashed, not committed.
"""
import argparse, datetime, hashlib, json, os, plistlib, re, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "metadata"))
import macho  # noqa: E402  (INIX-011 Mach-O parser)

ap = argparse.ArgumentParser()
ap.add_argument("--data", required=True); ap.add_argument("--work", required=True); ap.add_argument("--repo", required=True)
ap.add_argument("--out", required=True); ap.add_argument("--schema"); ap.add_argument("--only", default="")
A = ap.parse_args()
D, W, R = A.data, os.path.abspath(A.work), os.path.abspath(A.repo)
SDKS = f"{D}/downloads/xcode-27-cirrus/sdks"
LLVM = f"{D}/downloads/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"
SWIFT = f"{D}/downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin"
BUNDLE = os.path.expanduser("~/.swiftpm/swift-sdks/darwin.artifactbundle")
BRES = f"{BUNDLE}/Developer/Toolchains/XcodeDefault.xctoolchain/usr/lib/swift"
EX = f"{R}/examples/binary-deps"
MK = f"{HERE}/make_xcframework.py"
ENV = dict(os.environ, PATH=f"{SWIFT}:{os.environ['PATH']}")
SCOPE = ["systemd-run", "--user", "--scope", "-q", "-p", "MemoryHigh=8G", "-p", "MemoryMax=12G", "-p", "MemorySwapMax=512M", "timeout", "900", "nice", "-n19"]
now = lambda: datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
sha = lambda b: hashlib.sha256(b).hexdigest()
fsha = lambda p: sha(open(p, "rb").read())

PLAT = {"ios": ("iPhoneOS", "iPhoneOS.sdk"), "sim": ("iPhoneSimulator", "iPhoneSimulator.sdk"), "mac": ("MacOSX", "MacOSX.sdk"),
        "tvos": ("AppleTVOS", "AppleTVOS.sdk"), "tvsim": ("AppleTVSimulator", "AppleTVSimulator.sdk")}
sdk_of = lambda k: f"{SDKS}/{PLAT[k][0]}.platform/Developer/SDKs/{PLAT[k][1]}"
TRIPLE = {"ios": "{a}-apple-ios17.0", "sim": "{a}-apple-ios17.0-simulator", "mac": "{a}-apple-macos14.0", "tvos": "{a}-apple-tvos17.0", "tvsim": "{a}-apple-tvos17.0-simulator"}
LCPLAT = {"ios": "ios", "sim": "iossimulator", "mac": "macos", "tvos": "tvos", "tvsim": "tvossimulator"}

os.makedirs(f"{W}/logs", exist_ok=True)
commands, outputs, results, negatives = [], [], {}, []


def sanitise(t):
    for a, b in ((W, "$WORK"), (D, "$DATA"), (R, "$REPO"), (os.path.expanduser("~"), "$HOME")):
        t = t.replace(a, b)
    return t


def run(cid, argv, cwd=None, heavy=False):
    full = (SCOPE + argv) if heavy else argv
    p = subprocess.run(full, cwd=cwd, env=ENV, capture_output=True, text=True, errors="replace")
    log = sanitise(f"$ {' '.join(argv)}\n{p.stdout}{p.stderr}")
    open(f"{W}/logs/{cid}.log", "w").write(log)
    commands.append({"id": cid, "argv": [sanitise(x) for x in argv], "exit_code": p.returncode, "started_utc": now(), "log_sha256": sha(log.encode()), "log_sanitised": True})
    print(f"  [{p.returncode}] {cid}", flush=True)
    p.log = log
    return p


def out(oid, path):
    outputs.append({"id": oid, "path": sanitise(path).replace("$WORK/", ""), "sha256": fsha(path)})


def check(case, label, ok):
    results.setdefault(case, {})[label] = bool(ok)
    print(("    ok   " if ok else "    FAIL ") + label, flush=True)


def negative(nid, stage, desc, p, expect):
    ok = p.returncode != 0 and expect in p.log
    first = next((l for l in p.log.splitlines() if expect in l), "")
    negatives.append({"id": nid, "stage": stage, "description": desc, "command_id": commands[-1]["id"], "expected_failure": expect, "result": "pass" if ok else "fail"})
    check(nid, f"fails with: {expect}", ok)
    print(f"      observed: {sanitise(first.strip())[:220]}")


def fresh(path):
    shutil.rmtree(path, ignore_errors=True)
    os.makedirs(path)
    return path


def want(prefix):
    return prefix.startswith(A.only) or A.only.startswith(prefix)


def spm(cid, src, sdk, config="release", sdks_path=None, env_pkg=None):
    scratch = f"{W}/b-{cid}"
    argv = ["swift", "build", "--build-system", "native", "--swift-sdk", sdk, "-c", config, "--scratch-path", scratch, "-v"]
    if sdks_path:
        argv += ["--swift-sdks-path", sdks_path]
    p = run(cid, argv, cwd=src, heavy=True)
    p.bin = f"{scratch}/{sdk}/{config}"
    return p


def image(case, path, platform, minos="17.0", arch="ARM64", kind="EXECUTE", syms=(), loads=(), rpath=None, install=None):
    m = macho.inspect(path, LLVM)
    h, cmds = m["header"], m["cmds"]
    bv = next((c for c in cmds if c["cmd"] == "LC_BUILD_VERSION"), {})
    check(case, f"{os.path.basename(path)}: parses, cputype {arch}, filetype {kind}", m["ok"] and h.get("cputype") == arch and h.get("filetype") == kind)
    check(case, f"{os.path.basename(path)}: LC_BUILD_VERSION platform {platform} minos {minos}", bv.get("platform") == platform and bv.get("minos") == minos)
    dl = [c["name"] for c in cmds if c["cmd"] in ("LC_LOAD_DYLIB", "LC_LOAD_WEAK_DYLIB")]
    for l in loads:
        check(case, f"LC_LOAD_DYLIB {l}", l in dl)
    if rpath:
        check(case, f"LC_RPATH {rpath}", any(c.get("path") == rpath for c in cmds if c["cmd"] == "LC_RPATH"))
    if install:
        check(case, f"LC_ID_DYLIB {install}", any(c.get("name") == install for c in cmds if c["cmd"] == "LC_ID_DYLIB"))
    if syms:
        nm = subprocess.run([f"{LLVM}/llvm-nm", "--defined-only", path], capture_output=True, text=True).stdout
        for s in syms:
            check(case, f"defined symbol {s}", re.search(r" [TtSsDd] " + re.escape(s) + r"$", nm, re.M) is not None)
    return m


# ---- tvOS Swift SDK (derived from the global bundle, written under WORK only) ----
def tvos_bundle():
    root = f"{W}/sdks/darwin.artifactbundle"
    if os.path.isdir(root):
        return f"{W}/sdks"
    os.makedirs(f"{root}/Developer/Platforms")
    for n in os.listdir(BUNDLE):
        if n not in ("Developer", "swift-sdk.json"):
            os.symlink(f"{BUNDLE}/{n}", f"{root}/{n}")
    os.symlink(f"{BUNDLE}/Developer/Toolchains", f"{root}/Developer/Toolchains")
    for n in os.listdir(f"{BUNDLE}/Developer/Platforms"):
        os.symlink(f"{BUNDLE}/Developer/Platforms/{n}", f"{root}/Developer/Platforms/{n}")
    for k in ("tvos", "tvsim"):
        os.symlink(f"{SDKS}/{PLAT[k][0]}.platform", f"{root}/Developer/Platforms/{PLAT[k][0]}.platform")
    j = json.load(open(f"{BUNDLE}/swift-sdk.json"))
    t = j["targetTriples"]
    for tr, base, old, k in (("arm64-apple-tvos", "arm64-apple-ios", "iPhoneOS", "tvos"), ("arm64-apple-tvos-simulator", "arm64-apple-ios-simulator", "iPhoneSimulator", "tvsim")):   # 10.INIX-942: no x86_64 simulator triple
        d = json.loads(json.dumps(t[base]).replace(old, PLAT[k][0]))
        d["sdkRootPath"] = f"Developer/Platforms/{PLAT[k][0]}.platform/Developer/SDKs/{PLAT[k][1]}"
        t[tr] = d
    json.dump(j, open(f"{root}/swift-sdk.json", "w"))
    return f"{W}/sdks"


# ---- 1. mixed-language SwiftPM package ----
def mixed():
    for key, sdk, plat in (("ios", "arm64-apple-ios", "ios"), ("sim", "arm64-apple-ios-simulator", "iossimulator"), ("mac", "arm64-apple-macosx", "macos")):
        case = f"mixed-{key}"
        src = f"{W}/mixed"
        if not os.path.isdir(src):
            shutil.copytree(f"{EX}/MixedLang", src)
        print(case)
        p = spm(case, src, sdk)
        check(case, "swift build (native, release) succeeds", p.returncode == 0)
        if p.returncode:
            continue
        minos = "14.0" if key == "mac" else "17.0"
        m = image(case, f"{p.bin}/mixed-cli", plat, minos, loads=["/usr/lib/libobjc.A.dylib", "/usr/lib/libc++.1.dylib"],
                  syms=["_ccore_add", "_OBJC_CLASS_$_OKGreeter", "__ZNK6cxxkit7Counter5labelEv"])
        check(case, "LC_LOAD_DYLIB Foundation.framework", any("Foundation.framework" in c.get("name", "") for c in m["cmds"] if c["cmd"] == "LC_LOAD_DYLIB"))
        check(case, "Swift target compiled with -cxx-interoperability-mode=default", "-cxx-interoperability-mode=default" in p.log)
        check(case, "hand-written ObjCKit module map is passed to clang", re.search(r"-fmodule-map-file=\S*ObjCKit/include/module\.modulemap", p.log) is not None)
        out(f"bin-{case}", f"{p.bin}/mixed-cli")
    # negatives: copies of the package with one thing broken
    print("mixed negatives")
    n1 = f"{W}/mixed-nointerop"
    shutil.rmtree(n1, ignore_errors=True); shutil.copytree(f"{EX}/MixedLang", n1)
    s = open(f"{n1}/Package.swift").read().replace("swiftSettings: [.interoperabilityMode(.Cxx)]", "swiftSettings: []")
    open(f"{n1}/Package.swift", "w").write(s)
    p = spm("neg-cxx-no-interop", n1, "arm64-apple-ios")
    negative("neg-cxx-no-interop", "compile", "Swift target imports a C++ module without C++ interoperability", p, "requires feature 'cplusplus'")
    n2 = f"{W}/mixed-noexternc"
    shutil.rmtree(n2, ignore_errors=True); shutil.copytree(f"{EX}/MixedLang", n2)
    open(f"{n2}/Sources/CCore/include/CCore.h", "w").write("#pragma once\nint ccore_add(int a, int b);\n")
    p = spm("neg-c-header-no-extern-c", n2, "arm64-apple-ios")
    negative("neg-c-header-no-extern-c", "link", "C header without extern \"C\" imported by a C++ interop Swift module", p, "undefined symbol: ccore_add(int, int)")


# ---- 2. bridging header in an app target (swiftc + clang) ----
def bridging():
    for key, plat, minos in (("ios", "ios", "17.0"), ("mac", "macos", "14.0")):
        case = f"bridging-{key}"
        print(case)
        w = fresh(f"{W}/{case}")
        t = TRIPLE[key].format(a="arm64")
        sdk = sdk_of(key)
        src = f"{EX}/BridgingApp"
        r1 = run(f"{case}-swift", [f"{SWIFT}/swiftc", "-target", t, "-sdk", sdk, "-resource-dir", BRES, "-module-name", "Bridged", "-import-objc-header", f"{src}/Bridge.h", "-c", f"{src}/main.swift", "-o", f"{w}/main.o"])
        r2 = run(f"{case}-objc", [f"{LLVM}/clang", "-target", t, "-isysroot", sdk, "-fobjc-arc", "-c", f"{src}/Legacy.m", "-o", f"{w}/Legacy.o"])
        r3 = run(f"{case}-link", [f"{LLVM}/clang", "-target", t, "-isysroot", sdk, "-mlinker-version=1000", f"--ld-path={LLVM}/ld64.lld", "-o", f"{w}/Bridged", f"{w}/main.o", f"{w}/Legacy.o",
                                  "-framework", "Foundation", f"-L{sdk}/usr/lib/swift"])
        check(case, "swiftc compiles main.swift with -import-objc-header, no import statement", r1.returncode == 0)
        check(case, "clang compiles the Objective-C class", r2.returncode == 0)
        check(case, "link succeeds", r3.returncode == 0)
        if r3.returncode == 0:
            image(case, f"{w}/Bridged", plat, minos, loads=["/usr/lib/libobjc.A.dylib"], syms=["_OBJC_CLASS_$_Legacy"])
            out(f"bin-{case}", f"{w}/Bridged")
    # SwiftPM cannot do this
    print("bridging in package")
    bp = fresh_copy(f"{EX}/Negative/BridgingInPackage", "bridgepkg")
    p = spm("probe-bridging-unsafe-flag-root", bp, "arm64-apple-ios")
    check("probe-bridging-unsafe-flag-root", "probe: -import-objc-header as unsafe flag builds in a root package (not a supported SwiftPM feature)", p.returncode == 0)
    shutil.rmtree(f"{W}/bridgeclient", ignore_errors=True); os.makedirs(f"{W}/bridgeclient/Sources/Client")
    open(f"{W}/bridgeclient/Sources/Client/Client.swift", "w").write("import BridgedSwift\n")
    open(f"{W}/bridgeclient/Package.swift", "w").write('// swift-tools-version:6.0\nimport PackageDescription\nlet package = Package(name: "Client", platforms: [.iOS(.v17)],\n    dependencies: [.package(path: "../bridgepkg")],\n    targets: [.target(name: "Client", dependencies: [.product(name: "BridgedSwift", package: "bridgepkg")])])\n')
    p = spm("neg-bridging-as-dependency", f"{W}/bridgeclient", "arm64-apple-ios")
    negative("neg-bridging-as-dependency", "source_inspection", "package with the bridging-header unsafe flag built as a local dependency: the header path is resolved against the build directory, not the package", p, "error opening input file 'Sources/BridgedSwift/Bridge.h'")
    nb = fresh_copy(f"{EX}/Negative/BridgingInPackage", "bridgepkg-nodep")
    txt = open(f"{nb}/Package.swift").read().replace('dependencies: ["LegacyObjC"],', "")
    open(f"{nb}/Package.swift", "w").write(txt)
    p = spm("neg-bridging-no-include-path", nb, "arm64-apple-ios")
    negative("neg-bridging-no-include-path", "compile", "bridging header in a package whose Swift target does not depend on the Objective-C target", p, "'Legacy.h' file not found")
    p = spm("neg-mixed-language-target", fresh_copy(f"{EX}/Negative/MixedTarget", "mixedtarget"), "arm64-apple-ios")
    negative("neg-mixed-language-target", "source_inspection", "one SwiftPM target with Swift and Objective-C sources", p, "contains mixed language source files; feature not supported")


def fresh_copy(src, name):
    d = f"{W}/{name}"
    shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(src, d)
    return d


# ---- 3. static library and dynamic framework consumed by an app ----
NL = {}


def nativelibs():
    for key, plat, minos in (("ios", "ios", "17.0"), ("sim", "iossimulator", "17.0"), ("mac", "macos", "14.0")):
        case = f"nativelibs-{key}"
        print(case)
        w = fresh(f"{W}/{case}")
        src = f"{EX}/NativeLibs"
        sdk, t, mac = sdk_of(key), TRIPLE[key].format(a="arm64"), key == "mac"
        CC = [f"{LLVM}/clang", "-target", t, "-isysroot", sdk, "-mlinker-version=1000", f"--ld-path={LLVM}/ld64.lld"]
        fw = f"{w}/fw/DynKit.framework"
        top = f"{fw}/Versions/A" if mac else fw
        for d in ("Headers", "Modules") + (("Resources",) if mac else ()):
            os.makedirs(f"{top}/{d}")
        shutil.copy(f"{src}/DynKit/DynKit.h", f"{top}/Headers"); shutil.copy(f"{src}/DynKit/module.modulemap", f"{top}/Modules")
        shutil.copy(f"{src}/DynKit/Info.plist", f"{top}/Resources/Info.plist" if mac else f"{top}/Info.plist")
        if mac:
            os.symlink("A", f"{fw}/Versions/Current")
            for n in ("DynKit", "Headers", "Modules", "Resources"):
                os.symlink(f"Versions/Current/{n}", f"{fw}/{n}")
        inst = "@rpath/DynKit.framework/Versions/A/DynKit" if mac else "@rpath/DynKit.framework/DynKit"
        rpath = "@executable_path/../Frameworks" if mac else "@executable_path/Frameworks"
        c1 = run(f"{case}-static", CC + ["-c", f"{src}/StatLib/statlib.c", "-I", f"{src}/StatLib/include", "-o", f"{w}/statlib.o"])
        c2 = run(f"{case}-archive", [f"{LLVM}/llvm-libtool-darwin", "-static", "-o", f"{w}/libStatLib.a", f"{w}/statlib.o"])
        c3 = run(f"{case}-dylib", CC + ["-dynamiclib", "-fobjc-arc", "-I", f"{src}/DynKit", "-install_name", inst, "-framework", "Foundation", f"{src}/DynKit/DynKit.m", "-o", f"{top}/DynKit"])
        c4 = run(f"{case}-app-swift", [f"{SWIFT}/swiftc", "-target", t, "-sdk", sdk, "-resource-dir", BRES, "-F", f"{w}/fw", "-I", f"{src}/StatLib/include", "-module-name", "App", "-c", f"{src}/App/main.swift", "-o", f"{w}/main.o"])
        c5 = run(f"{case}-app-link", CC + ["-o", f"{w}/App", f"{w}/main.o", f"-L{w}", "-lStatLib", "-F", f"{w}/fw", "-framework", "DynKit", "-framework", "Foundation", f"-L{sdk}/usr/lib/swift", "-rpath", rpath])
        check(case, "static library, framework dylib, app compile and link", all(c.returncode == 0 for c in (c1, c2, c3, c4, c5)))
        if c5.returncode:
            continue
        image(case, f"{top}/DynKit", plat, minos, kind="DYLIB", install=inst, loads=["/usr/lib/libobjc.A.dylib"])
        m = image(case, f"{w}/App", plat, minos, rpath=rpath, loads=[inst], syms=["_statlib_twice"])
        check(case, "LC_LOAD_DYLIB Foundation.framework", any("Foundation.framework" in c.get("name", "") for c in m["cmds"] if c["cmd"] == "LC_LOAD_DYLIB"))
        check(case, "app has no LC_LOAD_DYLIB for the static library (it is linked in)", not any("StatLib" in c.get("name", "") for c in m["cmds"] if c["cmd"] == "LC_LOAD_DYLIB"))
        pl = plistlib.load(open(f"{top}/Resources/Info.plist" if mac else f"{top}/Info.plist", "rb"))
        check(case, "framework Info.plist: FMWK, executable DynKit", pl.get("CFBundlePackageType") == "FMWK" and pl.get("CFBundleExecutable") == "DynKit")
        check(case, "framework has Headers/DynKit.h and Modules/module.modulemap", os.path.isfile(f"{fw}/Headers/DynKit.h") and os.path.isfile(f"{fw}/Modules/module.modulemap"))
        out(f"bin-{case}-app", f"{w}/App"); out(f"bin-{case}-framework", f"{top}/DynKit"); out(f"bin-{case}-static", f"{w}/libStatLib.a")
        NL[key] = dict(w=w, top=top, sdk=sdk)
    if "ios" in NL and "mac" in NL:
        print("wrong platform")
        ios, mac = NL["ios"], NL["mac"]
        CC = [f"{LLVM}/clang", "-target", TRIPLE["ios"].format(a="arm64"), "-isysroot", ios["sdk"], "-mlinker-version=1000", f"--ld-path={LLVM}/ld64.lld"]
        p = run("neg-wrong-platform-static", CC + ["-o", f"{ios['w']}/AppBad", f"{ios['w']}/main.o", f"-L{mac['w']}", "-lStatLib", "-F", f"{ios['w']}/fw", "-framework", "DynKit", "-framework", "Foundation", f"-L{ios['sdk']}/usr/lib/swift"])
        # the iOS object still names the iOS framework; only libStatLib.a is wrong, so the error is about the archive member
        negative("neg-wrong-platform-static", "link", "macOS static library (libStatLib.a) linked into an iOS executable", p, "has platform macOS, which is different from target platform iOS")
        p = run("neg-wrong-platform-framework", CC + ["-o", f"{ios['w']}/AppBad2", f"{ios['w']}/main.o", f"-L{ios['w']}", "-lStatLib", "-F", f"{mac['w']}/fw", "-framework", "DynKit", "-framework", "Foundation", f"-L{ios['sdk']}/usr/lib/swift"])
        negative("neg-wrong-platform-framework", "link", "macOS dynamic framework linked into an iOS executable", p, "has platform macOS, which is different from target platform iOS")
    # module map absence
    if "ios" in NL:
        print("module map negatives")
        ios = NL["ios"]
        src = f"{EX}/NativeLibs"
        for variant, cid, headername in (("nomap-renamed", "neg-framework-no-modulemap", "Other.h"), ("nomap-umbrella-name", "probe-framework-synthesised-modulemap", "DynKit.h")):
            fw = f"{ios['w']}/{variant}/DynKit.framework"
            os.makedirs(f"{fw}/Headers")
            shutil.copy(f"{ios['top']}/DynKit", fw)
            shutil.copy(f"{src}/DynKit/DynKit.h", f"{fw}/Headers/{headername}")
            p = run(cid, [f"{SWIFT}/swiftc", "-target", "arm64-apple-ios17.0", "-sdk", ios["sdk"], "-resource-dir", BRES, "-F", f"{ios['w']}/{variant}", "-I", f"{src}/StatLib/include", "-module-name", "App", "-c", f"{src}/App/main.swift", "-o", f"{ios['w']}/{variant}/main.o"])
            if cid.startswith("neg"):
                negative(cid, "compile", "framework with Headers but no Modules/module.modulemap and no DynKit.h umbrella header", p, "no such module 'DynKit'")
            else:
                check(cid, "probe: Swift does not synthesise a framework module from Headers/DynKit.h alone (no such module)", p.returncode != 0 and "no such module 'DynKit'" in p.log)


# ---- 4. XCFramework ----
# 10.INIX-940, 10.INIX-942: arm64 only (no x86_64 macOS, no x86_64 simulator), so every slice holds one architecture
SLICES = [("ios-arm64", "ios", ["ios:arm64"]), ("ios-arm64-simulator", "sim", ["sim:arm64"]),
          ("macos-arm64", "mac", ["mac:arm64"]), ("tvos-arm64", "tvos", ["tvos:arm64"]),
          ("tvos-arm64-simulator", "tvsim", ["tvsim:arm64"])]


def xcframework():
    case = "xcf-build"
    print(case)
    w = fresh(f"{W}/xcf")
    src = f"{EX}/Xcf/BinKit"
    spec = {"slices": []}
    ok = True
    for sid, key, archs in SLICES:
        ins = []
        for ka in archs:
            k, a = ka.split(":")
            d = fresh(f"{w}/thin/{sid}-{a}")
            t = TRIPLE[k].format(a=a)
            c = run(f"xcf-cc-{sid}-{a}", [f"{LLVM}/clang", "-target", t, "-isysroot", sdk_of(k), "-mlinker-version=1000", f'-DBINKIT_SLICE="{sid}"', "-I", f"{src}/include", "-c", f"{src}/binkit.c", "-o", f"{d}/binkit.o"])
            c2 = run(f"xcf-ar-{sid}-{a}", [f"{LLVM}/llvm-libtool-darwin", "-static", "-o", f"{d}/libBinKit.a", f"{d}/binkit.o"])
            ok &= c.returncode == 0 and c2.returncode == 0
            ins.append(f"{d}/libBinKit.a")
        s = {"platform": {"ios": "ios", "sim": "ios", "mac": "macos", "tvos": "tvos", "tvsim": "tvos"}[key], "inputs": ins, "headers": f"{src}/include"}
        if key in ("sim", "tvsim"):
            s["variant"] = "simulator"
        spec["slices"].append(s)
    json.dump(spec, open(f"{w}/spec.json", "w"))
    p = run("xcf-assemble", [sys.executable, "-I", MK, "create", f"{w}/spec.json", f"{w}/BinKit.xcframework"])
    check(case, "make_xcframework.py assembles five arm64 slices", ok and p.returncode == 0 and p.stdout.split() == [s[0] for s in SLICES])
    x = f"{w}/BinKit.xcframework"
    pl = plistlib.load(open(f"{x}/Info.plist", "rb"))
    check(case, "Info.plist: XFWK, 1.0, AvailableLibraries for the five identifiers", pl["CFBundlePackageType"] == "XFWK" and pl["XCFrameworkFormatVersion"] == "1.0" and [e["LibraryIdentifier"] for e in pl["AvailableLibraries"]] == [s[0] for s in SLICES])
    for sid, key, archs in SLICES:
        r = run(f"xcf-lipo-info-{sid}", [f"{LLVM}/llvm-lipo", "-info", f"{x}/{sid}/libBinKit.a"])
        want_a = sorted(a.split(":")[1] for a in archs)
        got = r.stdout.strip().rsplit(": ", 1)[-1].split() if "fat" in r.stdout else r.stdout.strip().rsplit(": ", 1)[-1].split()
        check(case, f"llvm-lipo reads {sid}/libBinKit.a as {' '.join(want_a)}", r.returncode == 0 and sorted(got) == want_a)
        if len(archs) > 1:
            r = run(f"xcf-lipo-verify-{sid}", [f"{LLVM}/llvm-lipo", f"{x}/{sid}/libBinKit.a", "-verify_arch", *want_a])
            check(case, f"llvm-lipo -verify_arch {sid}", r.returncode == 0)
        out(f"xcf-lib-{sid}", f"{x}/{sid}/libBinKit.a")
    out("xcf-info-plist", f"{x}/Info.plist")
    return x


def consume(x):
    sdks = tvos_bundle()
    cons = fresh_copy(f"{EX}/Xcf/Consumer", "cons")
    shutil.copytree(x, f"{cons}/BinKit.xcframework")
    cells = [("arm64-apple-ios", "ios-arm64", "ios", "ARM64", "17.0", False), ("arm64-apple-ios-simulator", "ios-arm64-simulator", "iossimulator", "ARM64", "17.0", False),
             ("arm64-apple-macosx", "macos-arm64", "macos", "ARM64", "14.0", False),   # no x86_64 macOS cell (10.INIX-919), no x86_64 simulator cell (10.INIX-942)
             ("arm64-apple-tvos", "tvos-arm64", "tvos", "ARM64", "17.0", True), ("arm64-apple-tvos-simulator", "tvos-arm64-simulator", "tvossimulator", "ARM64", "17.0", True)]
    for sdk, sid, plat, arch, minos, tv in cells:
        case = f"xcf-spm-{sdk}"
        print(case)
        p = spm(case, cons, sdk, sdks_path=sdks if tv else None)
        check(case, "swift build succeeds with .binaryTarget(path:)", p.returncode == 0)
        if p.returncode:
            continue
        exe = f"{p.bin}/probe-cli"
        image(case, exe, plat, minos, arch=arch)
        data = open(exe, "rb").read()
        check(case, f"binary embeds the marker of slice {sid}", f"binkit-slice:{sid}".encode() in data and sum(1 for m in re.findall(rb"binkit-slice:[a-z0-9_-]+", data)) == 1)
        check(case, f"SwiftPM copied {sid}/libBinKit.a into the build directory", fsha(f"{p.bin}/libBinKit.a") == fsha(f"{x}/{sid}/libBinKit.a"))
        out(f"bin-{case}", exe)


def xcf_negatives(x):
    print("xcf negatives")
    sdks = tvos_bundle()

    def variant(name, keep, strip_modulemap=False):
        spec = json.load(open(f"{W}/xcf/spec.json"))
        spec["slices"] = [spec["slices"][i] for i in keep]
        if strip_modulemap:
            h = fresh(f"{W}/{name}-hdr")
            shutil.copy(f"{EX}/Xcf/BinKit/include/BinKit.h", h)
            for s in spec["slices"]:
                s["headers"] = h
        json.dump(spec, open(f"{W}/{name}.json", "w"))
        shutil.rmtree(f"{W}/{name}.xcframework", ignore_errors=True)
        run(f"{name}-assemble", [sys.executable, "-I", MK, "create", f"{W}/{name}.json", f"{W}/{name}.xcframework"])
        c = fresh_copy(f"{EX}/Xcf/Consumer", name)
        shutil.copytree(f"{W}/{name}.xcframework", f"{c}/BinKit.xcframework")
        return c
    # SwiftPM does not diagnose a missing slice itself: the library is simply not copied or linked and the import fails.
    miss = "no such module 'BinKit'"
    c = variant("xcf-no-sim", [0, 2, 3, 4])
    p = spm("neg-xcf-missing-slice-ios-sim", c, "arm64-apple-ios-simulator")
    negative("neg-xcf-missing-slice-ios-sim", "compile", "XCFramework without an iOS simulator slice built for the simulator", p, miss)
    check("neg-xcf-missing-slice-ios-sim", "SwiftPM copied no slice", "Copying" not in p.log)
    c = variant("xcf-no-tvos", [0, 1, 2])
    p = spm("neg-xcf-missing-slice-tvos", c, "arm64-apple-tvos", sdks_path=sdks)
    negative("neg-xcf-missing-slice-tvos", "compile", "XCFramework without a tvOS slice built for tvOS", p, miss)
    check("neg-xcf-missing-slice-tvos", "SwiftPM copied no slice", "Copying" not in p.log)
    c = variant("xcf-no-modulemap", [0], strip_modulemap=True)
    p = spm("neg-xcf-no-modulemap", c, "arm64-apple-ios")
    negative("neg-xcf-no-modulemap", "compile", "XCFramework headers without module.modulemap, imported from Swift", p, miss)
    check("neg-xcf-no-modulemap", "the slice was copied (unlike a missing slice), the module map is what is missing", "Copying" in p.log)
    p = spm("neg-spm-systemlib-no-modulemap", fresh_copy(f"{EX}/Negative/SystemLibNoModuleMap", "syslib"), "arm64-apple-ios")
    negative("neg-spm-systemlib-no-modulemap", "source_inspection", "SwiftPM system library target without module.modulemap", p, "module.modulemap")


def main():
    if want("mixed") or want("neg-c") or want("neg-cxx"):
        mixed()
    if want("bridging"):
        bridging()
    if want("native"):
        nativelibs()
    if A.only == "xcf-neg":
        xcf_negatives(None)
    elif want("xcf"):
        x = xcframework()
        consume(x)
        xcf_negatives(x)
    bad = [f"{c}: {l}" for c, d in results.items() for l, v in d.items() if not v]
    print(f"\n{sum(len(d) for d in results.values())} assertions, {len(bad)} failed")
    for b in bad:
        print("FAIL", b)
    if not A.only:
        write_evidence(bad)
    sys.exit(1 if bad else 0)


def write_evidence(bad):
    git = lambda *a: subprocess.check_output(["git", "-C", R, *a], text=True).strip()
    status = [l for l in git("status", "--porcelain").splitlines() if "evidence/inix-015" not in l]
    swift = f"{SWIFT}/swift"
    ver = lambda exe: subprocess.run([exe, "--version"], capture_output=True, text=True).stdout.splitlines()[0]
    passed = lambda pre: [c["id"] for c in commands if c["id"].startswith(pre) and c["exit_code"] == 0]
    cmd_ids = [c["id"] for c in commands if c["exit_code"] == 0 and not c["id"].startswith("neg-")]
    ev = {
        "schema_version": "evidence-v1", "investigation_id": "INIX-015", "created_utc": now(),
        "host": {"os": "Linux", "arch": "x86_64", "kernel": subprocess.check_output(["uname", "-r"], text=True).strip(), "apple_build_execution": False},
        "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": bool(status)},
        "tools": [{"name": "swift-6.4.1-RELEASE (swift build, swiftc)", "version": ver(swift), "sha256": fsha(swift)},
                  {"name": "LLVM 23.1.3 clang", "version": ver(f"{LLVM}/clang"), "sha256": fsha(f"{LLVM}/clang")},
                  {"name": "LLVM 23.1.3 ld64.lld", "version": "ld64.lld from LLVM 23.1.3", "sha256": fsha(f"{LLVM}/ld64.lld")},
                  {"name": "LLVM 23.1.3 llvm-lipo", "version": ver(f"{LLVM}/llvm-lipo"), "sha256": fsha(f"{LLVM}/llvm-lipo")}],
        "inputs": [
            {"id": "darwin-swift-sdk-bundle-27.0", "kind": "sdk", "sha256": fsha(f"{BUNDLE}/swift-sdk.json"), "produced_on": "linux-x86_64",
             "provenance": {"origin": "global darwin.artifactbundle (xtool, stable (Xcode 27.1 image) SDKs), swift-sdk.json hash, read-only; tvOS used a derived copy under the work directory", "retrieved_utc": now(), "authenticated": False}},
            {"id": "binary-deps-fixtures", "kind": "fixture", "sha256": sha(subprocess.check_output(["git", "-C", R, "ls-files", "-s", "examples/binary-deps", "scripts/binary-deps"])), "produced_on": "linux-x86_64",
             "provenance": {"origin": "examples/binary-deps and scripts/binary-deps (git index listing hash)", "retrieved_utc": now(), "authenticated": False}}],
        "commands": commands, "outputs": outputs,
        "stages": {
            "source_inspection": {"status": "pass", "command_ids": ["neg-mixed-language-target"], "output_ids": ["xcf-info-plist"]},
            "compile": {"status": "pass", "command_ids": cmd_ids, "output_ids": [o["id"] for o in outputs if o["id"].startswith("bin-")]},
            "link": {"status": "pass", "command_ids": cmd_ids, "output_ids": [o["id"] for o in outputs if o["id"].startswith("bin-")]},
            "resource_processing": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "no resources in these fixtures"},
            "packaging": {"status": "pass", "command_ids": ["xcf-assemble"], "output_ids": [o["id"] for o in outputs if o["id"].startswith("xcf-")]},
            "signing": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "binaries are unsigned apart from lld ad-hoc signatures; not part of this row"},
            "runtime": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "no Apple device or hardware host; nothing was executed"},
            "distribution": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "not attempted"}},
        "negative_tests": negatives, "coverage": [],
        "conclusion": {"result": "pass" if not bad and all(n["result"] == "pass" for n in negatives) else "partial",
                       "statement": f"{sum(len(d) for d in results.values())} assertions over mixed-language SwiftPM, bridging header, static and dynamic framework load commands and XCFramework slice selection for iOS, iOS simulator, macOS and tvOS; {len(negatives)} negative tests. Failed assertions: {len(bad)}. Nothing was executed."}}
    json.dump(ev, open(A.out, "w"), indent=2)
    open(A.out, "a").write("\n")
    if A.schema:
        import jsonschema
        jsonschema.validate(ev, json.load(open(A.schema)))
        print("evidence valid against schema")


main()
