#!/usr/bin/env python3
"""Offline self-test for assemble.py and check.py (INIX-022): every platform and bundle kind, plus negative mutants.

  python3 -I selftest.py
Scratch goes under $INIX_TEST_TMPDIR (default: the system temporary directory) and is removed afterwards.
"""
import json, os, plistlib, shutil, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import PLATFORMS, make_macho
import zipfile
from assemble import assemble, make_ipa
from check import check, check_ipa
from compare_extracts import compare, manifest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
T = tempfile.mkdtemp(prefix="inix022-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
SDK = {p: {"canonical": f"{p}27.0", "version": "27.0"} for p in PLATFORMS}
n = [0]


def _make_synthetic_car():
    """Compile a minimal synthetic Assets.car on the fly using scripts/assets/watchcar.py."""
    import struct, zlib
    cat = os.path.join(T, "_car_src", "Assets.xcassets", "AppIcon.appiconset")
    out = os.path.join(T, "_car_out")
    os.makedirs(cat, exist_ok=True)
    os.makedirs(out, exist_ok=True)
    # Minimal 1024x1024 solid RGBA PNG
    raw = b"".join(b"\x00" + b"\x1f\x6f\xeb\xff" * 1024 for _ in range(1024))
    ck = lambda tag, body: struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body) & 0xFFFFFFFF)
    png = b"\x89PNG\r\n\x1a\n" + ck(b"IHDR", struct.pack(">IIBBBBB", 1024, 1024, 8, 6, 0, 0, 0)) + ck(b"IDAT", zlib.compress(raw, 1)) + ck(b"IEND", b"")
    open(os.path.join(cat, "icon.png"), "wb").write(png)
    open(os.path.join(cat, "Contents.json"), "w").write('{"images":[{"filename":"icon.png","idiom":"universal","platform":"watchos","size":"1024x1024"}],"info":{"author":"xcode","version":1}}')
    subprocess.run([sys.executable, "-I", os.path.join(REPO, "scripts/assets/watchcar.py"),
                    os.path.join(T, "_car_src", "Assets.xcassets"), "--compile", out,
                    "--app-icon", "AppIcon", "--minimum-deployment-target", "10.0"], check=True, capture_output=True)
    return os.path.join(out, "Assets.car")


CAR = _make_synthetic_car()

MINOS = {"macosx": (14, 0), "watchos": (10, 0), "watchsimulator": (10, 0)}

def exe(platform, name, deps=(), rpaths=(), dylib_id=None, ftype=2):
    n[0] += 1; f = os.path.join(T, f"bin{n[0]}"); open(f, "wb").write(make_macho(platform, deps, rpaths, MINOS.get(platform, (17, 0)), dylib_id=dylib_id, ftype=ftype)); return f

def res():
    d = os.path.join(T, "res"); os.makedirs(d + "/en.lproj", exist_ok=True)
    open(d + "/en.lproj/Localizable.strings", "w").write('"a" = "b";\n'); shutil.copy(CAR, d + "/Assets.car"); open(d + "/Priv.xcprivacy", "wb").write(plistlib.dumps({"NSPrivacyTracking": False}))
    return d

def full(p, extras=True):
    """An app with a framework, an extension, resources and (on iPhone) a companion watch app."""
    deep = PLATFORMS[p][3]; rp = ["@executable_path/../Frameworks"] if deep else ["@executable_path/Frameworks"]
    fid = f"@rpath/Core.framework/{'Versions/A/' if deep else ''}Core"
    s = dict(kind="app", platform=p, name="Demo", bundle_id="uk.co.dynacom.inix.demo", min_os="%d.%d" % MINOS.get(p, (17, 0)), sdk=SDK[p], resources=[res() + "/en.lproj"],
             assets_car=res() + "/Assets.car", privacy=res() + "/Priv.xcprivacy", executable=exe(p, "Demo", deps=([fid] if extras else []) + ["/usr/lib/libSystem.B.dylib"], rpaths=rp))
    if extras:
        s["frameworks"] = [dict(kind="framework", platform=p, name="Core", bundle_id="uk.co.dynacom.inix.core", min_os=s["min_os"], sdk=SDK[p], executable=exe(p, "Core", dylib_id=fid, ftype=6))]
        s["plugins"] = [dict(kind="appex", platform=p, name="Widget", bundle_id="uk.co.dynacom.inix.demo.widget", min_os=s["min_os"], sdk=SDK[p], info={"NSExtension": {"NSExtensionPointIdentifier": "com.apple.widgetkit-extension"}},
                             executable=exe(p, "Widget", deps=[fid], rpaths=["@executable_path/../Frameworks", "@executable_path/../../../../Frameworks"] if deep else ["@executable_path/Frameworks", "@executable_path/../../Frameworks"]))]
        w = {"iphoneos": "watchos", "iphonesimulator": "watchsimulator"}.get(p)
        if w: s["watch"] = [dict(kind="app", platform=w, name="DemoWatch", bundle_id="uk.co.dynacom.inix.demo.watchkitapp", min_os="10.0", sdk=SDK[w], executable=exe(w, "DemoWatch"))]
    return s

def build(s, tag):
    out = os.path.join(T, tag); shutil.rmtree(out, ignore_errors=True); os.makedirs(out); return assemble(s, out)

def failed(path, **kw): return [k for k, v in check(path, **kw).items() if not v]

fails = []
def expect(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond: fails.append(msg)

try:
    reference = Path(T) / "reference.app"
    candidate = Path(T) / "candidate.app"
    for root in (reference, candidate):
        root.mkdir()
        root.chmod(0o755)
        (root / "payload").write_bytes(b"identical payload")
        (root / "payload").chmod(0o644)
    expect(compare(manifest(reference), manifest(candidate))["equal"], "identical extracts compare equal")
    candidate.chmod(0o700)
    report = compare(manifest(reference), manifest(candidate))
    expect(
        not report["equal"] and report["changed"] == {
            ".": {"mode": {"reference": "0755", "candidate": "0700"}},
        },
        "extract comparison detects a root permission change",
    )

    # Positive: every platform, full bundle and bare app.
    for p in PLATFORMS:
        for extras in (False, True):
            app = build(full(p, extras), f"{p}-{int(extras)}"); f = failed(app)
            expect(not f, f"{p} app{' with framework, appex' + (', watch' if p.startswith('iphone') else '') if extras else ''} passes ({len(check(app))} checks)" + (f": {f[:2]}" if f else ""))
    # Standalone kinds and independent watch app.
    for p in PLATFORMS:
        fw = full(p)["frameworks"][0]; ap = build(dict(fw, executable=fw["executable"]), f"fw-{p}"); expect(not failed(ap), f"{p} framework alone passes")
        ax = full(p)["plugins"][0]; expect(not failed(build(ax, f"ax-{p}"), strict_macho=False), f"{p} appex alone passes (dependency check off: its framework is not embedded)")
    wa = dict(full("watchos", False), name="Solo", bundle_id="uk.co.dynacom.inix.solo", min_os="10.0", independent=True); wa["executable"] = exe("watchos", "Solo")
    wa.pop("frameworks", None); wa.pop("resources", None); wa["info"] = {}
    expect(not failed(build(wa, "solo")), "standalone watchOS app passes")
    # Partial plists are merged and the platform keys win.
    pp = os.path.join(T, "partial.plist"); plistlib.dump({"CFBundleIcons": {"CFBundlePrimaryIcon": {"CFBundleIconName": "AppIcon"}}, "MinimumOSVersion": "1.0", "UIDeviceFamily": [9]}, open(pp, "wb"))
    s = full("iphoneos", False); s["partial_plists"] = [pp]; ip = plistlib.load(open(build(s, "pp") + "/Info.plist", "rb"))
    expect("CFBundleIcons" in ip and ip["MinimumOSVersion"] == "17.0" and ip["UIDeviceFamily"] == [1, 2], "partial plist merged; MinimumOSVersion and UIDeviceFamily come from the platform")
    ip = plistlib.load(open(build(full("macosx", False), "mac") + "/Contents/Info.plist", "rb"))
    expect("MinimumOSVersion" not in ip and "UIDeviceFamily" not in ip and ip["LSMinimumSystemVersion"] == "14.0", "macOS Info.plist has LSMinimumSystemVersion and no iOS keys")
    expect(os.path.isdir(build(full("macosx", False), "mac") + "/Contents/_CodeSignature") and not os.listdir(build(full("macosx", False), "mac") + "/Contents/_CodeSignature"), "macOS _CodeSignature is an empty placeholder")
    for bad in ({"kind": "bogus"}, {"platform": "linux"}):
        try: assemble(dict(full("iphoneos", False), **bad), os.path.join(T, "bad")); expect(False, f"assemble rejects {bad}")
        except (ValueError, KeyError): expect(True, f"assemble rejects {bad}")
    try: s = full("appletvos"); s["watch"] = [full("iphoneos")["watch"][0]]; assemble(s, os.path.join(T, "bad")); expect(False, "assemble rejects a watch app in a tvOS app")
    except ValueError: expect(True, "assemble rejects a watch app in a tvOS app")

    # Archives: an IPA of each flat platform round-trips; shape mutants are rejected; macOS cannot be zipped as an IPA.
    for p in PLATFORMS:
        if PLATFORMS[p][3]:
            try: make_ipa(build(full(p), "ipa-" + p), os.path.join(T, "m.ipa")); expect(False, "make_ipa rejects macOS")
            except ValueError: expect(True, "make_ipa rejects a macOS app")
            continue
        r = check_ipa(make_ipa(build(full(p), "ipa-" + p), os.path.join(T, f"{p}.ipa"))); expect(all(r.values()), f"{p} .ipa unpacks to a passing app ({len(r)} checks)")
    zi = zipfile.ZipFile(os.path.join(T, "iphoneos.ipa")); members = [(i.filename, zi.read(i), i.external_attr) for i in zi.infolist()]
    def rezip(fn):  # fn maps (name, data) to a list of replacement (name, data) pairs
        out = os.path.join(T, "bad.ipa")
        with zipfile.ZipFile(out, "w") as zo:
            for n, d, attr in members:
                for n2, d2 in fn(n, d):
                    z2 = zipfile.ZipInfo(n2); z2.external_attr = attr; zo.writestr(z2, d2)
        return check_ipa(out)
    for label, fn, want in (("app outside Payload", lambda n, d: [(n.replace("Payload/", "Apps/"), d)], "top-level"),
                            ("path traversal", lambda n, d: [("../" + n, d)], "relative"),
                            ("two apps", lambda n, d: [(n, d), (n.replace("Demo.app", "Two.app"), d)] if n != "Payload/" else [(n, d)], "exactly one"),
                            ("app without Info.plist", lambda n, d: [] if n.endswith("/Info.plist") and n.count("/") == 2 else [(n, d)], "Info.plist")):
        expect(any(want in k and not v for k, v in rezip(fn).items()), f"mutant rejected: ipa {label}")
    # Mutants: (name, platform, mutation of the assembled bundle, substring of a check that must fail).
    def edit(path, fn):
        d = plistlib.load(open(path, "rb")); fn(d); plistlib.dump(d, open(path, "wb"), fmt=plistlib.FMT_XML if "Contents" in path else plistlib.FMT_BINARY)
    mv = lambda a, b: (lambda app: (os.makedirs(os.path.dirname(f"{app}/{b}"), exist_ok=True), shutil.move(f"{app}/{a}", f"{app}/{b}")))
    def to_flat_mac(app):  # macOS bundle laid out like iOS
        for x in os.listdir(app + "/Contents"): shutil.move(f"{app}/Contents/{x}", f"{app}/{x}")
        os.rmdir(app + "/Contents")
        for x in ("MacOS", "Resources", "_CodeSignature"):
            if os.path.isdir(f"{app}/{x}"): [shutil.move(f"{app}/{x}/{y}", f"{app}/{y}") for y in os.listdir(f"{app}/{x}")]; os.rmdir(f"{app}/{x}")
    def ios_fw_into_mac(app):
        fw = build(dict(full("iphoneos")["frameworks"][0]), "fwx"); shutil.rmtree(app + "/Contents/Frameworks/Core.framework"); shutil.copytree(fw, app + "/Contents/Frameworks/Core.framework")
    def mac_fw_into_ios(app):
        fw = build(dict(full("macosx")["frameworks"][0], platform="macosx"), "fwm"); shutil.rmtree(app + "/Frameworks/Core.framework"); shutil.copytree(fw, app + "/Frameworks/Core.framework", symlinks=True)
    mac_info = lambda f: (lambda app: edit(app + "/Contents/Info.plist", f))
    ios_info = lambda f: (lambda app: edit(app + "/Info.plist", f))
    def swap_keys_mac(d): d["MinimumOSVersion"] = d.pop("LSMinimumSystemVersion")
    def swap_keys_ios(d): d["LSMinimumSystemVersion"] = d.pop("MinimumOSVersion")
    def rm(*ks): return lambda d: [d.pop(k) for k in ks]
    def set_(**kv): return lambda d: d.update(kv)
    def wrong_macho(app): open(app + "/Demo", "wb").write(make_macho("appletvos", deps=["@rpath/Core.framework/Core"], rpaths=["@executable_path/Frameworks"]))
    def dup_id(app): edit(app + "/PlugIns/Widget.appex/Info.plist", set_(CFBundleIdentifier="uk.co.dynacom.inix.demo"))
    M = [
        ("framework at the app root (iOS)", "iphoneos", mv("Frameworks/Core.framework", "Core.framework"), "sits in"),
        ("framework in PlugIns (iOS)", "iphoneos", mv("Frameworks/Core.framework", "PlugIns/Core.framework"), "sits in"),
        ("appex in Frameworks (iOS)", "iphoneos", mv("PlugIns/Widget.appex", "Frameworks/Widget.appex"), "sits in"),
        ("framework at Contents root (macOS)", "macosx", mv("Contents/Frameworks/Core.framework", "Contents/Core.framework"), "sits in"),
        ("macOS versioned framework inside an iOS app", "iphoneos", mac_fw_into_ios, "CFBundleSupportedPlatforms"),
        ("iOS flat framework inside a macOS app", "macosx", ios_fw_into_mac, "CFBundleSupportedPlatforms"),
        ("macOS flat layout", "macosx", to_flat_mac, "Info.plist at Contents/Info.plist"),
        ("macOS executable beside Info.plist", "macosx", mv("Contents/MacOS/Demo", "Contents/Demo"), "executable at Contents/MacOS"),
        ("Assets.car in Contents (macOS)", "macosx", mv("Contents/Resources/Assets.car", "Contents/Assets.car"), "Assets.car"),
        ("Assets.car that is not a CAR (INIX-141)", "iphoneos", lambda app: open(app + "/Assets.car", "wb").write(b"car"), "Assets.car parses"),
        ("lproj at the root of a macOS app", "macosx", mv("Contents/Resources/en.lproj", "en.lproj"), "Contents"),
        ("Resources folder in an iOS app", "iphoneos", lambda app: (os.makedirs(app + "/Resources"), shutil.move(app + "/Assets.car", app + "/Resources/Assets.car")), "no Contents or Versions"),
        ("missing Versions/Current", "macosx", lambda app: os.remove(app + "/Contents/Frameworks/Core.framework/Versions/Current"), "Versions/Current"),
        ("missing CFBundleIdentifier", "iphoneos", ios_info(rm("CFBundleIdentifier")), "required Info.plist keys"),
        ("LSMinimumSystemVersion on iOS", "iphoneos", ios_info(swap_keys_ios), "MinimumOSVersion present"),
        ("MinimumOSVersion on macOS", "macosx", mac_info(swap_keys_mac), "LSMinimumSystemVersion present"),
        ("UIDeviceFamily on macOS", "macosx", mac_info(set_(UIDeviceFamily=[1])), "UIDeviceFamily absent"),
        ("wrong UIDeviceFamily on tvOS", "appletvos", ios_info(set_(UIDeviceFamily=[1, 2])), "UIDeviceFamily"),
        ("wrong CFBundlePackageType", "iphoneos", ios_info(set_(CFBundlePackageType="BNDL")), "CFBundlePackageType"),
        ("DTSDKName disagrees with DTPlatformVersion", "xros", ios_info(set_(DTPlatformVersion="26.0")), "DTSDKName"),
        ("PkgInfo missing", "iphoneos", lambda app: os.remove(app + "/PkgInfo"), "PkgInfo"),
        ("Mach-O for another platform", "iphoneos", wrong_macho, "Mach-O platform id"),
        ("embedded framework removed (unresolved @rpath)", "iphoneos", lambda app: shutil.rmtree(app + "/Frameworks/Core.framework"), "dependency"),
        ("duplicate bundle identifier", "iphoneos", dup_id, "unique"),
        ("appex without NSExtension", "iphoneos", lambda app: edit(app + "/PlugIns/Widget.appex/Info.plist", rm("NSExtension")), "NSExtension"),
        ("appex id outside the host namespace", "iphoneos", lambda app: edit(app + "/PlugIns/Widget.appex/Info.plist", set_(CFBundleIdentifier="com.other.widget")), "extends the host"),
        ("watch app with the wrong companion id", "iphoneos", lambda app: edit(app + "/Watch/DemoWatch.app/Info.plist", set_(WKCompanionAppBundleIdentifier="com.other")), "WKCompanion"),
        ("independent watch app with the wrong companion id (INIX-044)", "iphoneos", lambda app: edit(app + "/Watch/DemoWatch.app/Info.plist", set_(WKCompanionAppBundleIdentifier="com.other", WKRunsIndependentlyOfCompanionApp=True)), "WKCompanion"),
        ("companion id removed without the independent flag (INIX-044)", "iphoneos", lambda app: edit(app + "/Watch/DemoWatch.app/Info.plist", rm("WKCompanionAppBundleIdentifier")), "WKCompanion"),
        ("device watch app in a simulator iOS app", "iphonesimulator", lambda app: edit(app + "/Watch/DemoWatch.app/Info.plist", set_(CFBundleSupportedPlatforms=["WatchOS"], DTPlatformName="watchos", DTSDKName="watchos27.0")), "may live in"),
        ("watch app moved into an app that is not an iPhone app", "iphoneos", mv("Watch", "PlugIns/Watch"), "sits in"),
    ]
    for label, p, fn, want in M:
        app = build(full(p), "mut"); fn(app); f = failed(app)
        expect(any(want in x for x in f), f"mutant rejected: {label}" + ("" if any(want in x for x in f) else f" (expected '{want}', failed: {f[:3]})"))
    # Missing key mutants over every platform.
    for p in PLATFORMS:
        for k in ("CFBundleExecutable", "CFBundleSupportedPlatforms", "DTSDKName", "DTPlatformName", "DTPlatformVersion", "CFBundlePackageType"):
            app = build(full(p, False), "mutk"); edit(app + ("/Contents" if PLATFORMS[p][3] else "") + "/Info.plist", rm(k))
            expect(failed(app), f"mutant rejected: {p} without {k}")
finally:
    shutil.rmtree(T, ignore_errors=True)
print(f"{len(fails)} failures"); sys.exit(1 if fails else 0)
