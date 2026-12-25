#!/usr/bin/env python3
"""10.INIX-526 (gap G11): build examples/ios-ipados-lab as a Mac Catalyst .app on x86-64 Linux, sign it ad hoc and check it. Nothing is executed here; the Mac VM run is scripts/catalyst-lab/vm_check.sh.

  systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M nice -n19 \
    python3 -I scripts/catalyst-lab/run.py --downloads DIR --work DIR --repo REPO --viraptor-actool FILE --rcodesign BIN --out results.json [--artefact FILE.zip] [--part K/2]

13.INIX-905: CI runs one cell per --part. Part 1 (`universal`, the name stays for the cell ids; the app has arm64 only since 10.INIX-939) builds, signs and checks the app. Part 2 (`api`) holds the checks that need no build. A part record covers its own checks only.
Direct swiftc and clang with explicit -sdk, as scripts/ios-lab/run.py, but against the MacOSX SDK for `arm64-apple-ios<ver>-macabi` (no x86_64: 10.INIX-939): UIKit and the other iOS-only frameworks come from the SDK's
System/iOSSupport (`-Fsystem`, `-F` and `-L` for it). The thin arm64 executable is the app executable. Resources: nib (xib2nib), strings (l10n), Assets.car (actool stand-in, platform macosx with
--ui-framework-family uikit, as Xcode runs it) and default.metallib (compiled natively on Linux by scripts/appletools/msl.py, target air64-apple-ios<ver>-macabi). The Contents/ bundle is laid out by scripts/bundle/assemble.py
(spec key `catalyst`), then signed ad hoc with rcodesign (hardened runtime, the committed sandbox entitlements) and asserted by scripts/catalyst-lab/verify.py.
"""
import argparse, concurrent.futures, hashlib, json, os, plistlib, re, shutil, subprocess, sys, time, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import labfiles

sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
now = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
FRAMEWORKS = ["Foundation", "SwiftUI", "UIKit", "AVFoundation", "Photos", "PhotosUI", "CoreLocation", "UniformTypeIdentifiers"]
FLAGS = ["-swift-version", "6", "-parse-as-library", "-Xfrontend", "-enable-cross-import-overlays"]  # swift-driver on Linux omits the overlays (6.INIX-160)
SDKV = "27.0"  # 5.INIX-518: the stable (Xcode 27.1) image still ships a 27.0 MacOSX SDK (scripts/sdk/xcode_images.py STABLE); only iPhoneOS is 27.1. The deployment floor is 27.0 too
DEPLOY = os.environ.get("INIX_DEPLOYMENT_TARGET", "27.0")
ARCHS = ("arm64",)   # 10.INIX-939: iNIX makes arm64 macOS apps only, so the Catalyst app has no x86_64 slice
# 13.INIX-905: --part K/N runs the units of PARTS[K-1] and nothing else, so CI runs one cell per part and no cell is long. The app is arm64 only (10.INIX-939), so the
# architectures cannot be parts of their own: part 1 builds the arch and the resources at the same time (one thread each). The units of a part run in the order of PARTS.
# scripts/ci/selftest_toolchain_split.py proves the split.
PARTS = (("universal",), ("api",))
APP_ID = "uk.co.dynacom.inix.ioslab"
# Xcode 27.0 (27A266a) and the MacOSX27.0 SDK (SystemVersion.plist ProductBuildVersion): the DT* keys Xcode 26.0 wrote into the oracle app (run 40829325504).
TOOLCHAIN = {"DTCompiler": "com.apple.compilers.llvm.clang.1_0", "DTPlatformBuild": "26A425", "DTSDKBuild": "26A425", "DTXcode": "2701", "DTXcodeBuild": "27A9275"}
FAMILIES = {"ipad": [2], "mac": [6]}  # TARGETED_DEVICE_FAMILY 1,2 gives UIDeviceFamily [2], 1,2,6 (Optimize for Mac) gives [6] (Xcode 26.0 and 27.0, run 40822488218)


def select_units(part):
    """The units that a --part K/N run does: all of them when `part` is None."""
    if part is None:
        return [u for p in PARTS for u in p]
    m = re.fullmatch(r"(\d+)/(\d+)", part)
    if not m or int(m[2]) != len(PARTS) or not 1 <= int(m[1]) <= len(PARTS):
        sys.exit(f"--part {part!r}: expected K/{len(PARTS)} with 1 <= K <= {len(PARTS)}")
    return list(PARTS[int(m[1]) - 1])


def main():
    ap = argparse.ArgumentParser()
    for n in ("downloads", "work", "repo", "out", "viraptor-actool", "rcodesign"):
        ap.add_argument("--" + n, required=True)
    ap.add_argument("--artefact", help="also write the signed app as a ditto-style zip here (the Mac VM check reads examples/runtime-artefacts/CatalystLab-maccatalyst-universal.zip)")
    ap.add_argument("--part", help=f"K/{len(PARTS)}: run only the units of part K (13.INIX-905); default every unit")
    ap.add_argument("--family", choices=sorted(FAMILIES), default="ipad", help="UIDeviceFamily of the app: ipad [2] or mac [6]")
    ap.add_argument("--macro-server", default=os.path.expanduser("~/.swiftpm/swift-sdks/darwin.artifactbundle/OpenAppleMacrosServer"), help="open reimplementation of Apple's macro plugins; read only")
    a = ap.parse_args()
    units = select_units(a.part)
    DL, W, REPO = (os.path.abspath(x) for x in (a.downloads, a.work, a.repo))
    RCS = os.path.abspath(a.rcodesign)
    SW = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr"
    LLVM = f"{DL}/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"
    EX = f"{REPO}/examples/ios-ipados-lab"
    MAC = f"{DL}/xcode-27-cirrus/sdks/MacOSX.platform/Developer/SDKs/MacOSX.sdk"
    IOSSUP = f"{MAC}/System/iOSSupport"
    env = {k: v for k, v in os.environ.items() if k != "LD_LIBRARY_PATH"}
    env["INIX_VIRAPTOR_ACTOOL"] = os.path.abspath(a.viraptor_actool)
    shutil.rmtree(W, ignore_errors=True)
    os.makedirs(f"{W}/logs"); os.makedirs(f"{W}/out")
    scrub = lambda s: s.replace(W, "$WORK").replace(DL, "$DOWNLOADS").replace(REPO, "$REPO").replace(a.viraptor_actool, "$VIRAPTOR_ACTOOL").replace(os.path.expanduser("~"), "$HOME")
    cmds, outs, neg, checks = [], [], [], []

    def run(cid, argv, extra_env=None):
        t = now()
        p = subprocess.run(argv, capture_output=True, text=True, env={**env, **(extra_env or {})}, timeout=3600)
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

    def check(cid, desc, ok):
        checks.append({"id": cid, "description": desc, "result": "pass" if ok else "fail"})
        print(("ok   " if ok else "FAIL ") + desc, flush=True)
        return ok

    # Minimal Swift resource dir (as scripts/ios-lab/run.py).
    RES = f"{W}/swift-res/lib/swift"
    os.makedirs(RES)
    for e in os.listdir(f"{SW}/lib/swift"):
        if e not in ("CoreFoundation", "Block", "dispatch", "os", "_FoundationCShims", "_foundation_unicode"):
            os.symlink(f"{SW}/lib/swift/{e}", f"{RES}/{e}")
    open(f"{RES}/module.modulemap", "w").write(open(f"{SW}/lib/swift/shims/module.modulemap").read().replace('header "', 'header "shims/'))
    swiftc = lambda t, tag, flags=FLAGS: [f"{SW}/bin/swiftc", "-target", t, "-sdk", MAC, "-Fsystem", f"{IOSSUP}/System/Library/Frameworks", "-resource-dir", RES,
                                          "-Xcc", "-isystem", "-Xcc", f"{SW}/lib/swift/clang/include", "-module-cache-path", f"{W}/mc-{tag}", "-Xcc", f"-fmodules-cache-path={W}/cmc-{tag}", *flags,
                                          "-load-plugin-executable", f"{a.macro_server}#SwiftUIMacros"]
    link = lambda t, objs, exe, ld=f"{LLVM}/ld64.lld": [f"{LLVM}/clang", "-target", t, "-isysroot", MAC, f"--ld-path={ld}", "-mlinker-version=1000", *objs, f"-F{IOSSUP}/System/Library/Frameworks",
                                                       f"-L{MAC}/usr/lib/swift", f"-L{IOSSUP}/usr/lib/swift", *[x for f in FRAMEWORKS for x in ("-framework", f)], "-Wl,-rpath,@executable_path/../Frameworks", "-Wl,-fixup_chains", "-o", exe]  # the rpath Xcode adds to an app
    core = [f"{REPO}/examples/shared-core/Sources/ShareCore/{f}" for f in sorted(os.listdir(f"{REPO}/examples/shared-core/Sources/ShareCore")) if f.endswith(".swift")]
    lab = sorted(f"{EX}/Sources/IOSLab/{f}" for f in os.listdir(f"{EX}/Sources/IOSLab") if f.endswith(".swift"))
    py = lambda *x: ["python3", "-I", *x]

    # ---------------------------------------------------------------- resources and compile (unit universal)
    # The resources and one build per architecture are independent of each other, so they run at the same time (13.INIX-905: three threads, the work is in the subprocesses).
    def resources():
        run("nib-compile", py(f"{REPO}/scripts/ib/xib2nib.py", f"{EX}/Resources/BadgeView.xib", f"{W}/out/BadgeView.nib"))
        run("strings-compile", py(f"{REPO}/scripts/l10n/l10n.py", "xcstrings", f"{EX}/Resources/Localizable.xcstrings", f"{W}/out/lproj", "--encoding", "xml16"))  # a Catalyst bundle is a macOS bundle: UTF-16 XML, not binary (Xcode 26.0 and 27.0)
        res_ok = os.path.isfile(f"{W}/out/BadgeView.nib") and os.path.isdir(f"{W}/out/lproj")
        if res_ok:
            output("nib", f"{W}/out/BadgeView.nib")
        shutil.copytree(f"{EX}/Resources/Assets.xcassets", f"{W}/out/Assets.xcassets")
        labfiles.fill_images(f"{W}/out/Assets.xcassets")
        os.makedirs(f"{W}/out/car")
        p, _ = run("actool-maccatalyst", py(f"{REPO}/scripts/swiftbuild/standins/actool.py", f"{W}/out/Assets.xcassets", "--compile", f"{W}/out/car", "--platform", "macosx", "--ui-framework-family", "uikit",
                                            "--minimum-deployment-target", DEPLOY, "--app-icon", "AppIcon", "--target-device", "ipad",
                                            "--output-format", "human-readable-text", "--output-partial-info-plist", f"{W}/out/car/partial.plist"), {"INIX_ACTOOL_XCODE": "27"})  # 10.INIX-544: the stand-in writes the Catalyst car and AppIcon.icns itself (scripts/assets/catalystcar.py, icnscat.py), byte-equal to Xcode 27.0 for the lab
        car = p.returncode == 0 and os.path.isfile(f"{W}/out/car/Assets.car")
        if car:
            output("assets-car", f"{W}/out/car/Assets.car")
            if os.path.isfile(f"{W}/out/car/AppIcon.icns"): output("app-icon-icns", f"{W}/out/car/AppIcon.icns")
        mplat = "maccatalyst27d27" if DEPLOY.startswith("27") else "maccatalyst27"
        p, _ = run("metal-maccatalyst", py(f"{REPO}/scripts/appletools/msl.py", "compile", f"{EX}/Resources/Lab.metal", f"{W}/out/default.metallib", mplat))
        mlib = p.returncode == 0 and os.path.isfile(f"{W}/out/default.metallib")
        if mlib:
            output("metallib", f"{W}/out/default.metallib")
        return res_ok, car, mlib

    def build_arch(arch):
        """The thin executable of one architecture, or None when a compile or the link failed."""
        triple = f"{arch}-apple-ios{DEPLOY}-macabi"
        sc = swiftc(triple, arch)
        o = lambda n: f"{W}/out/{arch}-{n}.o"
        os.makedirs(f"{W}/out/{arch}")
        okc_a = True
        for n, argv in (("sharecore", [*sc, "-module-name", "ShareCore", "-emit-module", "-emit-module-path", f"{W}/out/{arch}/ShareCore.swiftmodule", "-wmo", "-c", *core, "-o", o("sharecore")]),
                        ("lab", [*sc, "-module-name", "IOSLab", "-I", f"{W}/out/{arch}", "-wmo", "-c", *lab, "-o", o("lab")])):
            p, _ = run(f"{arch}-{n}-compile", argv)
            okc_a = okc_a and p.returncode == 0
            if p.returncode == 0:
                output(f"{arch}-{n}-obj", o(n))
        if okc_a:
            exe = f"{W}/out/{arch}/IOSLab"
            p, _ = run(f"{arch}-link", link(triple, [o("lab"), o("sharecore")], exe))
            if p.returncode == 0:
                output(f"{arch}-exe", exe)
                return exe
        return None

    res_ok = car = mlib = ok = False
    lprojs = []
    thin = {}
    uni = f"{W}/out/IOSLab"
    app, sapp = f"{W}/out/unsigned/IOSLab.app", f"{W}/out/signed/IOSLab.app"
    ents = f"{EX}/Resources/Catalyst.entitlements"
    if "universal" in units:
        with concurrent.futures.ThreadPoolExecutor(max_workers=1 + len(ARCHS)) as pool:
            fres = pool.submit(resources)
            fthin = {arch: pool.submit(build_arch, arch) for arch in ARCHS}
            res_ok, car, mlib = fres.result()
            thin = {arch: f.result() for arch, f in fthin.items() if f.result()}
        lprojs = sorted(f"{W}/out/lproj/{d}" for d in os.listdir(f"{W}/out/lproj")) if os.path.isdir(f"{W}/out/lproj") else []
        okc = all(arch in thin for arch in ARCHS)
        if okc:
            uni = thin["arm64"]   # 10.INIX-939: no lipo merge, the thin arm64 executable is the app executable

    # ---------------------------------------------------------------- bundle and signature
    if "universal" in units and okc and res_ok and car and mlib:
        spec = {"kind": "app", "platform": "macosx", "catalyst": True, "name": "IOSLab", "bundle_id": APP_ID, "min_os": DEPLOY, "device_family": FAMILIES[a.family],
                "sdk": {"canonical": f"macosx{SDKV}", "version": SDKV}, "toolchain": TOOLCHAIN, "info": {"NSSupportsAutomaticTermination": True, "NSSupportsSuddenTermination": True}, "executable": uni, "partial_plists": [f"{EX}/Resources/Info.plist", f"{W}/out/car/partial.plist"],
                "privacy": f"{EX}/Resources/PrivacyInfo.xcprivacy", "assets_car": f"{W}/out/car/Assets.car", "resources": [f"{W}/out/BadgeView.nib", *lprojs, f"{W}/out/default.metallib", f"{W}/out/car/AppIcon.icns"]}
        os.makedirs(f"{W}/out/unsigned")
        json.dump(spec, open(f"{W}/out/unsigned/spec.json", "w"))
        run("assemble", py(f"{REPO}/scripts/bundle/assemble.py", f"{W}/out/unsigned/spec.json", f"{W}/out/unsigned"))
        if os.path.isdir(app):
            output("plist-unsigned", f"{app}/Contents/Info.plist")
            v, _ = run("assert-unsigned", py(f"{HERE}/verify.py", app, "--minos", DEPLOY, "--sdk", SDKV, "--sources", f"{EX}/Sources", "--family", a.family))
            os.makedirs(f"{W}/out/signed")
            shutil.copytree(app, sapp, symlinks=True)
            s, _ = run("sign-adhoc", [RCS, "sign", "--code-signature-flags", "runtime", "--entitlements-xml-file", ents, "--binary-identifier", APP_ID, sapp])
            if s.returncode == 0:
                output("exe-signed", f"{sapp}/Contents/MacOS/IOSLab")
                output("code-resources", f"{sapp}/Contents/_CodeSignature/CodeResources")
                v2, _ = run("assert-signed", py(f"{HERE}/verify.py", sapp, "--minos", DEPLOY, "--sdk", SDKV, "--sources", f"{EX}/Sources", "--family", a.family,
                                                "--require-signed", "--rcodesign", RCS, "--entitlements", ents))
                ok = v.returncode == 0 and v2.returncode == 0
    if "universal" in units:
        check("app-built", "the arm64 Catalyst .app was assembled, signed and passed the unsigned and signed assertions", ok)

    # ---------------------------------------------------------------- negative tests
    if ok:
        def mutant(mid, fn, signed=False):
            bad = f"{W}/out/mut-{mid}/IOSLab.app"
            shutil.copytree(sapp if signed else app, bad, symlinks=True)
            info = plistlib.load(open(f"{bad}/Contents/Info.plist", "rb"))
            fn(bad, info)
            if os.path.isdir(f"{bad}/Contents"):
                plistlib.dump(info, open(f"{bad}/Contents/Info.plist", "wb"), fmt=plistlib.FMT_XML)
            return bad
        base = py(f"{HERE}/verify.py")
        tail = ["--minos", DEPLOY, "--sdk", SDKV, "--sources", f"{EX}/Sources", "--family", a.family]
        cases = (("requires-iphoneos", "LSRequiresIPhoneOS present", lambda b, i: i.update(LSRequiresIPhoneOS=True), "FAIL LSRequiresIPhoneOS is absent"),
                 ("iphone-family", "UIDeviceFamily [1]", lambda b, i: i.update(UIDeviceFamily=[1]), "FAIL UIDeviceFamily"),
                 ("ios-platform-name", "DTPlatformName iphoneos", lambda b, i: i.update(DTPlatformName="iphoneos"), "FAIL DTPlatformName macosx"),
                 ("flat-layout", "iOS-style flat Info.plist", lambda b, i: (shutil.copy(f"{b}/Contents/Info.plist", f"{b}/Info.plist"), shutil.rmtree(f"{b}/Contents")), "FAIL Contents/Info.plist exists"),
                 ("no-camera-usage", "NSCameraUsageDescription removed while AVCaptureDevice is used", lambda b, i: i.pop("NSCameraUsageDescription"), "FAIL usage string NSCameraUsageDescription"),
                 ("no-assets-car", "Assets.car removed", lambda b, i: os.remove(f"{b}/Contents/Resources/Assets.car"), "FAIL Assets.car"),
                 ("no-nib", "BadgeView.nib removed", lambda b, i: os.remove(f"{b}/Contents/Resources/BadgeView.nib"), "FAIL BadgeView.nib"),
                 ("no-scene-manifest", "UIApplicationSceneManifest removed", lambda b, i: i.pop("UIApplicationSceneManifest"), "FAIL scene manifest"))
        for mid, desc, fn, want in cases:
            negative(f"neg-{mid}", "packaging", f"{desc} must be rejected", [*base, mutant(mid, fn), *tail], want)
        negative("neg-wrong-minos", "link", "bundle asserted at minos 99.0 must be rejected", [*base, app, "--minos", "99.0", "--sdk", SDKV, "--family", a.family], "minos 99.0")
        negative("neg-tampered-resource", "signing", "the nib changed after signing must break the seal",
                 [*base, mutant("tamper", lambda b, i: open(f"{b}/Contents/Resources/BadgeView.nib", "ab").write(b"x"), signed=True), *tail, "--require-signed", "--rcodesign", RCS, "--entitlements", ents], "sealed file changed")
        unsigned_rt = mutant("no-runtime", lambda b, i: None, signed=False)
        run("sign-no-runtime", [RCS, "sign", "--entitlements-xml-file", ents, "--binary-identifier", APP_ID, unsigned_rt])
        negative("neg-no-hardened-runtime", "signing", "signed without the runtime flag must be rejected (notarisation needs it)",
                 [*base, unsigned_rt, *tail, "--require-signed", "--rcodesign", RCS, "--entitlements", ents], "FAIL [arm64] ad hoc and hardened runtime flags")
    # The SDK path: UIKit is found only through System/iOSSupport.
    for arch in ARCHS if "universal" in units else ():
        if os.path.isfile(f"{W}/out/{arch}-lab.o"):
            negative(f"neg-no-iossupport-{arch}", "link", f"{arch}: UIKit linked for macabi without the iOSSupport framework path must fail",
                     [f"{LLVM}/clang", "-target", f"{arch}-apple-ios{DEPLOY}-macabi", "-isysroot", MAC, f"--ld-path={LLVM}/ld64.lld", "-mlinker-version=1000", f"{W}/out/{arch}-lab.o", f"{W}/out/{arch}-sharecore.o",
                      f"-L{MAC}/usr/lib/swift", "-framework", "UIKit", "-framework", "Foundation", "-o", f"{W}/out/neg-{arch}"], "framework not found for -framework UIKit")
            negative(f"neg-as-macos-{arch}", "link", f"{arch}: a Catalyst object linked as native macOS must fail",
                     [f"{LLVM}/clang", "-target", f"{arch}-apple-macos{DEPLOY}", "-isysroot", MAC, f"--ld-path={LLVM}/ld64.lld", "-mlinker-version=1000", f"{W}/out/{arch}-lab.o", f"{W}/out/{arch}-sharecore.o",
                      f"-F{IOSSUP}/System/Library/Frameworks", f"-L{MAC}/usr/lib/swift", "-framework", "UIKit", "-framework", "Foundation", "-o", f"{W}/out/neg2-{arch}"], "has platform macCatalyst, which is different from target platform macOS")
    if "api" in units:  # the checks that need no build: the part of its own (13.INIX-905)
        negative("neg-unavailable-api", "compile", "UITextFormattingViewController (@available(macCatalyst, unavailable)) must not compile for macabi",
                 [*swiftc(f"arm64-apple-ios{DEPLOY}-macabi", "neg"), "-module-name", "Neg", "-typecheck", f"{REPO}/examples/catalyst-probe/Negative/unavailable_api.swift"], "is unavailable in Mac Catalyst")
        run("ctl-unavailable-api-ios", [f"{SW}/bin/swiftc", "-target", f"arm64-apple-ios{DEPLOY}", "-sdk", f"{DL}/xcode-27-cirrus/sdks/iPhoneOS.platform/Developer/SDKs/iPhoneOS.sdk", "-resource-dir", RES,
                                        "-module-cache-path", f"{W}/mc-ctl", "-Xcc", "-isystem", "-Xcc", f"{SW}/lib/swift/clang/include", "-module-name", "Neg", "-typecheck", f"{REPO}/examples/catalyst-probe/Negative/unavailable_api.swift"])
        check("ctl-ios-compiles", "the same file compiles for iOS (the failure is Catalyst-specific)", next(c for c in cmds if c["id"] == "ctl-unavailable-api-ios")["exit_code"] == 0)

    if ok and a.artefact:
        # ditto-style zip of the signed app: directory entries, symlinks kept, modes kept.
        with zipfile.ZipFile(a.artefact, "w", zipfile.ZIP_DEFLATED) as z:
            for dp, dn, fn in sorted(os.walk(sapp)):
                for n in sorted(dn) + sorted(fn):
                    p = os.path.join(dp, n); arc = os.path.relpath(p, os.path.dirname(sapp)); zi = zipfile.ZipInfo(arc + ("/" if os.path.isdir(p) and not os.path.islink(p) else ""), (2026, 1, 1, 0, 0, 0))
                    zi.create_system = 3; zi.compress_type = zipfile.ZIP_DEFLATED
                    if os.path.islink(p):
                        zi.external_attr = 0o120777 << 16; z.writestr(zi, os.readlink(p))
                    elif os.path.isdir(p):
                        zi.external_attr = 0o40755 << 16; z.writestr(zi, b"")
                    else:
                        zi.external_attr = (0o100000 | os.stat(p).st_mode & 0o777) << 16; z.writestr(zi, open(p, "rb").read())
        output("artefact-zip", a.artefact)

    allok = (ok or "universal" not in units) and all(n["result"] == "pass" for n in neg) and all(c["result"] == "pass" for c in checks)
    res = {"created_utc": now(), "kernel": os.uname().release, "commands": cmds, "outputs": outs, "negative_tests": neg, "checks": checks, "all_ok": allok, "deploy": DEPLOY, "family": a.family, **({"part": a.part, "units": units} if a.part else {}),
           "tools": {"clang": f"{LLVM}/clang", "ld64.lld": f"{LLVM}/ld64.lld", "swiftc": f"{SW}/bin/swiftc", "rcodesign": RCS}}
    json.dump(res, open(a.out, "w"), indent=1)
    open(a.out, "a").write("\n")
    print("negatives:", [(n["id"], n["result"]) for n in neg])
    print("ALL OK" if allok else "NOT ALL OK")
    sys.exit(0 if allok else 1)


if __name__ == "__main__":
    main()
