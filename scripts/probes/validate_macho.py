#!/usr/bin/env python3
"""Validate architecture, LC_BUILD_VERSION platform, and executable entry point."""

from __future__ import annotations

import argparse
import re
import subprocess
from pathlib import Path


PLATFORM_NAMES = {
    "macos": {"MACOS"},
    "ios": {"IOS"},
    "ios-simulator": {"IOSSIMULATOR", "IOS_SIMULATOR"},
    "tvos": {"TVOS"},
    "tvos-simulator": {"TVOSSIMULATOR", "TVOS_SIMULATOR"},
    "watchos": {"WATCHOS"},
    "watchos-simulator": {"WATCHOSSIMULATOR", "WATCHOS_SIMULATOR"},
    "xros": {"XROS"},
    "xros-simulator": {"XROSSIMULATOR", "XRSIMULATOR", "XROS_SIMULATOR"},
}


class ValidationError(ValueError):
    pass


def validate_text(
    readobj_text: str,
    objdump_text: str,
    expected_platform: str,
    expected_arch: str = "arm64",
) -> None:
    """Validate output captured from llvm-readobj and llvm-objdump."""
    if expected_arch == "x86_64" and expected_platform == "macos":   # 10.INIX-919
        raise ValidationError("x86_64 macOS is not supported: iNIX makes arm64 macOS apps only (use arm64)")
    format_match = re.search(r"^Format:\s*(.+)$", readobj_text, re.MULTILINE)
    if expected_arch not in {"arm64", "x86_64"}:
        raise ValidationError(f"unsupported validator architecture: {expected_arch}")
    format_text = format_match.group(1) if format_match else ""
    arch_spellings = {
        "arm64": r"(?:arm64|ARM64)",
        "x86_64": r"(?:x86_64|x86-64|X86_64|X86-64)",
    }
    if not format_match or not re.search(
        rf"Mach-O(?: 64-bit)?\s+{arch_spellings[expected_arch]}\b", format_text
    ):
        raise ValidationError(f"expected a 64-bit {expected_arch} Mach-O file")
    if "64-bit" not in format_text and not re.search(r"\b(?:AddressSize:\s*64bit|Magic:\s*Magic64)\b", readobj_text):
        raise ValidationError(f"expected a 64-bit {expected_arch} Mach-O file")

    if not re.search(r"\bCmd:\s*LC_BUILD_VERSION\b", readobj_text):
        raise ValidationError("LC_BUILD_VERSION command was not found")
    platform_match = re.search(r"^\s*Platform:\s*([A-Za-z0-9_-]+)", readobj_text, re.MULTILINE)
    if not platform_match:
        raise ValidationError("LC_BUILD_VERSION platform was not found")
    actual_platform = platform_match.group(1).replace("-", "_").upper()
    accepted = {name.replace("-", "_").upper() for name in PLATFORM_NAMES[expected_platform]}
    if actual_platform not in accepted:
        raise ValidationError(
            f"expected LC_BUILD_VERSION platform {expected_platform}, found {platform_match.group(1)}"
        )

    if not re.search(r"\bFileType:\s*Executable\b", readobj_text):
        raise ValidationError("Mach-O file type is not Executable")
    if not re.search(r"\bcmd\s+LC_MAIN\b", objdump_text):
        raise ValidationError("LC_MAIN entry point command was not found")
    if not re.search(r"\bentryoff\s+(?:0x[1-9a-fA-F][0-9a-fA-F]*|[1-9][0-9]*)\b", objdump_text):
        raise ValidationError("LC_MAIN entry offset is missing or zero")


def validate_file(
    path: Path,
    expected_platform: str,
    readobj: str,
    objdump: str,
    expected_arch: str = "arm64",
) -> None:
    readobj_result = subprocess.run(
        [readobj, "--file-headers", "--macho-version-min", str(path)],
        check=True,
        capture_output=True,
        text=True,
    )
    objdump_result = subprocess.run(
        [objdump, "--macho", "--private-headers", str(path)],
        check=True,
        capture_output=True,
        text=True,
    )
    validate_text(readobj_result.stdout, objdump_result.stdout, expected_platform, expected_arch)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--platform", choices=sorted(PLATFORM_NAMES), required=True)
    parser.add_argument("--arch", choices=("arm64", "x86_64"), default="arm64")
    parser.add_argument("--readobj", default="llvm-readobj")
    parser.add_argument("--objdump", default="llvm-objdump")
    args = parser.parse_args()
    validate_file(args.binary, args.platform, args.readobj, args.objdump, args.arch)
    print(f"PASS: {args.binary} is {args.arch} Mach-O for {args.platform} with LC_MAIN")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
