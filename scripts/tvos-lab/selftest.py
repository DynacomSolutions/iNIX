#!/usr/bin/env python3 -I
"""Offline self-test for verify.py (INIX-031): synthetic tvOS bundles pass, and each required property, removed, is rejected.

  python3 -I scripts/tvos-lab/selftest.py
Scratch goes under $INIX_TEST_TMPDIR (default: the system temporary directory) and is removed afterwards.
"""
import os, plistlib, shutil, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "bundle")); sys.path.insert(0, HERE)
from assemble import assemble
from common import make_macho
from verify import verify

REPO = os.path.join(HERE, "..", "..")
RES = os.path.join(REPO, "examples/tvos-lab/Resources")
T = tempfile.mkdtemp(prefix="inix031-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
fails = []
FW = lambda *n: [f"/System/Library/Frameworks/{x}.framework/{x}" for x in n] + ["/usr/lib/libSystem.B.dylib"]
APP_DEPS = FW("SwiftUI", "UIKit", "AVKit", "AVFoundation", "GameController", "TVUIKit", "Foundation")
EXT_DEPS = FW("TVServices", "Foundation")
X86 = (0x1000007, 3)


def expect(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


def build(platform, tag, arch="arm64", app_deps=None, ext_deps=None, ext_platform=None, ext_plist=None, with_ext=True):
    d = os.path.join(T, tag); os.makedirs(d)
    cpu = X86 if arch == "x86_64" else (0x100000c, 0)
    open(f"{d}/exe", "wb").write(make_macho(platform, deps=app_deps or APP_DEPS, minos=(27, 0), cpu=cpu))
    open(f"{d}/ext", "wb").write(make_macho(ext_platform or platform, deps=ext_deps or EXT_DEPS, minos=(27, 0), cpu=cpu))
    sdk = {"canonical": f"{platform}27.0", "version": "27.0"}
    ext = dict(kind="appex", platform=platform, name="TopShelf", bundle_id="uk.co.dynacom.inix.tvoslab.topshelf", min_os="27.0", sdk=sdk, executable=f"{d}/ext",
               partial_plists=[ext_plist or os.path.join(RES, "TopShelf-Info.plist")])
    spec = dict(kind="app", platform=platform, name="TVLab", bundle_id="uk.co.dynacom.inix.tvoslab", min_os="27.0", sdk=sdk, executable=f"{d}/exe",
                partial_plists=[os.path.join(RES, "Info.plist")], privacy=os.path.join(RES, "PrivacyInfo.xcprivacy"), plugins=[ext] if with_ext else [])
    return assemble(spec, d)


def mutate(app, fn, path="Info.plist"):
    p = os.path.join(app, path); info = plistlib.load(open(p, "rb")); fn(info); plistlib.dump(info, open(p, "wb")); return app


def failed(app, platform="appletvos", **kw):
    return [k for k, v in verify(app, platform, **kw).items() if not v]


try:
    for plat, arch in (("appletvos", "arm64"), ("appletvsimulator", "arm64")):
        app = build(plat, f"good-{plat}-{arch}", arch); f = failed(app, plat, arch=arch)
        expect(not f, f"{plat} {arch} bundle passes ({len(verify(app, plat, arch))} checks)" + (f": {f[:2]}" if f else ""))
    app = build("appletvos", "good-again")
    expect(any("platform appletvsimulator" in k for k in failed(app, "appletvsimulator")), "device bundle asserted as a simulator bundle is rejected")
    expect(any("architecture arm64" in k for k in failed(build("appletvsimulator", "x86-sim", "x86_64"), "appletvsimulator", arch="arm64")), "an x86_64 bundle is rejected (arm64 only, 10.INIX-942)")
    expect(any("minos 99.0" in k for k in failed(app, minos="99.0")), "minos 99.0 is rejected")
    expect(any("sdk 26.0" in k for k in failed(app, sdk="26.0")), "sdk 26.0 is rejected")
    cases = {
        "iOS device family": (lambda i: i.update(UIDeviceFamily=[1, 2]), "UIDeviceFamily"),
        "iOS-only orientation key": (lambda i: i.update(UISupportedInterfaceOrientations=["UIInterfaceOrientationPortrait"]), "no iOS-only Info.plist keys"),
        "iOS-only motion usage key": (lambda i: i.update(NSMotionUsageDescription="x"), "no iOS-only Info.plist keys"),
    }
    for n, (m, want) in cases.items():
        f = failed(mutate(build("appletvos", "mut-" + n.replace(" ", "-")), m))
        expect(any(want in k for k in f), f"{n} is rejected ({want})")
    ext_cases = {
        "wrong extension point": (lambda i: i["NSExtension"].update(NSExtensionPointIdentifier="com.apple.widgetkit-extension"), "extension point is"),
        "no extension dictionary": (lambda i: i.pop("NSExtension"), "has NSExtension"),
        "no principal class": (lambda i: i["NSExtension"].pop("NSExtensionPrincipalClass"), "principal class"),
        "wrong package type": (lambda i: i.update(CFBundlePackageType="APPL"), "XPC!"),
    }
    for n, (m, want) in ext_cases.items():
        f = failed(mutate(build("appletvos", "ext-" + n.replace(" ", "-")), m, "PlugIns/TopShelf.appex/Info.plist"))
        expect(any(want in k for k in f), f"{n} is rejected ({want})")
    app = build("appletvos", "wrong-folder")
    os.makedirs(f"{app}/Frameworks"); shutil.move(f"{app}/PlugIns/TopShelf.appex", f"{app}/Frameworks/TopShelf.appex")
    f = failed(app)
    expect(any("sits in one of" in k for k in f) and any("PlugIns/TopShelf.appex" in k for k in f), "appex in the Frameworks folder is rejected")
    f = failed(build("appletvos", "no-ext", with_ext=False))
    expect(any("is PlugIns/TopShelf.appex" in k for k in f), "bundle without the Top Shelf extension is rejected")
    f = failed(build("appletvos", "ext-ios", ext_platform="iphoneos"))
    expect(any("Top Shelf extension: LC_BUILD_VERSION" in k for k in f), "extension built for iOS is rejected")
    f = failed(build("appletvos", "no-tvservices", ext_deps=FW("Foundation")))
    expect(any("links TVServices" in k for k in f), "extension that does not link TVServices is rejected")
    f = failed(build("appletvos", "no-avkit", app_deps=FW("SwiftUI", "UIKit", "Foundation")))
    expect(any("links AVKit" in k for k in f) and any("links GameController" in k for k in f), "app that does not link AVKit and GameController is rejected")
    expect(any("platform" in k for k in failed(build("iphoneos", "ios-bundle"), "appletvos")), "an iOS bundle asserted as tvOS is rejected")
finally:
    shutil.rmtree(T, ignore_errors=True)
print(f"{len(fails)} failed" if fails else "self-test passed")
sys.exit(1 if fails else 0)
