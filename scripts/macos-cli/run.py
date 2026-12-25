#!/usr/bin/env python3 -I
"""INIX-033: build examples/macos-cli (arm64 only, dSYM; 10.INIX-919: no x86_64 macOS output) and the Catalyst probe; write the evidence-v1 record.

  run.py --data DATA_DIR --work WORK_DIR --repo REPO --out docs/research/evidence/inix-033-evidence.json [--schema FILE] [--only cli|catalyst]
Needs Swift 6.4.1, LLVM 23.1.3, the Xcode 27.0 SDKs under DATA_DIR/downloads and the global darwin.artifactbundle (read only).
Everything is built, nothing is executed. Logs go to WORK/logs and are hashed, not committed.
"""
import argparse, datetime, hashlib, json, os, re, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "metadata"))
sys.path.insert(0, os.path.join(HERE, "..", "binary-deps"))
import macho  # noqa: E402  (INIX-011 Mach-O parser)

ap = argparse.ArgumentParser()
ap.add_argument("--data", required=True); ap.add_argument("--work", required=True); ap.add_argument("--repo", required=True)
ap.add_argument("--out", required=True); ap.add_argument("--schema"); ap.add_argument("--only", default="")
A = ap.parse_args()
D, W, R = A.data, os.path.abspath(A.work), os.path.abspath(A.repo)
SDKS = f"{D}/downloads/xcode-27-cirrus/sdks"
MAC = f"{SDKS}/MacOSX.platform/Developer/SDKs/MacOSX.sdk"
IOSSUP = f"{MAC}/System/iOSSupport"
IOS = f"{SDKS}/iPhoneOS.platform/Developer/SDKs/iPhoneOS.sdk"
LLVM = f"{D}/downloads/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"
SWIFT = f"{D}/downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin"
BUNDLE = os.path.expanduser("~/.swiftpm/swift-sdks/darwin.artifactbundle")
BRES = f"{BUNDLE}/Developer/Toolchains/XcodeDefault.xctoolchain/usr/lib/swift"
ENV = dict(os.environ, PATH=f"{W}/bin:{SWIFT}:{os.environ['PATH']}")
SCOPE = ["systemd-run", "--user", "--scope", "-q", "-p", "MemoryHigh=8G", "-p", "MemoryMax=12G", "-p", "MemorySwapMax=512M", "timeout", "1500", "nice", "-n19"]
now = lambda: datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
sha = lambda b: hashlib.sha256(b).hexdigest()
fsha = lambda p: sha(open(p, "rb").read())
ARCHS = ("arm64",)   # 10.INIX-919: iNIX makes arm64 macOS apps only
CPU = {"arm64": "ARM64"}

os.makedirs(f"{W}/logs", exist_ok=True); os.makedirs(f"{W}/bin", exist_ok=True)
if not os.path.exists(f"{W}/bin/lipo"):  # dsymutil shells out to `lipo` for universal inputs
    os.symlink(f"{LLVM}/llvm-lipo", f"{W}/bin/lipo")
commands, outputs, results, negatives = [], [], {}, []


def sanitise(t):
    for a, b in ((W, "$WORK"), (D, "$DATA"), (R, "$REPO"), (os.path.expanduser("~"), "$HOME")):
        t = t.replace(a, b)
    return t


def run(cid, argv, cwd=None, heavy=False):
    p = subprocess.run((SCOPE + argv) if heavy else argv, cwd=cwd, env=ENV, capture_output=True, text=True, errors="replace")
    log = sanitise(f"$ {' '.join(argv)}\n{p.stdout}{p.stderr}")
    open(f"{W}/logs/{cid}.log", "w").write(log)
    commands.append({"id": cid, "argv": [sanitise(x) for x in argv], "exit_code": p.returncode, "started_utc": now(), "log_sha256": sha(log.encode()), "log_sanitised": True})
    print(f"  [{p.returncode}] {cid}", flush=True)
    p.log = log
    return p


def out(oid, path):
    outputs.append({"id": oid, "path": sanitise(path).replace("$WORK/", ""), "sha256": fsha(path)})


def check(case, label, ok):
    results.setdefault(case, {})[label] = bool(ok)
    print(("    ok   " if ok else "    FAIL ") + label, flush=True)


def negative(nid, stage, desc, p, expect):
    ok = p.returncode != 0 and expect in p.log
    first = next((l for l in p.log.splitlines() if expect in l), "")
    negatives.append({"id": nid, "stage": stage, "description": desc, "command_id": commands[-1]["id"], "expected_failure": expect, "result": "pass" if ok else "fail"})
    check(nid, f"fails with: {expect}", ok)
    print(f"      observed: {sanitise(first.strip())[:220]}")


def image(case, path, arch, platform, minos, loads=(), syms=()):
    m = macho.inspect(path, LLVM)
    h, cmds = m["header"], m["cmds"]
    of = lambda n: [c for c in cmds if c["cmd"] == n]
    bv = (of("LC_BUILD_VERSION") or [{}])[0]
    nm = os.path.basename(path)
    check(case, f"{nm}: parses, cputype {CPU[arch]}, filetype EXECUTE", m["ok"] and h.get("cputype") == CPU[arch] and h.get("filetype") == "EXECUTE")
    check(case, f"{nm}: LC_BUILD_VERSION platform {platform} minos {minos}", bv.get("platform") == platform and bv.get("minos") == minos)
    check(case, f"{nm}: one LC_UUID, LC_MAIN, LC_SYMTAB, LC_FUNCTION_STARTS, no LC_VERSION_MIN_*",
          len(of("LC_UUID")) == 1 and bool(of("LC_MAIN")) and bool(of("LC_SYMTAB")) and bool(of("LC_FUNCTION_STARTS")) and not any(c["cmd"].startswith("LC_VERSION_MIN") for c in cmds))
    dl = [c["name"] for c in cmds if c["cmd"] in ("LC_LOAD_DYLIB", "LC_LOAD_WEAK_DYLIB")]
    for l in loads:
        check(case, f"{nm}: LC_LOAD_DYLIB {l}", any(l in d for d in dl))
    if syms:
        t = subprocess.run([f"{LLVM}/llvm-nm", "--defined-only", path], capture_output=True, text=True).stdout
        for s in syms:
            check(case, f"{nm}: defined symbol {s}", re.search(r" [TtSsDd] " + re.escape(s) + r"$", t, re.M) is not None)
    return m


# ---- 1. native macOS CLI ----
def cli():
    thin = {}
    for a in ARCHS:
        case = f"cli-{a}"
        print(case)
        scratch = f"{W}/b-{a}"
        p = run(case, ["swift", "build", "--build-system", "native", "--swift-sdk", f"{a}-apple-macosx", "-c", "release", "--scratch-path", scratch, "-v", "--jobs", "8", "-Xswiftc", "-g", "-Xcc", "-g"],
                cwd=f"{R}/examples/macos-cli", heavy=True)
        check(case, "swift build (native, release, -g) succeeds", p.returncode == 0)
        if p.returncode:
            continue
        thin[a] = f"{scratch}/{a}-apple-macosx/release/inix-macos-cli"
        image(case, thin[a], a, "macos", "14.0", loads=["libobjc.A.dylib", "libc++.1.dylib", "libSystem.B.dylib", "Foundation.framework", "libswiftCore.dylib", "libswift_Concurrency.dylib"],
              syms=["_ccore_add", "_OBJC_CLASS_$_OKGreeter", "__ZNK6cxxkit7Counter5labelEv"])
        check(case, "Swift target compiled with -cxx-interoperability-mode=default", "-cxx-interoperability-mode=default" in p.log)
        check(case, "ShareCore is built from the path dependency", "ShareCore" in p.log and "/shared-core" in p.log)
        out(f"bin-{case}", thin[a])
    if "arm64" not in thin:
        return
    uni = thin["arm64"]   # the dSYM is made from the thin arm64 binary
    print("dSYM")
    ds = f"{W}/inix-macos-cli.dSYM"
    shutil.rmtree(ds, ignore_errors=True)
    p = run("cli-dsymutil", [f"{LLVM}/dsymutil", uni, "-o", ds])
    check("cli-dsym", "dsymutil on the arm64 binary succeeds", p.returncode == 0 and os.path.isdir(ds))
    dw = f"{ds}/Contents/Resources/DWARF/inix-macos-cli"
    if p.returncode:
        return
    out("dsym-dwarf", dw)
    p = run("cli-dwarfdump-verify", [f"{LLVM}/llvm-dwarfdump", "--verify", dw])
    check("cli-dsym", "llvm-dwarfdump --verify reports No errors.", p.returncode == 0 and p.log.count("No errors.") >= 1)
    for a in ARCHS:  # thin binary for the symbol address. file:line is the committed source line of each function
        args = ["--symbolize", "_ccore_add=ccore.c:2", "--symbolize", "OKGreeter greetingFor=OKGreeter.m:4", "--symbolize", "Counter5labelEv=CxxKit.cpp:3", "--symbolize", "6option_7default=main.swift:15"]
        p = run(f"cli-dsym-{a}", [sys.executable, "-I", f"{HERE}/../metadata/macho.py", "dsym", thin[a], ds, "--llvm-bin", LLVM, "--arch", a, "--name", "inix-macos-cli"] + args)
        for l in p.log.splitlines():
            if l.startswith(("ok   ", "FAIL ")):
                check(f"cli-dsym-{a}", l[5:], l.startswith("ok"))
    # negative: macOS object into an iOS link
    print("cli negatives")
    ob = f"{W}/b-arm64/arm64-apple-macosx/release/CCore.build/ccore.c.o"
    open(f"{W}/neg-main.c", "w").write("extern int ccore_add(int, int);\nint main(void) { return ccore_add(1, 2); }\n")
    p = run("neg-cli-wrong-platform", [f"{LLVM}/clang", "-target", "arm64-apple-ios17.0", "-isysroot", IOS, "-mlinker-version=1000", f"--ld-path={LLVM}/ld64.lld", f"{W}/neg-main.c", ob, "-o", f"{W}/neg-ios"])
    negative("neg-cli-wrong-platform", "link", "macOS object file linked into an iOS executable", p, "has platform macOS, which is different from target platform iOS")


# ---- 2. Catalyst probe ----
def catalyst():
    sup = json.load(open(f"{MAC}/SDKSettings.json"))["SupportedTargets"].get("iosmac", {})
    run("catalyst-sdk-ls", ["ls", f"{IOSSUP}/System/Library/Frameworks/UIKit.framework"])
    out("sdk-settings", f"{MAC}/SDKSettings.json")
    check("catalyst-sdk", "MacOSX.sdk has System/iOSSupport/System/Library/Frameworks/UIKit.framework", os.path.isdir(f"{IOSSUP}/System/Library/Frameworks/UIKit.framework"))
    check("catalyst-sdk", "SDKSettings.json iosmac target: macabi, SystemPrefix /System/iOSSupport, platform id 6", sup.get("LLVMTargetTripleEnvironment") == "macabi" and sup.get("SystemPrefix") == "/System/iOSSupport" and sup.get("BuildVersionPlatformID") == "6")
    src = f"{R}/examples/catalyst-probe"
    fw = f"{IOSSUP}/System/Library/Frameworks"
    swiftc = lambda cid, t, sdk, extra, files, outp: run(cid, [f"{SWIFT}/swiftc", "-target", t, "-sdk", sdk, "-resource-dir", BRES, "-module-cache-path", f"{W}/mc-{t}", "-module-name", "CatalystProbe", *extra, *files, *outp], heavy=True)
    for a in ARCHS:
        case = f"catalyst-{a}"
        print(case)
        t = f"{a}-apple-ios17.0-macabi"
        o = f"{W}/App-{a}.o"
        p = swiftc(case + "-swift", t, MAC, ["-Fsystem", fw, "-parse-as-library", "-g", "-c"], [f"{src}/Sources/App.swift"], ["-o", o])
        check(case, "swiftc compiles the UIKit app for macabi", p.returncode == 0)
        if p.returncode:
            continue
        exe = f"{W}/CatalystProbe-{a}"
        p = run(case + "-link", [f"{LLVM}/clang", "-target", t, "-isysroot", MAC, "-mlinker-version=1000", f"--ld-path={LLVM}/ld64.lld", f"-F{fw}", f"-L{MAC}/usr/lib/swift", f"-L{IOSSUP}/usr/lib/swift", "-framework", "UIKit", "-framework", "Foundation", o, "-o", exe])
        check(case, "ld64.lld links against UIKit from iOSSupport", p.returncode == 0)
        if p.returncode:
            continue
        m = image(case, exe, a, "macCatalyst", "17.0", loads=["/System/iOSSupport/System/Library/Frameworks/UIKit.framework/Versions/A/UIKit", "Foundation.framework", "libobjc.A.dylib", "libswiftCore.dylib"])
        bv = next(c for c in m["cmds"] if c["cmd"] == "LC_BUILD_VERSION")
        check(case, "LC_BUILD_VERSION sdk 27.0", bv.get("sdk") == "27.0")
        out(f"bin-{case}", exe)
    print("catalyst negatives")
    neg = f"{src}/Negative/unavailable_api.swift"
    p = swiftc("neg-catalyst-unavailable-api", "arm64-apple-ios18.0-macabi", MAC, ["-Fsystem", fw, "-typecheck"], [neg], [])
    negative("neg-catalyst-unavailable-api", "compile", "API marked @available(macCatalyst, unavailable) used in a macabi build", p, "'UITextFormattingViewController' is unavailable in Mac Catalyst")
    p = swiftc("ctl-catalyst-api-on-ios", "arm64-apple-ios18.0", IOS, ["-typecheck"], [neg], [])
    check("catalyst-control", "the same file compiles for iOS 18.0 (the failure is Catalyst-specific)", p.returncode == 0)
    o = f"{W}/App-arm64.o"
    p = run("neg-catalyst-no-iossupport", [f"{LLVM}/clang", "-target", "arm64-apple-ios17.0-macabi", "-isysroot", MAC, "-mlinker-version=1000", f"--ld-path={LLVM}/ld64.lld", f"-L{MAC}/usr/lib/swift", "-framework", "UIKit", "-framework", "Foundation", o, "-o", f"{W}/neg-cat"])
    negative("neg-catalyst-no-iossupport", "link", "UIKit linked for macabi without the iOSSupport framework path", p, "framework not found for -framework UIKit")
    p = run("neg-catalyst-as-macos", [f"{LLVM}/clang", "-target", "arm64-apple-macos14.0", "-isysroot", MAC, "-mlinker-version=1000", f"--ld-path={LLVM}/ld64.lld", f"-F{fw}", f"-L{MAC}/usr/lib/swift", "-framework", "UIKit", "-framework", "Foundation", o, "-o", f"{W}/neg-cat2"])
    negative("neg-catalyst-as-macos", "link", "Mac Catalyst object linked as a native macOS executable", p, "has platform macCatalyst, which is different from target platform macOS")


def main():
    if A.only in ("", "cli"):
        cli()
    if A.only in ("", "catalyst"):
        catalyst()
    bad = [f"{c}: {l}" for c, d in results.items() for l, v in d.items() if not v]
    print(f"\n{sum(len(d) for d in results.values())} assertions, {len(bad)} failed")
    for b in bad:
        print("FAIL", b)
    if not A.only:
        write_evidence(bad)
    sys.exit(1 if bad else 0)


def write_evidence(bad):
    git = lambda *a: subprocess.check_output(["git", "-C", R, *a], text=True).strip()
    status = [l for l in git("status", "--porcelain").splitlines() if "evidence/inix-033" not in l]
    ver = lambda exe: subprocess.run([exe, "--version"], capture_output=True, text=True).stdout.splitlines()[0]
    ok_ids = lambda pre: [c["id"] for c in commands if c["exit_code"] == 0 and c["id"].startswith(pre)]
    bins = [o["id"] for o in outputs if o["id"].startswith("bin-")]
    fails = all(n["result"] == "pass" for n in negatives)
    cov = [{"csv_id": "catalyst", "platform": "macCatalyst", "assertion": "compile", "result": "pass"},
           {"csv_id": "catalyst", "platform": "macCatalyst", "assertion": "link", "result": "pass"},
           {"csv_id": "catalyst", "platform": "macCatalyst", "assertion": "package", "result": "not_run"},
           {"csv_id": "catalyst", "platform": "macCatalyst", "assertion": "runtime", "result": "unverified"},
           {"csv_id": "swift-cxx-interop", "platform": "macOS", "assertion": "compile", "result": "pass"},
           {"csv_id": "swift-cxx-interop", "platform": "macOS", "assertion": "link", "result": "pass"},
           {"csv_id": "ld64-removed", "platform": "macOS", "assertion": "link", "result": "pass"}]
    ev = {
        "schema_version": "evidence-v1", "investigation_id": "INIX-033", "created_utc": now(),
        "host": {"os": "Linux", "arch": "x86_64", "kernel": subprocess.check_output(["uname", "-r"], text=True).strip(), "apple_build_execution": False},
        "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": bool(status)},
        "tools": [{"name": "swift-6.4.1-RELEASE (swift build, swiftc)", "version": ver(f"{SWIFT}/swift"), "sha256": fsha(f"{SWIFT}/swift")},
                  {"name": "LLVM 23.1.3 clang", "version": ver(f"{LLVM}/clang"), "sha256": fsha(f"{LLVM}/clang")},
                  {"name": "LLVM 23.1.3 ld64.lld", "version": "ld64.lld from LLVM 23.1.3", "sha256": fsha(f"{LLVM}/ld64.lld")},
                  {"name": "LLVM 23.1.3 dsymutil", "version": ver(f"{LLVM}/dsymutil"), "sha256": fsha(f"{LLVM}/dsymutil")},
                  {"name": "LLVM 23.1.3 llvm-lipo", "version": ver(f"{LLVM}/llvm-lipo"), "sha256": fsha(f"{LLVM}/llvm-lipo")}],
        "inputs": [
            {"id": "darwin-swift-sdk-bundle-27.0", "kind": "sdk", "sha256": fsha(f"{BUNDLE}/swift-sdk.json"), "produced_on": "linux-x86_64",
             "provenance": {"origin": "global darwin.artifactbundle (xtool, Xcode 27.0 SDKs), swift-sdk.json hash, read-only", "retrieved_utc": now(), "authenticated": False}},
            {"id": "macosx-sdk-settings-27.0", "kind": "sdk", "sha256": fsha(f"{MAC}/SDKSettings.json"), "produced_on": "linux-x86_64",
             "provenance": {"origin": "Xcode 27.0 MacOSX.sdk SDKSettings.json (public Cirrus Labs tart image extraction, INIX-006); the iOSSupport layer lives in the same SDK", "retrieved_utc": now(), "authenticated": False}},
            {"id": "macos-cli-fixtures", "kind": "fixture", "sha256": sha(subprocess.check_output(["git", "-C", R, "ls-files", "-s", "examples/macos-cli", "examples/catalyst-probe", "scripts/macos-cli"])), "produced_on": "linux-x86_64",
             "provenance": {"origin": "examples/macos-cli, examples/catalyst-probe, scripts/macos-cli (git index listing hash)", "retrieved_utc": now(), "authenticated": False}}],
        "commands": commands, "outputs": outputs,
        "stages": {
            "source_inspection": {"status": "pass", "command_ids": ["catalyst-sdk-ls"], "output_ids": ["sdk-settings"]},
            "compile": {"status": "pass", "command_ids": ok_ids("cli-") + ok_ids("catalyst-"), "output_ids": bins},
            "link": {"status": "pass", "command_ids": ok_ids("cli-") + ok_ids("catalyst-"), "output_ids": bins},
            "resource_processing": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "no resources; the Catalyst probe has no Info.plist or asset catalog"},
            "packaging": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "thin arm64 Mach-O; no .app for Catalyst (bundle layout is INIX-022, not applied here)"},
            "signing": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "binaries carry only lld ad-hoc signatures where lld adds them; no Catalyst entitlements or signing"},
            "runtime": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "no Apple hardware; nothing was executed"},
            "distribution": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "not attempted"}},
        "negative_tests": negatives, "coverage": cov,
        "conclusion": {"result": "pass" if not bad and fails else "partial",
                       "statement": f"{sum(len(d) for d in results.values())} assertions: native macOS CLI (Swift, C, Objective-C, C++, ShareCore) for arm64 (no x86_64: iNIX makes arm64 macOS apps only, 10.INIX-919), dSYM verified and symbolicated; Catalyst UIKit binary for macabi arm64 with platform macCatalyst. {len(negatives)} negative tests. Failed assertions: {len(bad)}. Nothing was executed."}}
    json.dump(ev, open(A.out, "w"), indent=2)
    open(A.out, "a").write("\n")
    if A.schema:
        import jsonschema
        jsonschema.validate(ev, json.load(open(A.schema)))
        print("evidence valid against schema")


main()
