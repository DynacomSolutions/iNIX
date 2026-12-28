#!/usr/bin/env python3
"""Read just the physical iOS SDK and link libraries from the iNIX Xcode pin."""
from __future__ import annotations

import argparse
import plistlib
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "sdk"))
import lazy_sdks
import apfs_extract
from xcode_images import PINS, STABLE

SDK = "iPhoneOS.platform/Developer/SDKs"
RUNTIME = "usr/lib/swift/iphoneos"


def check(output: Path) -> None:
    sdk = output / "sdks" / SDK / "iPhoneOS.sdk"
    settings = plistlib.loads((sdk / "SDKSettings.plist").read_bytes())
    if settings["Version"] != STABLE["sdk"]["iPhoneOS"]:
        raise ValueError("iPhoneOS SDK version differs from the stable iNIX pin")
    toolchain = output / "toolchain"
    if not (toolchain / RUNTIME).is_dir() or not list(toolchain.glob("usr/lib/clang/*/lib/darwin/libclang_rt.ios.a")):
        raise ValueError("Missing Swift or Clang device runtime")
    print(f'iPhoneOS {settings["Version"]} ({STABLE["pin"]})')


def extract(output: Path) -> None:
    import pyfsapfs

    lazy_sdks.PIN = pin = PINS[STABLE["pin"]]
    registry = lazy_sdks.Registry()
    disk = lazy_sdks.LazyDisk(registry.blob, registry.manifest())
    container = pyfsapfs.container()
    container.open_file_object(apfs_extract.Slice(disk, *apfs_extract.gpt_container(disk)))
    volume = next(v for v in map(container.get_volume, range(container.number_of_volumes))
                  if v.name == lazy_sdks.VOLUME)
    base = f'/Applications/{pin["app"]}/Contents/Developer'
    tools = f"{base}/Toolchains/XcodeDefault.xctoolchain"
    files = []

    def include(prefix: str, relative: str, destination: str) -> None:
        entry = volume.get_file_entry_by_path(f"{prefix}/{relative}")
        if entry is None:
            raise ValueError(f"Missing SDK input {relative}")
        files.extend(apfs_extract.collect_tree(entry, relative, str(output / destination)))

    include(f"{base}/Platforms", SDK, "sdks")
    include(tools, RUNTIME, "toolchain")
    clang = volume.get_file_entry_by_path(f"{tools}/usr/lib/clang")
    for child in clang.sub_file_entries:
        runtime = f"usr/lib/clang/{child.name}/lib/darwin/libclang_rt.ios.a"
        if volume.get_file_entry_by_path(f"{tools}/{runtime}") is not None:
            include(tools, runtime, "toolchain")
    total = apfs_extract.write_files(files, ordered=True)
    print(f"Extracted {total} device SDK and toolchain files from {pin['manifest']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--check", action="store_true", help="Check an already extracted tree")
    args = parser.parse_args()
    if not args.check:
        extract(args.output)
    check(args.output)
