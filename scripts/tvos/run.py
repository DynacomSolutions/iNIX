#!/usr/bin/env python3
"""INIX-009: link C, Objective-C and Swift tvOS executables and minimal unsigned .app bundles on Linux against the Xcode 27.0 tvOS SDKs.

  systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M \
    python3 -I scripts/tvos/run.py --downloads DIR --work DIR --repo REPO --out docs/research/evidence/inix-009-evidence.json [--part K/2]

13.INIX-905: CI runs one cell per --part. A part record covers its own targets only, so committed evidence comes from a run without --part.
Direct toolchain (clang 23.1.3 + ld64.lld, swiftc 6.4.1), no `xtool sdk install` (it writes ~/.swiftpm globally). Nothing is executed.
Assertions reuse scripts/ios-xtool/verify_app.py. SDKs are read in place and never written.
"""
import argparse, hashlib, json, os, platform, plistlib, re, shutil, subprocess, sys, time

sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
now = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
HERE = os.path.dirname(os.path.abspath(__file__))
MIN, SDKV, BID = "17.0", "27.0", "uk.co.dynacom.inix.tvhello"
TARGETS = {  # id -> (arch, triple suffix, objdump platform, SDK, CFBundleSupportedPlatforms)
    "device-arm64": ("arm64", "", "tvos", "AppleTVOS", "AppleTVOS"),
    "sim-arm64": ("arm64", "-simulator", "tvossimulator", "AppleTVSimulator", "AppleTVSimulator"),
}
# 13.INIX-905: --part K/N builds the targets of PARTS[K-1] and nothing else, so CI runs one cell per part and no cell is long. The parts hold every target once. The simulator part has one arm64 target.
# NEG_OWNER is the target whose part runs the finding and the negative tests: they link its objects and read its bundle.
# scripts/ci/selftest_heavy_split.py proves the split.
PARTS = (("device-arm64",), ("sim-arm64",))
NEG_OWNER = "device-arm64"
LANGS = {  # id -> (source, frameworks, dylib substrings)
    "c": ("hello.c", [], ["libSystem"]),
    "objc": ("hello_uikit.m", ["UIKit", "Foundation"], ["libSystem", "UIKit.framework", "Foundation.framework", "libobjc"]),
    "swift": ("hello.swift", ["UIKit", "Foundation"], ["libSystem", "UIKit.framework", "libswiftCore"]),
}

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
    for n in ("downloads", "work", "repo", "out"): ap.add_argument("--" + n, required=True)
    ap.add_argument("--part", help=f"K/{len(PARTS)}: build only the targets of part K (13.INIX-905); default every target")
    a = ap.parse_args(); sel = select_targets(a.part); DL, W, REPO = (os.path.abspath(x) for x in (a.downloads, a.work, a.repo))
    SDKS = f"{DL}/xcode-27-cirrus/sdks"; sdk = lambda n: f"{SDKS}/{n}.platform/Developer/SDKs/{n}.sdk"
    LLVM = f"{DL}/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"; SW = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr"
    src = f"{HERE}/src"; env = {k: v for k, v in os.environ.items() if k != "LD_LIBRARY_PATH"}
    shutil.rmtree(W, ignore_errors=True); os.makedirs(f"{W}/logs"); os.makedirs(f"{W}/out")
    scrub = lambda s: s.replace(W, "$WORK").replace(DL, "$DOWNLOADS").replace(REPO, "$REPO")
    cmds, outs, results = [], [], {}
    def run(cid, argv, expect_fail=False):
        t = now(); p = subprocess.run(argv, capture_output=True, text=True, env=env, timeout=900)
        log = scrub(p.stdout + p.stderr); open(f"{W}/logs/{cid}.log", "w").write(log)
        cmds.append({"id": cid, "argv": [scrub(x) for x in argv], "exit_code": p.returncode, "started_utc": t, "log_sha256": hashlib.sha256(log.encode()).hexdigest(), "log_sanitised": True})
        print(f"{cid}: exit {p.returncode}", flush=True); return p
    def output(oid, path): outs.append({"id": oid, "path": os.path.relpath(path, W), "sha256": sha(path)})
    # Minimal Swift resource dir (as INIX-008): Linux lib/swift minus CoreFoundation/dispatch/os/Block shims that shadow the SDK headers.
    RES = f"{W}/swift-res/lib/swift"; os.makedirs(RES)
    for e in os.listdir(f"{SW}/lib/swift"):
        if e not in ("CoreFoundation", "Block", "dispatch", "os", "_FoundationCShims", "_foundation_unicode"): os.symlink(f"{SW}/lib/swift/{e}", f"{RES}/{e}")
    open(f"{RES}/module.modulemap", "w").write(open(f"{SW}/lib/swift/shims/module.modulemap").read().replace('header "', 'header "shims/'))
    triple = lambda arch, suf, v=MIN: f"{arch}-apple-tvos{v}{suf}"
    clang = lambda t, s: [f"{LLVM}/clang", "-target", t, "-isysroot", s, "-fobjc-arc"]
    swiftc = lambda t, s, tag: [f"{SW}/bin/swiftc", "-target", t, "-sdk", s, "-resource-dir", RES, "-Xcc", "-isystem", "-Xcc", f"{SW}/lib/swift/clang/include",
                                "-module-cache-path", f"{W}/mc-{tag}", "-Xcc", f"-fmodules-cache-path={W}/cmc-{tag}"]
    link = lambda t, s, objs, fw, exe: [f"{LLVM}/clang", "-target", t, "-isysroot", s, f"--ld-path={LLVM}/ld64.lld", "-mlinker-version=1000", *objs, f"-L{s}/usr/lib/swift", *[x for f in fw for x in ("-framework", f)], "-o", exe]
    V = lambda *x: ["python3", "-I", f"{REPO}/scripts/ios-xtool/verify_app.py", *x]
    for tid, (arch, suf, plat, sdkn, supp) in sel.items():
        s, t = sdk(sdkn), triple(arch, suf)
        for lang, (sf, fw, want) in LANGS.items():
            cid = f"{lang}-{tid}"; o = f"{W}/out/{cid}.o"; exe = f"{W}/out/{cid}"
            if lang == "swift": c = run(cid + "-compile", [*swiftc(t, s, tid), "-parse-as-library", "-c", f"{src}/{sf}", "-o", o])
            else: c = run(cid + "-compile", [*clang(t, s), "-c", f"{src}/{sf}", "-o", o])
            if c.returncode: continue
            output(cid + "-obj", o); l = run(cid + "-link", link(t, s, [o], fw, exe))
            if l.returncode: continue
            output(cid, exe)
            if lang == "c":  # CLI executable, no Info.plist: inline Mach-O checks
                hd = run(cid + "-headers", [f"{LLVM}/llvm-objdump", "--macho", "--private-headers", "--dylibs-used", exe]).stdout
                bv = re.search(r"cmd LC_BUILD_VERSION\s+cmdsize \d+\s+platform (\S+)\s+sdk (\S+)\s+minos (\S+)", hd)
                results[cid] = bool(bv) and bv.groups() == (plat, SDKV, MIN) and arch.upper() in hd and all(w in hd for w in want)
                continue
            app = f"{W}/out/{lang}-{tid}.app"; os.makedirs(app); shutil.copy(exe, f"{app}/Hello")
            plistlib.dump({"CFBundleExecutable": "Hello", "CFBundleIdentifier": BID, "CFBundleName": "Hello", "CFBundlePackageType": "APPL", "CFBundleVersion": "1", "CFBundleShortVersionString": "1.0",
                           "MinimumOSVersion": MIN, "CFBundleSupportedPlatforms": [supp], "UIDeviceFamily": [3], "UIRequiredDeviceCapabilities": [arch],
                           "DTPlatformName": supp.lower(), "DTSDKName": f"{supp.lower()}{SDKV}", "DTPlatformVersion": SDKV}, open(f"{app}/Info.plist", "wb"))
            output(cid + "-plist", f"{app}/Info.plist")
            v = run(cid + "-verify", V(app, "--objdump", f"{LLVM}/llvm-objdump", "--platform", plat, "--minos", MIN, "--sdk", SDKV, "--bundle-id", BID, "--supported-platform", supp,
                                       "--arch", arch.upper(), "--capability", arch, "--device-family", "3", *[x for w in want for x in ("--dylib", w)]))
            results[cid] = v.returncode == 0
    # Negative tests: each command must fail.
    neg = []
    def nt(i, st, d, cid, expected, argv, must=None):
        p = run(cid, argv); ok = p.returncode != 0 and (must is None or must in open(f"{W}/logs/{cid}.log").read())
        neg.append({"id": i, "stage": st, "description": d, "command_id": cid, "expected_failure": expected, "result": "pass" if ok else "fail"})
    if NEG_OWNER in sel:  # the finding and the negative tests link and read the objects and bundle of this target: its part runs them, no other part does
        T, S = triple("arm64", ""), sdk("AppleTVOS")
        ios = sdk("iPhoneOS") if False else f"{SDKS}/iPhoneOS.platform/Developer/SDKs/iPhoneOS.sdk"
        # Finding, not a negative test: clang does not cross-check target against SDK, so this compile is expected to succeed (the link rejects it).
        run("finding-wrong-sdk-compile", [*clang(T, ios), "-c", f"{src}/hello_uikit.m", "-o", f"{W}/out/finding1.o"])
        nt("neg-wrong-sdk-link", "link", "tvOS object linked against the iPhoneOS SDK must fail", "neg-wrong-sdk-link", "tbd lacks the tvOS target", link(T, ios, [f"{W}/out/objc-device-arm64.o"], ["UIKit", "Foundation"], f"{W}/out/neg2"))
        nt("neg-sim-sdk-for-device", "link", "device object linked against the AppleTVSimulator SDK must fail", "neg-sim-sdk-for-device", "tbd lacks the tvOS device target", link(T, sdk("AppleTVSimulator"), [f"{W}/out/objc-device-arm64.o"], ["UIKit", "Foundation"], f"{W}/out/neg3"))
        nt("neg-unavailable-objc", "compile", "UIDevice batteryLevel (API_UNAVAILABLE(tvos)) in Objective-C must fail", "neg-unavailable-objc", "unavailable: not available on tvOS", [*clang(T, S), "-c", f"{src}/bad_unavailable.m", "-o", f"{W}/out/neg4.o"], "tvOS")
        nt("neg-unavailable-swift", "compile", "UIDevice.batteryLevel in Swift must fail on tvOS", "neg-unavailable-swift", "unavailable in tvOS", [*swiftc(T, S, "neg"), "-c", f"{src}/bad_unavailable.swift", "-o", f"{W}/out/neg5.o"], "unavailable")
        base = [f"{W}/out/objc-device-arm64.app", "--objdump", f"{LLVM}/llvm-objdump", "--minos", MIN, "--bundle-id", BID, "--supported-platform", "AppleTVOS"]
        nt("neg-verify-platform", "link", "device binary asserted as tvossimulator must be rejected", "neg-verify-platform", "platform assertion", V(*base, "--platform", "tvossimulator"))
        nt("neg-verify-sdk", "link", "sdk 26.0 assertion on the 27.0 binary must be rejected", "neg-verify-sdk", "sdk assertion", V(*base, "--platform", "tvos", "--sdk", "26.0"))
        nt("neg-verify-family", "packaging", "UIDeviceFamily 1 assertion on the tvOS plist must be rejected", "neg-verify-family", "UIDeviceFamily assertion", V(*base, "--platform", "tvos", "--device-family", "1"))
    # Evidence.
    ok = all(results.values()) and len(results) == len(sel) * len(LANGS)
    ids = lambda suf: [c["id"] for c in cmds if c["id"].endswith(suf) and not c["id"].startswith("neg")]
    oid = lambda f: [o["id"] for o in outs if f(o["id"])]
    S_ = lambda cids, oids: {"status": "pass" if ok else "fail", "command_ids": cids, "output_ids": oids, **({} if ok else {"reason": "at least one cell failed"})}
    ns = lambda why, st="not_run": {"status": st, "command_ids": [], "output_ids": [], "reason": why}
    ver = plistlib.load(open(f"{DL}/xcode-27-cirrus/meta/version.plist", "rb")); assert ver["ProductBuildVersion"] == "27A9275", ver
    insp = {e["sdk"].split("/")[0].split(".")[0]: e["tree_sha256"] for e in json.load(open(f"{DL}/xcode-27-cirrus/inspect.json"))}
    prov = lambda extra: {"origin": f"Xcode 27.1 (27A9275) {extra} extracted from the THIRD-PARTY public Cirrus Labs tart image ghcr.io/cirruslabs/macos-tahoe-xcode:27.1 (docs/research/inix-006-sdk-extraction.md); sha256 is the SDK tree hash from inspect.json, archive_sha256 the OCI manifest hash; no Apple signature checked",
                          "retrieved_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(os.path.getmtime(f"{DL}/xcode-27-cirrus/manifest.json"))), "authenticated": False, "archive_sha256": sha(f"{DL}/xcode-27-cirrus/manifest.json")}
    inputs = [{"id": f"{n.lower()}-sdk-27.0", "kind": "sdk", "sha256": insp[n], "produced_on": "linux-x86_64", "provenance": prov(n + ".sdk")} for n in ("AppleTVOS", "AppleTVSimulator", "iPhoneOS")]
    inputs.append({"id": "tvos-probe-source", "kind": "source", "sha256": hashlib.sha256(b"".join(open(f"{src}/{f}", "rb").read() for f in sorted(os.listdir(src)))).hexdigest(), "produced_on": "linux-x86_64",
                   "provenance": {"origin": "scripts/tvos/src in this repository; sha256 is over the files concatenated in name order", "retrieved_utc": now(), "authenticated": False}})
    def tool(name, argv, path):
        p = subprocess.run(argv, capture_output=True, text=True, env=env); return {"name": name, "version": (p.stdout or p.stderr).splitlines()[0].strip(), "sha256": sha(path)}
    git = lambda *x: subprocess.run(["git", "-C", REPO, *x], capture_output=True, text=True).stdout.strip()
    part_note = f"Part {a.part} only (targets {', '.join(sel)}). " if a.part else ""
    ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-009", "created_utc": now(), "host": {"os": "Linux", "arch": "x86_64", "kernel": platform.release(), "apple_build_execution": False},
          "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain"))},
          "tools": [tool("clang", [f"{LLVM}/clang", "--version"], f"{LLVM}/clang"), tool("ld64.lld", [f"{LLVM}/ld64.lld", "--version"], f"{LLVM}/ld64.lld"),
                    tool("llvm-objdump", [f"{LLVM}/llvm-objdump", "--version"], f"{LLVM}/llvm-objdump"), tool("swiftc", [f"{SW}/bin/swiftc", "--version"], f"{SW}/bin/swiftc"), tool("python3", ["python3", "--version"], shutil.which("python3"))],
          "inputs": inputs, "commands": cmds, "outputs": outs,
          "stages": {"source_inspection": ns("not built from source reading; see the report"), "compile": S_(ids("-compile"), oid(lambda i: i.endswith("-obj"))),
                     "link": S_(ids("-link") + ids("-headers") + ids("-verify"), oid(lambda i: i.count("-") == 2)),
                     "resource_processing": ns("no asset catalogue, storyboard or launch image; Info.plist is written directly", "not_applicable"),
                     "packaging": S_(ids("-verify"), oid(lambda i: i.endswith("-plist"))), "signing": ns("bundles are unsigned"),
                     "runtime": ns("no Apple hardware or simulator; nothing was executed", "unverified"), "distribution": ns("no distribution identity or service", "unverified")},
          "negative_tests": neg, "coverage": [],
          "conclusion": {"result": "partial" if ok else "fail", "statement": f"{part_note}C, Objective-C (UIKit) and Swift (UIKit) executables, and Objective-C and Swift minimal unsigned .app bundles, linked for arm64 tvOS device, arm64 tvOS simulator (no x86_64 simulator, 10.INIX-942) against the Xcode 27.1 (27A9275) AppleTVOS and AppleTVSimulator SDKs with clang/ld64.lld and Swift 6.4.1; per-cell results {results}. Not demonstrated: execution, signing, xtool/SwiftPM tvOS build, Xcode 27.1."}}
    json.dump(ev, open(a.out, "w"), indent=1); open(a.out, "a").write("\n")
    try:
        import jsonschema; jsonschema.Draft202012Validator(json.load(open(f"{REPO}/schemas/evidence-v1.schema.json"))).validate(ev); print("evidence valid against evidence-v1")
    except ImportError: print("jsonschema not installed; evidence not validated")
    print(results); print([(n["id"], n["result"]) for n in neg]); sys.exit(0 if ok and all(n["result"] == "pass" for n in neg) else 1)

if __name__ == "__main__":
    main()
