#!/usr/bin/env python3 -I
"""Offline self-test for scripts/catalyst-lab/verify.py and the assembler's `catalyst` key (10.INIX-526). Standard library only.

  python3 -I scripts/catalyst-lab/selftest.py
A synthetic arm64 Catalyst bundle (structurally valid Mach-O files, platform 6, UIKit from iOSSupport) is assembled; every layout, Mach-O and Info.plist check holds,
and each mutation fails exactly the check that names it. The resource checks (Assets.car, nib, strings, metallib) need real compiler output and are not exercised here:
they must be the only checks that fail on the synthetic bundle. Scratch goes under $INIX_TEST_TMPDIR and is removed afterwards.
"""
import os, plistlib, shutil, struct, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "bundle")]
from assemble import assemble
from common import make_fat, make_macho
import verify as V

T = tempfile.mkdtemp(prefix="inix526-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
CPU = {"arm64": (0x100000C, 0), "x86_64": (0x1000007, 3)}
n_ok, fails = 0, []
RESOURCE = ("lproj/Localizable.strings", "AppIcon.icns", "Assets.car", "BadgeView.nib", "Localizable.strings", "default.metallib", "PrivacyInfo.xcprivacy", "Info.plist names the app icon")


def expect(cond, msg):
    global n_ok
    n_ok += 1
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


FW = lambda n: f"/System/Library/Frameworks/{n}.framework/Versions/A/{n}"
DEPS = (V.UIKIT, *[f"/System/iOSSupport/System/Library/Frameworks/{n}.framework/Versions/A/{n}" for n in V.IMPORTED if n != "UIKit"], *[FW(n) for n in ("Foundation", "AVFoundation", "Photos", "CoreLocation", "UniformTypeIdentifiers")])


def exe(platform_id=6, deps=DEPS, minos=(27, 0), rpaths=("@executable_path/../Frameworks",), archs=None):
    thin = []
    for a in archs or V.ARCHS:
        t = bytearray(make_macho("macosx", deps=list(deps) + ["/usr/lib/libSystem.B.dylib"], rpaths=rpaths, minos=minos, sdk=(27, 0), cpu=CPU[a]))
        struct.pack_into("<I", t, 32 + 8, platform_id)  # LC_BUILD_VERSION is the first command: platform at +8
        thin.append(bytes(t))
    return thin[0] if len(thin) == 1 else make_fat(thin)


def build(name, family=(2,), **kw):
    d = os.path.join(T, name); os.makedirs(d)
    open(os.path.join(d, "IOSLab"), "wb").write(exe(**kw))
    base = os.path.join(HERE, "..", "..", "examples", "ios-ipados-lab", "Resources", "Info.plist")
    spec = {"kind": "app", "platform": "macosx", "catalyst": True, "name": "IOSLab", "bundle_id": V.APP_ID, "min_os": "27.0", "device_family": list(family), "sdk": {"canonical": "macosx27.0", "version": "27.0"},
            "executable": os.path.join(d, "IOSLab"), "partial_plists": [base], "toolchain": {"DTCompiler": "c", "DTPlatformBuild": "1", "DTSDKBuild": "1", "DTXcode": "2700", "DTXcodeBuild": "1"},
            "info": {"NSSupportsAutomaticTermination": True, "NSSupportsSuddenTermination": True}}
    return assemble(spec, d)


def failing(app, **kw):
    return {k for k, v in V.verify(app, **kw).items() if not v}


def mutant(app, name, fn):
    m = os.path.join(T, name, "IOSLab.app"); shutil.copytree(app, m, symlinks=True)
    p = m + "/Contents/Info.plist"; info = plistlib.load(open(p, "rb")); fn(m, info); plistlib.dump(info, open(p, "wb"), fmt=plistlib.FMT_XML)
    return m


try:
    app = build("good")
    info = plistlib.load(open(app + "/Contents/Info.plist", "rb"))
    expect(info["CFBundleSupportedPlatforms"] == ["MacOSX"] and info["DTPlatformName"] == "macosx" and info["UIDeviceFamily"] == [2] and "LSRequiresIPhoneOS" not in info and "MinimumOSVersion" not in info, "assembler: Catalyst Info.plist keys (macOS platform keys, UIDeviceFamily [2], no LSRequiresIPhoneOS or MinimumOSVersion)")
    expect(plistlib.load(open(build("mac", family=(6,)) + "/Contents/Info.plist", "rb"))["UIDeviceFamily"] == [6], "assembler: device_family [6] reaches UIDeviceFamily")
    expect("UIDeviceFamily" not in plistlib.load(open(assemble({"kind": "app", "platform": "macosx", "name": "N", "bundle_id": "x.y", "min_os": "27.0", "sdk": {"canonical": "macosx27.0", "version": "27.0"},
                                                                  "executable": app + "/Contents/MacOS/IOSLab"}, os.path.join(T, "plain")) + "/Contents/Info.plist", "rb")), "assembler: a plain macOS app still has no UIDeviceFamily")
    bad = failing(app)
    odd = [k for k in bad if not any(r in k for r in RESOURCE)]
    expect(not odd, "good bundle: only resource checks fail (no compiled resources in the synthetic bundle)" + "".join(f"\n     unexpected: {k}" for k in odd))
    expect(len(V.verify(app)) - len(bad) >= 30, f"good bundle: {len(V.verify(app)) - len(bad)} layout, Mach-O and Info.plist checks hold")
    cases = (("requires-iphoneos", lambda m, i: i.update(LSRequiresIPhoneOS=True), "LSRequiresIPhoneOS is absent"),
             ("iphone-family", lambda m, i: i.update(UIDeviceFamily=[1]), "UIDeviceFamily is [2]"),
             ("min-os-version", lambda m, i: i.update(MinimumOSVersion="27.0"), "MinimumOSVersion is absent (a macOS-family bundle)"),
             ("ios-platform", lambda m, i: i.update(DTPlatformName="iphoneos"), "DTPlatformName macosx"),
             ("no-dt-keys", lambda m, i: i.pop("DTXcodeBuild"), "DTXcode, DTXcodeBuild, DTSDKBuild, DTPlatformBuild and DTCompiler are present (Xcode writes them)"),
             ("no-nsterm", lambda m, i: i.pop("NSSupportsSuddenTermination"), "NSSupportsAutomaticTermination and NSSupportsSuddenTermination are true (Xcode's generated plist)"),
             ("no-lsmin", lambda m, i: i.pop("LSMinimumSystemVersion"), "LSMinimumSystemVersion is the deployment target 27.0"),
             ("no-manifest", lambda m, i: i.pop("UIApplicationSceneManifest"), "scene manifest: UIApplicationSceneManifest is a dictionary"),
             ("no-camera", lambda m, i: i.pop("NSCameraUsageDescription"), "usage string NSCameraUsageDescription is a non-empty string"),
             ("no-pkginfo", lambda m, i: os.remove(m + "/Contents/PkgInfo"), "Contents/PkgInfo is APPL????"))
    for mid, fn, label in cases:
        expect(label in failing(mutant(app, mid, fn)) and label not in bad, f"mutation {mid} fails '{label}'")
    SLICES = f"executable slices are {V.ARCHS}"  # 10.INIX-939: arm64 macOS only, so an x86_64 slice fails
    expect(SLICES not in bad and SLICES in failing(build("x86", archs=("arm64", "x86_64"))) and SLICES in failing(build("x86only", archs=("x86_64",))), "an x86_64 slice fails (arm64 only)")
    import icnscat as icns, labfiles
    IC = "AppIcon.icns has the entries ic13 (256), ic11 (32), ic04 (16, ARGB) and ic07 (128) of Xcode's Catalyst icns"
    cat = os.path.join(T, "ic.xcassets"); os.makedirs(cat + "/AppIcon.appiconset")
    for f, px in (("m.png", 1024), ("a.png", 40)): open(cat + "/AppIcon.appiconset/" + f, "wb").write(labfiles.png(px, (1, 2, 3, 255)))
    open(cat + "/AppIcon.appiconset/Contents.json", "w").write('{"images": [{"filename": "a.png", "idiom": "ipad", "scale": "2x", "size": "20x20"}, {"filename": "m.png", "idiom": "ios-marketing", "scale": "1x", "size": "1024x1024"}]}')
    good_ic = mutant(app, "icns", lambda m, i: open(m + "/Contents/Resources/AppIcon.icns", "wb").write(icns.compile_catalogues([cat], "AppIcon")))
    expect(IC in failing(app) and IC not in failing(good_ic), "AppIcon.icns: absent fails, the four entries of icnscat hold")
    bad_ic = mutant(app, "icns-bad", lambda m, i: open(m + "/Contents/Resources/AppIcon.icns", "wb").write(b"icns\0\0\0\x08"))
    expect(IC in failing(bad_ic), "AppIcon.icns: an empty icns fails")
    UTF16 = "en.lproj/Localizable.strings is a UTF-16 XML plist (a macOS bundle; Xcode 26.0 and 27.0 write Catalyst strings so, not binary)"
    def strings(m, i, data):
        os.makedirs(m + "/Contents/Resources/en.lproj", exist_ok=True); open(m + "/Contents/Resources/en.lproj/Localizable.strings", "wb").write(data)
    x16 = plistlib.dumps({"greeting": "Hello"}, fmt=plistlib.FMT_XML).decode().encode("utf-16-le")
    expect(UTF16 not in failing(mutant(app, "s16", lambda m, i: strings(m, i, b"\xff\xfe" + x16))), "strings: a UTF-16 XML plist holds")
    expect(UTF16 in failing(mutant(app, "sbin", lambda m, i: strings(m, i, plistlib.dumps({"greeting": "Hello"}, fmt=plistlib.FMT_BINARY)))), "strings: a binary plist (the iOS form) fails")
    flat = os.path.join(T, "flat", "IOSLab.app"); shutil.copytree(app, flat, symlinks=True); shutil.copy(flat + "/Contents/Info.plist", flat + "/Info.plist"); shutil.rmtree(flat + "/Contents")
    expect(any("Contents/Info.plist exists" in k for k in failing(flat)), "an iOS-style flat bundle fails the layout check")
    for mid, kw, label in (("ios-platform-id", {"platform_id": 2}, "platform macCatalyst (6)"), ("macos-platform-id", {"platform_id": 1}, "platform macCatalyst (6)"),
                           ("uikit-from-system", {"deps": (FW("UIKit"),) + DEPS[1:]}, "links UIKit from /System/iOSSupport"), ("minos", {"minos": (26, 0)}, "platform macCatalyst (6)"), ("no-rpath", {"rpaths": ()}, "LC_RPATH @executable_path/../Frameworks")):
        expect(any(label in k for k in failing(build(mid, **kw))), f"Mach-O mutation {mid} fails '{label}'")
    expect("UIDeviceFamily is [6]" in failing(app, family="mac") and "UIDeviceFamily is [2]" not in failing(app), "--family mac wants [6]")
    expect("adhoc.py ran (no rcodesign given)" in failing(app, require_signed=True) or any("code signature present" in k for k in failing(app, require_signed=True)), "an unsigned bundle fails --require-signed")
    # actool stand-in: the iOS .appiconset is accepted on macosx only with --ui-framework-family uikit (Mac Catalyst)
    import subprocess
    cat = os.path.join(T, "cat.xcassets"); os.makedirs(cat + "/AppIcon.appiconset")
    open(cat + "/AppIcon.appiconset/Contents.json", "w").write('{"images": [{"filename": "a.png", "idiom": "iphone", "scale": "2x", "size": "20x20"}, {"filename": "m.png", "idiom": "ios-marketing", "scale": "1x", "size": "1024x1024"}]}')
    def gate(plat, uikit):  # the stand-ins have their own `common` module, so they run in their own interpreter
        code = f"import sys; sys.path.insert(0, {os.path.join(HERE, '..', 'swiftbuild', 'standins')!r}); import actool; g = actool.Gate({plat!r}, {uikit}); g.walk({cat!r}); print('|'.join(m for _, m in g.errors))"
        return subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True).stdout.strip()
    expect(gate("macosx", True) == "" and gate("iphoneos", False) == "", "actool stand-in: iOS app icon set accepted for macosx with uikit, and for iphoneos")
    # 4.INIX-608: plain macosx sends an app icon set to maccar.py, which refuses entries other than the mac idiom per-size set
    sys.path.insert(0, os.path.join(HERE, "..", "assets")); import maccar
    try: maccar.compile_catalogues([cat], "14.0", "AppIcon"); expect(False, "actool stand-in: the same set is refused for plain macosx")
    except maccar.CarError as e: expect("only the mac idiom per-size set" in str(e), "actool stand-in: the same set is refused for plain macosx")
finally:
    shutil.rmtree(T, ignore_errors=True)
print(f"{n_ok} assertions, {len(fails)} failed")
sys.exit(1 if fails else 0)
