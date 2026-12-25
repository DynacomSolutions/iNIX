#!/usr/bin/env python3
"""7.INIX-206: build the pointer-authentication fixtures (pac.m, pac.swift) as arm64e objects and link them with the patched ld64.lld.

  python3 -I scripts/lld-arm64e/pac_build.py --downloads DIR --lld PATCHED_LD64_LLD --out DIR

Per platform (macos, ios, iossim; no Swift for iossim): OUT/objs/{pac,pacsw}-PLAT.o, and OUT/lld/{pac,pacsw}-PLAT.{exe,dylib}. The Mac side (scripts/signing/vm_arm64e_pac.sh) links the same objects with Apple ld
using the same arguments, so only the linker differs. Objects target OS 26.0 (what the runner's Xcode 26.0 SDKs accept); lld links against the Xcode 27 SDK (sdk version 27.0).
"""
import argparse, os, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check

HERE = os.path.dirname(os.path.abspath(__file__))
# name: (SDK dir, clang target suffix, ld -platform_version name, swift target suffix)
PLATS = {"macos": ("MacOSX", "macos26.0", "macos", "macos26.0"), "ios": ("iPhoneOS", "ios26.0", "ios", "ios26.0"), "iossim": ("iPhoneSimulator", "ios26.0-simulator", "ios-simulator", "ios26.0-simulator")}
KINDS = {"exe": [], "dylib": ["-dylib", "-install_name", "@rpath/libpac.dylib"]}


def ld_args(plat, sdkp, kind, sdkver):
    """The linker arguments both linkers get (Mac: sdk path and sdk version differ)."""
    return ["-arch", "arm64e", "-platform_version", PLATS[plat][2], "26.0", sdkver, "-syslibroot", sdkp, "-lSystem", "-framework", "Foundation", f"-L{sdkp}/usr/lib/swift", *KINDS[kind]]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--downloads", required=True); ap.add_argument("--lld", required=True); ap.add_argument("--out", required=True)
    a = ap.parse_args()
    llvm = f"{a.downloads}/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"; sdks = f"{a.downloads}/xcode-27-cirrus/sdks"
    sw = f"{a.downloads}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr"; res = check.swift_resource_dir(sw, f"{a.out}/swift-res")
    for d in ("objs", "lld"): os.makedirs(f"{a.out}/{d}", exist_ok=True)
    for plat, (sdk, tgt, _, stgt) in PLATS.items():
        sdkp = f"{sdks}/{sdk}.platform/Developer/SDKs/{sdk}.sdk"
        objs = {"pac": [f"{llvm}/clang", "-target", f"arm64e-apple-{tgt}", "-isysroot", sdkp, "-c", f"{HERE}/pac.m"],
                "pacsw": [f"{sw}/bin/swiftc", "-target", f"arm64e-apple-{stgt}", "-sdk", sdkp, "-resource-dir", res, "-Xcc", "-isystem", "-Xcc", f"{sw}/lib/swift/clang/include",
                          "-module-cache-path", f"{a.out}/mc-{plat}", "-Xcc", f"-fmodules-cache-path={a.out}/cmc-{plat}", "-c", f"{HERE}/pac.swift"]}
        if plat == "iossim": del objs["pacsw"]  # the iOS 27 simulator SDK ships no arm64e swiftinterface: swiftc cannot load the standard library
        for name, argv in objs.items():
            o = f"{a.out}/objs/{name}-{plat}.o"
            subprocess.run(argv + ["-o", o], check=True, env=dict(os.environ, LD_LIBRARY_PATH=f"{a.downloads}/swift-6.4.1/usr/lib/x86_64-linux-gnu"))
            for kind in KINDS:
                out = f"{a.out}/lld/{name}-{plat}.{kind}"
                subprocess.run([a.lld, *ld_args(plat, sdkp, kind, "27.0"), o, "-o", out], check=True)
                print("linked", out)


if __name__ == "__main__":
    main()
