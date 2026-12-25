#!/usr/bin/env python3 -I
"""INIX-023: cross-build examples/shared-core (library ShareCore) on x86-64 Linux. Nothing is executed.

  systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M \
    nice -n 10 ionice -c3 python3 -I scripts/coverage/cross_build.py --downloads DIR --work DIR --out results.json

macOS arm64, iOS device and iOS simulator: native SwiftPM with the global darwin.artifactbundle (read-only; no `xtool sdk install`).
tvOS, watchOS, visionOS: direct swiftc over the Xcode 27.0 SDKs with the minimal resource dir from scripts/tvos/run.py.
Prints and writes {build id: {exit_code, log_sha256, artefact}} for coverage.json.
"""
import argparse, glob, hashlib, json, os, shutil, subprocess

SPM = {  # id -> (platform key, swift-sdk triple)
    "spm-macos-arm64": ("macOS", "arm64-apple-macosx"),
    "spm-ios-arm64": ("iOS", "arm64-apple-ios"),
    "spm-ios-sim-arm64": ("iOSSimulator", "arm64-apple-ios-simulator"),
}
DIRECT = {  # id -> (platform key, triple, SDK dir name)
    "swiftc-tvos-arm64": ("tvOS", "arm64-apple-tvos17.0", "AppleTVOS"),
    "swiftc-watchos-arm64": ("watchOS", "arm64_32-apple-watchos10.0", "WatchOS"),
    "swiftc-visionos-arm64": ("visionOS", "arm64-apple-xros1.0", "XROS"),
}


def main():
    ap = argparse.ArgumentParser()
    for n in ("downloads", "work", "repo", "out"):
        ap.add_argument("--" + n, required=True)
    a = ap.parse_args()
    DL, W, REPO = (os.path.abspath(x) for x in (a.downloads, a.work, a.repo))
    SW = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr"
    pkg = f"{REPO}/examples/shared-core"
    env = {k: v for k, v in os.environ.items() if k != "LD_LIBRARY_PATH"}
    env["PATH"] = f"{SW}/bin:" + env["PATH"]
    shutil.rmtree(W, ignore_errors=True)
    os.makedirs(f"{W}/logs")
    res = {}

    def run(cid, argv, cwd=None):
        p = subprocess.run(argv, capture_output=True, text=True, env=env, cwd=cwd, timeout=1800)
        log = (p.stdout + p.stderr).replace(W, "$WORK").replace(DL, "$DOWNLOADS").replace(REPO, "$REPO")
        open(f"{W}/logs/{cid}.log", "w").write(log)
        res[cid] = {"argv": [x.replace(W, "$WORK").replace(DL, "$DOWNLOADS").replace(REPO, "$REPO") for x in argv],
                    "exit_code": p.returncode, "log_sha256": hashlib.sha256(log.encode()).hexdigest()}
        print(f"{cid}: exit {p.returncode}", flush=True)
        return p.returncode

    # Minimal Swift resource dir (as INIX-008/009): Linux lib/swift minus shims that shadow the SDK headers.
    # Its clang/include also replaces the bundle's usr/lib/clang/17/include, which was absent on 2026-10-17
    # (every `import Foundation` then fails with found_incompatible_headers__check_search_paths).
    RES = f"{W}/swift-res/lib/swift"
    os.makedirs(RES)
    for e in os.listdir(f"{SW}/lib/swift"):
        if e not in ("CoreFoundation", "Block", "dispatch", "os", "_FoundationCShims", "_foundation_unicode"):
            os.symlink(f"{SW}/lib/swift/{e}", f"{RES}/{e}")
    open(f"{RES}/module.modulemap", "w").write(open(f"{SW}/lib/swift/shims/module.modulemap").read().replace('header "', 'header "shims/'))
    for cid, (_, sdk) in SPM.items():
        # The last -resource-dir wins, so this overrides the one SwiftPM takes from the SDK bundle.
        rc = run(cid, ["swift", "build", "--swift-sdk", sdk, "--build-system", "native", "--scratch-path", f"{W}/b-{cid}",
                       "-Xswiftc", "-resource-dir", "-Xswiftc", RES], cwd=pkg)
        objs = glob.glob(f"{W}/b-{cid}/**/ShareCore.build/*.o", recursive=True)
        res[cid]["objects"] = len(objs)

    srcs = sorted(glob.glob(f"{pkg}/Sources/ShareCore/*.swift"))
    for cid, (_, triple, sdkn) in DIRECT.items():
        sdk = f"{DL}/xcode-27-cirrus/sdks/{sdkn}.platform/Developer/SDKs/{sdkn}.sdk"
        out = f"{W}/out-{cid}"
        os.makedirs(out)
        rc = run(cid, [f"{SW}/bin/swiftc", "-target", triple, "-sdk", sdk, "-resource-dir", RES,
                       "-Xcc", "-isystem", "-Xcc", f"{SW}/lib/swift/clang/include",
                       "-module-cache-path", f"{W}/mc-{cid}", "-Xcc", f"-fmodules-cache-path={W}/cmc-{cid}",
                       "-swift-version", "6", "-parse-as-library", "-module-name", "ShareCore", "-wmo",
                       "-emit-module", "-emit-module-path", f"{out}/ShareCore.swiftmodule", "-c", *srcs, "-o", f"{out}/ShareCore.o"])
        res[cid]["objects"] = len(glob.glob(f"{out}/*.o"))
    json.dump(res, open(a.out, "w"), indent=2)


main()
