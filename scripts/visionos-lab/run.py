#!/usr/bin/env python3
"""7.INIX-037: cross-build examples/visionos-lab for visionOS device and simulator (arm64) against the stable (Xcode 27.1 image) SDKs on x86-64 Linux, assemble
unsigned bundles with the INIX-022 assembler, assert them, run the INIX-028 canary gate, and write an evidence-v1 record. Nothing is executed.

  systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M nice -n19 \
    python3 -I scripts/visionos-lab/run.py --downloads DIR --work DIR --repo REPO --out evidence.json [--schema FILE] [--part K/2]

13.INIX-905: CI runs one cell per --part. A part record covers its own targets only, so committed evidence comes from a run without --part.
Direct swiftc and clang with explicit -sdk, as scripts/ui-probes/run.py. ShareCore (examples/shared-core) is compiled as its own module and linked.
"""
import importlib.util, argparse, hashlib, json, os, platform, plistlib, re, shutil, subprocess, sys, time

sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
now = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
HERE = os.path.dirname(os.path.abspath(__file__))
# id -> (SDK dir, triple, bundle platform, label)
FRAMEWORKS = ["Foundation", "SwiftUI", "RealityKit", "ARKit", "USDKit", "UIKit"]
FLAGS = ["-swift-version", "6", "-parse-as-library", "-Xfrontend", "-enable-cross-import-overlays"]  # swift-driver on Linux omits it (6.INIX-160)
SDKV = "27.0"
DEPLOY = os.environ.get("INIX_DEPLOYMENT_TARGET", SDKV)  # 10.INIX-259: the 27.0 SDK built for an older OS (26.0), as Xcode does
TARGETS = {"device": ("XROS", f"arm64-apple-xros{DEPLOY}", "xros"), "simulator": ("XRSimulator", f"arm64-apple-xros{DEPLOY}-simulator", "xrsimulator")}
# 13.INIX-905: --part K/N runs the targets of PARTS[K-1] and nothing else, so CI runs one cell per part and no cell is long. The parts hold every target once. ONCE maps each check that
# no target owns to the target whose part runs it. scripts/ci/selftest_toolchain_split.py proves the split.
PARTS = (("device",), ("simulator",))
ONCE = {"inspect-scene-role": "device", "inspect-reality-tools": "device", "inspect-xros-platform-tools": "device", "ctl-ios-only-api-ios": "simulator", "neg-device-triple-simulator-sdk": "device"}



def sign_stage(repo):
    """scripts/signing/stage.py (11.INIX-548): the shared ad hoc signing step."""
    spec = importlib.util.spec_from_file_location("sign_stage", f"{repo}/scripts/signing/stage.py")
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m.sign_app


def select_targets(part):
    """{target id: its TARGETS entry} of the targets that a --part K/N run builds: all of them when `part` is None."""
    if part is None:
        return dict(TARGETS)
    m = re.fullmatch(r"(\d+)/(\d+)", part)
    if not m or int(m[2]) != len(PARTS) or not 1 <= int(m[1]) <= len(PARTS):
        sys.exit(f"--part {part!r}: expected K/{len(PARTS)} with 1 <= K <= {len(PARTS)}")
    return {t: TARGETS[t] for t in PARTS[int(m[1]) - 1]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rcodesign", default=os.environ.get("INIX_RCODESIGN") or shutil.which("rcodesign"), required=not (os.environ.get("INIX_RCODESIGN") or shutil.which("rcodesign")), help="rcodesign for the ad hoc signing step (11.INIX-548); default $INIX_RCODESIGN, else rcodesign on PATH")
    for n in ("downloads", "work", "repo", "out"):
        ap.add_argument("--" + n, required=True)
    ap.add_argument("--schema")
    ap.add_argument("--part", help=f"K/{len(PARTS)}: run only the targets of part K (13.INIX-905); default every target")
    ap.add_argument("--macro-server", default=os.path.expanduser("~/.swiftpm/swift-sdks/darwin.artifactbundle/OpenAppleMacrosServer"), help="open reimplementation of Apple's macro plugins; read only")
    a = ap.parse_args()
    sel = select_targets(a.part)
    own = lambda unit: ONCE[unit] in sel  # this run owns the check that no target owns
    DL, W, REPO = (os.path.abspath(x) for x in (a.downloads, a.work, a.repo))
    SW = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr"
    LLVM = f"{DL}/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"
    EX = f"{REPO}/examples/visionos-lab"
    env = {k: v for k, v in os.environ.items() if k != "LD_LIBRARY_PATH"}
    env["INIX_RCODESIGN"] = os.path.abspath(a.rcodesign)   # the codesign stand-in of scripts/swiftbuild/standins reads it (11.INIX-548)
    sdk = lambda n: f"{DL}/xcode-27-cirrus/sdks/{n}.platform/Developer/SDKs/{n}.sdk"
    shutil.rmtree(W, ignore_errors=True)
    os.makedirs(f"{W}/logs"); os.makedirs(f"{W}/out")
    scrub = lambda s: s.replace(W, "$WORK").replace(DL, "$DOWNLOADS").replace(REPO, "$REPO").replace(a.rcodesign, "$RCODESIGN").replace(os.path.expanduser("~"), "$HOME")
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

    def negative(nid, stage, desc, cid, argv, expect):
        p, log = run(cid, argv)
        neg.append({"id": nid, "stage": stage, "description": desc, "command_id": cid, "expected_failure": expect, "result": "pass" if p.returncode != 0 and expect in log else "fail"})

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
    link = lambda t, s, objs, exe: [f"{LLVM}/clang", "-target", t, "-isysroot", s, f"--ld-path={LLVM}/ld64.lld", "-mlinker-version=1000", *objs, f"-L{s}/usr/lib/swift",
                                   *[x for f in FRAMEWORKS for x in (("-weak_framework" if f == "USDKit" and DEPLOY != SDKV else "-framework"), f)], "-o", exe]  # USDKit is new in 27.0: weak linked below it
    core = sorted(f for f in os.listdir(f"{REPO}/examples/shared-core/Sources/ShareCore") if f.endswith(".swift"))
    core = [f"{REPO}/examples/shared-core/Sources/ShareCore/{f}" for f in core]
    lab = sorted(f"{EX}/Sources/VisionLab/{f}" for f in os.listdir(f"{EX}/Sources/VisionLab") if f.endswith(".swift"))
    cn = f"{REPO}/examples/api-canaries/src"

    # Source inspection: the scene role constant is in the SDK, and no Reality tool is.
    s0 = sdk("XROS")
    no_reality_tool = True
    if own("inspect-scene-role"):
        run("inspect-scene-role", ["grep", "-n", "UISceneSessionRoleImmersiveSpaceApplication", f"{s0}/System/Library/Frameworks/UIKit.framework/Headers/UIScene.h"])
    if own("inspect-reality-tools"):
        _, rt = run("inspect-reality-tools", ["find", f"{s0}/..", f"{sdk('XRSimulator')}/..", "-iname", "*realitytool*", "-o", "-iname", "reality*compiler*", "-o", "-iname", "*.rkassets", "-o", "-iname", "usdz*"])
        no_reality_tool = rt.strip() == ""  # the finding: neither visionOS platform tree ships a Reality compiler
    if own("inspect-xros-platform-tools"):
        run("inspect-xros-platform-tools", ["find", f"{DL}/xcode-27-cirrus/sdks/XROS.platform", "-maxdepth", "2", "-name", "usr"])

    built, signed = {}, {}
    for tid, (sdkn, triple, plat) in sel.items():
        s = sdk(sdkn)
        o = lambda n: f"{W}/out/{tid}-{n}.o"
        sc = swiftc(triple, s, tid)
        steps = [("sharecore", [*sc, "-module-name", "ShareCore", "-emit-module", "-emit-module-path", f"{W}/out/{tid}/ShareCore.swiftmodule", "-wmo", "-c", *core, "-o", o("sharecore")]),
                 ("lab", [*sc, "-module-name", "VisionLab", "-I", f"{W}/out/{tid}", "-wmo", "-c", *lab, "-o", o("lab")]),
                 ("shim", [f"{LLVM}/clang", "-target", triple, "-isysroot", s, "-c", f"{cn}/compiler_rt_shim.c", "-o", o("shim")]),
                 ("canary-swift", [*sc, "-module-name", "Canaries", "-c", f"{cn}/canaries.swift", "-o", o("canary-swift")]),
                 ("canary-objc", [f"{LLVM}/clang", "-target", triple, "-isysroot", s, "-fobjc-arc", "-Dmain=inix_canary_main", "-c", f"{cn}/canaries.m", "-o", o("canary-objc")])]
        os.makedirs(f"{W}/out/{tid}")
        okc = True
        for n, argv in steps:
            p, _ = run(f"{tid}-{n}-compile", argv)
            okc = okc and p.returncode == 0
            if p.returncode == 0:
                output(f"{tid}-{n}-obj", o(n))
        ok = False
        if okc:
            exe, gexe = f"{W}/out/{tid}/VisionLab", f"{W}/out/{tid}/VisionLab-gate"
            l1, _ = run(f"{tid}-link", link(triple, s, [o("lab"), o("sharecore"), o("shim")], exe))
            l2, _ = run(f"{tid}-link-gate", link(triple, s, [o("lab"), o("sharecore"), o("shim"), o("canary-swift"), o("canary-objc")], gexe))
            if l1.returncode == 0:
                output(f"{tid}-exe", exe)
                if l2.returncode == 0:
                    output(f"{tid}-gate-exe", gexe)
                # The app icon (solid image stack) is compiled by the Linux writer of 7.INIX-149: Assets.car and the CFBundleIcons partial.
                ic, _ = run(f"{tid}-icon", ["python3", "-I", f"{REPO}/scripts/assets/visioncar.py", f"{EX}/Assets.xcassets", "--compile", f"{W}/out/{tid}/assets", "--app-icon", "AppIcon",
                                            "--platform", plat, "--minimum-deployment-target", DEPLOY, "--output-partial-info-plist", f"{W}/out/{tid}/icon.plist"])
                if ic.returncode == 0:
                    output(f"{tid}-assets-car", f"{W}/out/{tid}/assets/Assets.car")
                # The Reality fixture ships as a plain USDZ (7.INIX-148, 7.INIX-249: RealityKit loads it; a .reality needs Apple's private codecs).
                pk, _ = run(f"{tid}-usdz-pack", ["python3", "-I", f"{REPO}/scripts/reality/usdz.py", "pack", f"{W}/out/{tid}/Scene.usdz", f"{EX}/Assets.rkassets/Scene.usda"])
                if pk.returncode == 0:
                    output(f"{tid}-scene-usdz", f"{W}/out/{tid}/Scene.usdz")
                spec = {"kind": "app", "platform": plat, "name": "VisionLab", "bundle_id": "uk.co.dynacom.inix.visionoslab", "min_os": DEPLOY, "sdk": {"canonical": f"{plat}{SDKV}", "version": SDKV},
                        "executable": exe, "partial_plists": [f"{EX}/Resources/Info.plist", f"{W}/out/{tid}/icon.plist"], "assets_car": f"{W}/out/{tid}/assets/Assets.car", "resources": [f"{W}/out/{tid}/Scene.usdz"],
                        "privacy": f"{EX}/Resources/PrivacyInfo.xcprivacy"}
                json.dump(spec, open(f"{W}/out/{tid}/spec.json", "w"))
                run(f"{tid}-assemble", ["python3", "-I", f"{REPO}/scripts/bundle/assemble.py", f"{W}/out/{tid}/spec.json", f"{W}/out/{tid}"])
                app = f"{W}/out/{tid}/VisionLab.app"
                if os.path.isdir(app):
                    output(f"{tid}-plist", f"{app}/Info.plist")
                    v, _ = run(f"{tid}-assert", ["python3", "-I", f"{HERE}/verify.py", app, "--platform", plat, "--minos", DEPLOY, "--sdk", SDKV])
                    ok = v.returncode == 0
                    # 11.INIX-548: ad hoc signing on Linux, checked with scripts/signing/adhoc.py
                    signed[tid] = ok and sign_stage(REPO)(run, REPO, a.rcodesign, tid, app, f"{W}/out/{tid}/signed/VisionLab.app")
                    if signed[tid]: output(f"{tid}-signed-exe", f"{W}/out/{tid}/signed/VisionLab.app/VisionLab")
                if tid == "device":  # the gate knows platform id 11 (xros) only, not the simulator id 12
                    g, _ = run("device-gate", ["python3", "-I", f"{REPO}/scripts/api-canaries/gate.py", "check", "--binary", gexe, "--platform", "xros", "--floor", "27.0"])
                    ok = ok and g.returncode == 0 and l2.returncode == 0
        built[tid] = ok

        # Negative tests on the bundle assertions: mutated copies must be rejected.
        app = f"{W}/out/{tid}/VisionLab.app"
        if built[tid]:
            def mutant(mid, fn):
                bad = f"{W}/out/{tid}/mut-{mid}/VisionLab.app"
                shutil.copytree(app, bad)
                info = plistlib.load(open(f"{bad}/Info.plist", "rb"))
                fn(info)
                plistlib.dump(info, open(f"{bad}/Info.plist", "wb"))
                return bad
            base = ["python3", "-I", f"{HERE}/verify.py"]
            for mid, desc, fn, want in (("no-scene-manifest", "Info.plist without UIApplicationSceneManifest", lambda i: i.pop("UIApplicationSceneManifest"), "FAIL scene manifest: UIApplicationSceneManifest is a dictionary"),
                                        ("no-hands-usage", "Info.plist without NSHandsTrackingUsageDescription while ARKit is linked", lambda i: i.pop("NSHandsTrackingUsageDescription"), "FAIL usage string NSHandsTrackingUsageDescription"),
                                        ("no-immersive-role", "scene manifest without the immersive-space role", lambda i: i["UIApplicationSceneManifest"]["UISceneConfigurations"].clear(), "FAIL scene manifest: UISceneSessionRoleImmersiveSpaceApplication")):
                negative(f"neg-{mid}-{tid}", "packaging", f"{tid}: {desc} must be rejected", f"neg-{mid}-{tid}", [*base, mutant(mid, fn), "--platform", plat], want)
            other = "xrsimulator" if plat == "xros" else "xros"
            negative(f"neg-wrong-platform-{tid}", "link", f"{tid}: bundle asserted as {other} must be rejected", f"neg-wrong-platform-{tid}", [*base, app, "--platform", other], f"FAIL LC_BUILD_VERSION platform {other}")
            negative(f"neg-wrong-minos-{tid}", "link", f"{tid}: bundle asserted at minos 99.0 must be rejected", f"neg-wrong-minos-{tid}", [*base, app, "--platform", plat, "--minos", "99.0"], "FAIL LC_BUILD_VERSION platform")
            negative(f"neg-wrong-sdk-{tid}", "link", f"{tid}: bundle asserted at SDK 26.0 must be rejected", f"neg-wrong-sdk-{tid}", [*base, app, "--platform", plat, "--sdk", "26.0"], "FAIL LC_BUILD_VERSION platform")
        # An iOS-only API must not compile for visionOS (and does for iOS: control below, once).
        negative(f"neg-ios-only-api-{tid}", "compile", f"{tid}: UIDevice.orientation (API_UNAVAILABLE(tvos, visionos)) must not compile", f"neg-ios-only-api-{tid}",
                 [*sc, "-module-name", "Neg", "-typecheck", f"{EX}/Negative/ios_only_api.swift"], "is unavailable in visionOS")
        # Control: without -enable-cross-import-overlays RealityView is not found.
        negative(f"neg-no-cross-import-{tid}", "compile", f"{tid}: Scenes3D.swift without -enable-cross-import-overlays must fail ('cannot find RealityView')", f"neg-no-cross-import-{tid}",
                 [*swiftc(triple, s, tid, ["-swift-version", "6", "-parse-as-library"]), "-module-name", "VisionLab", "-I", f"{W}/out/{tid}", "-typecheck", *lab], "cannot find 'RealityView' in scope")
    ios = f"{DL}/xcode-27-cirrus/sdks/iPhoneOS.platform/Developer/SDKs/iPhoneOS.sdk"
    if own("ctl-ios-only-api-ios"):
        p, _ = run("ctl-ios-only-api-ios", [*swiftc("arm64-apple-ios27.0", ios, "ios"), "-module-name", "Neg", "-typecheck", f"{EX}/Negative/ios_only_api.swift"])
        neg.append({"id": "ctl-ios-only-api-ios", "stage": "compile", "description": "control: the same file compiles for iOS, so the visionOS failure is platform-specific", "command_id": "ctl-ios-only-api-ios",
                    "expected_failure": "none (exit 0 required)", "result": "pass" if p.returncode == 0 else "fail"})
    # A device-triple link against the simulator SDK must fail.
    if own("neg-device-triple-simulator-sdk"):
        negative("neg-device-triple-simulator-sdk", "link", "arm64-apple-xros object linked against the XRSimulator SDK must fail", "neg-device-triple-simulator-sdk",
                 link(TARGETS["device"][1], sdk("XRSimulator"), [f"{W}/out/device-lab.o", f"{W}/out/device-sharecore.o", f"{W}/out/device-shim.o"], f"{W}/out/neg-link"), "incompatible with")

    # ---------------------------------------------------------------- evidence
    cl = {c["id"]: c["exit_code"] for c in cmds}
    if own("inspect-scene-role"): output("inspect-scene-role-log", f"{W}/logs/inspect-scene-role.log")
    allok = no_reality_tool and all(built.values()) and len(built) == len(sel) and all(signed.values()) and len(signed) == len(sel) and all(n["result"] == "pass" for n in neg)
    S = lambda pred, outp, why: ({"status": "pass", "command_ids": [c["id"] for c in cmds if pred(c["id"]) and c["exit_code"] == 0], "output_ids": [o["id"] for o in outs if outp(o["id"])]} if allok
                                 else {"status": "fail", "command_ids": [], "output_ids": [], "reason": why})
    ns = lambda why, st="not_run": {"status": st, "command_ids": [], "output_ids": [], "reason": why}
    insp = {e["sdk"].split("/")[0].split(".")[0]: e["tree_sha256"] for e in json.load(open(f"{DL}/xcode-27-cirrus/inspect.json"))}
    ver = plistlib.load(open(f"{DL}/xcode-27-cirrus/meta/version.plist", "rb"))
    assert ver["ProductBuildVersion"] == "27A9275", ver
    inputs = [{"id": f"{n.lower()}-sdk-27.0", "kind": "sdk", "sha256": insp[n], "produced_on": "linux-x86_64",
               "provenance": {"origin": "Xcode 27.1 (27A9275) SDK extracted from the public third-party Cirrus Labs tart image ghcr.io/cirruslabs/macos-tahoe-xcode:27.1 (docs/research/inix-006-sdk-extraction.md); sha256 is the SDK tree hash from inspect.json",
                              "retrieved_utc": "2026-10-17T00:00:00Z", "authenticated": False}} for n in ("XROS", "XRSimulator", "iPhoneOS")]
    h = hashlib.sha256()
    for d in (EX, f"{REPO}/examples/shared-core/Sources", f"{REPO}/examples/api-canaries"):
        for root, _, fs in sorted(os.walk(d)):
            for f in sorted(fs):
                h.update(open(os.path.join(root, f), "rb").read())
    inputs.append({"id": "visionos-lab-sources", "kind": "source", "sha256": h.hexdigest(), "produced_on": "linux-x86_64",
                   "provenance": {"origin": "examples/visionos-lab, examples/shared-core/Sources, examples/api-canaries (file contents in path order)", "retrieved_utc": now(), "authenticated": False}})
    git = lambda *x: subprocess.run(["git", "-C", REPO, *x], capture_output=True, text=True).stdout.strip()
    tool = lambda name, argv, path: {"name": name, "version": next(iter((subprocess.run(argv, capture_output=True, text=True, env=env).stdout or "?").splitlines()), "?").strip(), "sha256": sha(path)}
    cover = []
    for csv_id in ("realitykit", "arkit", "immersive-space", "usdkit"):
        for ass, res in (("compile", "pass"), ("link", "pass"), ("package", "pass"), ("runtime", "unverified")):
            cover.append({"csv_id": csv_id, "platform": "visionOS", "assertion": ass, "result": res if allok or res == "unverified" else "fail"})
    for csv_id in ("system-stat", "uikit-nstexttable"):
        for ass in ("compile", "link"):
            cover.append({"csv_id": csv_id, "platform": "visionOS", "assertion": ass, "result": "pass" if allok else "fail"})
    # Reality: a plain USDZ is packed and asserted; no .reality is compiled and nothing loads it here.
    cover.append({"csv_id": "reality-assets", "platform": "visionOS", "assertion": "compile", "result": "not_run"})
    cover.append({"csv_id": "reality-assets", "platform": "visionOS", "assertion": "package", "result": "pass" if allok else "fail"})
    summary = {t: built[t] for t in built}
    part_note = f"Part {a.part} only (targets {', '.join(sel)}). " if a.part else ""
    gate_note = "The device build also passed the 028 canary gate. " if "device" in sel else ""
    ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-037", "created_utc": now(),
          "host": {"os": "Linux", "arch": "x86_64", "kernel": platform.release(), "apple_build_execution": False},
          "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain"))},
          "tools": [tool("clang-llvm-23.1.3", [f"{LLVM}/clang", "--version"], f"{LLVM}/clang"), tool("ld64.lld-23.1.3", [f"{LLVM}/ld64.lld", "--version"], f"{LLVM}/ld64.lld"),
                    tool("swiftc-6.4.1", [f"{SW}/bin/swiftc", "--version"], f"{SW}/bin/swiftc")],
          "inputs": inputs, "commands": cmds, "outputs": outs,
          "stages": {"source_inspection": ({"status": "pass", "command_ids": [c for c in ("inspect-scene-role", "inspect-reality-tools", "inspect-xros-platform-tools") if cl.get(c) == 0], "output_ids": ["inspect-scene-role-log"]} if cl.get("inspect-scene-role") == 0 and no_reality_tool else ns("SDK header lacks the scene role", "fail")) if own("inspect-scene-role") else ns("the SDK inspection runs in the part that owns it"),
                     "compile": S(lambda i: i.endswith("-compile") and not i.startswith("neg"), lambda i: i.endswith("-obj"), "a compile step failed"),
                     "link": S(lambda i: i.endswith(("-link", "-link-gate")), lambda i: i.endswith(("-exe", "-gate-exe")), "a link step failed"),
                     "resource_processing": dict(S(lambda i: i.endswith(("-icon", "-usdz-pack")), lambda i: i.endswith(("-assets-car", "-scene-usdz")), "the icon or the USDZ step failed"), reason="the Info.plist partials, the privacy manifest and the app icon Assets.car (solid image stack, scripts/assets/visioncar.py, 7.INIX-149) are placed; Scene.usda is packed as a plain Scene.usdz and placed (7.INIX-250), not compiled to a .reality (7.INIX-148, 7.INIX-249), the icon car lacks the texture renditions (7.INIX-237) and was not loaded by CoreUI (7.INIX-238)"),
                     "packaging": S(lambda i: i.endswith(("-assemble", "-assert", "device-gate")), lambda i: i.endswith("-plist"), "assembly or an assertion failed"),
                     "signing": S(lambda i: "-sign-" in i or "-adhoc-" in i, lambda i: i.endswith("-signed-exe"), "an ad hoc signing step or its check failed"),
                     "runtime": ns("no Apple device or simulator host; nothing was executed, so no window, volume, immersive space, RealityKit entity or ARKit provider behaviour is verified", "unverified"),
                     "distribution": ns("no distribution identity or service used", "unverified")},
          "negative_tests": neg, "coverage": cover,
          "conclusion": {"result": "partial" if allok else "fail",
                         "statement": f"{part_note}visionOS device and simulator (arm64, deployment 27.0) builds of examples/visionos-lab, linking ShareCore, compiled, linked, were bundled, signed ad hoc on Linux (checked with scripts/signing/adhoc.py) and passed the Mach-O, scene-manifest and usage-string assertions: {summary}. {gate_note}{len(neg)} negative and control tests. Scene.usdz was packed on Linux and asserted as a USDZ container. Nothing was executed; no .reality was built and no shaders were compiled."}}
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
