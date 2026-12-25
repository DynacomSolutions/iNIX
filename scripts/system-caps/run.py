#!/usr/bin/env python3
"""5.INIX-027: cross-build the system-capability probes (examples/system-caps) on x86-64 Linux, assemble unsigned bundles with the 022 assembler, check
them, and write an evidence-v1 record. Nothing runs on an Apple platform and nothing is signed.

  systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M timeout 3000 nice -n19 \
    python3 -I scripts/system-caps/run.py --downloads DIR --work DIR --out docs/research/evidence/inix-027-evidence.json [--only iphoneos,macosx] [--allow-dirty]

Per platform (iOS, iOS simulator, macOS, tvOS, watchOS, visionOS): one app with every probe. iOS, iOS simulator and macOS also embed a notification service and
a widget extension as .appex. Direct swiftc and clang over the stable (Xcode 27.1 image) SDKs, as scripts/ui-probes/run.py (INIX-025).
"""
import argparse, glob, hashlib, json, os, platform as host, plistlib, re, shutil, subprocess, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE); sys.path.insert(0, f"{REPO}/scripts/lib")
from lld_path import ld64_lld
import caps

sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
now = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
# id -> (coverage label, SDK dir, triple, minimum OS, UI framework, background modes exist, extensions built)
TARGETS = {
    "iphoneos": ("iOS", "iPhoneOS", "arm64-apple-ios17.0", "17.0", "UIKit", True, True),
    "iphonesimulator": ("iOS", "iPhoneSimulator", "arm64-apple-ios17.0-simulator", "17.0", "UIKit", True, True),
    "macosx": ("macOS", "MacOSX", "arm64-apple-macos14.0", "14.0", "AppKit", False, True),
    "appletvos": ("tvOS", "AppleTVOS", "arm64-apple-tvos17.0", "17.0", "UIKit", True, False),
    "watchos": ("watchOS", "WatchOS", "arm64_32-apple-watchos10.0", "10.0", "WatchKit", False, False),
    "xros": ("visionOS", "XROS", "arm64-apple-xros1.0", "1.0", "UIKit", True, False),
}
FWS = ["Foundation", "UserNotifications", "AppIntents", "StoreKit", "CloudKit", "CoreLocation"]
EXTS = {"NotificationService": ["Foundation", "UserNotifications"], "Widget": ["Foundation", "SwiftUI", "WidgetKit"]}
OWNED = {"usernotifications": "notifications", "backgroundtasks": "background", "appintents": "app-intents", "storekit": "storekit", "cloudkit": "cloudkit",
         "universal-links": "universal-links", "app-groups": "app-groups"}
EX = f"{REPO}/examples/system-caps"
BUNDLE_ID = "uk.co.dynacom.inix.syscaps"


def main():
    ap = argparse.ArgumentParser()
    for n in ("downloads", "work", "out"):
        ap.add_argument("--" + n, required=True)
    ap.add_argument("--only", default=""); ap.add_argument("--allow-dirty", action="store_true")
    # 5.INIX-252: the macOS VM discovery result for the Linux-linked App Intents bundles (scripts/appintents/mac_oracle.py), judged by scripts/appintents/discovery.py.
    ap.add_argument("--discovery", help="docs/research/inix-252-discovery.json: appintents package is pass for a platform only when every one of its builds is discovered there")
    a = ap.parse_args()
    DL, W = os.path.abspath(a.downloads), os.path.abspath(a.work)
    git = lambda *x: subprocess.run(["git", "-C", REPO, *x], capture_output=True, text=True).stdout.strip()
    dirty = git("status", "--porcelain", "--", ".", f":!{os.path.relpath(os.path.abspath(a.out), REPO)}")
    if dirty and not a.allow_dirty:
        sys.exit("working tree is dirty; commit first:\n" + dirty)
    SW = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr"; LLVM = f"{DL}/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"
    sdk = lambda n: f"{DL}/xcode-27-cirrus/sdks/{n}.platform/Developer/SDKs/{n}.sdk"
    env = {k: v for k, v in os.environ.items() if k != "LD_LIBRARY_PATH"}
    shutil.rmtree(W, ignore_errors=True); os.makedirs(f"{W}/logs"); os.makedirs(f"{W}/out")
    scrub = lambda s: s.replace(W, "$WORK").replace(DL, "$DOWNLOADS").replace(REPO, "$REPO").replace(os.path.expanduser("~"), "$HOME")
    cmds, outs, neg = [], [], []

    def run(cid, argv):
        t = now(); p = subprocess.run(argv, capture_output=True, text=True, env=env, timeout=2400); log = scrub(p.stdout + p.stderr)
        open(f"{W}/logs/{cid}.log", "w").write(log)
        cmds.append({"id": cid, "argv": [scrub(x) for x in argv], "exit_code": p.returncode, "started_utc": t, "log_sha256": hashlib.sha256(log.encode()).hexdigest(), "log_sanitised": True})
        print(f"{cid}: exit {p.returncode}", flush=True)
        return p, log

    def output(oid, path): outs.append({"id": oid, "path": os.path.relpath(path, W), "sha256": sha(path)})

    def negative(nid, stage, desc, argv, expect):
        p, log = run(nid, argv)
        neg.append({"id": nid, "stage": stage, "description": desc, "command_id": nid, "expected_failure": expect, "result": "pass" if p.returncode != 0 and expect in log else "fail"})
        if neg[-1]["result"] == "fail": print(log[-600:])

    # Minimal Swift resource dir (as scripts/ui-probes/run.py).
    RES = f"{W}/swift-res/lib/swift"; os.makedirs(RES)
    for e in os.listdir(f"{SW}/lib/swift"):
        if e not in ("CoreFoundation", "Block", "dispatch", "os", "_FoundationCShims", "_foundation_unicode"):
            os.symlink(f"{SW}/lib/swift/{e}", f"{RES}/{e}")
    open(f"{RES}/module.modulemap", "w").write(open(f"{SW}/lib/swift/shims/module.modulemap").read().replace('header "', 'header "shims/'))
    swiftc = lambda t, s, tag, ext=False: [f"{SW}/bin/swiftc", "-target", t, "-sdk", s, "-resource-dir", RES, "-Xcc", "-isystem", "-Xcc", f"{SW}/lib/swift/clang/include",
                                           "-module-cache-path", f"{W}/mc-{tag}", "-Xcc", f"-fmodules-cache-path={W}/cmc-{tag}", "-swift-version", "6", "-parse-as-library",
                                           *(["-application-extension"] if ext else [])]
    link = lambda t, s, objs, fw, exe, ext=False: [f"{LLVM}/clang", "-target", t, "-isysroot", s, f"--ld-path={ld64_lld(LLVM, t)}", "-mlinker-version=1000", *objs, f"-L{s}/usr/lib/swift",
                                                  *(["-fapplication-extension", "-Wl,-e,_NSExtensionMain"] if ext else []),
                                                  *[x for f in fw for x in ("-framework", f)], "-o", exe]
    cfg = json.load(open(f"{EX}/config/info.json"))
    inv = caps.inventory(REPO)
    srcs = lambda d: sorted(glob.glob(f"{EX}/Sources/{d}/*.swift"))
    results = {}
    only = [x for x in a.only.split(",") if x]

    for tid, (label, sdkn, triple, minos, ui, bg, has_ext) in TARGETS.items():
        if only and tid not in only:
            continue
        s = sdk(sdkn); mac = tid == "macosx"; ok = False
        shim = f"{W}/out/shim-{tid}.o"
        run(f"shim-{tid}", [f"{LLVM}/clang", "-target", triple, "-isysroot", s, "-c", f"{REPO}/examples/api-canaries/src/compiler_rt_shim.c", "-o", shim])
        obj, exe = f"{W}/out/{tid}-SysCaps.o", f"{W}/out/{tid}-SysCaps"
        c, _ = run(f"{tid}-compile", [*swiftc(triple, s, tid), "-module-name", "SysCaps", "-wmo", "-c", *srcs("SysCaps"), "-o", obj])
        if c.returncode == 0:
            output(f"{tid}-obj", obj)
            l, _ = run(f"{tid}-link", link(triple, s, [obj, shim], FWS + [ui] + (["BackgroundTasks"] if bg else []), exe))
            if l.returncode == 0:
                output(f"{tid}-exe", exe)
                plugins = []
                for ext in EXTS if has_ext else ():
                    eo, ee = f"{W}/out/{tid}-{ext}.o", f"{W}/out/{tid}-{ext}"
                    r1, _ = run(f"{tid}-{ext}-compile", [*swiftc(triple, s, tid, True), "-module-name", ext, "-wmo", "-c", *srcs(ext), "-o", eo])
                    r2 = run(f"{tid}-{ext}-link", link(triple, s, [eo, shim], EXTS[ext], ee, True))[0] if r1.returncode == 0 else r1
                    if r2.returncode == 0:
                        output(f"{tid}-{ext}", ee)
                        plugins.append(dict(kind="appex", platform=tid, name=ext, bundle_id=f"{BUNDLE_ID}.{ext.lower()}", executable=ee, min_os=minos, sdk_settings=f"{s}/SDKSettings.json",
                                            info=cfg["extensions"][ext]))
                info = dict(cfg["common"], **(cfg["background"] if bg else {}), **({"NSPrincipalClass": "NSApplication"} if mac else {}))
                spec = dict(kind="app", platform=tid, name="SysCaps", bundle_id=BUNDLE_ID, executable=exe, min_os=minos, sdk_settings=f"{s}/SDKSettings.json", info=info,
                            privacy=f"{EX}/config/PrivacyInfo.xcprivacy", plugins=plugins, independent=tid == "watchos")
                json.dump(spec, open(f"{W}/out/{tid}-spec.json", "w"), indent=1)
                run(f"{tid}-assemble", ["python3", "-I", f"{REPO}/scripts/bundle/assemble.py", f"{W}/out/{tid}-spec.json", f"{W}/out/{tid}"])
                app = f"{W}/out/{tid}/SysCaps.app"; cd = "Contents/" if mac else ""
                output(f"{tid}-plist", f"{app}/{cd}Info.plist"); output(f"{tid}-privacy", f"{app}/{cd}{'Resources/' if mac else ''}PrivacyInfo.xcprivacy")
                output(f"{tid}-bundle-exe", f"{app}/{cd}{'MacOS/' if mac else ''}SysCaps")
                ents = f"{EX}/config/{'macos' if mac else 'ios'}.entitlements"
                xargs = [x for e in (EXTS if has_ext else ()) for x in ("--ext-entitlements", f"{e}.appex={EX}/config/extension{'-macos' if mac else ''}.entitlements")]
                chk = ["python3", "-I", f"{HERE}/caps.py", app, "--entitlements", ents, *xargs, "--aasa", f"{EX}/fixtures/apple-app-site-association", "--storekit", f"{EX}/fixtures/Products.storekit"]
                v, _ = run(f"{tid}-check", chk)
                u, _ = run(f"{tid}-usage-scan", ["python3", "-I", f"{REPO}/scripts/l10n/l10n.py", "usage", f"{app}/{'Contents/' if mac else ''}Info.plist", f"{EX}/Sources"])
                ok = v.returncode == 0 and u.returncode == 0
                if tid in ("iphoneos", "macosx"):
                    mutants(tid, app, chk, ents, W, negative, mac)
        results[tid] = {"label": label, "ok": ok}
        # Unavailable API on the platform: BackgroundTasks must not compile on macOS and watchOS.
        if tid in ("macosx", "watchos"):
            negative(f"neg-unavailable-backgroundtasks-{tid}", "compile", f"{label}: BackgroundTasks is unavailable and must not compile", [*swiftc(triple, s, tid), "-module-name", "Neg", "-wmo", "-c",
                     f"{EX}/Sources/Negatives/bad_background.swift", "-o", f"{W}/out/neg-{tid}.o"], NEG_UNAVAILABLE)

    evidence(a, W, DL, SW, LLVM, cmds, outs, neg, results, inv, git, dirty, sdkn_of=TARGETS, env=env)


NEG_UNAVAILABLE = "is unavailable in"


def mutants(tid, app, chk, ents, W, negative, mac):
    """Mutated copies of a good bundle: each must be rejected by caps.py for the stated reason."""
    L = "Contents/" if mac else ""; rs = f"{app}/{L}Resources" if mac else app
    aps = "com.apple.developer.aps-environment" if mac else "aps-environment"
    def bad(mid, desc, mut, want, ent=None):
        d = f"{W}/out/mut-{mid}-{tid}"; shutil.rmtree(d, ignore_errors=True); os.makedirs(d); b = f"{d}/SysCaps.app"; shutil.copytree(app, b, symlinks=True); mut(b)
        argv = list(chk); argv[argv.index(app)] = b
        if ent is not None:
            e = plistlib.load(open(ents, "rb")); ent(e); plistlib.dump(e, open(f"{d}/x.entitlements", "wb")); argv[argv.index("--entitlements") + 1] = f"{d}/x.entitlements"
        negative(f"neg-{mid}-{tid}", "packaging", f"{tid}: {desc} must be rejected", argv, want)
    def plist(path, fn):
        d = plistlib.load(open(path, "rb")); fn(d); plistlib.dump(d, open(path, "wb"), fmt=plistlib.FMT_XML if mac else plistlib.FMT_BINARY)
    ip = f"{app}/{L}Info.plist"
    bad("missing-usage-string", "no NSLocationWhenInUseUsageDescription", lambda b: plist(f"{b}/{L}Info.plist", lambda d: d.pop("NSLocationWhenInUseUsageDescription")), "NSLocationWhenInUseUsageDescription")
    bad("entitlement-not-in-map", "entitlement com.apple.developer.bogus-capability", lambda b: None, "com.apple.developer.bogus-capability is in the capability map", lambda e: e.update({"com.apple.developer.bogus-capability": True}))
    bad("missing-aps", "push registration without the aps entitlement", lambda b: None, "push: aps entitlement", lambda e: e.pop(aps))
    bad("missing-app-group", "group literal in the executable but no app-groups entitlement", lambda b: None, "app-groups: every group literal", lambda e: e.pop("com.apple.security.application-groups"))
    bad("missing-privacy-entry", "app group used without a UserDefaults privacy declaration", lambda b: open(f"{b}/{L}Resources/PrivacyInfo.xcprivacy" if mac else f"{b}/PrivacyInfo.xcprivacy", "wb").write(
        plistlib.dumps({"NSPrivacyTracking": False, "NSPrivacyAccessedAPITypes": []})), "UserDefaults is declared")
    def move_ext(b):
        pl = f"{b}/{L}PlugIns"; fw = f"{b}/{L}Frameworks"; os.makedirs(fw, exist_ok=True); shutil.move(f"{pl}/Widget.appex", f"{fw}/Widget.appex")
    bad("extension-in-frameworks", "Widget.appex moved from PlugIns to Frameworks", move_ext, "Widget.appex sits in")
    if not mac:
        bad("missing-background-ids", "BackgroundTasks linked but no permitted identifiers", lambda b: plist(f"{b}/Info.plist", lambda d: d.pop("BGTaskSchedulerPermittedIdentifiers")), "BGTaskSchedulerPermittedIdentifiers")
    bad("extension-group-mismatch", "extension app group not in the host entitlements", lambda b: None, "app groups are a subset", lambda e: e.update({"com.apple.security.application-groups": ["group.other"]}))


def evidence(a, W, DL, SW, LLVM, cmds, outs, neg, results, inv, git, dirty, sdkn_of, env):
    ns = lambda why, st="not_run": {"status": st, "command_ids": [], "output_ids": [], "reason": why}
    allok = bool(results) and all(r["ok"] for r in results.values()) and all(n["result"] == "pass" for n in neg) and all(c["exit_code"] == 0 for c in cmds if not c["id"].startswith("neg-"))
    S = lambda pred, outp, why: ({"status": "pass", "command_ids": [c["id"] for c in cmds if pred(c["id"]) and c["exit_code"] == 0], "output_ids": [o["id"] for o in outs if outp(o["id"])]} if allok
                                 else {"status": "fail", "command_ids": [], "output_ids": [], "reason": why})
    insp = {e["sdk"].split("/")[0].split(".")[0]: e["tree_sha256"] for e in json.load(open(f"{DL}/xcode-27-cirrus/inspect.json"))}
    ver = plistlib.load(open(f"{DL}/xcode-27-cirrus/meta/version.plist", "rb")); assert ver["ProductBuildVersion"] == "27A9275", ver
    inputs = [{"id": f"{n.lower()}-sdk-27.0", "kind": "sdk", "sha256": insp[n], "produced_on": "linux-x86_64",
               "provenance": {"origin": "Xcode 27.1 (27A9275) SDK extracted from the public third-party Cirrus Labs tart image ghcr.io/cirruslabs/macos-tahoe-xcode:27.1 (docs/research/inix-006-sdk-extraction.md); sha256 is the SDK tree hash from inspect.json",
                              "retrieved_utc": "2026-10-17T00:00:00Z", "authenticated": False}} for n in sorted({t[1] for t in TARGETS.values()})]
    h = hashlib.sha256()
    for root, _, fs in sorted(os.walk(EX)):
        for f in sorted(fs): h.update(open(os.path.join(root, f), "rb").read())
    inputs.append({"id": "system-caps-sources", "kind": "source", "sha256": h.hexdigest(), "produced_on": "linux-x86_64",
                   "provenance": {"origin": "examples/system-caps (concatenated file contents in path order)", "retrieved_utc": now(), "authenticated": False}})
    tool = lambda name, argv, path: {"name": name, "version": next(iter((subprocess.run(argv, capture_output=True, text=True, env=env).stdout or "?").splitlines()), "?").strip(), "sha256": sha(path)}
    # Coverage: only assertions the inventory row asks for; cells the inventory marks unavailable are left out (not claimed either way).
    cover = []; discovered = set(); oracles = []
    if a.discovery:
        sys.path.insert(0, f"{REPO}/scripts/appintents")
        import discovery
        disc = json.load(open(a.discovery)); known = json.load(open(discovery.KNOWN))
        ok = {t for t, r in disc["platforms"].items() if not discovery.verdict(t, r, known)}
        discovered = {v[0] for t, v in TARGETS.items() if t in results} - {v[0] for t, v in TARGETS.items() if t in results and t not in ok}
        oracles = [{"id": "appintents-discovery", "role": "reference-only", "run_url": disc["run_url"], "workflow": disc["workflow"], "runner": "mac-vm-apple", "xcode": disc["xcode"],
                    "tools": [{"name": "appintentsmetadataprocessor", "version": "Xcode " + disc["xcode"]["version"]}, {"name": "simctl", "version": "Xcode " + disc["xcode"]["version"]}],
                    "outputs": [{"path": os.path.relpath(a.discovery, REPO), "sha256": sha(a.discovery)}]}]
    for csv_id in OWNED:
        want = set(inv[csv_id]["assertions_needed"].split("|"))
        for label in ("iOS", "macOS", "tvOS", "watchOS", "visionOS"):
            tids = [t for t, v in TARGETS.items() if v[0] == label and t in results]
            if not tids or inv[csv_id][label] == "unavailable":
                continue
            good = all(results[t]["ok"] for t in tids)
            for ass in sorted(want):
                r = "pass" if good else "fail"
                if ass == "runtime": r = "not_run"
                if csv_id == "appintents" and ass == "package": r = "pass" if good and label in discovered else "unverified"  # Metadata.appintents is made by an Apple tool; only the macOS VM result (INIX-252) proves discovery
                cover.append({"csv_id": csv_id, "platform": label, "assertion": ass, "result": r})
    summary = {t: r["ok"] for t, r in results.items()}
    ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-027", "created_utc": now(),
          "host": {"os": "Linux", "arch": "x86_64", "kernel": host.release(), "apple_build_execution": False},
          "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": bool(dirty)},
          "tools": [tool("clang-llvm-23.1.3", [f"{LLVM}/clang", "--version"], f"{LLVM}/clang"), tool("ld64.lld-23.1.3", [f"{LLVM}/ld64.lld", "--version"], f"{LLVM}/ld64.lld"),
                    tool("swiftc-6.4.1", [f"{SW}/bin/swiftc", "--version"], f"{SW}/bin/swiftc")],
          "inputs": inputs, "commands": cmds, "outputs": outs,
          "stages": {"source_inspection": ns("builds only; no source-only claim"),
                     "compile": S(lambda i: i.endswith("-compile") and not i.startswith("neg"), lambda i: i.endswith("-obj"), "a probe failed to compile"),
                     "link": S(lambda i: i.endswith("-link"), lambda i: i.endswith("-exe"), "a probe failed to link"),
                     "resource_processing": S(lambda i: i.endswith("-usage-scan"), lambda i: i.endswith("-privacy"), "a usage-string scan failed"),
                     "packaging": S(lambda i: i.endswith(("-assemble", "-check")), lambda i: i.endswith(("-plist", "-bundle-exe")), "a bundle or capability check failed"),
                     "signing": ns("bundles are unsigned; entitlements are checked against the capability map only, provisioning needs an Apple account (INIX-039, INIX-132)"),
                     "runtime": ns("no Apple device, simulator or account; no probe ran, so push delivery, background scheduling, link handling, intents, purchases, CloudKit and shared containers are unverified", "unverified"),
                     "distribution": ns("no distribution identity or service used", "unverified")},
          "negative_tests": neg, "coverage": cover, **({"oracles": oracles} if oracles else {}),
          "conclusion": {"result": "partial" if allok else "fail",
                         "statement": f"{sum(r['ok'] for r in results.values())} of {len(results)} platform builds compiled, linked, were bundled unsigned (with .appex extensions on iOS, iOS simulator and macOS) and passed the 022 layout checks and the capability checks: {summary}. Nothing was executed, signed or provisioned; no Apple service was contacted."}}
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    json.dump(ev, open(a.out, "w"), indent=1); open(a.out, "a").write("\n")
    import jsonschema
    jsonschema.Draft202012Validator(json.load(open(f"{REPO}/schemas/evidence-v1.schema.json"))).validate(ev)
    print("schema ok"); print(json.dumps(summary)); print("negatives:", [(n["id"], n["result"]) for n in neg]); print("ALL OK" if allok else "NOT ALL OK")
    sys.exit(0 if allok else 1)


if __name__ == "__main__":
    main()
