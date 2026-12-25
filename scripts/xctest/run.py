#!/usr/bin/env python3
"""7.INIX-128 and 2.INIX-196: cross-build XCTest, Swift Testing and XCUITest bundles for iOS, iOS simulator, tvOS, macOS, watchOS (arm64_32, arm64, simulator) and visionOS (device, simulator) on x86-64 Linux, host them in an app's PlugIns
with the INIX-022 assembler, assert them, and write an evidence-v1 record. Nothing is executed on any Apple platform.

  systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M nice -n19 \
    python3 -I scripts/xctest/run.py --downloads DIR --work DIR --repo REPO --out evidence.json [--schema FILE] [--only ios,macos]

The test frameworks come from the platform developer folder of Xcode 27.0 (--xcode-dir/--sdkv select another copy, 2.INIX-195), extracted from the public Cirrus image into DOWNLOADS/xcode-27-cirrus/platform-dev
(docs/research/inix-006-sdk-extraction.md section 8). The host app is the INIX-025 UIKit or AppKit probe. Direct swiftc and clang with explicit -sdk, as scripts/ui-probes/run.py.
"""
import argparse, glob, hashlib, json, os, platform, plistlib, re, shutil, struct, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "bundle")); sys.path.insert(0, os.path.join(HERE, "..", "lib")); sys.path.insert(0, HERE)
from lld_path import ld64_lld
from assemble import assemble
import verify

sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
now = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
# id -> (inventory label, platform dir, triple, assembler platform key, objdump platform, deployment, native framework)
TARGETS = {
    "ios": ("iOS", "iPhoneOS", "arm64-apple-ios17.0", "iphoneos", "ios", "17.0", "UIKit"),
    "iossimulator": ("iOSSimulator", "iPhoneSimulator", "arm64-apple-ios17.0-simulator", "iphonesimulator", "iossimulator", "17.0", "UIKit"),
    "tvos": ("tvOS", "AppleTVOS", "arm64-apple-tvos17.0", "appletvos", "tvos", "17.0", "UIKit"),
    "tvsimulator": ("tvOSSimulator", "AppleTVSimulator", "arm64-apple-tvos17.0-simulator", "appletvsimulator", "tvossimulator", "17.0", "UIKit"),  # 10.INIX-495
    "macos": ("macOS", "MacOSX", "arm64-apple-macos14.0", "macosx", "macos", "14.0", "AppKit"),
    # 2.INIX-196. watchOS has no UIKit or AppKit, so its host is the SwiftUI (2.INIX-524; was Foundation-only) examples/xctest-probe/Host/Host.swift (native None).
    # Triples as scripts/watch-vision-probes: the compiler clamps arm64 watchOS to 26.0 (7.INIX-035); arm64_32 keeps 10.0.
    "watchos32": ("watchOS", "WatchOS", "arm64_32-apple-watchos10.0", "watchos", "watchos", "10.0", None),
    "watchos": ("watchOS", "WatchOS", "arm64-apple-watchos26.0", "watchos", "watchos", "26.0", None),
    "watchsimulator": ("watchOSSimulator", "WatchSimulator", "arm64-apple-watchos10.0-simulator", "watchsimulator", "watchossimulator", "10.0", None),
    "xros": ("visionOS", "XROS", "arm64-apple-xros27.0", "xros", "xros", "27.0", "UIKit"),
    "xrsimulator": ("visionOSSimulator", "XRSimulator", "arm64-apple-xros27.0-simulator", "xrsimulator", "xrsimulator", "27.0", "UIKit"),
}
# target id -> (Mach-O cputype, objdump architecture name); arm64 unless listed
CPU = {"watchos32": (0x0200000C, "ARM64_32")}
# bundle name -> (kind, source, extra frameworks to link)
BUNDLES = {"UnitTests": ("xctest", "UnitTests.swift", ["XCTest"]), "SwiftTests": ("swifttesting", "SwiftTestingTests.swift", ["Testing", "XCTest", "lib:XCTestSwiftSupport"]),  # 2.INIX-500: Xcode links XCTest and libXCTestSwiftSupport too; without them xcodebuild finds 0 @Test
           "UITests": ("uitest", "UITests.swift", ["XCTest", "XCUIAutomation"]),
           # 2.INIX-186: the UI test that scripts/xctest/uitest_layout.py moves into a runner app
           "LaunchUITests": ("uitest", "LaunchUITests.swift", ["XCTest", "XCUIAutomation"])}
SCENE_MANIFEST = {"UIApplicationSupportsMultipleScenes": False, "UISceneConfigurations": {"UIWindowSceneSessionRoleApplication": [{"UISceneConfigurationName": "Default Configuration", "UISceneDelegateClassName": "SceneDelegate"}]}}
HOST_ID = "uk.co.dynacom.inix.uiprobe"
FRAMEWORKS = ("XCTest", "XCUIAutomation", "Testing")
NO_MOVEIN = ("tvos", "tvsimulator", "watchos32", "watchos", "watchsimulator", "xros", "xrsimulator")  # moveIn and moveOut exist on iOS and macOS only
PRIVATE = ("XCTestCore", "XCUnit", "XCTAutomationSupport", "XCTestSupport")


def fat_archs(path):
    d = open(path, "rb").read(8 + 20 * 8)
    if d[:4] != b"\xca\xfe\xba\xbe":
        return ["thin"]
    n = struct.unpack(">I", d[4:8])[0]
    names = {(0x0100000C, 0): "arm64", (0x0100000C, 2): "arm64e", (0x01000007, 3): "x86_64", (0x01000007, 0x80000003): "x86_64h"}
    return [names.get((c, s & 0xFF if c == 0x0100000C else s), f"{c:#x}/{s}") for c, s, *_ in (struct.unpack(">5I", d[8 + 20 * i:28 + 20 * i]) for i in range(n))]


def inventory(pdv):
    """Per platform and test framework: version, build and architectures, from the extracted platform developer folder."""
    out = {}
    for plat in sorted(os.listdir(pdv)):
        dev = f"{pdv}/{plat}/Developer"
        for sub, names in (("Library/Frameworks", FRAMEWORKS), ("Library/PrivateFrameworks", PRIVATE)):
            for n in names:
                fw = f"{dev}/{sub}/{n}.framework"
                if not os.path.isdir(fw):
                    continue
                vp = next((p for p in (f"{fw}/version.plist", f"{fw}/Resources/version.plist", f"{fw}/Versions/A/Resources/version.plist") if os.path.exists(p)), None)
                v = plistlib.load(open(vp, "rb")) if vp else {}
                exe = os.path.realpath(f"{fw}/{n}")
                out[f"{plat[:-9]}/{n}"] = {"version": v.get("CFBundleShortVersionString"), "build": v.get("CFBundleVersion"), "archs": fat_archs(exe) if os.path.isfile(exe) else None,
                                           "sha256": sha(exe) if os.path.isfile(exe) else None}
    return out


def main():
    ap = argparse.ArgumentParser()
    for n in ("downloads", "work", "repo", "out"):
        ap.add_argument("--" + n, required=True)
    ap.add_argument("--schema")
    ap.add_argument("--only", default="")
    ap.add_argument("--xcode-dir", default="xcode-27-cirrus", help="directory under DOWNLOADS with sdks/ and platform-dev/ (2.INIX-195: an Xcode 26.0 copy)")
    ap.add_argument("--sdkv", default="", help="SDK version asserted in LC_BUILD_VERSION; empty (5.INIX-518): the Version of each platform SDK, as the stable pin has iOS 27.1 and the rest 27.0")
    ap.add_argument("--shim-yes", action="store_true", help="2.INIX-386: the availability shim answers 1 (every #available true), so a 27.0 UI test runs past its guard on a 27.0 OS")
    a = ap.parse_args()
    DL, W, REPO = (os.path.abspath(x) for x in (a.downloads, a.work, a.repo))
    SW = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr"
    LLVM = f"{DL}/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"
    EX, UI = f"{REPO}/examples/xctest-probe", f"{REPO}/examples/ui-probes"
    X = f"{DL}/{a.xcode_dir}"
    env = {k: v for k, v in os.environ.items() if k != "LD_LIBRARY_PATH"}
    sdk = lambda n: f"{X}/sdks/{n}.platform/Developer/SDKs/{n}.sdk"
    sv = lambda n: a.sdkv or json.load(open(f"{sdk(n)}/SDKSettings.json"))["Version"]
    dev = lambda n: f"{X}/platform-dev/Platforms/{n}.platform/Developer"
    shutil.rmtree(W, ignore_errors=True)
    os.makedirs(f"{W}/logs"); os.makedirs(f"{W}/out")
    scrub = lambda s: s.replace(W, "$WORK").replace(DL, "$DOWNLOADS").replace(REPO, "$REPO").replace(os.path.expanduser("~"), "$HOME")
    cmds, outs, neg = [], [], []
    cpu = lambda tid: CPU.get(tid, (verify.ARM64, "ARM64"))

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

    def negative(nid, stage, desc, cid, argv, expect):
        p, log = run(cid, argv)
        neg.append({"id": nid, "stage": stage, "description": desc, "command_id": cid, "expected_failure": expect, "result": "pass" if p.returncode != 0 and expect in log else "fail"})

    def negative_py(nid, stage, desc, expect, failures):
        """A Python-side rejection: expect must appear among the failed assertion labels."""
        cid = nid
        log = "\n".join(failures)
        open(f"{W}/logs/{cid}.log", "w").write(log)
        cmds.append({"id": cid, "argv": ["python3", "-I", "scripts/xctest/verify.py", "(in-process)"], "exit_code": 1 if failures else 0, "started_utc": now(),
                     "log_sha256": hashlib.sha256(log.encode()).hexdigest(), "log_sanitised": True})
        neg.append({"id": nid, "stage": stage, "description": desc, "command_id": cid, "expected_failure": expect, "result": "pass" if any(expect in f for f in failures) else "fail"})
        print(f"{nid}: {neg[-1]['result']}", flush=True)

    RES = f"{W}/swift-res/lib/swift"
    os.makedirs(RES)
    for e in os.listdir(f"{SW}/lib/swift"):
        if e not in ("CoreFoundation", "Block", "dispatch", "os", "_FoundationCShims", "_foundation_unicode"):
            os.symlink(f"{SW}/lib/swift/{e}", f"{RES}/{e}")
    open(f"{RES}/module.modulemap", "w").write(open(f"{SW}/lib/swift/shims/module.modulemap").read().replace('header "', 'header "shims/'))
    # tests=True adds the platform developer folder to the module search path (what Xcode does for a test target only).
    swiftc = lambda t, s, tag, d=None, tests=False: [f"{SW}/bin/swiftc", "-target", t, "-sdk", s, "-resource-dir", RES, "-Xcc", "-isystem", "-Xcc", f"{SW}/lib/swift/clang/include",
                                                     "-module-cache-path", f"{W}/mc-{tag}", "-Xcc", f"-fmodules-cache-path={W}/cmc-{tag}", "-swift-version", "6", "-parse-as-library",
                                                     *(["-F", f"{d}/Library/Frameworks", "-I", f"{d}/usr/lib"] if tests else [])]
    link = lambda t, s, objs, fw, out, bundle=False, d=None, rp=(): [f"{LLVM}/clang", "-target", t, "-isysroot", s, f"--ld-path={ld64_lld(LLVM, t)}", "-mlinker-version=1000", *(["-bundle"] if bundle else []),
                                                                   *objs, f"-L{s}/usr/lib/swift", *([f"-F{d}/Library/Frameworks", f"-L{d}/usr/lib"] if d else []),
                                                                   *[x for f in fw for x in ((f"-l{f[4:]}",) if f.startswith("lib:") else ("-framework", f))], *[f"-Wl,-rpath,{r}" for r in rp], "-o", out]
    core = sorted(glob.glob(f"{UI}/Sources/UIProbesCore/*.swift"))

    results = {}  # target id -> {"host": bool, bundle: bool ...}
    only = [x for x in a.only.split(",") if x]
    for tid, (label, pname, triple, akey, plat, dep, native) in TARGETS.items():
        if only and tid not in only:
            continue
        s, d = sdk(pname), dev(pname)
        mac = akey == "macosx"
        cputype, arch = cpu(tid)
        extra = ["-fno-objc-msgsend-selector-stubs", "-fno-objc-msgsend-class-selector-stubs"] if arch == "ARM64_32" else []  # ld64.lld has no arm64_32 stubs (INIX-140)
        ok_all = True
        shim = f"{W}/out/shim-{tid}.o"
        run(f"shim-{tid}-compile", [f"{LLVM}/clang", "-target", triple, "-isysroot", s, *extra, *(["-DINIX_AVAIL_YES"] if a.shim_yes else []), "-c", f"{REPO}/examples/api-canaries/src/compiler_rt_shim.c", "-o", shim])
        # Host app: the 025 programmatic UIKit or AppKit probe.
        pd = f"{UI}/probes/{'appkit' if mac else 'uikit'}"
        scene = native == "UIKit"  # 2.INIX-500: UIKit hosts adopt the UIScene life cycle (SceneApp.swift and the manifest below)
        hsrc = [*core, f"{EX}/Host/SceneApp.swift" if scene else f"{pd}/ProgrammaticApp.swift", f"{pd}/{native}Probes.swift"] if native else [f"{EX}/Host/Host.swift"]
        hobj, hexe = f"{W}/out/host-{tid}.o", f"{W}/out/host-{tid}"
        c, _ = run(f"host-{tid}-compile", [*swiftc(triple, s, tid), "-module-name", "Probe", "-wmo", "-c", *hsrc, "-o", hobj])
        # 2.INIX-524: the watchOS host is a SwiftUI app; a process that exits at once never receives the injected test bundles
        l = run(f"host-{tid}-link", link(triple, s, [hobj, shim], ["Foundation", native or "SwiftUI"], hexe))[0] if c.returncode == 0 else c
        ok_all &= l.returncode == 0
        # Test bundles.
        rp = ["@loader_path/../Frameworks", "@executable_path/../Frameworks"] if mac else ["@loader_path/Frameworks", "@executable_path/Frameworks"]
        specs = []
        for bname, (kind, src, fws) in BUNDLES.items():
            obj, exe = f"{W}/out/{bname}-{tid}.o", f"{W}/out/{bname}-{tid}.bin"
            c, _ = run(f"{bname}-{tid}-compile", [*swiftc(triple, s, tid, d, tests=True), "-module-name", bname, "-wmo", "-c", f"{EX}/Tests/{src}", "-o", obj])
            ok = False
            if c.returncode == 0:
                output(f"{bname}-{tid}-obj", obj)
                l, _ = run(f"{bname}-{tid}-link", link(triple, s, [obj, shim], ["Foundation", *fws], exe, bundle=True, d=d, rp=rp))
                ok = l.returncode == 0
                if ok:
                    output(f"{bname}-{tid}", exe)
                    od, _ = run(f"{bname}-{tid}-objdump", [f"{LLVM}/llvm-objdump", "--macho", "--private-headers", exe])
                    hdr = open(f"{W}/logs/{bname}-{tid}-objdump.log").read()
                    bv = re.search(r"LC_BUILD_VERSION\s+cmdsize \d+\s+platform (\S+)\s+sdk (\S+)\s+minos (\S+)", hdr)
                    ok = bool(re.search(rf"{arch}\s+\S+\s+\S+\s+BUNDLE\s", hdr)) and bool(bv) and bv[1].lower().replace("_", "") == plat and bv[2] == sv(pname) and bv[3] == dep
                    print(f"  llvm-objdump {bname}-{tid}: {'ok' if ok else 'MISMATCH'}", flush=True)
            ok_all &= ok
            specs.append(dict(kind="xctest", platform=akey, name=bname, bundle_id=f"{HOST_ID}.{bname}", min_os=dep, sdk_settings=f"{s}/SDKSettings.json", executable=exe,
                              info={"XCTContainsUITests": True} if kind == "uitest" else {}))
        # Assemble the hosted layout and assert it.
        if ok_all:
            hs = dict(kind="app", platform=akey, name="UIProbe", bundle_id=HOST_ID, min_os=dep, sdk_settings=f"{s}/SDKSettings.json", executable=hexe, plugins=specs,  # 2.INIX-524: WKWatchOnly below; a watch host with neither it nor a companion is rejected at install (InvalidCompanionAppBundleIdentifier), and with both WKWatchOnly and WKRunsIndependentlyOfCompanionApp too (WatchOnlyAndRunsIndependentlyNotAllowed)
                      info={"UIApplicationSceneManifest": SCENE_MANIFEST} if scene else {} if native else {"WKWatchOnly": True})
            app = assemble(hs, f"{W}/out/{tid}")
            res = verify.verify_host(app, akey, dep, sv(pname), cputype)
            bad = [k for k, v in res.items() if not v]
            open(f"{W}/logs/assert-{tid}.log", "w").write("\n".join(("ok   " if v else "FAIL ") + scrub(k) for k, v in res.items()) + "\n")
            cmds.append({"id": f"assert-{tid}", "argv": ["python3", "-I", "scripts/xctest/verify.py", f"UIProbe.app ({tid})", "--host"], "exit_code": 1 if bad else 0, "started_utc": now(),
                         "log_sha256": sha(f"{W}/logs/assert-{tid}.log"), "log_sanitised": True})
            print(f"assert-{tid}: {len(res)} checks, {len(bad)} failed {bad[:2]}", flush=True)
            for root, _, fs in os.walk(app):
                for f in fs:
                    if f == "Info.plist":
                        output(f"{tid}-{os.path.relpath(os.path.join(root, f), app).replace('/', '_')}", os.path.join(root, f))
            ok_all &= not bad
        results[tid] = ok_all

        # ---- negatives
        ut = f"{EX}/Tests/UnitTests.swift"
        negative(f"neg-missing-module-{tid}", "compile", f"{label}: XCTest without the platform developer folder on the search path must not compile", f"neg-missing-module-{tid}",
                 [*swiftc(triple, s, tid), "-module-name", "Neg", "-wmo", "-c", ut, "-o", f"{W}/out/neg-module-{tid}.o"], "no such module 'XCTest'")
        uobj = f"{W}/out/UnitTests-{tid}.o"
        if os.path.exists(uobj):
            negative(f"neg-missing-framework-{tid}", "link", f"{label}: linking XCTest without -F for the platform developer folder must fail", f"neg-missing-framework-{tid}",
                     link(triple, s, [uobj, shim], ["Foundation", "XCTest"], f"{W}/out/neg-fw-{tid}.bin", bundle=True, d=None, rp=rp), "framework not found")
        if float(dep) < 27:  # visionOS deploys at 27.0, so the availability guard is already satisfied there
            negative(f"neg-voiceover-availability-{tid}", "compile", f"{label}: XCUIVoiceOverService used below its 27.0 availability must not compile", f"neg-voiceover-availability-{tid}",
                     [*swiftc(triple, s, tid, d, tests=True), "-module-name", "Neg", "-wmo", "-c", f"{EX}/neg/voiceover_without_availability.swift", "-o", f"{W}/out/neg-vo-{tid}.o"], "is only available in")
        if tid in NO_MOVEIN:
            negative(f"neg-movein-{tid}", "compile", f"{label}: XCUIVoiceOverService.moveIn is unavailable and must not compile", f"neg-movein-{tid}",
                     [*swiftc(triple, s, tid, d, tests=True), "-module-name", "Neg", "-wmo", "-c", f"{EX}/neg/movein_unavailable.swift", "-o", f"{W}/out/neg-movein-{tid}.o"], "has no member 'moveIn'")
    # Wrong-platform bundles: a tvOS-built bundle (and a macOS one) placed in an iOS host, and an iOS bundle asserted as another platform.
    if not only or {"ios", "tvos", "macos"} <= set(only):
        for other, tid2 in (("tvos", "appletvos"), ("macos", "macosx")):
            s_ios = sdk("iPhoneOS")
            spec = dict(kind="app", platform="iphoneos", name="Wrong", bundle_id=HOST_ID, min_os="17.0", sdk_settings=f"{s_ios}/SDKSettings.json", executable=f"{W}/out/host-ios",
                        plugins=[dict(kind="xctest", platform="iphoneos", name="UnitTests", bundle_id=f"{HOST_ID}.UnitTests", min_os="17.0", sdk_settings=f"{s_ios}/SDKSettings.json",
                                      executable=f"{W}/out/UnitTests-{other}.bin")])
            app = assemble(spec, f"{W}/out/wrong-{other}")
            fails = [k for k, v in verify.verify_host(app, "iphoneos", "17.0", sv("iPhoneOS")).items() if not v]
            negative_py(f"neg-wrong-platform-{other}-bundle-in-ios-host", "packaging", f"a {other} test bundle inside an iOS host must be rejected", "LC_BUILD_VERSION platform iphoneos", fails)
        fails = [k for k, v in verify.verify_host(f"{W}/out/ios/UIProbe.app", "iphonesimulator", "17.0", sv("iPhoneOS")).items() if not v]
        negative_py("neg-ios-host-asserted-as-simulator", "packaging", "the iOS device host asserted as iOS simulator must be rejected", "LC_BUILD_VERSION platform iphonesimulator", fails)
        if os.path.exists(f"{W}/out/UnitTests-ios.o"):
            negative("neg-wrong-platform-link", "link", "iOS test objects linked against the macOS XCTest framework must fail", "neg-wrong-platform-link",
                     link("arm64-apple-ios17.0", sdk("iPhoneOS"), [f"{W}/out/UnitTests-ios.o", f"{W}/out/shim-ios.o"], ["Foundation", "XCTest"], f"{W}/out/neg-wrong.bin", bundle=True,
                          d=dev("MacOSX"), rp=["@loader_path/Frameworks"]), "which is different from target platform iOS")

    # 2.INIX-196: a visionOS bundle in a watchOS host, a watchOS host asserted as simulator, and an arm64_32 host asserted as arm64.
    if {"watchos32", "watchsimulator", "xros"} <= set(results) or not only:
        s_w = sdk("WatchOS")
        spec = dict(kind="app", platform="watchos", name="Wrong", bundle_id=HOST_ID, min_os="10.0", sdk_settings=f"{s_w}/SDKSettings.json", executable=f"{W}/out/host-watchos32",
                    plugins=[dict(kind="xctest", platform="watchos", name="UnitTests", bundle_id=f"{HOST_ID}.UnitTests", min_os="10.0", sdk_settings=f"{s_w}/SDKSettings.json",
                                  executable=f"{W}/out/UnitTests-xros.bin")])
        fails = [k for k, v in verify.verify_host(assemble(spec, f"{W}/out/wrong-xros"), "watchos", "10.0", sv("WatchOS"), 0x0200000C).items() if not v]
        negative_py("neg-wrong-platform-xros-bundle-in-watchos-host", "packaging", "a visionOS test bundle inside a watchOS host must be rejected", "LC_BUILD_VERSION platform watchos", fails)
        fails = [k for k, v in verify.verify_host(f"{W}/out/watchos32/UIProbe.app", "watchsimulator", "10.0", sv("WatchOS"), 0x0200000C).items() if not v]
        negative_py("neg-watchos-host-asserted-as-simulator", "packaging", "the watchOS device host asserted as watchOS simulator must be rejected", "LC_BUILD_VERSION platform watchsimulator", fails)
        fails = [k for k, v in verify.verify_host(f"{W}/out/watchos32/UIProbe.app", "watchos", "10.0", sv("WatchOS")).items() if not v]
        negative_py("neg-arm64_32-host-asserted-as-arm64", "packaging", "the arm64_32 watchOS host asserted as arm64 must be rejected", "Mach-O cpu is arm64", fails)

    # ---------------------------------------------------------------- inventory and evidence
    inv = inventory(f"{X}/platform-dev/Platforms")
    json.dump(inv, open(f"{W}/frameworks.json", "w"), indent=1, sort_keys=True)
    output("frameworks-inventory", f"{W}/frameworks.json")
    allok = bool(results) and all(results.values()) and all(n["result"] == "pass" for n in neg) and all(c["exit_code"] == 0 for c in cmds if not c["id"].startswith("neg-"))
    S = lambda pred, outp, why: ({"status": "pass", "command_ids": [c["id"] for c in cmds if pred(c["id"]) and c["exit_code"] == 0], "output_ids": [o["id"] for o in outs if outp(o["id"])]} if allok
                                 else {"status": "fail", "command_ids": [], "output_ids": [], "reason": why})
    ns = lambda why, st="not_run": {"status": st, "command_ids": [], "output_ids": [], "reason": why}
    insp = {e["sdk"].split("/")[0].split(".")[0]: e["tree_sha256"] for e in json.load(open(f"{X}/inspect.json"))}
    ver = plistlib.load(open(f"{X}/meta/version.plist", "rb"))
    assert ver["ProductBuildVersion"] in ("27A266a", "27A9275"), ver  # 5.INIX-518: platform-dev (the XCTest frameworks) exists only for the 27.0 tree; the SDK versions below are read per platform
    prov = lambda o: {"origin": o, "retrieved_utc": "2026-10-18T00:00:00Z", "authenticated": False}
    inputs = [{"id": f"{t[1].lower()}-sdk-27.0", "kind": "sdk", "sha256": insp[t[1]], "produced_on": "linux-x86_64",
               "provenance": prov("Xcode 27.0 (27A266a) SDK from the public third-party Cirrus Labs tart image ghcr.io/cirruslabs/macos-tahoe-xcode:27 (docs/research/inix-006-sdk-extraction.md); sha256 is the SDK tree hash from inspect.json")}
              for t in {t[1]: t for t in TARGETS.values()}.values()]
    inputs.append({"id": "platform-dev-frameworks", "kind": "sdk", "sha256": sha(f"{X}/platform-dev.sha256sum"), "produced_on": "linux-x86_64",
                   "provenance": dict(prov("Platforms/*.platform/Developer/{Library/Frameworks,usr/lib} and the XCTestCore, XCUnit, XCTAutomationSupport and XCTestSupport private frameworks of Xcode 27.0 (27A266a), "
                                           "extracted from the same Cirrus image (docs/research/inix-006-sdk-extraction.md section 8); sha256 is that of the per-file sha256sum list (platform-dev.sha256sum)"),
                                      archive_sha256="71d9dc1d6c4614b7ecbb328753124912b43425fc8cf1c4085d7f352026df6601")})
    h = hashlib.sha256()
    for root_ in (EX, UI):
        for root, _, fs in sorted(os.walk(root_)):
            if ".build" in root:
                continue
            for f in sorted(fs):
                h.update(open(os.path.join(root, f), "rb").read())
    inputs.append({"id": "xctest-probe-sources", "kind": "source", "sha256": h.hexdigest(), "produced_on": "linux-x86_64",
                   "provenance": prov("examples/xctest-probe and examples/ui-probes (concatenated file contents in path order)")})
    git = lambda *x: subprocess.run(["git", "-C", REPO, *x], capture_output=True, text=True).stdout.strip()
    tool = lambda name, argv, path: {"name": name, "version": next(iter((subprocess.run(argv, capture_output=True, text=True, env=env).stdout or "?").splitlines()), "?").strip(), "sha256": sha(path)}
    cover = []
    for tid, ok in results.items():
        label = TARGETS[tid][0]
        for ass in ("compile", "link", "package"):
            cover.append({"csv_id": "xctest-voiceover", "platform": label.removesuffix("Simulator"), "assertion": ass, "result": "pass" if ok else "fail"})
    cover = [dict(t) for t in {tuple(sorted(c.items())) for c in cover}]
    cover.sort(key=lambda c: (c["csv_id"], c["platform"], c["assertion"]))
    summary = {t: r for t, r in sorted(results.items())}
    ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-196", "created_utc": now(),
          "host": {"os": "Linux", "arch": "x86_64", "kernel": platform.release(), "apple_build_execution": False},
          "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain"))},
          "tools": [tool("clang-llvm-23.1.3", [f"{LLVM}/clang", "--version"], f"{LLVM}/clang"), tool("ld64.lld-23.1.3", [f"{LLVM}/ld64.lld", "--version"], f"{LLVM}/ld64.lld"),
                    tool("llvm-objdump-23.1.3", [f"{LLVM}/llvm-objdump", "--version"], f"{LLVM}/llvm-objdump"), tool("swiftc-6.4.1", [f"{SW}/bin/swiftc", "--version"], f"{SW}/bin/swiftc")],
          "inputs": inputs, "commands": cmds, "outputs": outs,
          "stages": {"source_inspection": ns("builds only; no source-only claim"),
                     "compile": S(lambda i: i.endswith("-compile") and not i.startswith(("neg", "shim")), lambda i: i.endswith("-obj"), "a test source failed to compile"),
                     "link": S(lambda i: i.endswith("-link") or i.endswith("-objdump"), lambda i: i.endswith(tuple(f"-{t}" for t in TARGETS)), "a test bundle failed to link or has the wrong Mach-O header"),
                     "resource_processing": ns("test bundles carry no compiled resources"),
                     "packaging": S(lambda i: i.startswith("assert-"), lambda i: i.endswith("Info.plist"), "a hosted layout assertion failed"),
                     "signing": ns("bundles are unsigned"),
                     "runtime": ns("no Apple device, simulator or hardware host; no test, UI test or VoiceOver call was executed", "unverified"),
                     "distribution": ns("no distribution identity or service used", "unverified")},
          "negative_tests": neg, "coverage": cover,
          "conclusion": {"result": "partial" if allok else "fail",
                         "statement": f"{sum(results.values())} of {len(results)} targets (iOS, iOS simulator, tvOS, macOS, watchOS arm64_32, arm64 and simulator, visionOS device and simulator) built a host app and three test bundles (XCTest, Swift Testing, XCUITest with XCUIVoiceOverService) that compiled, linked as MH_BUNDLE "
                                      f"for the right platform, minos and SDK, assembled into PlugIns and passed the assertions: {summary}. Nothing was executed."}}
    json.dump(ev, open(a.out, "w"), indent=1)
    open(a.out, "a").write("\n")
    if a.schema:
        import jsonschema
        jsonschema.Draft202012Validator(json.load(open(a.schema))).validate(ev)
        print("schema ok")
    print(json.dumps(summary)); print("negatives:", [(n["id"], n["result"]) for n in neg]); print("ALL OK" if allok else "NOT ALL OK")
    sys.exit(0 if allok else 1)


if __name__ == "__main__":
    main()
