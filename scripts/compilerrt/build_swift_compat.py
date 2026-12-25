#!/usr/bin/env python3 -I
"""INIX-090: build the Swift back-deployment libraries (libswiftCompatibility*.a) for the Darwin platforms on Linux.

  build_swift_compat.py --data DATA --work WORK [--jobs 16]
  build_swift_compat.py --self-test

The libraries are plain C++ translation units under stdlib/toolchain/Compatibility* of swiftlang/swift (pinned in pins.env),
so each one is compiled directly with the Swift toolchain clang against the Xcode 27.0 SDKs instead of running the whole
Swift CMake build. Sources, defines, the incorporated Threading objects and the per-platform deployment minima follow the
CMakeLists.txt files of those directories and COMPATIBILITY_MINIMUM_DEPLOYMENT_VERSION_* in swift/CMakeLists.txt.
Output: WORK/install/usr/lib/swift/<platform>/libswiftCompatibility*.a (fat), where swift-driver looks
(Toolchain+LinkerSupport.swift addArgsForBackDeployLib: <runtimeResourcePath>/<platformName>/lib<name>.a).
LLVM headers (llvm/Config/llvm-config.h, abi-breaking.h) come from a configure-only run of llvm-project (no LLVM build).
"""
import argparse, concurrent.futures as cf, os, subprocess, sys, tempfile

TC = "stdlib/toolchain"
# name -> (sources relative to swift/, extra defines, directories added with -I)
LIBS = {
    "swiftCompatibility50": ([f"{TC}/Compatibility50/{f}" for f in ("ProtocolConformance.cpp", "Overrides.cpp")], ["SWIFT_THREADING_IS_COMPATIBILITY_LIBRARY"], []),
    "swiftCompatibility51": ([f"{TC}/Compatibility51/{f}" for f in ("Overrides.cpp", "ProtocolConformance.cpp")], ["SWIFT_THREADING_IS_COMPATIBILITY_LIBRARY"], []),
    "swiftCompatibility56": ([f"{TC}/Compatibility56/{f}" for f in ("Overrides.cpp", "Concurrency/Task.cpp", "Concurrency/TaskLocal.cpp", "Concurrency/TaskStatus.cpp",
                              "Concurrency/Error.cpp", "Concurrency/Actor.cpp", "Concurrency/AsyncLet.cpp", "Concurrency/ThreadSanitizer.cpp", "Concurrency/TaskAlloc.cpp",
                              "Concurrency/MutexPThread.cpp", "Runtime/Exclusivity.cpp")],
                             ["SWIFT_COMPATIBILITY56", "__STDC_WANT_LIB_EXT1__=1", "SWIFT_THREADING_IS_COMPATIBILITY_LIBRARY"], [f"{TC}/Compatibility56", f"{TC}/Compatibility56/include", "stdlib"]),
    "swiftCompatibilityConcurrency": ([f"{TC}/CompatibilityConcurrency/CompatibilityConcurrency.cpp"], ["SWIFT_THREADING_IS_COMPATIBILITY_LIBRARY"], []),
    "swiftCompatibilityDynamicReplacements": ([f"{TC}/CompatibilityDynamicReplacements/DynamicReplaceable.cpp"], ["SWIFT_THREADING_IS_COMPATIBILITY_LIBRARY"], []),
    "swiftCompatibilityPacks": ([f"{TC}/CompatibilityPacks/Metadata.cpp"], ["SWIFT_COMPATIBILITY_PACKS", "__STDC_WANT_LIB_EXT1__=1"], [f"{TC}/CompatibilityPacks", f"{TC}/CompatibilityPacks/include", "stdlib"]),
}
THREADING = [f"lib/Threading/{f}" for f in ("C11.cpp", "Linux.cpp", "Pthreads.cpp", "WindowsThreading.cpp")]
MIN = {"macos": "10.9", "ios": "7.0", "tvos": "9.0", "watchos": "2.0", "xros": "1.0"}
# platform dir -> (clang OS in triple, minimum key, simulator, archs, libs skipped for arm64 slices)
# swift/stdlib/toolchain/Compatibility50 and 51 CMakeLists: no 64-bit watchOS device back-deployment.
PLATFORMS = {
    "macosx": ("macos", "macos", False, ["arm64", "arm64e"]),   # 10.INIX-940, 10.INIX-942: no x86_64 slices on any platform
    "iphoneos": ("ios", "ios", False, ["arm64", "arm64e"]),
    "iphonesimulator": ("ios", "ios", True, ["arm64"]),
    "appletvos": ("tvos", "tvos", False, ["arm64"]),
    "appletvsimulator": ("tvos", "tvos", True, ["arm64"]),
    "watchos": ("watchos", "watchos", False, ["arm64_32", "arm64"]),
    "watchsimulator": ("watchos", "watchos", True, ["arm64"]),
    "xros": ("xros", "xros", False, ["arm64"]),
    "xrsimulator": ("xros", "xros", True, ["arm64"]),
}
SDKDIR = {"macosx": "MacOSX", "iphoneos": "iPhoneOS", "iphonesimulator": "iPhoneSimulator", "appletvos": "AppleTVOS", "appletvsimulator": "AppleTVSimulator",
          "watchos": "WatchOS", "watchsimulator": "WatchSimulator", "xros": "XROS", "xrsimulator": "XRSimulator"}


def libs_for(platform, arch):
    """Library names to build for one platform slice (mirrors the arm64 watchOS exclusion and get_compatibility_libs)."""
    names = list(LIBS)
    if platform == "watchos" and arch in ("arm64", "arm64e"):
        names = [n for n in names if n not in ("swiftCompatibility50", "swiftCompatibility51")]
    return names


def triple(platform, arch):
    os_, key, sim, _ = PLATFORMS[platform]
    return f"{arch}-apple-{os_}{MIN[key]}" + ("-simulator" if sim else "")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data"); ap.add_argument("--work"); ap.add_argument("--jobs", type=int, default=16); ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        assert libs_for("watchos", "arm64") == ["swiftCompatibility56", "swiftCompatibilityConcurrency", "swiftCompatibilityDynamicReplacements", "swiftCompatibilityPacks"]
        assert "swiftCompatibility50" in libs_for("watchos", "arm64_32") and triple("iphonesimulator", "arm64") == "arm64-apple-ios7.0-simulator"
        print("self-test ok"); return
    D, W = a.data, os.path.abspath(a.work)
    SW = f"{D}/downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr"; LLVMBIN = f"{D}/downloads/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib")); import downloads
    downloads.ensure(f"{D}/downloads", ["swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr", "llvm-23.1.3/LLVM-23.1.3-Linux-X64", "xcode-27-cirrus/sdks"])  # 10.INIX-946: fetch any missing entry from INIX_DOWNLOADS_HOST
    SRC, LLVM = f"{W}/src/swift", f"{W}/src/llvm-project"
    pins = dict(l.strip().split("=", 1) for l in open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "pins.env")) if "=" in l and not l.startswith("#"))
    if subprocess.check_output(["git", "-C", SRC, "rev-parse", "HEAD"], text=True).strip() != pins["SWIFT_COMMIT"]:
        sys.exit(f"{SRC} is not at {pins['SWIFT_COMMIT']}")
    hdr = f"{W}/llvm-hdr/include"
    if not os.path.isfile(f"{hdr}/llvm/Config/llvm-config.h"):
        subprocess.check_call(["cmake", "-G", "Ninja", "-S", f"{LLVM}/llvm", "-B", f"{W}/llvm-hdr", "-DCMAKE_BUILD_TYPE=Release", "-DLLVM_TARGETS_TO_BUILD=AArch64", "-DLLVM_INCLUDE_TESTS=OFF", "-DLLVM_INCLUDE_BENCHMARKS=OFF",
                               "-DLLVM_INCLUDE_EXAMPLES=OFF", f"-DCMAKE_C_COMPILER={SW}/bin/clang", f"-DCMAKE_CXX_COMPILER={SW}/bin/clang++"], stdout=subprocess.DEVNULL)
    gen = f"{W}/swift-gen"  # CMakeConfig.h.in with the version substituted
    os.makedirs(f"{gen}/swift/Runtime", exist_ok=True)
    ver = pins["SWIFT_TAG"].split("-")[1]  # swift-6.4.1-RELEASE
    open(f"{gen}/swift/Runtime/CMakeConfig.h", "w").write(open(f"{SRC}/include/swift/Runtime/CMakeConfig.h.in").read().replace("@SWIFT_VERSION_MAJOR@", ver.split(".")[0]).replace("@SWIFT_VERSION_MINOR@", ver.split(".")[1]))
    obj = f"{W}/compat-obj"; out = f"{W}/install/usr/lib/swift"
    jobs = []  # (argv, outfile)
    for plat, (os_, key, sim, archs) in PLATFORMS.items():
        sdk = f"{D}/downloads/xcode-27-cirrus/sdks/{SDKDIR[plat]}.platform/Developer/SDKs/{SDKDIR[plat]}.sdk"
        for arch in archs:
            for lib in ["threading", *libs_for(plat, arch)]:
                srcs, defs, incs = ([f"{SRC}/{s}" for s in THREADING], ["SWIFT_THREADING_IS_COMPATIBILITY_LIBRARY"], []) if lib == "threading" else ([f"{SRC}/{s}" for s in LIBS[lib][0]], LIBS[lib][1], LIBS[lib][2])
                for s in srcs:
                    o = f"{obj}/{plat}/{arch}/{lib}/{os.path.relpath(s, SRC).replace('/', '_')}.o"
                    argv = [f"{SW}/bin/clang++", f"--target={triple(plat, arch)}", "-isysroot", sdk, "-mlinker-version=1000", "-std=c++17", "-O2", "-g0", "-fno-exceptions", "-fno-rtti", "-fblocks",
                            "-fvisibility=hidden", "-fvisibility-inlines-hidden", "-Wno-#warnings", "-w", "-DSWIFT_COMPATIBILITY_LIBRARY=1", "-DLLVM_DISABLE_ABI_BREAKING_CHECKS_ENFORCING=1", *[f"-D{d}" for d in defs],
                            f"-I{SRC}/include", f"-I{SRC}/stdlib/public/SwiftShims", f"-I{SRC}/stdlib/public/runtime", f"-I{LLVM}/llvm/include", f"-I{hdr}", f"-I{gen}", *[f"-I{SRC}/{i}" for i in incs], "-c", s, "-o", o]
                    jobs.append((argv, o))
    def run(j):
        os.makedirs(os.path.dirname(j[1]), exist_ok=True)
        p = subprocess.run(j[0], capture_output=True, text=True)
        return j[1], p.returncode, p.stderr
    failed = 0
    with cf.ThreadPoolExecutor(a.jobs) as ex:
        for o, rc, err in ex.map(run, jobs):
            if rc: failed += 1; print(f"FAIL {os.path.relpath(o, obj)}\n{err[:1500]}", file=sys.stderr)
    if failed: sys.exit(f"{failed} of {len(jobs)} compiles failed")
    print(f"{len(jobs)} objects compiled")
    # archive per (platform, arch, lib) with the Threading objects, then lipo the archs together
    for plat, (_, _, _, archs) in PLATFORMS.items():
        os.makedirs(f"{out}/{plat}", exist_ok=True)
        for lib in LIBS:
            slices = []
            for arch in archs:
                if lib not in libs_for(plat, arch): continue
                objs = sorted(os.path.join(r, f) for d in (lib, "threading") for r, _, fs in os.walk(f"{obj}/{plat}/{arch}/{d}") for f in fs)
                ar = f"{obj}/{plat}/{arch}/{lib}.a"
                if os.path.exists(ar): os.remove(ar)
                subprocess.check_call([f"{LLVMBIN}/llvm-libtool-darwin", "-static", "-o", ar, *objs]); slices.append(ar)
            if slices:
                dst = f"{out}/{plat}/lib{lib}.a"
                if os.path.exists(dst): os.remove(dst)
                subprocess.check_call([f"{LLVMBIN}/llvm-lipo", "-create", "-output", dst, *slices])
    print("installed to", out)

if __name__ == "__main__":
    main()
