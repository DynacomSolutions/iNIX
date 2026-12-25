#!/usr/bin/env python3
"""5.INIX-028, 5.INIX-518: build the current-release API canaries for five platforms against the stable SDKs (Xcode 27.1; macOS 27.0, see xcode_images.STABLE; must pass)
and the Xcode 26.0 SDKs (must fail), then run the latest-SDK acceptance gate on every Mach-O.

  systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M \
    python3 -I scripts/api-canaries/run.py --data DATA --work WORK --repo REPO --out docs/research/evidence/inix-028-evidence.json --schema schemas/evidence-v1.schema.json

Direct swiftc and clang with explicit -sdk/-isysroot; reuses the minimal Swift resource directory of scripts/macos-cross/run.py.
Nothing is executed on Apple hardware, and SDKs are read in place and never written.
"""
import argparse, hashlib, json, os, platform, re, subprocess, sys, time

sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
now = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "sdk"))
import xcode_images  # noqa: E402
PLATS = {  # id -> (SDK name, triple os, deployment target, inventory platform label)
    "macos": ("MacOSX", "macos", "14.0", "macOS"), "ios": ("iPhoneOS", "ios", "17.0", "iOS"), "tvos": ("AppleTVOS", "tvos", "17.0", "tvOS"),
    "watchos": ("WatchOS", "watchos", "10.0", "watchOS"), "xros": ("XROS", "xros", "1.0", "visionOS"),
}
FW = {"macos": "AppKit", "ios": "UIKit", "tvos": "UIKit", "watchos": "UIKit", "xros": "UIKit"}
OLD_ERR = {"swift": r"error: .*(cannot find|has no member|not found in module|only available in)", "objc": r"error: .*(unknown receiver|no visible @interface|undeclared|not found)"}


def main():
    ap = argparse.ArgumentParser()
    for n in ("data", "work", "repo", "out"): ap.add_argument("--" + n, required=True)
    ap.add_argument("--schema"); a = ap.parse_args()
    D, W, REPO = os.path.abspath(a.data), os.path.abspath(a.work), os.path.abspath(a.repo); DL = f"{D}/downloads"
    man = json.load(open(f"{REPO}/examples/api-canaries/canaries.json")); src = f"{REPO}/examples/api-canaries/src"
    LLVM = f"{DL}/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"; SW = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr"
    env = dict(os.environ, LD_LIBRARY_PATH=f"{DL}/swift-6.4.1/usr/lib/x86_64-linux-gnu")
    xcode_images.tree_check(f"{DL}/xcode-27-cirrus")  # 5.INIX-518: the tree is exactly the stable pin, never a stale 27.0 one
    sdk27 = lambda p: f"{DL}/xcode-27-cirrus/sdks/{PLATS[p][0]}.platform/Developer/SDKs/{PLATS[p][0]}.sdk"
    SV = xcode_images.STABLE["sdk"]
    sdk26 = lambda p: f"{xcode_images.tree('xcode-disk-26', DL)}/Xcode.app/Contents/Developer/Platforms/{PLATS[p][0]}.platform/Developer/SDKs/{PLATS[p][0]}26.0.sdk"
    os.makedirs(f"{W}/logs", exist_ok=True); os.makedirs(f"{W}/out", exist_ok=True); os.makedirs(f"{W}/results", exist_ok=True)
    scrub = lambda s: s.replace(D, "$DATA").replace(W, "$WORK").replace(REPO, "$REPO").replace(os.path.expanduser("~"), "$HOME")
    cmds, outs, neg, cover, status = [], [], [], [], {}
    def run(cid, argv):
        t = now(); p = subprocess.run(argv, capture_output=True, text=True, env=env, timeout=1200)
        log = scrub(p.stdout + p.stderr); open(f"{W}/logs/{cid}.log", "w").write(log)
        cmds.append({"id": cid, "argv": [scrub(x) for x in argv], "exit_code": p.returncode, "started_utc": t, "log_sha256": hashlib.sha256(log.encode()).hexdigest(), "log_sanitised": True})
        print(f"{cid}: exit {p.returncode}", flush=True); return p, log
    def output(oid, path): outs.append({"id": oid, "path": os.path.relpath(path, W), "sha256": sha(path)})
    # Minimal Swift resource dir (INIX-008): Linux lib/swift minus modules that shadow the SDK headers, plus the SwiftShims modulemap.
    RES = f"{W}/swift-res/lib/swift"; os.makedirs(RES, exist_ok=True)
    for e in os.listdir(f"{SW}/lib/swift"):
        if e not in ("CoreFoundation", "Block", "dispatch", "os", "_FoundationCShims", "_foundation_unicode") and not os.path.lexists(f"{RES}/{e}"): os.symlink(f"{SW}/lib/swift/{e}", f"{RES}/{e}")
    open(f"{RES}/module.modulemap", "w").write(open(f"{SW}/lib/swift/shims/module.modulemap").read().replace('header "', 'header "shims/'))
    triple = lambda p, v=None: f"arm64-apple-{PLATS[p][1]}{v or PLATS[p][2]}"
    swiftc = lambda p, sdk, tag, v=None: [f"{SW}/bin/swiftc", "-target", triple(p, v), "-sdk", sdk, "-resource-dir", RES, "-Xcc", "-isystem", "-Xcc", f"{SW}/lib/swift/clang/include",
                                          "-module-cache-path", f"{W}/mc-{tag}", "-Xcc", f"-fmodules-cache-path={W}/cmc-{tag}", "-parse-as-library"]
    clang = lambda p, sdk, v=None: [f"{LLVM}/clang", "-target", triple(p, v), "-isysroot", sdk, "-fobjc-arc"]
    link = lambda p, sdk, objs, fw, exe: [f"{LLVM}/clang", "-target", triple(p), "-isysroot", sdk, f"--ld-path={LLVM}/ld64.lld", "-mlinker-version=1000", *objs, f"-L{sdk}/usr/lib/swift", *[x for f in fw for x in ("-framework", f)], "-o", exe]
    gate = lambda cid, exe, p, *extra: run(cid, ["python3", "-I", f"{REPO}/scripts/api-canaries/gate.py", "check", "--binary", exe, "--platform", p, *extra])

    def availability(p, sdk):
        """Availability text recorded from the SDK itself: swiftinterface and header lines, per canary id."""
        got = {}
        d = f"{sdk}/usr/lib/swift/System.swiftmodule"
        ifs = sorted(f for f in os.listdir(d) if f.endswith(".swiftinterface")) if os.path.isdir(d) else []
        if ifs:
            lines = open(f"{d}/{ifs[0]}", encoding="utf-8").read().splitlines()
            ver = next((l for l in lines if l.startswith("// swift-compiler-version:")), "")
            n = next((i for i, l in enumerate(lines) if re.match(r"(@frozen )?public struct Stat\b", l.strip().replace("@frozen ", "")) or "struct Stat : " in l), None)
            if n is not None and lines[n - 1].startswith("@available"):
                got["system-stat"] = f"{lines[n - 1]} {lines[n].strip()[:60]} [{ifs[0]}]"; got["swift64-any-apple-os"] = lines[n - 1]
            got["swift64-module-selector"] = ver if any("Swift::" in l for l in lines) else ""
        h = f"{sdk}/System/Library/Frameworks/{FW[p]}.framework/Headers/NSTextTable.h"
        if os.path.exists(h):
            m = next((l for l in open(h, encoding="utf-8") if "setWidth:(CGFloat)width type:" in l and "rectEdge" in l), None)
            if m: got["nstextblock-edge-width"] = m.strip()
        return got

    tools_ver = lambda argv: next(iter((subprocess.run(argv, capture_output=True, text=True, env=env).stdout or "?").splitlines()), "?").strip()
    summary = {}
    for p, (sdkname, _, dep, label) in PLATS.items():
        s27, s26 = sdk27(p), sdk26(p); fw = ["Foundation", FW[p]]
        # 1. Stable SDK: canaries must compile, link and pass the gate at floor 27.0 and at the matrix floor
        o_sw, o_m, exe = f"{W}/out/{p}-canaries-swift.o", f"{W}/out/{p}-canaries-objc.o", f"{W}/out/{p}-canaries"
        c1, _ = run(f"{p}-27-swift-compile", [*swiftc(p, s27, f"{p}27"), "-c", f"{src}/canaries.swift", "-o", o_sw])
        c2, _ = run(f"{p}-27-objc-compile", [*clang(p, s27), "-c", f"{src}/canaries.m", "-o", o_m])
        c3, _ = run(f"{p}-27-shim-compile", [*clang(p, s27), "-c", f"{src}/compiler_rt_shim.c", "-o", f"{W}/out/{p}-shim.o"])
        l = run(f"{p}-27-link", link(p, s27, [o_sw, o_m, f"{W}/out/{p}-shim.o"], fw, exe))[0] if c1.returncode == 0 and c2.returncode == 0 and c3.returncode == 0 else None
        built = bool(l and l.returncode == 0 and os.path.exists(exe))
        res = {c["id"]: {"availability": ""} for c in man["canaries"]}
        for k, v in availability(p, s27).items(): res[k]["availability"] = v
        open(f"{W}/results/{p}-27.json", "w").write(json.dumps(res, indent=1))
        g27 = gm = None
        if built:
            output(f"{p}-canaries-27", exe)
            g27 = gate(f"{p}-27-gate-floor-27.0", exe, p, "--floor", "27.0", "--results", f"{W}/results/{p}-27.json")[0]
            gm = gate(f"{p}-27-gate-manifest-floor", exe, p, "--results", f"{W}/results/{p}-27.json")[0]  # iOS floor 27.1: passes only on the 27.1 SDK
            gh = gate(f"{p}-27-gate-floor-27.9", exe, p, "--floor", "27.9", "--results", f"{W}/results/{p}-27.json")  # a floor above every SDK must fail
            neg.append((f"neg-{p}-27-gate-floor-27.9", "link", f"{label}: gate at floor 27.9 on the stable build must fail", f"{p}-27-gate-floor-27.9", "below the", gh[0].returncode != 0 and "below the" in gh[1]))
        # 2. Old-SDK control: same canaries against the Xcode 26.0 SDK must fail with the expected diagnostics
        old = {}
        for kind, argv, ext in (("swift", [*swiftc(p, s26, f"{p}26"), "-c", f"{src}/canaries.swift", "-o", f"{W}/out/{p}-26-swift.o"], "swift"), ("objc", [*clang(p, s26), "-c", f"{src}/canaries.m", "-o", f"{W}/out/{p}-26-objc.o"], "objc")):
            pr, log = run(f"{p}-26-{kind}-compile", argv); old[kind] = pr.returncode != 0 and re.search(OLD_ERR[ext], log) is not None
            first = next((x for x in log.splitlines() if " error: " in x), "")
            neg.append((f"neg-{p}-sdk26-{kind}", "compile", f"{label}: {kind} canary against the Xcode 26.0 SDK must fail", f"{p}-26-{kind}-compile", first.split("error: ", 1)[-1][:150] or "an error", old[kind]))
        # 3. Old-SDK control Mach-O: a canary-free app built with the 26.0 SDK must fail the gate on SDK floor and missing canaries
        b, _ = run(f"{p}-26-baseline-compile", [*clang(p, s26), "-x", "c", "-c", f"{src}/baseline.c", "-o", f"{W}/out/{p}-26-baseline.o"])
        bl = run(f"{p}-26-baseline-link", link(p, s26, [f"{W}/out/{p}-26-baseline.o"], [], f"{W}/out/{p}-26-baseline"))[0] if b.returncode == 0 else None
        if bl is not None and bl.returncode == 0:
            output(f"{p}-baseline-26", f"{W}/out/{p}-26-baseline")
            gb, logb = gate(f"{p}-26-gate", f"{W}/out/{p}-26-baseline", p, "--floor", "27.0")
            neg.append((f"neg-{p}-sdk26-gate", "link", f"{label}: gate on a Mach-O built with the Xcode 26.0 SDK must fail (SDK below floor, canaries missing)", f"{p}-26-gate", "below the", gb.returncode != 0 and "is below the" in logb and "missing" in logb))
        # 4. Unguarded 27 API with deployment target below 27 on the 27.0 SDK
        for kind, argv in (("swift", [*swiftc(p, s27, f"{p}27"), "-c", f"{src}/bad_unguarded.swift", "-o", f"{W}/out/{p}-bad.o"]), ("objc", [*clang(p, s27), "-Werror=unguarded-availability-new", "-c", f"{src}/bad_unguarded.m", "-o", f"{W}/out/{p}-bad-objc.o"])):
            pr, log = run(f"{p}-27-unguarded-{kind}", argv)
            neg.append((f"neg-{p}-unguarded-{kind}", "compile", f"{label}: unguarded 27 API with deployment target {dep} must fail ('only available')", f"{p}-27-unguarded-{kind}", "only available", pr.returncode != 0 and bool(re.search(r"only available (in|on)", log))))
        ok27 = built and g27 is not None and g27.returncode == 0 and gm.returncode == 0
        summary[p] = {"27": {"canaries_build": built, "gate_floor_27.0": ok27, "sdk": SV[PLATS[p][0]]}, "26": old}
        for c in man["canaries"]:
            if c.get("csv_id"):
                cover.append({"csv_id": c["csv_id"], "platform": label, "assertion": "compile", "result": "pass" if c1.returncode == 0 and c2.returncode == 0 else "fail"})
                cover.append({"csv_id": c["csv_id"], "platform": label, "assertion": "link", "result": "pass" if built else "fail"})
    cover = [dict(t) for t in {tuple(sorted(c.items())) for c in cover}]
    cover.sort(key=lambda c: (c["csv_id"], c["platform"], c["assertion"]))
    allok = all(v["27"]["canaries_build"] and v["27"]["gate_floor_27.0"] and all(v["26"].values()) for v in summary.values()) and all(n[5] for n in neg)
    S = lambda ok, pred, why: ({"status": "pass", "command_ids": [c["id"] for c in cmds if pred(c["id"]) and c["exit_code"] == 0], "output_ids": [o["id"] for o in outs]} if ok else {"status": "fail", "command_ids": [], "output_ids": [], "reason": why})
    insp = {e["sdk"].split(".")[0]: e["tree_sha256"] for e in json.load(open(f"{DL}/xcode-27-cirrus/inspect.json"))}
    pin = xcode_images.PINS[xcode_images.STABLE["pin"]]
    inputs = [{"id": f"{PLATS[p][0].lower()}-sdk-{SV[PLATS[p][0]]}", "kind": "sdk", "sha256": insp[PLATS[p][0]], "produced_on": "linux-x86_64",
               "provenance": {"origin": f"Xcode 27.1 ({xcode_images.STABLE['build']}) image, {PLATS[p][0]} SDK {SV[PLATS[p][0]]}, extracted from the public third-party Cirrus Labs tart image {pin['ref']}@{pin['manifest']} (tag {pin['tag']}; INIX-006 section 7, 5.INIX-518); sha256 is the SDK tree hash from inspect.json", "retrieved_utc": "2026-10-29T00:00:00Z", "authenticated": False}} for p in PLATS]
    inputs += [{"id": f"{PLATS[p][0].lower()}-sdk-26.0", "kind": "sdk", "sha256": sha(f"{sdk26(p)}/SDKSettings.json"), "produced_on": "linux-x86_64",
                "provenance": {"origin": "Xcode 26.0-era SDK extracted from the mac-node image " + xcode_images.provenance("xcode-disk-26")["origin_ref"] + " (INIX-006); used only for the old-SDK negatives; sha256 is of its SDKSettings.json, not the tree", "retrieved_utc": "2026-10-17T00:00:00Z", "authenticated": False}} for p in PLATS]
    h = hashlib.sha256()
    for root, _, fs in sorted(os.walk(f"{REPO}/examples/api-canaries")):
        for f in sorted(fs): h.update(open(os.path.join(root, f), "rb").read())
    inputs.append({"id": "api-canaries-sources", "kind": "source", "sha256": h.hexdigest(), "produced_on": "linux-x86_64", "provenance": {"origin": "examples/api-canaries (concatenated file hashes)", "retrieved_utc": now(), "authenticated": False}})
    git = lambda *x: subprocess.run(["git", "-C", REPO, *x], capture_output=True, text=True).stdout.strip()
    tool = lambda name, argv, path: {"name": name, "version": tools_ver(argv), "sha256": sha(path)}
    ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-518", "created_utc": now(),
          "host": {"os": "Linux", "arch": "x86_64", "kernel": platform.release(), "apple_build_execution": False},
          "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain"))},
          "tools": [tool("clang-llvm-23.1.3", [f"{LLVM}/clang", "--version"], f"{LLVM}/clang"), tool("ld64.lld-23.1.3", [f"{LLVM}/ld64.lld", "--version"], f"{LLVM}/ld64.lld"), tool("swiftc-6.4.1", [f"{SW}/bin/swiftc", "--version"], f"{SW}/bin/swiftc")],
          "inputs": inputs, "commands": cmds, "outputs": outs,
          "stages": {"source_inspection": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "this investigation builds; availability text is recorded from SDK files but no source-only claim is made"},
                     "compile": S(allok, lambda i: i.endswith("compile") and "-27-" in i, "a stable-SDK canary compile or a negative expectation failed"),
                     "link": S(allok, lambda i: "-27-link" in i or "gate" in i, "a stable-SDK link or gate expectation failed"),
                     "resource_processing": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "executables only; no resources"},
                     "packaging": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "no .app bundle assembled"},
                     "signing": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "no signing attempted; linker output is unsigned"},
                     "runtime": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "no Apple device or hardware host; no canary was executed, so availability guards are untested at runtime"},
                     "distribution": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "no distribution identity or service used"}},
          "negative_tests": [{"id": i, "stage": st, "description": d, "command_id": c, "expected_failure": e, "result": "pass" if ok else "fail"} for i, st, d, c, e, ok in neg],
          "coverage": cover, "conclusion": {"result": "partial" if allok else "fail", "statement": ""}}
    ev["conclusion"]["statement"] = (f"Four canaries (System.Stat, -[NSTextBlock setWidth:type:forLayer:rectEdge:], Swift 6.4 module selectors, anyAppleOS availability) per platform {summary}. "
        "Stable SDKs (Xcode 27.1 image: iOS, tvOS, watchOS and visionOS 27.1, macOS 27.0): compile, link and the gate at floor 27.0 and at the matrix floor expected to pass, the gate at floor 27.9 to fail; Xcode 26.0 SDKs: compile expected to fail and the canary-free Mach-O must fail the gate. Nothing was executed.")
    json.dump(ev, open(a.out, "w"), indent=1); open(a.out, "a").write("\n")
    if a.schema:
        import jsonschema; jsonschema.Draft202012Validator(json.load(open(a.schema))).validate(ev); print("schema ok")
    print(json.dumps(summary)); print("negatives:", [(n[0], n[5]) for n in neg]); print("ALL OK" if allok else "NOT ALL OK")
    sys.exit(0 if allok else 1)


if __name__ == "__main__":
    main()
