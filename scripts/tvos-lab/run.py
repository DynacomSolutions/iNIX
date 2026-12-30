#!/usr/bin/env python3
"""6.INIX-031: cross-build examples/tvos-lab (app plus Top Shelf extension) for tvOS device arm64, simulator arm64 (no x86_64 simulator, 10.INIX-942) against the
stable (Xcode 27.1 image) SDKs on x86-64 Linux, assemble unsigned bundles with the INIX-022 assembler, assert them, run the INIX-028 canary gate, and write an
evidence-v1 record. Nothing is executed.

  systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M nice -n19 \
    python3 -I scripts/tvos-lab/run.py --downloads DIR --work DIR --repo REPO --out evidence.json [--schema FILE] [--part K/2]

13.INIX-905: CI runs one cell per --part. A part record covers its own targets only, so committed evidence comes from a run without --part.
Direct swiftc and clang with explicit -sdk, as scripts/visionos-lab/run.py. ShareCore (examples/shared-core) is compiled as its own module and linked.
"""
import importlib.util, argparse, hashlib, json, os, platform, plistlib, re, shutil, subprocess, sys, time

sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
now = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
HERE = os.path.dirname(os.path.abspath(__file__))
SDKV = "27.0"
DEPLOY = os.environ.get("INIX_DEPLOYMENT_TARGET", SDKV)  # 10.INIX-259: the 27.0 SDK built for an older OS (26.0), as Xcode does; the default is the 27.0 build of 6.INIX-031
# id -> (SDK dir, arch, triple, bundle platform)
TARGETS = {"device": ("AppleTVOS", "arm64", f"arm64-apple-tvos{DEPLOY}", "appletvos"),
           "simulator": ("AppleTVSimulator", "arm64", f"arm64-apple-tvos{DEPLOY}-simulator", "appletvsimulator")}
# 13.INIX-905: --part K/N runs the targets of PARTS[K-1] and nothing else, so CI runs one cell per part and no cell is long. The parts hold every target once. ONCE maps each check that
# no target owns to the target whose part runs it. The Assets.car steps (tvcar-*) run in every part, because each bundle needs the car. scripts/ci/selftest_toolchain_split.py proves the split.
PARTS = (("device",), ("simulator",))
ONCE = {"neg-actool-brand-assets": "simulator", "inspect-tv-asset-writers": "simulator", "ctl-ios": "device", "neg-device-triple-simulator-sdk": "device"}
APP_FW = ["Foundation", "SwiftUI", "UIKit", "AVFoundation", "AVKit", "GameController", "TVUIKit"]
EXT_FW = ["Foundation", "TVServices"]
FLAGS = ["-swift-version", "6", "-parse-as-library"]
BID = "uk.co.dynacom.inix.tvoslab"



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
    EX = f"{REPO}/examples/tvos-lab"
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

    def control(nid, desc, cid, argv):
        p, _ = run(cid, argv)
        neg.append({"id": nid, "stage": "compile", "description": desc, "command_id": cid, "expected_failure": "none (exit 0 required)", "result": "pass" if p.returncode == 0 else "fail"})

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
    link = lambda t, s, objs, exe, fws=APP_FW, appex=False: [f"{LLVM}/clang", "-target", t, "-isysroot", s, f"--ld-path={LLVM}/ld64.lld", "-mlinker-version=1000", *objs, f"-L{s}/usr/lib/swift",
                                                              *[x for f in fws for x in ("-framework", f)],
                                                              f"-Wl,-rpath,{'@executable_path/../../Frameworks' if appex else '@executable_path/Frameworks'}",
                                                              *(["-fapplication-extension", "-Wl,-e,_NSExtensionMain"] if appex else []), "-o", exe]
    srcs = lambda d: sorted(f"{d}/{f}" for f in os.listdir(d) if f.endswith(".swift"))
    core, lab, shelf = srcs(f"{REPO}/examples/shared-core/Sources/ShareCore"), srcs(f"{EX}/Sources/TVLab"), srcs(f"{EX}/Sources/TopShelf")
    cn = f"{REPO}/examples/api-canaries/src"

    # Resources: the tvOS catalogue (brand assets and image stacks) through the INIX-078 actool stand-in.
    fixtures = f"{REPO}/examples/asset-fixtures/tvos.xcassets"
    # 5.INIX-599: the stand-in now compiles this catalogue (brand assets, stacks, Top Shelf) byte-equal to actool, so the negative uses an asset kind it still cannot write: a symbol set.
    neg_cat = f"{W}/neg-symbol.xcassets"; os.makedirs(f"{neg_cat}/S.symbolset", exist_ok=True)
    for rel in ("Contents.json", "S.symbolset/Contents.json"): open(f"{neg_cat}/{rel}", "w").write('{"info": {"author": "xcode", "version": 1}}\n')
    if own("neg-actool-brand-assets"):
        negative("neg-actool-brand-assets", "resource_processing", "the Linux actool stand-in must reject a tvOS catalogue with an asset it cannot write (a symbol set): no Assets.car",
                 "neg-actool-brand-assets", ["python3", "-I", f"{REPO}/scripts/swiftbuild/standins/actool.py", neg_cat, "--compile", f"{W}/actool-out", "--platform", "appletvos",
                                             "--minimum-deployment-target", DEPLOY, "--output-format", "human-readable-text", "--output-partial-info-plist", f"{W}/actool-partial.plist"],
                 "unsupported platform 'appletvos'")  # 5.INIX-599: brand assets are written now, so 4.INIX-569's brand-asset refusal no longer applies on tvOS
    # The INIX-162 tvOS writer (scripts/assets/tvcar.py) compiles the demo brand assets and image stacks to Assets.car and the partial Info.plist keys.
    icon, art = "App Icon & Top Shelf Image", f"{W}/assets"
    run("tvcar-demo-catalogue", ["python3", "-I", f"{REPO}/scripts/assets/tvcar.py", "--demo-catalogue", f"{W}/assets-src/Lab.xcassets"])
    run("tvcar-compile", ["python3", "-I", f"{REPO}/scripts/assets/tvcar.py", f"{W}/assets-src/Lab.xcassets", "--compile", art, "--minimum-deployment-target", DEPLOY,
                          "--app-icon", icon, "--output-partial-info-plist", f"{art}/partial.plist"])
    assets_ok = os.path.isfile(f"{art}/Assets.car") and os.path.isfile(f"{art}/partial.plist")
    if assets_ok: output("assets-car", f"{art}/Assets.car"); output("assets-partial-plist", f"{art}/partial.plist")
    if own("inspect-tv-asset-writers"):
        run("inspect-tv-asset-writers", ["grep", "-n", "tvOS brand assets and image stacks", f"{REPO}/docs/research/inix-018-assets.md"])

    built, signed = {}, {}
    for tid, (sdkn, arch, triple, plat) in sel.items():
        s = sdk(sdkn)
        o = lambda n: f"{W}/out/{tid}-{n}.o"
        sc = swiftc(triple, s, tid)
        steps = [("sharecore", [*sc, "-module-name", "ShareCore", "-emit-module", "-emit-module-path", f"{W}/out/{tid}/ShareCore.swiftmodule", "-wmo", "-c", *core, "-o", o("sharecore")]),
                 ("lab", [*sc, "-module-name", "TVLab", "-I", f"{W}/out/{tid}", "-wmo", "-c", *lab, "-o", o("lab")]),
                 ("topshelf", [*sc, "-module-name", "TopShelf", "-application-extension", "-I", f"{W}/out/{tid}", "-wmo", "-c", *shelf, "-o", o("topshelf")]),
                 ("shim", [f"{LLVM}/clang", "-target", triple, "-isysroot", s, "-c", f"{cn}/compiler_rt_shim.c", "-o", o("shim")])]
        if tid == "device":
            steps += [("canary-swift", [*sc, "-module-name", "Canaries", "-c", f"{cn}/canaries.swift", "-o", o("canary-swift")]),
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
            exe, ext, gexe = f"{W}/out/{tid}/TVLab", f"{W}/out/{tid}/TopShelf", f"{W}/out/{tid}/TVLab-gate"
            l1, _ = run(f"{tid}-link", link(triple, s, [o("lab"), o("sharecore"), o("shim")], exe))
            l2, _ = run(f"{tid}-link-extension", link(triple, s, [o("topshelf"), o("sharecore"), o("shim")], ext, EXT_FW, appex=True))
            l3 = None
            if tid == "device":
                l3, _ = run("device-link-gate", link(triple, s, [o("lab"), o("sharecore"), o("shim"), o("canary-swift"), o("canary-objc")], gexe))
            if l1.returncode == 0 and l2.returncode == 0:
                output(f"{tid}-exe", exe); output(f"{tid}-extension-exe", ext)
                if l3 is not None and l3.returncode == 0:
                    output(f"{tid}-gate-exe", gexe)
                sdkd = {"canonical": f"{plat}{SDKV}", "version": SDKV}
                spec = {"kind": "app", "platform": plat, "name": "TVLab", "bundle_id": BID, "min_os": DEPLOY, "sdk": sdkd, "executable": exe,
                        "partial_plists": [f"{EX}/Resources/Info.plist"] + ([f"{art}/partial.plist"] if assets_ok else []), "assets_car": f"{art}/Assets.car" if assets_ok else None, "privacy": f"{EX}/Resources/PrivacyInfo.xcprivacy",
                        "plugins": [{"kind": "appex", "platform": plat, "name": "TopShelf", "bundle_id": BID + ".topshelf", "min_os": DEPLOY, "sdk": sdkd, "executable": ext,
                                     "partial_plists": [f"{EX}/Resources/TopShelf-Info.plist"]}]}
                json.dump(spec, open(f"{W}/out/{tid}/spec.json", "w"))
                run(f"{tid}-assemble", ["python3", "-I", f"{REPO}/scripts/bundle/assemble.py", f"{W}/out/{tid}/spec.json", f"{W}/out/{tid}"])
                app = f"{W}/out/{tid}/TVLab.app"
                if os.path.isdir(app):
                    output(f"{tid}-plist", f"{app}/Info.plist"); output(f"{tid}-extension-plist", f"{app}/PlugIns/TopShelf.appex/Info.plist")
                    if assets_ok: run(f"{tid}-assets-car", ["python3", "-I", f"{REPO}/scripts/assets/car.py", "dump", f"{app}/Assets.car"])
                    v, _ = run(f"{tid}-assert", ["python3", "-I", f"{HERE}/verify.py", app, "--platform", plat, "--arch", arch, "--minos", DEPLOY, "--sdk", SDKV])
                    ok = v.returncode == 0
                    # 11.INIX-548: ad hoc signing on Linux (extension first, then the app), checked with scripts/signing/adhoc.py
                    signed[tid] = ok and sign_stage(REPO)(run, REPO, a.rcodesign, tid, app, f"{W}/out/{tid}/signed/TVLab.app", nested=["PlugIns/TopShelf.appex"])
                    if signed[tid]: output(f"{tid}-signed-exe", f"{W}/out/{tid}/signed/TVLab.app/TVLab")
                if tid == "device":
                    g, _ = run("device-gate", ["python3", "-I", f"{REPO}/scripts/api-canaries/gate.py", "check", "--binary", gexe, "--platform", "tvos", "--floor", SDKV])
                    ok = ok and g.returncode == 0 and l3.returncode == 0
                    negative("neg-gate-27.1", "link", "the 028 gate at floor 27.1 must reject the 27.0 device binary", "device-gate-27.1",
                             ["python3", "-I", f"{REPO}/scripts/api-canaries/gate.py", "check", "--binary", gexe, "--platform", "tvos", "--floor", "27.1"], "below the tvOS floor 27.1")
        built[tid] = ok

        app = f"{W}/out/{tid}/TVLab.app"
        if built[tid]:
            base = ["python3", "-I", f"{HERE}/verify.py"]
            tail = ["--platform", plat, "--arch", arch]

            def mutant(mid, fn):
                bad = f"{W}/out/{tid}/mut-{mid}/TVLab.app"
                shutil.copytree(app, bad)
                fn(bad)
                return bad

            def plist(rel, fn):
                def go(b):
                    p = f"{b}/{rel}"; i = plistlib.load(open(p, "rb")); fn(i); plistlib.dump(i, open(p, "wb"))
                return go

            def wrong_folder(b):
                os.makedirs(f"{b}/Frameworks"); shutil.move(f"{b}/PlugIns/TopShelf.appex", f"{b}/Frameworks/TopShelf.appex")
            ext_pl = "PlugIns/TopShelf.appex/Info.plist"
            for mid, desc, fn, want in (
                    ("appex-wrong-folder", "Top Shelf extension moved from PlugIns to Frameworks", wrong_folder, "sits in one of"),
                    ("no-extension-point", "extension Info.plist without an NSExtension dictionary", plist(ext_pl, lambda i: i.pop("NSExtension")), "appex Info.plist has NSExtension or EXAppExtensionAttributes with an extension point"),
                    ("wrong-extension-point", "extension point com.apple.widgetkit-extension instead of the Top Shelf point", plist(ext_pl, lambda i: i["NSExtension"].update(NSExtensionPointIdentifier="com.apple.widgetkit-extension")), "FAIL Top Shelf extension point is"),
                    ("icon-not-in-assets-car", "CFBundlePrimaryIcon names a stack that Assets.car does not hold", plist("Info.plist", lambda i: i["CFBundleIcons"].update(CFBundlePrimaryIcon="No Such Icon")), "FAIL TVLab.app: CFBundleIconName No Such Icon is an app icon in Assets.car"),
                    ("ios-family", "Info.plist with UIDeviceFamily [1, 2]", plist("Info.plist", lambda i: i.update(UIDeviceFamily=[1, 2])), "FAIL UIDeviceFamily"),
                    ("ios-orientations", "Info.plist with the iOS-only UISupportedInterfaceOrientations key", plist("Info.plist", lambda i: i.update(UISupportedInterfaceOrientations=["UIInterfaceOrientationPortrait"])), "FAIL no iOS-only Info.plist keys")):
                negative(f"neg-{mid}-{tid}", "packaging", f"{tid}: {desc} must be rejected", f"neg-{mid}-{tid}", [*base, mutant(mid, fn), *tail], want)
            other = "appletvsimulator" if plat == "appletvos" else "appletvos"
            negative(f"neg-wrong-platform-{tid}", "link", f"{tid}: bundle asserted as {other} must be rejected", f"neg-wrong-platform-{tid}", [*base, app, "--platform", other, "--arch", arch], f"FAIL app: LC_BUILD_VERSION platform {other}")
            negative(f"neg-wrong-minos-{tid}", "link", f"{tid}: bundle asserted at minos 99.0 must be rejected", f"neg-wrong-minos-{tid}", [*base, app, *tail, "--minos", "99.0"], "FAIL app: LC_BUILD_VERSION platform")
            negative(f"neg-wrong-sdk-{tid}", "link", f"{tid}: bundle asserted at SDK 26.0 must be rejected", f"neg-wrong-sdk-{tid}", [*base, app, *tail, "--sdk", "26.0"], "FAIL app: LC_BUILD_VERSION platform")
        # iOS-only API and an iOS-only framework must not compile for tvOS.
        negative(f"neg-ios-only-api-{tid}", "compile", f"{tid}: UIDevice.orientation (API_UNAVAILABLE(tvos, visionos)) must not compile", f"neg-ios-only-api-{tid}",
                 [*sc, "-module-name", "Neg", "-typecheck", f"{EX}/Negative/ios_only_api.swift"], "is unavailable in tvOS")
        negative(f"neg-coremotion-{tid}", "compile", f"{tid}: import CoreMotion (not in the tvOS SDK) must not compile", f"neg-coremotion-{tid}",
                 [*sc, "-module-name", "Neg", "-typecheck", f"{EX}/Negative/coremotion.swift"], "no such module 'CoreMotion'")
    ios = f"{DL}/xcode-27-cirrus/sdks/iPhoneOS.platform/Developer/SDKs/iPhoneOS.sdk"
    for n, f in (("ios-only-api", "ios_only_api"), ("coremotion", "coremotion")) if own("ctl-ios") else ():
        control(f"ctl-{n}-ios", f"control: the same {f}.swift compiles for iOS, so the tvOS failure is platform-specific", f"ctl-{n}-ios",
                [*swiftc("arm64-apple-ios27.0", ios, "ios"), "-module-name", "Neg", "-typecheck", f"{EX}/Negative/{f}.swift"])
    # A device-triple link against the simulator SDK must fail.
    if own("neg-device-triple-simulator-sdk"):
        negative("neg-device-triple-simulator-sdk", "link", "arm64-apple-tvos object linked against the AppleTVSimulator SDK must fail", "neg-device-triple-simulator-sdk",
                 link(TARGETS["device"][2], sdk("AppleTVSimulator"), [f"{W}/out/device-lab.o", f"{W}/out/device-sharecore.o", f"{W}/out/device-shim.o"], f"{W}/out/neg-link"), "incompatible with")

    # ---------------------------------------------------------------- evidence
    cl = {c["id"]: c["exit_code"] for c in cmds}
    if own("inspect-tv-asset-writers"): output("inspect-tv-asset-writers-log", f"{W}/logs/inspect-tv-asset-writers.log")
    if own("neg-actool-brand-assets"): output("neg-actool-brand-assets-log", f"{W}/logs/neg-actool-brand-assets.log")
    allok = all(built.values()) and len(built) == len(sel) and all(signed.values()) and len(signed) == len(sel) and all(n["result"] == "pass" for n in neg) and (cl.get("inspect-tv-asset-writers") == 0 or not own("inspect-tv-asset-writers")) and assets_ok
    S = lambda pred, outp, why: ({"status": "pass", "command_ids": [c["id"] for c in cmds if pred(c["id"]) and c["exit_code"] == 0], "output_ids": [o["id"] for o in outs if outp(o["id"])]} if allok
                                 else {"status": "fail", "command_ids": [], "output_ids": [], "reason": why})
    ns = lambda why, st="not_run": {"status": st, "command_ids": [], "output_ids": [], "reason": why}
    insp = {e["sdk"].split("/")[0].split(".")[0]: e["tree_sha256"] for e in json.load(open(f"{DL}/xcode-27-cirrus/inspect.json"))}
    ver = plistlib.load(open(f"{DL}/xcode-27-cirrus/meta/version.plist", "rb"))
    assert ver["ProductBuildVersion"] == "27A9275", ver
    inputs = [{"id": f"{n.lower()}-sdk-27.0", "kind": "sdk", "sha256": insp[n], "produced_on": "linux-x86_64",
               "provenance": {"origin": "Xcode 27.1 (27A9275) SDK extracted from the public third-party Cirrus Labs tart image ghcr.io/cirruslabs/macos-tahoe-xcode:27.1 (docs/research/inix-006-sdk-extraction.md); sha256 is the SDK tree hash from inspect.json",
                              "retrieved_utc": "2026-10-17T00:00:00Z", "authenticated": False}} for n in ("AppleTVOS", "AppleTVSimulator", "iPhoneOS")]
    h = hashlib.sha256()
    for d in (EX, f"{REPO}/examples/shared-core/Sources", f"{REPO}/examples/api-canaries", fixtures):
        for root, _, fs in sorted(os.walk(d)):
            for f in sorted(fs):
                h.update(open(os.path.join(root, f), "rb").read())
    inputs.append({"id": "tvos-lab-sources", "kind": "source", "sha256": h.hexdigest(), "produced_on": "linux-x86_64",
                   "provenance": {"origin": "examples/tvos-lab, examples/shared-core/Sources, examples/api-canaries, examples/asset-fixtures/tvos.xcassets (file contents in path order)", "retrieved_utc": now(), "authenticated": False}})
    git = lambda *x: subprocess.run(["git", "-C", REPO, *x], capture_output=True, text=True).stdout.strip()
    tool = lambda name, argv, path: {"name": name, "version": next(iter((subprocess.run(argv, capture_output=True, text=True, env=env).stdout or "?").splitlines()), "?").strip(), "sha256": sha(path)}
    cover = []
    for csv_id in ("avplayer", "avkit", "gamecontroller", "tvuikit", "tvservices"):
        for ass, res in (("compile", "pass"), ("link", "pass"), ("package", "pass"), ("runtime", "unverified")):
            if csv_id != "tvservices" and ass == "package":
                continue
            cover.append({"csv_id": csv_id, "platform": "tvOS", "assertion": ass, "result": res if allok or res == "unverified" else "fail"})
    for csv_id in ("system-stat", "uikit-nstexttable"):
        for ass in ("compile", "link"):
            cover.append({"csv_id": csv_id, "platform": "tvOS", "assertion": ass, "result": "pass" if allok else "fail"})
    cover.append({"csv_id": "tv-brand-assets", "platform": "tvOS", "assertion": "package", "result": "pass" if allok else "fail"})
    summary = dict(built)
    part_note = f"Part {a.part} only (targets {', '.join(sel)}). " if a.part else ""
    gate_note = "The device build also passed the 028 canary gate. " if "device" in sel else ""
    ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-031", "created_utc": now(),
          "host": {"os": "Linux", "arch": "x86_64", "kernel": platform.release(), "apple_build_execution": False},
          "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain"))},
          "tools": [tool("clang-llvm-23.1.3", [f"{LLVM}/clang", "--version"], f"{LLVM}/clang"), tool("ld64.lld-23.1.3", [f"{LLVM}/ld64.lld", "--version"], f"{LLVM}/ld64.lld"),
                    tool("swiftc-6.4.1", [f"{SW}/bin/swiftc", "--version"], f"{SW}/bin/swiftc")],
          "inputs": inputs, "commands": cmds, "outputs": outs,
          "stages": {"source_inspection": ({"status": "pass", "command_ids": ["inspect-tv-asset-writers"], "output_ids": ["inspect-tv-asset-writers-log"]} if cl.get("inspect-tv-asset-writers") == 0 else ns("018 asset-writer finding not found", "fail")) if own("inspect-tv-asset-writers") else ns("the 018 asset-writer finding is checked in the part that owns it"),
                     "compile": S(lambda i: i.endswith("-compile") and not i.startswith("neg"), lambda i: i.endswith("-obj"), "a compile step failed"),
                     "link": S(lambda i: i.endswith(("-link", "-link-extension", "-link-gate")), lambda i: i.endswith(("-exe", "-gate-exe")), "a link step failed"),
                     "resource_processing": S(lambda i: i.startswith("tvcar-"), lambda i: i.startswith("assets-"), "tvcar did not produce Assets.car"),
                     "packaging": S(lambda i: i.endswith(("-assemble", "-assert", "device-gate")), lambda i: i.endswith("-plist"), "assembly or an assertion failed"),
                     "signing": S(lambda i: "-sign-" in i or "-adhoc-" in i, lambda i: i.endswith("-signed-exe"), "an ad hoc signing step or its check failed"),
                     "runtime": ns("no Apple device or simulator host; nothing was executed, so no focus update, remote press, playback, controller event or Top Shelf load is verified", "unverified"),
                     "distribution": ns("no distribution identity or service used", "unverified")},
          "negative_tests": neg, "coverage": cover,
          "conclusion": {"result": "partial" if allok else "fail",
                         "statement": f"{part_note}tvOS device arm64 and simulator arm64 (no x86_64: iNIX builds arm64 only, 10.INIX-942; deployment 27.0) builds of examples/tvos-lab with its Top Shelf extension, linking ShareCore, compiled, linked, were bundled with the appex, signed ad hoc on Linux (extension then app, checked with scripts/signing/adhoc.py) under PlugIns and passed the Mach-O, Info.plist and bundle assertions: {summary}. {gate_note}{len(neg)} negative and control tests. An Assets.car with the App Icon and Top Shelf Image brand assets (layered image stacks) from the INIX-162 Linux writer is in the app bundle and parses with scripts/assets/car.py, and the bundle's Info.plist carries CFBundleIcons and TVTopShelfImage. Nothing was executed; CoreUI loading of that car, the radiosity renditions (INIX-239), nibs and shaders were not checked or built."}}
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
