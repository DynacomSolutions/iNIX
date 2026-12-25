#!/usr/bin/env python3
"""6.INIX-029, 6.INIX-159, 6.INIX-235: cross-build examples/ios-ipados-lab for iOS device (arm64) and iOS simulator (arm64 only, 10.INIX-942: no x86_64 simulator) against the stable (Xcode 27.1 image) SDKs on x86-64 Linux,
compile the resources with the Linux stand-ins (Assets.car, nib, strings), assemble unsigned bundles with the INIX-022 assembler, assert them, run the
INIX-028 canary gate, and write an evidence-v1 record. Nothing is executed.

  systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M nice -n19 \
    python3 -I scripts/ios-lab/run.py --downloads DIR --work DIR --repo REPO [--viraptor-actool FILE] --rcodesign FILE --out evidence.json [--schema FILE] [--part K/2]

13.INIX-905: CI runs one cell per --part. A part record covers its own targets only (a part builds the resources of its own SDK family), so committed evidence comes from a run without --part.

Opt-in arm64e (6.INIX-159): with --lld-arm64e FILE (or env INIX_LLD_ARM64E; the patched ld64.lld from scripts/lld-arm64e/build.sh) an extra
"device-arm64e" slice is built and asserted (cpusubtype ARM64E with the versioned ptrauth ABI flag), and so is "device-arm64e-x1" (6.INIX-235): the same
arm64e objects linked with `-arch arm64e.x1`, which the patched linker writes as cpusubtype ARM64E_X1 (12) with the same flag, as Xcode 27 does. The evidence
id becomes INIX-235. Without the linker the build is the plain arm64 one.
The arm64e.x1 triple is still probed: clang 23.1.3 silently drops the ".x1" and emits plain arm64, swiftc 6.4.1 rejects it. So (7.INIX-494) the x1 slice compiles
as arm64e with +cpa and -aarch64-use-featcpa-codegen (FEAT_CPA `addpt`, scripts/ios-lab/x1_objects.py), every object is retagged cpusubtype x1, and the image is
checked for `addpt`. Still missing against Xcode 27: the +pauth-lr returns (`pacibsppc`, `retabsppc`), which LLVM 23.1.3 cannot select.

Direct swiftc and clang with explicit -sdk, as scripts/visionos-lab/run.py. ShareCore (examples/shared-core) is compiled as its own module and linked.
"""
import importlib.util, argparse, hashlib, json, os, platform, plistlib, re, shutil, subprocess, sys, time

sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
now = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import x1_objects  # 7.INIX-494: CPA codegen flags and the object cpusubtype rewrite for the arm64e.x1 slice
# id -> (SDK dir, triple, bundle platform, arch, resource group)
FRAMEWORKS = ["Foundation", "SwiftUI", "UIKit", "AVFoundation", "Photos", "PhotosUI", "CoreLocation", "UniformTypeIdentifiers"]
FLAGS = ["-swift-version", "6", "-parse-as-library", "-Xfrontend", "-enable-cross-import-overlays"]  # swift-driver on Linux omits it (6.INIX-160)
SDKV = "27.1"  # 5.INIX-518: the iPhoneOS SDK of the stable pin (xcode_images.STABLE); the deployment floor stays 27.0
DEPLOY = os.environ.get("INIX_DEPLOYMENT_TARGET", "27.0")  # 10.INIX-259: the 27.0 SDK built for an older iOS (26.0), as Xcode does
TARGETS = {"device": ("iPhoneOS", f"arm64-apple-ios{DEPLOY}", "iphoneos", "arm64"),
           "simulator": ("iPhoneSimulator", f"arm64-apple-ios{DEPLOY}-simulator", "iphonesimulator", "arm64")}


# 13.INIX-905: --part K/N builds the targets of PARTS[K-1] and nothing else, so CI runs one cell per part and no cell is long. The parts hold every target once (the arm64e slices exist only with the patched
# linker, and sit with the device). The simulator part builds the arm64 simulator. The device part runs the checks that no target owns
# (the arm64e.x1 front-end probes) and the device-triple link against the simulator SDK, which reads the device objects. scripts/ci/selftest_heavy_split.py proves the split.
PARTS = (("device", "device-arm64e", "device-arm64e-x1"), ("simulator",))
OWNER = "device"


def select_targets(part, targets):
    """{target id: its entry} of the targets that a --part K/N run builds: all of them when `part` is None. A target that `targets` lacks (arm64e without the linker) is skipped."""
    if part is None:
        return dict(targets)
    m = re.fullmatch(r"(\d+)/(\d+)", part)
    if not m or int(m[2]) != len(PARTS) or not 1 <= int(m[1]) <= len(PARTS):
        sys.exit(f"--part {part!r}: expected K/{len(PARTS)} with 1 <= K <= {len(PARTS)}")
    return {t: targets[t] for t in PARTS[int(m[1]) - 1] if t in targets}


def png(px, rgba):
    """A solid-colour RGBA PNG, px by px pixels (stdlib only), so no binary image is committed."""
    import struct, zlib
    chunk = lambda k, d: struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d))
    row = b"\0" + bytes(rgba) * px
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", px, px, 8, 6, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(row * px)) + chunk(b"IEND", b"")


def fill_images(catalogue):
    """Write every image file the catalogue names: NxN@S.png is N*S pixels, market.png 1024, sN.png 16*N."""
    import re
    for root, _, files in os.walk(catalogue):
        if "Contents.json" not in files:
            continue
        for im in json.load(open(os.path.join(root, "Contents.json"))).get("images", []):
            f = im.get("filename")
            m1, m2 = f and re.fullmatch(r"(\d+)x\d+@(\d)\.png", f), f and re.fullmatch(r"s(\d)\.png", f)
            px = 1024 if f == "market.png" else int(m1[1]) * int(m1[2]) if m1 else 16 * int(m2[1]) if m2 else None
            if px:
                open(os.path.join(root, f), "wb").write(png(px, (0x1F, 0x6F, 0xEB, 0xFF)))



def sign_stage(repo):
    """scripts/signing/stage.py (11.INIX-548): the shared ad hoc signing step."""
    spec = importlib.util.spec_from_file_location("sign_stage", f"{repo}/scripts/signing/stage.py")
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m.sign_app


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rcodesign", default=os.environ.get("INIX_RCODESIGN") or shutil.which("rcodesign"), required=not (os.environ.get("INIX_RCODESIGN") or shutil.which("rcodesign")), help="rcodesign for the ad hoc signing step (11.INIX-548); default $INIX_RCODESIGN, else rcodesign on PATH")
    for n in ("downloads", "work", "repo", "out"):
        ap.add_argument("--" + n, required=True)
    ap.add_argument("--viraptor-actool", default=os.environ.get("INIX_VIRAPTOR_ACTOOL") or None, help="optional legacy viraptor/actool binary; omitted uses the native scripts/swiftbuild/standins/actool.py writer")
    ap.add_argument("--schema")
    ap.add_argument("--part", help=f"K/{len(PARTS)}: build only the targets of part K (13.INIX-905); default every target")
    ap.add_argument("--x1-clang", default=os.environ.get("INIX_X1_CLANG"), help="clang from scripts/llvm-x1/build.sh (7.INIX-501): the x1 slice then has apple-a20 code with pauth-lr returns")
    ap.add_argument("--lld-arm64e", default=os.environ.get("INIX_LLD_ARM64E"), help="patched ld64.lld; enables the device-arm64e slice")
    ap.add_argument("--macro-server", help="open reimplementation of Apple's macro plugins; defaults to the installed or downloaded server")
    a = ap.parse_args()
    DL, W, REPO = (os.path.abspath(x) for x in (a.downloads, a.work, a.repo))
    if not a.macro_server:
        installed = os.path.expanduser("~/.swiftpm/swift-sdks/darwin.artifactbundle/OpenAppleMacrosServer")
        a.macro_server = installed if os.path.isfile(installed) else f"{DL}/openapplemacros/OpenAppleMacrosServer"
    SW = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr"
    LLVM = f"{DL}/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"
    EX = f"{REPO}/examples/ios-ipados-lab"
    env = {k: v for k, v in os.environ.items() if k != "LD_LIBRARY_PATH"}
    env["INIX_RCODESIGN"] = os.path.abspath(a.rcodesign)   # the codesign stand-in of scripts/swiftbuild/standins reads it (11.INIX-548)
    A64E = os.path.abspath(a.lld_arm64e) if a.lld_arm64e else None
    X1C = os.path.abspath(a.x1_clang) if a.x1_clang else None
    # arm64e.x1 objects cannot be compiled (clang drops the .x1, swiftc rejects it): the x1 slice compiles as arm64e with +cpa (`addpt`), the objects are retagged x1 (7.INIX-494) and the link names x1.
    targets = dict(TARGETS, **({"device-arm64e": ("iPhoneOS", f"arm64e-apple-ios{DEPLOY}", "iphoneos", "arm64e"),
                                "device-arm64e-x1": ("iPhoneOS", f"arm64e-apple-ios{DEPLOY}", "iphoneos", "arm64e.x1")} if A64E else {}))
    sel = select_targets(a.part, targets)
    want = {v[2] for v in sel.values()}  # the SDK families (iphoneos, iphonesimulator) whose resources the selected targets bundle
    VA = os.path.abspath(a.viraptor_actool) if a.viraptor_actool else None
    if VA:
        env["INIX_VIRAPTOR_ACTOOL"] = VA
    else:
        env.pop("INIX_VIRAPTOR_ACTOOL", None)
    sdk = lambda n: f"{DL}/xcode-27-cirrus/sdks/{n}.platform/Developer/SDKs/{n}.sdk"
    shutil.rmtree(W, ignore_errors=True)
    os.makedirs(f"{W}/logs"); os.makedirs(f"{W}/out")
    scrub = lambda s: s.replace(W, "$WORK").replace(DL, "$DOWNLOADS").replace(REPO, "$REPO").replace(VA or "\0", "$VIRAPTOR_ACTOOL").replace(a.viraptor_actool or "\0", "$VIRAPTOR_ACTOOL").replace(a.rcodesign, "$RCODESIGN").replace(A64E or "\0", "$LLD_ARM64E").replace(os.path.expanduser("~"), "$HOME")
    cmds, outs, neg = [], [], []

    def run(cid, argv):
        t = now()
        p = subprocess.run(argv, capture_output=True, text=True, env=env, timeout=1800)
        log = scrub(p.stdout + p.stderr)
        open(f"{W}/logs/{cid}.log", "w").write(log)
        cmds.append({"id": cid, "argv": [scrub(x) for x in argv], "exit_code": p.returncode, "started_utc": t, "log_sha256": hashlib.sha256(log.encode()).hexdigest(), "log_sanitised": True})
        print(f"{cid}: exit {p.returncode}", flush=True)
        return p, log

    def output(oid, path):
        outs.append({"id": oid, "path": os.path.relpath(path, W), "sha256": sha(path)})

    def negative(nid, stage, desc, argv, expect):
        p, log = run(nid, argv)
        neg.append({"id": nid, "stage": stage, "description": desc, "command_id": nid, "expected_failure": expect, "result": "pass" if p.returncode != 0 and expect in log else "fail"})

    # Minimal Swift resource dir (as scripts/ui-probes/run.py).
    RES = f"{W}/swift-res/lib/swift"
    os.makedirs(RES)
    for e in os.listdir(f"{SW}/lib/swift"):
        if e not in ("CoreFoundation", "Block", "dispatch", "os", "_FoundationCShims", "_foundation_unicode"):
            os.symlink(f"{SW}/lib/swift/{e}", f"{RES}/{e}")
    open(f"{RES}/module.modulemap", "w").write(open(f"{SW}/lib/swift/shims/module.modulemap").read().replace('header "', 'header "shims/'))
    swiftc = lambda t, s, tag, flags=FLAGS: [f"{SW}/bin/swiftc", "-target", t, "-sdk", s, "-resource-dir", RES, "-Xcc", "-isystem", "-Xcc", f"{SW}/lib/swift/clang/include",
                                            "-module-cache-path", f"{W}/mc-{tag}", "-Xcc", f"-fmodules-cache-path={W}/cmc-{tag}", *flags,
                                            "-load-plugin-executable", f"{a.macro_server}#SwiftUIMacros"]
    link = lambda t, s, objs, exe, x1=False: [f"{LLVM}/clang", "-target", t, "-isysroot", s, f"--ld-path={A64E if t.startswith('arm64e-') else LLVM + '/ld64.lld'}", "-mlinker-version=1000", *objs, f"-L{s}/usr/lib/swift",
                                              *[x for f in FRAMEWORKS for x in ("-framework", f)], *(["-Wl,-arch,arm64e.x1"] if x1 else []), "-o", exe]
    core = [f"{REPO}/examples/shared-core/Sources/ShareCore/{f}" for f in sorted(os.listdir(f"{REPO}/examples/shared-core/Sources/ShareCore")) if f.endswith(".swift")]
    lab = sorted(f"{EX}/Sources/IOSLab/{f}" for f in os.listdir(f"{EX}/Sources/IOSLab") if f.endswith(".swift"))
    cn = f"{REPO}/examples/api-canaries/src"
    py = lambda *x: ["python3", "-I", *x]

    # Resources: compiled once per SDK family (actool takes the platform), the nib and strings are platform independent.
    run("nib-compile", py(f"{REPO}/scripts/ib/xib2nib.py", f"{EX}/Resources/BadgeView.xib", f"{W}/out/BadgeView.nib"))
    run("strings-compile", py(f"{REPO}/scripts/l10n/l10n.py", "xcstrings", f"{EX}/Resources/Localizable.xcstrings", f"{W}/out/lproj"))
    res_ok = os.path.isfile(f"{W}/out/BadgeView.nib") and os.path.isdir(f"{W}/out/lproj")
    if res_ok:
        output("nib", f"{W}/out/BadgeView.nib")
    shutil.copytree(f"{EX}/Resources/Assets.xcassets", f"{W}/out/Assets.xcassets")
    fill_images(f"{W}/out/Assets.xcassets")
    car = {}
    for plat in (p for p in ("iphoneos", "iphonesimulator") if p in want):
        os.makedirs(f"{W}/out/car-{plat}")
        p, _ = run(f"actool-{plat}", py(f"{REPO}/scripts/swiftbuild/standins/actool.py", f"{W}/out/Assets.xcassets", "--compile", f"{W}/out/car-{plat}", "--platform", plat,
                                         "--minimum-deployment-target", DEPLOY, "--app-icon", "AppIcon", "--target-device", "iphone", "--target-device", "ipad",
                                         "--output-format", "human-readable-text", "--output-partial-info-plist", f"{W}/out/car-{plat}/partial.plist"))
        car[plat] = p.returncode == 0 and os.path.isfile(f"{W}/out/car-{plat}/Assets.car")
        if car[plat]:
            output(f"assets-car-{plat}", f"{W}/out/car-{plat}/Assets.car")
    # Metal: Resources/Lab.metal -> default.metallib, one library per SDK family. Compiled natively on Linux (4.INIX-534, scripts/appletools/msl.py).
    mlib = {}
    for plat in (p for p in ("iphoneos", "iphonesimulator") if p in want):
        p, _ = run(f"metal-{plat}", py(f"{REPO}/scripts/appletools/msl.py", "compile", f"{EX}/Resources/Lab.metal", f"{W}/out/default-{plat}.metallib", plat + "27"))
        mlib[plat] = p.returncode == 0 and os.path.isfile(f"{W}/out/default-{plat}.metallib")
        if mlib[plat]:
            output(f"metallib-{plat}", f"{W}/out/default-{plat}.metallib")
    lprojs = sorted(f"{W}/out/lproj/{d}" for d in os.listdir(f"{W}/out/lproj")) if os.path.isdir(f"{W}/out/lproj") else []

    built, signed = {}, {}
    for tid, (sdkn, triple, plat, arch) in sel.items():
        s = sdk(sdkn)
        o = lambda n: f"{W}/out/{tid}-{n}.o"
        x1 = arch == "arm64e.x1"
        sc = swiftc(triple, s, tid, [*FLAGS, *x1_objects.SWIFT_CPA] if x1 else FLAGS)
        debug = ["-g"] if tid == "device" else []
        cpa = (x1_objects.X1_CPU if X1C else x1_objects.CLANG_CPA) if x1 else []
        cc = X1C if x1 and X1C else f"{LLVM}/clang"
        steps = [("sharecore", [*sc, *debug, "-module-name", "ShareCore", "-emit-module", "-emit-module-path", f"{W}/out/{tid}/ShareCore.swiftmodule", "-wmo", "-c", *core, "-o", o("sharecore")]),
                 ("lab", [*sc, *debug, "-module-name", "IOSLab", "-I", f"{W}/out/{tid}", "-wmo", "-c", *lab, "-o", o("lab")]),
                 ("shim", [cc, "-target", triple, "-isysroot", s, *cpa, "-c", f"{cn}/compiler_rt_shim.c", "-o", o("shim")])]
        if tid.startswith("device"):
            steps += [("canary-swift", [*sc, "-module-name", "Canaries", "-c", f"{cn}/canaries.swift", "-o", o("canary-swift")]),
                      ("canary-objc", [cc, "-target", triple, "-isysroot", s, *cpa, "-fobjc-arc", "-Dmain=inix_canary_main", "-c", f"{cn}/canaries.m", "-o", o("canary-objc")])]
        os.makedirs(f"{W}/out/{tid}")
        okc = True
        for n, argv in steps:
            swift_ir = x1 and X1C and argv[0].endswith("swiftc")  # Swift 6.4.1's LLVM cannot do PAuthLR: IR out, patched clang in
            if swift_ir:
                argv = [{"-c": "-emit-ir"}.get(x, x) for x in argv]
                argv[argv.index("-o") + 1] = o(n) + ".ll"
            p, _ = run(f"{tid}-{n}-compile", argv)
            if swift_ir and p.returncode == 0:
                try:
                    x1_objects.ir_to_object(o(n) + ".ll", o(n), X1C, s, triple)
                except Exception as e:
                    print(f"{tid}-{n}-x1clang: {e}", flush=True); p.returncode = 1
            okc = okc and p.returncode == 0
            if p.returncode == 0:
                if x1: x1_objects.retag(o(n))
                output(f"{tid}-{n}-obj", o(n))
        ok, xok, dwarf_ok = False, True, True
        if okc:
            exe = f"{W}/out/{tid}/IOSLab"
            l1, _ = run(f"{tid}-link", link(triple, s, [o("lab"), o("sharecore"), o("shim")], exe, arch == "arm64e.x1"))
            if l1.returncode == 0:
                output(f"{tid}-exe", exe)
                if x1:  # Hardware-Checked Pointer Arithmetic: the image holds FEAT_CPA `addpt` (an arm64e image does not)
                    c, _ = run(f"{tid}-addpt", ["sh", "-c", f"{LLVM}/llvm-objdump -d --no-show-raw-insn '{exe}' | grep -q addpt"])
                    xok = c.returncode == 0
                    if X1C:  # FEAT_PAuth_LR: pacibsppc and retabsppc/autibsppc, like Xcode 27's arm64e.x1 code
                        c, _ = run(f"{tid}-pauthlr", ["sh", "-c", f"{LLVM}/llvm-objdump -d --no-show-raw-insn '{exe}' | grep -q pacibsppc && {LLVM}/llvm-objdump -d --no-show-raw-insn '{exe}' | grep -q retabsppc"])
                        xok = xok and c.returncode == 0
                cdir = f"{W}/out/car-{plat}"
                spec = {"kind": "app", "platform": plat, "name": "IOSLab", "bundle_id": "uk.co.dynacom.inix.ioslab", "min_os": DEPLOY, "sdk": {"canonical": f"{plat}{SDKV}", "version": SDKV},
                        "executable": exe, "partial_plists": [f"{EX}/Resources/Info.plist", f"{cdir}/partial.plist"], "privacy": f"{EX}/Resources/PrivacyInfo.xcprivacy",
                        "assets_car": f"{cdir}/Assets.car", "resources": [f"{W}/out/BadgeView.nib", *lprojs, f"{W}/out/{tid}/default.metallib"]}
                if tid == "device":
                    dwarf = f"{exe}.dwarf"
                    dsym, _ = run("device-dsym", [f"{LLVM}/dsymutil", "--flat", "-o", dwarf, exe])
                    dwarf_ok = dsym.returncode == 0 and os.path.isfile(dwarf)
                    if dwarf_ok:
                        spec["dwarf"] = {"IOSLab.app": os.path.basename(dwarf)}
                        output("device-dwarf", dwarf)
                if mlib[plat]: shutil.copy(f"{W}/out/default-{plat}.metallib", f"{W}/out/{tid}/default.metallib")
                if res_ok and car[plat] and mlib[plat]:
                    json.dump(spec, open(f"{W}/out/{tid}/spec.json", "w"))
                    run(f"{tid}-assemble", py(f"{REPO}/scripts/bundle/assemble.py", f"{W}/out/{tid}/spec.json", f"{W}/out/{tid}"))
                app = f"{W}/out/{tid}/IOSLab.app"
                if os.path.isdir(app):
                    output(f"{tid}-plist", f"{app}/Info.plist")
                    v, _ = run(f"{tid}-assert", py(f"{HERE}/verify.py", app, "--platform", plat, "--arch", arch, "--minos", DEPLOY, "--sdk", SDKV, "--sources", f"{EX}/Sources"))
                    ok = v.returncode == 0
                    # 11.INIX-548: ad hoc signing on Linux, checked with scripts/signing/adhoc.py
                    signed[tid] = ok and sign_stage(REPO)(run, REPO, a.rcodesign, tid, app, f"{W}/out/{tid}/signed/IOSLab.app")
                    if signed[tid]: output(f"{tid}-signed-exe", f"{W}/out/{tid}/signed/IOSLab.app/IOSLab")
                if tid.startswith("device"):  # the gate knows platform id 2 (ios) only, not the simulator id 7
                    gexe = f"{W}/out/{tid}/IOSLab-gate"
                    l2, _ = run(f"{tid}-link-gate", link(triple, s, [o("lab"), o("sharecore"), o("shim"), o("canary-swift"), o("canary-objc")], gexe, arch == "arm64e.x1"))
                    if l2.returncode == 0:
                        output(f"{tid}-gate-exe", gexe)
                    g, _ = run(f"{tid}-gate", py(f"{REPO}/scripts/api-canaries/gate.py", "check", "--binary", gexe, "--platform", "ios", "--floor", "27.1"))  # 5.INIX-518: the iOS matrix floor, met by the 27.1 SDK
                    ok = ok and g.returncode == 0 and l2.returncode == 0
                    negative("neg-gate-floor-27.9" + tid[6:], "packaging", f"{tid} build must fail the 028 gate at floor 27.9 (SDK 27.1)", py(f"{REPO}/scripts/api-canaries/gate.py", "check", "--binary", gexe, "--platform", "ios", "--floor", "27.9"), "is below the iOS floor 27.9")
        built[tid] = ok and xok and dwarf_ok

        # Negative tests on the bundle assertions: mutated copies must be rejected.
        app = f"{W}/out/{tid}/IOSLab.app"
        if built[tid]:
            def mutant(mid, fn):
                bad = f"{W}/out/{tid}/mut-{mid}/IOSLab.app"
                shutil.copytree(app, bad)
                p = f"{bad}/Info.plist"
                info = plistlib.load(open(p, "rb"))
                fn(bad, info)
                plistlib.dump(info, open(p, "wb"))
                return bad
            base = py(f"{HERE}/verify.py")
            tail = ["--platform", plat, "--arch", arch, "--sources", f"{EX}/Sources"]
            cases = (("no-camera-usage", "Info.plist without NSCameraUsageDescription while AVCaptureDevice is used", lambda b, i: i.pop("NSCameraUsageDescription"), "FAIL usage string NSCameraUsageDescription"),
                     ("no-photo-usage", "Info.plist without NSPhotoLibraryUsageDescription while PHPhotoLibrary is used", lambda b, i: i.pop("NSPhotoLibraryUsageDescription"), "FAIL every protected API used in the sources has its usage string"),
                     ("empty-location-usage", "empty NSLocationWhenInUseUsageDescription", lambda b, i: i.update(NSLocationWhenInUseUsageDescription=" "), "FAIL usage string NSLocationWhenInUseUsageDescription"),
                     ("no-ipad-orientations", "iPad-only key UISupportedInterfaceOrientations~ipad removed", lambda b, i: i.pop("UISupportedInterfaceOrientations~ipad"), "FAIL iPad key UISupportedInterfaceOrientations~ipad"),
                     ("iphone-only-family", "UIDeviceFamily [1] instead of [1, 2]", lambda b, i: i.update(UIDeviceFamily=[1]), "FAIL UIDeviceFamily is [1, 2]"),
                     ("no-scene-manifest", "Info.plist without UIApplicationSceneManifest", lambda b, i: i.pop("UIApplicationSceneManifest"), "FAIL scene manifest: UIApplicationSceneManifest is a dictionary"),
                     ("single-scene", "UIApplicationSupportsMultipleScenes false", lambda b, i: i["UIApplicationSceneManifest"].update(UIApplicationSupportsMultipleScenes=False), "FAIL scene manifest: UIApplicationSupportsMultipleScenes"),
                     ("no-assets-car", "Assets.car removed", lambda b, i: os.remove(f"{b}/Assets.car"), "FAIL Assets.car holds"),
                     ("no-nib", "BadgeView.nib removed", lambda b, i: os.remove(f"{b}/BadgeView.nib"), "FAIL BadgeView.nib"),
                     ("no-arabic-strings", "ar.lproj removed", lambda b, i: shutil.rmtree(f"{b}/ar.lproj"), "FAIL ar.lproj/Localizable.strings"))
            for mid, desc, fn, want in cases:
                negative(f"neg-{mid}-{tid}", "packaging", f"{tid}: {desc} must be rejected", [*base, mutant(mid, fn), *tail], want)
            other = "iphonesimulator" if plat == "iphoneos" else "iphoneos"
            negative(f"neg-wrong-platform-{tid}", "link", f"{tid}: bundle asserted as {other} must be rejected", [*base, app, "--platform", other, "--arch", arch], f"FAIL LC_BUILD_VERSION platform {other}")
            negative(f"neg-wrong-arch-{tid}", "link", f"{tid}: bundle asserted as the other architecture must be rejected", [*base, app, "--platform", plat, "--arch", "arm64e" if arch == "arm64" else "arm64"], "FAIL Mach-O architecture")
            if arch.startswith("arm64e"):
                swap = "arm64e" if arch == "arm64e.x1" else "arm64e.x1"
                negative(f"neg-swapped-arm64e-subtype-{tid}", "link", f"{tid}: bundle asserted as {swap} must be rejected", [*base, app, "--platform", plat, "--arch", swap], "FAIL Mach-O architecture")
            negative(f"neg-wrong-minos-{tid}", "link", f"{tid}: bundle asserted at minos 99.0 must be rejected", [*base, app, "--platform", plat, "--arch", arch, "--minos", "99.0"], "FAIL LC_BUILD_VERSION platform")
            negative(f"neg-wrong-sdk-{tid}", "link", f"{tid}: bundle asserted at SDK 26.0 must be rejected", [*base, app, "--platform", plat, "--arch", arch, "--sdk", "26.0"], "FAIL LC_BUILD_VERSION platform")
        negative(f"neg-unavailable-api-{tid}", "compile", f"{tid}: a symbol marked @available(iOS 99) must not compile at deployment 27.0", [*sc, "-module-name", "Neg", "-typecheck", f"{EX}/Negative/unavailable_api.swift"], "is only available in iOS 99")
        negative(f"neg-appkit-{tid}", "compile", f"{tid}: import AppKit must not compile for iOS", [*sc, "-module-name", "Neg", "-typecheck", f"{EX}/Negative/macos_only_api.swift"], "no such module 'AppKit'")
        # Control: without -enable-cross-import-overlays PhotosPicker is not found.
        negative(f"neg-no-cross-import-{tid}", "compile", f"{tid}: Permissions.swift without -enable-cross-import-overlays must fail ('cannot find PhotosPicker')",
                 [*swiftc(triple, s, tid, ["-swift-version", "6", "-parse-as-library"]), "-module-name", "IOSLab", "-I", f"{W}/out/{tid}", "-typecheck", *lab], "cannot find 'PhotosPicker' in scope")
    if OWNER in sel:  # the checks that no target owns, and the one link that reads the device objects: the part with the device runs them, no other part does
        # arm64e.x1: the compiler front ends do not support it (6.INIX-159).
        xc = f"{W}/out/x1-clang.o"
        run("x1-clang-compile", [f"{LLVM}/clang", "-target", "arm64e.x1-apple-ios27.0", "-isysroot", sdk("iPhoneOS"), "-c", f"{cn}/compiler_rt_shim.c", "-o", xc])
        # Recorded, not asserted: a future clang that emits real x1 objects would be a better input, not a failure of this build.
        negative("neg-x1-swiftc", "compile", "swiftc 6.4.1 must reject the arm64e.x1 triple", [*swiftc("arm64e.x1-apple-ios27.0", sdk("iPhoneOS"), "x1"), "-module-name", "X1", "-typecheck", f"{EX}/Negative/unavailable_api.swift"], "unsupported target architecture: 'arm64e.x1'")
        # A device-triple link against the simulator SDK must fail.
        negative("neg-device-triple-simulator-sdk", "link", "arm64-apple-ios object linked against the iPhoneSimulator SDK must fail",
                 link(TARGETS["device"][1], sdk("iPhoneSimulator"), [f"{W}/out/device-lab.o", f"{W}/out/device-sharecore.o", f"{W}/out/device-shim.o"], f"{W}/out/neg-link"), "incompatible with")

    # ---------------------------------------------------------------- evidence
    allok = all(built.values()) and len(built) == len(sel) and all(signed.values()) and len(signed) == len(sel) and all(n["result"] == "pass" for n in neg) and res_ok and all(car.values()) and all(mlib.values())
    S = lambda pred, outp, why: ({"status": "pass", "command_ids": [c["id"] for c in cmds if pred(c["id"]) and c["exit_code"] == 0], "output_ids": [o["id"] for o in outs if outp(o["id"])]} if allok
                                 else {"status": "fail", "command_ids": [], "output_ids": [], "reason": why})
    ns = lambda why, st="not_run": {"status": st, "command_ids": [], "output_ids": [], "reason": why}
    insp = {e["sdk"].split("/")[0].split(".")[0]: e["tree_sha256"] for e in json.load(open(f"{DL}/xcode-27-cirrus/inspect.json"))}
    ver = plistlib.load(open(f"{DL}/xcode-27-cirrus/meta/version.plist", "rb"))
    assert ver["ProductBuildVersion"] == "27A9275", ver
    inputs = [{"id": f"{n.lower()}-sdk-27.0", "kind": "sdk", "sha256": insp[n], "produced_on": "linux-x86_64",
               "provenance": {"origin": "Xcode 27.1 (27A9275) SDK extracted from the public third-party Cirrus Labs tart image ghcr.io/cirruslabs/macos-tahoe-xcode:27.1 (docs/research/inix-006-sdk-extraction.md); sha256 is the SDK tree hash from inspect.json",
                              "retrieved_utc": "2026-10-17T00:00:00Z", "authenticated": False}} for n in ("iPhoneOS", "iPhoneSimulator")]
    h = hashlib.sha256()
    for d in (EX, f"{REPO}/examples/shared-core/Sources", f"{REPO}/examples/api-canaries"):
        for root, _, fs in sorted(os.walk(d)):
            for f in sorted(fs):
                h.update(open(os.path.join(root, f), "rb").read())
    inputs.append({"id": "ios-lab-sources", "kind": "source", "sha256": h.hexdigest(), "produced_on": "linux-x86_64",
                   "provenance": {"origin": "examples/ios-ipados-lab, examples/shared-core/Sources, examples/api-canaries (file contents in path order)", "retrieved_utc": now(), "authenticated": False}})
    if VA:
        inputs.append({"id": "viraptor-actool", "kind": "toolchain", "sha256": sha(VA), "produced_on": "linux-x86_64",
                       "provenance": {"origin": "viraptor/actool at the commit pinned in docs/research/inix-078-tool-standins.md, built from source by 3.INIX-078", "retrieved_utc": now(), "authenticated": False}})
    git = lambda *x: subprocess.run(["git", "-C", REPO, *x], capture_output=True, text=True).stdout.strip()
    tool = lambda name, argv, path: {"name": name, "version": next(iter((subprocess.run(argv, capture_output=True, text=True, env=env).stdout or "?").splitlines()), "?").strip(), "sha256": sha(path)}
    cover = []
    for csv_id in ("uikit-scene-lifecycle", "uikit-launch-screen", "ipad-multiwindow"):
        cover.append({"csv_id": csv_id, "platform": "iOS", "assertion": "package", "result": "pass" if allok else "fail"})
        cover.append({"csv_id": csv_id, "platform": "iOS", "assertion": "runtime", "result": "unverified"})
    for csv_id in ("photosui-picker", "uidocumentpicker", "avcapture"):
        for ass in ("compile", "link"):
            cover.append({"csv_id": csv_id, "platform": "iOS", "assertion": ass, "result": "pass" if allok else "fail"})
        cover.append({"csv_id": csv_id, "platform": "iOS", "assertion": "runtime", "result": "unverified"})
    for ass in ("compile", "link", "package"):
        cover.append({"csv_id": "arm64e-x1", "platform": "iOS", "assertion": ass, "result": ("pass" if allok else "fail") if A64E and "device-arm64e-x1" in sel else "not_run"})
    cover.append({"csv_id": "arm64e-x1", "platform": "iOS", "assertion": "runtime", "result": "unverified"})
    summary = {t: built[t] for t in built}
    part_note = f"Part {a.part} only (targets {', '.join(sel)}). " if a.part else ""
    ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-235" if A64E else "INIX-029", "created_utc": now(),
          "host": {"os": "Linux", "arch": "x86_64", "kernel": platform.release(), "apple_build_execution": False},
          "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain"))},
          "tools": [tool("clang-llvm-23.1.3", [f"{LLVM}/clang", "--version"], f"{LLVM}/clang"), tool("ld64.lld-23.1.3", [f"{LLVM}/ld64.lld", "--version"], f"{LLVM}/ld64.lld"),
                    tool("swiftc-6.4.1", [f"{SW}/bin/swiftc", "--version"], f"{SW}/bin/swiftc")] + ([tool("ld64.lld-arm64e-patched", [A64E, "--version"], A64E)] if A64E else []),
          "inputs": inputs, "commands": cmds, "outputs": outs,
          "stages": {"source_inspection": ns("no source inspection beyond the build; Info.plist key names come from documentation and were not compared with an Xcode-built bundle"),
                     "compile": S(lambda i: i.endswith("-compile") and not i.startswith("neg"), lambda i: i.endswith("-obj"), "a compile step failed"),
                     "link": S(lambda i: i.endswith(("-link", "-link-gate")), lambda i: i.endswith(("-exe", "-gate-exe")), "a link step failed"),
                     "resource_processing": S(lambda i: i.startswith(("actool-", "nib-", "strings-", "metal-")), lambda i: i.startswith(("assets-car", "nib", "metallib-")), "a resource step failed"),
                     "packaging": S(lambda i: i.endswith(("-assemble", "-assert", "-gate", "-dsym")), lambda i: i.endswith(("-plist", "-dwarf")), "assembly or an assertion failed"),
                     "signing": S(lambda i: "-sign-" in i or "-adhoc-" in i, lambda i: i.endswith("-signed-exe"), "an ad hoc signing step or its check failed"),
                     "runtime": ns("no Apple device or simulator host; nothing was executed, so no permission prompt, document picker, window, scene or layout behaviour is verified", "unverified"),
                     "distribution": ns("no distribution identity or service used", "unverified")},
          "negative_tests": neg, "coverage": cover,
          "conclusion": {"result": "partial" if allok else "fail",
                         "statement": f"{part_note}iOS device (arm64) and simulator (arm64; no x86_64: iNIX builds arm64 only, 10.INIX-942), deployment 27.0, builds of examples/ios-ipados-lab linking ShareCore were compiled, linked and bundled, signed ad hoc on Linux (checked with scripts/signing/adhoc.py), with Assets.car, a nib, localised strings and a privacy manifest, and passed the Mach-O, Info.plist, scene-manifest and usage-string assertions: {summary}. The device build also passed the 028 canary gate at floor 27.0. {len(neg)} negative tests. Nothing was executed. "
                         + ("Also device arm64e and arm64e.x1 (patched ld64.lld, cpusubtype ARM64E and ARM64E_X1 with the versioned ptrauth ABI flag, chained fixups); the x1 slice is arm64e code linked as x1, because clang emits plain arm64 for the x1 triple and swiftc rejects it. " if A64E
                            else "arm64e and arm64e.x1 were not built (no patched linker). ") + "Neither slice was executed."}}
    json.dump(ev, open(a.out, "w"), indent=1)
    open(a.out, "a").write("\n")
    # INIX-610: the products, for the launch check of `inix build` (scripts/launch-static/check.py verdict --product-json): the ad hoc signed bundles by slice
    prod = {tid: f"{W}/out/{tid}/signed/IOSLab.app" for tid in sel if signed.get(tid)}
    json.dump({"schema": "inix-product-v1", "product": prod.get("device"), "platform": "ios", "products": prod}, open(f"{W}/product.json", "w"), indent=1, sort_keys=True)
    if a.schema:
        import jsonschema
        jsonschema.Draft202012Validator(json.load(open(a.schema))).validate(ev)
        print("schema ok")
    print(json.dumps(summary)); print("negatives:", [(n["id"], n["result"]) for n in neg]); print("ALL OK" if allok else "NOT ALL OK")
    sys.exit(0 if allok else 1)


if __name__ == "__main__":
    main()
