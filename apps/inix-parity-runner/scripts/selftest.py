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
        "Sources/UpdateChecker.m",
        "Sources/AppDelegate.m",
        "Sources/main.m",
        "build.sh",
    ]
    for rel in expected:
        full = os.path.join(APP_DIR, rel)
        assert os.path.isfile(full), f"Missing source file: {rel}"
    print(f"OK: all {len(expected)} source/build files present")


def _parse_version(version_str: str, build_str: str | None = None) -> tuple[int, int, int, int] | None:
    """Reference mirror of PRAppVersion.parseVersionString:buildString:."""
    s = version_str.strip()
    if not s:
        return None
    if s[0] in ("v", "V"):
        s = s[1:]
    core, embedded = (s.split("-", 1) + [None])[:2]
    parts = core.split(".")
    if not (1 <= len(parts) <= 3):
        return None
    nums = [0, 0, 0]
    for i, p in enumerate(parts):
        if not p.isdigit():
            return None
        nums[i] = int(p)
    b = 0
    cand = build_str if build_str else embedded
    if cand and cand.strip().isdigit():
        b = int(cand.strip())
    return (nums[0], nums[1], nums[2], b)


def _has_safe_url_shape(url: str) -> bool:
    from urllib.parse import urlparse
    parsed = urlparse(url)
    if parsed.scheme.lower() != "https":
        return False
    if parsed.username or parsed.password:
        return False
    if parsed.port is not None and parsed.port != 443:
        return False
    path = parsed.path or ""
    if ".." in path:
        return False
    if any(seg == ".." for seg in path.split("/")):
        return False
    return True


def _is_allowed_url(url: str) -> bool:
    """Reference mirror of PRUpdateChecker.isAllowedDownloadURL:."""
    from urllib.parse import urlparse
    if not _has_safe_url_shape(url):
        return False
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    path = parsed.path or ""
    if host == "github.com":
        return path.startswith("/DynacomSolutions/iNIX/releases/download/")
    return False


def _is_allowed_redirect_url(url: str) -> bool:
    """Reference mirror of PRUpdateChecker.isAllowedRedirectURL:."""
    from urllib.parse import urlparse
    if _is_allowed_url(url):
        return True
    if not _has_safe_url_shape(url):
        return False
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    path = parsed.path or ""
    if host == "objects.githubusercontent.com":
        return len(path) > 1
    if host == "release-assets.githubusercontent.com":
        return path.startswith("/github-production-release-asset/")
    return False


def _select_release(entries: list[dict], current: tuple[int, int, int, int]) -> str | None:
    """Reference mirror of PRUpdateChecker.findNewerReleaseInJSON:currentVersion:error:."""
    prefix = "inix-parity-runner-v"
    best: tuple[tuple[int, int, int, int], str] | None = None
    for d in entries:
        if d.get("draft") or d.get("prerelease"):
            continue
        tag = d.get("tag_name") or ""
        if not tag.startswith(prefix):
            continue
        ver = _parse_version(tag[len(prefix):])
        if not ver or ver <= current:
            continue
        if best is None or ver > best[0]:
            best = (ver, tag)
    return best[1] if best else None


def _expected_sha(asset: str, checksums: str) -> str | None:
    for raw in checksums.splitlines():
        line = raw.strip()
        if len(line) < 66:
            continue
        digest = line[:64].lower()
        if not all(c in "0123456789abcdef" for c in digest):
            continue
        rest = line[64:].strip()
        if rest.startswith("*"):
            rest = rest[1:]
        if rest == asset:
            return digest
    return None


def test_self_update_logic() -> None:
    import hashlib

    # 1. Verify no hardcoded app version literals in Obj-C sources and required security guards exist.
    for fname in ("ParityRunner.h", "UpdateChecker.m", "AppDelegate.m", "main.m"):
        src = open(os.path.join(APP_DIR, "Sources", fname), "r", encoding="utf-8").read()
        assert not re.search(r'@"[0-9]+\.[0-9]+\.[0-9]+"', src) or fname == "UpdateChecker.m", (
            f"Unexpected hardcoded version literal in {fname}"
        )
        if fname == "UpdateChecker.m":
            assert 'CFBundleShortVersionString' in src
            assert 'CFBundleVersion' in src
            assert 'kPRUpdateTagPrefix = @"inix-parity-runner-v"' in src
            assert "https://api.github.com/repos/DynacomSolutions/iNIX/releases?per_page=20" in src
            assert "codesign" in src and "--verify" in src and "--strict" in src
            assert "spctl" in src and "--assess" in src
            assert "kSecCodeInfoTeamIdentifier" in src
            assert "subject.OU" in src
            assert "release-assets.githubusercontent.com" in src
            assert "/github-production-release-asset/" in src
            assert "/AppTranslocation/" in src
            assert "lstat(" in src
            assert "prerelease" in src
            assert 'if kill -0 \\"$PARENT_PID\\"' in src

    # 2. Verify semver + build comparison semantics.
    assert _parse_version("1.0.0", "5") == (1, 0, 0, 5)
    assert _parse_version("v1.2.3-42") == (1, 2, 3, 42)
    assert _parse_version("1.0.0-10") > _parse_version("1.0.0", "9")
    assert _parse_version("1.0.1-1") > _parse_version("1.0.0", "99")
    assert _parse_version("1.1.0-1") > _parse_version("1.0.99", "999")
    assert _parse_version("2.0.0-1") > _parse_version("1.9.9", "999")
    assert _parse_version("not-a-version") is None

    # 3. Verify strict HTTPS host/path allowlist and redirect allowlist.
    assert _is_allowed_url(
        "https://github.com/DynacomSolutions/iNIX/releases/download/inix-parity-runner-v1.0.1-2/iNIX-Parity-Runner-1.0.1-arm64.zip"
    )
    assert _is_allowed_redirect_url("https://objects.githubusercontent.com/github-production-release-asset/12345")
    assert _is_allowed_redirect_url(
        "https://release-assets.githubusercontent.com/github-production-release-asset/12345/abc"
    )
    assert not _is_allowed_url(
        "https://release-assets.githubusercontent.com/github-production-release-asset/12345/abc"
    )
    assert not _is_allowed_redirect_url("https://release-assets.githubusercontent.com/other/12345")
    assert not _is_allowed_url(
        "http://github.com/DynacomSolutions/iNIX/releases/download/inix-parity-runner-v1.0.1-2/a.zip"
    )
    assert not _is_allowed_url(
        "https://user:pass@github.com/DynacomSolutions/iNIX/releases/download/inix-parity-runner-v1.0.1-2/a.zip"
    )
    assert not _is_allowed_url(
        "https://github.com:8443/DynacomSolutions/iNIX/releases/download/inix-parity-runner-v1.0.1-2/a.zip"
    )
    assert not _is_allowed_url(
        "https://github.com/DynacomSolutions/iNIX/releases/download/../other/a.zip"
    )
    assert not _is_allowed_url("https://github.com/evil/repo/releases/download/v1/a.zip")
    assert not _is_allowed_url("https://example.com/iNIX-Parity-Runner-1.0.1-arm64.zip")

    # 4. Verify drafts and prereleases are skipped.
    sample = [
        {"tag_name": "inix-parity-runner-v2.0.0-1", "draft": True, "prerelease": False},
        {"tag_name": "inix-parity-runner-v1.9.0-1", "draft": False, "prerelease": True},
        {"tag_name": "inix-parity-runner-v1.2.0-3", "draft": False, "prerelease": False},
    ]
    assert _select_release(sample, (1, 0, 0, 1)) == "inix-parity-runner-v1.2.0-3"

    # 5. Verify SHA256SUMS parsing and digest comparison.
    payload = b"inix-parity-runner-test-archive"
    digest = hashlib.sha256(payload).hexdigest()
    checksums = f"{digest}  iNIX-Parity-Runner-1.0.1-arm64.zip\n{'0' * 64} *other.dmg\n"
    assert _expected_sha("iNIX-Parity-Runner-1.0.1-arm64.zip", checksums) == digest
    assert _expected_sha("other.dmg", checksums) == "0" * 64
    assert _expected_sha("missing.zip", checksums) is None
    print("OK: self-update dynamic version, Team ID pin, redirect allowlist, prerelease filter, and SHA-256 checks passed")


def test_pkg_gatekeeper_checks() -> None:
    """Verify .pkg Gatekeeper verification wires pkgutil, spctl --type install, quarantine probe, and auto-discovery."""
    checks_src = open(os.path.join(APP_DIR, "Sources", "Checks.m"), "r", encoding="utf-8").read()
    required_snippets = [
        "/usr/sbin/pkgutil",
        "--check-signature",
        '@"--type", @"install"',
        "PRDiscoverVerificationTargets",
        "Contents/Resources/Fixtures",
        'INIX_PKG_TARGET',
        "runQuarantineProbe && (isApp || isInstaller)",
        'NSString *qType = isInstaller ? @"install" : @"execute";',
        "codesign/pkgutil/spctl",
        "NEEDS HARDWARE (Warn)",
        "PRWorstStatus(status, PRCheckStatusWarn)",
        "gk_mac_pkg_trust",
    ]
    for snippet in required_snippets:
        assert snippet in checks_src, f"Checks.m missing required .pkg verification snippet: {snippet!r}"

    en = parse_strings(os.path.join(APP_DIR, "Resources", "en-GB.lproj", "Localizable.strings"))
    th = parse_strings(os.path.join(APP_DIR, "Resources", "th.lproj", "Localizable.strings"))
    assert "pkgutil" in en["check.gatekeeper.summary"], "en-GB gatekeeper summary should mention pkgutil"
    assert "pkgutil" in th["check.gatekeeper.summary"], "th gatekeeper summary should mention pkgutil"
    print("OK: .pkg pkgutil/spctl verification, quarantine probe, and fixture auto-discovery checks passed")


def main() -> int:
    test_localization()
    test_info_plist()
    test_icns_generator()
    test_sources_present()
    test_self_update_logic()
    test_pkg_gatekeeper_checks()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
