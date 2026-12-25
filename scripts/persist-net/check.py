#!/usr/bin/env python3
"""5.INIX-024: check a persistence/networking/security probe bundle against what its sources need (nothing is executed).

  python3 -I check.py APP --sources FILE... --entitlements FILE --objdump llvm-objdump --platform ios --minos 17.0 --sdk 27.0 [--framework Security]...
From the sources, `requirements()` derives the Info.plist keys, usage strings, entitlements and privacy-manifest categories the APIs need;
`check_requirements()` reports each one the bundle lacks. The map is a hand-written subset of Apple's documentation, not the full catalogue.
Exit 0 only if every check holds. Entitlements are only presence-checked here; matching them to a profile is scripts/signing (INIX-039).
"""
import argparse, os, plistlib, re, subprocess, sys

PLAT = {"ios": "iPhoneOS", "iossimulator": "iPhoneSimulator", "tvos": "AppleTVOS", "macos": "MacOSX"}
# (source regex, kind, key, platforms or None for all, why). kinds: info, usage (non-empty string), ent (non-empty entitlement), privacy (API category)
RULES = [
    (r"\bURLSession\b|\bNWConnection\b", "info", "NSAppTransportSecurity", None, "ATS policy must be explicit"),
    (r"\bNWBrowser\b|\bNWListener\b", "usage", "NSLocalNetworkUsageDescription", None, "local network access prompt"),
    (r"\bNWBrowser\b|\bNWListener\b.*service", "info", "NSBonjourServices", None, "Bonjour service types"),
    (r"\.biometry(Any|CurrentSet)\b|\bLAContext\b", "usage", "NSFaceIDUsageDescription", ("ios", "iossimulator", "macos"), "Face ID prompt"),
    (r"kSecAttrAccessGroup", "ent", "keychain-access-groups", None, "keychain access group"),
    (r"forSecurityApplicationGroupIdentifier|UserDefaults\(suiteName", "ent", "com.apple.security.application-groups", None, "app group container"),
    (r"\bUserDefaults\b", "privacy", "NSPrivacyAccessedAPICategoryUserDefaults", None, "required-reason API"),
    (r"volumeAvailableCapacity|systemFreeSize", "privacy", "NSPrivacyAccessedAPICategoryDiskSpace", None, "required-reason API"),
    (r"\.modificationDate|contentModificationDateKey|creationDateKey|attributesOfItem", "privacy", "NSPrivacyAccessedAPICategoryFileTimestamp", None, "required-reason API"),
    (r"\bURLSession\b|\bNW(Connection|Browser)\b", "ent", "com.apple.security.network.client", ("macos",), "App Sandbox outgoing connections"),
    (r"\bNWListener\b", "ent", "com.apple.security.network.server", ("macos",), "App Sandbox incoming connections"),
    (r"bookmarkData\(options: \.withSecurityScope", "ent", "com.apple.security.files.user-selected.read-write", ("macos",), "sandboxed user-selected files"),
]


def requirements(text, platform):
    return sorted({(kind, key, why) for rx, kind, key, plats, why in RULES if (plats is None or platform in plats) and re.search(rx, text, re.S)})


def ats_problems(ats):
    if not isinstance(ats, dict):
        return ["NSAppTransportSecurity is not a dictionary"]
    return ["NSAppTransportSecurity: NSAllowsArbitraryLoads is true"] if ats.get("NSAllowsArbitraryLoads") is True else []


def check_requirements(reqs, info, ents, privacy, platform):
    errs, cats = [], {a.get("NSPrivacyAccessedAPIType"): a.get("NSPrivacyAccessedAPITypeReasons") for a in privacy.get("NSPrivacyAccessedAPITypes", [])}
    for kind, key, why in reqs:
        if kind == "info" and key not in info:
            errs.append(f"Info.plist lacks {key} ({why})")
        elif kind == "usage" and not (isinstance(info.get(key), str) and info[key].strip()):
            errs.append(f"Info.plist lacks a non-empty {key} ({why})")
        elif kind == "ent" and not ents.get(key):
            errs.append(f"entitlements lack {key} ({why})")
        elif kind == "privacy" and not cats.get(key):
            errs.append(f"PrivacyInfo.xcprivacy lacks {key} with a reason ({why})")
    if "NSAppTransportSecurity" in info:
        errs += ats_problems(info["NSAppTransportSecurity"])
    if privacy.get("NSPrivacyTracking") is not False:
        errs.append("PrivacyInfo.xcprivacy: NSPrivacyTracking is not false")
    return errs


def check_macho(app, objdump, platform, minos, sdk, frameworks):
    mac = platform == "macos"
    root = f"{app}/Contents" if mac else app
    info = plistlib.load(open(f"{root}/Info.plist", "rb"))
    exe = f"{root}/{'MacOS/' if mac else ''}{info['CFBundleExecutable']}"
    hdr = subprocess.run([objdump, "--macho", "--private-headers", exe], capture_output=True, text=True).stdout
    dyl = subprocess.run([objdump, "--macho", "--dylibs-used", exe], capture_output=True, text=True).stdout
    bv = re.search(r"cmd LC_BUILD_VERSION\s+cmdsize \d+\s+platform (\S+)\s+sdk (\S+)\s+minos (\S+)", hdr)
    r = {"Mach-O arm64 EXECUTE": re.search(r"^MH_MAGIC_64\s+ARM64\s+\S+\s+\S+\s+EXECUTE\s", hdr, re.M) is not None,
         f"LC_BUILD_VERSION platform {platform}": bool(bv) and bv[1].lower().replace("_", "") == platform,
         f"LC_BUILD_VERSION minos {minos}": bool(bv) and bv[3] == minos, f"LC_BUILD_VERSION sdk {sdk}": bool(bv) and bv[2] == sdk,
         f"CFBundleSupportedPlatforms is {PLAT[platform]}": info.get("CFBundleSupportedPlatforms") == [PLAT[platform]]}
    for fw in frameworks:
        r[f"links {fw}"] = f"{fw}.framework" in dyl or f"lib{fw}." in dyl
    return r, info


def load_bundle(app, platform):
    root = f"{app}/Contents" if platform == "macos" else app
    rsrc = f"{root}/Resources" if platform == "macos" else root
    return plistlib.load(open(f"{root}/Info.plist", "rb")), plistlib.load(open(f"{rsrc}/PrivacyInfo.xcprivacy", "rb"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("app")
    for n in ("entitlements", "objdump", "platform", "minos", "sdk"):
        ap.add_argument("--" + n, required=True)
    ap.add_argument("--sources", nargs="+", required=True)
    ap.add_argument("--framework", action="append", default=[])
    ap.add_argument("--resource", action="append", default=[], help="file or directory that must exist in the resources folder")
    a = ap.parse_args()
    res, info = check_macho(a.app, a.objdump, a.platform, a.minos, a.sdk, a.framework)
    _, privacy = load_bundle(a.app, a.platform)
    rsrc = f"{a.app}/Contents/Resources" if a.platform == "macos" else a.app
    for x in a.resource:
        res[f"resource {x} present"] = os.path.exists(f"{rsrc}/{x}")
    reqs = requirements("".join(open(s, encoding="utf-8").read() for s in a.sources), a.platform)
    problems = check_requirements(reqs, info, plistlib.load(open(a.entitlements, "rb")), privacy, a.platform)
    for k, v in res.items():
        print(("ok   " if v else "FAIL ") + k)
    for kind, key, _ in reqs:
        print(("FAIL " if any(key in p for p in problems) else "ok   ") + f"{kind} {key}")
    for p in problems:
        print("FAIL", p)
    sys.exit(0 if all(res.values()) and not problems else 1)


if __name__ == "__main__":
    main()
