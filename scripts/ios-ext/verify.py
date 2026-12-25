#!/usr/bin/env python3 -I
"""Assertions for the examples/ios-extensions bundle (INIX-030). Python standard library only.

  python3 -I scripts/ios-ext/verify.py BUNDLE.app --platform iphoneos|iphonesimulator [--arch arm64|arm64e] [--minos 27.0] [--sdk 27.0]
      --host-entitlements FILE --ext-entitlements FILE [--bundle-id ID]

Runs the INIX-022 bundle checker (nested layout, bundle ids, Mach-O platform), then per extension: the NSExtension dictionary and its point identifier
against the table below, placement in PlugIns, bundle id prefix, deployment target (equal to the expectation and not above the host's), Mach-O type,
architecture, platform, minos, sdk, linked frameworks, the extension entry symbol reference and the principal class. Across the bundle: every app-group
literal in each executable is entitled, extension groups are a subset of the host's, and the privacy manifest declares UserDefaults.
The point identifiers and required attributes come from Apple documentation and framework headers; no Xcode-built extension bundle was available to compare.
"""
import argparse, os, plistlib, re, struct, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "bundle"))
from check import check
from common import PLATFORMS, macho
sys.path.insert(0, os.path.join(HERE, "..", "signing"))
import siments  # noqa: E402

CPU = {"arm64": (0x0100000C, 0), "arm64e": (0x0100000C, 2)}  # cputype, cpusubtype & 0xff; 10.INIX-942: no x86_64, so an x86_64 Mach-O fails the architecture check
MH_EXECUTE = 2
# extension name -> (point identifier, principal class required, attribute that must exist in NSExtensionAttributes, frameworks the executable links, entry symbol).
# The App Intents extension is an ExtensionFoundation AppExtension (AppIntentsExtension refines it; its main() is in the SDK interface), so its entry is _EXExtensionMain.
EXPECT = {
    "Share": ("com.apple.share-services", True, "NSExtensionActivationRule", ("UIKit",), "_NSExtensionMain"),
    "Widget": ("com.apple.widgetkit-extension", False, None, ("WidgetKit", "ActivityKit", "SwiftUI"), "_NSExtensionMain"),
    "NotificationService": ("com.apple.usernotifications.service", True, None, ("UserNotifications",), "_NSExtensionMain"),
    "NotificationContent": ("com.apple.usernotifications.content-extension", True, "UNNotificationExtensionCategory", ("UserNotifications", "UserNotificationsUI", "UIKit"), "_NSExtensionMain"),
    "IntentsExt": ("com.apple.intents-service", True, "IntentsSupported", ("Intents",), "_NSExtensionMain"),
    "AppIntentsExt": ("com.apple.appintents-extension", False, None, ("AppIntents", "ExtensionFoundation"), "_EXExtensionMain"),
}
GROUP_RE = re.compile(rb"group\.[A-Za-z0-9.-]+")


def signature(rcodesign, path):
    """(code-signature identifier, app groups in the embedded entitlements) of a signed Mach-O, read with `rcodesign print-signature-info`; for a simulator
    executable signed without entitlements, the app groups of its __TEXT,__entitlements section."""
    t = subprocess.run([rcodesign, "print-signature-info", path], capture_output=True, text=True).stdout
    ent = t.split("entitlements_plist:")[1].split("entitlements_der_plist:")[0] if "entitlements_plist:" in t else ""
    m = re.search(r"^\s+identifier: (\S+)", t, re.M)
    groups = set(re.findall(r"<string>(group\.[^<]+)</string>", ent))
    if not ent.strip() and siments.simulator(path):   # 11.INIX-602: a simulator build carries them in __TEXT,__entitlements and is signed without them, as Xcode does
        groups = set((siments.linked(path) or {}).get("com.apple.security.application-groups", []))
    return (m[1] if m else None), groups


def verify(app, platform, arch="arm64", minos="27.0", sdk="27.0", host_ents=None, ext_ents=None, bundle_id="uk.co.dynacom.inix.iosext", rcodesign=None):
    """host_ents and ext_ents are parsed entitlement dictionaries; rcodesign (optional) also checks the ad hoc signatures of a signed copy. Returns {description: bool}."""
    res = check(app, platform=platform)
    ok = lambda label, cond: res.__setitem__(label, bool(cond))
    info = plistlib.load(open(os.path.join(app, "Info.plist"), "rb"))
    host_ents, ext_ents = host_ents or {}, ext_ents or {}
    hg = set(host_ents.get("com.apple.security.application-groups", []))
    ok(f"host bundle id is {bundle_id}", info.get("CFBundleIdentifier") == bundle_id)
    ok("host Info.plist has NSSupportsLiveActivities true (Live Activities)", info.get("NSSupportsLiveActivities") is True)
    ok("host entitlements name an app group starting group.", bool(hg) and all(g.startswith("group.") for g in hg))

    def macho_checks(tag, path, frameworks):
        exe = macho(path) or {}
        data = open(path, "rb").read()
        raw = struct.unpack_from("<II", data, 4) if exe else None
        cpu = (raw[0], raw[1] & 0xFF) if raw else None
        ok(f"{tag}: Mach-O architecture {arch}", cpu == CPU[arch])
        ok(f"{tag}: LC_BUILD_VERSION platform {platform} minos {minos} sdk {sdk}", exe.get("platform") == PLATFORMS[platform][2] and exe.get("minos") == minos and exe.get("sdk") == sdk)
        ok(f"{tag}: Mach-O file type is an executable (MH_EXECUTE)", exe.get("filetype") == MH_EXECUTE)
        for fw in frameworks:
            ok(f"{tag}: executable links {fw}.framework", any(d.endswith(f"/{fw}.framework/{fw}") for d in exe.get("deps", [])))
        return data

    hdata = macho_checks("host", os.path.join(app, str(info.get("CFBundleExecutable", "\0"))), ("SwiftUI", "ActivityKit", "AppIntents"))
    ok("host executable does not reference _NSExtensionMain or _EXExtensionMain", b"_NSExtensionMain" not in hdata and b"_EXExtensionMain" not in hdata)
    if rcodesign:
        ident, groups = signature(rcodesign, os.path.join(app, str(info.get("CFBundleExecutable", "\0"))))
        ok("host: signed: identifier is the bundle id", ident == bundle_id)
        ok("host: signed entitlements: app groups equal the host entitlements'", groups == hg)
    litg = {g.decode() for g in GROUP_RE.findall(hdata)}
    ok("host: every app-group literal in the executable is entitled", bool(litg) and litg <= hg)
    pm = os.path.join(app, "PrivacyInfo.xcprivacy")
    ok("privacy manifest declares UserDefaults (app group storage)", os.path.isfile(pm) and "NSPrivacyAccessedAPICategoryUserDefaults" in {a.get("NSPrivacyAccessedAPIType") for a in plistlib.load(open(pm, "rb")).get("NSPrivacyAccessedAPITypes", [])})

    # Placement: the only .appex folder names are the expected ones, all directly in PlugIns.
    found = [(os.path.relpath(os.path.join(dp, d), app), d) for dp, dn, _ in os.walk(app) for d in dn if d.endswith(".appex")]
    for rel, d in found:
        ok(f"{rel} sits in PlugIns/", os.path.dirname(rel) == "PlugIns")
    ok("exactly the expected extensions are embedded: " + ", ".join(sorted(EXPECT)), sorted(d for _, d in found) == sorted(n + ".appex" for n in EXPECT))
    ents_ok = lambda e: set(e.get("com.apple.security.application-groups", [])) <= hg and bool(e.get("com.apple.security.application-groups"))
    ok("extension entitlements: app groups are a non-empty subset of the host's", ents_ok(ext_ents))
    for name, (point, principal, attr, fws, entry) in EXPECT.items():
        p = os.path.join(app, "PlugIns", name + ".appex")
        t = name + ".appex"
        try:
            xi = plistlib.load(open(os.path.join(p, "Info.plist"), "rb"))
        except OSError:
            ok(f"{t}: Info.plist present in PlugIns/{t}", False)
            continue
        ne = xi.get("NSExtension")
        ok(f"{t}: NSExtension is a dictionary", isinstance(ne, dict))
        ne = ne if isinstance(ne, dict) else {}
        ok(f"{t}: NSExtensionPointIdentifier is {point}", ne.get("NSExtensionPointIdentifier") == point)
        ok(f"{t}: CFBundlePackageType XPC!", xi.get("CFBundlePackageType") == "XPC!")
        # 11.INIX-602: installd (iOS 27 simulator) refuses the app: "... does not have a CFBundleDisplayName key with a non-zero length string value in its Info.plist"
        ok(f"{t}: CFBundleDisplayName is a non-empty string", isinstance(xi.get("CFBundleDisplayName"), str) and bool(xi["CFBundleDisplayName"].strip()))
        ok(f"{t}: bundle id extends {bundle_id}.", str(xi.get("CFBundleIdentifier", "")).startswith(bundle_id + ".") and xi.get("CFBundleIdentifier") != bundle_id + ".")
        ok(f"{t}: MinimumOSVersion {minos}, not above the host's", xi.get("MinimumOSVersion") == minos and tuple(map(int, minos.split("."))) <= tuple(map(int, info.get("MinimumOSVersion", "99").split("."))))
        ok(f"{t}: DTPlatformName {platform}", xi.get("DTPlatformName") == platform)
        data = macho_checks(t, os.path.join(p, str(xi.get("CFBundleExecutable", "\0"))), fws)
        ok(f"{t}: executable references {entry} (extension entry point)", entry.encode() in data)
        pc = ne.get("NSExtensionPrincipalClass")
        if principal:
            m = re.fullmatch(r"(\w+)\.(\w+)", pc or "")
            ok(f"{t}: NSExtensionPrincipalClass is <module>.<class> naming a class in the executable", bool(m) and m[1] == name and m[2].encode() in data)
        else:
            ok(f"{t}: no NSExtensionPrincipalClass (SwiftUI/AppIntents entry)", pc is None)
        if attr:
            ok(f"{t}: NSExtensionAttributes has {attr}", attr in (ne.get("NSExtensionAttributes") or {}))
        if rcodesign:
            ident, groups = signature(rcodesign, os.path.join(p, str(xi.get("CFBundleExecutable", "\0"))))
            ok(f"{t}: signed: identifier is the bundle id", ident == xi.get("CFBundleIdentifier"))
            ok(f"{t}: signed entitlements: app groups equal the extension entitlements' and are a subset of the host's", groups == set(ext_ents.get("com.apple.security.application-groups", [])) and groups <= hg)
        g = {x.decode() for x in GROUP_RE.findall(data)}
        ok(f"{t}: every app-group literal in the executable is in the extension entitlements", g <= set(ext_ents.get("com.apple.security.application-groups", [])))
    return res


if __name__ == "__main__":
    a = argparse.ArgumentParser(); a.add_argument("bundle"); a.add_argument("--platform", required=True, choices=("iphoneos", "iphonesimulator"))
    a.add_argument("--arch", default="arm64", choices=sorted(CPU)); a.add_argument("--minos", default="27.0"); a.add_argument("--sdk", default="27.0")
    a.add_argument("--host-entitlements", required=True); a.add_argument("--ext-entitlements", required=True); a.add_argument("--bundle-id", default="uk.co.dynacom.inix.iosext"); a.add_argument("--signed", metavar="RCODESIGN", help="also check the ad hoc signatures")
    a = a.parse_args()
    r = verify(a.bundle, a.platform, a.arch, a.minos, a.sdk, plistlib.load(open(a.host_entitlements, "rb")), plistlib.load(open(a.ext_entitlements, "rb")), a.bundle_id, a.signed)
    for k, v in r.items():
        print(("ok   " if v else "FAIL ") + k)
    print(f"{sum(r.values())}/{len(r)} checks hold")
    sys.exit(0 if all(r.values()) else 1)
