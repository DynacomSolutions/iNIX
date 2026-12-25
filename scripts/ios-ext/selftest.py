#!/usr/bin/env python3 -I
"""Offline self-test for verify.py (INIX-030): a synthetic iOS bundle with the six extensions passes, and each required property, removed, is rejected.

  python3 -I scripts/ios-ext/selftest.py
No SDK and no Apple tool: Mach-O files are load-command-only fixtures with the literals the checks look for appended. Scratch goes under $INIX_TEST_TMPDIR and is removed afterwards.
"""
import json, os, plistlib, shutil, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.join(HERE, "..", "..")
sys.path[:0] = [os.path.join(REPO, "scripts", "bundle"), HERE]
from assemble import assemble
from common import make_macho
import verify

EX = os.path.join(REPO, "examples", "ios-extensions")
CFG = json.load(open(f"{EX}/config/info.json"))
BID, GROUP = "uk.co.dynacom.inix.iosext", "group.uk.co.dynacom.inix.iosext"
T = tempfile.mkdtemp(prefix="inix030-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
fails = []
fw = lambda names: [f"/System/Library/Frameworks/{n}.framework/{n}" for n in names] + ["/usr/lib/libSystem.B.dylib"]


def expect(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


def exe(path, deps, tail, cpu=(0x0100000C, 0), platform="iphoneos"):
    open(path, "wb").write(make_macho(platform, deps=deps, minos=(27, 0), cpu=cpu) + tail)


def build(tag, platform="iphoneos", arch="arm64"):
    d = os.path.join(T, tag); os.makedirs(d)
    cpu = (0x0100000C, 0) if arch == "arm64" else (0x01000007, 3)
    exe(f"{d}/Host", fw(["SwiftUI", "ActivityKit", "AppIntents", "Foundation"]), GROUP.encode(), cpu, platform)
    plugins = []
    for n, (point, principal, attr, fws, entry) in verify.EXPECT.items():
        exe(f"{d}/{n}", fw(fws), entry.encode() + b"\0" + GROUP.encode() + b"\0" + n.encode() + b"Class", cpu, platform)
        info = json.loads(json.dumps(CFG["extensions"][n]))
        if principal:  # the sources name <module>.<class>; the fixture carries the class name
            info["NSExtension"]["NSExtensionPrincipalClass"] = f"{n}.{n}Class"
        plugins.append(dict(kind="appex", platform=platform, name=n, bundle_id=f"{BID}.{n.lower()}", executable=f"{d}/{n}", min_os="27.0", sdk={"canonical": f"{platform}27.0", "version": "27.0"}, info=info))
    spec = dict(kind="app", platform=platform, name="IOSExt", bundle_id=BID, executable=f"{d}/Host", min_os="27.0", sdk={"canonical": f"{platform}27.0", "version": "27.0"},
                info=CFG["host"], privacy=f"{EX}/config/PrivacyInfo.xcprivacy", plugins=plugins)
    return assemble(spec, d)


H, E = (plistlib.load(open(f"{EX}/config/{n}.entitlements", "rb")) for n in ("host", "extension"))


def failed(app, h=H, e=E, **kw):
    return [k for k, v in verify.verify(app, kw.pop("platform", "iphoneos"), host_ents=h, ext_ents=e, **kw).items() if not v]


def edit(app, rel, fn):
    p = f"{app}/{rel}/Info.plist" if rel else f"{app}/Info.plist"
    i = plistlib.load(open(p, "rb")); fn(i); plistlib.dump(i, open(p, "wb"))


def ext(name, fn):
    return lambda a: edit(a, f"PlugIns/{name}.appex", fn)


def move(a):
    os.makedirs(f"{a}/Frameworks"); shutil.move(f"{a}/PlugIns/Share.appex", f"{a}/Frameworks/Share.appex")


try:
    for plat, arch in (("iphoneos", "arm64"), ("iphonesimulator", "arm64")):
        app = build(f"good-{plat}-{arch}", plat, arch); f = failed(app, platform=plat, arch=arch)
        expect(not f, f"{plat} {arch} bundle passes ({len(verify.verify(app, plat, arch, host_ents=H, ext_ents=E))} checks)" + (f": {f[:2]}" if f else ""))
    good = build("good")
    expect(any("platform iphonesimulator" in k for k in failed(good, platform="iphonesimulator")), "device bundle asserted as a simulator bundle is rejected")
    expect(any("architecture arm64" in k for k in failed(build("x86-sim", "iphonesimulator", "x86_64"), platform="iphonesimulator", arch="arm64")), "an x86_64 bundle is rejected (arm64 only, 10.INIX-942)")
    expect(any("minos 99.0" in k for k in failed(good, minos="99.0")), "minos 99.0 is rejected")
    expect(any("sdk 26.0" in k for k in failed(good, sdk="26.0")), "sdk 26.0 is rejected")
    cases = {
        "wrong point id (typo)": (ext("Widget", lambda i: i["NSExtension"].update(NSExtensionPointIdentifier="com.apple.widgetkit-extensions")), "Widget.appex: NSExtensionPointIdentifier"),
        "point id of another extension": (ext("Share", lambda i: i["NSExtension"].update(NSExtensionPointIdentifier="com.apple.usernotifications.service")), "Share.appex: NSExtensionPointIdentifier"),
        "no NSExtension": (ext("NotificationContent", lambda i: i.pop("NSExtension")), "NotificationContent.appex: NSExtension is a dictionary"),
        "no principal class": (ext("IntentsExt", lambda i: i["NSExtension"].pop("NSExtensionPrincipalClass")), "IntentsExt.appex: NSExtensionPrincipalClass"),
        "principal class not in the executable": (ext("Share", lambda i: i["NSExtension"].update(NSExtensionPrincipalClass="Share.Missing")), "Share.appex: NSExtensionPrincipalClass"),
        "widget with a principal class": (ext("Widget", lambda i: i["NSExtension"].update(NSExtensionPrincipalClass="Widget.WidgetClass")), "Widget.appex: no NSExtensionPrincipalClass"),
        "extension without CFBundleDisplayName": (ext("Share", lambda i: i.pop("CFBundleDisplayName")), "Share.appex: CFBundleDisplayName"),
        "extension with an empty CFBundleDisplayName": (ext("Widget", lambda i: i.update(CFBundleDisplayName="")), "Widget.appex: CFBundleDisplayName"),
        "no activation rule": (ext("Share", lambda i: i["NSExtension"].pop("NSExtensionAttributes")), "NSExtensionActivationRule"),
        "no notification category": (ext("NotificationContent", lambda i: i["NSExtension"]["NSExtensionAttributes"].pop("UNNotificationExtensionCategory")), "UNNotificationExtensionCategory"),
        "extension in Frameworks": (move, "Frameworks/Share.appex sits in PlugIns/"),
        "missing extension": (lambda a: shutil.rmtree(f"{a}/PlugIns/Widget.appex"), "exactly the expected extensions"),
        "bundle id outside the host's": (ext("Share", lambda i: i.update(CFBundleIdentifier="uk.co.other.share")), "Share.appex: bundle id extends"),
        "deployment target above the host's": (ext("Widget", lambda i: i.update(MinimumOSVersion="28.0")), "Widget.appex: MinimumOSVersion"),
        "deployment target below the expectation": (ext("Widget", lambda i: i.update(MinimumOSVersion="26.0")), "Widget.appex: MinimumOSVersion"),
        "no Live Activities key": (lambda a: edit(a, "", lambda i: i.pop("NSSupportsLiveActivities")), "NSSupportsLiveActivities"),
        "no privacy UserDefaults entry": (lambda a: plistlib.dump({"NSPrivacyTracking": False, "NSPrivacyAccessedAPITypes": []}, open(f"{a}/PrivacyInfo.xcprivacy", "wb")), "declares UserDefaults"),
        "executable without the extension entry": (lambda a: exe(f"{a}/PlugIns/Share.appex/Share", fw(("UIKit",)), GROUP.encode() + b"\0ShareClass"), "references _NSExtensionMain"),
        "executable not linking WidgetKit": (lambda a: exe(f"{a}/PlugIns/Widget.appex/Widget", fw(("SwiftUI",)), b"_NSExtensionMain" + GROUP.encode()), "links WidgetKit"),
        "App Intents extension with the NSExtension entry": (lambda a: exe(f"{a}/PlugIns/AppIntentsExt.appex/AppIntentsExt", fw(("AppIntents", "ExtensionFoundation")), b"_NSExtensionMain" + GROUP.encode()), "references _EXExtensionMain"),
        "host referencing _NSExtensionMain": (lambda a: open(f"{a}/IOSExt", "ab").write(b"_NSExtensionMain"), "host executable does not reference"),
    }
    for n, (m, want) in cases.items():
        a = build("mut-" + n.replace(" ", "-").replace("'", ""))
        m(a)
        f = failed(a)
        expect(any(want in k for k in f), f"{n} is rejected ({want})")
    expect(any("subset" in k for k in failed(good, e={"com.apple.security.application-groups": ["group.other"]})), "extension group outside the host's is rejected")
    expect(any("in the extension entitlements" in k for k in failed(good, e={})), "extension without the entitlement for its group literal is rejected")
    expect(any("host: every app-group" in k for k in failed(good, h={})), "host without the entitlement for its group literal is rejected")
    expect(any("non-empty subset" in k for k in failed(good, e={})), "extension entitlements without any group are rejected")
finally:
    shutil.rmtree(T, ignore_errors=True)
print(f"{len(fails)} failed" if fails else "self-test passed")
sys.exit(1 if fails else 0)
