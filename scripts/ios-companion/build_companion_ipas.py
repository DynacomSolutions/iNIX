#!/usr/bin/env python3 -I
"""Cross-compile the companion and the probe for physical iOS devices. No signing."""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import plistlib
import re
import struct
import subprocess
import sys
from zipfile import ZipFile, ZIP_DEFLATED, ZipInfo

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "apps/inix-companion/Sources"
sys.path.insert(0, str(ROOT / "scripts/signing"))
from personal_team.ipa import PRODUCTS, BootstrapError, read_product, unsigned_device_binary

TARGET = "arm64-apple-ios17.0"
APP_ICON_FILES = (
    "AppIcon60x60@2x.png",
    "AppIcon60x60@3x.png",
    "AppIcon76x76@2x~ipad.png",
)


def command(*args):
    subprocess.run(args, check=True)


def xcrun(*args):
    return subprocess.check_output(["xcrun", "--sdk", "iphoneos", *args], text=True).strip()


def compile_ios(work: Path, deps: Path, language: str):
    apple = sys.platform == "darwin"
    sdk = Path(xcrun("--show-sdk-path") if apple else os.environ["INIX_SDK_IPHONEOS"])
    tools = Path(xcrun("--find", "swiftc")).parent if apple else Path(os.environ["INIX_SWIFT_BIN"])
    ssl = deps / "openssl-ios"
    rc = deps / "RCodesignBinary.artifactbundle"
    work.mkdir(parents=True, exist_ok=True)
    native = []
    for source in sorted((SRC / "CCompanion").glob("*.c")):
        obj = work / (source.stem + ".o")
        command(tools / "clang", "-target", TARGET, "-isysroot", sdk, "-Os", "-Wall", "-Wextra",
                "-I", SRC / "CCompanion/include", "-I", rc / "include", "-I", ssl / "include",
                "-I", deps / "openssl-3.5.10/include", "-c", source, "-o", obj)
        native.append(obj)

    common = [tools / "swiftc", "-target", TARGET, "-sdk", sdk, "-swift-version", language,
              "-module-cache-path", work / "cache", "-parse-as-library", "-O", "-whole-module-optimization",
              "-I", work, "-I", SRC / "CCompanion/include"]
    if not apple:
        # Match the iNIX UI probes. Keep the Linux overlays out of the Darwin SDK.
        resources = work / "swift-res/lib/swift"
        resources.mkdir(parents=True, exist_ok=True)
        swift = tools.parent / "lib/swift"
        for item in swift.iterdir():
            if item.name not in {"CoreFoundation", "Block", "dispatch", "os", "_FoundationCShims",
                                  "_foundation_unicode", "module.modulemap"} and not (resources / item.name).is_symlink():
                (resources / item.name).symlink_to(item)
        module = (swift / "shims/module.modulemap").read_text()
        (resources / "module.modulemap").write_text(module.replace('header "', 'header "shims/'))
        common += ["-resource-dir", resources, "-Xcc", "-isystem", "-Xcc", swift / "clang/include",
                   "-load-plugin-executable", os.environ["INIX_MACRO_SERVER"] + "#SwiftUIMacros"]
    for name in ("InixCompanionCore", "InixCompanionLive", *PRODUCTS):
        print(f"Compiling {name} for {TARGET} with Swift {language}", flush=True)
        extra = [] if name in PRODUCTS else ["-emit-module", "-emit-module-path", work / (name + ".swiftmodule")]
        command(*common, "-module-name", name, *extra, "-emit-object", *sorted((SRC / name).glob("*.swift")),
                "-o", work / (name + ".o"))

    for name in PRODUCTS:
        link = [work / (name + ".o"), work / "InixCompanionCore.o"]
        if name == "InixCompanionApp":
            link += [work / "InixCompanionLive.o", *native, rc / "arm64-apple-ios/librcodesign_ffi.a",
                     ssl / "libssl.a", ssl / "libcrypto.a", "-lz", "-lsqlite3", "-framework", "Security",
                     "-framework", "SystemConfiguration"]
        # Disable the arm64 linker's automatic ad hoc signature. iNIX adds the
        # actual identity and profile on the user's machine after download.
        if apple:
            command(tools / "swiftc", "-sdk", sdk, "-target", TARGET, *link, "-Xlinker", "-no_adhoc_codesign",
                    "-Xlinker", "-dead_strip", "-o", work / name)
        else:
            rt = Path(os.environ.get("INIX_XCODE_TOOLCHAIN", "/opt/inix/xcode/toolchain"))
            settings = plistlib.loads((sdk / "SDKSettings.plist").read_bytes())
            runtime = sorted((rt / "usr/lib/clang").glob("*/lib/darwin/libclang_rt.ios.a"))[-1]
            command(os.environ["INIX_LD64_LLD"], "-arch", "arm64", "-platform_version", "ios", "17.0",
                    settings["Version"], "-syslibroot", sdk, "-L" + str(sdk / "usr/lib/swift"),
                    "-L" + str(rt / "usr/lib/swift/iphoneos"), "-dead_strip", "-no_adhoc_codesign",
                    *link, runtime, "-lSystem", "-o", work / name)


def package(work: Path, output: Path, version: str, build: str) -> None:
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+){0,2}", version) or not re.fullmatch("[0-9]+", build):
        raise ValueError("Invalid release version or build number")
    output.mkdir(parents=True, exist_ok=True)
    checksums = []
    for product, bundle in PRODUCTS.items():
        binary = (work / product).read_bytes()
        unsigned_device_binary(binary)
        info = plistlib.loads((SRC / product / "Info.plist").read_bytes())
        info.update(CFBundleIdentifier=bundle, CFBundleExecutable=product, CFBundleName=product,
                    CFBundleShortVersionString=version, CFBundleVersion=build, CFBundlePackageType="APPL",
                    MinimumOSVersion="17.0", CFBundleSupportedPlatforms=["iPhoneOS"], UIDeviceFamily=[1, 2],
                    LSRequiresIPhoneOS=True, UILaunchScreen={}, DTPlatformName="iphoneos")
        target = output / (product + ".ipa")
        with ZipFile(target, "w") as archive:
            entries = [
                (product, binary, 0o100755),
                ("Info.plist", plistlib.dumps(info, fmt=plistlib.FMT_BINARY), 0o100644),
            ]
            icon_dir = SRC / product / "Icons"
            for icon_name in APP_ICON_FILES:
                icon_path = icon_dir / icon_name
                if not icon_path.is_file():
                    raise FileNotFoundError(f"Missing required app icon: {icon_path}")
                entries.append((icon_name, icon_path.read_bytes(), 0o100644))
            for name, data, mode in entries:
                entry = ZipInfo(f"Payload/{product}.app/{name}")
                entry.create_system = 3
                entry.external_attr = mode << 16
                archive.writestr(entry, data, compress_type=ZIP_DEFLATED)
        read_product(target, product)
        checksums.append(f"{hashlib.sha256(target.read_bytes()).hexdigest()}  {target.name}\n")
    (output / "SHA256SUMS").write_text("".join(checksums), encoding="ascii")


def self_test():
    from tempfile import TemporaryDirectory
    from unittest import TestCase

    check = TestCase()
    # A Mach-O header with an LC_BUILD_VERSION command. No SDK or signing tools needed.
    header = struct.pack("<8I", 0xfeedfacf, 0x0100000c, 0, 2, 1, 24, 0, 0)
    device = header + struct.pack("<6I", 0x32, 24, 2, 17 << 16, 17 << 16, 0)
    for invalid in (b"", device[:-1], header + struct.pack("<6I", 0x32, 24, 7, 0, 0, 0),
                    header + struct.pack("<6I", 0x1d, 24, 0, 0, 0, 0), header + bytes(24)):
        with check.assertRaises(BootstrapError):
            unsigned_device_binary(invalid)
    with TemporaryDirectory() as folder:
        work = Path(folder)
        out = work / "release"
        for name in PRODUCTS:
            (work / name).write_bytes(device)
        package(work, out, "1.2.3", "42")
        sums = []
        for name, bundle in PRODUCTS.items():
            asset = out / (name + ".ipa")
            info = read_product(asset, name)["info"]
            check.assertEqual(info["CFBundleIdentifier"], bundle)
            check.assertEqual(info["CFBundleVersion"], "42")
            check.assertEqual(info["CFBundleShortVersionString"], "1.2.3")
            # Only the probe makes its status snapshot available in Files.
            for key in ("UIFileSharingEnabled", "LSSupportsOpeningDocumentsInPlace"):
                check.assertIs(info.get(key, False), name == "InixRefreshProbe")
            with ZipFile(asset) as archive:
                entry = archive.getinfo(f"Payload/{name}.app/{name}")
                check.assertEqual(entry.external_attr >> 16, 0o100755)
                check.assertEqual(archive.read(entry), device)
                for icon_name in APP_ICON_FILES:
                    icon_entry = archive.getinfo(f"Payload/{name}.app/{icon_name}")
                    check.assertEqual(icon_entry.external_attr >> 16, 0o100644)
                    check.assertTrue(archive.read(icon_entry).startswith(b"\x89PNG\r\n\x1a\n"))
            check.assertEqual(
                info.get("CFBundleDisplayName"),
                "iNIX Companion" if name == "InixCompanionApp" else "iNIX Probe",
            )
            check.assertEqual(info.get("CFBundleLocalizations"), ["en-GB", "th"])
            sums.append(f"{hashlib.sha256(asset.read_bytes()).hexdigest()}  {asset.name}")
        check.assertEqual((out / "SHA256SUMS").read_text().splitlines(), sums)
        # Duplicate ZIP entries must be rejected by read_product.
        dup_ipa = work / "InixCompanionApp-dup.ipa"
        info_bytes = plistlib.dumps(read_product(out / "InixCompanionApp.ipa", "InixCompanionApp")["info"],
                                    fmt=plistlib.FMT_BINARY)
        with ZipFile(dup_ipa, "w") as dup_archive:
            dup_archive.writestr("Payload/InixCompanionApp.app/InixCompanionApp", device)
            dup_archive.writestr("Payload/InixCompanionApp.app/Info.plist", info_bytes)
            dup_archive.writestr("Payload/InixCompanionApp.app/Info.plist", info_bytes)
        with check.assertRaises(BootstrapError):
            read_product(dup_ipa, "InixCompanionApp")
        with check.assertRaises(ValueError):
            package(work, out, "../invalid", "42")
    print("Both IPA archives, permissions, checksums and invalid input checks passed")


def main():
    if sys.argv[1:] == ["--self-test"]:
        return self_test()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dependencies", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--version", default="1.0")
    parser.add_argument("--build", default="1")
    parser.add_argument("--language", choices=["5", "6"], default="6")
    args = parser.parse_args()
    compile_ios(args.work.resolve(), args.dependencies.resolve(), args.language)
    package(args.work, args.out, args.version, args.build)


if __name__ == "__main__":
    main()
