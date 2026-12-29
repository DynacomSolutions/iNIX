#!/usr/bin/env python3 -I
"""Synthesise a DEVELOPER_DIR for Swift Build from a Darwin Swift SDK bundle (INIX-077).

  make_developer_dir.py --bundle ~/.swiftpm/swift-sdks/darwin.artifactbundle --out OUT [--stubs | --standins --viraptor BIN [--rcodesign BIN]] [--xcode-sdks DIR] [--xcode-version-plist FILE]
  make_developer_dir.py --self-test

Layout written to OUT (the bundle is only linked, never written):
  Platforms/<name>.platform/{Info.plist,Developer}   symlinks into the bundle; Info.plist is a copy
                                                     with AD_HOC_CODE_SIGNING_ALLOWED=YES where the bundle says NO (simulator) and, with --standins,
                                                     CODESIGN=OUT/usr/bin/codesign (3.INIX-121; Apple's default is the no-op `true`)
  Toolchains/XcodeDefault.xctoolchain/usr            symlink into the bundle
  usr/bin/{actool,xcstringstool,codesign}            only with --stubs: logging shims, compile nothing
  usr/bin/{actool,xcstringstool,ibtool,codesign,derq,bitcode_strip,strip,lsregister,embeddedBinaryValidationUtility,copypng,lipo,metal,metallib,TextureConverter,momc,mapc} only with --standins (3.INIX-078, momc and mapc 4.INIX-608 (scripts/appletools/coredata.py, Xcode major from --xcode-version-plist), copypng 3.INIX-537, lipo 3.INIX-553 (the WatchKit stub copy), TextureConverter 4.INIX-232/4.INIX-601 (native tc27 with the guard of scripts/metal-wine/textures.py), derq 3.INIX-121, bitcode_strip 3.INIX-150, strip 3.INIX-655 (the Mach-O strip PbxCp runs), metal and metallib backed natively by scripts/appletools/msl.py): launchers for the real Linux stand-ins in scripts/swiftbuild/standins,
  usr/libexec/inix/scripts/...                       copied here together with the scripts they import (assets/car.py, l10n/l10n.py, ib/*.py)
DT* keys (3.INIX-388): the platform Info.plist AdditionalInfo gets DTSDKName (the SDK's CanonicalName, not the Swift SDK manifest path Swift Build
would write), DTPlatformBuild and DTSDKBuild (SDK ProductBuildVersion) and, with --xcode-version-plist (an Xcode version.plist), DTXcode and DTXcodeBuild.
--xcode-sdks DIR (4.INIX-199): an Xcode 27 SDK extraction (its sdks folder); its AppleTVOS, AppleTVSimulator, XROS and XRSimulator platforms are added too,
with the xtool defaults (lld, SWIFT_RESOURCE_DIR, CLANG_RESOURCE_DIR) that their Info.plist lacks. Their Developer links to the bundle's
extra-platforms/<name>.platform/Developer when the bundle has one (make_swift_sdk.py, with the macro plugin server of 3.INIX-572).
--platform-developer NAME=DIR (10.INIX-742, repeatable): Platforms/NAME.platform/Developer is the union of the bundle's and DIR (the Xcode platform's
Developer folder: Library/Frameworks/XCTest.framework, Library/PrivateFrameworks, usr/lib), so an app-hosted test build embeds XCTest in its host as Xcode does.
--platform-library DIR (4.INIX-608): DIR/<name>.platform/Library is linked as Platforms/<name>.platform/Library (the Messages extension stub;
DIR is written by scripts/sdk/lazy_paths.py from the pinned Xcode image).
Swift Build then finds the platforms (no more "unable to find platform"). Without the stubs the
resource tools stay absent and a package with asset catalogues or string catalogues fails (3.INIX-078).
"""
import argparse, json, os, plistlib, shutil, subprocess, sys, tempfile

SHIM = """#!/bin/sh
# INIX-077 stub: records the call, compiles nothing.
echo "$(basename "$0") $*" >> "$(dirname "$0")/../../shim.log"
case "$(basename "$0")" in
  actool)
    case "$*" in *--version*) printf '%s' '<?xml version="1.0" encoding="UTF-8"?><plist version="1.0"><dict><key>com.apple.actool.version</key><dict><key>bundle-version</key><string>27000</string><key>short-bundle-version</key><string>27.0</string></dict></dict></plist>'; exit 0;; esac
    # Create the empty outputs Swift Build expects, so the task graph completes.
    while [ $# -gt 0 ]; do
      case "$1" in
        --compile) mkdir -p "$2";;
        --export-dependency-info) printf '\\000actool\\000' > "$2";;
        --generate-swift-asset-symbols|--generate-objc-asset-symbols|--generate-objc-asset-symbol-index) : > "$2";;
        --output-partial-info-plist) printf '%s' '<?xml version="1.0" encoding="UTF-8"?><plist version="1.0"><dict/></plist>' > "$2";;
      esac
      shift
    done;;
  xcstringstool)
    if [ "$1" = generate-symbols ]; then
      # `generate-symbols ... --output-directory DIR FILE.xcstrings` writes DIR/GeneratedStringSymbols_FILE.swift
      for a; do case "$prev" in --output-directory) d=$a;; esac; prev=$a; f=$a; done
      b=$(basename "$f" .xcstrings); mkdir -p "$d"; : > "$d/GeneratedStringSymbols_$b.swift"
    fi;;
esac
exit 0
"""


EXTRA = ("AppleTVOS", "AppleTVSimulator", "XROS", "XRSimulator", "WatchOS", "WatchSimulator")  # 4.INIX-199; watchOS 3.INIX-537
XTOOL_DEFAULTS = {"ALTERNATE_LINKER": "lld", "CLANG_RESOURCE_DIR": "$(SWIFT_RESOURCE_DIR)/clang", "SWIFT_RESOURCE_DIR": "$(PLATFORM_DIR)/../../Toolchains/XcodeDefault.xctoolchain/usr/lib/swift"}
REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../.."))
STANDIN_FILES = ["swiftbuild/standins/" + f for f in ("common.py", "symbols.py", "symbol_conflicts.py", "actool.py", "xcstringstool.py", "ibtool.py", "codesign.py", "cdflags.py", "cmsresign.py", "reqtext.py", "constraints.py", "derq.py", "bitcode_strip.py", "strip.py", "lsregister.py", "embeddedBinaryValidationUtility.py", "modules_verifier.py", "copypng.py", "lipo.py", "metal.py", "metallib.py", "TextureConverter.py", "momc.py", "mapc.py")] + [
    "assets/car.py", "assets/watchcar.py", "assets/visioncar.py", "assets/vtexture.py", "assets/colourdm2.py", "assets/lzfse.py",
    # 4.INIX-552: the other car writers the actool stand-in imports (texture sets, single-size and Icon Composer icons, Mac Catalyst)
    "assets/texturecar.py", "assets/astc.py", "assets/iconcar.py", "assets/rbcpu.py", "assets/icon_tables_509.bin", "assets/icon_levels_527.bin", "assets/catalystcar.py", "assets/icnscat.py",
    "assets/unicar.py", "assets/jpegfile.py", "assets/heicfile.py", "assets/stickercar.py", "assets/vectorcar.py", "assets/symbolcar.py", "assets/svgdraw.py", "assets/pdfdraw.py", "assets/vraster.py", "assets/vstroke.py", "assets/syscolours.py",  # mo-u65lcr: the writer of every asset kind
    "assets/dither668.bin", "assets/curve16_718.bin", "assets/icns_template_544.bin", "assets/rbcpu_27.json", "assets/rbcpu_layers.json",  # mo-u65lcr: 16-bit PNG files, Catalyst icns and Icon Composer icons: read by files of this list
    "assets/maccar.py", "assets/icnsmac.py",  # 4.INIX-608: the macOS app icon and image set writer and its icns
    "assets/tvcar.py", "assets/radiosity239.py",  # mo-734w4v: the tvOS brand asset writer (App Icon and Top Shelf Image) and its blurred layer
    "assets/iconscale.py",  # 10.INIX-743: the 120 and 152 px iOS app icon files watchcar.ios_appicon_608 writes (4.INIX-635)
    "assets/cgbi.py",  # 10.INIX-799: the CgBI form of the loose iOS app icon PNGs (actool --compress-pngs)
    "assets/ciscale_669.py",  # 10.INIX-746: icnsmac.py imports it to scale a macOS app icon (the converter's AppIcon set has 16 to 512 px only)
    "l10n/l10n.py", "ib/xib2nib.py", "ib/ibarchive.py", "ib/nibarchive.py", "ib/macnib.py", "ib/appkit.py", "ib/aksb.py", "ib/aklayout.py", "ib/aksizes.py", "ib/akcolor.py", "ib/akgrid.py", "ib/aktile.py", "ib/autolayout.py", "ib/ib_blobs.py", "ib/tiling.py", "ib/cfplist.py", "ib/watchsb.py", "ib/font_widths_618.json", "ib/font_metrics_626.json.gz", "metal-wine/textures.py", "signing/adhoc.py", "appletools/coredata.py", "appletools/msl.py", "appletools/mslparse.py", "appletools/metal.py", "appletools/llir.py", "appletools/bcw.py", "appletools/bitcode.py", "appletools/reflect.py"]


def install_standins(out, viraptor, rcodesign, bitcode_strip=None, metal_env=None, xcode_version=None):
    """Copy the stand-ins (and what they import) under OUT/usr/libexec/inix and write one launcher per tool into OUT/usr/bin.
    Swift Build finds them through Settings.createExecutableSearchPaths: DEVELOPER_DIR/usr/bin is on the stacked search path."""
    for f in STANDIN_FILES:
        dst = os.path.join(out, "usr/libexec/inix/scripts", f)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy(os.path.join(REPO, "scripts", f), dst)
    b = os.path.join(out, "usr/bin")
    os.makedirs(b, exist_ok=True)
    for t in ("actool", "xcstringstool", "ibtool", "codesign", "derq", "bitcode_strip", "strip", "lsregister", "embeddedBinaryValidationUtility", "copypng", "lipo", "metal", "metallib", "TextureConverter", "momc", "mapc", "modules-verifier"):
        with open(os.path.join(b, t), "w") as f:
            f.write("#!/bin/sh\n" + (f'export INIX_VIRAPTOR_ACTOOL="${{INIX_VIRAPTOR_ACTOOL:-{viraptor}}}"\n' if viraptor else "")
                    + (f'export INIX_RCODESIGN="${{INIX_RCODESIGN:-{rcodesign}}}"\n' if rcodesign else "")
                    + (f'export INIX_BITCODE_STRIP="${{INIX_BITCODE_STRIP:-{bitcode_strip}}}"\n' if bitcode_strip else "")
                    + (f'export INIX_XCODE_VERSION="${{INIX_XCODE_VERSION:-{xcode_version}}}"\n' if xcode_version and t == "lipo" else "")
                    + (f'export INIX_COREDATA_XCODE="${{INIX_COREDATA_XCODE:-{xcode_version.split(".")[0]}}}"\n' if xcode_version and t in ("momc", "mapc") else "")  # 4.INIX-608: coredata.py refuses any Xcode but 26 and 27
                    + (f'export INIX_ACTOOL_XCODE="${{INIX_ACTOOL_XCODE:-{xcode_version.split(".")[0]}}}"\n' if xcode_version and xcode_version.split(".")[0] in ("26", "27") and t in ("actool", "xcstringstool") else "")  # 4.INIX-569: the actool version record and symbol forms of that Xcode
                    + (f'export INIX_ACTOOL_XCODE_RELEASE="${{INIX_ACTOOL_XCODE_RELEASE:-{xcode_version}}}"\n' if xcode_version in ("27.0", "27.1") and t == "actool" else "")  # 9.INIX-643: the car's authoring string names the 27.x release
                    + f'exec python3 -I "$(dirname "$0")/../libexec/inix/scripts/swiftbuild/standins/{t.replace("-", "_")}.py" "$@"\n')
        os.chmod(os.path.join(b, t), 0o755)


def link(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    os.symlink(os.path.abspath(src), dst)


def union_link(srcs, dst):
    """10.INIX-742: DST as the union of the folders SRCS (first wins on a file): a name only one of them has is a symlink to it, a folder that several
    have is a real folder, merged the same way."""
    names = {}
    for s in srcs:
        for n in sorted(os.listdir(s)): names.setdefault(n, []).append(os.path.join(s, n))
    os.makedirs(dst, exist_ok=True)
    for n, ps in sorted(names.items()):
        dirs = [x for x in ps if os.path.isdir(x)]
        if len(dirs) > 1: union_link(dirs, os.path.join(dst, n))
        else: os.symlink(os.path.abspath(ps[0]), os.path.join(dst, n))


def dt_keys(src, xcode_version_plist=None):
    """3.INIX-388: values for the DT* keys of a platform's AdditionalInfo. Swift Build fills them from $(SDK_NAME), which for a Swift SDK is the manifest
    path, and from placeholder Xcode versions (99T999). The SDK's own CanonicalName and build are what Xcode writes.
    shortcut: DTPlatformBuild takes the SDK build (Xcode 26.0 writes the same value for both on iOS), upgrade when a platform build is on disk."""
    out = {}
    sdks = os.path.join(src, "Developer/SDKs")
    for n in sorted(os.listdir(sdks)) if os.path.isdir(sdks) else ():
        sdk = os.path.join(sdks, n)
        if os.path.islink(sdk) or not os.path.isfile(os.path.join(sdk, "SDKSettings.json")):
            continue  # the unversioned `iPhoneOS.sdk` link points at the versioned one
        out["DTSDKName"] = json.load(open(os.path.join(sdk, "SDKSettings.json")))["CanonicalName"]
        sv = os.path.join(sdk, "System/Library/CoreServices/SystemVersion.plist")
        if os.path.isfile(sv):
            out["DTPlatformBuild"] = out["DTSDKBuild"] = plistlib.load(open(sv, "rb"))["ProductBuildVersion"]
        break
    if xcode_version_plist:
        v = plistlib.load(open(xcode_version_plist, "rb"))
        maj, mnr, pat = (list(map(int, v["CFBundleShortVersionString"].split("."))) + [0, 0])[:3]
        out["DTXcode"], out["DTXcodeBuild"] = f"{maj * 100 + mnr * 10 + pat:04d}", v["ProductBuildVersion"]
    return out


def xcode_version_settings(xcode_version_plist):
    """XCODE_VERSION_MAJOR, _MINOR, _ACTUAL and XCODE_PRODUCT_BUILD_VERSION as Swift Build computes them from an Xcode version.plist (Settings.swift)."""
    v = plistlib.load(open(xcode_version_plist, "rb"))
    maj, mnr, pat = (list(map(int, v["CFBundleShortVersionString"].split("."))) + [0, 0])[:3]
    return {"XCODE_VERSION_MAJOR": f"{maj * 100:04d}", "XCODE_VERSION_MINOR": f"{maj * 100 + mnr * 10:04d}", "XCODE_VERSION_ACTUAL": f"{maj * 100 + mnr * 10 + pat:04d}",
            "XCODE_PRODUCT_BUILD_VERSION": v["ProductBuildVersion"]}


def generate(bundle, out, stubs, standins=False, viraptor=None, rcodesign=None, bitcode_strip=None, metal_env=None, xcode_sdks=None, xcode_version_plist=None, platform_library=None, platform_developer=None):
    if stubs and standins:
        raise SystemExit("--stubs and --standins exclude each other")
    dev = os.path.join(bundle, "Developer")
    plats = sorted(p for p in os.listdir(os.path.join(dev, "Platforms")) if p.endswith(".platform"))
    if not plats:
        raise SystemExit(f"no *.platform under {dev}/Platforms")
    if os.path.exists(out) and os.listdir(out):
        raise SystemExit(f"{out} exists and is not empty")
    srcs = {p: os.path.join(dev, "Platforms", p) for p in plats}
    for e in EXTRA if xcode_sdks else ():
        if e + ".platform" in srcs:
            continue
        if not os.path.isfile(os.path.join(xcode_sdks, e + ".platform", "Info.plist")):
            raise SystemExit(f"{xcode_sdks}/{e}.platform/Info.plist not found")
        srcs[e + ".platform"] = os.path.join(os.path.abspath(xcode_sdks), e + ".platform")
    plats = sorted(srcs)
    for p in plats:
        src = srcs[p]
        devsrc = os.path.join(src, "Developer")
        # 3.INIX-572: an extra platform's Developer comes from the bundle's extra-platforms (make_swift_sdk.py) when it is there: it holds the
        # macro plugin markers and swift-plugin-server that the Xcode extraction lacks (a macro bundle routes them to the Linux plugin too).
        if os.path.isdir(os.path.join(bundle, "extra-platforms", p, "Developer")) and not src.startswith(os.path.abspath(dev) + os.sep):
            devsrc = os.path.join(bundle, "extra-platforms", p, "Developer")
        if (platform_developer or {}).get(p[:-len(".platform")]):
            # 10.INIX-742: the platform's Developer/Library and usr/lib from Xcode (XCTest, XCTestCore, libXCTestBundleInject.dylib, ...), which Swift Build
            # copies into the host app of an app-hosted test bundle (Frameworks), as Xcode does; the consumer entry passes its INIX_SIM_DEVELOPER
            union_link([devsrc, platform_developer[p[:-len(".platform")]]], os.path.join(out, "Platforms", p, "Developer"))
        else: link(devsrc, os.path.join(out, "Platforms", p, "Developer"))
        if platform_library and os.path.isdir(os.path.join(platform_library, p, "Library")):
            # 4.INIX-608: the platform's own Library (Application Support/MessagesApplicationExtensionStub, which Swift Build copies into a
            # Messages extension that has no code), extracted from the pinned Xcode image by scripts/sdk/lazy_paths.py
            link(os.path.join(os.path.abspath(platform_library), p, "Library"), os.path.join(out, "Platforms", p, "Library"))
        info = plistlib.load(open(os.path.join(src, "Info.plist"), "rb"))
        dp = info.setdefault("DefaultProperties", {})
        changed = False
        if xcode_sdks and src.startswith(os.path.abspath(xcode_sdks) + os.sep):
            dp.update(XTOOL_DEFAULTS); changed = True
        if "SWIFT_RESOURCE_DIR" in dp and "SWIFT_LIBRARY_PATH" not in dp:
            # 3.INIX-557: Xcode's clang link gets -L<toolchain>/usr/lib/swift/<platform>, where the autolinked libswiftCompatibility*.a are.
            # Swift Build finds that folder in the toolchain list, which here starts with the host Linux toolchain (only usr/lib/swift),
            # so LINKER_DRIVER=clang failed with `undefined symbol: _swift_FORCE_LOAD_$_swiftCompatibility56`. Name it explicitly.
            dp["SWIFT_LIBRARY_PATH"] = "$(SWIFT_RESOURCE_DIR)/$(PLATFORM_NAME)"
            changed = True
        if standins:
            # Swift Build runs the CodeSign task through the CODESIGN build setting (CodesignToolSpec.computeExecutablePath), not the
            # xcspec's absolute /usr/bin/codesign. Apple's platform Info.plist defaults it to `true` (a no-op); point it at the stand-in.
            dp["CODESIGN"] = os.path.join(os.path.abspath(out), "usr/bin/codesign")
            changed = True
        if xcode_version_plist:
            # 3.INIX-567: Swift Build reads the Xcode version from DEVELOPER_DIR/../version.plist only for an Xcode developer path; here it falls back to
            # 99.99.99, so XCODE_VERSION_MAJOR was 9900 and a project's $(WATCHOS_DEPLOYMENT_TARGET_XCODE_$(XCODE_VERSION_MAJOR)) (Alamofire) came out empty
            dp.update(xcode_version_settings(xcode_version_plist)); changed = True
        ai = info.get("AdditionalInfo", {})
        for k, v in dt_keys(src, xcode_version_plist).items():
            if k in ai and ai[k] != v:  # only keys the platform already declares
                ai[k] = v; changed = True
        if dp.get("AD_HOC_CODE_SIGNING_ALLOWED") == "NO":
            # The simulator platform forbids ad hoc signing, and Swift Build then rejects the package build
            # ("Ad Hoc code signing is not allowed with SDK"). Nothing is signed here, so allow it.
            dp["AD_HOC_CODE_SIGNING_ALLOWED"] = "YES"
            changed = True
        if changed:
            with open(os.path.join(out, "Platforms", p, "Info.plist"), "wb") as f:
                plistlib.dump(info, f)
        else:
            link(os.path.join(src, "Info.plist"), os.path.join(out, "Platforms", p, "Info.plist"))
    tc = os.path.join(dev, "Toolchains/XcodeDefault.xctoolchain/usr")
    if os.path.isdir(tc):
        link(tc, os.path.join(out, "Toolchains/XcodeDefault.xctoolchain/usr"))
    if stubs:
        b = os.path.join(out, "usr/bin")
        os.makedirs(b)
        for t in ("actool", "xcstringstool", "codesign"):
            with open(os.path.join(b, t), "w") as f:
                f.write(SHIM)
            os.chmod(os.path.join(b, t), 0o755)
    if standins:
        install_standins(out, os.path.abspath(viraptor) if viraptor else None, os.path.abspath(rcodesign) if rcodesign else None, os.path.abspath(bitcode_strip) if bitcode_strip else None, metal_env,
                         plistlib.load(open(xcode_version_plist, "rb"))["CFBundleShortVersionString"] if xcode_version_plist else None)  # 3.INIX-553: lipo's x86 alignment depends on the Xcode version
    return plats


def self_test():
    with tempfile.TemporaryDirectory() as t:
        bundle = os.path.join(t, "b.artifactbundle")
        for p in ("iPhoneOS", "MacOSX"):
            d = os.path.join(bundle, "Developer/Platforms", p + ".platform")
            os.makedirs(os.path.join(d, "Developer/SDKs"))
            with open(os.path.join(d, "Info.plist"), "wb") as f:
                plistlib.dump({"Name": p.lower(), "DefaultProperties": {"AD_HOC_CODE_SIGNING_ALLOWED": "NO"} if p == "iPhoneOS" else {},
                           "AdditionalInfo": {"DTSDKName": "$(SDK_NAME)", "DTSDKBuild": "$(SDK_PRODUCT_BUILD_VERSION)", "DTXcode": "$(XCODE_VERSION_ACTUAL)", "DTXcodeBuild": "$(XCODE_PRODUCT_BUILD_VERSION)"}}, f)
        sdk = os.path.join(bundle, "Developer/Platforms/iPhoneOS.platform/Developer/SDKs/iPhoneOS27.0.sdk")
        os.makedirs(sdk + "/System/Library/CoreServices")
        os.symlink("iPhoneOS27.0.sdk", sdk[:-len("iPhoneOS27.0.sdk")] + "iPhoneOS.sdk")
        json.dump({"CanonicalName": "iphoneos27.0"}, open(sdk + "/SDKSettings.json", "w"))
        plistlib.dump({"ProductBuildVersion": "24A430"}, open(sdk + "/System/Library/CoreServices/SystemVersion.plist", "wb"))
        xv = os.path.join(t, "version.plist")
        plistlib.dump({"CFBundleShortVersionString": "26.1", "ProductBuildVersion": "17B100"}, open(xv, "wb"))
        os.makedirs(os.path.join(bundle, "Developer/Toolchains/XcodeDefault.xctoolchain/usr/lib"))
        out = os.path.join(t, "dev")
        lib = os.path.join(t, "platform-library")  # 4.INIX-608: only platforms that have a Library get one
        os.makedirs(f"{lib}/iPhoneOS.platform/Library/Application Support/MessagesApplicationExtensionStub")
        assert generate(bundle, out, True, platform_library=lib) == ["MacOSX.platform", "iPhoneOS.platform"]
        assert os.path.isdir(f"{out}/Platforms/iPhoneOS.platform/Library/Application Support/MessagesApplicationExtensionStub")
        assert not os.path.exists(f"{out}/Platforms/MacOSX.platform/Library")
        for p in ("iPhoneOS", "MacOSX"):
            assert plistlib.load(open(f"{out}/Platforms/{p}.platform/Info.plist", "rb"))["Name"] == p.lower()
            assert os.path.isdir(f"{out}/Platforms/{p}.platform/Developer/SDKs")
        assert plistlib.load(open(f"{out}/Platforms/iPhoneOS.platform/Info.plist", "rb"))["DefaultProperties"]["AD_HOC_CODE_SIGNING_ALLOWED"] == "YES"
        assert os.path.islink(f"{out}/Platforms/MacOSX.platform/Info.plist")
        assert os.path.isdir(f"{out}/Toolchains/XcodeDefault.xctoolchain/usr/lib")
        v = subprocess.run([f"{out}/usr/bin/actool", "--version", "--output-format", "xml1"], capture_output=True, check=True).stdout
        assert plistlib.loads(v)["com.apple.actool.version"]["short-bundle-version"] == "27.0"
        subprocess.run([f"{out}/usr/bin/xcstringstool", "generate-symbols", "--language", "swift", "--output-directory", f"{t}/g", f"{t}/Strings.xcstrings"], check=True)
        assert os.path.exists(f"{t}/g/GeneratedStringSymbols_Strings.swift")
        subprocess.run([f"{out}/usr/bin/codesign", "-s", "-", "x"], check=True)
        subprocess.run([f"{out}/usr/bin/actool", "A.xcassets", "--compile", f"{t}/o/c", "--export-dependency-info", f"{t}/o/d", "--output-partial-info-plist", f"{t}/o/p"], check=True)
        assert os.path.isdir(f"{t}/o/c") and open(f"{t}/o/d", "rb").read() == b"\0actool\0" and plistlib.load(open(f"{t}/o/p", "rb")) == {}
        log = open(f"{out}/shim.log").read()
        assert "actool --version" in log and "codesign -s - x" in log, log
        so = os.path.join(t, "dev-standins")
        generate(bundle, so, False, True, "/x/viraptor", "/x/rcodesign", None, None, None, xv)
        ai = plistlib.load(open(f"{so}/Platforms/iPhoneOS.platform/Info.plist", "rb"))["AdditionalInfo"]
        assert ai == {"DTSDKName": "iphoneos27.0", "DTSDKBuild": "24A430", "DTXcode": "2610", "DTXcodeBuild": "17B100"}, ai  # 3.INIX-388; Xcode 26.1 writes 2610
        dp = plistlib.load(open(f"{so}/Platforms/iPhoneOS.platform/Info.plist", "rb"))["DefaultProperties"]  # 3.INIX-567
        assert {k: dp[k] for k in ("XCODE_VERSION_MAJOR", "XCODE_VERSION_MINOR", "XCODE_VERSION_ACTUAL", "XCODE_PRODUCT_BUILD_VERSION")} == {
            "XCODE_VERSION_MAJOR": "2600", "XCODE_VERSION_MINOR": "2610", "XCODE_VERSION_ACTUAL": "2610", "XCODE_PRODUCT_BUILD_VERSION": "17B100"}, dp
        assert plistlib.load(open(f"{out}/Platforms/iPhoneOS.platform/Info.plist", "rb"))["AdditionalInfo"]["DTSDKName"] == "iphoneos27.0"
        assert plistlib.load(open(f"{so}/Platforms/MacOSX.platform/Info.plist", "rb"))["AdditionalInfo"]["DTSDKName"] == "$(SDK_NAME)"  # no SDK, left to Swift Build
        assert 'INIX_XCODE_VERSION="${INIX_XCODE_VERSION:-26.1}"' in open(f"{so}/usr/bin/lipo").read() and "INIX_XCODE_VERSION" not in open(f"{out}/usr/bin/codesign").read()
        assert 'INIX_ACTOOL_XCODE="${INIX_ACTOOL_XCODE:-26}"' in open(f"{so}/usr/bin/actool").read() and "INIX_ACTOOL_XCODE" not in open(f"{so}/usr/bin/lipo").read()
        assert "INIX_ACTOOL_XCODE_RELEASE" not in open(f"{so}/usr/bin/actool").read()  # 9.INIX-643: only a 27.0 or 27.1 version plist names the release
        so27 = os.path.join(t, "s27"); os.makedirs(so27); install_standins(so27, None, None, xcode_version="27.1")
        assert 'INIX_ACTOOL_XCODE_RELEASE="${INIX_ACTOOL_XCODE_RELEASE:-27.1}"' in open(f"{so27}/usr/bin/actool").read() and "RELEASE" not in open(f"{so27}/usr/bin/xcstringstool").read()
        assert os.path.exists(f"{so}/usr/libexec/inix/scripts/appletools/msl.py") and "INIX_WINE" not in open(f"{so}/usr/bin/metal").read()
        assert 'INIX_COREDATA_XCODE="${INIX_COREDATA_XCODE:-26}"' in open(f"{so}/usr/bin/momc").read() and os.path.exists(f"{so}/usr/libexec/inix/scripts/appletools/coredata.py")  # 4.INIX-608
        for tool in ("actool", "xcstringstool", "ibtool", "codesign", "derq", "bitcode_strip", "strip", "embeddedBinaryValidationUtility", "lipo", "metal", "metallib", "TextureConverter", "momc", "mapc"):
            assert os.access(f"{so}/usr/bin/{tool}", os.X_OK) and os.path.exists(f"{so}/usr/libexec/inix/scripts/swiftbuild/standins/{tool}.py")
        for p in ("iPhoneOS", "MacOSX"):
            assert plistlib.load(open(f"{so}/Platforms/{p}.platform/Info.plist", "rb"))["DefaultProperties"]["CODESIGN"] == f"{so}/usr/bin/codesign"
        assert "CODESIGN" not in plistlib.load(open(f"{out}/Platforms/MacOSX.platform/Info.plist", "rb")).get("DefaultProperties", {})
        assert "INIX_VIRAPTOR_ACTOOL" in open(f"{so}/usr/bin/actool").read() and os.path.exists(f"{so}/usr/libexec/inix/scripts/assets/car.py") and os.path.exists(f"{so}/usr/libexec/inix/scripts/assets/watchcar.py") and os.path.exists(f"{so}/usr/libexec/inix/scripts/assets/maccar.py") and os.path.exists(f"{so}/usr/libexec/inix/scripts/assets/icnsmac.py") and os.path.exists(f"{so}/usr/libexec/inix/scripts/assets/cgbi.py")  # 10.INIX-799: actool imports cgbi.py; 3.INIX-553: actool imports it for watchOS catalogues
        v = subprocess.run([f"{so}/usr/bin/ibtool", "--version"], capture_output=True, check=True).stdout
        assert plistlib.loads(v)["com.apple.ibtool.version"]["short-bundle-version"] == "27.0"
        # the bundle must be untouched and a second run into the same directory must refuse
        try:
            generate(bundle, out, True)
            raise AssertionError("expected refusal")
        except SystemExit:
            pass
        assert not os.path.exists(os.path.join(bundle, "shim.log"))
        # 4.INIX-199: extra platforms from an Xcode extraction get the xtool defaults; a bundle platform of the same name wins
        x = os.path.join(t, "x")
        for e in EXTRA:
            os.makedirs(os.path.join(x, e + ".platform/Developer/SDKs"))
            with open(os.path.join(x, e + ".platform/Info.plist"), "wb") as f:
                plistlib.dump({"Name": e.lower(), "DefaultProperties": {"AD_HOC_CODE_SIGNING_ALLOWED": "NO"} if e.endswith("Simulator") else {}}, f)
        xo = os.path.join(t, "dev-x")
        assert generate(bundle, xo, False, True, "/x/viraptor", xcode_sdks=x) == sorted(["iPhoneOS.platform", "MacOSX.platform"] + [e + ".platform" for e in EXTRA])
        for e in EXTRA:
            d = plistlib.load(open(f"{xo}/Platforms/{e}.platform/Info.plist", "rb"))["DefaultProperties"]
            assert d["ALTERNATE_LINKER"] == "lld" and d["SWIFT_LIBRARY_PATH"] == "$(SWIFT_RESOURCE_DIR)/$(PLATFORM_NAME)" and d["CODESIGN"] == f"{xo}/usr/bin/codesign" and os.path.isdir(f"{xo}/Platforms/{e}.platform/Developer/SDKs"), d
        assert plistlib.load(open(f"{xo}/Platforms/XRSimulator.platform/Info.plist", "rb"))["DefaultProperties"]["AD_HOC_CODE_SIGNING_ALLOWED"] == "YES"
        assert "ALTERNATE_LINKER" not in plistlib.load(open(f"{xo}/Platforms/iPhoneOS.platform/Info.plist", "rb"))["DefaultProperties"]
        # 3.INIX-572: the bundle's extra-platforms Developer (plugin markers and server) wins over the extraction's
        os.makedirs(os.path.join(bundle, "extra-platforms/XRSimulator.platform/Developer/usr/bin"))
        xo2 = os.path.join(t, "dev-x2"); generate(bundle, xo2, False, True, "/x/viraptor", xcode_sdks=x)
        assert os.path.isdir(f"{xo2}/Platforms/XRSimulator.platform/Developer/usr/bin") and os.path.isdir(f"{xo2}/Platforms/AppleTVOS.platform/Developer/SDKs")
        assert os.path.realpath(f"{xo2}/Platforms/XRSimulator.platform/Developer") == os.path.realpath(os.path.join(bundle, "extra-platforms/XRSimulator.platform/Developer"))
    print("self-test ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle"); ap.add_argument("--out"); ap.add_argument("--stubs", action="store_true")
    ap.add_argument("--standins", action="store_true"); ap.add_argument("--viraptor"); ap.add_argument("--rcodesign"); ap.add_argument("--bitcode-strip")
    ap.add_argument("--wine"); ap.add_argument("--metal-installer"); ap.add_argument("--metal-cache"); ap.add_argument("--p7zip")
    ap.add_argument("--xcode-sdks"); ap.add_argument("--xcode-version-plist"); ap.add_argument("--platform-library")
    ap.add_argument("--platform-developer", action="append", default=[])  # 10.INIX-742: NAME=DIR, e.g. iPhoneSimulator=<the platform's Developer folder>
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        self_test()
    elif a.bundle and a.out:
        print("\n".join(generate(a.bundle, a.out, a.stubs, a.standins, a.viraptor, a.rcodesign, a.bitcode_strip,
                                        None, a.xcode_sdks, a.xcode_version_plist, a.platform_library,
                                        dict(x.split("=", 1) for x in a.platform_developer))))
    else:
        ap.error("need --bundle and --out, or --self-test")
