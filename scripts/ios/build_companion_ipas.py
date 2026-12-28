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
from personal_team.ipa import PRODUCTS, read_product

TARGET = "arm64-apple-ios17.0"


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


def unsigned_device_binary(data: bytes) -> None:
    magic, arch, _, kind, count, size = struct.unpack_from("<6I", data)
    if (magic, arch, kind) != (0xfeedfacf, 0x0100000c, 2) or size + 32 > len(data):
        raise ValueError("Expected a thin arm64 executable")
    offset, ios = 32, False
    for _ in range(count):
        cmd, length = struct.unpack_from("<II", data, offset)
        if length < 8 or offset + length > 32 + size or cmd == 0x1d:
            raise ValueError("Signed or malformed Mach-O")
        if cmd == 0x32 and length >= 24:
            ios = struct.unpack_from("<I", data, offset + 8)[0] == 2
        offset += length
    if offset != 32 + size or not ios:
        raise ValueError("Expected an iOS device build")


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
            for name, data, mode in ((product, binary, 0o100755),
                                     ("Info.plist", plistlib.dumps(info, fmt=plistlib.FMT_BINARY), 0o100644)):
                entry = ZipInfo(f"Payload/{product}.app/{name}")
                entry.create_system = 3
                entry.external_attr = mode << 16
                archive.writestr(entry, data, compress_type=ZIP_DEFLATED)
        read_product(target, product)
        checksums.append(f"{hashlib.sha256(target.read_bytes()).hexdigest()}  {target.name}\n")
    (output / "SHA256SUMS").write_text("".join(checksums), encoding="ascii")


def main():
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
