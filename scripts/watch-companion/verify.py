"""INIX-036 assertions on an assembled companion bundle, on top of the INIX-022 checker: the keys that pair the watch app with the iPhone app,
its place in Watch/, and the Mach-O platform, minos and sdk of both executables. Returns a list of errors; empty means the bundle is right."""
import os, plistlib, sys, zipfile
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(HERE, "../bundle")); sys.path.insert(0, HERE)
from common import macho
from specs import IOS_ID, WATCH_ID, FAMILIES

PLATFORM_ID = {"iphoneos": 2, "iphonesimulator": 7, "watchos": 4, "watchsimulator": 9}


def _info(app): return plistlib.load(open(os.path.join(app, "Info.plist"), "rb"))


def _macho_errors(app, label, plat, minos, sdk="27.0"):
    info = _info(app); m = macho(os.path.join(app, info["CFBundleExecutable"]))
    if not m: return [f"{label}: executable is not a Mach-O"]
    return ([f"{label}: Mach-O platform {m['platform']} != {PLATFORM_ID[plat]} ({plat})"] if m["platform"] != PLATFORM_ID[plat] else []) + \
           ([f"{label}: Mach-O minos {m['minos']} != {minos}"] if m["minos"] != minos else []) + ([f"{label}: Mach-O sdk {m['sdk']} != {sdk}"] if m["sdk"] != sdk else [])


def bundle_errors(root, family, mode, ios_min="17.0", watch_min="10.0", ios_sdk="27.0"):   # 5.INIX-518: the stable pin ships iPhoneOS 27.1 (WatchOS stays 27.0), build.py passes it
    """root: CompanionPhone.app. mode: companion or independent."""
    ip, wp = FAMILIES[family]; errs = []; info = _info(root)
    if info.get("CFBundleIdentifier") != IOS_ID: errs.append(f"iOS bundle id {info.get('CFBundleIdentifier')} != {IOS_ID}")
    errs += _macho_errors(root, "iOS app", ip, ios_min, sdk=ios_sdk)
    apps = sorted(os.path.relpath(os.path.join(dp, d), root) for dp, dn, _ in os.walk(root) for d in dn if d.endswith(".app"))
    outside = [a for a in apps if not a.startswith("Watch" + os.sep)]
    errs += [f"app bundle outside Watch/: {a}" for a in outside]
    inside = [a for a in apps if a.startswith("Watch" + os.sep)]
    if inside != ["Watch/CompanionWatch.app"]: return errs + [f"Watch/ must hold exactly CompanionWatch.app, found {inside}"]
    w = os.path.join(root, inside[0]); wi = _info(w)
    if wi.get("WKApplication") is not True: errs.append("watch app: WKApplication is not true")
    if wi.get("WKCompanionAppBundleIdentifier") != IOS_ID: errs.append(f"watch app: WKCompanionAppBundleIdentifier {wi.get('WKCompanionAppBundleIdentifier')!r} != {IOS_ID!r}")  # also in independent mode
    if not str(wi.get("CFBundleIdentifier", "")).startswith(IOS_ID + "."): errs.append(f"watch app: bundle id {wi.get('CFBundleIdentifier')} is not under {IOS_ID}.")
    if wi.get("CFBundleIdentifier") != WATCH_ID: errs.append(f"watch app: bundle id {wi.get('CFBundleIdentifier')} != {WATCH_ID}")
    if wi.get("WKWatchOnly"): errs.append("watch app: WKWatchOnly is set on a companion app")
    ind = wi.get("WKRunsIndependentlyOfCompanionApp")
    if mode == "independent" and ind is not True: errs.append("independent mode: WKRunsIndependentlyOfCompanionApp is not true")
    if mode == "companion" and ind is not None: errs.append("companion mode: WKRunsIndependentlyOfCompanionApp must be absent")
    errs += _macho_errors(w, "watch app", wp, watch_min)
    return errs


def ipa_errors(ipa):
    """The IPA holds Payload/CompanionPhone.app/Watch/CompanionWatch.app/CompanionWatch and nothing watch-related elsewhere."""
    names = zipfile.ZipFile(ipa).namelist(); w = "Payload/CompanionPhone.app/Watch/CompanionWatch.app/"
    errs = [] if w + "CompanionWatch" in names and w + "Info.plist" in names else ["IPA lacks Watch/CompanionWatch.app"]
    return errs + [f"IPA holds {n} outside Watch/" for n in names if "CompanionWatch.app/" in n and not n.startswith(w)]
