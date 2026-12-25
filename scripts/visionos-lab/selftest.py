#!/usr/bin/env python3 -I
"""Offline self-test for verify.py (INIX-037): a synthetic visionOS bundle passes, and each required property, removed, is rejected.

  python3 -I scripts/visionos-lab/selftest.py
Scratch goes under $INIX_TEST_TMPDIR (default: the system temporary directory) and is removed afterwards.
"""
import os, plistlib, shutil, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "bundle")); sys.path.insert(0, HERE)
from assemble import assemble
from common import make_macho
from verify import verify
sys.path.insert(0, os.path.join(HERE, "..", "assets"))
import visioncar
sys.path.insert(0, os.path.join(HERE, "..", "reality"))
import usdz

REPO = os.path.join(HERE, "..", "..")
T = tempfile.mkdtemp(prefix="inix037-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
fails = []


def expect(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


def icon():
    """Assets.car and the CFBundleIcons partial of examples/visionos-lab, compiled once by the 7.INIX-149 writer."""
    if not os.path.exists(f"{T}/icon.plist"):
        data, partial = visioncar.compile_catalogues([os.path.join(REPO, "examples/visionos-lab/Assets.xcassets")], "27.0", "AppIcon")
        open(f"{T}/Assets.car", "wb").write(data); plistlib.dump(partial, open(f"{T}/icon.plist", "wb"))
    return f"{T}/Assets.car", f"{T}/icon.plist"


def scene():
    """Scene.usdz packed from the lab fixture, once."""
    if not os.path.exists(f"{T}/Scene.usdz"):
        usdz.pack(f"{T}/Scene.usdz", os.path.join(REPO, "examples/visionos-lab/Assets.rkassets/Scene.usda"))
    return f"{T}/Scene.usdz"


def build(platform, tag, mutate=None, deps=None):
    d = os.path.join(T, tag); os.makedirs(d)
    fw = deps if deps is not None else [f"/System/Library/Frameworks/{n}.framework/{n}" for n in ("SwiftUI", "RealityKit", "ARKit", "USDKit", "Foundation")]
    open(f"{d}/exe", "wb").write(make_macho(platform, deps=fw + ["/usr/lib/libSystem.B.dylib"], minos=(27, 0)))
    spec = dict(kind="app", platform=platform, name="VisionLab", bundle_id="uk.co.dynacom.inix.visionoslab", min_os="27.0", sdk={"canonical": f"{platform}27.0", "version": "27.0"},
                executable=f"{d}/exe", partial_plists=[os.path.join(REPO, "examples/visionos-lab/Resources/Info.plist"), icon()[1]], assets_car=icon()[0], resources=[scene()], privacy=os.path.join(REPO, "examples/visionos-lab/Resources/PrivacyInfo.xcprivacy"))
    app = assemble(spec, d)
    if mutate:
        p = f"{app}/Info.plist"; info = plistlib.load(open(p, "rb")); mutate(info); plistlib.dump(info, open(p, "wb"))
    return app


def failed(app, platform="xros", **kw):
    return [k for k, v in verify(app, platform, **kw).items() if not v]


try:
    for plat in ("xros", "xrsimulator"):
        app = build(plat, f"good-{plat}"); f = failed(app, plat)
        expect(not f, f"{plat} bundle passes ({len(verify(app, plat))} checks)" + (f": {f[:2]}" if f else ""))
    app = build("xros", "good-again")
    expect(any("LC_BUILD_VERSION platform xrsimulator" in k for k in failed(app, "xrsimulator")), "device bundle asserted as a simulator bundle is rejected")
    expect(any("minos 99.0" in k for k in failed(app, minos="99.0")), "minos 99.0 is rejected")
    expect(any("sdk 26.0" in k for k in failed(app, sdk="26.0")), "sdk 26.0 is rejected")
    cases = {
        "missing scene manifest": (lambda i: i.pop("UIApplicationSceneManifest"), "UIApplicationSceneManifest is a dictionary"),
        "single scene only": (lambda i: i["UIApplicationSceneManifest"].update(UIApplicationSupportsMultipleScenes=False), "UIApplicationSupportsMultipleScenes"),
        "no immersive role": (lambda i: i["UIApplicationSceneManifest"]["UISceneConfigurations"].clear(), "UISceneSessionRoleImmersiveSpaceApplication"),
        "no immersion style": (lambda i: i["UIApplicationSceneManifest"]["UISceneConfigurations"]["UISceneSessionRoleImmersiveSpaceApplication"].__setitem__(0, {}), "UISceneInitialImmersionStyle"),
        "wrong default role": (lambda i: i["UIApplicationSceneManifest"].update(UIApplicationPreferredDefaultSceneSessionRole="UIWindowSceneSessionRoleExternalDisplay"), "default role"),
        "missing hands usage string": (lambda i: i.pop("NSHandsTrackingUsageDescription"), "NSHandsTrackingUsageDescription"),
        "empty world usage string": (lambda i: i.update(NSWorldSensingUsageDescription=" "), "NSWorldSensingUsageDescription"),
        "iOS device family": (lambda i: i.update(UIDeviceFamily=[1, 2]), "UIDeviceFamily"),
        "no icon name": (lambda i: i.pop("CFBundleIcons"), "CFBundleIcons"),
        "wrong icon name": (lambda i: i.update(CFBundleIcons={"CFBundlePrimaryIcon": "Other"}), "CFBundleIcons"),
    }
    for n, (m, want) in cases.items():
        f = failed(build("xros", "mut-" + n.replace(" ", "-"), m))
        expect(any(want in k for k in f), f"{n} is rejected ({want})")
    f = failed(build("xros", "no-arkit", deps=["/System/Library/Frameworks/SwiftUI.framework/SwiftUI"]))
    expect(any("links ARKit" in k for k in f), "executable that does not link ARKit is rejected")
    app = build("xros", "no-car"); os.remove(f"{app}/Assets.car")
    expect(any("Assets.car is a BOM store" in k for k in failed(app)), "bundle without Assets.car is rejected")
    app = build("xros", "bad-car"); open(f"{app}/Assets.car", "wb").write(b"not a car")
    expect(any("Assets.car is a BOM store" in k for k in failed(app)), "damaged Assets.car is rejected")
    app = build("xros", "no-usdz"); os.remove(f"{app}/Scene.usdz")
    expect(any("Scene.usdz is a valid USDZ" in k for k in failed(app)), "bundle without Scene.usdz is rejected")
    app = build("xros", "bad-usdz"); open(f"{app}/Scene.usdz", "wb").write(b"not a zip")
    expect(any("Scene.usdz is a valid USDZ" in k for k in failed(app)), "damaged Scene.usdz is rejected")
    wrong = build("iphoneos", "ios-bundle")
    expect(any("platform" in k for k in failed(wrong, "xros")), "an iOS bundle asserted as visionOS is rejected")
finally:
    shutil.rmtree(T, ignore_errors=True)
print(f"{len(fails)} failed" if fails else "self-test passed")
sys.exit(1 if fails else 0)
