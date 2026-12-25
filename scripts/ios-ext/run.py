#!/usr/bin/env python3
"""6.INIX-030: cross-build examples/ios-extensions (host app plus share, widget with Live Activity, notification service, notification content, intents and
App Intents extensions) for iOS device (arm64) and iOS simulator (arm64 only, 10.INIX-942: no x86_64 simulator) against the stable (Xcode 27.1 image) SDKs on x86-64 Linux, assemble unsigned bundles with the
INIX-022 assembler, sign them ad hoc through the INIX-121 codesign stand-in (extensions first, then the app), assert them, run the INIX-028 canary gate and write
an evidence-v1 record. Nothing is executed.

  systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M nice -n19 \
    python3 -I scripts/ios-ext/run.py --downloads DIR --work DIR --repo REPO [--viraptor-actool FILE] --rcodesign FILE --out evidence.json [--schema FILE] [--part K/2]

13.INIX-905: CI runs one cell per --part. A part record covers its own targets only, so committed evidence comes from a run without --part."""
import argparse, hashlib, importlib.util, json, os, platform, plistlib, re, shutil, subprocess, sys, time

sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
now = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from verify import EXPECT
sys.path.insert(0, os.path.join(HERE, "..", "signing"))
import siments  # noqa: E402
TARGETS = {"device": ("iPhoneOS", "arm64-apple-ios27.0", "iphoneos", "arm64"),
           "simulator": ("iPhoneSimulator", "arm64-apple-ios27.0-simulator", "iphonesimulator", "arm64")}
# 13.INIX-905: --part K/N runs the targets of PARTS[K-1] and nothing else, so CI runs one cell per part and no cell is long. The parts hold every target once. ONCE maps a check that
# no target owns (it reads the objects of one target) to the target whose part runs it. scripts/ci/selftest_toolchain_split.py proves both. The actool steps of a part cover its own platforms.
PARTS = (("device",), ("simulator",))
ONCE = {"neg-device-triple-simulator-sdk": "device"}
HOST_FW = ["Foundation", "SwiftUI", "UIKit", "ActivityKit", "AppIntents"]
FLAGS = ["-swift-version", "6", "-parse-as-library"]
SDKV, MINOS, BID, NAME = "27.1", "27.0", "uk.co.dynacom.inix.iosext", "IOSExt"  # 5.INIX-518: iPhoneOS SDK of the stable pin; deployment floor 27.0


def lab_helpers(repo):
    spec = importlib.util.spec_from_file_location("ioslab_run", f"{repo}/scripts/ios-lab/run.py")
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m.fill_images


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
    for n in ("downloads", "work", "repo", "out", "rcodesign"):
        ap.add_argument("--" + n, required=True)
    ap.add_argument("--viraptor-actool", default=os.environ.get("INIX_VIRAPTOR_ACTOOL") or None, help="optional legacy viraptor/actool binary; omitted uses the native scripts/swiftbuild/standins/actool.py writer")
    ap.add_argument("--schema")
    ap.add_argument("--part", help=f"K/{len(PARTS)}: run only the targets of part K (13.INIX-905); default every target")
    ap.add_argument("--macro-server", default=os.path.expanduser("~/.swiftpm/swift-sdks/darwin.artifactbundle/OpenAppleMacrosServer"), help="open reimplementation of Apple's macro plugins; read only")
    a = ap.parse_args()
    sel = select_targets(a.part)
    DL, W, REPO = (os.path.abspath(x) for x in (a.downloads, a.work, a.repo))
    SW = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr"
    LLVM = f"{DL}/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"
    EX = f"{REPO}/examples/ios-extensions"
    env = {k: v for k, v in os.environ.items() if k != "LD_LIBRARY_PATH"}
    VA = os.path.abspath(a.viraptor_actool) if a.viraptor_actool else None
    if VA:
        env["INIX_VIRAPTOR_ACTOOL"] = VA
    else:
        env.pop("INIX_VIRAPTOR_ACTOOL", None)
    env["INIX_RCODESIGN"] = os.path.abspath(a.rcodesign)
    sdk = lambda n: f"{DL}/xcode-27-cirrus/sdks/{n}.platform/Developer/SDKs/{n}.sdk"
    shutil.rmtree(W, ignore_errors=True)
    os.makedirs(f"{W}/logs"); os.makedirs(f"{W}/out")
    scrub = lambda s: s.replace(W, "$WORK").replace(DL, "$DOWNLOADS").replace(REPO, "$REPO").replace(VA or "\0", "$VIRAPTOR_ACTOOL").replace(a.viraptor_actool or "\0", "$VIRAPTOR_ACTOOL").replace(a.rcodesign, "$RCODESIGN").replace(os.path.expanduser("~"), "$HOME")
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
        if neg[-1]["result"] == "fail":
            print(log[-600:])

    RES = f"{W}/swift-res/lib/swift"
    os.makedirs(RES)
    for e in os.listdir(f"{SW}/lib/swift"):
        if e not in ("CoreFoundation", "Block", "dispatch", "os", "_FoundationCShims", "_foundation_unicode"):
            os.symlink(f"{SW}/lib/swift/{e}", f"{RES}/{e}")
    open(f"{RES}/module.modulemap", "w").write(open(f"{SW}/lib/swift/shims/module.modulemap").read().replace('header "', 'header "shims/'))
    swiftc = lambda t, s, tag, ext=True: [f"{SW}/bin/swiftc", "-target", t, "-sdk", s, "-resource-dir", RES, "-Xcc", "-isystem", "-Xcc", f"{SW}/lib/swift/clang/include",
                                          "-module-cache-path", f"{W}/mc-{tag}", "-Xcc", f"-fmodules-cache-path={W}/cmc-{tag}", *FLAGS, *(["-application-extension"] if ext else []),
                                          "-load-plugin-executable", f"{a.macro_server}#SwiftUIMacros"]
    link = lambda t, s, objs, fws, exe, ext=None: [f"{LLVM}/clang", "-target", t, "-isysroot", s, f"--ld-path={LLVM}/ld64.lld", "-mlinker-version=1000", *objs, f"-L{s}/usr/lib/swift",
                                                   *(["-fapplication-extension", f"-Wl,-e,{ext}"] if ext else []),
                                                   *[x for f in fws for x in ("-framework", f)], "-o", exe]
    srcs = lambda d: sorted(f"{EX}/Sources/{d}/{f}" for f in os.listdir(f"{EX}/Sources/{d}") if f.endswith(".swift"))
    cn = f"{REPO}/examples/api-canaries/src"
    py = lambda *x: ["python3", "-I", *x]
    cfg = json.load(open(f"{EX}/config/info.json"))
    host_ents, ext_ents = f"{EX}/config/host.entitlements", f"{EX}/config/extension.entitlements"

    os.makedirs(f"{W}/out/Assets")
    shutil.copytree(f"{EX}/Resources/Assets.xcassets", f"{W}/out/Assets/Assets.xcassets")
    lab_helpers(REPO)(f"{W}/out/Assets/Assets.xcassets")
    car = {}
    for plat in [p for p in ("iphoneos", "iphonesimulator") if p in {t[2] for t in sel.values()}]:
        os.makedirs(f"{W}/out/car-{plat}")
        p, _ = run(f"actool-{plat}", py(f"{REPO}/scripts/swiftbuild/standins/actool.py", f"{W}/out/Assets/Assets.xcassets", "--compile", f"{W}/out/car-{plat}", "--platform", plat,
                                         "--minimum-deployment-target", MINOS, "--app-icon", "AppIcon", "--target-device", "iphone", "--target-device", "ipad",
                                         "--output-format", "human-readable-text", "--output-partial-info-plist", f"{W}/out/car-{plat}/partial.plist"))
        car[plat] = p.returncode == 0 and os.path.isfile(f"{W}/out/car-{plat}/Assets.car")
        if car[plat]:
            output(f"assets-car-{plat}", f"{W}/out/car-{plat}/Assets.car")

    built, signed = {}, {}
    for tid, (sdkn, triple, plat, arch) in sel.items():
        s = sdk(sdkn)
        T = f"{W}/out/{tid}"; os.makedirs(T)
        sc = swiftc(triple, s, tid)
        shim = f"{T}/shim.o"
        okc = run(f"{tid}-shim-compile", [f"{LLVM}/clang", "-target", triple, "-isysroot", s, "-c", f"{cn}/compiler_rt_shim.c", "-o", shim])[0].returncode == 0
        shared = f"{T}/shared.o"
        r = run(f"{tid}-shared-compile", [*sc, "-module-name", "IOSExtShared", "-emit-module", "-emit-module-path", f"{T}/IOSExtShared.swiftmodule", "-wmo", "-c", *srcs("Shared"), "-o", shared])
        okc = okc and r[0].returncode == 0
        if r[0].returncode == 0:
            output(f"{tid}-shared-obj", shared)
        common = [shared, shim]
        objs = {}
        for name in ("Host", *EXPECT):
            o = f"{T}/{name}.o"
            r = run(f"{tid}-{name}-compile", [*sc, "-module-name", name, "-I", T, "-wmo", "-c", *srcs(name), "-o", o])
            okc = okc and r[0].returncode == 0
            objs[name] = o
            if r[0].returncode == 0:
                output(f"{tid}-{name}-obj", o)
        ok = False
        if okc:
            exes = {}
            for name, o in objs.items():
                exe = f"{T}/bin-{name}"
                fws = HOST_FW if name == "Host" else sorted({*EXPECT[name][3], "Foundation", "ActivityKit"})
                simx = []
                if plat == "iphonesimulator":   # 11.INIX-602: Xcode links a simulator target's entitlements into the executable and signs it without them (scripts/signing/siments.py)
                    simx = siments.link_flags(*siments.write(plistlib.load(open(host_ents if name == "Host" else ext_ents, "rb")), T, f"{name}.{'app' if name == 'Host' else 'appex'}"))
                r = run(f"{tid}-{name}-link", link(triple, s, [o, *common], fws, exe, None if name == "Host" else EXPECT[name][4]) + simx)
                if r[0].returncode == 0:
                    exes[name] = exe
                    output(f"{tid}-{name}-exe", exe)
            cdir = f"{W}/out/car-{plat}"
            if len(exes) == len(objs) and car[plat]:
                tool = {"sdk_settings": f"{s}/SDKSettings.json", "platform": plat, "min_os": MINOS}
                plugins = [dict(kind="appex", name=n, bundle_id=f"{BID}.{n.lower()}", executable=exes[n], info=cfg["extensions"][n], **tool) for n in EXPECT]
                spec = dict(kind="app", name=NAME, bundle_id=BID, executable=exes["Host"], info=cfg["host"], partial_plists=[f"{cdir}/partial.plist"], assets_car=f"{cdir}/Assets.car",
                            privacy=f"{EX}/config/PrivacyInfo.xcprivacy", plugins=plugins, **tool)
                json.dump(spec, open(f"{T}/spec.json", "w"), indent=1)
                run(f"{tid}-assemble", py(f"{REPO}/scripts/bundle/assemble.py", f"{T}/spec.json", T))
            app = f"{T}/{NAME}.app"
            vargs = lambda b, h=host_ents, e=ext_ents, p=plat, ar=arch, mo=MINOS, sk=SDKV: py(f"{HERE}/verify.py", b, "--platform", p, "--arch", ar, "--minos", mo, "--sdk", sk, "--host-entitlements", h, "--ext-entitlements", e)
            if os.path.isdir(app):
                output(f"{tid}-plist", f"{app}/Info.plist")
                ok = run(f"{tid}-assert", vargs(app))[0].returncode == 0
            if tid == "device":
                gexe = f"{T}/IOSExt-gate"
                canary = [("canary-swift", [*swiftc(triple, s, tid, False), "-module-name", "Canaries", "-c", f"{cn}/canaries.swift", "-o", f"{T}/canary-swift.o"]),
                          ("canary-objc", [f"{LLVM}/clang", "-target", triple, "-isysroot", s, "-fobjc-arc", "-Dmain=inix_canary_main", "-c", f"{cn}/canaries.m", "-o", f"{T}/canary-objc.o"])]
                gok = all(run(f"device-{n}-compile", c)[0].returncode == 0 for n, c in canary)
                gok = gok and run("device-link-gate", link(triple, s, [objs["Host"], *common, f"{T}/canary-swift.o", f"{T}/canary-objc.o"], HOST_FW, gexe))[0].returncode == 0
                if gok:
                    output("device-gate-exe", gexe)
                ok = ok and gok and run("device-gate", py(f"{REPO}/scripts/api-canaries/gate.py", "check", "--binary", gexe, "--platform", "ios", "--floor", "27.1"))[0].returncode == 0
                negative("neg-gate-floor-27.9", "packaging", "device build must fail the 028 gate at floor 27.9 (SDK 27.1)", py(f"{REPO}/scripts/api-canaries/gate.py", "check", "--binary", gexe, "--platform", "ios", "--floor", "27.9"), "is below the iOS floor 27.9")
            # Ad hoc signing (INIX-121 stand-in): each extension with the extension entitlements, then the app with the host entitlements.
            sapp = f"{T}/signed/{NAME}.app"
            if ok:
                shutil.copytree(app, sapp, symlinks=True)
                cs = py(f"{REPO}/scripts/swiftbuild/standins/codesign.py", "--force", "--sign", "-")
                ent = lambda b, e: (lambda x: ["--entitlements", x] if x else [])(siments.sign_entitlements(f"{b}/{os.path.basename(b).rsplit('.', 1)[0]}", e))  # 11.INIX-602: none for a simulator build that links them
                sg = all(run(f"{tid}-sign-{n}", [*cs, *ent(f"{sapp}/PlugIns/{n}.appex", ext_ents), f"{sapp}/PlugIns/{n}.appex"])[0].returncode == 0 for n in EXPECT)
                sg = sg and run(f"{tid}-sign-app", [*cs, *ent(sapp, host_ents), sapp])[0].returncode == 0
                sg = sg and all(run(f"{tid}-adhoc-{n}", py(f"{REPO}/scripts/signing/adhoc.py", "--rcodesign", a.rcodesign, "--executable", e, p))[0].returncode == 0
                                for n, e, p in [(NAME, NAME, sapp), *((n, n, f"{sapp}/PlugIns/{n}.appex") for n in EXPECT)])
                sg = sg and run(f"{tid}-signed-assert", [*vargs(sapp), "--signed", a.rcodesign])[0].returncode == 0
                output(f"{tid}-signed-exe", f"{sapp}/{NAME}")
                if sg and os.environ.get("INIX_SIGN_IDENTITY"):  # 11.INIX-559: the same bundle signed with the Dynacom Apple Development identity (scripts/signing/with_identity.py)
                    spec = importlib.util.spec_from_file_location("sign_stage", f"{REPO}/scripts/signing/stage.py"); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
                    sg = m.identity_sign(run, REPO, a.rcodesign, tid, app, f"{T}/signed-id/{NAME}.app", [f"PlugIns/{n}.appex" for n in EXPECT], host_ents, ext_ents)
                signed[tid] = sg
        built[tid] = ok

        if ok:
            def mutant(mid, fn):
                d = f"{T}/mut-{mid}"; shutil.copytree(app, f"{d}/{NAME}.app", symlinks=True)
                he, ee = plistlib.load(open(host_ents, "rb")), plistlib.load(open(ext_ents, "rb"))
                fn(f"{d}/{NAME}.app", he, ee)
                plistlib.dump(he, open(f"{d}/h.entitlements", "wb")); plistlib.dump(ee, open(f"{d}/e.entitlements", "wb"))
                return vargs(f"{d}/{NAME}.app", f"{d}/h.entitlements", f"{d}/e.entitlements")

            def xinfo(name, fn):
                def f(b, h, e):
                    p = f"{b}/PlugIns/{name}.appex/Info.plist"; i = plistlib.load(open(p, "rb")); fn(i); plistlib.dump(i, open(p, "wb"))
                return f

            def move(b, h, e):
                os.makedirs(f"{b}/Frameworks"); shutil.move(f"{b}/PlugIns/Share.appex", f"{b}/Frameworks/Share.appex")
            cases = (("wrong-point-widget", "Widget extension point com.apple.widgetkit-extensions (typo)", xinfo("Widget", lambda i: i["NSExtension"].update(NSExtensionPointIdentifier="com.apple.widgetkit-extensions")), "FAIL Widget.appex: NSExtensionPointIdentifier is com.apple.widgetkit-extension"),
                     ("wrong-point-swapped", "Share extension declares the notification-service point", xinfo("Share", lambda i: i["NSExtension"].update(NSExtensionPointIdentifier="com.apple.usernotifications.service")), "FAIL Share.appex: NSExtensionPointIdentifier is com.apple.share-services"),
                     ("no-nsextension", "NotificationContent without NSExtension", xinfo("NotificationContent", lambda i: i.pop("NSExtension")), "FAIL NotificationContent.appex: NSExtension is a dictionary"),
                     ("no-principal-class", "IntentsExt without NSExtensionPrincipalClass", xinfo("IntentsExt", lambda i: i["NSExtension"].pop("NSExtensionPrincipalClass")), "FAIL IntentsExt.appex: NSExtensionPrincipalClass"),
                     ("no-display-name", "Share without CFBundleDisplayName (installd refuses the app, 11.INIX-602)", xinfo("Share", lambda i: i.pop("CFBundleDisplayName")), "FAIL Share.appex: CFBundleDisplayName"),
                     ("no-intents-supported", "IntentsExt without IntentsSupported", xinfo("IntentsExt", lambda i: i["NSExtension"]["NSExtensionAttributes"].pop("IntentsSupported")), "FAIL IntentsExt.appex: NSExtensionAttributes has IntentsSupported"),
                     ("extension-in-frameworks", "Share.appex moved from PlugIns to Frameworks", move, "FAIL Frameworks/Share.appex sits in PlugIns/"),
                     ("missing-extension", "Widget.appex removed", lambda b, h, e: shutil.rmtree(f"{b}/PlugIns/Widget.appex"), "FAIL exactly the expected extensions are embedded"),
                     ("bundle-id-prefix", "Share bundle id outside the host's namespace", xinfo("Share", lambda i: i.update(CFBundleIdentifier="uk.co.other.share")), "FAIL Share.appex: bundle id extends"),
                     ("deployment-above-host", "Widget MinimumOSVersion 28.0 above the host's 27.0", xinfo("Widget", lambda i: i.update(MinimumOSVersion="28.0")), "FAIL Widget.appex: MinimumOSVersion 27.0"),
                     ("no-live-activities", "host without NSSupportsLiveActivities", lambda b, h, e: (lambda p, i: (i.pop("NSSupportsLiveActivities"), plistlib.dump(i, open(p, "wb"))))(f"{b}/Info.plist", plistlib.load(open(f"{b}/Info.plist", "rb"))), "FAIL host Info.plist has NSSupportsLiveActivities"),
                     ("group-mismatch", "extension entitled for a group the host lacks", lambda b, h, e: e.update({"com.apple.security.application-groups": ["group.other"]}), "FAIL extension entitlements: app groups are a non-empty subset"),
                     ("host-no-group", "host entitlements without the app group", lambda b, h, e: h.pop("com.apple.security.application-groups"), "FAIL host: every app-group literal in the executable is entitled"),
                     ("ext-no-group", "extension entitlements without the app group", lambda b, h, e: e.pop("com.apple.security.application-groups"), "FAIL Share.appex: every app-group literal in the executable is in the extension entitlements"),
                     ("no-privacy-userdefaults", "privacy manifest without UserDefaults", lambda b, h, e: plistlib.dump({"NSPrivacyTracking": False, "NSPrivacyAccessedAPITypes": []}, open(f"{b}/PrivacyInfo.xcprivacy", "wb")), "FAIL privacy manifest declares UserDefaults"))
            for mid, desc, fn, want in cases:
                negative(f"neg-{mid}-{tid}", "packaging", f"{tid}: {desc} must be rejected", mutant(mid, fn), want)
            other = "iphonesimulator" if plat == "iphoneos" else "iphoneos"
            negative(f"neg-wrong-platform-{tid}", "link", f"{tid}: bundle asserted as {other} must be rejected", vargs(app, p=other), f"FAIL host: LC_BUILD_VERSION platform {other}")
            negative(f"neg-wrong-arch-{tid}", "link", f"{tid}: arm64 bundle asserted as arm64e must be rejected", vargs(app, ar="arm64e"), "FAIL Widget.appex: Mach-O architecture")
            negative(f"neg-wrong-minos-{tid}", "link", f"{tid}: bundle asserted at minos 99.0 must be rejected", vargs(app, mo="99.0"), "FAIL Share.appex: LC_BUILD_VERSION platform")
            negative(f"neg-wrong-sdk-{tid}", "link", f"{tid}: bundle asserted at SDK 26.0 must be rejected", vargs(app, sk="26.0"), "FAIL Share.appex: LC_BUILD_VERSION platform")
            if signed.get(tid):
                # The app's CodeResources seals every file of every nested bundle, so the app-level check catches a changed extension.
                for what, rel, off in (("resource", "PlugIns/Widget.appex/Info.plist", None), ("executable", "PlugIns/Share.appex/Share", 200)):
                    d = f"{T}/tamper-{what}"; shutil.copytree(sapp, f"{d}/{NAME}.app", symlinks=True)
                    with open(f"{d}/{NAME}.app/{rel}", "r+b") as f:
                        f.seek(0, 2) if off is None else f.seek(off)
                        b = f.read(1) if off is not None else b""
                        f.seek(0, 2) if off is None else f.seek(off)
                        f.write(b"\0" if off is None else bytes([b[0] ^ 1]))
                    negative(f"neg-tamper-{what}-{tid}", "signing", f"{tid}: {rel} changed after signing must be rejected", py(f"{REPO}/scripts/signing/adhoc.py", "--rcodesign", a.rcodesign, "--executable", NAME, f"{d}/{NAME}.app"), "REJECT: sealed file changed")
                d = f"{T}/signed-mismatch"; shutil.copytree(app, f"{d}/{NAME}.app", symlinks=True)
                e = plistlib.load(open(ext_ents, "rb")); e["com.apple.security.application-groups"] = ["group.other"]; plistlib.dump(e, open(f"{d}/other.entitlements", "wb"))
                cs = py(f"{REPO}/scripts/swiftbuild/standins/codesign.py", "--force", "--sign", "-")
                run(f"{tid}-sign-mismatch-share", [*cs, "--entitlements", f"{d}/other.entitlements", f"{d}/{NAME}.app/PlugIns/Share.appex"])
                run(f"{tid}-sign-mismatch-app", [*cs, "--entitlements", host_ents, f"{d}/{NAME}.app"])
                negative(f"neg-signed-group-mismatch-{tid}", "signing", f"{tid}: Share signed with a group the host lacks must be rejected", [*vargs(f"{d}/{NAME}.app"), "--signed", a.rcodesign], "FAIL Share.appex: signed entitlements")
        # Compile-time negatives: extension-unsafe API, and an API newer than the deployment target.
        negative(f"neg-extension-unsafe-api-{tid}", "compile", f"{tid}: UIApplication.shared in an app extension must not compile", [*sc, "-module-name", "Neg", "-typecheck", f"{EX}/Negative/app_api_in_extension.swift"], "is unavailable in application extensions")
        run(f"{tid}-control-app-api-in-app", [*swiftc(triple, s, tid, False), "-module-name", "Ctl", "-typecheck", f"{EX}/Negative/app_api_in_extension.swift"])
        negative(f"neg-unavailable-api-{tid}", "compile", f"{tid}: a symbol marked @available(iOS 99) must not compile at deployment 27.0", [*sc, "-module-name", "Neg", "-typecheck", f"{EX}/Negative/unavailable_api.swift"], "is only available in iOS 99")
    if ONCE["neg-device-triple-simulator-sdk"] in sel:
        negative("neg-device-triple-simulator-sdk", "link", "arm64-apple-ios object linked against the iPhoneSimulator SDK must fail",
                 link(TARGETS["device"][1], sdk("iPhoneSimulator"), [f"{W}/out/device/Host.o", f"{W}/out/device/shared.o", f"{W}/out/device/shim.o"], HOST_FW, f"{W}/out/neg-link"), "incompatible with")

    # ---------------------------------------------------------------- evidence
    allok = all(built.values()) and len(built) == len(sel) and all(signed.get(t) for t in sel) and all(n["result"] == "pass" for n in neg) and all(car.values()) \
        and all(c["exit_code"] == 0 for c in cmds if not c["id"].startswith("neg-"))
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
    for d in (EX, f"{REPO}/examples/api-canaries"):
        for root, _, fs in sorted(os.walk(d)):
            for f in sorted(fs):
                h.update(open(os.path.join(root, f), "rb").read())
    inputs.append({"id": "ios-extensions-sources", "kind": "source", "sha256": h.hexdigest(), "produced_on": "linux-x86_64",
                   "provenance": {"origin": "examples/ios-extensions and examples/api-canaries (file contents in path order)", "retrieved_utc": now(), "authenticated": False}})
    tc_inputs = [("rcodesign", a.rcodesign, "apple-codesign 0.29.0 release binary (x86_64 Linux musl), used by the 3.INIX-121 codesign stand-in for ad hoc signatures only")]
    if VA:
        tc_inputs.insert(0, ("viraptor-actool", VA, "viraptor/actool at the commit pinned in docs/research/inix-078-tool-standins.md, built from source"))
    for iid, path, origin in tc_inputs:
        inputs.append({"id": iid, "kind": "toolchain", "sha256": sha(path), "produced_on": "linux-x86_64", "provenance": {"origin": origin, "retrieved_utc": now(), "authenticated": False}})
    git = lambda *x: subprocess.run(["git", "-C", REPO, *x], capture_output=True, text=True).stdout.strip()
    tool = lambda name, argv, path: {"name": name, "version": next(iter((subprocess.run(argv, capture_output=True, text=True, env=env).stdout or "?").splitlines()), "?").strip(), "sha256": sha(path)}
    cover = []
    for csv_id in ("widgetkit", "activitykit", "uiactivity-share", "notif-service-ext"):
        for ass in ("compile", "link", "package"):
            cover.append({"csv_id": csv_id, "platform": "iOS", "assertion": ass, "result": "pass" if allok else "fail"})
        cover.append({"csv_id": csv_id, "platform": "iOS", "assertion": "runtime", "result": "unverified"})
    summary = dict(built)
    part_note = f"Part {a.part} only (targets {', '.join(sel)}). " if a.part else ""
    gate_note = "The device build also passed the 028 canary gate at floor 27.0. " if "device" in sel else ""
    ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-030", "created_utc": now(),
          "host": {"os": "Linux", "arch": "x86_64", "kernel": platform.release(), "apple_build_execution": False},
          "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain"))},
          "tools": [tool("clang-llvm-23.1.3", [f"{LLVM}/clang", "--version"], f"{LLVM}/clang"), tool("ld64.lld-23.1.3", [f"{LLVM}/ld64.lld", "--version"], f"{LLVM}/ld64.lld"),
                    tool("swiftc-6.4.1", [f"{SW}/bin/swiftc", "--version"], f"{SW}/bin/swiftc")],
          "inputs": inputs, "commands": cmds, "outputs": outs,
          "stages": {"source_inspection": ns("no source inspection beyond the build; extension point identifiers and attributes come from documentation and framework headers and were not compared with an Xcode-built bundle"),
                     "compile": S(lambda i: i.endswith("-compile") and not i.startswith("neg"), lambda i: i.endswith("-obj"), "a compile step failed"),
                     "link": S(lambda i: i.endswith(("-link", "-link-gate")), lambda i: i.endswith(("-exe", "-gate-exe")), "a link step failed"),
                     "resource_processing": S(lambda i: i.startswith("actool-"), lambda i: i.startswith("assets-car"), "a resource step failed"),
                     "packaging": S(lambda i: i.endswith(("-assemble", "-assert", "device-gate")), lambda i: i.endswith("-plist"), "assembly or an assertion failed"),
                     "signing": S(lambda i: "-sign-" in i or "-adhoc-" in i or "-signed-assert" in i, lambda i: i.endswith("-signed-exe"), "an ad hoc signing step or its check failed") if allok else ns("a build or check failed", "fail"),
                     "runtime": ns("no Apple device or simulator host; nothing was executed, so no extension was loaded, no widget rendered, no Live Activity started and no app-group container opened", "unverified"),
                     "distribution": ns("no distribution identity or service used", "unverified")},
          "negative_tests": neg, "coverage": cover,
          "conclusion": {"result": "partial" if allok else "fail",
                         "statement": f"{part_note}iOS device (arm64) and simulator (arm64; no x86_64: iNIX builds arm64 only, 10.INIX-942), deployment 27.0, builds of examples/ios-extensions (host app plus share, widget with Live Activity, notification service, notification content, intents and App Intents extensions) were compiled, linked, bundled with the extensions in PlugIns, signed ad hoc (extensions first) and passed the per-extension NSExtension, bundle id, deployment target, Mach-O and app-group assertions: {summary}. {gate_note}{len(neg)} negative tests. Nothing was executed."}}
    json.dump(ev, open(a.out, "w"), indent=1)
    open(a.out, "a").write("\n")
    if a.schema:
        import jsonschema
        jsonschema.Draft202012Validator(json.load(open(a.schema))).validate(ev)
        print("schema ok")
    print(json.dumps(summary)); print("negatives:", [(n["id"], n["result"]) for n in neg if n["result"] != "pass"]); print("ALL OK" if allok else "NOT ALL OK")
    sys.exit(0 if allok else 1)


if __name__ == "__main__":
    main()
