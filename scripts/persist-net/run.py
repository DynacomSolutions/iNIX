#!/usr/bin/env python3
"""5.INIX-024: cross-build the persistence, networking and security probes (examples/persist-net/probes) on x86-64 Linux, assemble unsigned
bundles with scripts/bundle/assemble.py, check them (scripts/persist-net/check.py) and write an evidence-v1 record. Nothing is executed on Apple.

  systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M nice -n19 \
    python3 -I scripts/persist-net/run.py --downloads DIR --work DIR --repo REPO --plugin AppleMacrosPlugin --rcodesign FILE --out evidence.json [--schema FILE] [--only ios,macos]

Per target (iOS, iOS simulator, tvOS, macOS) and API: one small executable (Main.swift plus one probe file), linked with the frameworks that API needs,
assembled into a Probe.app with the Info.plist keys, privacy manifest, entitlements file and (Core Data) compiled model the sources require.
Direct swiftc and clang with explicit -sdk, as scripts/ui-probes/run.py. The evidence record must come from a clean committed tree.
"""
import importlib.util, argparse, glob, hashlib, json, os, platform, plistlib, shutil, subprocess, sys, time

sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
now = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import common  # noqa: E402
sys.path.insert(0, os.path.join(HERE, "..", "signing"))
import siments  # noqa: E402

# id -> (inventory label, SDK dir, triple, objdump platform, deployment, assembler platform, canonical SDK prefix)
TARGETS = {
    "ios": ("iOS", "iPhoneOS", "arm64-apple-ios17.0", "ios", "17.0", "iphoneos", "iphoneos"),
    "iossimulator": ("iOSSimulator", "iPhoneSimulator", "arm64-apple-ios17.0-simulator", "iossimulator", "17.0", "iphonesimulator", "iphonesimulator"),
    "tvos": ("tvOS", "AppleTVOS", "arm64-apple-tvos17.0", "tvos", "17.0", "appletvos", "appletvos"),
    "macos": ("macOS", "MacOSX", "arm64-apple-macos14.0", "macos", "14.0", "macosx", "macosx"),
}
# api -> (inventory row, frameworks, extra linker args)
APIS = {"urlsession": ("urlsession", ["Foundation", "Security"], []), "network": ("network", ["Foundation", "Network"], []),
        "filemanager": ("filemanager", ["Foundation"], []), "sqlite": ("sqlite3", ["Foundation"], ["-lsqlite3"]),
        "coredata": ("coredata", ["Foundation", "CoreData"], []), "swiftdata": ("swiftdata", ["Foundation", "SwiftData", "CoreData"], []),
        "keychain": ("keychain", ["Foundation", "Security"], []), "cryptokit": ("cryptokit", ["Foundation", "CryptoKit"], [])}
NEG = {"ios": ("bad_seckeychain_unavailable.swift", "unavailable in iOS"), "iossimulator": ("bad_seckeychain_unavailable.swift", "unavailable in iOS"),
       "tvos": ("bad_seckeychain_unavailable.swift", "unavailable in tvOS"), "macos": ("bad_uikit_macos.swift", "no such module 'UIKit'")}



def sign_stage(repo):
    """scripts/signing/stage.py (11.INIX-548): the shared ad hoc signing step."""
    spec = importlib.util.spec_from_file_location("sign_stage", f"{repo}/scripts/signing/stage.py")
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m.sign_app


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rcodesign", default=os.environ.get("INIX_RCODESIGN") or shutil.which("rcodesign"), required=not (os.environ.get("INIX_RCODESIGN") or shutil.which("rcodesign")), help="rcodesign for the ad hoc signing step (11.INIX-548); default $INIX_RCODESIGN, else rcodesign on PATH")
    for n in ("downloads", "work", "repo", "plugin", "out"):
        ap.add_argument("--" + n, required=True)
    ap.add_argument("--schema")
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    DL, W, REPO = (os.path.abspath(x) for x in (a.downloads, a.work, a.repo))
    SW = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr"
    LLVM = f"{DL}/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"
    EX = f"{REPO}/examples/persist-net"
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
        outs.append({"id": oid, "path": os.path.relpath(path, W), "sha256": sha(path) if os.path.isfile(path) else hashlib.sha256(b"".join(open(f, "rb").read() for f in sorted(glob.glob(path + "/**", recursive=True)) if os.path.isfile(f))).hexdigest()})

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
    swiftc = lambda t, s, tag, plug=False: [f"{SW}/bin/swiftc", "-target", t, "-sdk", s, "-resource-dir", RES, "-Xcc", "-isystem", "-Xcc", f"{SW}/lib/swift/clang/include",
                                            "-module-cache-path", f"{W}/mc-{tag}", "-Xcc", f"-fmodules-cache-path={W}/cmc-{tag}", "-swift-version", "6", "-parse-as-library",
                                            *(["-load-plugin-executable", f"{a.plugin}#SwiftDataMacros,FoundationMacros"] if plug else [])]
    link = lambda t, s, objs, fw, extra, exe: [f"{LLVM}/clang", "-target", t, "-isysroot", s, f"--ld-path={LLVM}/ld64.lld", "-mlinker-version=1000", *objs, f"-L{s}/usr/lib/swift",
                                               *[x for f in fw for x in ("-framework", f)], *extra, "-o", exe]

    # Core Data model compiled with the 4.INIX-021 prototype (two versions) plus the inferred mapping model between them.
    model = f"{REPO}/examples/appletools-fixtures/Fixture.xcdatamodeld"
    run("res-momd", ["python3", "-I", f"{REPO}/scripts/appletools/coredata.py", "compile", model, f"{W}/res/Fixture.momd"])
    run("res-cdm", ["python3", "-I", f"{REPO}/scripts/appletools/coredata.py", "infer", f"{model}/Fixture.xcdatamodel/contents", f"{model}/Fixture 2.xcdatamodel/contents", f"{W}/res/Fixture-1to2.cdm"])
    ents_plist = lambda plat, path, api=None: plistlib.dump(common.entitlements(plat, api), open(path, "wb"))  # 11.INIX-602: per probe

    results = {}
    only = [x for x in a.only.split(",") if x]
    for tid, (label, sdkn, triple, plat, dep, aplat, canon) in TARGETS.items():
        if only and tid not in only:
            continue
        s = sdk(sdkn); SDKV = json.load(open(f"{s}/SDKSettings.json"))["Version"]  # 5.INIX-518: per platform (stable pin: iOS 27.1, the rest 27.0)
        shim = f"{W}/out/shim-{tid}.o"  # the Linux toolchain has no Darwin compiler-rt: availability checks need __isPlatformVersionAtLeast (3.INIX-028)
        run(f"shim-{tid}-compile", [f"{LLVM}/clang", "-target", triple, "-isysroot", s, "-c", f"{REPO}/examples/api-canaries/src/compiler_rt_shim.c", "-o", shim])
        for api, (row, fw, extra) in APIS.items():
            bid = f"{api}-{tid}"
            srcs = [f"{EX}/probes/{api}.swift", f"{EX}/probes/Main.swift"]
            obj, exe = f"{W}/out/{bid}.o", f"{W}/out/{bid}"
            ok = False
            c, _ = run(f"{bid}-compile", [*swiftc(triple, s, tid, api == "swiftdata"), "-module-name", "Probe", "-wmo", "-c", *srcs, "-o", obj])
            if c.returncode == 0:
                output(f"{bid}-obj", obj)
                simx = []
                if plat == "iossimulator":   # 11.INIX-602: Xcode links a simulator target's entitlements into the executable and signs it without them (scripts/signing/siments.py)
                    ents_plist(plat, f"{W}/out/{bid}.entitlements", api); simx = siments.link_flags(*siments.write(siments.expand(plistlib.load(open(f"{W}/out/{bid}.entitlements", "rb")), os.environ.get("INIX_SIGN_TEAM")), f"{W}/out", f"{bid}-Probe.app"))
                l, _ = run(f"{bid}-link", link(triple, s, [obj, shim], fw, extra + simx, exe))
                if l.returncode == 0:
                    output(bid, exe)
                    bdir = f"{W}/out/bundles/{bid}"
                    os.makedirs(bdir)
                    spec = {"kind": "app", "platform": aplat, "name": "Probe", "bundle_id": "uk.co.dynacom.inix.persistnet", "executable": exe, "min_os": dep,
                            "sdk": {"canonical": f"{canon}{SDKV}", "version": SDKV}, "info": common.info_extra(), "privacy": f"{EX}/resources/PrivacyInfo.xcprivacy",
                            "resources": [f"{W}/res/Fixture.momd", f"{W}/res/Fixture-1to2.cdm"] if api == "coredata" else []}
                    json.dump(spec, open(f"{bdir}/spec.json", "w"))
                    ents_plist(plat, f"{bdir}/Probe.entitlements", api)
                    asm, _ = run(f"{bid}-assemble", ["python3", "-I", f"{REPO}/scripts/bundle/assemble.py", f"{bdir}/spec.json", bdir])
                    if asm.returncode == 0:
                        output(f"{bid}-app", f"{bdir}/Probe.app")
                        flags = [x for f in fw for x in ("--framework", f)] + (["--resource", "Fixture.momd", "--resource", "Fixture-1to2.cdm"] if api == "coredata" else [])
                        v, _ = run(f"{bid}-assert", ["python3", "-I", f"{HERE}/check.py", f"{bdir}/Probe.app", "--sources", *srcs, "--entitlements", f"{bdir}/Probe.entitlements",
                                                     "--objdump", f"{LLVM}/llvm-objdump", "--platform", plat, "--minos", dep, "--sdk", SDKV, *flags])
                        ok = v.returncode == 0
                        # 11.INIX-548: ad hoc signing on Linux with the probe's entitlements, checked with scripts/signing/adhoc.py
                        ok = ok and sign_stage(REPO)(run, REPO, a.rcodesign, bid, f"{bdir}/Probe.app", f"{bdir}/signed/Probe.app", entitlements=f"{bdir}/Probe.entitlements")
                        if ok: output(f"{bid}-signed-exe", f"{bdir}/signed/Probe.app/Contents/MacOS/Probe" if plat == "macos" else f"{bdir}/signed/Probe.app/Probe")
            results[bid] = {"platform": label, "api": api, "row": row, "ok": ok}

        # Negative: an API the platform does not have must not compile.
        nsrc, nwant = NEG[tid]
        negative(f"neg-unavailable-{tid}", "compile", f"{label}: {nsrc} must not compile ({nwant})",
                 [*swiftc(triple, s, tid), "-module-name", "Neg", "-wmo", "-c", f"{EX}/probes/neg/{nsrc}", "-o", f"{W}/out/neg-{tid}.o"], nwant)
        # Negative: a mutated bundle must be rejected by check.py.
        base_flags = lambda api: [x for f in APIS[api][1] for x in ("--framework", f)]
        chk = lambda api, app, ents: ["python3", "-I", f"{HERE}/check.py", app, "--sources", f"{EX}/probes/{api}.swift", f"{EX}/probes/Main.swift", "--entitlements", ents,
                                      "--objdump", f"{LLVM}/llvm-objdump", "--platform", plat, "--minos", dep, "--sdk", SDKV, *base_flags(api)]
        rt = (lambda app: f"{app}/Contents") if plat == "macos" else (lambda app: app)
        rs = (lambda app: f"{app}/Contents/Resources") if plat == "macos" else (lambda app: app)

        def mutated(api, mid, fn):
            """Copy the good bundle of `api`, apply fn(app, entitlements_path), return (app, entitlements) or None when the good build failed."""
            if not results.get(f"{api}-{tid}", {}).get("ok"):
                return None
            src = f"{W}/out/bundles/{api}-{tid}"
            dst = f"{W}/out/mut/{mid}-{tid}"
            shutil.copytree(src, dst)
            fn(f"{dst}/Probe.app", f"{dst}/Probe.entitlements")
            return f"{dst}/Probe.app", f"{dst}/Probe.entitlements"

        def edit_plist(path, fn):
            d = plistlib.load(open(path, "rb")); fn(d); plistlib.dump(d, open(path, "wb"))

        def drop_ent(key): return lambda app, ents: edit_plist(ents, lambda d: d.pop(key))
        def drop_info(key): return lambda app, ents: edit_plist(f"{rt(app)}/Info.plist", lambda d: d.pop(key))
        def drop_privacy(cat): return lambda app, ents: edit_plist(f"{rs(app)}/PrivacyInfo.xcprivacy", lambda d: d.update(NSPrivacyAccessedAPITypes=[x for x in d["NSPrivacyAccessedAPITypes"] if not x["NSPrivacyAccessedAPIType"].endswith(cat)]))

        cases = [("missing-usage-string", "network", drop_info("NSLocalNetworkUsageDescription"), "Info.plist lacks a non-empty NSLocalNetworkUsageDescription", "packaging"),
                 ("missing-ats", "urlsession", drop_info("NSAppTransportSecurity"), "Info.plist lacks NSAppTransportSecurity", "packaging"),
                 ("missing-entitlement", "keychain", drop_ent("keychain-access-groups"), "entitlements lack keychain-access-groups", "signing"),
                 ("missing-app-group", "filemanager", drop_ent("com.apple.security.application-groups"), "entitlements lack com.apple.security.application-groups", "signing"),
                 ("missing-privacy-reason", "filemanager", drop_privacy("UserDefaults"), "PrivacyInfo.xcprivacy lacks NSPrivacyAccessedAPICategoryUserDefaults", "resource_processing")]
        if plat == "macos":
            cases.append(("missing-sandbox-network", "urlsession", drop_ent("com.apple.security.network.client"), "entitlements lack com.apple.security.network.client", "signing"))
        for mid, api, fn, want, stage in cases:
            m = mutated(api, mid, fn)
            if m:
                negative(f"neg-{mid}-{tid}", stage, f"{label}: {api} bundle with {mid.replace('-', ' ')} must be rejected", chk(api, *m), want)
        m = mutated("coredata", "missing-model", lambda app, ents: shutil.rmtree(f"{rs(app)}/Fixture.momd"))
        if m:
            negative(f"neg-missing-model-{tid}", "resource_processing", f"{label}: Core Data bundle without the compiled model must be rejected",
                     [*chk("coredata", *m), "--resource", "Fixture.momd"], "FAIL resource Fixture.momd present")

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
    inputs.append({"id": "persist-net-sources", "kind": "source", "sha256": h.hexdigest(), "produced_on": "linux-x86_64",
                   "provenance": {"origin": "examples/persist-net (concatenated file contents in path order)", "retrieved_utc": now(), "authenticated": False}})
    inputs.append({"id": "apple-macros-plugin", "kind": "toolchain", "sha256": sha(a.plugin), "produced_on": "linux-x86_64",
                   "provenance": {"origin": "AppleMacrosPlugin built from scripts/apple-macros (3.INIX-085); serves SwiftDataMacros and FoundationMacros", "retrieved_utc": now(), "authenticated": False}})
    git = lambda *x: subprocess.run(["git", "-C", REPO, *x], capture_output=True, text=True).stdout.strip()
    tool = lambda name, argv, path: {"name": name, "version": next(iter((subprocess.run(argv, capture_output=True, text=True, env=env).stdout or "?").splitlines()), "?").strip(), "sha256": sha(path)}
    cover = {}
    for bid, r in results.items():
        plat = "iOS" if r["platform"] == "iOSSimulator" else r["platform"]
        for ass in ("compile", "link", "package"):
            k = (r["row"], plat, ass)
            cover[k] = "fail" if cover.get(k) == "fail" or not r["ok"] else "pass"
    cover = [{"csv_id": k[0], "platform": k[1], "assertion": k[2], "result": v} for k, v in sorted(cover.items())]
    summary = {b: r["ok"] for b, r in sorted(results.items())}
    ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-024", "created_utc": now(),
          "host": {"os": "Linux", "arch": "x86_64", "kernel": platform.release(), "apple_build_execution": False},
          "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain"))},
          "tools": [tool("clang-llvm-23.1.3", [f"{LLVM}/clang", "--version"], f"{LLVM}/clang"), tool("ld64.lld-23.1.3", [f"{LLVM}/ld64.lld", "--version"], f"{LLVM}/ld64.lld"),
                    tool("llvm-objdump-23.1.3", [f"{LLVM}/llvm-objdump", "--version"], f"{LLVM}/llvm-objdump"), tool("swiftc-6.4.1", [f"{SW}/bin/swiftc", "--version"], f"{SW}/bin/swiftc")],
          "inputs": inputs, "commands": cmds, "outputs": outs,
          "stages": {"source_inspection": ns("builds only; no source-only claim"),
                     "compile": S(lambda i: i.endswith("-compile") and not i.startswith(("neg", "shim")), lambda i: i.endswith("-obj"), "a probe failed to compile"),
                     "link": S(lambda i: i.endswith("-link"), lambda i: i.count("-") == 1, "a probe failed to link"),
                     "resource_processing": S(lambda i: i.startswith("res-") or i.endswith("-assemble"), lambda i: i.endswith("-app"), "a resource or assembly step failed"),
                     "packaging": S(lambda i: i.endswith("-assert"), lambda i: i.endswith("-app"), "a bundle check failed"),
                     "signing": S(lambda i: "-sign-" in i or "-adhoc-" in i, lambda i: i.endswith("-signed-exe"), "an ad hoc signing step or its check failed"),
                     "runtime": ns("no Apple device, simulator or hardware host; no probe was executed, so no request, store, migration, keychain or crypto behaviour is verified", "unverified"),
                     "distribution": ns("no distribution identity or service used", "unverified")},
          "negative_tests": neg, "coverage": cover,
          "conclusion": {"result": "partial" if allok else "fail",
                         "statement": f"{sum(r['ok'] for r in results.values())} of {len(results)} probe builds (eight APIs on iOS, iOS simulator, tvOS, macOS) compiled, linked, were assembled, signed ad hoc on Linux with their entitlements (checked with scripts/signing/adhoc.py) and passed the Mach-O, Info.plist, privacy-manifest, entitlement and resource checks. Nothing was executed."}}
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
