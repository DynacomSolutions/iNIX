#!/usr/bin/env python3
"""5.INIX-025: cross-build the UI, accessibility and localisation probes (examples/ui-probes) on x86-64 Linux, assemble .app bundles (signed ad hoc, 11.INIX-548) with
compiled resources, assert them, and write an evidence-v1 record. Nothing is executed on any Apple platform.

  systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M nice -n19 \
    python3 -I scripts/ui-probes/run.py --downloads DIR --work DIR --repo REPO --viraptor BIN --rcodesign FILE --out evidence.json [--schema FILE] [--only ios,macos]

Per target (iOS, iOS simulator, tvOS, macOS): SwiftUI and UIKit/AppKit executables, each programmatic and resource-backed. The resource-backed
bundles hold lprojs compiled from the string catalogue (scripts/l10n), an Assets.car (viraptor/actool, 4.INIX-018; not for tvOS, see the report),
a nib (scripts/ib/xib2nib.py, iOS only) and a privacy manifest. Direct swiftc and clang with explicit -sdk, as scripts/tvos/run.py.
"""
import importlib.util, argparse, glob, hashlib, json, os, platform, plistlib, re, shutil, subprocess, sys, time

sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
now = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
HERE = os.path.dirname(os.path.abspath(__file__))
# id -> (inventory label, SDK dir, triple template, objdump platform, deployment, native framework, viraptor platform, viraptor device args)
TARGETS = {
    "ios": ("iOS", "iPhoneOS", "arm64-apple-ios17.0", "ios", "17.0", "UIKit", "iphoneos", ["iphone", "ipad"]),
    "iossimulator": ("iOSSimulator", "iPhoneSimulator", "arm64-apple-ios17.0-simulator", "iossimulator", "17.0", "UIKit", "iphonesimulator", ["iphone", "ipad"]),
    "tvos": ("tvOS", "AppleTVOS", "arm64-apple-tvos17.0", "tvos", "17.0", "UIKit", None, []),
    "macos": ("macOS", "MacOSX", "arm64-apple-macos14.0", "macos", "14.0", "AppKit", "macosx", ["mac"]),
}
VARIANTS = ("prog", "res")
KINDS = ("swiftui", "native")



def sign_stage(repo):
    """scripts/signing/stage.py (11.INIX-548): the shared ad hoc signing step."""
    spec = importlib.util.spec_from_file_location("sign_stage", f"{repo}/scripts/signing/stage.py")
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m.sign_app


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rcodesign", default=os.environ.get("INIX_RCODESIGN") or shutil.which("rcodesign"), required=not (os.environ.get("INIX_RCODESIGN") or shutil.which("rcodesign")), help="rcodesign for the ad hoc signing step (11.INIX-548); default $INIX_RCODESIGN, else rcodesign on PATH")
    for n in ("downloads", "work", "repo", "viraptor", "out"):
        ap.add_argument("--" + n, required=True)
    ap.add_argument("--schema")
    ap.add_argument("--macro-server", default=os.path.expanduser("~/.swiftpm/swift-sdks/darwin.artifactbundle/OpenAppleMacrosServer"), help="open reimplementation of Apple's macro plugins (3.INIX-016/085); read only")
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    DL, W, REPO = (os.path.abspath(x) for x in (a.downloads, a.work, a.repo))
    SW = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr"
    LLVM = f"{DL}/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"
    EX = f"{REPO}/examples/ui-probes"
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
        neg.append({"id": nid, "stage": stage, "description": desc, "command_id": cid, "expected_failure": expect,
                    "result": "pass" if p.returncode != 0 and expect in log else "fail"})

    # Minimal Swift resource dir (as scripts/tvos/run.py and scripts/coverage/cross_build.py).
    RES = f"{W}/swift-res/lib/swift"
    os.makedirs(RES)
    for e in os.listdir(f"{SW}/lib/swift"):
        if e not in ("CoreFoundation", "Block", "dispatch", "os", "_FoundationCShims", "_foundation_unicode"):
            os.symlink(f"{SW}/lib/swift/{e}", f"{RES}/{e}")
    open(f"{RES}/module.modulemap", "w").write(open(f"{SW}/lib/swift/shims/module.modulemap").read().replace('header "', 'header "shims/'))
    swiftc = lambda t, s, tag: [f"{SW}/bin/swiftc", "-target", t, "-sdk", s, "-resource-dir", RES, "-Xcc", "-isystem", "-Xcc", f"{SW}/lib/swift/clang/include",
                                "-module-cache-path", f"{W}/mc-{tag}", "-Xcc", f"-fmodules-cache-path={W}/cmc-{tag}", "-swift-version", "6", "-parse-as-library",
                                # SwiftUI declares @State and @Entry as macros (SwiftUIMacros); Apple's plugin is an arm64 Mach-O, so use the open server.
                                "-load-plugin-executable", f"{a.macro_server}#SwiftUIMacros"]
    link = lambda t, s, objs, fw, exe: [f"{LLVM}/clang", "-target", t, "-isysroot", s, f"--ld-path={LLVM}/ld64.lld", "-mlinker-version=1000", *objs, f"-L{s}/usr/lib/swift",
                                       *[x for f in fw for x in ("-framework", f)], "-o", exe]
    core = sorted(glob.glob(f"{EX}/Sources/UIProbesCore/*.swift"))

    # Resource compilation shared by the resource-backed bundles.
    L10N = f"{REPO}/scripts/l10n/l10n.py"
    lp = f"{W}/res/lproj"
    run("res-xcstrings", ["python3", "-I", L10N, "xcstrings", f"{EX}/resources/Localizable.xcstrings", lp])
    run("res-privacy", ["python3", "-I", L10N, "privacy", f"{W}/res/privacy-report.plist", f"{EX}/resources/PrivacyInfo.xcprivacy"])
    run("res-keys", ["python3", "-I", f"{HERE}/validate_keys.py"])
    run("res-nib", ["python3", "-I", f"{REPO}/scripts/ib/xib2nib.py", f"{EX}/resources/BadgeView.xib", f"{W}/res/BadgeView.nib"])
    cat = f"{W}/res/Assets.xcassets"
    os.makedirs(cat)
    shutil.copy(f"{REPO}/examples/asset-fixtures/ios.xcassets/Contents.json", cat)
    for s in ("Image-Scales.imageset", "Colour-SRGB.colorset"):
        shutil.copytree(f"{REPO}/examples/asset-fixtures/ios.xcassets/{s}", f"{cat}/{s}")

    results = {}  # build id -> {"platform", "kind", "variant", "ok"}
    only = [x for x in a.only.split(",") if x]
    for tid, (label, sdkn, triple, plat, dep, native, vplat, vdev) in TARGETS.items():
        if only and tid not in only:
            continue
        s = sdk(sdkn); SDKV = json.load(open(f"{s}/SDKSettings.json"))["Version"]  # 5.INIX-518: per platform (stable pin: iOS 27.1, the rest 27.0)
        # The Linux toolchain has no Darwin compiler-rt: SwiftUI availability checks need __isPlatformVersionAtLeast (shim from 3.INIX-028).
        shim = f"{W}/out/shim-{tid}.o"
        run(f"shim-{tid}-compile", [f"{LLVM}/clang", "-target", triple, "-isysroot", s, "-c", f"{REPO}/examples/api-canaries/src/compiler_rt_shim.c", "-o", shim])
        if vplat:
            od = f"{W}/res/assets-{tid}"
            os.makedirs(od)
            run(f"res-assets-{tid}", [a.viraptor, "--compile", od, "--platform", vplat, "--minimum-deployment-target", dep, *[x for d in vdev for x in ("--target-device", d)],
                                      "--output-partial-info-plist", f"{od}/p.plist", cat])
        for kind in KINDS:
            for var in VARIANTS:
                bid = f"{kind}-{var}-{tid}"
                nfw = native
                d = {"swiftui": f"{EX}/probes/swiftui", "native": f"{EX}/probes/{'appkit' if native == 'AppKit' else 'uikit'}"}[kind]
                app_src = f"{d}/{'ProgrammaticApp' if var == 'prog' else 'ResourceApp'}.swift"
                srcs = [*core, app_src] + ([f"{d}/ProbeViews.swift"] if kind == "swiftui" else [f"{d}/{'AppKit' if native == 'AppKit' else 'UIKit'}Probes.swift"])
                obj, exe = f"{W}/out/{bid}.o", f"{W}/out/{bid}"
                c, _ = run(f"{bid}-compile", [*swiftc(triple, s, tid), "-module-name", "Probe", "-wmo", "-c", *srcs, "-o", obj])
                ok = False
                if c.returncode == 0:
                    output(f"{bid}-obj", obj)
                    fw = ["Foundation", nfw] + (["SwiftUI"] if kind == "swiftui" else [])
                    l, _ = run(f"{bid}-link", link(triple, s, [obj, shim], fw, exe))
                    if l.returncode == 0:
                        output(bid, exe)
                        # bundle
                        mac = plat == "macos"
                        app = f"{W}/out/{bid}.app"
                        root = f"{app}/Contents" if mac else app
                        rsrc = f"{root}/Resources" if mac else root
                        os.makedirs(f"{root}/MacOS" if mac else root)
                        os.makedirs(rsrc, exist_ok=True)
                        shutil.copy(exe, f"{root}/{'MacOS/' if mac else ''}Probe")
                        pl = {"CFBundleExecutable": "Probe", "CFBundleIdentifier": "uk.co.dynacom.inix.uiprobe", "CFBundleName": "Probe", "CFBundlePackageType": "APPL",
                              "CFBundleVersion": "1", "CFBundleShortVersionString": "1.0", "CFBundleDevelopmentRegion": "en",
                              "CFBundleSupportedPlatforms": [sdkn]}
                        if mac:
                            pl.update(LSMinimumSystemVersion=dep, NSPrincipalClass="NSApplication")
                        else:
                            pl.update(MinimumOSVersion=dep, UIDeviceFamily=[3] if plat == "tvos" else [1, 2], UIRequiredDeviceCapabilities=["arm64"])
                        if var == "res":
                            pl["CFBundleLocalizations"] = ["ar", "en", "fr", "ja"]
                            for lproj in glob.glob(f"{lp}/*.lproj"):
                                shutil.copytree(lproj, f"{rsrc}/{os.path.basename(lproj)}")
                            shutil.copy(f"{EX}/resources/PrivacyInfo.xcprivacy", rsrc)
                            if vplat and os.path.exists(f"{W}/res/assets-{tid}/Assets.car"):
                                shutil.copy(f"{W}/res/assets-{tid}/Assets.car", rsrc)
                            if plat.startswith("ios") and os.path.exists(f"{W}/res/BadgeView.nib"):
                                shutil.copy(f"{W}/res/BadgeView.nib", rsrc)
                        plistlib.dump(pl, open(f"{root}/Info.plist", "wb"))
                        output(f"{bid}-plist", f"{root}/Info.plist")
                        flags = ["--framework", nfw] + (["--framework", "SwiftUI"] if kind == "swiftui" else [])
                        if var == "res":
                            flags += ["--resources"] + (["--assets"] if vplat else []) + (["--nib"] if plat.startswith("ios") else [])
                        v, _ = run(f"{bid}-assert", ["python3", "-I", f"{HERE}/assert_app.py", app, "--objdump", f"{LLVM}/llvm-objdump", "--platform", plat, "--minos", dep, "--sdk", SDKV, *flags])
                        ok = v.returncode == 0
                        # 11.INIX-548: ad hoc signing on Linux, checked with scripts/signing/adhoc.py
                        ok = ok and sign_stage(REPO)(run, REPO, a.rcodesign, bid, app, f"{W}/out/signed/{bid}.app")
                        if ok: output(f"{bid}-signed-exe", f"{W}/out/signed/{bid}.app/Contents/MacOS/Probe" if mac else f"{W}/out/signed/{bid}.app/Probe")
                results[bid] = {"platform": label, "kind": kind, "variant": var, "ok": ok}

        # Negative tests: API not available on the platform must not compile.
        neg_src = {"tvos": ("bad_uikit_tvos.swift", "unavailable"), "ios": ("bad_appkit_ios.swift", "no such module 'AppKit'"),
                   "iossimulator": ("bad_appkit_ios.swift", "no such module 'AppKit'"), "macos": ("bad_uikit_macos.swift", "no such module 'UIKit'")}[tid]
        negative(f"neg-unavailable-{tid}", "compile", f"{label}: {neg_src[0]} must not compile ({neg_src[1]})", f"neg-unavailable-{tid}",
                 [*swiftc(triple, s, tid), "-module-name", "Neg", "-wmo", "-c", f"{EX}/probes/neg/{neg_src[0]}", "-o", f"{W}/out/neg-{tid}.o"], neg_src[1])
        # Negative tests on the bundle assertions: a mutated copy of the resource-backed bundle must be rejected.
        good = f"{W}/out/swiftui-res-{tid}.app"
        if results.get(f"swiftui-res-{tid}", {}).get("ok"):
            base = ["--objdump", f"{LLVM}/llvm-objdump", "--platform", plat, "--minos", dep, "--sdk", SDKV, "--framework", "SwiftUI", "--resources"]
            rs = lambda app: f"{app}/Contents/Resources" if plat == "macos" else app
            for mid, desc, mutate, want in (
                ("missing-lproj", "bundle without fr.lproj", lambda app: shutil.rmtree(f"{rs(app)}/fr.lproj"), "FAIL lproj set"),
                ("arabic-plural", "ar stringsdict without the few form", None, "FAIL ar: stringsdict"),
                ("wrong-minos", "bundle asserted at minos 99.0", None, "FAIL LC_BUILD_VERSION minos 99.0"),
                ("wrong-sdk", "bundle asserted at SDK 26.0 (built with 27.0)", None, "FAIL LC_BUILD_VERSION sdk 26.0"),
            ):
                bad = f"{W}/out/mut-{mid}-{tid}.app"
                shutil.copytree(good, bad)
                extra = []
                if mid == "arabic-plural":
                    pth = f"{rs(bad)}/ar.lproj/Localizable.stringsdict"
                    d = plistlib.load(open(pth, "rb"))
                    del d["probe.items %lld"]["value"]["few"]
                    plistlib.dump(d, open(pth, "wb"))
                elif mutate:
                    mutate(bad)
                argv = ["python3", "-I", f"{HERE}/assert_app.py", bad, *base]
                if mid == "wrong-minos":
                    argv[argv.index("--minos") + 1] = "99.0"
                if mid == "wrong-sdk":
                    argv[argv.index("--sdk") + 1] = "26.0"
                negative(f"neg-{mid}-{tid}", "packaging" if mid in ("missing-lproj", "arabic-plural") else "link", f"{label}: {desc} must be rejected", f"neg-{mid}-{tid}", argv, want)
    # missing localisation key: validator must catch it
    cat_json = json.load(open(f"{EX}/resources/Localizable.xcstrings"))
    del cat_json["strings"]["probe.greeting"]
    json.dump(cat_json, open(f"{W}/res/missing-key.xcstrings", "w"))
    negative("neg-missing-l10n-key", "resource_processing", "a probe uses probe.greeting but the catalogue lacks it: validator must fail", "neg-missing-l10n-key",
             ["python3", "-I", f"{HERE}/validate_keys.py", "--catalogue", f"{W}/res/missing-key.xcstrings"], "key 'probe.greeting' used in")
    del cat_json["strings"]["probe.title"]["localizations"]["ar"]
    cat_json["strings"]["probe.greeting"] = json.load(open(f"{EX}/resources/Localizable.xcstrings"))["strings"]["probe.greeting"]
    json.dump(cat_json, open(f"{W}/res/missing-locale.xcstrings", "w"))
    negative("neg-missing-l10n-locale", "resource_processing", "probe.title has no Arabic value: validator must fail", "neg-missing-l10n-locale",
             ["python3", "-I", f"{HERE}/validate_keys.py", "--catalogue", f"{W}/res/missing-locale.xcstrings"], "has no ar localisation")

    # ---------------------------------------------------------------- evidence
    allok = bool(results) and all(r["ok"] for r in results.values()) and all(n["result"] == "pass" for n in neg) and all(c["exit_code"] == 0 for c in cmds if c["id"].startswith("res-"))
    S = lambda pred, outp, why: ({"status": "pass", "command_ids": [c["id"] for c in cmds if pred(c["id"]) and c["exit_code"] == 0], "output_ids": [o["id"] for o in outs if outp(o["id"])]} if allok
                                 else {"status": "fail", "command_ids": [], "output_ids": [], "reason": why})
    ns = lambda why, st="not_run": {"status": st, "command_ids": [], "output_ids": [], "reason": why}
    insp = {e["sdk"].split("/")[0].split(".")[0]: e["tree_sha256"] for e in json.load(open(f"{DL}/xcode-27-cirrus/inspect.json"))}
    ver = plistlib.load(open(f"{DL}/xcode-27-cirrus/meta/version.plist", "rb"))
    assert ver["ProductBuildVersion"] == "27A9275", ver
    inputs = [{"id": f"{t[1].lower()}-sdk-27.0", "kind": "sdk", "sha256": insp[t[1]], "produced_on": "linux-x86_64",
               "provenance": {"origin": "Xcode 27.1 (27A9275) SDK extracted from the public third-party Cirrus Labs tart image ghcr.io/cirruslabs/macos-tahoe-xcode:27.1 (docs/research/inix-006-sdk-extraction.md); sha256 is the SDK tree hash from inspect.json",
                              "retrieved_utc": "2026-10-17T00:00:00Z", "authenticated": False}} for t in TARGETS.values()]
    h = hashlib.sha256()
    for root, _, fs in sorted(os.walk(EX)):
        if ".build" in root:
            continue
        for f in sorted(fs):
            h.update(open(os.path.join(root, f), "rb").read())
    inputs.append({"id": "ui-probes-sources", "kind": "source", "sha256": h.hexdigest(), "produced_on": "linux-x86_64",
                   "provenance": {"origin": "examples/ui-probes (concatenated file contents in path order)", "retrieved_utc": now(), "authenticated": False}})
    inputs.append({"id": "viraptor-actool", "kind": "toolchain", "sha256": sha(a.viraptor), "produced_on": "linux-x86_64",
                   "provenance": {"origin": "viraptor/actool e7a65f308dea3aa25cf885d2ae33a0caec4448bb built from source (docs/research/inix-018-assets.md)", "retrieved_utc": now(), "authenticated": False}})
    git = lambda *x: subprocess.run(["git", "-C", REPO, *x], capture_output=True, text=True).stdout.strip()
    tool = lambda name, argv, path: {"name": name, "version": next(iter((subprocess.run(argv, capture_output=True, text=True, env=env).stdout or "?").splitlines()), "?").strip(), "sha256": sha(path)}
    cover = []
    csv_by_kind = {"swiftui": ["swiftui", "swiftui-navstack", "accessibility"], "native": ["accessibility"]}
    for bid, r in results.items():
        ids = csv_by_kind[r["kind"]] + (["uikit"] if r["kind"] == "native" and r["platform"] != "macOS" else ["appkit"] if r["kind"] == "native" else [])
        if r["variant"] == "res":
            ids += ["l10n-xcstrings", "l10n-stringsdict", "privacy-manifest"] + (["asset-catalog"] if r["platform"] != "tvOS" else []) + (["storyboard"] if r["platform"].startswith("iOS") else [])
        for i in ids:
            for ass in ("compile", "link", "package"):
                cover.append({"csv_id": i, "platform": "iOS" if r["platform"] == "iOSSimulator" else r["platform"], "assertion": ass, "result": "pass" if r["ok"] else "fail"})
    cover = [dict(t) for t in {tuple(sorted(c.items())) for c in cover}]
    cover.sort(key=lambda c: (c["csv_id"], c["platform"], c["assertion"]))
    summary = {b: r["ok"] for b, r in sorted(results.items())}
    ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-025", "created_utc": now(),
          "host": {"os": "Linux", "arch": "x86_64", "kernel": platform.release(), "apple_build_execution": False},
          "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain"))},
          "tools": [tool("clang-llvm-23.1.3", [f"{LLVM}/clang", "--version"], f"{LLVM}/clang"), tool("ld64.lld-23.1.3", [f"{LLVM}/ld64.lld", "--version"], f"{LLVM}/ld64.lld"),
                    tool("llvm-objdump-23.1.3", [f"{LLVM}/llvm-objdump", "--version"], f"{LLVM}/llvm-objdump"), tool("swiftc-6.4.1", [f"{SW}/bin/swiftc", "--version"], f"{SW}/bin/swiftc")],
          "inputs": inputs, "commands": cmds, "outputs": outs,
          "stages": {"source_inspection": ns("builds only; no source-only claim"),
                     "compile": S(lambda i: i.endswith("-compile") and not i.startswith(("neg", "shim")), lambda i: i.endswith("-obj"), "a probe failed to compile"),
                     "link": S(lambda i: i.endswith("-link"), lambda i: i.count("-") == 2, "a probe failed to link"),
                     "resource_processing": S(lambda i: i.startswith("res-"), lambda i: i.endswith("-plist"), "a resource step failed"),
                     "packaging": S(lambda i: i.endswith("-assert"), lambda i: i.endswith("-plist"), "a bundle assertion failed"),
                     "signing": S(lambda i: "-sign-" in i or "-adhoc-" in i, lambda i: i.endswith("-signed-exe"), "an ad hoc signing step or its check failed"),
                     "runtime": ns("no Apple device, simulator or hardware host; no probe was executed, so no accessibility, Dynamic Type, VoiceOver, reduced-motion, plural or layout-direction behaviour is verified", "unverified"),
                     "distribution": ns("no distribution identity or service used", "unverified")},
          "negative_tests": neg, "coverage": cover,
          "conclusion": {"result": "partial" if allok else "fail",
                         "statement": f"{sum(r['ok'] for r in results.values())} of {len(results)} probe builds (SwiftUI and UIKit/AppKit, programmatic and resource-backed, iOS, iOS simulator, tvOS, macOS) compiled, linked, were bundled unsigned and passed the Mach-O, Info.plist and resource assertions: {summary}. Nothing was executed."}}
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
