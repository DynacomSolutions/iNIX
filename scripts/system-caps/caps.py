#!/usr/bin/env python3
"""Check that an assembled app bundle declares everything its linked capabilities need (INIX-027). Stdlib plus scripts/bundle and scripts/l10n.

  python3 -I caps.py BUNDLE.app --entitlements FILE [--ext-entitlements NAME=FILE ...] [--aasa FILE] [--storekit FILE]
Capabilities are read from the executable (linked frameworks and string literals), not from a list the author supplies, so a missing key cannot hide.
Exit 0 only if every check holds. Signing and provisioning are not touched: entitlements are checked against the capability map only.
"""
import argparse, csv, glob, json, os, plistlib, re, sys
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [os.path.join(ROOT, "scripts/bundle"), os.path.join(ROOT, "scripts/l10n")]
from common import PLATFORMS, layout, macho
import check as bundle_check
import l10n

# Entitlement key -> capability. Mirrors CAPABILITIES in scripts/signing/signlib.py (INIX-039) for the keys used here; selftest.py compares the two maps.
ENTITLEMENT_MAP = {"aps-environment": "Push Notifications", "com.apple.developer.aps-environment": "Push Notifications",
                   "com.apple.developer.associated-domains": "Associated Domains", "com.apple.security.application-groups": "App Groups",
                   "com.apple.developer.icloud-container-identifiers": "iCloud", "com.apple.developer.icloud-services": "iCloud",
                   "keychain-access-groups": "Keychain Sharing", "com.apple.developer.applesignin": "Sign in with Apple", "com.apple.developer.healthkit": "HealthKit",
                   "com.apple.developer.homekit": "HomeKit", "com.apple.developer.siri": "Siri"}
def self_asserted(k): return k.startswith("com.apple.security.") and k != "com.apple.security.application-groups"  # macOS sandbox switches need no profile

FRAMEWORK_CAP = {"UserNotifications": "notifications", "BackgroundTasks": "background", "AppIntents": "app-intents", "StoreKit": "storekit",
                 "CloudKit": "cloudkit", "CoreLocation": "location"}
CAP_CSV = {"notifications": "usernotifications", "background": "backgroundtasks", "app-intents": "appintents", "storekit": "storekit", "cloudkit": "cloudkit",
           "location": "corelocation", "universal-links": "universal-links", "app-groups": "app-groups"}
CSV_COLUMN = {"iphoneos": "iOS", "iphonesimulator": "iOS", "macosx": "macOS", "appletvos": "tvOS", "watchos": "watchOS", "xros": "visionOS"}
# Extension point -> (framework the executable must link, platforms where this repository builds it)
EXT_POINTS = {"com.apple.usernotifications.service": ("UserNotifications", {"iphoneos", "iphonesimulator", "macosx"}),
              "com.apple.widgetkit-extension": ("WidgetKit", {"iphoneos", "iphonesimulator", "macosx"})}
FW_RE = re.compile(r"/System/Library/Frameworks/(\w+)\.framework/")

def family(platform): return "macos" if platform == "macosx" else "ios"
def inventory(root=ROOT):
    return {r["id"]: r for r in csv.DictReader(open(os.path.join(root, "docs/research/inix-003-api-inventory.csv"), encoding="utf-8"))}
def frameworks(mo): return {m[1] for d in mo["deps"] if (m := FW_RE.match(d))}

def check(app, platform, ents, ext_ents=None, aasa=None, storekit=None, inv=None, res=None):
    """ents: parsed entitlements of the app; ext_ents: {appex file name: parsed entitlements}. Returns {description: bool}."""
    res = {} if res is None else res; inv = inv or inventory(); ext_ents = ext_ents or {}
    def ok(n, c): res[n] = bool(c)
    L = layout(platform, "app"); fam = family(platform)
    info = plistlib.load(open(os.path.join(app, L["info"]), "rb")); data = open(os.path.join(app, L["exe_dir"], info["CFBundleExecutable"]), "rb").read()
    mo = macho(os.path.join(app, L["exe_dir"], info["CFBundleExecutable"])); fws = frameworks(mo) if mo else set()
    ok("executable is a Mach-O", mo is not None)
    # 1. Entitlements against the capability map.
    for k in sorted(ents):
        ok(f"entitlement {k} is in the capability map", k in ENTITLEMENT_MAP or self_asserted(k))
    caps = {FRAMEWORK_CAP[f] for f in fws if f in FRAMEWORK_CAP}
    push = b"registerForRemoteNotifications" in data
    groups = set(re.findall(rb"group\.[A-Za-z0-9.-]+", data)); ents_groups = set(ents.get("com.apple.security.application-groups", []))
    # 2. Availability on this platform, from the 003 inventory.
    for c in sorted(caps):
        cell = inv[CAP_CSV[c]][CSV_COLUMN[platform]]
        ok(f"{c} is available on {platform} (inventory says {cell})", cell != "unavailable")
    # 3. Per-capability requirements.
    ok("push: aps entitlement when the app registers for remote notifications",
       not push or ents.get("com.apple.developer.aps-environment" if fam == "macos" else "aps-environment") in ("development", "production"))
    if "background" in caps:
        modes, ids = info.get("UIBackgroundModes"), info.get("BGTaskSchedulerPermittedIdentifiers")
        ok("background: UIBackgroundModes lists fetch and processing", isinstance(modes, list) and {"fetch", "processing"} <= set(modes))
        ok("background: BGTaskSchedulerPermittedIdentifiers is a non-empty list", isinstance(ids, list) and bool(ids))
        ok("background: every permitted identifier is a literal in the executable", isinstance(ids, list) and all(i.encode() in data for i in ids))
    if "UIBackgroundModes" in info:
        ok("UIBackgroundModes holds known values", set(info["UIBackgroundModes"]) <= {"audio", "fetch", "processing", "remote-notification", "location", "voip", "bluetooth-central", "bluetooth-peripheral", "external-accessory"})
    if "cloudkit" in caps:
        svc, cont = ents.get("com.apple.developer.icloud-services", []), ents.get("com.apple.developer.icloud-container-identifiers", [])
        ok("cloudkit: icloud-services contains CloudKit", "CloudKit" in svc)
        ok("cloudkit: every iCloud container literal in the executable is entitled", all(c.decode() in cont for c in re.findall(rb"iCloud\.[A-Za-z0-9.-]+", data)) and bool(cont))
    ok("app-groups: every group literal in the executable is entitled", all(g.decode() in ents_groups for g in groups))
    if ents_groups:
        ok("app-groups: ids start with group. (iOS family) or group./team prefix (macOS)", all(g.startswith("group.") or (fam == "macos" and re.match(r"[A-Z0-9]{10}\.", g)) for g in ents_groups))
    if "location" in caps:
        ok("location: NSLocationWhenInUseUsageDescription is a non-empty string", isinstance(info.get("NSLocationWhenInUseUsageDescription"), str) and bool(info["NSLocationWhenInUseUsageDescription"].strip()))
    # Usage strings by source scan too is done by l10n.py usage in run.py; here the binary decides.
    ad = ents.get("com.apple.developer.associated-domains", []); schemes = [s for t in info.get("CFBundleURLTypes", []) for s in t.get("CFBundleURLSchemes", [])]
    if ad or schemes or b"applinks:" in data:
        ok("links: associated-domains has an applinks entry", any(x.startswith("applinks:") for x in ad))
        ok("links: every applinks host is a literal in the executable", all(x[9:].encode() in data for x in ad if x.startswith("applinks:")))
        ok("links: a URL scheme is declared and used by the executable", bool(schemes) and all(s.encode() in data for s in schemes))
        ok("links: no entry other than applinks, webcredentials, activitycontinuation, appclips", all(re.match(r"(applinks|webcredentials|activitycontinuation|appclips):[^/\s]+$", x) for x in ad))
    if aasa:
        ids = [i for d in json.load(open(aasa))["applinks"]["details"] for i in d["appIDs"]]
        ok("links: AASA appIDs end in the bundle identifier", bool(ids) and all(i.endswith("." + info["CFBundleIdentifier"]) and re.match(r"[A-Z0-9]{10}\.", i) for i in ids))
    if storekit and "storekit" in caps:
        pids = {p["productID"] for p in json.load(open(storekit)).get("products", [])}
        lits = set(re.findall(rb"uk\.co\.dynacom\.inix\.syscaps\.pro\b", data))
        ok("storekit: product ids in the executable exist in the StoreKit configuration", bool(lits) and all(x.decode() in pids for x in lits))
    # 4. Privacy manifest.
    pm = os.path.join(app, L["res"], "PrivacyInfo.xcprivacy"); ok("privacy manifest is in the resources folder", os.path.isfile(pm))
    if os.path.isfile(pm):
        d = l10n.load_plist(pm); errs, _ = l10n.validate_privacy(d); ok("privacy manifest is valid" + ("".join("; " + e for e in errs)), not errs)
        have = {a.get("NSPrivacyAccessedAPIType") for a in d.get("NSPrivacyAccessedAPITypes", [])}
        ok("privacy: UserDefaults is declared when an app group is used", not groups or "NSPrivacyAccessedAPICategoryUserDefaults" in have)
    # 5. Extensions.
    host_info_id = info["CFBundleIdentifier"]
    for dp, dn, _ in os.walk(app):
        for d in list(dn):
            if d.endswith(".appex"):
                dn.remove(d); rel = os.path.relpath(os.path.join(dp, d), app)
                ok(f"extension {rel} sits in {L['plugins']}", os.path.relpath(dp, app) == L["plugins"])
                xl = layout(platform, "appex"); p = os.path.join(dp, d)
                try: xi = plistlib.load(open(os.path.join(p, xl["info"]), "rb"))
                except OSError: ok(f"extension {rel} has an Info.plist at {xl['info']}", False); continue
                ne = xi.get("NSExtension", {}); pt = ne.get("NSExtensionPointIdentifier")
                ok(f"extension {d} has a known extension point ({pt})", pt in EXT_POINTS)
                if pt not in EXT_POINTS: continue
                fw, plats = EXT_POINTS[pt]
                ok(f"extension {d}: point {pt} is built for {platform}", platform in plats)
                xmo = macho(os.path.join(p, xl["exe_dir"], xi["CFBundleExecutable"]))
                ok(f"extension {d}: executable links {fw}", xmo is not None and fw in frameworks(xmo))
                ok(f"extension {d}: bundle id extends {host_info_id}", xi["CFBundleIdentifier"].startswith(host_info_id + "."))
                if pt == "com.apple.usernotifications.service": ok(f"extension {d}: NSExtensionPrincipalClass is set", bool(ne.get("NSExtensionPrincipalClass")))
                e = ext_ents.get(d)
                if e is not None:
                    for k in e: ok(f"extension {d}: entitlement {k} is in the capability map", k in ENTITLEMENT_MAP or self_asserted(k))
                    ok(f"extension {d}: app groups are a subset of the host's", set(e.get("com.apple.security.application-groups", [])) <= ents_groups)
    return res

def main(argv=None):
    a = argparse.ArgumentParser(); a.add_argument("bundle"); a.add_argument("--entitlements", required=True); a.add_argument("--ext-entitlements", action="append", default=[])
    a.add_argument("--aasa"); a.add_argument("--storekit"); a.add_argument("--platform"); a = a.parse_args(argv)
    res = bundle_check.check(a.bundle, platform=a.platform)
    plat = a.platform or next(k for k, v in PLATFORMS.items() if v[0] == plistlib.load(open(os.path.join(a.bundle, bundle_check.find_info(a.bundle)), "rb"))["CFBundleSupportedPlatforms"][0])
    ext = {n: plistlib.load(open(f, "rb")) for n, f in (x.split("=", 1) for x in a.ext_entitlements)}
    check(a.bundle, plat, plistlib.load(open(a.entitlements, "rb")), ext, a.aasa, a.storekit, res=res)
    for k, v in res.items(): print(("ok   " if v else "FAIL ") + k)
    print(f"{sum(res.values())}/{len(res)} checks hold"); return 0 if all(res.values()) else 1

if __name__ == "__main__": sys.exit(main())
