#!/usr/bin/env python3 -I
"""Offline self-test for verify.py and the xctest kind of the INIX-022 assembler (INIX-128).

  python3 -I scripts/xctest/selftest.py
No SDK and no Apple tool: the Mach-O files are load-command-only fixtures. Good hosts with three test bundles pass on all four platforms,
and each mutation (wrong platform, wrong package type, executable instead of bundle, missing XCTest link, embedded framework, test bundle outside
PlugIns, wrong minos or sdk) is rejected. Scratch goes under $INIX_TEST_TMPDIR and is removed afterwards.
"""
import os, plistlib, shutil, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "bundle")); sys.path.insert(0, HERE)
from assemble import assemble
from common import make_macho
import verify

T = tempfile.mkdtemp(prefix="inix128-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
fails = []
MIN = {"iphoneos": "17.0", "iphonesimulator": "17.0", "appletvos": "17.0", "macosx": "14.0",
       "watchos": "10.0", "watchsimulator": "10.0", "xros": "27.0", "xrsimulator": "27.0"}  # 2.INIX-196
FW = {"xctest": ["@rpath/XCTest.framework/XCTest", "@rpath/libXCTestSwiftSupport.dylib"], "swifttesting": ["@rpath/Testing.framework/Testing", "@rpath/XCTest.framework/XCTest", "@rpath/libXCTestSwiftSupport.dylib"],
      "uitest": ["@rpath/XCTest.framework/XCTest", "@rpath/XCUIAutomation.framework/XCUIAutomation", "@rpath/libXCTestSwiftSupport.dylib"]}
NAME = {"xctest": "UnitTests", "swifttesting": "SwiftTests", "uitest": "UITests"}


def expect(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


def spec(platform, kind, d, **kw):
    mv = tuple(int(x) for x in MIN[platform].split("."))
    ft = kw.pop("ftype", 8); deps = kw.pop("deps", FW[kind]); mplat = kw.pop("mplat", platform); cpu = kw.pop("cpu", (0x100000c, 0))
    p = f"{d}/{NAME[kind]}.bin"; open(p, "wb").write(make_macho(mplat, deps=deps + ["/usr/lib/libSystem.B.dylib"], minos=mv, ftype=ft, cpu=cpu))
    return dict(kind="xctest", platform=platform, name=NAME[kind], bundle_id=f"uk.co.dynacom.inix.host.{NAME[kind]}", min_os=MIN[platform],
                sdk={"canonical": f"{platform}27.0", "version": "27.0"}, executable=p, **kw)


def host(platform, tag, cpu=(0x100000c, 0), **kw):
    d = os.path.join(T, tag); os.makedirs(d)
    mv = tuple(int(x) for x in MIN[platform].split("."))
    open(f"{d}/host.bin", "wb").write(make_macho(platform, deps=["/usr/lib/libSystem.B.dylib"], minos=mv, ftype=2, cpu=cpu))
    tests = [spec(platform, k, d, **{"cpu": cpu, **kw.get(k, {})}) for k in ("xctest", "swifttesting", "uitest")]
    s = dict(kind="app", platform=platform, name="Host", bundle_id="uk.co.dynacom.inix.host", min_os=MIN[platform], sdk={"canonical": f"{platform}27.0", "version": "27.0"},
             executable=f"{d}/host.bin", plugins=tests)
    return assemble(s, d)


def failed(app, platform, minos=None, sdk="27.0", cpu=verify.ARM64):
    return [k for k, v in verify.verify_host(app, platform, minos or MIN[platform], sdk, cpu).items() if not v]


def edit_plist(path, fn):
    i = plistlib.load(open(path, "rb")); fn(i)
    plistlib.dump(i, open(path, "wb"), fmt=plistlib.FMT_XML if "Contents" in path else plistlib.FMT_BINARY)


try:
    for plat in MIN:
        app = host(plat, f"good-{plat}"); f = failed(app, plat)
        expect(not f, f"{plat}: host with three test bundles passes ({len(verify.verify_host(app, plat, MIN[plat]))} checks)" + (f": {f[:3]}" if f else ""))
        pi = "Contents/PlugIns" if plat == "macosx" else "PlugIns"
        expect(sorted(os.listdir(f"{app}/{pi}")) == ["SwiftTests.xctest", "UITests.xctest", "UnitTests.xctest"], f"{plat}: test bundles sit in {pi}")
        info = plistlib.load(open(f"{app}/{pi}/UnitTests.xctest/{'Contents/' if plat == 'macosx' else ''}Info.plist", "rb"))
        expect(info["CFBundlePackageType"] == "BNDL", f"{plat}: assembled test bundle is BNDL")
    a32 = host("watchos", "w32", cpu=(0x200000c, 1))
    expect(not failed(a32, "watchos", cpu=verify.ARM64_32), "watchOS arm64_32 host with three test bundles passes")
    expect(any("cpu is arm64" in k for k in failed(a32, "watchos")), "arm64_32 bundles asserted as arm64 are rejected")
    expect(any("cpu is arm64_32" in k for k in failed(host("watchos", "w64"), "watchos", cpu=verify.ARM64_32)), "arm64 bundles asserted as arm64_32 are rejected")
    expect(any("platform watchsimulator" in k for k in failed(host("watchos", "w1"), "watchsimulator")), "watchOS device bundle asserted as watch simulator is rejected")
    expect(any("platform watchos" in k for k in failed(host("xros", "x1"), "watchos")), "visionOS bundle asserted as watchOS is rejected")
    app = host("iphoneos", "m1")
    expect(any("platform" in k for k in failed(app, "iphonesimulator")), "device bundle asserted as simulator is rejected")
    expect(bool(failed(host("iphoneos", "m2"), "macosx")), "iOS bundle asserted as macOS is rejected")
    expect(any("minos 99.0" in k for k in failed(app, "iphoneos", "99.0")), "minos 99.0 is rejected")
    expect(any("sdk 26.0" in k for k in failed(app, "iphoneos", sdk="26.0")), "sdk 26.0 is rejected")
    expect(any("MH_BUNDLE" in k for k in failed(host("iphoneos", "m3", xctest=dict(ftype=2)), "iphoneos")), "executable Mach-O in place of a bundle is rejected")
    expect(any("links XCTest.framework" in k for k in failed(host("iphoneos", "m4", xctest=dict(deps=[])), "iphoneos")), "test bundle without the XCTest link is rejected")
    expect(any("links Testing.framework" in k for k in failed(host("iphoneos", "m5", swifttesting=dict(deps=["@rpath/XCTest.framework/XCTest"])), "iphoneos")), "Swift Testing bundle without the Testing link is rejected")
    expect(any("links XCUIAutomation" in k for k in failed(host("iphoneos", "m6", uitest=dict(deps=["@rpath/XCTest.framework/XCTest"])), "iphoneos")), "UI test bundle without XCUIAutomation is rejected")
    expect(any("platform iphoneos" in k for k in failed(host("iphoneos", "m8", xctest=dict(mplat="macosx")), "iphoneos")), "macOS-built test bundle inside an iOS host is rejected")
    a = host("iphoneos", "m9")
    edit_plist(f"{a}/PlugIns/UnitTests.xctest/Info.plist", lambda i: i.update(CFBundlePackageType="APPL"))
    expect(any("BNDL" in k for k in failed(a, "iphoneos")), "Info.plist package type APPL in a test bundle is rejected")
    a = host("iphoneos", "m10")
    os.makedirs(f"{a}/Frameworks"); shutil.move(f"{a}/PlugIns/UnitTests.xctest", f"{a}/Frameworks/UnitTests.xctest")
    expect(any("sits in" in k for k in failed(a, "iphoneos")), "test bundle outside PlugIns is rejected")
    a = host("iphoneos", "m11")
    os.makedirs(f"{a}/PlugIns/UnitTests.xctest/Frameworks/XCTest.framework")
    expect(any("embedded" in k for k in failed(a, "iphoneos")), "embedded XCTest.framework is rejected")
    a = host("iphoneos", "m12")
    shutil.rmtree(f"{a}/PlugIns")
    expect(any("holds test bundles" in k for k in failed(a, "iphoneos")), "host without test bundles is rejected")
finally:
    shutil.rmtree(T, ignore_errors=True)
print(f"{len(fails)} failed" if fails else "self-test passed")
sys.exit(1 if fails else 0)
