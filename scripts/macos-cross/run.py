#!/usr/bin/env python3
"""INIX-008: cross-compile C, Objective-C, AppKit and Swift macOS 27 executables on Linux with two toolchains.

  python3 -I scripts/macos-cross/run.py --data DATA --work WORK --repo REPO --out evidence.json [--schema S]

Toolchains ("xtool" = Swift SDK layout of xtool: swiftc + ld64.lld + extracted SDK; "osxcross" = OSXCross clang wrappers + cctools ld64).
Nothing is executed on Apple hardware; no output is ever run. All paths come from DATA (the iNIX .data folder).
"""
import argparse, hashlib, json, os, platform, subprocess, sys, time

ARCHS = {"arm64": "aarch64"}  # Mach-O name -> OSXCross prefix; no x86_64: iNIX makes arm64 macOS apps only (10.INIX-919)
LANGS = {  # id -> (source, frameworks, expected dylib substrings)
    "c": ("hello.c", [], ["libSystem"]),
    "objc": ("hello_foundation.m", ["Foundation"], ["libSystem", "Foundation.framework", "libobjc"]),
    "appkit": ("hello_appkit.m", ["AppKit", "Foundation"], ["libSystem", "AppKit.framework", "libobjc"]),
    "swift": ("hello.swift", ["AppKit", "Foundation"], ["libSystem", "AppKit.framework", "libswiftCore"]),
    "swiftfnd": ("hello_foundation.swift", ["Foundation"], ["libSystem", "Foundation.framework", "libswiftCore"]),
    "swiftsys27": ("hello_system27.swift", ["Foundation"], ["libSystem", "Foundation.framework", "libswiftCore", "libswiftSystem"]),  # System.Stat: macOS 27 API
}
SWIFT = ("swift", "swiftfnd", "swiftsys27")
sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
now = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

def main():
    ap = argparse.ArgumentParser()
    for n in ("data", "work", "repo", "out"): ap.add_argument("--" + n, required=True)
    ap.add_argument("--schema"); ap.add_argument("--sdk26", help="Xcode 26 MacOSX.sdk used only for the SDK 26 negative test"); a = ap.parse_args()
    D, W = a.data, a.work; src = os.path.join(a.repo, "scripts/macos-cross/src")
    SDK = f"{D}/downloads/sdk-extract-006/cltools/extract/Library/Developer/CommandLineTools/SDKs/MacOSX27.0.sdk"
    LLVM = f"{D}/downloads/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"
    SWROOT = f"{D}/downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr"
    XSDK = f"{D}/downloads/xcode-27-cirrus/sdks/MacOSX.platform/Developer/SDKs/MacOSX.sdk"  # Xcode 27.1 (27A9275) SDK: Swift cells compile its swiftinterface files
    OX = f"{D}/scratch/20261017-inix-008/osxcross-target/bin"
    XTOOL = f"{D}/downloads/xtool-1.22.2/squashfs-root/AppRun"
    env = dict(os.environ, LD_LIBRARY_PATH=f"{D}/downloads/swift-6.4.1/usr/lib/x86_64-linux-gnu", PATH=f"{OX}:{os.environ['PATH']}")
    os.makedirs(f"{W}/logs", exist_ok=True); os.makedirs(f"{W}/out", exist_ok=True)
    cmds, outs, cells = [], [], {}
    def run(cid, argv, **kw):
        t = now(); p = subprocess.run(argv, capture_output=True, text=True, env=env, timeout=600, **kw)
        log = (p.stdout + p.stderr).replace(D, "$DATA").replace(W, "$WORK").replace(a.repo, "$REPO")
        open(f"{W}/logs/{cid}.log", "w").write(log)
        cmds.append({"id": cid, "argv": [x.replace(D, "$DATA").replace(W, "$WORK").replace(a.repo, "$REPO") for x in argv], "exit_code": p.returncode,
                     "started_utc": t, "log_sha256": hashlib.sha256(log.encode()).hexdigest(), "log_sanitised": True})
        return p
    def output(oid, path):
        outs.append({"id": oid, "path": os.path.relpath(path, W), "sha256": sha(path)})
    clangflags = lambda tc, arch: (["-target", f"{arch}-apple-macos27.0", "-isysroot", SDK, "-mmacosx-version-min=27.0", "-mlinker-version=1000"] if tc == "xtool" else ["-mmacosx-version-min=27.0"])
    def cc(tc, arch):
        return [f"{LLVM}/clang", *clangflags(tc, arch), f"--ld-path={LLVM}/ld64.lld"] if tc == "xtool" else [f"{OX}/{ARCHS[arch]}-apple-darwin27-clang", *clangflags(tc, arch)]
    # Minimal Swift resource dir: the Linux toolchain's lib/swift minus CoreFoundation, dispatch, os, Block and the
    # corelibs shims, which would shadow the SDK's Darwin headers (symptom: CF_SWIFT_SENDABLE undefined). The Linux
    # SwiftShims modulemap is exposed as lib/swift/module.modulemap so the swiftinterface rebuild finds SwiftShims.
    RES = f"{W}/swift-res/lib/swift"; os.makedirs(RES, exist_ok=True)
    for e in os.listdir(f"{SWROOT}/lib/swift"):
        if e not in ("CoreFoundation", "Block", "dispatch", "os", "_FoundationCShims", "_foundation_unicode") and not os.path.lexists(f"{RES}/{e}"): os.symlink(f"{SWROOT}/lib/swift/{e}", f"{RES}/{e}")
    open(f"{RES}/module.modulemap", "w").write(open(f"{SWROOT}/lib/swift/shims/module.modulemap").read().replace('header "', 'header "shims/'))
    swiftc = lambda arch, sdk=XSDK, tgt="27.0", mc="": [f"{SWROOT}/bin/swiftc", "-target", f"{arch}-apple-macos{tgt}", "-sdk", sdk, "-resource-dir", RES, "-Xcc", "-isystem", "-Xcc", f"{SWROOT}/lib/swift/clang/include",
                           "-module-cache-path", f"{W}/mc{mc}-{arch}", "-Xcc", f"-fmodules-cache-path={W}/cmc{mc}-{arch}"]
    for tc in ("xtool", "osxcross"):
        for arch in ARCHS:
            for lang, (s, fw, want) in LANGS.items():
                cid = f"{tc}-{lang}-{arch}"; o = f"{W}/out/{cid}.o"; exe = f"{W}/out/{cid}"; fws = [x for f in fw for x in ("-framework", f)]
                if lang in SWIFT:
                    c = run(cid + "-compile", [*swiftc(arch), "-c", f"{src}/{s}", "-o", o])
                    if c.returncode == 0:  # Swift objects link against the Xcode SDK, whose usr/lib/swift holds the libswift*.tbd stubs
                        l = run(cid + "-link", [*cc(tc, arch), "-isysroot", XSDK, o, f"-L{XSDK}/usr/lib/swift", *fws, "-o", exe])
                else:
                    c = run(cid + "-compile", [*cc(tc, arch), "-c", f"{src}/{s}", "-o", o])
                    if c.returncode == 0: l = run(cid + "-link", [*cc(tc, arch), o, *fws, "-o", exe])
                cell = {"compile": c.returncode == 0, "link": False, "checks": {}}
                if c.returncode == 0: output(cid + "-obj", o)
                if c.returncode == 0 and l.returncode == 0 and os.path.exists(exe):
                    cell["link"] = True; output(cid, exe)
                    ro = run(cid + "-readobj", ["llvm-readobj", "--file-headers", "--macho-version-min", exe]).stdout
                    dl = run(cid + "-dylibs", ["llvm-objdump", "--macho", "--dylibs-used", exe]).stdout
                    chk = {"arch": "Mach-O arm64" in ro, "platform": "Platform: macos" in ro,
                           "minos": "Version: 27.0" in ro, "sdk": "SDK: 27.0" in ro,
                           "dylibs": all(w in dl for w in want)}
                    cell["checks"] = chk
                cells[cid] = cell
    # negative tests: each must fail
    neg = []
    for tc in ("xtool", "osxcross"):
        arch = "arm64"
        o = f"{W}/out/{tc}-c-{arch}.o"
        p = run(f"neg-{tc}-framework", [*cc(tc, arch), o, "-framework", "NoSuchFrameworkInINIX", "-o", f"{W}/out/neg-{tc}-fw"])
        neg.append((f"neg-{tc}-missing-framework", "link", f"{tc}: linking a framework absent from the SDK must fail", f"neg-{tc}-framework", "framework not found", p.returncode != 0))
        p = run(f"neg-{tc}-api", [*cc(tc, arch), "-c", f"{src}/bad_api.m", "-o", f"{W}/out/neg-{tc}-api.o"])
        neg.append((f"neg-{tc}-undeclared-api", "compile", f"{tc}: Objective-C source using a class that does not exist in the SDK must fail", f"neg-{tc}-api", "undeclared identifier", p.returncode != 0))
    bad = f"{src}/bad_system27.swift"
    p = run("neg-swift-api27-deploy26", [*swiftc("arm64", tgt="26.0"), "-c", bad, "-o", f"{W}/out/neg-swift-d26.o"])
    neg.append(("neg-swift-macos27-api-deploy26", "compile", "Swift: unguarded System.Stat (macOS 27 API) against the Xcode 27 SDK with a macOS 26.0 deployment target must fail", "neg-swift-api27-deploy26", "only available in macOS 27.0", p.returncode != 0 and "only available in macOS 27.0" in open(f"{W}/logs/neg-swift-api27-deploy26.log").read()))
    if a.sdk26:
        p = run("neg-swift-api27-sdk26", [*swiftc("arm64", sdk=a.sdk26, tgt="26.0", mc="26"), "-c", bad, "-o", f"{W}/out/neg-swift-s26.o"])
        neg.append(("neg-swift-macos27-api-sdk26", "compile", "Swift: unguarded System.Stat against the Xcode 26 MacOSX.sdk must fail", "neg-swift-api27-sdk26", "cannot find 'Stat' in scope", p.returncode != 0 and "cannot find 'Stat' in scope" in open(f"{W}/logs/neg-swift-api27-sdk26.log").read()))
    xt = run("xtool-sdk-build-clt", [XTOOL, "sdk", "build", SDK, f"{W}/xtool-sdk"])
    req = [c for k, c in cells.items() if "-arm64" in k]
    allok = lambda key: all(c[key] for c in req)
    checks_ok = all(all(c["checks"].values()) and c["checks"] for c in req)
    S = lambda ok, ids, why: {"status": "pass" if ok else "fail", "command_ids": ids if ok else [], "output_ids": [o["id"] for o in outs if o["id"] in ids or any(o["id"].startswith(i) for i in ids)] if ok else [], **({} if ok else {"reason": why})}
    cc_ids = [c["id"] for c in cmds if c["id"].endswith("-compile") and "arm64" in c["id"]]
    ln_ids = [c["id"] for c in cmds if c["id"].endswith(("-link", "-readobj", "-dylibs")) and "arm64" in c["id"]]
    objs = [o["id"] for o in outs if o["id"].endswith("-obj") and "arm64" in o["id"]]
    exes = [o["id"] for o in outs if o["id"].count("-") == 2 and "arm64" in o["id"]]
    na = lambda why: {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": why}
    def stage(ok, cids, oids, why):
        return {"status": "pass", "command_ids": cids, "output_ids": oids} if ok else {"status": "fail", "command_ids": [], "output_ids": [], "reason": why}
    def tool(name, argv, path):
        p = subprocess.run(argv, capture_output=True, text=True, env=env); return {"name": name, "version": (p.stdout or p.stderr).splitlines()[0].strip(), "sha256": sha(path)}
    inputs = [{"id": "macos-sdk-27.0", "kind": "sdk", "sha256": "3008c618d0deef60f91fa5426304418bacaedebef7a694c3d93536699d1cdd3f", "produced_on": "linux-x86_64",
               "provenance": {"origin": "INIX-006 extraction of CLTools_macOSNMOS_SDK.pkg (Apple software update catalogue); sha256 is the extracted SDK tree hash", "retrieved_utc": "2026-10-17T00:00:00Z", "authenticated": False,
                              "archive_sha256": "d55351824fd17742fd6e1e7a252fa1028698f32147ee48be9a6b75442bf30575"}},
              {"id": "osxcross-27d21e4", "kind": "toolchain", "sha256": sha(f"{D}/downloads/osxcross-27d21e4/tarballs/MacOSX27.0.sdk.tar.gz"), "produced_on": "linux-x86_64",
               "provenance": {"origin": "https://github.com/tpoechtrager/osxcross commit 27d21e4977c9751d01199c7a226a6faf494c3dd9; sha256 is the SDK tarball built from the INIX-006 SDK for OSXCross", "retrieved_utc": "2026-10-17T00:00:00Z", "authenticated": False}},
              {"id": "xcode-27.0-macosx-sdk", "kind": "sdk", "sha256": next(e["tree_sha256"] for e in json.load(open(f"{D}/downloads/xcode-27-cirrus/inspect.json")) if e["sdk"].startswith("MacOSX.platform")), "produced_on": "linux-x86_64",
               "provenance": {"origin": "Xcode 27.1 (27A9275) MacOSX.sdk extracted from the public Cirrus Labs tart image ghcr.io/cirruslabs/macos-tahoe-xcode; sha256 is the SDK tree hash from inspect.json, archive_sha256 the OCI manifest; Swift cells compile its swiftinterface files directly", "retrieved_utc": "2026-10-17T00:00:00Z", "authenticated": False,
                              "archive_sha256": sha(f"{D}/downloads/xcode-27-cirrus/manifest.json")}}]
    ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-008", "created_utc": now(),
          "host": {"os": "Linux", "arch": "x86_64", "kernel": platform.release(), "apple_build_execution": False},
          "source": {"repository": "DynacomSolutions/iNIX", "revision": subprocess.run(["git", "-C", a.repo, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip(),
                     "dirty": bool(subprocess.run(["git", "-C", a.repo, "status", "--porcelain"], capture_output=True, text=True).stdout.strip())},
          "tools": [tool("clang-llvm-23.1.3", [f"{LLVM}/clang", "--version"], f"{LLVM}/clang"), tool("ld64.lld-23.1.3", [f"{LLVM}/ld64.lld", "--version"], f"{LLVM}/ld64.lld"),
                    tool("swiftc-6.4.1", [f"{SWROOT}/bin/swiftc", "--version"], f"{SWROOT}/bin/swiftc"), tool("xtool-1.22.2", [XTOOL, "--version"], f"{D}/downloads/xtool-1.22.2/xtool-x86_64.AppImage"),
                    tool("osxcross-clang-wrapper", [f"{OX}/aarch64-apple-darwin27-clang", "--version"], os.path.realpath(f"{OX}/aarch64-apple-darwin27-clang")),
                    tool("osxcross-ld64", [f"{OX}/aarch64-apple-darwin27-ld", "-v"], os.path.realpath(f"{OX}/aarch64-apple-darwin27-ld")),
                    tool("llvm-readobj-22", ["llvm-readobj", "--version"], "/usr/bin/llvm-readobj")],
          "inputs": inputs, "commands": cmds, "outputs": outs,
          "stages": {"source_inspection": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "this investigation builds; no source-only claim is made"},
                     "compile": stage(allok("compile"), cc_ids, objs, "at least one required arm64 cell failed to compile"),
                     "link": stage(allok("link") and checks_ok, ln_ids, exes, "at least one required arm64 cell failed to link or failed Mach-O inspection"),
                     "resource_processing": na("executables only; no asset catalogues, storyboards or models"),
                     "packaging": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "no .app bundle assembled in this investigation"},
                     "signing": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "no signing attempted; linker output is unsigned"},
                     "runtime": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "no Apple device or hardware host available; no output was executed"},
                     "distribution": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "no distribution identity or service used"}},
          "negative_tests": [{"id": i, "stage": st, "description": d, "command_id": c, "expected_failure": e, "result": "pass" if ok else "fail"} for i, st, d, c, e, ok in neg],
          "coverage": [], "conclusion": {"result": "partial", "statement": ""}}
    ev["cells"] = None; del ev["cells"]
    failed = sorted(k for k, c in cells.items() if not (c["compile"] and c["link"] and all(c["checks"].values()) and c["checks"]))
    ev["conclusion"]["statement"] = ("Compile, link and Mach-O inspection (arch, LC_BUILD_VERSION macos minos/sdk 27.0, linked dylibs) per cell; arm64 only (iNIX makes no x86_64 macOS output, 10.INIX-919). "
        f"Cells not fully passing: {', '.join(failed) or 'none'}. xtool sdk build on the extracted SDK exit code {xt.returncode} (it needs Xcode.xip or Xcode.app). "
        "Swift cells use the stable (Xcode 27.1 image) SDKs swiftinterface files with no Xcode 26 resource directory. Nothing was executed: runtime, signing, packaging and distribution are not demonstrated.")
    json.dump(ev, open(a.out, "w"), indent=1); open(a.out, "a").write("\n")
    json.dump(cells, open(f"{W}/cells.json", "w"), indent=1)
    if a.schema:
        import jsonschema; jsonschema.Draft202012Validator(json.load(open(a.schema))).validate(ev); print("schema ok")
    print(json.dumps({k: [c["compile"], c["link"], c["checks"]] for k, c in cells.items()}, indent=0))
    print("negatives:", [(n[0], n[5]) for n in neg])
    sys.exit(0)

if __name__ == "__main__": main()
