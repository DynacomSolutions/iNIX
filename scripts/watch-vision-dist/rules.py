"""Distribution rules for watchOS and visionOS packages (8.INIX-044). Pure functions that return lists of errors; empty means the package fits the rule.

Variants: phone (iPhone app that embeds a watch app in Watch/), watch-companion, watch-independent (both nested in Watch/), watch-standalone (watchOS-only app with no iPhone
app) and vision. The Info.plist key names and values come from Apple documentation (WKApplication, WKCompanionAppBundleIdentifier, WKRunsIndependentlyOfCompanionApp, WKWatchOnly,
UIDeviceFamily, UIRequiredDeviceCapabilities) and from the INIX-022 platform table; none of the rules was compared with App Store Connect, which needs an account (8.INIX-266),
or with an Xcode-built watch-only or visionOS sample (8.INIX-268: docs/research/inix-268-watch-vision-compare.md). A passing result means the package fits these rules, not that Apple accepts it.
"""
import os, plistlib, zipfile

VARIANTS = ("phone", "watch-companion", "watch-independent", "watch-standalone", "vision")
PLATFORM = {"phone": ("iphoneos", "iphonesimulator"), "vision": ("xros", "xrsimulator"), "watch-companion": ("watchos", "watchsimulator"),
            "watch-independent": ("watchos", "watchsimulator"), "watch-standalone": ("watchos", "watchsimulator")}
FAMILY = {"phone": 1, "vision": 7}  # a phone app must support iPhone (1); watch apps are [4]
# 8.INIX-268: Apple's own IOS_APP_STORE profiles for dev.inix.throwaway (iPhone app, visionOS app) and dev.inix.throwaway.watchkitapp (watch app) read `Platform` = ['iOS', 'xrOS', 'visionOS'] and carry
# no ProvisionedDevices. There is no watchOS profile type or value: a watch app takes the iOS profile, a visionOS app the same iOS profile.
APPLE_PROFILE_PLATFORM = ["iOS", "xrOS", "visionOS"]
PROFILE_PLATFORM = {"phone": {"iOS"}, "watch-companion": {"iOS"}, "watch-independent": {"iOS"}, "watch-standalone": {"iOS"}, "vision": {"xrOS", "visionOS"}}   # one of these must be listed
WATCH_KEYS = ("WKApplication", "WKCompanionAppBundleIdentifier", "WKRunsIndependentlyOfCompanionApp", "WKWatchOnly")


def info_errors(variant, info, host_id=None):
    """Submission-shape Info.plist rules for one bundle. host_id: bundle id of the iPhone app for the nested watch variants."""
    e = []; plat = info.get("DTPlatformName"); fam = info.get("UIDeviceFamily")
    if plat not in PLATFORM[variant]: e.append(f"DTPlatformName {plat!r} is not one of {PLATFORM[variant]}")
    if not isinstance(info.get("MinimumOSVersion"), str) or not info["MinimumOSVersion"]: e.append("MinimumOSVersion is missing")
    if variant == "phone":
        if not isinstance(fam, list) or 1 not in fam: e.append(f"UIDeviceFamily {fam!r} does not include 1 (iPhone)")
        e += [f"phone app carries {k}" for k in WATCH_KEYS if k in info]
    elif variant == "vision":
        if fam != [7]: e.append(f"UIDeviceFamily {fam!r} != [7]")
        e += [f"vision app carries {k}" for k in WATCH_KEYS if k in info]
        caps = info.get("UIRequiredDeviceCapabilities")
        if caps is not None and not (isinstance(caps, (list, dict)) and all(isinstance(c, str) and c for c in caps)): e.append("UIRequiredDeviceCapabilities is not a list of names")
    else:
        if fam != [4]: e.append(f"UIDeviceFamily {fam!r} != [4]")
        if info.get("WKApplication") is not True: e.append("WKApplication is not true")
        comp, ind, only = info.get("WKCompanionAppBundleIdentifier"), info.get("WKRunsIndependentlyOfCompanionApp"), info.get("WKWatchOnly")
        if variant == "watch-standalone":
            if comp is not None: e.append(f"standalone watch app names a companion {comp!r}")
            if ind is not True and only is not True: e.append("standalone watch app has neither WKRunsIndependentlyOfCompanionApp nor WKWatchOnly set to true")
        else:
            if comp != host_id: e.append(f"WKCompanionAppBundleIdentifier {comp!r} != {host_id!r}")  # also when it runs independently
            if only: e.append("WKWatchOnly is set on a watch app that has a companion")
            if not str(info.get("CFBundleIdentifier", "")).startswith(f"{host_id}."): e.append(f"bundle id {info.get('CFBundleIdentifier')!r} is not under {host_id}.")
            if variant == "watch-independent" and ind is not True: e.append("WKRunsIndependentlyOfCompanionApp is not true")
            if variant == "watch-companion" and ind is not None: e.append("WKRunsIndependentlyOfCompanionApp must be absent")
    return e


def tree_errors(root, variant):
    """Layout of an .app: the phone app holds exactly one watch app in Watch/; every other variant holds no nested .app at all."""
    apps = sorted(os.path.relpath(os.path.join(d, n), root) for d, ns, _ in os.walk(root) for n in ns if n.endswith(".app"))
    if variant == "phone":
        out = [a for a in apps if not a.startswith("Watch" + os.sep)]
        return [f"app bundle outside Watch/: {a}" for a in out] + ([] if len([a for a in apps if a not in out]) == 1 else [f"Watch/ must hold exactly one app, found {apps}"])
    return [f"{variant} bundle holds a nested app: {a}" for a in apps]


def ipa_errors(ipa, variant):
    """Payload/ holds one .app; any watch app sits under Payload/X.app/Watch/; nothing else is an .app at the archive top."""
    names = zipfile.ZipFile(ipa).namelist(); tops = {n.split("/")[1] for n in names if n.startswith("Payload/") and n.count("/") >= 2}
    e = [] if len(tops) == 1 and next(iter(tops)).endswith(".app") else [f"Payload/ must hold exactly one .app, found {sorted(tops)}"]
    if not tops: return e
    top = f"Payload/{sorted(tops)[0]}/"; nested = {n[len(top):].split("/")[1] for n in names if n.startswith(top + "Watch/") and n.count("/") > top.count("/") + 1}
    if variant == "phone" and len(nested) != 1: e.append(f"Watch/ must hold exactly one app, found {sorted(nested)}")
    if variant != "phone" and any(n.startswith(top) and ".app/" in n[len(top):] for n in names): e.append(f"{variant} IPA holds a nested app")
    return e


def platform_errors(label, prof, variant):
    """The profile's `Platform` must list a platform that variant installs on (Apple's values: APPLE_PROFILE_PLATFORM). A tvOS or macOS profile never fits a watch or visionOS bundle."""
    got = set(prof.get("Platform") or [])
    return [] if got & PROFILE_PLATFORM[variant] else [f"{label}: profile Platform {sorted(got)} lists none of {sorted(PROFILE_PLATFORM[variant])}"]


def profile_errors(items, kind, now, signlib, team=None):
    """items: [(label, bundle_id, profile dict, certificate PEM bytes, requested entitlements)]. kind: development or distribution.
    Every signed bundle needs a profile whose App ID covers its own id; one team throughout; a distribution (submission) profile has no device list and no get-task-allow."""
    e = []; teams = set()
    for label, bid, prof, cert, ents in items:
        try: rep = signlib.validate(prof, cert, bid, ents, now, None, team); teams.add(rep["team"])
        except signlib.Reject as r: e.append(f"{label}: {str(r).splitlines()[0]}"); continue
        pe = prof.get("Entitlements", {})
        if kind == "distribution":
            if prof.get("ProvisionedDevices") or prof.get("ProvisionsAllDevices"): e.append(f"{label}: distribution profile carries a device list")
            if pe.get("get-task-allow") is True: e.append(f"{label}: distribution profile grants get-task-allow")
            if "1.2.840.113635.100.6.1.4" not in signlib.cert_info(cert)["apple_oids"]: e.append(f"{label}: signing certificate is not a distribution certificate")
        elif not prof.get("ProvisionedDevices"): e.append(f"{label}: development profile lists no device")
    if len(teams) > 1: e.append(f"bundles are signed by different teams {sorted(teams)}")
    return e
