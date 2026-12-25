#!/usr/bin/env python3
"""5.INIX-026: cross-build the media, graphics and hardware API probes (examples/media-hw-probes) on x86-64 Linux, assemble .app bundles (signed ad hoc, 11.INIX-548)
with scripts/bundle/assemble.py (usage strings, background modes, capabilities), assert them and write an evidence-v1 record. Nothing is executed
on any Apple platform; no device, camera, GPU, radio or sensor is touched.

  systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M nice -n19 \
    python3 -I scripts/media-hw/run.py --downloads DIR --work DIR --repo REPO --out evidence.json [--schema FILE] [--allow-dirty]

Per API and platform (iOS, iOS simulator, tvOS, macOS): swiftc (Swift 6 mode) and clang with ld64.lld against the stable (Xcode 27.1 image) SDKs, read in place.
Metal compiles examples/media-hw-probes/probes/metal/Probe.metal natively on Linux with scripts/appletools/msl.py; Core ML uses scripts/appletools/coreml.py.
"""
import importlib.util, argparse, hashlib, json, os, platform as host, plistlib, shutil, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import assert_probe, builder  # noqa: E402

sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
now = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
# id -> (inventory label, SDK dir, triple, deployment)
TARGETS = {"ios": ("iOS", "iPhoneOS", "arm64-apple-ios17.0", "17.0"), "iossimulator": ("iOSSimulator", "iPhoneSimulator", "arm64-apple-ios17.0-simulator", "17.0"),
           "tvos": ("tvOS", "AppleTVOS", "arm64-apple-tvos17.0", "17.0"), "macos": ("macOS", "MacOSX", "arm64-apple-macos14.0", "14.0")}
STAGES = {"compile": "-compile", "link": "-link", "package": "-assert"}



def sign_stage(repo):
    """scripts/signing/stage.py (11.INIX-548): the shared ad hoc signing step."""
    spec = importlib.util.spec_from_file_location("sign_stage", f"{repo}/scripts/signing/stage.py")
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m.sign_app


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rcodesign", default=os.environ.get("INIX_RCODESIGN") or shutil.which("rcodesign"), required=not (os.environ.get("INIX_RCODESIGN") or shutil.which("rcodesign")), help="rcodesign for the ad hoc signing step (11.INIX-548); default $INIX_RCODESIGN, else rcodesign on PATH")
    for x in ("downloads", "work", "repo", "out"): ap.add_argument("--" + x, required=True)
    ap.add_argument("--schema"); ap.add_argument("--allow-dirty", action="store_true")
    a = ap.parse_args()
    DL, W, REPO = (os.path.abspath(x) for x in (a.downloads, a.work, a.repo))
    git = lambda *x: subprocess.run(["git", "-C", REPO, *x], capture_output=True, text=True).stdout.strip()
    if git("status", "--porcelain") and not a.allow_dirty:
        sys.exit("refusing to write evidence from a dirty tree")
    SW, LLVM = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr", f"{DL}/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"
    EX = f"{REPO}/examples/media-hw-probes"
    P = json.load(open(f"{EX}/probes.json"))
    env = {k: v for k, v in os.environ.items() if k != "LD_LIBRARY_PATH"}
    env["INIX_RCODESIGN"] = os.path.abspath(a.rcodesign)   # the codesign stand-in of scripts/swiftbuild/standins reads it (11.INIX-548)
    sdk = lambda n: f"{DL}/xcode-27-cirrus/sdks/{n}.platform/Developer/SDKs/{n}.sdk"
    shutil.rmtree(W, ignore_errors=True); os.makedirs(f"{W}/logs"); os.makedirs(f"{W}/out")
    scrub = lambda s: s.replace(W, "$WORK").replace(DL, "$DOWNLOADS").replace(REPO, "$REPO").replace(a.rcodesign, "$RCODESIGN").replace(os.path.expanduser("~"), "$HOME")
    cmds, outs, neg = [], [], []

    def run(cid, argv):
        t = now(); p = subprocess.run(argv, capture_output=True, text=True, env=env, timeout=1800); log = scrub(p.stdout + p.stderr)
        open(f"{W}/logs/{cid}.log", "w").write(log)
        cmds.append({"id": cid, "argv": [scrub(x) for x in argv], "exit_code": p.returncode, "started_utc": t, "log_sha256": hashlib.sha256(log.encode()).hexdigest(), "log_sanitised": True})
        print(f"{cid}: exit {p.returncode}", flush=True)
        return p, log

    def negative(nid, stage, desc, argv, expect):
        p, log = run(nid, argv)
        neg.append({"id": nid, "stage": stage, "description": desc, "command_id": nid, "expected_failure": expect, "result": "pass" if p.returncode != 0 and expect in log else "fail"})

    # Minimal Swift resource dir, as scripts/ui-probes/run.py.
    RES = f"{W}/swift-res/lib/swift"; os.makedirs(RES)
    for e in os.listdir(f"{SW}/lib/swift"):
        if e not in ("CoreFoundation", "Block", "dispatch", "os", "_FoundationCShims", "_foundation_unicode"): os.symlink(f"{SW}/lib/swift/{e}", f"{RES}/{e}")
    open(f"{RES}/module.modulemap", "w").write(open(f"{SW}/lib/swift/shims/module.modulemap").read().replace('header "', 'header "shims/'))
    swiftc = lambda t, s, tag: [f"{SW}/bin/swiftc", "-target", t, "-sdk", s, "-resource-dir", RES, "-Xcc", "-isystem", "-Xcc", f"{SW}/lib/swift/clang/include",
                                "-module-cache-path", f"{W}/mc-{tag}", "-Xcc", f"-fmodules-cache-path={W}/cmc-{tag}", "-swift-version", "6", "-parse-as-library"]
    link = lambda t, s, obj, fws, exe: [f"{LLVM}/clang", "-target", t, "-isysroot", s, f"--ld-path={LLVM}/ld64.lld", "-mlinker-version=1000", obj, f"-L{s}/usr/lib/swift",
                                       *[x for f in fws for x in ("-framework", f)], "-o", exe]
    # Shared resources: Core ML compiled from the 4.INIX-021 fixture; the metallibs come from the line below.
    run("res-coreml", ["python3", "-I", f"{REPO}/scripts/appletools/coreml.py", f"{REPO}/examples/appletools-fixtures/Tiny.mlmodel", f"{W}/res"])
    # Metal: the probe's own Probe.metal, built natively on Linux (scripts/appletools/msl.py).
    for mid, (plat, mver) in {"ios": ("iphoneos27", "17.0"), "iossimulator": ("iphonesimulator27", "17.0"), "macos": ("macosx27", "14.0")}.items():
        run(f"res-metal-{mid}", ["python3", "-I", f"{REPO}/scripts/appletools/msl.py", "compile", f"{EX}/probes/metal/Probe.metal", f"{W}/res/{mid}.metallib", plat, "--os-version", mver])
    run("res-selftest-assert", ["python3", "-I", f"{HERE}/selftest.py"])
    shared = lambda plat: {"default.metallib": f"{W}/res/{plat}.metallib", "Tiny.mlmodelc": f"{W}/res/Tiny.mlmodelc"}

    results = {}  # build id -> bool
    for tid, (label, sdkn, triple, dep) in TARGETS.items():
        s = sdk(sdkn)
        for api in P["apis"]:
            if tid not in api["platforms"]: continue
            bid = f"{api['id']}-{tid}"; obj, exe = f"{W}/out/{bid}.o", f"{W}/out/{bid}"
            c, _ = run(f"{bid}-compile", [*swiftc(triple, s, tid), "-module-name", "Probe", "-wmo", "-c", f"{EX}/probes/{api['id']}/main.swift", "-o", obj])
            ok = False
            if c.returncode == 0:
                outs.append({"id": f"{bid}-obj", "path": os.path.relpath(obj, W), "sha256": sha(obj)})
                l, _ = run(f"{bid}-link", link(triple, s, obj, ["Foundation", api["framework"]], exe))
                if l.returncode == 0:
                    outs.append({"id": bid, "path": os.path.relpath(exe, W), "sha256": sha(exe)})
                    od = f"{W}/out/{bid}-bundle"; os.makedirs(od)
                    app = builder.build(api, tid, exe, od, shared(tid))
                    ent = f"{W}/out/{bid}.entitlements"
                    if tid == "macos" and api["entitlements"]: plistlib.dump(api["entitlements"], open(ent, "wb")); outs.append({"id": f"{bid}-entitlements", "path": os.path.relpath(ent, W), "sha256": sha(ent)})
                    v, _ = run(f"{bid}-assert", ["python3", "-I", f"{HERE}/assert_probe.py", app, api["id"], tid, "--entitlements", ent])
                    ok = v.returncode == 0
                    # 11.INIX-548: ad hoc signing on Linux (with the entitlements where the API has them), checked with scripts/signing/adhoc.py
                    sapp = f"{W}/out/{bid}-signed/{os.path.basename(app)}"
                    ok = ok and sign_stage(REPO)(run, REPO, a.rcodesign, bid, app, sapp, entitlements=ent if os.path.exists(ent) else None)
                    if ok:
                        sinfo = os.path.join(sapp, "Contents/Info.plist" if tid == "macos" else "Info.plist")
                        outs.append({"id": f"{bid}-signed-plist", "path": os.path.relpath(sinfo, W), "sha256": sha(sinfo)})
                    info = os.path.join(app, "Contents/Info.plist" if tid == "macos" else "Info.plist")
                    outs.append({"id": f"{bid}-plist", "path": os.path.relpath(info, W), "sha256": sha(info)})
                    results[bid] = ok
                    if ok and api["usage"] and tid == "ios":  # missing usage string, one negative per required key
                        for k in api["usage"]:
                            bad = f"{W}/out/neg-nousage-{api['id']}-{k}.plist"
                            d = plistlib.load(open(info, "rb")); d.pop(k); plistlib.dump(d, open(bad, "wb"))
                            negative(f"neg-missing-usage-{api['id']}-{k}", "packaging", f"{api['framework']} used but {k} absent from Info.plist must be rejected",
                                     ["python3", "-I", f"{REPO}/scripts/l10n/l10n.py", "usage", bad, f"{EX}/probes/{api['id']}"], "is used but Info.plist has none of")
            results.setdefault(bid, ok)
    # Negatives: API not available on the platform must not compile.
    for n in P["negatives"]:
        label, sdkn, triple, dep = TARGETS[n["platform"]]
        negative(n["id"], "compile", f"{label}: {n['source']} must not compile ({n['expect']})", [*swiftc(triple, sdk(sdkn), n["platform"]), "-module-name", "Neg", "-wmo", "-c", f"{EX}/{n['source']}", "-o", f"{W}/out/{n['id']}.o"], n["expect"])
    # Bundle mutants on the assembled bundles: each must be rejected by assert_probe.
    for mid, bid, api_id, tid, mutate, want in (
            ("missing-background-mode", "corelocation-ios", "corelocation", "ios", lambda app: _edit(app, lambda d: d.pop("UIBackgroundModes")), "FAIL UIBackgroundModes"),
            ("missing-capability", "corebluetooth-ios", "corebluetooth", "ios", lambda app: _edit(app, lambda d: d.update(UIRequiredDeviceCapabilities=["arm64"])), "FAIL UIRequiredDeviceCapabilities"),
            ("missing-metallib", "metal-ios", "metal", "ios", lambda app: os.remove(f"{app}/default.metallib"), "FAIL default.metallib"),
            ("missing-mlmodelc", "coreml-macos", "coreml", "macos", lambda app: shutil.rmtree(f"{app}/Contents/Resources/Tiny.mlmodelc"), "FAIL Tiny.mlmodelc"),
            ("missing-entitlement", "corebluetooth-macos", "corebluetooth", "macos", None, "FAIL entitlement com.apple.security.device.bluetooth")):
        if not results.get(bid): continue
        bad = f"{W}/out/mut-{mid}"; shutil.copytree(f"{W}/out/{bid}-bundle/{next(x for x in P['apis'] if x['id'] == api_id)['name']}.app", bad + ".app", symlinks=True)
        ent = f"{W}/out/{bid}.entitlements"
        if mutate is None:
            ent = bad + ".entitlements"; plistlib.dump({"com.apple.security.app-sandbox": True}, open(ent, "wb"))
        else:
            _edit.path = f"{bad}.app/Info.plist"; mutate(bad + ".app")
        negative(f"neg-{mid}", "packaging", f"{bid}: {mid.replace('-', ' ')} must be rejected", ["python3", "-I", f"{HERE}/assert_probe.py", bad + ".app", api_id, tid, "--entitlements", ent], want)

    allok = bool(results) and all(results.values()) and all(n["result"] == "pass" for n in neg) and all(c["exit_code"] == 0 for c in cmds if c["id"].startswith("res-"))
    ids = lambda suffix, oend: {"status": "pass" if allok else "fail", "command_ids": [c["id"] for c in cmds if c["id"].endswith(suffix) and c["exit_code"] == 0] if allok else [],
                                "output_ids": [o["id"] for o in outs if o["id"].endswith(oend)] if allok else [], **({} if allok else {"reason": f"a {suffix[1:]} step failed"})}
    ns = lambda why, st="not_run": {"status": st, "command_ids": [], "output_ids": [], "reason": why}
    insp = {e["sdk"].split("/")[0].split(".")[0]: e["tree_sha256"] for e in json.load(open(f"{DL}/xcode-27-cirrus/inspect.json"))}
    ver = plistlib.load(open(f"{DL}/xcode-27-cirrus/meta/version.plist", "rb")); assert ver["ProductBuildVersion"] == "27A9275", ver
    inputs = [{"id": f"{t[1].lower()}-sdk-27.0", "kind": "sdk", "sha256": insp[t[1]], "produced_on": "linux-x86_64",
               "provenance": {"origin": "Xcode 27.1 (27A9275) SDK extracted from the public third-party Cirrus Labs tart image ghcr.io/cirruslabs/macos-tahoe-xcode:27.1 (docs/research/inix-006-sdk-extraction.md); sha256 is the SDK tree hash from inspect.json",
                              "retrieved_utc": "2026-10-17T00:00:00Z", "authenticated": False}} for t in TARGETS.values()]
    h = hashlib.sha256()
    for root, _, fs in sorted(os.walk(EX)):
        for f in sorted(fs): h.update(open(os.path.join(root, f), "rb").read())
    inputs.append({"id": "media-hw-probes-sources", "kind": "source", "sha256": h.hexdigest(), "produced_on": "linux-x86_64",
                   "provenance": {"origin": "examples/media-hw-probes (concatenated file contents in path order)", "retrieved_utc": now(), "authenticated": False}})
    for n, p in (("metal-shader-source", "examples/media-hw-probes/probes/metal/Probe.metal"), ("coreml-model-fixture", "examples/appletools-fixtures/Tiny.mlmodel")):
        inputs.append({"id": n, "kind": "fixture", "sha256": sha(f"{REPO}/{p}"), "produced_on": "linux-x86_64",
                       "provenance": {"origin": f"{p} (compiled by Apple's metal.exe through scripts/metal-wine for Probe.metal, by the Linux prototypes in scripts/appletools for the 4.INIX-021 fixture)", "retrieved_utc": now(), "authenticated": False}})
    tool = lambda name, argv, path: {"name": name, "version": next(iter((subprocess.run(argv, capture_output=True, text=True, env=env).stdout or "?").splitlines()), "?").strip(), "sha256": sha(path)}
    cell = {}  # the evidence schema has no iOSSimulator platform: fold it into iOS, and a cell passes only if every build behind it passes
    for api in P["apis"]:
        for tid in api["platforms"]:
            for ass in ("compile", "link", "package"):
                k = (api["csv_id"], "iOS" if tid == "iossimulator" else TARGETS[tid][0], ass)
                cell[k] = cell.get(k, True) and bool(results.get(f"{api['id']}-{tid}"))
    cover = [{"csv_id": k[0], "platform": k[1], "assertion": k[2], "result": "pass" if v else "fail"} for k, v in sorted(cell.items())]
    summary = dict(sorted(results.items()))
    ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-026", "created_utc": now(),
          "host": {"os": "Linux", "arch": "x86_64", "kernel": host.release(), "apple_build_execution": False},
          "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain"))},
          "tools": [tool("clang-llvm-23.1.3", [f"{LLVM}/clang", "--version"], f"{LLVM}/clang"), tool("ld64.lld-23.1.3", [f"{LLVM}/ld64.lld", "--version"], f"{LLVM}/ld64.lld"),
                    tool("swiftc-6.4.1", [f"{SW}/bin/swiftc", "--version"], f"{SW}/bin/swiftc")],
          "inputs": inputs, "commands": cmds, "outputs": outs,
          "stages": {"source_inspection": ns("builds only; no source-only claim"), "compile": ids("-compile", "-obj"), "link": ids("-link", "\0"),
                     "resource_processing": {"status": "pass" if allok else "fail", "command_ids": [c["id"] for c in cmds if c["id"].startswith("res-") and c["exit_code"] == 0], "output_ids": [o["id"] for o in outs if o["id"].endswith("-plist")] if allok else [], **({} if allok else {"reason": "a resource step failed"})},
                     "packaging": ids("-assert", "-plist"), "signing": {"status": "pass" if allok else "fail", "command_ids": [c["id"] for c in cmds if ("-sign-" in c["id"] or "-adhoc-" in c["id"]) and c["exit_code"] == 0] if allok else [], "output_ids": [o["id"] for o in outs if o["id"].endswith("-signed-plist")] if allok else [], **({} if allok else {"reason": "an ad hoc signing step or its check failed"})},
                     "runtime": ns("no Apple device, simulator, GPU, camera, microphone, radio or motion sensor: no probe was executed, so no capture, playback, drawing, shader, model, location, Bluetooth or motion behaviour is verified", "unverified"),
                     "distribution": ns("no distribution identity or service used", "unverified")},
          "negative_tests": neg, "coverage": cover,
          "conclusion": {"result": "partial" if allok else "fail",
                         "statement": f"{sum(results.values())} of {len(results)} API probe builds (nine APIs on iOS, iOS simulator, tvOS and macOS where the API exists) compiled, linked, were bundled, signed ad hoc on Linux (with their entitlements where the API has them; checked with scripts/signing/adhoc.py) and passed the Mach-O, Info.plist, usage-string, background-mode, capability, entitlement and resource assertions. Nothing was executed."}}
    # Linked executables are the outputs whose id is a build id.
    ev["stages"]["link"]["output_ids"] = [o["id"] for o in outs if o["id"] in results] if allok else []
    json.dump(ev, open(a.out, "w"), indent=1); open(a.out, "a").write("\n")
    if a.schema:
        import jsonschema
        jsonschema.Draft202012Validator(json.load(open(a.schema))).validate(ev); print("schema ok")
    print(json.dumps(summary)); print("negatives:", [(n["id"], n["result"]) for n in neg]); print("ALL OK" if allok else "NOT ALL OK")
    sys.exit(0 if allok else 1)


def _edit(app, fn):
    p = _edit.path; d = plistlib.load(open(p, "rb")); fn(d); plistlib.dump(d, open(p, "wb"))


if __name__ == "__main__":
    main()
