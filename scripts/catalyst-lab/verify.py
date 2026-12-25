#!/usr/bin/env python3 -I
"""Assertions for the Mac Catalyst build of examples/ios-ipados-lab (10.INIX-526). Python standard library only.

  python3 -I scripts/catalyst-lab/verify.py IOSLab.app [--minos 27.0] [--sdk 27.0] [--family ipad|mac] [--sources DIR] [--require-signed --rcodesign BIN --entitlements FILE]

A Catalyst app is a macOS bundle (Contents/ layout, Info.plist in XML) whose Mach-O has LC_BUILD_VERSION platform 6 (macCatalyst) and links UIKit from
/System/iOSSupport. Checks: layout; the arm64 slice (10.INIX-939: no x86_64) with platform, minos and sdk; UIKit from iOSSupport and not from /System/Library/Frameworks;
Info.plist (macOS platform keys, UIDeviceFamily, no LSRequiresIPhoneOS, no MinimumOSVersion, scene manifest, usage strings); resources (Assets.car, nib, strings, metallib, privacy manifest);
with --require-signed the ad hoc signature (flags, entitlements, sealed files, page hashes through scripts/signing/adhoc.py). Which keys Xcode writes was compared with an Xcode-built app
(docs/research/inix-526-catalyst-app.md).
"""
import argparse, hashlib, importlib.util, os, plistlib, struct, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
for d in ("bundle", "assets", "ib", "l10n", "signing"):
    sys.path.insert(0, os.path.join(HERE, "..", d))
sys.path.append(os.path.join(HERE, "..", "metal-wine"))
from common import macho, slices
import nibarchive, l10n, mtlb, adhoc  # noqa: E402
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "assets"))
import icnscat as icns  # noqa: E402


def _load(name, rel):
    s = importlib.util.spec_from_file_location(name, os.path.join(HERE, "..", rel)); m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m


IOS = _load("ioslab_verify", "ios-lab/verify.py")      # car_facets, _greeting, constants shared with the iOS build of the same lab
MAC = _load("maclab_verify", "macos-lab/verify.py")    # split, thin_info, signature, CS_* flags
ARCHS = ["arm64"]   # 10.INIX-939: iNIX makes arm64 macOS apps only; an x86_64 slice fails the slices check
MACCATALYST = 6
UIKIT = "/System/iOSSupport/System/Library/Frameworks/UIKit.framework/Versions/A/UIKit"
FAMILIES = {"ipad": [2], "mac": [6]}  # TARGETED_DEVICE_FAMILY 1,2 gives UIDeviceFamily [2], 1,2,6 (Optimize for Mac) gives [6] (Xcode 26.0 and 27.0, run 40822488218)
METAL_OS_MACABI = 0x86  # MTLB platform byte of `air64-apple-ios<v>-macabi`
APP_ID = "uk.co.dynacom.inix.ioslab"
IMPORTED = ("SwiftUI", "UIKit", "PhotosUI")  # frameworks that live in iOSSupport (the rest come from the macOS SDK proper)


def verify(app, minos="27.0", sdk="27.0", family="ipad", sources=None, require_signed=False, rcodesign=None, entitlements=None):
    res = {}
    ok = lambda label, cond: res.__setitem__(label, bool(cond))
    root = lambda *a: os.path.join(app, *a)
    ok("Contents/Info.plist exists (a flat, iOS-style layout is not a Catalyst bundle)", os.path.isfile(root("Contents/Info.plist")))
    if not res["Contents/Info.plist exists (a flat, iOS-style layout is not a Catalyst bundle)"]:
        return res
    info = plistlib.load(open(root("Contents/Info.plist"), "rb"))
    exe_path = root("Contents/MacOS", str(info.get("CFBundleExecutable", "\0")))
    ok("Contents/MacOS/<CFBundleExecutable> exists and is executable", os.path.isfile(exe_path) and os.access(exe_path, os.X_OK))
    ok("Contents/PkgInfo is APPL????", os.path.isfile(root("Contents/PkgInfo")) and open(root("Contents/PkgInfo"), "rb").read() == b"APPL????")
    ok("no Info.plist, executable or Assets.car beside Contents (not an iOS layout)", not any(os.path.exists(root(x)) for x in ("Info.plist", "Assets.car", "IOSLab")))
    if not os.path.isfile(exe_path):
        return res
    # --- Mach-O: the arm64 slice, platform macCatalyst
    sl = MAC.split(exe_path)
    ok(f"executable slices are {ARCHS}", sorted(n for n, _ in sl) == sorted(ARCHS))
    sigs = {}
    for name, blob in sl:
        m = MAC.thin_info(blob) or {}
        ok(f"[{name}] LC_BUILD_VERSION platform macCatalyst (6) minos {minos} sdk {sdk}", m.get("platform") == MACCATALYST and m.get("minos") == minos and m.get("sdk") == sdk)
        ok(f"[{name}] links UIKit from /System/iOSSupport", UIKIT in m.get("deps", []))
        ok(f"[{name}] does not link UIKit from /System/Library/Frameworks", not any(d.startswith("/System/Library/Frameworks/UIKit.framework") for d in m.get("deps", [])))
        for fw in IOS.LINKED:
            ok(f"[{name}] links {fw}.framework", any(f"/{fw}.framework/" in d for d in m.get("deps", [])))
        for fw in IMPORTED:
            ok(f"[{name}] {fw}.framework comes from iOSSupport", any(d.startswith("/System/iOSSupport/") and f"/{fw}.framework/" in d for d in m.get("deps", [])))
        ok(f"[{name}] LC_RPATH @executable_path/../Frameworks (as Xcode links an app)", "@executable_path/../Frameworks" in m.get("rpaths", []))
        sigs[name] = MAC.signature(blob)
    # --- Info.plist
    ok("CFBundleSupportedPlatforms is [MacOSX]", info.get("CFBundleSupportedPlatforms") == ["MacOSX"])
    ok("DTPlatformName macosx", info.get("DTPlatformName") == "macosx")
    ok(f"DTSDKName macosx{sdk}", info.get("DTSDKName") == f"macosx{sdk}")
    ok("DTPlatformVersion " + sdk, info.get("DTPlatformVersion") == sdk)
    ok("LSMinimumSystemVersion is the deployment target " + minos, info.get("LSMinimumSystemVersion") == minos)
    ok("DTXcode, DTXcodeBuild, DTSDKBuild, DTPlatformBuild and DTCompiler are present (Xcode writes them)", all(info.get(k) for k in ("DTXcode", "DTXcodeBuild", "DTSDKBuild", "DTPlatformBuild", "DTCompiler")))
    ok("NSSupportsAutomaticTermination and NSSupportsSuddenTermination are true (Xcode's generated plist)", info.get("NSSupportsAutomaticTermination") is True and info.get("NSSupportsSuddenTermination") is True)
    ok("LSRequiresIPhoneOS is absent", "LSRequiresIPhoneOS" not in info)
    ok("MinimumOSVersion is absent (a macOS-family bundle)", "MinimumOSVersion" not in info)
    ok(f"UIDeviceFamily is {FAMILIES[family]}", info.get("UIDeviceFamily") == FAMILIES[family])
    ok("CFBundlePackageType APPL and identifier " + APP_ID, info.get("CFBundlePackageType") == "APPL" and info.get("CFBundleIdentifier") == APP_ID)
    sm = info.get("UIApplicationSceneManifest")
    ok("scene manifest: UIApplicationSceneManifest is a dictionary", isinstance(sm, dict))
    sm = sm if isinstance(sm, dict) else {}
    ok("scene manifest: UIApplicationSupportsMultipleScenes is true", sm.get("UIApplicationSupportsMultipleScenes") is True)
    cfg = (sm.get("UISceneConfigurations") or {}).get("UIWindowSceneSessionRoleApplication")
    ok("scene manifest: UIWindowSceneSessionRoleApplication has a named configuration with UISceneDelegateClassName",
       isinstance(cfg, list) and bool(cfg) and all(isinstance(c, dict) and c.get("UISceneConfigurationName") and c.get("UISceneDelegateClassName") for c in cfg))
    for k in IOS.USAGE:
        ok(f"usage string {k} is a non-empty string", isinstance(info.get(k), str) and bool(info[k].strip()))
    if sources:
        errs = l10n.check_usage(info, [sources])
        ok("every protected API used in the sources has its usage string" + "".join(f" ({e})" for e in errs), not errs)
    ok("Info.plist names the app icon (CFBundleIconFile or CFBundleIconName)", "CFBundleIconName" in info or "CFBundleIconFile" in info or "CFBundleIcons" in info)
    # --- resources, all below Contents/Resources
    ok("Assets.car holds the AppIcon, Brand and Logo renditions", {"AppIcon", "Brand", "Logo"} <= IOS.car_facets(root("Contents/Resources/Assets.car")))
    ICL = "AppIcon.icns has the entries ic13 (256), ic11 (32), ic04 (16, ARGB) and ic07 (128) of Xcode's Catalyst icns"
    try:
        e = icns.entries(open(root("Contents/Resources/AppIcon.icns"), "rb").read())
        ok(ICL, list(e) == ["ic13", "ic11", "ic04", "ic07"] and all(icns.decode_png(e[k])[:2] == (px, px) for k, px in (("ic13", 256), ("ic11", 32), ("ic07", 128))) and e["ic04"][:4] == b"ARGB")
    except (OSError, AssertionError, struct.error, ValueError, KeyError):
        ok(ICL, False)
    try:
        n = nibarchive.parse(open(root("Contents/Resources/BadgeView.nib"), "rb").read())
        named = {"UIClassSwapper", "UILabel", "UIImageView", "UIRuntimeOutletConnection"} <= set(n["classes"])
    except (OSError, ValueError):
        named = False
    ok("BadgeView.nib is a NIBArchive with a class swapper, UILabel, UIImageView and outlet connections", named)
    for lang in IOS.LANGS:
        sp = root("Contents/Resources", f"{lang}.lproj", "Localizable.strings")
        ok(f"{lang}.lproj/Localizable.strings holds the greeting", IOS._greeting(sp))
        ok(f"{lang}.lproj/Localizable.strings is a UTF-16 XML plist (a macOS bundle; Xcode 26.0 and 27.0 write Catalyst strings so, not binary)", os.path.isfile(sp) and open(sp, "rb").read(2) == b"\xff\xfe")
    ml = root("Contents/Resources/default.metallib")
    try:
        mods = {}; m = mtlb.parse(open(ml, "rb").read(), mods)
        ok(f"default.metallib targets macCatalyst (platform byte {METAL_OS_MACABI:#x}, OS {minos.split('.')[0]})", m["os"] == METAL_OS_MACABI and m["os_version"] == int(minos.split(".")[0]))
        ok("default.metallib has lab_fill (kernel) and lab_vertex (vertex)", {(f["name"], f["type"]) for f in m["functions"]} >= set(IOS.METAL_FUNCTIONS) and all(f["hash_ok"] for f in m["functions"]))
        ok("default.metallib AIR triples end in -macabi", bool(mods) and all(b"-apple-ios" + minos.encode() in x and b"-macabi" in x for x in mods.values()))
    except (OSError, ValueError, KeyError, IndexError, struct.error):
        ok("default.metallib is a valid MTLB container", False)
    p = root("Contents/Resources/PrivacyInfo.xcprivacy")
    ok("PrivacyInfo.xcprivacy present and a property list", os.path.isfile(p) and isinstance(plistlib.load(open(p, "rb")), dict))
    # --- signature
    signed = require_signed or os.path.exists(root("Contents/_CodeSignature/CodeResources"))
    if signed:
        for name, s in sorted(sigs.items()):
            ok(f"[{name}] code signature present", s is not None)
            if s:
                ok(f"[{name}] ad hoc and hardened runtime flags (CodeDirectory flags {s['flags']:#x})", bool(s["flags"] & MAC.CS_ADHOC) and bool(s["flags"] & MAC.CS_RUNTIME))
                ok(f"[{name}] identifier is {APP_ID}", s["identifier"] == APP_ID)
                if entitlements:
                    ok(f"[{name}] embeds the committed entitlements", s["entitlements"] == plistlib.load(open(entitlements, "rb")))
                ok(f"[{name}] entitlements hold the app sandbox (Catalyst apps in the Mac App Store need it)", (s["entitlements"] or {}).get("com.apple.security.app-sandbox") is True)
        cr = root("Contents/_CodeSignature/CodeResources")
        ok("Contents/_CodeSignature/CodeResources exists", os.path.isfile(cr))
        try:
            sealed = plistlib.load(open(cr, "rb")).get("files2", {})
        except (OSError, plistlib.InvalidFileException, ValueError):
            sealed = {}
        changed = sorted(r for r, e in sealed.items() if "hash2" in e and (not os.path.isfile(root("Contents", r)) or hashlib.sha256(open(root("Contents", r), "rb").read()).digest() != e["hash2"]))
        ok("CodeResources: every sealed file exists and equals its hash2" + "".join(f" (sealed file changed: {r})" for r in changed), not changed)
        ok("CodeResources seals Resources/AppIcon.icns, BadgeView.nib, Assets.car and PrivacyInfo.xcprivacy", {"Resources/AppIcon.icns", "Resources/BadgeView.nib", "Resources/Assets.car", "Resources/PrivacyInfo.xcprivacy"} <= set(sealed))
        if rcodesign:
            try:
                rep = adhoc.verify(app, None, rcodesign)
                ok(f"adhoc.py: page hashes, slots and sealed files hold ({rep['slices']} slices, {rep['pages']} pages)", True)
            except adhoc.Reject as e:
                ok(f"adhoc.py rejects the bundle: {e}", False)
        else:
            ok("adhoc.py ran (no rcodesign given)", not require_signed)
    return res


if __name__ == "__main__":
    a = argparse.ArgumentParser(); a.add_argument("bundle"); a.add_argument("--minos", default="27.0"); a.add_argument("--sdk", default="27.0"); a.add_argument("--family", default="ipad", choices=sorted(FAMILIES))
    a.add_argument("--sources"); a.add_argument("--require-signed", action="store_true"); a.add_argument("--rcodesign"); a.add_argument("--entitlements"); a = a.parse_args()
    r = verify(a.bundle, a.minos, a.sdk, a.family, a.sources, a.require_signed, a.rcodesign, a.entitlements)
    for k, v in r.items():
        print(("ok   " if v else "FAIL ") + k)
    print(f"{sum(r.values())}/{len(r)} checks hold")
    sys.exit(0 if all(r.values()) else 1)
