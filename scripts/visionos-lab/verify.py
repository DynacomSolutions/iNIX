#!/usr/bin/env python3 -I
"""Assertions for the examples/visionos-lab bundle (INIX-037). Python standard library only.

  python3 -I scripts/visionos-lab/verify.py BUNDLE.app --platform xros|xrsimulator [--minos 27.0] [--sdk 27.0]

Runs the INIX-022 bundle checker, then the visionOS-specific checks: Mach-O platform, minos, sdk and linked frameworks;
a UIApplicationSceneManifest that allows multiple scenes and declares the immersive-space role; the ARKit usage strings
(required whenever the executable links ARKit); the packed Scene.usdz, and the privacy manifest. The Info.plist key names come from UIScene.h in the
27.0 SDK (role constant) and Apple documentation (usage strings, immersion style); they were not compared with an Xcode-built bundle.
"""
import argparse, os, plistlib, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bundle"))
from check import check
from common import PLATFORMS, macho
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "reality"))
import usdz

LINKED = ("SwiftUI", "RealityKit", "ARKit", "USDKit", "Foundation")
USAGE = ("NSHandsTrackingUsageDescription", "NSWorldSensingUsageDescription")


def _has_stack(path, name):
    """True when the car parses and holds a SolidImageStack rendition (layout 1018) for `name`."""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets"))
    import car
    try: c = car.parse(open(path, "rb").read())
    except car.CarError: return False
    return any(r["layout"] == 1018 and r["facet"] == name for r in c["renditions"])


def verify(app, platform, minos="27.0", sdk="27.0"):
    res = check(app, platform=platform)
    info = plistlib.load(open(os.path.join(app, "Info.plist"), "rb"))
    ok = lambda label, cond: res.__setitem__(label, bool(cond))
    exe = macho(os.path.join(app, str(info.get("CFBundleExecutable", "\0")))) or {}
    ok(f"LC_BUILD_VERSION platform {platform} minos {minos} sdk {sdk}", exe.get("platform") == PLATFORMS[platform][2] and exe.get("minos") == minos and exe.get("sdk") == sdk)
    for fw in LINKED:
        ok(f"executable links {fw}.framework", any(d.endswith(f"/{fw}.framework/{fw}") for d in exe.get("deps", [])))
    sm = info.get("UIApplicationSceneManifest")
    ok("scene manifest: UIApplicationSceneManifest is a dictionary", isinstance(sm, dict))
    sm = sm if isinstance(sm, dict) else {}
    ok("scene manifest: UIApplicationSupportsMultipleScenes is true (windows, volume and space)", sm.get("UIApplicationSupportsMultipleScenes") is True)
    ok("scene manifest: default role is UIWindowSceneSessionRoleApplication", sm.get("UIApplicationPreferredDefaultSceneSessionRole") == "UIWindowSceneSessionRoleApplication")
    imm = (sm.get("UISceneConfigurations") or {}).get("UISceneSessionRoleImmersiveSpaceApplication")
    ok("scene manifest: UISceneSessionRoleImmersiveSpaceApplication has a configuration with UISceneInitialImmersionStyle",
       isinstance(imm, list) and bool(imm) and all(isinstance(c, dict) and str(c.get("UISceneInitialImmersionStyle", "")).startswith("UIImmersionStyle") for c in imm))
    for k in USAGE:
        ok(f"usage string {k} is a non-empty string", isinstance(info.get(k), str) and bool(info[k].strip()))
    car = os.path.join(app, "Assets.car")
    ok("Assets.car is a BOM store with the AppIcon solid image stack (layout 1018)", os.path.isfile(car) and _has_stack(car, "AppIcon"))
    ok("Info.plist CFBundleIcons names the primary icon AppIcon", (info.get("CFBundleIcons") or {}).get("CFBundlePrimaryIcon") == "AppIcon")
    z = os.path.join(app, "Scene.usdz")
    ok("Scene.usdz is a valid USDZ container (scripts/reality/usdz.py check)", os.path.isfile(z) and usdz.check(z) == [])
    ok("PrivacyInfo.xcprivacy present and a property list", os.path.isfile(os.path.join(app, "PrivacyInfo.xcprivacy")) and isinstance(plistlib.load(open(os.path.join(app, "PrivacyInfo.xcprivacy"), "rb")), dict))
    return res


if __name__ == "__main__":
    a = argparse.ArgumentParser(); a.add_argument("bundle"); a.add_argument("--platform", required=True, choices=("xros", "xrsimulator"))
    a.add_argument("--minos", default="27.0"); a.add_argument("--sdk", default="27.0"); a = a.parse_args()
    r = verify(a.bundle, a.platform, a.minos, a.sdk)
    for k, v in r.items():
        print(("ok   " if v else "FAIL ") + k)
    print(f"{sum(r.values())}/{len(r)} checks hold")
    sys.exit(0 if all(r.values()) else 1)
