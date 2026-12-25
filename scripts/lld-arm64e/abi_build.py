#!/usr/bin/env python3
"""7.INIX-429: link the arm64e fixtures with the patched ld64.lld for the ptrauth ABI version rule and the Swift crash bisect.

  python3 -I scripts/lld-arm64e/abi_build.py --downloads DIR --lld PATCHED_LD64_LLD --out DIR

OUT/variants.json lists every output kind and platform with its linker arguments; OUT/lld/NAME is the lld-linked image (absent where lld refuses, with the reason in
OUT/lld-errors.txt). The Mac side (scripts/signing/vm_arm64e_pac.sh) links the same object with Apple ld per entry and compares `otool -hv` (USR00 is ptrauth ABI version 0, USR01 is 1).
OUT/swb-*.o are the Swift bisect objects (scripts/lld-arm64e/swbisect), linked by both linkers on the Mac and run there.
"""
import argparse, json, os, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check

HERE = os.path.dirname(os.path.abspath(__file__))
# name: (Mac sdk key, Linux SDK dir, ld -platform_version name, minimum OS, extra linker arguments, Apple ld only, clang target of its object)
# Objects are built per platform (lld rejects an object of another platform).
VARIANTS = {
    "exe-macos11": ("macosx", "MacOSX", "macos", "11.0", [], False, "macos26.0"),
    "exe-macos14": ("macosx", "MacOSX", "macos", "14.0", [], False, "macos26.0"),
    "bundle-macos": ("macosx", "MacOSX", "macos", "26.0", ["-bundle"], False, "macos26.0"),
    "exe-catalyst": ("macosx", "MacOSX", "mac-catalyst", "26.0", [], False, "ios26.0-macabi"),
    "exe-ios": ("iphoneos", "iPhoneOS", "ios", "26.0", [], False, "ios26.0"),
    "exe-tvos": ("appletvos", "AppleTVOS", "tvos", "26.0", [], False, "tvos26.0"),
    "exe-xros": ("xros", "XROS", "xros", "26.0", [], False, "xros26.0"),
    "kext-macos": ("macosx", "MacOSX", "macos", "26.0", ["-kext"], True, "macos26.0"),
    "preload-macos": ("macosx", "MacOSX", "macos", "26.0", ["-preload"], True, "macos26.0"),
}
SWIFT = ["s1_print", "s2_final", "s3_vtable", "s4_witness", "s5_closure", "s6_objc"]


def main():
    ap = argparse.ArgumentParser()
    for n in ("downloads", "lld", "out"): ap.add_argument("--" + n, required=True)
    a = ap.parse_args()
    sdks = f"{a.downloads}/xcode-27-cirrus/sdks"; os.makedirs(f"{a.out}/lld", exist_ok=True); errs = []
    meta = []
    os.makedirs(f"{a.out}/objs", exist_ok=True)
    for name, (key, sdk, plat, mn, extra, apple_only, tgt) in VARIANTS.items():
        sdkp = f"{sdks}/{sdk}.platform/Developer/SDKs/{sdk}.sdk"
        obj = f"{a.out}/objs/pac-{tgt}.o"  # shared by variants of one platform; the Mac side links this one too
        if not os.path.exists(obj):
            subprocess.run([f"{a.downloads}/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin/clang", "-target", f"arm64e-apple-{tgt}", "-isysroot", sdkp, "-c", f"{HERE}/pac.m", "-o", obj], check=True)
        meta.append({"name": name, "sdk": key, "platform": plat, "min": mn, "extra": extra, "apple_only": apple_only, "obj": f"pac-{tgt}.o"})
        if apple_only: continue
        argv = [a.lld, "-arch", "arm64e", "-platform_version", plat, mn, "27.0", "-syslibroot", sdkp, "-lSystem", "-framework", "Foundation", *extra, obj, "-o", f"{a.out}/lld/{name}"]
        p = subprocess.run(argv, capture_output=True, text=True)
        if p.returncode: errs.append(f"{name}: {p.stderr.strip()}"); print("lld refuses", name)
        else: print("linked", name)
    open(f"{a.out}/lld-errors.txt", "w").write("\n".join(errs) + "\n")
    json.dump(meta, open(f"{a.out}/variants.json", "w"), indent=1)
    llvm_dl = a.downloads; sw = f"{llvm_dl}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr"; res = check.swift_resource_dir(sw, f"{a.out}/swift-res")
    sdkp = f"{sdks}/MacOSX.platform/Developer/SDKs/MacOSX.sdk"
    for n in SWIFT:
        o = f"{a.out}/swb-{n}.o"
        subprocess.run([f"{sw}/bin/swiftc", "-target", "arm64e-apple-macos26.0", "-sdk", sdkp, "-resource-dir", res, "-Xcc", "-isystem", "-Xcc", f"{sw}/lib/swift/clang/include",
                        "-module-cache-path", f"{a.out}/mc", "-Xcc", f"-fmodules-cache-path={a.out}/cmc", "-c", f"{HERE}/swbisect/{n}.swift", "-o", o], check=True,
                       env=dict(os.environ, LD_LIBRARY_PATH=f"{llvm_dl}/swift-6.4.1/usr/lib/x86_64-linux-gnu"))
        subprocess.run([a.lld, "-arch", "arm64e", "-platform_version", "macos", "26.0", "27.0", "-syslibroot", sdkp, "-lSystem", "-framework", "Foundation", f"-L{sdkp}/usr/lib/swift", o, "-o", f"{a.out}/lld/swb-{n}"], check=True)
        print("linked", n)


if __name__ == "__main__":
    main()
