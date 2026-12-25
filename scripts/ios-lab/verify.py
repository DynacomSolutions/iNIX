#!/usr/bin/env python3 -I
"""Assertions for the examples/ios-ipados-lab bundle (INIX-029). Python standard library only.

  python3 -I scripts/ios-lab/verify.py BUNDLE.app --platform iphoneos|iphonesimulator [--arch arm64|arm64e|arm64e.x1] [--minos 27.0] [--sdk 27.0] [--sources DIR]

Runs the INIX-022 bundle checker, then: Mach-O architecture, platform, minos, sdk and linked frameworks; UIDeviceFamily [1, 2]; the scene manifest
(multiple scenes, a window-scene configuration with a delegate class); the iPad orientation key; the camera, photo and location usage strings (and,
with --sources, every protected API used in the sources has its string, via scripts/l10n/l10n.py); Assets.car with the app icon, a compiled nib,
localised strings for four languages, default.metallib (container, functions, target OS and version, via scripts/metal-wine/pipeline_assert.py) and the privacy manifest. Key names come from Apple documentation and UIKit headers; they were not compared
with an Xcode-built bundle.
"""
import argparse, os, plistlib, struct, sys
HERE = os.path.dirname(os.path.abspath(__file__))
for d in ("bundle", "assets", "ib", "l10n"):
    sys.path.insert(0, os.path.join(HERE, "..", d))
sys.path.append(os.path.join(HERE, "..", "metal-wine"))  # last: it has its own run.py and verify.py
from check import check
from common import PLATFORMS, macho
import car, nibarchive, l10n, pipeline_assert

CPU = {"arm64": (0x0100000C, 0), "arm64e": (0x0100000C, 2), "arm64e.x1": (0x0100000C, 12)}  # cputype, cpusubtype & 0xff
PTRAUTH_ABI = 0x80000000  # CPU_SUBTYPE_PTRAUTH_ABI: versioned pointer-authentication ABI, set on every arm64e and arm64e.x1 Mach-O Xcode 27 writes (ABI version 0 in bits 24-27)
LINKED = ("SwiftUI", "UIKit", "AVFoundation", "Photos", "PhotosUI", "CoreLocation", "UniformTypeIdentifiers", "Foundation")
USAGE = ("NSCameraUsageDescription", "NSPhotoLibraryUsageDescription", "NSLocationWhenInUseUsageDescription")
METAL_FUNCTIONS = [("lab_fill", "kernel"), ("lab_vertex", "vertex")]  # Resources/Lab.metal (4.INIX-169)
LANGS = ("en", "fr", "ar", "ja")
ORIENT = {"UIInterfaceOrientationPortrait", "UIInterfaceOrientationPortraitUpsideDown", "UIInterfaceOrientationLandscapeLeft", "UIInterfaceOrientationLandscapeRight"}


def verify(app, platform, arch="arm64", minos="27.0", sdk="27.0", sources=None):
    res = check(app, platform=platform)
    info = plistlib.load(open(os.path.join(app, "Info.plist"), "rb"))
    ok = lambda label, cond: res.__setitem__(label, bool(cond))
    path = os.path.join(app, str(info.get("CFBundleExecutable", "\0")))
    exe = macho(path) or {}
    raw = struct.unpack_from("<II", open(path, "rb").read(12), 4) if exe else None
    cpu = (raw[0], raw[1] & 0xFF) if raw else None
    ok(f"Mach-O architecture {arch}", cpu == CPU[arch])
    if arch.startswith("arm64e"):
        ok(f"Mach-O cpusubtype {arch} carries the versioned ptrauth ABI flag, version 0", raw is not None and raw[1] & 0xFFFFFF00 == PTRAUTH_ABI)
    ok(f"LC_BUILD_VERSION platform {platform} minos {minos} sdk {sdk}", exe.get("platform") == PLATFORMS[platform][2] and exe.get("minos") == minos and exe.get("sdk") == sdk)
    for fw in LINKED:
        ok(f"executable links {fw}.framework", any(d.endswith(f"/{fw}.framework/{fw}") for d in exe.get("deps", [])))
    ok("UIDeviceFamily is [1, 2] (iPhone and iPad)", info.get("UIDeviceFamily") == [1, 2])
    sm = info.get("UIApplicationSceneManifest")
    ok("scene manifest: UIApplicationSceneManifest is a dictionary", isinstance(sm, dict))
    sm = sm if isinstance(sm, dict) else {}
    ok("scene manifest: UIApplicationSupportsMultipleScenes is true", sm.get("UIApplicationSupportsMultipleScenes") is True)
    cfg = (sm.get("UISceneConfigurations") or {}).get("UIWindowSceneSessionRoleApplication")
    ok("scene manifest: UIWindowSceneSessionRoleApplication has a named configuration with UISceneDelegateClassName",
       isinstance(cfg, list) and bool(cfg) and all(isinstance(c, dict) and c.get("UISceneConfigurationName") and c.get("UISceneDelegateClassName") for c in cfg))
    o = info.get("UISupportedInterfaceOrientations~ipad")
    ok("iPad key UISupportedInterfaceOrientations~ipad lists all four orientations (multitasking)", isinstance(o, list) and set(o) == ORIENT)
    ok("UISupportedInterfaceOrientations is a non-empty list", isinstance(info.get("UISupportedInterfaceOrientations"), list) and bool(info["UISupportedInterfaceOrientations"]))
    for k in USAGE:
        ok(f"usage string {k} is a non-empty string", isinstance(info.get(k), str) and bool(info[k].strip()))
    if sources:
        errs = l10n.check_usage(info, [sources])
        ok("every protected API used in the sources has its usage string" + "".join(f" ({e})" for e in errs), not errs)
    # Resources
    facets = car_facets(os.path.join(app, "Assets.car"))
    ok("Assets.car holds the AppIcon, Brand and Logo renditions", {"AppIcon", "Brand", "Logo"} <= facets)
    ok("Info.plist names the app icon (CFBundleIcons or CFBundleIconName)", "CFBundleIconName" in info or "CFBundleIcons" in info)
    try:
        n = nibarchive.parse(open(os.path.join(app, "BadgeView.nib"), "rb").read())
        classes = set(n["classes"])
        # the custom class is a UIClassSwapper whose class-name value is "IOSLab.BadgeView"
        named = any("BadgeView" in (bytes(v).decode("latin1") if isinstance(v, (bytes, bytearray)) else str(v)) for o in n["objects"] for _, _, v in o["values"])
    except (OSError, ValueError):
        classes, named = set(), False
    ok("BadgeView.nib is a NIBArchive with a BadgeView class swapper, UILabel, UIImageView and outlet connections", {"UIClassSwapper", "UILabel", "UIImageView", "UIRuntimeOutletConnection"} <= classes and named)
    for lang in LANGS:
        ok(f"{lang}.lproj/Localizable.strings holds the greeting", _greeting(os.path.join(app, f"{lang}.lproj", "Localizable.strings")))
    # Metal (4.INIX-169): default.metallib from Resources/Lab.metal, for this platform and minos, with the shader's functions
    ml = os.path.join(app, "default.metallib")
    if os.path.isfile(ml):
        for k, v in pipeline_assert.check(open(ml, "rb").read(), {"iphoneos": "ios", "iphonesimulator": "ios-simulator"}[platform], minos, METAL_FUNCTIONS).items(): ok(f"default.metallib: {k}", v)
    else:
        ok("default.metallib present", False)
    p = os.path.join(app, "PrivacyInfo.xcprivacy")
    ok("PrivacyInfo.xcprivacy present and a property list", os.path.isfile(p) and isinstance(plistlib.load(open(p, "rb")), dict))
    return res


def car_facets(path):
    """Asset names with a rendition in an Assets.car; empty when the file is missing or malformed."""
    try:
        return {r["facet"] for r in car.parse(open(path, "rb").read())["renditions"]}
    except (OSError, car.CarError):
        return set()


def _greeting(p):
    try:
        return bool(l10n.load_strings(p).get("greeting"))
    except (OSError, l10n.L10nError, ValueError, plistlib.InvalidFileException):
        return False


if __name__ == "__main__":
    a = argparse.ArgumentParser(); a.add_argument("bundle"); a.add_argument("--platform", required=True, choices=("iphoneos", "iphonesimulator"))
    a.add_argument("--arch", default="arm64", choices=sorted(CPU)); a.add_argument("--minos", default="27.0"); a.add_argument("--sdk", default="27.0"); a.add_argument("--sources")
    a = a.parse_args()
    r = verify(a.bundle, a.platform, a.arch, a.minos, a.sdk, a.sources)
    for k, v in r.items():
        print(("ok   " if v else "FAIL ") + k)
    print(f"{sum(r.values())}/{len(r)} checks hold")
    sys.exit(0 if all(r.values()) else 1)
