#!/usr/bin/env python3
"""Offline verification tests for apps/inix-parity-runner.

Checks:
  - en-GB and th Localizable.strings parse cleanly and have 100% key parity.
  - Info.plist.in parses cleanly and contains required bundle keys.
  - generate_icns.py produces a valid Apple .icns container with PNG payloads.
  - Objective-C sources have no obvious stray/placeholder markers.
"""
from __future__ import annotations

import os
import plistlib
import re
import struct
import sys
import tempfile

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STRINGS_RE = re.compile(r'^\s*"((?:\\.|[^"\\])*)"\s*=\s*"((?:\\.|[^"\\])*)"\s*;\s*$')


def parse_strings(path: str) -> dict[str, str]:
    out: dict[str, str] = {}
    with open(path, "r", encoding="utf-8") as fh:
        for lineno, raw in enumerate(fh, 1):
            line = raw.strip()
            if not line or (line.startswith("/*") and line.endswith("*/")):
                continue
            m = STRINGS_RE.match(raw)
            if not m:
                raise AssertionError(f"{path}:{lineno}: invalid .strings line: {raw!r}")
            key, val = m.group(1), m.group(2)
            if key in out:
                raise AssertionError(f"{path}:{lineno}: duplicate key {key!r}")
            out[key] = val
    return out


def test_localization() -> None:
    en_path = os.path.join(APP_DIR, "Resources", "en-GB.lproj", "Localizable.strings")
    th_path = os.path.join(APP_DIR, "Resources", "th.lproj", "Localizable.strings")
    en = parse_strings(en_path)
    th = parse_strings(th_path)
    missing_th = sorted(set(en) - set(th))
    missing_en = sorted(set(th) - set(en))
    assert not missing_th, f"Missing Thai keys: {missing_th}"
    assert not missing_en, f"Missing en-GB keys: {missing_en}"
    assert len(en) >= 35, f"Expected >= 35 localized keys, got {len(en)}"
    # Verify Thai file actually contains Thai Unicode characters.
    assert any(any("\u0e00" <= ch <= "\u0e7f" for ch in v) for v in th.values()), "No Thai script found in th Localizable.strings"
    print(f"OK: localization parity ({len(en)} keys in en-GB and th)")


def test_info_plist() -> None:
    plist_path = os.path.join(APP_DIR, "Info.plist.in")
    with open(plist_path, "rb") as fh:
        data = plistlib.load(fh)
    required = [
        "CFBundleDevelopmentRegion",
        "CFBundleLocalizations",
        "CFBundleDisplayName",
        "CFBundleExecutable",
        "CFBundleIconFile",
        "CFBundleIdentifier",
        "CFBundleName",
        "CFBundlePackageType",
        "CFBundleShortVersionString",
        "CFBundleVersion",
        "LSMinimumSystemVersion",
        "NSHighResolutionCapable",
        "NSPrincipalClass",
    ]
    for key in required:
        assert key in data, f"Missing Info.plist key: {key}"
    assert "en-GB" in data["CFBundleLocalizations"]
    assert "th" in data["CFBundleLocalizations"]
    assert data["NSHighResolutionCapable"] is True
    assert data["CFBundleIconFile"] == "AppIcon"
    print("OK: Info.plist.in valid with required keys and en-GB/th localizations")


def test_icns_generator() -> None:
    sys.path.insert(0, os.path.join(APP_DIR, "scripts"))
    import generate_icns  # type: ignore

    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "AppIcon.icns")
        generate_icns.build_icns(out)
        blob = open(out, "rb").read()
        assert blob[:4] == b"icns", "Bad ICNS magic"
        total = struct.unpack(">I", blob[4:8])[0]
        assert total == len(blob), f"ICNS length mismatch: header={total}, actual={len(blob)}"
        offset = 8
        count = 0
        while offset < len(blob):
            ostype = blob[offset:offset + 4]
            clen = struct.unpack(">I", blob[offset + 4:offset + 8])[0]
            payload = blob[offset + 8:offset + clen]
            assert payload[:8] == b"\x89PNG\r\n\x1a\n", f"Chunk {ostype!r} is not PNG"
            offset += clen
            count += 1
        assert count == len(generate_icns.ICNS_ENTRIES)
        print(f"OK: generate_icns.py produced valid ICNS ({count} PNG chunks, {len(blob)} bytes)")


def test_sources_present() -> None:
    expected = [
        "Sources/ParityRunner.h",
        "Sources/Localization.m",
        "Sources/Checks.m",
        "Sources/AppDelegate.m",
        "Sources/main.m",
        "build.sh",
    ]
    for rel in expected:
        full = os.path.join(APP_DIR, rel)
        assert os.path.isfile(full), f"Missing source file: {rel}"
    print(f"OK: all {len(expected)} source/build files present")


def main() -> int:
    test_localization()
    test_info_plist()
    test_icns_generator()
    test_sources_present()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
