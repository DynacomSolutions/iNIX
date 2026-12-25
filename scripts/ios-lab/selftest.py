#!/usr/bin/env python3 -I
"""Offline self-test for verify.py (INIX-029): a synthetic iOS bundle passes, and each required property, removed, is rejected.

  python3 -I scripts/ios-lab/selftest.py
No SDK and no Apple tool: the nib and strings come from the repository's own Linux compilers, the Mach-O is a load-command-only fixture, and Assets.car is
a watchOS-icon car from scripts/assets/watchcar.py whose rendition names Brand and Logo are injected (the real parser runs in run.py on the real catalogue). Scratch goes under $INIX_TEST_TMPDIR and is removed afterwards.
"""
import os, plistlib, shutil, struct, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.join(HERE, "..", "..")
sys.path.insert(0, os.path.join(REPO, "scripts", "bundle")); sys.path.insert(0, HERE)
from assemble import assemble
from common import make_macho
import verify

EX = os.path.join(REPO, "examples", "ios-ipados-lab")
T = tempfile.mkdtemp(prefix="inix029-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
fails = []
FW = [f"/System/Library/Frameworks/{n}.framework/{n}" for n in verify.LINKED]


def expect(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


def tool(*argv):
    subprocess.run([sys.executable, "-I", *argv], check=True, capture_output=True)


tool(os.path.join(REPO, "scripts/ib/xib2nib.py"), f"{EX}/Resources/BadgeView.xib", f"{T}/BadgeView.nib")
tool(os.path.join(REPO, "scripts/l10n/l10n.py"), "xcstrings", f"{EX}/Resources/Localizable.xcstrings", f"{T}/lproj")
# A real, parseable Assets.car (the INIX-022 checker reads it since 4.INIX-141): the watch single-size icon writer gives a BOM with an AppIcon facet.
import run  # scripts/ios-lab/run.py: png()
os.makedirs(f"{T}/cat/Assets.xcassets/AppIcon.appiconset")
open(f"{T}/cat/Assets.xcassets/AppIcon.appiconset/icon.png", "wb").write(run.png(1024, (0x1F, 0x6F, 0xEB, 0xFF)))
open(f"{T}/cat/Assets.xcassets/AppIcon.appiconset/Contents.json", "w").write('{"images":[{"filename":"icon.png","idiom":"universal","platform":"watchos","size":"1024x1024"}],"info":{"author":"xcode","version":1}}')
os.makedirs(f"{T}/carout")
tool(os.path.join(REPO, "scripts/assets/watchcar.py"), f"{T}/cat/Assets.xcassets", "--compile", f"{T}/carout", "--app-icon", "AppIcon", "--minimum-deployment-target", "10.0")
shutil.copy(f"{T}/carout/Assets.car", f"{T}/Assets.car")
# Brand and Logo are not in this car; the rendition-name check is injected, the parse and icon-name checks are real.
verify.car_facets = lambda p: {"AppIcon", "Brand", "Logo"} if os.path.isfile(p) else set()


sys.path.insert(0, os.path.join(REPO, "scripts", "appletools"))
import msl as _msl

_LAB_METAL = open(os.path.join(EX, "Resources/Lab.metal")).read()
_SYNTH_LIBS = {}


def _compile_mlib(src, platform, name="Lab.metal"):
    key = (src, platform, name)
    if key not in _SYNTH_LIBS:
        _, data = _msl.compile_library_native(src, platform, name)
        p = os.path.join(T, f"synth-{len(_SYNTH_LIBS)}.metallib")
        open(p, "wb").write(data)
        _SYNTH_LIBS[key] = p
    return _SYNTH_LIBS[key]


def metallib(platform, tag, src=None):
    d = os.path.join(T, "ml-" + tag); os.makedirs(d)
    if src is None:
        src = _compile_mlib(_LAB_METAL, platform + "27")
    shutil.copy(src, os.path.join(d, "default.metallib"))
    return os.path.join(d, "default.metallib")


def build(platform, tag, mutate=None, deps=None, arch="arm64", fix=None, lib=None):
    d = os.path.join(T, tag); os.makedirs(d)
    cpu = {"arm64": (0x0100000C, 0), "arm64e": (0x0100000C, 0x80000002), "arm64e.x1": (0x0100000C, 0x8000000C), "x86_64": (0x01000007, 3)}[arch]
    open(f"{d}/exe", "wb").write(make_macho(platform, deps=(deps if deps is not None else FW) + ["/usr/lib/libSystem.B.dylib"], minos=(27, 0), cpu=cpu))
    spec = dict(kind="app", platform=platform, name="IOSLab", bundle_id="uk.co.dynacom.inix.ioslab", min_os="27.0", sdk={"canonical": f"{platform}27.0", "version": "27.0"},
                executable=f"{d}/exe", partial_plists=[f"{EX}/Resources/Info.plist", os.path.join(T, "icon.plist")], privacy=f"{EX}/Resources/PrivacyInfo.xcprivacy",
                assets_car=f"{T}/Assets.car", resources=[f"{T}/BadgeView.nib", *(f"{T}/lproj/{x}" for x in sorted(os.listdir(f"{T}/lproj"))), metallib(platform, tag, lib)])
    app = assemble(spec, d)
    if fix:
        fix(app)
    if mutate:
        p = f"{app}/Info.plist"; info = plistlib.load(open(p, "rb")); mutate(info); plistlib.dump(info, open(p, "wb"))
    return app


def failed(app, platform="iphoneos", **kw):
    return [k for k, v in verify.verify(app, platform, sources=f"{EX}/Sources", **kw).items() if not v]


plistlib.dump({"CFBundleIconName": "AppIcon", "CFBundleIcons": {"CFBundlePrimaryIcon": {"CFBundleIconName": "AppIcon"}}}, open(f"{T}/icon.plist", "wb"))
try:
    for plat, arch in (("iphoneos", "arm64"), ("iphonesimulator", "arm64"), ("iphoneos", "arm64e"), ("iphoneos", "arm64e.x1")):
        app = build(plat, f"good-{plat}-{arch}", arch=arch); f = failed(app, plat, arch=arch)
        expect(not f, f"{plat} {arch} bundle passes ({len(verify.verify(app, plat, arch))} checks)" + (f": {f[:2]}" if f else ""))
    app = build("iphoneos", "good-again")
    expect(any("Mach-O architecture arm64e" in k for k in failed(app, arch="arm64e")), "plain arm64 bundle asserted as arm64e is rejected")
    expect(any("Mach-O architecture arm64" in k for k in failed(build("iphoneos", "e-as-plain", arch="arm64e"), arch="arm64")), "arm64e bundle asserted as arm64 is rejected")
    expect(any("Mach-O architecture arm64e.x1" in k for k in failed(build("iphoneos", "e-as-x1", arch="arm64e"), arch="arm64e.x1")), "arm64e bundle asserted as arm64e.x1 is rejected")
    expect(any("Mach-O architecture arm64e " in k + " " for k in failed(build("iphoneos", "x1-as-e", arch="arm64e.x1"), arch="arm64e")), "arm64e.x1 bundle asserted as arm64e is rejected")
    def drop_flag(a, sub):  # rewrite the executable's cpusubtype without the versioned-ABI flag
        with open(f"{a}/IOSLab", "r+b") as f:
            f.seek(8); f.write(struct.pack("<I", sub))
    for arch, sub in (("arm64e", 2), ("arm64e.x1", 12)):
        f = failed(build("iphoneos", f"{arch}-noflag", arch=arch, fix=lambda a, sub=sub: drop_flag(a, sub)), arch=arch)
        expect(any("versioned ptrauth ABI flag" in k for k in f) and not any("Mach-O architecture" in k for k in f), f"{arch} without the versioned ptrauth ABI flag is rejected")
    expect(any("LC_BUILD_VERSION platform iphonesimulator" in k for k in failed(app, "iphonesimulator")), "device bundle asserted as a simulator bundle is rejected")
    expect(any("Mach-O architecture arm64" in k for k in failed(build("iphonesimulator", "x86-sim", arch="x86_64"), "iphonesimulator", arch="arm64")), "an x86_64 bundle is rejected (arm64 only, 10.INIX-942)")
    expect(any("minos 99.0" in k for k in failed(app, minos="99.0")), "minos 99.0 is rejected")
    expect(any("sdk 26.0" in k for k in failed(app, sdk="26.0")), "sdk 26.0 is rejected")
    cases = {
        "missing camera usage string": (lambda i: i.pop("NSCameraUsageDescription"), "NSCameraUsageDescription"),
        "missing photo usage string": (lambda i: i.pop("NSPhotoLibraryUsageDescription"), "NSPhotoLibraryUsageDescription"),
        "empty location usage string": (lambda i: i.update(NSLocationWhenInUseUsageDescription=" "), "NSLocationWhenInUseUsageDescription"),
        "usage string absent but API used in sources": (lambda i: i.pop("NSCameraUsageDescription"), "every protected API used in the sources"),
        "missing iPad orientation key": (lambda i: i.pop("UISupportedInterfaceOrientations~ipad"), "UISupportedInterfaceOrientations~ipad"),
        "iPad key with three orientations": (lambda i: i["UISupportedInterfaceOrientations~ipad"].pop(), "UISupportedInterfaceOrientations~ipad"),
        "iPhone-only family": (lambda i: i.update(UIDeviceFamily=[1]), "UIDeviceFamily is [1, 2]"),
        "iPad-only family": (lambda i: i.update(UIDeviceFamily=[2]), "UIDeviceFamily is [1, 2]"),
        "missing scene manifest": (lambda i: i.pop("UIApplicationSceneManifest"), "UIApplicationSceneManifest is a dictionary"),
        "single scene only": (lambda i: i["UIApplicationSceneManifest"].update(UIApplicationSupportsMultipleScenes=False), "UIApplicationSupportsMultipleScenes"),
        "no scene delegate class": (lambda i: i["UIApplicationSceneManifest"]["UISceneConfigurations"]["UIWindowSceneSessionRoleApplication"][0].pop("UISceneDelegateClassName"), "UISceneDelegateClassName"),
        "no app icon name": (lambda i: [i.pop("CFBundleIconName"), i.pop("CFBundleIcons")], "names the app icon"),
    }
    for n, (m, want) in cases.items():
        f = failed(build("iphoneos", "mut-" + n.replace(" ", "-"), m))
        expect(any(want in k for k in f), f"{n} is rejected ({want})")
    files = {"Assets.car": lambda a: os.remove(f"{a}/Assets.car"), "BadgeView.nib": lambda a: os.remove(f"{a}/BadgeView.nib"),
             "ar.lproj": lambda a: shutil.rmtree(f"{a}/ar.lproj"), "PrivacyInfo.xcprivacy": lambda a: os.remove(f"{a}/PrivacyInfo.xcprivacy"),
             "default.metallib": lambda a: os.remove(f"{a}/default.metallib")}
    for n, fx in files.items():
        f = failed(build("iphoneos", "rm-" + n.replace(".", "-"), fix=fx))
        expect(any(n.split(".")[0] in k for k in f), f"missing {n} is rejected")
    # Metal (4.INIX-169): the library's target, version and function list are asserted
    _other_metal = _LAB_METAL.replace("lab_fill", "other_fill").replace("lab_vertex", "other_vertex")
    for label, plat, lib, want in (("a simulator library in a device bundle", "iphoneos", _compile_mlib(_LAB_METAL, "iphonesimulator27"), "OS byte"),
                                   ("a device library in a simulator bundle", "iphonesimulator", _compile_mlib(_LAB_METAL, "iphoneos27"), "OS byte"),
                                   ("a library for macOS in an iOS bundle", "iphoneos", _compile_mlib(_LAB_METAL, "macosx27"), "OS byte"),
                                   ("a library for another deployment target", "iphoneos", _compile_mlib(_LAB_METAL, "iphoneos"), "OS version"),
                                   ("a library without the lab's functions", "iphoneos", _compile_mlib(_other_metal, "iphoneos27", "Other.metal"), "function list"),
                                   ("a truncated library", "iphoneos", None, "valid MTLB")):
        if lib is None:
            tr = os.path.join(T, "trunc.metallib"); open(tr, "wb").write(open(_compile_mlib(_LAB_METAL, "iphoneos27"), "rb").read()[:-5]); lib = tr
        f = failed(build(plat, "ml-" + label.replace(" ", "-"), lib=lib), plat)
        expect(any(want in k for k in f), f"{label} is rejected ({want})")
    f = failed(build("iphoneos", "no-photos", deps=[d for d in FW if "/Photos.framework" not in d]))
    expect(any("links Photos.framework" in k for k in f), "executable that does not link Photos is rejected")
    wrong = build("appletvos", "tv-bundle")
    expect(any("platform" in k for k in failed(wrong, "iphoneos")), "a tvOS bundle asserted as iOS is rejected")
finally:
    shutil.rmtree(T, ignore_errors=True)
print(f"{len(fails)} failed" if fails else "self-test passed")
sys.exit(1 if fails else 0)
