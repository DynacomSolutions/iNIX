#!/usr/bin/env python3 -I
"""Assertions for test bundles and the app that hosts them (INIX-128). Python standard library only.

  python3 -I scripts/xctest/verify.py BUNDLE.xctest --platform iphoneos --kind xctest|swifttesting|uitest [--minos 17.0] [--sdk 27.0]
  python3 -I scripts/xctest/verify.py HOST.app --platform iphoneos --host [--minos 17.0] [--sdk 27.0]

A .xctest must be Info.plist CFBundlePackageType BNDL, a Mach-O bundle (MH_BUNDLE) for arm64 with the platform, minos and sdk of its target, linked against
the test frameworks of its kind through @rpath (the host or the platform developer folder supplies them at run time, so none may be embedded).
A host app must pass the INIX-022 checker with every test bundle inside PlugIns. Nothing is executed.
"""
import argparse, os, plistlib, re, struct, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "bundle"))
from check import check
from common import PLATFORMS, layout, macho

MH_BUNDLE, ARM64, ARM64_32 = 8, 0x0100000C, 0x0200000C
CPUNAME = {ARM64: "arm64", ARM64_32: "arm64_32"}
# kind -> frameworks the bundle must link through @rpath, and (swift) dylibs it must link
NEEDS = {"xctest": (("XCTest",), ("libXCTestSwiftSupport.dylib",)), "swifttesting": (("Testing", "XCTest"), ("libXCTestSwiftSupport.dylib",)),
         "uitest": (("XCTest", "XCUIAutomation"), ("libXCTestSwiftSupport.dylib",))}


def verify_test_bundle(path, platform, kind, minos="17.0", sdk="27.0", cpu=ARM64):
    res = {}
    ok = lambda label, cond: res.__setitem__(label, bool(cond))
    ok("bundle name ends in .xctest", path.rstrip("/").endswith(".xctest"))
    for k, v in check(path, platform=platform, kind="xctest", strict_macho=False).items():
        res["INIX-022 " + k] = v
    L = layout(platform, "xctest")
    try:
        info = plistlib.load(open(os.path.join(path, L["info"]), "rb"))
    except OSError:
        ok("Info.plist readable", False); return res
    ok("CFBundlePackageType is BNDL", info.get("CFBundlePackageType") == "BNDL")
    ok(f"CFBundleSupportedPlatforms is [{PLATFORMS[platform][0]}]", info.get("CFBundleSupportedPlatforms") == [PLATFORMS[platform][0]])
    exe = os.path.join(path, L["exe_dir"], str(info.get("CFBundleExecutable", "\0")))
    mo = macho(exe) if os.path.isfile(exe) else None
    ok("executable is Mach-O", mo is not None)
    if mo is None:
        return res
    ok("Mach-O file type is MH_BUNDLE", mo["filetype"] == MH_BUNDLE)
    ok(f"Mach-O cpu is {CPUNAME.get(cpu, hex(cpu))}", struct.unpack_from("<I", open(exe, "rb").read(8), 4)[0] == cpu)
    ok(f"LC_BUILD_VERSION platform {platform}", mo["platform"] == PLATFORMS[platform][2])
    ok(f"LC_BUILD_VERSION minos {minos}", mo["minos"] == minos)
    ok(f"LC_BUILD_VERSION sdk {sdk}", mo["sdk"] == sdk)
    ok(f"Info.plist minimum OS equals minos {minos}", info.get("LSMinimumSystemVersion" if PLATFORMS[platform][3] else "MinimumOSVersion") == minos)
    frameworks, dylibs = NEEDS[kind]
    for fw in frameworks:
        ok(f"links {fw}.framework through @rpath", any(re.fullmatch(rf"@rpath/{fw}\.framework/(Versions/\w+/)?{fw}", d) for d in mo["deps"]))
    for d in dylibs:
        ok(f"links {d} through @rpath", f"@rpath/{d}" in mo["deps"])
    ok("no test framework embedded in the bundle", not any(re.match(r"(XC|Testing|_Testing)", n) for dp, dn, fn in os.walk(path) for n in dn if n.endswith(".framework")))
    return res


def verify_host(app, platform, minos="17.0", sdk="27.0", cpu=ARM64):
    res = {f"INIX-022 {k}": v for k, v in check(app, platform=platform).items()}
    L = layout(platform, "app")
    plug = os.path.join(app, L["plugins"])
    tests = sorted(x for x in os.listdir(plug) if x.endswith(".xctest")) if os.path.isdir(plug) else []
    res[f"{L['plugins']} holds test bundles"] = bool(tests)
    kinds = {"UnitTests": "xctest", "SwiftTests": "swifttesting", "UITests": "uitest", "LaunchUITests": "uitest"}
    for t in tests:
        for k, v in verify_test_bundle(os.path.join(plug, t), platform, kinds[t[:-7]], minos, sdk, cpu).items():
            res[f"{t}: {k}"] = v
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("bundle")
    ap.add_argument("--platform", required=True, choices=sorted(PLATFORMS))
    ap.add_argument("--kind", choices=sorted(NEEDS))
    ap.add_argument("--host", action="store_true")
    ap.add_argument("--minos", default="17.0")
    ap.add_argument("--sdk", default="27.0")
    ap.add_argument("--arm64_32", action="store_true", help="expect the arm64_32 cputype (watchOS device)")
    a = ap.parse_args()
    cpu = ARM64_32 if a.arm64_32 else ARM64
    r = verify_host(a.bundle, a.platform, a.minos, a.sdk, cpu) if a.host else verify_test_bundle(a.bundle, a.platform, a.kind or "xctest", a.minos, a.sdk, cpu)
    for k, v in r.items():
        print(("ok   " if v else "FAIL ") + k)
    sys.exit(0 if all(r.values()) else 1)


if __name__ == "__main__":
    main()
