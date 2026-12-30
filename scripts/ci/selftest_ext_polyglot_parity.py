#!/usr/bin/env python3 -I
"""Offline Linux parity self-test for App Extensions, XPC Helpers, and Polyglot Mixed Targets (mo-stcc1y).

Stdlib-only, deterministic, no SDK or Apple toolchain required.
Run: python3 -I scripts/ci/selftest_ext_polyglot_parity.py
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import plistlib
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]

sys.path[:0] = [
    str(REPO / "scripts" / "bundle"),
    str(REPO / "scripts" / "xcodeproj-ingest"),
    str(REPO / "scripts" / "swiftbuild" / "standins"),
    str(REPO / "scripts" / "appletools"),
    str(REPO / "scripts" / "ios-ext"),
]

from assemble import assemble, make_ipa  # noqa: E402
from check import check  # noqa: E402
from common import PLATFORMS, make_macho  # noqa: E402
from compare_extracts import compare, manifest  # noqa: E402
import coreml  # noqa: E402
import embeddedBinaryValidationUtility as ebv  # noqa: E402
import ingest  # noqa: E402
import to_pif  # noqa: E402
import verify as ios_ext_verify  # noqa: E402


def _load_metal_standin():
    # Load standins/metal.py under a distinct name so it does not shadow appletools/metal.py.
    standin_path = REPO / "scripts" / "swiftbuild" / "standins" / "metal.py"
    appletools_dir = str(REPO / "scripts" / "appletools")
    standins_dir = str(standin_path.parent)
    old_path = list(sys.path)
    try:
        sys.path = [appletools_dir] + [p for p in old_path if p not in (appletools_dir, standins_dir)]
        spec = importlib.util.spec_from_file_location("inix_metal_standin", standin_path)
        mod = importlib.util.module_from_spec(spec)
        assert spec and spec.loader
        spec.loader.exec_module(mod)
        return mod
    finally:
        sys.path = old_path


metal_standin = _load_metal_standin()

FIXED_EPOCH = 1700000000
FAILS: list[str] = []


def expect(cond: bool, msg: str) -> None:
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


def _sha256_file(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _write_exe(path: Path, platform: str, deps: list[str], tail: bytes = b"", minos=(27, 0), ftype=2) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(make_macho(platform, deps=deps, minos=minos, ftype=ftype) + tail)
    return str(path)


def _fw(names):
    return [f"/System/Library/Frameworks/{n}.framework/{n}" for n in names] + ["/usr/lib/libSystem.B.dylib"]


def _sdk(platform: str) -> dict[str, str]:
    return {"canonical": f"{platform}27.0", "version": "27.0"}


def _build_ios_ext_spec(work: Path, platform: str, use_ex_attr_for_appintents: bool = False) -> dict:
    ex_dir = REPO / "examples" / "ios-extensions"
    cfg = json.loads((ex_dir / "config" / "info.json").read_text(encoding="utf-8"))
    bid = "uk.co.dynacom.inix.iosext"
    group = "group.uk.co.dynacom.inix.iosext"
    host_exe = _write_exe(
        work / "Host",
        platform,
        _fw(["SwiftUI", "ActivityKit", "AppIntents", "Foundation"]),
        group.encode(),
    )
    plugins = []
    for name, (_, principal, _, fws, entry) in ios_ext_verify.EXPECT.items():
        exe = _write_exe(
            work / name,
            platform,
            _fw(fws),
            entry.encode() + b"\0" + group.encode() + b"\0" + name.encode() + b"Class",
        )
        info = json.loads(json.dumps(cfg["extensions"][name]))
        if principal:
            info["NSExtension"]["NSExtensionPrincipalClass"] = f"{name}.{name}Class"
        if use_ex_attr_for_appintents and name == "AppIntentsExt":
            info.pop("NSExtension", None)
            info["EXAppExtensionAttributes"] = {
                "EXExtensionPointIdentifier": "com.apple.appintents-extension",
            }
        plugins.append(
            dict(
                kind="appex",
                platform=platform,
                name=name,
                bundle_id=f"{bid}.{name.lower()}",
                executable=exe,
                min_os="27.0",
                sdk=_sdk(platform),
                info=info,
            )
        )
    return dict(
        kind="app",
        platform=platform,
        name="IOSExt",
        bundle_id=bid,
        executable=host_exe,
        min_os="27.0",
        sdk=_sdk(platform),
        info=cfg["host"],
        privacy=str(ex_dir / "config" / "PrivacyInfo.xcprivacy"),
        plugins=plugins,
    )


def test_cross_platform_extensions_and_helpers(tmp: Path) -> None:
    ex_dir = REPO / "examples" / "ios-extensions"
    host_ents = plistlib.loads((ex_dir / "config" / "host.entitlements").read_bytes())
    ext_ents = plistlib.loads((ex_dir / "config" / "extension.entitlements").read_bytes())

    # 1. iOS / iPadOS full extension matrix + entitlements + deterministic IPA packaging
    for plat in ("iphoneos", "iphonesimulator"):
        d1, d2 = tmp / f"ios-{plat}-1", tmp / f"ios-{plat}-2"
        app1 = assemble(_build_ios_ext_spec(d1, plat), str(d1 / "out"))
        app2 = assemble(_build_ios_ext_spec(d2, plat), str(d2 / "out"))
        res = ios_ext_verify.verify(app1, plat, host_ents=host_ents, ext_ents=ext_ents)
        failed = [k for k, v in res.items() if not v]
        expect(not failed, f"{plat}: all {len(res)} extension & entitlement checks pass" + (f": {failed[:2]}" if failed else ""))
        ipa1 = make_ipa(app1, str(d1 / "IOSExt.ipa"), times=FIXED_EPOCH)
        ipa2 = make_ipa(app2, str(d2 / "IOSExt.ipa"), times=FIXED_EPOCH)
        expect(_sha256_file(ipa1) == _sha256_file(ipa2), f"{plat}: deterministic IPA packaging byte-identical")

    # 2. Modern ExtensionKit (EXAppExtensionAttributes) validation in check.py and embeddedBinaryValidationUtility.py
    dex = tmp / "ex-ios"
    ex_app = assemble(_build_ios_ext_spec(dex, "iphoneos", use_ex_attr_for_appintents=True), str(dex / "out"))
    ex_check = check(ex_app, platform="iphoneos")
    ex_failed = [k for k, v in ex_check.items() if not v]
    expect(not ex_failed, f"ExtensionKit EXAppExtensionAttributes passes check.py ({len(ex_check)} checks)" + (f": {ex_failed[:2]}" if ex_failed else ""))

    appex_path = os.path.join(ex_app, "PlugIns", "AppIntentsExt.appex")
    parent_plist = os.path.join(ex_app, "Info.plist")
    expect(ebv.check(appex_path, None, parent_plist) == [], "embeddedBinaryValidationUtility accepts EXAppExtensionAttributes appex (unsigned)")

    # Negative: signed check rejects missing _CodeSignature/CodeResources and bad identity
    errs_nosig = ebv.check(appex_path, "-", parent_plist)
    expect(any("not signed" in e for e in errs_nosig), "embeddedBinaryValidationUtility rejects unsigned appex when -signing-cert - is given")
    errs_badid = ebv.check(appex_path, "not-a-cert", parent_plist)
    expect(any("unsupported signing identity" in e for e in errs_badid), "embeddedBinaryValidationUtility rejects invalid signing identity")

    # Negative: version mismatch & bundle id prefix violation
    bad_ver_dir = tmp / "ex-bad-ver"
    shutil.copytree(appex_path, bad_ver_dir / "Bad.appex")
    bi = plistlib.loads((bad_ver_dir / "Bad.appex" / "Info.plist").read_bytes())
    bi["CFBundleVersion"] = "999"
    bi["CFBundleIdentifier"] = "com.other.bad"
    (bad_ver_dir / "Bad.appex" / "Info.plist").write_bytes(plistlib.dumps(bi))
    ver_errs = ebv.check(str(bad_ver_dir / "Bad.appex"), None, parent_plist)
    expect(any("CFBundleVersion" in e for e in ver_errs) and any("not prefixed" in e for e in ver_errs), "embeddedBinaryValidationUtility rejects version mismatch and bad bundle id prefix")

    # Negative: EXAppExtensionAttributes without EXExtensionPointIdentifier rejected by both checkers
    bad_ex_app = tmp / "ex-bad-point"
    shutil.copytree(ex_app, bad_ex_app / "IOSExt.app")
    pinfo = bad_ex_app / "IOSExt.app" / "PlugIns" / "AppIntentsExt.appex" / "Info.plist"
    d = plistlib.loads(pinfo.read_bytes())
    d["EXAppExtensionAttributes"] = {}
    pinfo.write_bytes(plistlib.dumps(d))
    bad_check = [k for k, v in check(str(bad_ex_app / "IOSExt.app"), platform="iphoneos").items() if not v]
    expect(any("EXAppExtensionAttributes" in k for k in bad_check), "check.py rejects EXAppExtensionAttributes with empty EXExtensionPointIdentifier")
    expect(any("no NSExtension" in e for e in ebv.check(str(pinfo.parent), None, str(bad_ex_app / "IOSExt.app" / "Info.plist"))), "embeddedBinaryValidationUtility rejects EXAppExtensionAttributes without point id")

    # Negative: non-string / whitespace extension point identifiers and empty NSExtension: {}
    for bad_label, mut in (
        ("empty NSExtension {}", {"NSExtension": {}}),
        ("NSExtension point int 1", {"NSExtension": {"NSExtensionPointIdentifier": 1}}),
        ("NSExtension point bool True", {"NSExtension": {"NSExtensionPointIdentifier": True}}),
        ("NSExtension point list", {"NSExtension": {"NSExtensionPointIdentifier": ["a"]}}),
        ("NSExtension point whitespace", {"NSExtension": {"NSExtensionPointIdentifier": "   "}}),
        ("EXAppExtensionAttributes point int 1", {"EXAppExtensionAttributes": {"EXExtensionPointIdentifier": 1}}),
        ("EXAppExtensionAttributes point bool True", {"EXAppExtensionAttributes": {"EXExtensionPointIdentifier": True}}),
        ("EXAppExtensionAttributes point list", {"EXAppExtensionAttributes": {"EXExtensionPointIdentifier": ["a"]}}),
        ("EXAppExtensionAttributes point whitespace", {"EXAppExtensionAttributes": {"EXExtensionPointIdentifier": "   "}}),
    ):
        bi = plistlib.loads(pinfo.read_bytes())
        bi.pop("NSExtension", None)
        bi.pop("EXAppExtensionAttributes", None)
        bi.update(mut)
        pinfo.write_bytes(plistlib.dumps(bi))
        chk = check(str(bad_ex_app / "IOSExt.app"), platform="iphoneos")
        chk_failed = [k for k, v in chk.items() if not v]
        expect(any("appex Info.plist has NSExtension or EXAppExtensionAttributes with an extension point" in k for k in chk_failed), f"check.py rejects {bad_label}")
        ebv_errs = ebv.check(str(pinfo.parent), None, str(bad_ex_app / "IOSExt.app" / "Info.plist"))
        expect(any("no NSExtension or EXAppExtensionAttributes" in e for e in ebv_errs), f"embeddedBinaryValidationUtility rejects {bad_label}")

    # Regression: sibling .appex plugins never overwrite each other's check result (first OR last alphabetically)
    sib_names = sorted(p.name for p in (Path(ex_app) / "PlugIns").iterdir() if p.suffix == ".appex")
    expect(len(sib_names) >= 2, f"IOSExt fixture has multiple sibling .appex plugins ({sib_names})")
    for bad_name in (sib_names[0], sib_names[-1]):
        sib_app = tmp / f"sib-overwrite-{bad_name.removesuffix('.appex')}" / "IOSExt.app"
        shutil.copytree(ex_app, sib_app)
        sib_pinfo = sib_app / "PlugIns" / bad_name / "Info.plist"
        sd = plistlib.loads(sib_pinfo.read_bytes())
        sd.pop("NSExtension", None)
        sd.pop("EXAppExtensionAttributes", None)
        sib_pinfo.write_bytes(plistlib.dumps(sd))
        sib_check = check(str(sib_app), platform="iphoneos")
        sib_failed = [k for k, v in sib_check.items() if not v]
        expect(
            any(f"/{bad_name}: appex Info.plist has NSExtension or EXAppExtensionAttributes with an extension point" in k for k in sib_failed),
            f"check.py isolates failure on {bad_name} without sibling overwrite",
        )

    # Regression: scripts/tvos-lab/run.py expected check label matches check.py's emitted key
    tv_run_text = (REPO / "scripts" / "tvos-lab" / "run.py").read_text(encoding="utf-8")
    emitted_labels = {k.split(": ", 1)[1] for k in chk if ": " in k}
    import re as _re
    m_tv = _re.search(r'\("no-extension-point",[^\n]*,\s*"([^"]+)"\),', tv_run_text)
    expect(bool(m_tv) and m_tv.group(1) in emitted_labels, f"tvos-lab/run.py no-extension-point matches check.py label ({m_tv.group(1) if m_tv else None})")

    # ExtensionKit appex embedded in Extensions/ (in addition to PlugIns/)
    extdir_app = tmp / "ex-in-extensions" / "IOSExt.app"
    shutil.copytree(ex_app, extdir_app)
    os.makedirs(extdir_app / "Extensions", exist_ok=True)
    shutil.move(str(extdir_app / "PlugIns" / "AppIntentsExt.appex"), str(extdir_app / "Extensions" / "AppIntentsExt.appex"))
    extdir_check = check(str(extdir_app), platform="iphoneos")
    extdir_failed = [k for k, v in extdir_check.items() if not v]
    expect(not extdir_failed, f"ExtensionKit appex embedded in Extensions/ passes check.py ({len(extdir_check)} checks)" + (f": {extdir_failed[:2]}" if extdir_failed else ""))

    # 3. tvOS Top Shelf extension + deterministic IPA packaging
    tv_res = REPO / "examples" / "tvos-lab" / "Resources"
    for plat in ("appletvos", "appletvsimulator"):
        td1, td2 = tmp / f"tv-{plat}-1", tmp / f"tv-{plat}-2"
        def _mk_tv(d: Path) -> str:
            h = _write_exe(d / "TVLab", plat, _fw(["SwiftUI", "UIKit", "AVKit", "AVFoundation", "GameController", "TVUIKit", "Foundation"]))
            e = _write_exe(d / "TopShelf", plat, _fw(["TVServices", "Foundation"]))
            spec = dict(
                kind="app", platform=plat, name="TVLab", bundle_id="uk.co.dynacom.inix.tvoslab",
                min_os="27.0", sdk=_sdk(plat), executable=h,
                partial_plists=[str(tv_res / "Info.plist")],
                privacy=str(tv_res / "PrivacyInfo.xcprivacy"),
                plugins=[dict(
                    kind="appex", platform=plat, name="TopShelf",
                    bundle_id="uk.co.dynacom.inix.tvoslab.topshelf",
                    min_os="27.0", sdk=_sdk(plat), executable=e,
                    partial_plists=[str(tv_res / "TopShelf-Info.plist")],
                )],
            )
            return assemble(spec, str(d / "out"))
        tapp1, tapp2 = _mk_tv(td1), _mk_tv(td2)
        tfail = [k for k, v in check(tapp1, platform=plat).items() if not v]
        expect(not tfail, f"{plat}: Top Shelf extension bundle passes check.py" + (f": {tfail[:2]}" if tfail else ""))
        tipa1 = make_ipa(tapp1, str(td1 / "TVLab.ipa"), times=FIXED_EPOCH)
        tipa2 = make_ipa(tapp2, str(td2 / "TVLab.ipa"), times=FIXED_EPOCH)
        expect(_sha256_file(tipa1) == _sha256_file(tipa2), f"{plat}: deterministic Top Shelf IPA byte-identical")

    # 4. macOS XPC service + login item + loadable plug-in + ExtensionKit appex
    md1, md2 = tmp / "mac-1", tmp / "mac-2"
    def _mk_mac(d: Path) -> str:
        bid = "uk.co.dynacom.inix.macparity"
        spec = dict(
            kind="app", platform="macosx", name="MacParity", bundle_id=bid,
            min_os="14.0", sdk=_sdk("macosx"),
            executable=_write_exe(d / "MacParity", "macosx", _fw(["AppKit", "Foundation"]), minos=(14, 0)),
            xpc_services=[dict(
                kind="xpc", platform="macosx", name="Worker", bundle_id=f"{bid}.worker",
                min_os="14.0", sdk=_sdk("macosx"),
                executable=_write_exe(d / "Worker", "macosx", ["/usr/lib/libSystem.B.dylib"], minos=(14, 0)),
                info={"XPCService": {"ServiceType": "Application"}},
            )],
            login_items=[dict(
                kind="loginitem", platform="macosx", name="Helper", bundle_id=f"{bid}.helper",
                min_os="14.0", sdk=_sdk("macosx"),
                executable=_write_exe(d / "Helper", "macosx", ["/usr/lib/libSystem.B.dylib"], minos=(14, 0)),
                info={"LSUIElement": True},
            )],
            bundles=[dict(
                kind="bundle", platform="macosx", name="Plugin", bundle_id=f"{bid}.plugin",
                min_os="14.0", sdk=_sdk("macosx"),
                executable=_write_exe(d / "Plugin", "macosx", ["/usr/lib/libSystem.B.dylib"], minos=(14, 0), ftype=8),
                info={"NSPrincipalClass": "Plugin"},
            )],
            plugins=[dict(
                kind="appex", platform="macosx", name="ExtKit", bundle_id=f"{bid}.extkit",
                min_os="14.0", sdk=_sdk("macosx"),
                executable=_write_exe(d / "ExtKit", "macosx", _fw(["ExtensionFoundation", "Foundation"]), minos=(14, 0)),
                info={"EXAppExtensionAttributes": {"EXExtensionPointIdentifier": "com.apple.widgetkit-extension"}},
            )],
        )
        return assemble(spec, str(d / "out"))

    mapp1, mapp2 = _mk_mac(md1), _mk_mac(md2)
    mres = check(mapp1, platform="macosx")
    mfail = [k for k, v in mres.items() if not v]
    expect(not mfail, f"macosx: XPC + LoginItem + Bundle + ExtensionKit appex pass ({len(mres)} checks)" + (f": {mfail[:2]}" if mfail else ""))
    expect(compare(manifest(Path(mapp1)), manifest(Path(mapp2)))["equal"], "macosx: deterministic bundle tree manifests match")

    # 5. visionOS ExtensionKit extension + deterministic IPA packaging
    for plat in ("xros", "xrsimulator"):
        vd1, vd2 = tmp / f"vis-{plat}-1", tmp / f"vis-{plat}-2"
        def _mk_vis(d: Path) -> str:
            bid = "uk.co.dynacom.inix.visparity"
            spec = dict(
                kind="app", platform=plat, name="VisParity", bundle_id=bid,
                min_os="27.0", sdk=_sdk(plat),
                executable=_write_exe(d / "VisParity", plat, _fw(["SwiftUI", "RealityKit", "Foundation"])),
                info={"UIApplicationSceneManifest": {"UIApplicationSupportsMultipleScenes": True}},
                plugins=[dict(
                    kind="appex", platform=plat, name="SpatialExt", bundle_id=f"{bid}.spatialext",
                    min_os="27.0", sdk=_sdk(plat),
                    executable=_write_exe(d / "SpatialExt", plat, _fw(["ExtensionFoundation", "Foundation"])),
                    info={"EXAppExtensionAttributes": {"EXExtensionPointIdentifier": "com.apple.appintents-extension"}},
                )],
            )
            return assemble(spec, str(d / "out"))
        vapp1, vapp2 = _mk_vis(vd1), _mk_vis(vd2)
        vfail = [k for k, v in check(vapp1, platform=plat).items() if not v]
        expect(not vfail, f"{plat}: visionOS ExtensionKit bundle passes check.py" + (f": {vfail[:2]}" if vfail else ""))
        vipa1 = make_ipa(vapp1, str(vd1 / "VisParity.ipa"), times=FIXED_EPOCH)
        vipa2 = make_ipa(vapp2, str(vd2 / "VisParity.ipa"), times=FIXED_EPOCH)
        expect(_sha256_file(vipa1) == _sha256_file(vipa2), f"{plat}: deterministic visionOS IPA byte-identical")


def _write_polyglot_xcodeproj(root: Path) -> Path:
    """Create a deterministic polyglot .xcodeproj (Swift + Obj-C + Obj-C++ + C + C++ + Metal + CoreML) with app + appex + extensionkit targets."""
    src_dir = root / "PolyCore"
    src_dir.mkdir(parents=True, exist_ok=True)
    for name, body in {
        "Bridge.swift": "public struct Bridge { public init() {} }\n",
        "ObjCShim.m": "int objc_shim(void) { return 1; }\n",
        "ObjCppShim.mm": "extern \"C\" int objcpp_shim(void) { return 2; }\n",
        "KernelC.c": "int kernel_c(void) { return 3; }\n",
        "KernelCpp.cpp": "int kernel_cpp(void) { return 4; }\n",
        "KernelCxx.cxx": "int kernel_cxx(void) { return 5; }\n",
        "Kernel.h": "int kernel_c(void);\n",
        "Kernel.hpp": "int kernel_cpp();\n",
        "Shader.metal": "kernel void noop() {}\n",
        "Model.mlmodel": "stub-mlmodel",
        "Readme.md": "# PolyCore\n",
    }.items():
        (src_dir / name).write_text(body, encoding="utf-8")

    # CoreML package directory (must be treated as a leaf dir, not walked into resources)
    mlpkg = src_dir / "Program.mlpackage"
    (mlpkg / "Data" / "com.apple.CoreML").mkdir(parents=True, exist_ok=True)
    (mlpkg / "Manifest.json").write_text('{"fileFormatVersion":"1.0.0"}', encoding="utf-8")
    (mlpkg / "Data" / "com.apple.CoreML" / "model.mlmodel").write_text("stub", encoding="utf-8")

    proj = root / "Polyglot.xcodeproj"
    proj.mkdir(parents=True, exist_ok=True)

    pbx = """// !$*UTF8*$!
{
\tarchiveVersion = 1;
\tclasses = {
\t};
\tobjectVersion = 77;
\tobjects = {
\t\t000000000000000000000001 /* Project object */ = {
\t\t\tisa = PBXProject;
\t\t\tbuildConfigurationList = 000000000000000000000010;
\t\t\tcompatibilityVersion = "Xcode 16.0";
\t\t\tdevelopmentRegion = en;
\t\t\thasScannedForEncodableFiles = 0;
\t\t\tknownRegions = (en, Base, );
\t\t\tmainGroup = 000000000000000000000020;
\t\t\tproductRefGroup = 000000000000000000000021;
\t\t\ttargets = (
\t\t\t\t000000000000000000000100 /* PolyCore */,
\t\t\t\t000000000000000000000200 /* ShareExt */,
\t\t\t\t000000000000000000000300 /* SpatialExt */,
\t\t\t\t000000000000000000000400 /* PolyApp */,
\t\t\t);
\t\t};
\t\t000000000000000000000010 = {
\t\t\tisa = XCConfigurationList;
\t\t\tbuildConfigurations = (000000000000000000000011, );
\t\t\tdefaultConfigurationIsVisible = 0;
\t\t\tdefaultConfigurationName = Debug;
\t\t};
\t\t000000000000000000000011 /* Debug */ = {
\t\t\tisa = XCBuildConfiguration;
\t\t\tbuildSettings = {
\t\t\t\tIPHONEOS_DEPLOYMENT_TARGET = 17.0;
\t\t\t\tSDKROOT = iphoneos;
\t\t\t\tSWIFT_VERSION = 6.0;
\t\t\t};
\t\t\tname = Debug;
\t\t};
\t\t000000000000000000000020 = {
\t\t\tisa = PBXGroup;
\t\t\tchildren = (
\t\t\t\t000000000000000000000022 /* PolyCore */,
\t\t\t\t000000000000000000000021 /* Products */,
\t\t\t);
\t\t\tsourceTree = "<group>";
\t\t};
\t\t000000000000000000000021 = {
\t\t\tisa = PBXGroup;
\t\t\tchildren = (
\t\t\t\t000000000000000000000101 /* PolyCore.framework */,
\t\t\t\t000000000000000000000201 /* ShareExt.appex */,
\t\t\t\t000000000000000000000301 /* SpatialExt.appex */,
\t\t\t\t000000000000000000000401 /* PolyApp.app */,
\t\t\t);
\t\t\tname = Products;
\t\t\tsourceTree = "<group>";
\t\t};
\t\t000000000000000000000022 /* PolyCore */ = {
\t\t\tisa = PBXFileSystemSynchronizedRootGroup;
\t\t\tpath = PolyCore;
\t\t\tsourceTree = "<group>";
\t\t};
\t\t000000000000000000000101 = { isa = PBXFileReference; explicitFileType = wrapper.framework; includeInIndex = 0; path = PolyCore.framework; sourceTree = BUILT_PRODUCTS_DIR; };
\t\t000000000000000000000201 = { isa = PBXFileReference; explicitFileType = wrapper.app-extension; includeInIndex = 0; path = ShareExt.appex; sourceTree = BUILT_PRODUCTS_DIR; };
\t\t000000000000000000000301 = { isa = PBXFileReference; explicitFileType = wrapper.extensionkit-extension; includeInIndex = 0; path = SpatialExt.appex; sourceTree = BUILT_PRODUCTS_DIR; };
\t\t000000000000000000000401 = { isa = PBXFileReference; explicitFileType = wrapper.application; includeInIndex = 0; path = PolyApp.app; sourceTree = BUILT_PRODUCTS_DIR; };
\t\t000000000000000000000100 /* PolyCore */ = {
\t\t\tisa = PBXNativeTarget;
\t\t\tbuildConfigurationList = 000000000000000000000110;
\t\t\tbuildPhases = ();
\t\t\tdependencies = ();
\t\t\tfileSystemSynchronizedGroups = (000000000000000000000022, );
\t\t\tname = PolyCore;
\t\t\tproductName = PolyCore;
\t\t\tproductReference = 000000000000000000000101;
\t\t\tproductType = "com.apple.product-type.framework";
\t\t};
\t\t000000000000000000000110 = { isa = XCConfigurationList; buildConfigurations = (000000000000000000000111, ); defaultConfigurationName = Debug; };
\t\t000000000000000000000111 = { isa = XCBuildConfiguration; buildSettings = { PRODUCT_BUNDLE_IDENTIFIER = uk.co.dynacom.inix.polycore; }; name = Debug; };
\t\t000000000000000000000200 /* ShareExt */ = {
\t\t\tisa = PBXNativeTarget;
\t\t\tbuildConfigurationList = 000000000000000000000210;
\t\t\tbuildPhases = ();
\t\t\tdependencies = (000000000000000000000220, );
\t\t\tname = ShareExt;
\t\t\tproductName = ShareExt;
\t\t\tproductReference = 000000000000000000000201;
\t\t\tproductType = "com.apple.product-type.app-extension";
\t\t};
\t\t000000000000000000000210 = { isa = XCConfigurationList; buildConfigurations = (000000000000000000000211, ); defaultConfigurationName = Debug; };
\t\t000000000000000000000211 = { isa = XCBuildConfiguration; buildSettings = { PRODUCT_BUNDLE_IDENTIFIER = uk.co.dynacom.inix.polyapp.share; }; name = Debug; };
\t\t000000000000000000000220 = { isa = PBXTargetDependency; target = 000000000000000000000100; targetProxy = 000000000000000000000221; };
\t\t000000000000000000000221 = { isa = PBXContainerItemProxy; containerPortal = 000000000000000000000001; proxyType = 1; remoteGlobalIDString = 000000000000000000000100; remoteInfo = PolyCore; };
\t\t000000000000000000000300 /* SpatialExt */ = {
\t\t\tisa = PBXNativeTarget;
\t\t\tbuildConfigurationList = 000000000000000000000310;
\t\t\tbuildPhases = ();
\t\t\tdependencies = (000000000000000000000320, );
\t\t\tname = SpatialExt;
\t\t\tproductName = SpatialExt;
\t\t\tproductReference = 000000000000000000000301;
\t\t\tproductType = "com.apple.product-type.extensionkit-extension";
\t\t};
\t\t000000000000000000000310 = { isa = XCConfigurationList; buildConfigurations = (000000000000000000000311, ); defaultConfigurationName = Debug; };
\t\t000000000000000000000311 = { isa = XCBuildConfiguration; buildSettings = { PRODUCT_BUNDLE_IDENTIFIER = uk.co.dynacom.inix.polyapp.spatial; }; name = Debug; };
\t\t000000000000000000000320 = { isa = PBXTargetDependency; target = 000000000000000000000100; targetProxy = 000000000000000000000321; };
\t\t000000000000000000000321 = { isa = PBXContainerItemProxy; containerPortal = 000000000000000000000001; proxyType = 1; remoteGlobalIDString = 000000000000000000000100; remoteInfo = PolyCore; };
\t\t000000000000000000000400 /* PolyApp */ = {
\t\t\tisa = PBXNativeTarget;
\t\t\tbuildConfigurationList = 000000000000000000000410;
\t\t\tbuildPhases = (000000000000000000000430, );
\t\t\tdependencies = (
\t\t\t\t000000000000000000000420,
\t\t\t\t000000000000000000000421,
\t\t\t\t000000000000000000000422,
\t\t\t);
\t\t\tname = PolyApp;
\t\t\tproductName = PolyApp;
\t\t\tproductReference = 000000000000000000000401;
\t\t\tproductType = "com.apple.product-type.application";
\t\t};
\t\t000000000000000000000410 = { isa = XCConfigurationList; buildConfigurations = (000000000000000000000411, ); defaultConfigurationName = Debug; };
\t\t000000000000000000000411 = { isa = XCBuildConfiguration; buildSettings = { PRODUCT_BUNDLE_IDENTIFIER = uk.co.dynacom.inix.polyapp; }; name = Debug; };
\t\t000000000000000000000420 = { isa = PBXTargetDependency; target = 000000000000000000000100; targetProxy = 000000000000000000000423; };
\t\t000000000000000000000421 = { isa = PBXTargetDependency; target = 000000000000000000000200; targetProxy = 000000000000000000000424; };
\t\t000000000000000000000422 = { isa = PBXTargetDependency; target = 000000000000000000000300; targetProxy = 000000000000000000000425; };
\t\t000000000000000000000423 = { isa = PBXContainerItemProxy; containerPortal = 000000000000000000000001; proxyType = 1; remoteGlobalIDString = 000000000000000000000100; remoteInfo = PolyCore; };
\t\t000000000000000000000424 = { isa = PBXContainerItemProxy; containerPortal = 000000000000000000000001; proxyType = 1; remoteGlobalIDString = 000000000000000000000200; remoteInfo = ShareExt; };
\t\t000000000000000000000425 = { isa = PBXContainerItemProxy; containerPortal = 000000000000000000000001; proxyType = 1; remoteGlobalIDString = 000000000000000000000300; remoteInfo = SpatialExt; };
\t\t000000000000000000000430 /* Embed App Extensions */ = {
\t\t\tisa = PBXCopyFilesBuildPhase;
\t\t\tdstPath = "";
\t\t\tdstSubfolder = PlugIns;
\t\t\tfiles = (000000000000000000000431, 000000000000000000000432, );
\t\t\tname = "Embed App Extensions";
\t\t\trunOnlyForDeploymentPostprocessing = 0;
\t\t};
\t\t000000000000000000000431 = { isa = PBXBuildFile; fileRef = 000000000000000000000201; settings = { ATTRIBUTES = (CodeSignOnCopy, RemoveHeadersOnCopy, ); }; };
\t\t000000000000000000000432 = { isa = PBXBuildFile; fileRef = 000000000000000000000301; settings = { ATTRIBUTES = (CodeSignOnCopy, RemoveHeadersOnCopy, ); }; };
\t\t000000000000000000000433 = { isa = PBXBuildFile; fileRef = 000000000000000000000101; };
\t\t000000000000000000000440 = {
\t\t\tisa = PBXSourcesBuildPhase;
\t\t\tfiles = ();
\t\t};
\t};
\trootObject = 000000000000000000000001;
}
"""
    (proj / "project.pbxproj").write_text(pbx, encoding="utf-8")
    return proj


def _build_polyglot_pif(proj: Path) -> list[dict]:
    ws = type("WS", (), {"projects": {}, "siblings": ()})()
    pr = to_pif.Proj(ws, str(proj))
    return pr.pif({}, [])


def test_polyglot_build_graph_and_compilers(tmp: Path) -> None:
    # 1. ingest.COMPILED_RES covers Metal + CoreML (.mlmodel and .mlpackage)
    for ext in (".metal", ".mlmodel", ".mlpackage"):
        expect(ext in ingest.COMPILED_RES, f"ingest.COMPILED_RES contains {ext}")
    expect(ingest.copy_spec({"dstSubfolder": "PlugIns"}) == "13", "ingest.copy_spec maps dstSubfolder=PlugIns to spec 13")

    # 2. Generate and parse polyglot .xcodeproj twice for determinism
    p1 = _write_polyglot_xcodeproj(tmp / "poly1")
    p2 = _write_polyglot_xcodeproj(tmp / "poly2")
    pif1 = _build_polyglot_pif(p1)
    pif2 = _build_polyglot_pif(p2)

    def _norm(objs, root: Path) -> str:
        s = json.dumps(objs, sort_keys=True)
        return hashlib.sha256(s.replace(str(root), "<ROOT>").encode("utf-8")).hexdigest()

    expect(_norm(pif1, tmp / "poly1") == _norm(pif2, tmp / "poly2"), "polyglot PIF graph hash is deterministic across clean regenerations")

    # 3. Verify PolyCore synchronized folder wiring into sources vs excluded headers
    targets = {o["contents"]["name"]: o["contents"] for o in pif1 if o["type"] == "target"}
    expect(set(targets) == {"PolyCore", "ShareExt", "SpatialExt", "PolyApp"}, "all 4 polyglot targets present in PIF")
    poly_proj = next(o["contents"] for o in pif1 if o["type"] == "project")
    refs = {}
    def _collect_refs(node):
        if node.get("type") == "file":
            refs[node["guid"]] = node
        for c in node.get("children", []):
            _collect_refs(c)
    _collect_refs(poly_proj["groupTree"])

    poly_phases = {ph["type"]: ph for ph in targets["PolyCore"]["buildPhases"]}
    src_files = {os.path.basename(refs[bf["fileReference"]]["path"]): refs[bf["fileReference"]]["fileType"] for bf in poly_phases["com.apple.buildphase.sources"]["buildFiles"]}
    expected_srcs = {
        "Bridge.swift": "sourcecode.swift",
        "ObjCShim.m": "sourcecode.c.objc",
        "ObjCppShim.mm": "sourcecode.cpp.objcpp",
        "KernelC.c": "sourcecode.c.c",
        "KernelCpp.cpp": "sourcecode.cpp.cpp",
        "KernelCxx.cxx": "sourcecode.cpp.cpp",
        "Shader.metal": "sourcecode.metal",
        "Model.mlmodel": "file.mlmodel",
        "Program.mlpackage": "folder.mlpackage",
    }
    expect(src_files == expected_srcs, f"PolyCore sources phase wires Swift+ObjC+ObjC+++C+C+++Metal+CoreML accurately: {sorted(src_files)}")
    res_phase = poly_phases.get("com.apple.buildphase.resources")
    expect(res_phase is None, "PolyCore excludes .h/.hpp/.md and treats Program.mlpackage as a leaf dir (no stray resources phase)")

    # 4. Verify dependency graph & PlugIns copy-files phase on host app
    guid_to_name = {o["contents"]["guid"]: o["contents"]["name"] for o in pif1 if o["type"] == "target"}
    app_deps = {guid_to_name[d["guid"]] for d in targets["PolyApp"]["dependencies"]}
    expect(app_deps == {"PolyCore", "ShareExt", "SpatialExt"}, f"PolyApp depends on PolyCore, ShareExt, SpatialExt: {sorted(app_deps)}")
    copy_phases = [ph for ph in targets["PolyApp"]["buildPhases"] if ph["type"] == "com.apple.buildphase.copy-files"]
    expect(len(copy_phases) == 1 and copy_phases[0]["destinationSubfolder"] == "$(PLUGINS_FOLDER_PATH)", "PolyApp Embed App Extensions targets $(PLUGINS_FOLDER_PATH)")
    expect(all(bf["codeSignOnCopy"] == "true" and bf["removeHeadersOnCopy"] == "true" for bf in copy_phases[0]["buildFiles"]), "embedded extension build files preserve CodeSignOnCopy and RemoveHeadersOnCopy")

    # 5. Verify ad-hoc watchOS device refusal covers both app-extension and extensionkit-extension
    for ptype in ("com.apple.product-type.app-extension", "com.apple.product-type.extensionkit-extension"):
        fake_objs = [
            {"type": "project", "contents": {"buildConfigurations": [{"name": "Debug", "buildSettings": {}}], "targets": ["S"]}},
            {"type": "target", "signature": "S", "contents": {"guid": "T1", "name": "WatchExt", "productTypeIdentifier": ptype, "buildConfigurations": [{"name": "Debug", "buildSettings": {}}]}},
        ]
        try:
            to_pif.adhoc_device_refusal(fake_objs, {"T1"}, "watchos", "-", {})
            expect(False, f"adhoc_device_refusal rejects watchos ad-hoc {ptype}")
        except SystemExit as exc:
            expect("watchOS device build" in str(exc), f"adhoc_device_refusal rejects watchos ad-hoc {ptype}")

    # 6. Verify Metal stand-in target detection across all Apple platforms
    for argv, want_plat in (
        (["-target", "arm64-apple-ios27.0"], "iphoneos27"),
        (["-target", "arm64-apple-ios27.0-simulator"], "iphonesimulator27"),
        (["-target", "arm64-apple-tvos27.0"], "appletvos27"),
        (["-target", "arm64-apple-tvos27.0-simulator"], "appletvsimulator27"),
        (["-target", "arm64-apple-xros27.0"], "xros27"),
        (["-target", "arm64-apple-xros27.0-simulator"], "xrsimulator27"),
        (["-target", "arm64-apple-macosx27.0"], "macosx27"),
        (["-target", "arm64-apple-ios27.0-macabi"], "maccatalyst27d27"),
    ):
        plat, _ = metal_standin._target_from_argv(argv)
        expect(plat == want_plat, f"metal stand-in maps {argv[1]} -> {want_plat}")

    # 7. Verify CoreML availability metadata covers all Apple platforms and refuses invalid input
    avail = coreml.availability("17.0", "14.0", "17.0", "10.0")
    expect(set(avail) == {"iOS", "macOS", "tvOS", "watchOS", "visionOS", "macCatalyst"}, "coreml availability table covers all 6 Apple platforms")
    try:
        coreml.one([], 1)
        expect(False, "coreml.one raises Unsupported on missing field")
    except coreml.Unsupported:
        expect(True, "coreml.one raises Unsupported on missing field")


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="inix-ext-polyglot-", dir=os.environ.get("INIX_TEST_TMPDIR") or None))
    try:
        test_cross_platform_extensions_and_helpers(tmp)
        test_polyglot_build_graph_and_compilers(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if FAILS:
        print(f"FAIL: {len(FAILS)} check(s) failed")
        return 1
    print("ext-polyglot parity self-test passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
