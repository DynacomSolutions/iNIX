#!/usr/bin/env python3 -I
"""Assertions for the examples/tvos-lab bundle (INIX-031). Python standard library only.

  python3 -I scripts/tvos-lab/verify.py BUNDLE.app --platform appletvos|appletvsimulator [--arch arm64] [--minos 27.0] [--sdk 27.0]

Runs the INIX-022 bundle checker (which also checks that the Top Shelf extension sits in PlugIns and has an NSExtension point), then the
tvOS-specific checks: Mach-O architecture, platform, minos, sdk and linked frameworks of the app and of the extension, UIDeviceFamily [3],
the Top Shelf extension point (com.apple.tv-top-shelf, from Apple documentation, not in the SDK), no iOS-only plist keys, and the privacy manifest.
"""
import argparse, os, plistlib, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bundle"))
from check import check
from common import PLATFORMS, macho, slices

APP_LINKED = ("SwiftUI", "UIKit", "AVKit", "AVFoundation", "GameController", "TVUIKit", "Foundation")
POINT = "com.apple.tv-top-shelf"
IOS_ONLY_KEYS = ("UISupportedInterfaceOrientations", "UIRequiresFullScreen", "UIStatusBarStyle", "NSMotionUsageDescription")


def verify(app, platform, arch="arm64", minos="27.0", sdk="27.0"):
    res = check(app, platform=platform)
    ok = lambda label, cond: res.__setitem__(label, bool(cond))
    load = lambda p: plistlib.load(open(p, "rb"))
    info = load(os.path.join(app, "Info.plist"))
    pid = PLATFORMS[platform][2]
    want = f"LC_BUILD_VERSION platform {platform} minos {minos} sdk {sdk}"

    def binary(path, label, frameworks):
        exe = macho(path) if os.path.isfile(path) else None
        exe = exe or {}
        ok(f"{label}: {want}", exe.get("platform") == pid and exe.get("minos") == minos and exe.get("sdk") == sdk)
        ok(f"{label}: architecture {arch}", [s[0] for s in slices(path)] == [arch] if os.path.isfile(path) else False)
        for fw in frameworks:
            ok(f"{label} links {fw}.framework", any(d.endswith(f"/{fw}.framework/{fw}") for d in exe.get("deps", [])))

    binary(os.path.join(app, str(info.get("CFBundleExecutable", "\0"))), "app", APP_LINKED)
    ok("UIDeviceFamily is [3] (Apple TV only)", info.get("UIDeviceFamily") == [3])
    ok("no iOS-only Info.plist keys (" + ", ".join(IOS_ONLY_KEYS) + ")", not any(k in info for k in IOS_ONLY_KEYS))
    ok("PrivacyInfo.xcprivacy present and a property list", os.path.isfile(os.path.join(app, "PrivacyInfo.xcprivacy")) and isinstance(load(os.path.join(app, "PrivacyInfo.xcprivacy")), dict))
    ext = os.path.join(app, "PlugIns", "TopShelf.appex")
    ok("Top Shelf extension is PlugIns/TopShelf.appex", os.path.isdir(ext))
    einfo = load(os.path.join(ext, "Info.plist")) if os.path.isfile(os.path.join(ext, "Info.plist")) else {}
    nse = einfo.get("NSExtension") if isinstance(einfo.get("NSExtension"), dict) else {}
    ok(f"Top Shelf extension point is {POINT}", nse.get("NSExtensionPointIdentifier") == POINT)
    ok("Top Shelf extension has a principal class", bool(str(nse.get("NSExtensionPrincipalClass", "")).strip()))
    ok("Top Shelf extension is an XPC! bundle", einfo.get("CFBundlePackageType") == "XPC!")
    binary(os.path.join(ext, str(einfo.get("CFBundleExecutable", "\0"))), "Top Shelf extension", ("TVServices", "Foundation"))
    return res


if __name__ == "__main__":
    a = argparse.ArgumentParser(); a.add_argument("bundle"); a.add_argument("--platform", required=True, choices=("appletvos", "appletvsimulator"))
    a.add_argument("--arch", default="arm64", choices=("arm64",)); a.add_argument("--minos", default="27.0"); a.add_argument("--sdk", default="27.0"); a = a.parse_args()
    r = verify(a.bundle, a.platform, a.arch, a.minos, a.sdk)
    for k, v in r.items():
        print(("ok   " if v else "FAIL ") + k)
    print(f"{sum(r.values())}/{len(r)} checks hold")
    sys.exit(0 if all(r.values()) else 1)
