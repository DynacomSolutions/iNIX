#!/usr/bin/env python3 -I
"""5.INIX-025: assert a built UI probe bundle (Mach-O platform and minos, Info.plist keys, lproj contents, compiled resources).

  python3 -I assert_app.py APP --objdump llvm-objdump --platform ios --minos 17.0 --sdk 27.0 --framework SwiftUI [--resources] [--nib] [--assets]
Prints one line per check. Exit 0 only if every check holds. Nothing is executed; the bundle is only read.
"""
import argparse, glob, os, plistlib, re, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "l10n"))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "assets"))
import l10n, car  # noqa: E402

LANGS = ["ar", "en", "fr", "ja"]
PLAT = {"ios": "iPhoneOS", "iossimulator": "iPhoneSimulator", "tvos": "AppleTVOS", "macos": "MacOSX"}


def check_info(info, platform, resources):
    """Info.plist keys. No key switches VoiceOver, Dynamic Type or Reduce Motion on (those are runtime settings); the keys that matter are
    the localisation ones and the absence of a pinned appearance."""
    r = {"CFBundleDevelopmentRegion is en": info.get("CFBundleDevelopmentRegion") == "en",
         f"CFBundleSupportedPlatforms is {PLAT[platform]}": info.get("CFBundleSupportedPlatforms") == [PLAT[platform]],
         "UIUserInterfaceStyle not set (appearance not pinned)": "UIUserInterfaceStyle" not in info}
    if resources:
        r["CFBundleLocalizations equals the lproj set"] = sorted(info.get("CFBundleLocalizations", [])) == LANGS
    if platform == "macos":
        r["NSPrincipalClass is NSApplication"] = info.get("NSPrincipalClass") == "NSApplication"
    return r


def check(app, objdump, platform, minos, sdk, frameworks, resources, nib, assets):
    res = {}
    mac = platform == "macos"
    root = f"{app}/Contents" if mac else app
    rsrc = f"{root}/Resources" if mac else root
    info = plistlib.load(open(f"{root}/Info.plist", "rb"))
    exe = f"{root}/{'MacOS/' if mac else ''}{info['CFBundleExecutable']}"
    hdr = subprocess.run([objdump, "--macho", "--private-headers", exe], capture_output=True, text=True).stdout
    dyl = subprocess.run([objdump, "--macho", "--dylibs-used", exe], capture_output=True, text=True).stdout
    bv = re.search(r"cmd LC_BUILD_VERSION\s+cmdsize \d+\s+platform (\S+)\s+sdk (\S+)\s+minos (\S+)", hdr)
    res["Mach-O arm64 EXECUTE"] = re.search(r"^MH_MAGIC_64\s+ARM64\s+\S+\s+\S+\s+EXECUTE\s", hdr, re.M) is not None
    res[f"LC_BUILD_VERSION platform {platform}"] = bool(bv) and bv[1].lower().replace("_", "") == platform
    res[f"LC_BUILD_VERSION minos {minos}"] = bool(bv) and bv[3] == minos
    res[f"LC_BUILD_VERSION sdk {sdk}"] = bool(bv) and bv[2] == sdk
    for fw in frameworks:
        res[f"links {fw}.framework"] = f"{fw}.framework" in dyl
    res.update({"Info.plist: " + k: v for k, v in check_info(info, platform, resources).items()})
    lprojs = sorted(os.path.basename(p)[:-6] for p in glob.glob(f"{rsrc}/*.lproj"))
    if resources:
        res["lproj set is ar, en, fr, ja"] = lprojs == LANGS
        for l in LANGS:
            try:
                s = l10n.load_strings(f"{rsrc}/{l}.lproj/Localizable.strings")
                res[f"{l}: Localizable.strings has probe.title and probe.greeting"] = {"probe.title", "probe.greeting"} <= set(s)
                d = l10n.load_plist(f"{rsrc}/{l}.lproj/Localizable.stringsdict")
                res[f"{l}: stringsdict plural entry valid, no CLDR warnings"] = "probe.items %lld" in d and l10n.validate_stringsdict(d, l) == ([], [])
                if l == "ar":
                    res["ar: strings hold right-to-left script"] = any(0x0590 <= ord(c) <= 0x08FF for v in s.values() for c in v)
            except Exception as e:  # missing or malformed file
                res[f"{l}: localisation files readable ({e.__class__.__name__})"] = False
        res["no .xcstrings source copied into the bundle"] = not glob.glob(f"{rsrc}/**/*.xcstrings", recursive=True)
        res["PrivacyInfo.xcprivacy validates"] = os.path.isfile(f"{rsrc}/PrivacyInfo.xcprivacy") and bool(l10n.load_privacy(f"{rsrc}/PrivacyInfo.xcprivacy"))
    else:
        res["no lproj directories (programmatic variant)"] = not lprojs
    if assets:
        try:
            names = {(r["facet"] or r["name"]) for r in car.parse(open(f"{rsrc}/Assets.car", "rb").read())["renditions"]}
            res["Assets.car holds Image-Scales and Colour-SRGB"] = {"Image-Scales", "Colour-SRGB"} <= names
        except Exception as e:
            res[f"Assets.car readable ({e.__class__.__name__})"] = False
    if nib:
        res["BadgeView.nib is a NIBArchive"] = open(f"{rsrc}/BadgeView.nib", "rb").read(10) == b"NIBArchive"
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("app")
    for n in ("objdump", "platform", "minos", "sdk"):
        ap.add_argument("--" + n, required=True)
    ap.add_argument("--framework", action="append", default=[])
    for n in ("resources", "nib", "assets"):
        ap.add_argument("--" + n, action="store_true")
    a = ap.parse_args()
    r = check(a.app, a.objdump, a.platform, a.minos, a.sdk, a.framework, a.resources, a.nib, a.assets)
    for k, v in r.items():
        print(("ok   " if v else "FAIL ") + k)
    sys.exit(0 if all(r.values()) else 1)


if __name__ == "__main__":
    main()
