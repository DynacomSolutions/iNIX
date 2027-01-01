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
        "Sources/ParityChecksLogic.h",
        "Sources/PkgCheckLogic.h",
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
    """Compile and execute a C harness against Sources/PkgCheckLogic.h plus check localization."""
    import shutil
    import subprocess

    cc = shutil.which("gcc") or shutil.which("clang")
    assert cc is not None, "gcc or clang is required to run PkgCheckLogic.h unit tests"

    c_source = r"""
#include <assert.h>
#include <stdio.h>
#include "PkgCheckLogic.h"

int main(void) {
    /* 1. Discovery cap and adjacent .pkg filtering */
    assert(PR_MAX_DISCOVERED_PKG_TARGETS == 4);
    assert(PRIsAdjacentPkgCandidate("iNIX-Parity-Runner-1.0.0.pkg") == 1);
    assert(PRIsAdjacentPkgCandidate("parity-fixture.PKG") == 1);
    assert(PRIsAdjacentPkgCandidate("unrelated-installer.pkg") == 0);
    assert(PRIsAdjacentPkgCandidate("iNIX-Parity-Runner.dmg") == 0);

    const char *good_pkgutil =
        "Package \"iNIX-Parity-Runner.pkg\":\n"
        "   Status: signed by a developer certificate issued by Apple for distribution\n"
        "   Certificate Chain:\n"
        "    1. Developer ID Installer: Dynacom (ABCD123456)\n"
        "    2. Developer ID Certification Authority\n";
    const char *other_pkgutil =
        "Package \"iNIX-ABCD123456.pkg\":\n"
        "   Status: signed by a developer certificate issued by Apple for distribution\n"
        "   Certificate Chain:\n"
        "    1. Developer ID Installer: Other Vendor (ZZZZ999999)\n"
        "    2. Developer ID Certification Authority\n";

    /* 2. Full pass: pkgutil=0, matching Team ID on chain line 1, spctl=0, ditto=0, xattr=0, qspctl=0 */
    PRPkgEvalResult r = PRPkgEvaluateResult(0, good_pkgutil, "ABCD123456", 0, 1, 0, 0, 0);
    assert(r.status == PR_PKG_STATUS_PASS);
    assert(r.team_id_ok == 1);
    assert(r.needs_hardware == 0);
    assert(r.run_quarantined_spctl == 1);
    assert(r.quarantine_probe_ok == 1);

    /* 3. pkgutil failure -> Fail */
    r = PRPkgEvaluateResult(1, "invalid signature", "ABCD123456", 0, 1, 0, 0, 0);
    assert(r.status == PR_PKG_STATUS_FAIL);

    /* 4. Team ID bypass attempt (filename has expected Team ID, chain line 1 differs) -> Warn / Needs Hardware */
    assert(PRPkgSignatureMatchesTeamID(other_pkgutil, "ABCD123456") == 0);
    r = PRPkgEvaluateResult(0, other_pkgutil, "ABCD123456", 0, 1, 0, 0, 0);
    assert(r.status == PR_PKG_STATUS_WARN);
    assert(r.team_id_ok == 0);
    assert(r.needs_hardware == 1);

    /* 5. Missing expected Team ID -> Warn / Needs Hardware */
    r = PRPkgEvaluateResult(0, good_pkgutil, "", 0, 1, 0, 0, 0);
    assert(r.status == PR_PKG_STATUS_WARN);
    assert(r.needs_hardware == 1);

    /* 6. spctl failure -> Warn */
    r = PRPkgEvaluateResult(0, good_pkgutil, "ABCD123456", 3, 1, 0, 0, 0);
    assert(r.status == PR_PKG_STATUS_WARN);

    /* 7. Quarantine probe fail-closed on ditto error -> Warn and refuses quarantined spctl */
    r = PRPkgEvaluateResult(0, good_pkgutil, "ABCD123456", 0, 1, 1, 0, 0);
    assert(r.status == PR_PKG_STATUS_WARN);
    assert(r.run_quarantined_spctl == 0);
    assert(r.quarantine_probe_ok == 0);

    /* 8. Quarantine probe fail-closed on xattr error -> Warn and refuses quarantined spctl */
    r = PRPkgEvaluateResult(0, good_pkgutil, "ABCD123456", 0, 1, 0, 1, 0);
    assert(r.status == PR_PKG_STATUS_WARN);
    assert(r.run_quarantined_spctl == 0);
    assert(r.quarantine_probe_ok == 0);

    /* 9. Quarantined spctl failure -> Warn */
    r = PRPkgEvaluateResult(0, good_pkgutil, "ABCD123456", 0, 1, 0, 0, 3);
    assert(r.status == PR_PKG_STATUS_WARN);
    assert(r.run_quarantined_spctl == 1);
    assert(r.quarantine_probe_ok == 0);

    /* 10. Melted-in-iron rule: missing .pkg target -> Warn (never Fail) */
    assert(PRPkgApplyMissingTargetRule(PR_PKG_STATUS_PASS, 0) == PR_PKG_STATUS_WARN);
    assert(PRPkgApplyMissingTargetRule(PR_PKG_STATUS_PASS, 1) == PR_PKG_STATUS_PASS);
    assert(PRPkgApplyMissingTargetRule(PR_PKG_STATUS_FAIL, 0) == PR_PKG_STATUS_FAIL);

    printf("C harness: 10 PkgCheckLogic.h assertions passed\n");
    return 0;
}
"""
    sources_dir = os.path.join(APP_DIR, "Sources")
    with tempfile.TemporaryDirectory() as tmp:
        c_path = os.path.join(tmp, "test_pkg_logic.c")
        bin_path = os.path.join(tmp, "test_pkg_logic")
        with open(c_path, "w", encoding="utf-8") as fh:
            fh.write(c_source)
        subprocess.run([cc, "-std=c99", "-Wall", "-Wextra", "-Werror", "-I", sources_dir, c_path, "-o", bin_path], check=True)
        res = subprocess.run([bin_path], capture_output=True, text=True, check=True)
        assert "10 PkgCheckLogic.h assertions passed" in res.stdout

    en = parse_strings(os.path.join(APP_DIR, "Resources", "en-GB.lproj", "Localizable.strings"))
    th = parse_strings(os.path.join(APP_DIR, "Resources", "th.lproj", "Localizable.strings"))
    assert "pkgutil" in en["check.gatekeeper.summary"], "en-GB gatekeeper summary should mention pkgutil"
    assert "pkgutil" in th["check.gatekeeper.summary"], "th gatekeeper summary should mention pkgutil"
    print("OK: compiled PkgCheckLogic.h unit tests (10 scenarios) and localization checks passed")


def test_parity_checks_logic_c99() -> None:
    """Compile and execute an adversarial C99 harness against Sources/ParityChecksLogic.h."""
    import json
    import shutil
    import subprocess

    cc = shutil.which("gcc") or shutil.which("clang")
    assert cc is not None, "gcc or clang is required to run ParityChecksLogic.h unit tests"

    c_source = r"""
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <string.h>
#include "ParityChecksLogic.h"
#include "PkgCheckLogic.h"

int main(void) {
    const char *good_sha = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";
    const char *good_sha_upper = "0123456789ABCDEF0123456789ABCDEF0123456789ABCDEF0123456789ABCDEF";
    const char *other_sha = "ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff";
    const char *bad_sha_short = "0123456789abcdef";
    const char *bad_sha_char = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdeg";

    /* 0. Explicit PkgCheckLogic -> logic code mapping (prevents enum shift bug) */
    assert(PRPkgStatusToLogicCode(PR_PKG_STATUS_PASS) == PR_LOGIC_CODE_PASS);
    assert(PRPkgStatusToLogicCode(PR_PKG_STATUS_WARN) == PR_LOGIC_CODE_WARN);
    assert(PRPkgStatusToLogicCode(PR_PKG_STATUS_FAIL) == PR_LOGIC_CODE_FAIL);
    assert(PRPkgStatusToLogicCode(999) == PR_LOGIC_CODE_WARN);

    /* 1. Monotonic duration conversion & adversarial negative/NaN/zero-timebase handling */
    assert(fabs(PRLogicDurationMsFromTicks(1000, 2000, 125, 3) - (1000.0 * (125.0 / 3.0) / 1e6)) < 1e-9);
    assert(PRLogicDurationMsFromTicks(2000, 1000, 125, 3) < 0.0);
    assert(PRLogicDurationMsFromTicks(1000, 2000, 0, 1) < 0.0);
    assert(PRLogicDurationMsFromTicks(1000, 2000, 1, 0) < 0.0);
    assert(PRLogicSanitizeDurationMs(-42.5) == 0.0);
    assert(PRLogicSanitizeDurationMs(NAN) == 0.0);
    assert(PRLogicSanitizeDurationMs(INFINITY) == 0.0);
    assert(fabs(PRLogicSanitizeDurationMs(12.345) - 12.345) < 1e-9);

    /* 2. SHA-256 hex validator & case-insensitive comparator */
    assert(PRLogicIsValidSHA256Hex(good_sha) == 1);
    assert(PRLogicIsValidSHA256Hex(bad_sha_short) == 0);
    assert(PRLogicIsValidSHA256Hex(bad_sha_char) == 0);
    assert(PRLogicIsValidSHA256Hex(NULL) == 0);
    assert(PRLogicSHA256EqualsIgnoreCase(good_sha, good_sha_upper) == 1);
    assert(PRLogicSHA256EqualsIgnoreCase(good_sha, other_sha) == 0);

    /* 3. Safe identifier validator & stapler ticket magic scanner */
    assert(PRLogicIsSafeIdentifier("scntool") == 1);
    assert(PRLogicIsSafeIdentifier("needs_hardware") == 1);
    assert(PRLogicIsSafeIdentifier("metal;rm -rf /") == 0);
    assert(PRLogicIsSafeIdentifier("bad\"quote") == 0);
    assert(PRLogicIsSafeIdentifier("") == 0);
    const unsigned char magic_buf[] = {0x00, 0x01, 's', '8', 'c', 'h', 0x02};
    const unsigned char plain_buf[] = {0x00, 0x01, 's', '8', 'c', 'x', 0x02};
    assert(PRLogicBufferContainsStaplerMagic(magic_buf, sizeof(magic_buf)) == 1);
    assert(PRLogicBufferContainsStaplerMagic(plain_buf, sizeof(plain_buf)) == 0);
    assert(PRLogicBufferContainsStaplerMagic(NULL, 0) == 0);

    /* 4. Missing Xcode toolchain detection (Xcode 26+ Metal Toolchain shim) */
    assert(PRLogicIsMissingXcodeToolchainError("metal", 1, "error: error: cannot execute tool 'metal' due to missing Metal Toolchain") == 1);
    assert(PRLogicIsMissingXcodeToolchainError("metal", 72, "xcrun: error: unable to find utility \"metal\"") == 1);
    assert(PRLogicIsMissingXcodeToolchainError("metal", 0, "missing Metal Toolchain") == 0);
    assert(PRLogicIsMissingXcodeToolchainError("metal", 1, "syntax error in shader.metal:4:1") == 0);

    /* 5. Check A: gk_mac_offline target classification */
    assert(PRLogicClassifyOfflineTarget("/Applications/Foo.app/") == PR_OFFLINE_TARGET_APP);
    assert(PRLogicClassifyOfflineTarget("/tmp/Test.DMG") == PR_OFFLINE_TARGET_DMG);
    assert(PRLogicClassifyOfflineTarget("/tmp/Installer.pkg") == PR_OFFLINE_TARGET_PKG);
    assert(PRLogicClassifyOfflineTarget("/tmp/notes.txt") == PR_OFFLINE_TARGET_NONE);
    assert(PRLogicClassifyOfflineTarget(NULL) == PR_OFFLINE_TARGET_NONE);
    assert(strcmp(PRLogicSpctlTypeForOfflineTarget(PR_OFFLINE_TARGET_APP), "execute") == 0);
    assert(strcmp(PRLogicSpctlTypeForOfflineTarget(PR_OFFLINE_TARGET_DMG), "open") == 0);
    assert(strcmp(PRLogicSpctlTypeForOfflineTarget(PR_OFFLINE_TARGET_PKG), "install") == 0);
    assert(PRLogicSpctlTypeForOfflineTarget(PR_OFFLINE_TARGET_NONE) == NULL);

    /* 6. Check A: gk_mac_offline evaluation matrix (including CloudKit exit 68 offline) */
    PRLogicOfflineEvalResult o = PRLogicEvaluateOfflineTicket(0, 0, 0, 0, 0, 0, "", 0, 0);
    assert(o.code == PR_LOGIC_CODE_NEEDS_HARDWARE);
    assert(o.needs_hardware == 1 && o.offline_pass == 0);

    /* Stapler tool missing, no local ticket -> yellow Needs Hardware */
    o = PRLogicEvaluateOfflineTicket(1, 1, 1, 0, 0, -1, "", 0, 1);
    assert(o.code == PR_LOGIC_CODE_NEEDS_HARDWARE);

    /* Stapler exited 68 (CloudKit offline) + local ticket + spctl=0 + probe=1 -> Verified! */
    o = PRLogicEvaluateOfflineTicket(1, 1, 0, 0, 1, 68, "no network route", 0, 1);
    assert(o.code == PR_LOGIC_CODE_PASS);
    assert(o.stapler_offline == 1 && o.has_stapled_ticket == 1 && o.offline_pass == 1);

    /* Stapler exited 65 (explicit rejection) + local ticket + spctl=0 + probe=1 -> NEVER override -> Fail! */
    o = PRLogicEvaluateOfflineTicket(1, 1, 0, 0, 1, 65, "does not have a ticket stapled", 0, 1);
    assert(o.code == PR_LOGIC_CODE_FAIL && o.has_stapled_ticket == 0 && o.offline_pass == 0);

    /* Stapler exited 68 (CloudKit offline) + local ticket + spctl=3 (explicit target) -> Fail (never hidden!) */
    o = PRLogicEvaluateOfflineTicket(1, 1, 0, 0, 1, 68, "no network route", 3, 1);
    assert(o.code == PR_LOGIC_CODE_FAIL && o.needs_hardware == 0);

    /* Stapler exited 68 + local ticket + probe failed (explicit target) -> Fail (never hidden!) */
    o = PRLogicEvaluateOfflineTicket(1, 1, 0, 0, 1, 68, "no network route", 0, 0);
    assert(o.code == PR_LOGIC_CODE_FAIL && o.needs_hardware == 0);

    /* Stapler exited 68 + local ticket + probe failed (self-bundle) -> yellow Needs Hardware */
    o = PRLogicEvaluateOfflineTicket(1, 0, 0, 0, 1, 68, "no network route", 0, 0);
    assert(o.code == PR_LOGIC_CODE_NEEDS_HARDWARE);

    /* Stapler tool missing + local ticket + spctl=0 + probe=1 -> Verified */
    o = PRLogicEvaluateOfflineTicket(1, 1, 1, 0, 1, -1, "", 0, 1);
    assert(o.code == PR_LOGIC_CODE_PASS && o.offline_pass == 1);

    /* Strict header/container validators */
    const unsigned char ct_ok[] = {'s', '8', 'c', 'h', 0x01};
    const unsigned char ct_bad[] = {0x00, 's', '8', 'c', 'h'};
    const unsigned char xar_ok[] = {'x', 'a', 'r', '!', 0x00};
    const unsigned char xar_bad[] = {'x', 'a', 'r', '?', 0x00};
    unsigned char udif_ok[512];
    unsigned char udif_bad[512];
    memset(udif_ok, 0, sizeof(udif_ok));
    memset(udif_bad, 0, sizeof(udif_bad));
    udif_ok[0] = 'k'; udif_ok[1] = 'o'; udif_ok[2] = 'l'; udif_ok[3] = 'y';
    assert(PRLogicIsCodeTicketHeaderValid(ct_ok, sizeof(ct_ok)) == 1);
    assert(PRLogicIsCodeTicketHeaderValid(ct_bad, sizeof(ct_bad)) == 0);
    assert(PRLogicIsXarHeaderValid(xar_ok, sizeof(xar_ok)) == 1);
    assert(PRLogicIsXarHeaderValid(xar_bad, sizeof(xar_bad)) == 0);
    assert(PRLogicIsUdifTrailerValid(udif_ok, sizeof(udif_ok)) == 1);
    assert(PRLogicIsUdifTrailerValid(udif_bad, sizeof(udif_bad)) == 0);
    assert(PRLogicIsUdifTrailerValid(udif_ok, 100) == 0);

    /* Stapler exited 68 + NO local ticket -> yellow Needs Hardware */
    o = PRLogicEvaluateOfflineTicket(1, 1, 0, 0, 0, 68, "no network route", 0, 1);
    assert(o.code == PR_LOGIC_CODE_NEEDS_HARDWARE);

    /* Timeout -> Warn */
    o = PRLogicEvaluateOfflineTicket(1, 1, 0, 1, 0, -1, "", -1, 0);
    assert(o.code == PR_LOGIC_CODE_WARN);

    /* Valid online stapler + spctl + probe -> Verified */
    o = PRLogicEvaluateOfflineTicket(1, 1, 0, 0, 1, 0, "The validate action worked!\n", 0, 1);
    assert(o.code == PR_LOGIC_CODE_PASS);
    assert(o.offline_pass == 1);

    /* Malformed stapler output with exit 0 and no local ticket -> Warn */
    o = PRLogicEvaluateOfflineTicket(1, 1, 0, 0, 0, 0, "garbled unexpected output", 0, 1);
    assert(o.code == PR_LOGIC_CODE_WARN);

    /* Self-bundle ad-hoc without ticket -> yellow Needs Hardware */
    o = PRLogicEvaluateOfflineTicket(1, 0, 0, 0, 0, 65, "does not have a ticket stapled", 3, 0);
    assert(o.code == PR_LOGIC_CODE_NEEDS_HARDWARE);

    /* Explicit target rejected (not offline 68) -> Fail */
    o = PRLogicEvaluateOfflineTicket(1, 1, 0, 0, 0, 65, "does not have a ticket stapled", 3, 0);
    assert(o.code == PR_LOGIC_CODE_FAIL);

    /* 7. Check B: xcode_resource_oracles tool & reference digest evaluation */
    PRLogicXcodeToolEval te = PRLogicEvaluateXcodeTool("momc", 0, 0, 0, -1, "", NULL, good_sha, -5.0);
    assert(te.code == PR_LOGIC_CODE_NEEDS_HARDWARE && te.needs_hardware == 1 && te.duration_ms == 0.0);

    /* Missing Metal Toolchain (Xcode 26+) -> yellow Needs Hardware, NEVER Fail */
    te = PRLogicEvaluateXcodeTool("metal", 1, 0, 0, 1, "cannot execute tool 'metal' due to missing Metal Toolchain", NULL, NULL, 12.0);
    assert(te.code == PR_LOGIC_CODE_NEEDS_HARDWARE && te.needs_hardware == 1);

    /* Timeout -> Warn */
    te = PRLogicEvaluateXcodeTool("ibtool", 1, 0, 1, -1, "", NULL, good_sha, 30000.0);
    assert(te.code == PR_LOGIC_CODE_WARN);

    /* Exit != 0 (real compile error) -> Fail */
    te = PRLogicEvaluateXcodeTool("metal", 1, 0, 0, 1, "syntax error", good_sha, good_sha, 42.0);
    assert(te.code == PR_LOGIC_CODE_FAIL);

    /* Digest mismatch against bundled iNIX reference -> Fail! */
    te = PRLogicEvaluateXcodeTool("momc", 1, 0, 0, 0, "", other_sha, good_sha, 18.0);
    assert(te.code == PR_LOGIC_CODE_FAIL && te.digest_mismatch == 1 && te.ok == 0);

    /* Exact match against bundled iNIX reference -> Verified! */
    te = PRLogicEvaluateXcodeTool("coremlc", 1, 0, 0, 0, "", good_sha_upper, good_sha, 18.25);
    assert(te.code == PR_LOGIC_CODE_PASS && te.digest_matched == 1 && te.ok == 1);

    /* No reference digest yet -> Partial (missing Linux-side reference, PARITY-INVARIANT.md §3) */
    te = PRLogicEvaluateXcodeTool("scntool", 1, 0, 0, 0, "", good_sha, NULL, 15.0);
    assert(te.code == PR_LOGIC_CODE_PARTIAL && te.needs_hardware == 0 && te.ok == 0);

    int all_pass[6] = {PR_LOGIC_CODE_PASS, PR_LOGIC_CODE_PASS, PR_LOGIC_CODE_PASS, PR_LOGIC_CODE_PASS, PR_LOGIC_CODE_PASS, PR_LOGIC_CODE_PASS};
    int some_nh[6] = {PR_LOGIC_CODE_PASS, PR_LOGIC_CODE_PASS, PR_LOGIC_CODE_NEEDS_HARDWARE, PR_LOGIC_CODE_PASS, PR_LOGIC_CODE_PASS, PR_LOGIC_CODE_PASS};
    int some_pa[6] = {PR_LOGIC_CODE_PASS, PR_LOGIC_CODE_NEEDS_HARDWARE, PR_LOGIC_CODE_PARTIAL, PR_LOGIC_CODE_PASS, PR_LOGIC_CODE_PASS, PR_LOGIC_CODE_PASS};
    int some_warn[6] = {PR_LOGIC_CODE_PASS, PR_LOGIC_CODE_NEEDS_HARDWARE, PR_LOGIC_CODE_PARTIAL, PR_LOGIC_CODE_WARN, PR_LOGIC_CODE_PASS, PR_LOGIC_CODE_PASS};
    int some_fail[6] = {PR_LOGIC_CODE_PASS, PR_LOGIC_CODE_NEEDS_HARDWARE, PR_LOGIC_CODE_PARTIAL, PR_LOGIC_CODE_WARN, PR_LOGIC_CODE_FAIL, PR_LOGIC_CODE_PASS};
    size_t np = 0, nnh = 0, npa = 0, nw = 0, nf = 0;
    assert(PRLogicAggregateOracleStatuses(all_pass, 6, &np, &nnh, &npa, &nw, &nf) == PR_LOGIC_CODE_PASS);
    assert(PRLogicAggregateOracleStatuses(some_nh, 6, &np, &nnh, &npa, &nw, &nf) == PR_LOGIC_CODE_NEEDS_HARDWARE);
    assert(PRLogicAggregateOracleStatuses(some_pa, 6, &np, &nnh, &npa, &nw, &nf) == PR_LOGIC_CODE_PARTIAL);
    assert(PRLogicAggregateOracleStatuses(some_warn, 6, &np, &nnh, &npa, &nw, &nf) == PR_LOGIC_CODE_WARN);
    assert(PRLogicAggregateOracleStatuses(some_fail, 6, &np, &nnh, &npa, &nw, &nf) == PR_LOGIC_CODE_FAIL);
    assert(PRLogicAggregateOracleStatuses(NULL, 0, &np, &nnh, &npa, &nw, &nf) == PR_LOGIC_CODE_NEEDS_HARDWARE);

    /* 8. Check B: JSON formatting helper */
    char json_buf[512];
    assert(PRLogicFormatOracleToolJSON(json_buf, sizeof(json_buf), "metal", "pass", 0, 12.5, good_sha) == 1);
    printf("JSON_VALID=%s\n", json_buf);
    assert(PRLogicFormatOracleToolJSON(json_buf, sizeof(json_buf), "scntool", "needs_hardware", -1, -9.0, "bad") == 1);
    printf("JSON_NULLSHA=%s\n", json_buf);
    assert(PRLogicFormatOracleToolJSON(json_buf, sizeof(json_buf), "bad\"tool", "pass", 0, 1.0, good_sha) == 0);
    assert(PRLogicFormatOracleToolJSON(json_buf, 8, "metal", "pass", 0, 1.0, good_sha) == 0);

    /* 9. Check C: perf_baseline evaluation (PARITY-INVARIANT.md §4) */
    assert(PRLogicHostIsAppleSilicon("arm64", "Apple M3 Max") == 1);
    assert(PRLogicHostIsAppleSilicon("x86_64", "Intel Core i9") == 0);
    /* Xcode version matching: exact or .0 only (never 26.1 -> 26 or 27.2 -> 27) */
    assert(PRLogicXcodeVersionMatchesKey("26", "26") == 1);
    assert(PRLogicXcodeVersionMatchesKey("26.0", "26") == 1);
    assert(PRLogicXcodeVersionMatchesKey("26", "26.0") == 1);
    assert(PRLogicXcodeVersionMatchesKey("27.1", "27.1") == 1);
    assert(PRLogicXcodeVersionMatchesKey("26.1", "26") == 0);
    assert(PRLogicXcodeVersionMatchesKey("27.2", "27") == 0);
    assert(PRLogicXcodeVersionMatchesKey("27.2", "27.1") == 0);
    assert(PRLogicXcodeVersionMatchesKey(NULL, "26") == 0);
    /* Without Linux reference ratio or parity workload -> yellow Needs Hardware (never Verified!) */
    assert(PRLogicComputePerfRatio(10.0, 5.0) == 2.0);
    assert(PRLogicComputePerfRatio(5.0, 10.0) == 0.5);
    assert(PRLogicComputePerfRatio(0.0, 5.0) < 0.0);
    assert(PRLogicComputePerfRatio(10.0, 0.0) < 0.0);
    assert(PRLogicComputePerfRatio(-1.0, 5.0) < 0.0);
    assert(PRLogicComputePerfRatio(NAN, 5.0) < 0.0);
    assert(PRLogicEvaluatePerfBaseline(1, 1, 1, 0, 0, 0, 0.0) == PR_LOGIC_CODE_NEEDS_HARDWARE);
    assert(PRLogicEvaluatePerfBaseline(1, 1, 1, 2, 0, 0, 0.0) == PR_LOGIC_CODE_NEEDS_HARDWARE);
    /* Missing one expected tool (momc 4.05x, coremlc missing) -> Needs Hardware, never Verified! */
    assert(PRLogicEvaluatePerfBaseline(1, 1, 1, 2, 1, 0, 4.05) == PR_LOGIC_CODE_NEEDS_HARDWARE);
    /* More compared than expected (invariant mismatch) -> Needs Hardware, never Verified! */
    assert(PRLogicEvaluatePerfBaseline(1, 1, 1, 2, 3, 0, 1.5) == PR_LOGIC_CODE_NEEDS_HARDWARE);
    /* One tool below 1:1 (coremlc 0.89x + momc 4.05x, aggregate would be 2.91x) -> Warn, never Verified! */
    assert(PRLogicEvaluatePerfBaseline(1, 1, 1, 2, 2, 1, 0.89) == PR_LOGIC_CODE_WARN);
    /* All expected tools compared and >= 1.0x -> Verified */
    assert(PRLogicEvaluatePerfBaseline(1, 1, 1, 2, 2, 0, 1.0) == PR_LOGIC_CODE_PASS);
    assert(PRLogicEvaluatePerfBaseline(1, 1, 1, 2, 2, 0, 1.45) == PR_LOGIC_CODE_PASS);
    /* Defensive guards: min_ratio < 1.0 or NaN -> Warn even if below count is 0 */
    assert(PRLogicEvaluatePerfBaseline(1, 1, 1, 2, 2, 0, 0.999) == PR_LOGIC_CODE_WARN);
    assert(PRLogicEvaluatePerfBaseline(1, 1, 1, 2, 2, 0, NAN) == PR_LOGIC_CODE_WARN);
    /* Non-Apple Silicon -> Needs Hardware; missing brand/OS -> Warn */
    assert(PRLogicEvaluatePerfBaseline(0, 1, 1, 2, 2, 0, 2.0) == PR_LOGIC_CODE_NEEDS_HARDWARE);
    assert(PRLogicEvaluatePerfBaseline(1, 0, 1, 2, 2, 0, 2.0) == PR_LOGIC_CODE_WARN);
    assert(PRLogicEvaluatePerfBaseline(1, 1, 0, 2, 2, 0, 2.0) == PR_LOGIC_CODE_WARN);
    /* Non-Apple Silicon -> Needs Hardware (even if a ratio is passed, per ParityChecksLogic.h contract) */
    assert(PRLogicEvaluatePerfBaseline(0, 1, 1, 2, 2, 1, 0.5) == PR_LOGIC_CODE_NEEDS_HARDWARE);

    /* 10. Status key mapping */
    assert(strcmp(PRLogicCodeToStatusKey(PR_LOGIC_CODE_PASS), "pass") == 0);
    assert(strcmp(PRLogicCodeToStatusKey(PR_LOGIC_CODE_NEEDS_HARDWARE), "needs_hardware") == 0);
    assert(strcmp(PRLogicCodeToStatusKey(PR_LOGIC_CODE_PARTIAL), "partial") == 0);
    assert(strcmp(PRLogicCodeToStatusKey(PR_LOGIC_CODE_WARN), "warn") == 0);
    assert(strcmp(PRLogicCodeToStatusKey(PR_LOGIC_CODE_FAIL), "fail") == 0);

    /* 11. Xcode DEVELOPER_DIR bundle name filter, descending sort, and priority selection */
    assert(PRLogicIsXcodeAppBundleName("Xcode.app") == 1);
    assert(PRLogicIsXcodeAppBundleName("Xcode-26.5.app") == 1);
    assert(PRLogicIsXcodeAppBundleName("Xcode-beta.app") == 1);
    assert(PRLogicIsXcodeAppBundleName("Safari.app") == 0);
    assert(PRLogicIsXcodeAppBundleName("Xcode") == 0);
    assert(PRLogicIsXcodeAppBundleName("xcode.app") == 0);
    assert(PRLogicIsXcodeAppBundleName("") == 0);
    assert(PRLogicIsXcodeAppBundleName(NULL) == 0);

    assert(PRLogicCompareXcodeAppNamesDesc("Xcode.app", "Xcode-26.5.app") < 0);
    assert(PRLogicCompareXcodeAppNamesDesc("Xcode-26.5.app", "Xcode.app") > 0);
    assert(PRLogicCompareXcodeAppNamesDesc("Xcode-26.5.app", "Xcode-16.4.app") < 0);
    assert(PRLogicCompareXcodeAppNamesDesc("Xcode-16.10.app", "Xcode-16.2.app") < 0);
    assert(PRLogicCompareXcodeAppNamesDesc("Xcode-26.5.1.app", "Xcode-26.5.app") < 0);
    assert(PRLogicCompareXcodeAppNamesDesc("Xcode-26.5.app", "Xcode-26.5.1.app") > 0);
    assert(PRLogicCompareXcodeAppNamesDesc("Xcode-27.0.app", "Xcode-26.5.1.app") < 0);
    assert(PRLogicCompareXcodeAppNamesDesc("Xcode.app", "Xcode.app") == 0);

    /* DEVELOPER_DIR env classification (direct Developer dir vs .app bundle root) */
    assert(PRLogicClassifyEnvDeveloperDir("/Applications/Xcode.app/Contents/Developer", 1, 0) == 1);
    assert(PRLogicClassifyEnvDeveloperDir("/Applications/Xcode.app", 0, 1) == 2);
    assert(PRLogicClassifyEnvDeveloperDir("/Applications/Xcode.app/", 0, 1) == 2);
    assert(PRLogicClassifyEnvDeveloperDir("/Applications/Xcode.app", 0, 0) == 0);
    assert(PRLogicClassifyEnvDeveloperDir("/Library/Developer/CommandLineTools", 0, 0) == 0);
    assert(PRLogicClassifyEnvDeveloperDir("/some/dir", 0, 1) == 0);
    assert(PRLogicClassifyEnvDeveloperDir("", 1, 1) == 0);
    assert(PRLogicClassifyEnvDeveloperDir(NULL, 1, 1) == 0);

    const char *env_dev = "/custom/Xcode.app/Contents/Developer";
    const char *clt_dev = "/Library/Developer/CommandLineTools";
    const char *xs_xcode = "/Volumes/Dev/Xcode.app/Contents/Developer";
    const char *apps_dev = "/Applications/Xcode.app/Contents/Developer";
    const char *apps_ver = "/Applications/Xcode-26.5.app/Contents/Developer";

    /* env wins over everything when valid */
    assert(strcmp(PRLogicSelectXcodeDeveloperDir(env_dev, 1, xs_xcode, 1, apps_dev, 1), env_dev) == 0);
    /* invalid env falls through to valid xcode-select */
    assert(strcmp(PRLogicSelectXcodeDeveloperDir(clt_dev, 0, xs_xcode, 1, apps_dev, 1), xs_xcode) == 0);
    /* CommandLineTools (xcode_select_valid=0) rejected; falls through to /Applications/Xcode.app */
    assert(strcmp(PRLogicSelectXcodeDeveloperDir(NULL, 0, clt_dev, 0, apps_dev, 1), apps_dev) == 0);
    /* versioned /Applications/Xcode-*.app used when Xcode.app absent */
    assert(strcmp(PRLogicSelectXcodeDeveloperDir(NULL, 0, clt_dev, 0, apps_ver, 1), apps_ver) == 0);
    /* returns NULL when no trusted Xcode installation is found */
    assert(PRLogicSelectXcodeDeveloperDir(clt_dev, 0, clt_dev, 0, NULL, 0) == NULL);

    printf("C harness: ParityChecksLogic.h assertions passed\n");
    return 0;
}
"""
    sources_dir = os.path.join(APP_DIR, "Sources")
    with tempfile.TemporaryDirectory() as tmp:
        c_path = os.path.join(tmp, "test_parity_logic.c")
        bin_path = os.path.join(tmp, "test_parity_logic")
        with open(c_path, "w", encoding="utf-8") as fh:
            fh.write(c_source)
        subprocess.run(
            [cc, "-std=c99", "-Wall", "-Wextra", "-Werror", "-I", sources_dir, c_path, "-o", bin_path],
            check=True,
        )
        res = subprocess.run([bin_path], capture_output=True, text=True, check=True)
        assert "ParityChecksLogic.h assertions passed" in res.stdout
        for line in res.stdout.splitlines():
            if line.startswith("JSON_VALID="):
                parsed = json.loads(line.split("=", 1)[1])
                assert parsed["tool"] == "metal"
                assert parsed["status"] == "pass"
                assert parsed["duration_ms"] == 12.5
                assert len(parsed["sha256"]) == 64
            elif line.startswith("JSON_NULLSHA="):
                parsed = json.loads(line.split("=", 1)[1])
                assert parsed["tool"] == "scntool"
                assert parsed["status"] == "needs_hardware"
                assert parsed["duration_ms"] == 0.0
                assert parsed["sha256"] is None

    # Verify bundled fixtures and regenerate/verify iNIX reference digests (momc 26/27/27.1, coremlc 26).
    import hashlib

    def _dir_sha256(root: str) -> str:
        rels: list[str] = []
        for dirpath, _, filenames in os.walk(root):
            for fn in filenames:
                rels.append(os.path.relpath(os.path.join(dirpath, fn), root).replace(os.sep, "/"))
        rels.sort()
        h = hashlib.sha256()
        for rel in rels:
            h.update(rel.encode("utf-8"))
            h.update(b"\x00")
            with open(os.path.join(root, rel), "rb") as fh:
                h.update(fh.read())
        return h.hexdigest()

    repo_root = os.path.dirname(os.path.dirname(APP_DIR))
    fx_dir = os.path.join(APP_DIR, "Resources", "fixtures")
    for rel in ("Tiny.mlmodel", "Shader.metal", "Fixture.xcdatamodeld", "MainMenu.xib", "oracle-digests.json"):
        assert os.path.exists(os.path.join(fx_dir, rel)), f"Missing bundled fixture: {rel}"
    manifest = json.load(open(os.path.join(fx_dir, "oracle-digests.json"), "r", encoding="utf-8"))
    for tool in ("actool", "coremlc", "ibtool", "metal", "momc", "scntool"):
        sha = manifest["oracles"][tool]["expected_sha256"]
        assert isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{64}", sha), f"Bad expected_sha256 for {tool}: {sha!r}"
        assert manifest["oracles"][tool]["linux_parity_status"] == "verified_generator", (
            f"Tool {tool} must have linux_parity_status='verified_generator'"
        )
        assert isinstance(manifest["oracles"][tool]["linux_reference_ms_by_xcode"]["27.3"], (int, float))
        assert manifest["oracles"][tool]["linux_reference_ms_by_xcode"]["27.3"] > 0

    coredata_py = os.path.join(repo_root, "scripts", "appletools", "coredata.py")
    coreml_py = os.path.join(repo_root, "scripts", "appletools", "coreml.py")
    xib2nib_py = os.path.join(repo_root, "scripts", "ib", "xib2nib.py")
    with tempfile.TemporaryDirectory() as tmp:
        for xver in ("26", "27", "27.1", "27.3"):
            out_dir = os.path.join(tmp, f"momd-{xver}")
            env = dict(os.environ, INIX_COREDATA_XCODE=xver)
            subprocess.run(
                [sys.executable, "-I", coredata_py, "compile", os.path.join(fx_dir, "Fixture.xcdatamodeld"), out_dir],
                env=env,
                stdout=subprocess.DEVNULL,
                check=True,
            )
            got = _dir_sha256(out_dir)
            exp = manifest["oracles"]["momc"]["expected_sha256_by_xcode"][xver]
            assert got == exp, f"momc digest mismatch for Xcode {xver}: got {got}, expected {exp}"
        cml_out = os.path.join(tmp, "coreml-out")
        env = dict(os.environ, INIX_COREML_XCODE="26")
        subprocess.run(
            [sys.executable, "-I", coreml_py, os.path.join(fx_dir, "Tiny.mlmodel"), cml_out],
            env=env,
            check=True,
        )
        got_cml = _dir_sha256(os.path.join(cml_out, "Tiny.mlmodelc"))
        exp_cml = manifest["oracles"]["coremlc"]["expected_sha256_by_xcode"]["26"]
        assert got_cml == exp_cml, f"coremlc digest mismatch for Xcode 26: got {got_cml}, expected {exp_cml}"
        ib_out = os.path.join(tmp, "MainMenu.nib")
        subprocess.run(
            [sys.executable, "-I", xib2nib_py, os.path.join(fx_dir, "MainMenu.xib"), ib_out],
            stdout=subprocess.DEVNULL,
            check=True,
        )
        with open(ib_out, "rb") as fh:
            got_ib = hashlib.sha256(fh.read()).hexdigest()
        exp_ib = manifest["oracles"]["ibtool"]["expected_sha256"]
        assert got_ib == exp_ib, f"ibtool digest mismatch: got {got_ib}, expected {exp_ib}"

    # Static Obj-C ARC & safety checks across all Sources/*.{h,m}.
    arc_bad_prop_re = re.compile(r"@property\s*\([^)]*\)\s*[^;]*\*\s*(copy|new|alloc|mutableCopy)[A-Z_]\w*\s*;")
    for fname in sorted(os.listdir(sources_dir)):
        if not fname.endswith((".h", ".m")):
            continue
        src = open(os.path.join(sources_dir, fname), "r", encoding="utf-8").read()
        m = arc_bad_prop_re.search(src)
        assert m is None, f"ARC ownership getter naming violation in {fname}: {m.group(0)!r}"
        assert "(PRCheckStatus)PRPkgWorstStatus" not in src, f"Raw PRPkgWorstStatus cast in {fname}"
        assert "(PRCheckStatus)PRPkgApplyMissingTargetRule" not in src, f"Raw PRPkgApplyMissingTargetRule cast in {fname}"
        assert "(PRCheckStatus)ev.status" not in src, f"Raw ev.status cast in {fname}"

    # Verify required v1.1.0 check IDs, localization labels, real coremlc compile, and zero thick left borders.
    en = parse_strings(os.path.join(APP_DIR, "Resources", "en-GB.lproj", "Localizable.strings"))
    assert en["status.pass"] == "Verified"
    assert en["status.needs_hardware"] == "Needs Hardware"
    assert en["status.fail"] == "Failed"
    assert "button.copy_json" in en
    checks_src = open(os.path.join(APP_DIR, "Sources", "Checks.m"), "r", encoding="utf-8").read()
    app_src = open(os.path.join(APP_DIR, "Sources", "AppDelegate.m"), "r", encoding="utf-8").read()
    for cid in ("gk_mac_pkg_trust", "gk_mac_offline", "xcode_resource_oracles", "perf_baseline"):
        assert f'initWithID:@"{cid}"' in checks_src, f"Missing check ID {cid} in Checks.m"
    assert "border-left:" not in checks_src, "Unexpected thick left accent border in Checks.m HTML report"
    assert "mach_absolute_time" in checks_src
    assert "sysctlbyname" in checks_src
    assert "inix.parity-runner.report.v1.1" in checks_src
    assert 'PRLogicFormatOracleToolJSON(' in checks_src, "PRLogicFormatOracleToolJSON should be used in Checks.m"
    assert 'PRPkgStatusToCheckStatus(' in checks_src, "PRPkgStatusToCheckStatus must map PkgCheckLogic statuses"
    assert '@[@"coremlc", @"compile", inRel, outRel]' in checks_src, "coremlc must run real compile on Tiny.mlmodel"
    assert '@"coremlc", @"--version"' not in checks_src, "coremlc must not be stubbed with --version"
    assert '@[@"--find", @"stapler"]' in checks_src, "Must check xcrun --find stapler before running stapler"
    assert "CC_SHA256_Update" in checks_src and "fread(" in checks_src, "Must use streaming 64 KiB SHA-256"
    assert "copyJSONButton" not in app_src, "copyJSONButton violates ARC naming rule"
    assert "jsonCopyButton" in app_src and "cachedHostMetadata" in app_src
    assert "self.exportButton.enabled = (self.hasCompletedRun && !self.isRunning);" in app_src
    assert "hostMetadata:(self.cachedHostMetadata" in app_src
    assert "PRNormalizedPlistData(fullPath)" in checks_src, "R2: must normalise .plist files inside directory hashing"
    assert "3-byte overlap" in checks_src, "Comment should say 3-byte overlap"
    assert "Contents/CodeResources" in checks_src and "Contents/CodeTicket" not in checks_src, (
        "Blocker 3: .app stapled tickets live at Contents/CodeResources, not Contents/CodeTicket"
    )
    assert "PRLogicXcodeVersionMatchesKey(" in checks_src, (
        "Blocker 2: must match exact Xcode version (or .0), never 26.1 -> 26 or 27.2 -> 27"
    )
    assert "if (!modified) return nil;" in checks_src, (
        "Blocker 1: deterministic plists without volatile keys must hash raw bytes identically on Linux and macOS"
    )
    assert "if (ev.needs_hardware && ev.status != PR_PKG_STATUS_FAIL)" in checks_src, (
        "Fix 5: missing/mismatched Team ID must map to Needs Hardware, not Warn"
    )
    assert "probeMs / linuxRefMs" not in checks_src, (
        "Fix 4: probeMs must never be compared against INIX_LINUX_BASELINE_MS"
    )
    assert "linuxRefMs / probeMs" not in checks_src, "B1: inverted ratio must not remain"
    assert "expected_sha256_by_xcode" in checks_src, "B3: must select oracle digest by host Xcode version"
    assert "PRCheckStatusPartial" in checks_src and "PRCheckStatusPartial" in app_src
    # Wave 4D (mo-jtlhfd): scoped Objective-C function-body wiring checks.
    def _extract_brace_block(src: str, marker: str) -> str:
        idx = src.find(marker)
        assert idx != -1, f"Missing marker in Checks.m: {marker!r}"
        open_idx = src.find("{", idx)
        assert open_idx != -1, f"Missing opening brace after {marker!r}"
        depth = 0
        for pos in range(open_idx, len(src)):
            ch = src[pos]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return src[open_idx:pos + 1]
        raise AssertionError(f"Unbalanced braces after {marker!r}")

    assert "PRRunCommandWithTimeoutInDir(" not in checks_src, "Unused PRRunCommandWithTimeoutInDir wrapper must be removed"
    assert "mdfind" not in checks_src, "Unverified Spotlight mdfind fallback must not exist in Checks.m"

    run_env_body = _extract_brace_block(checks_src, "static PRCommandOutput *PRRunCommandWithTimeoutInDirAndEnv(")
    assert "[NSProcessInfo processInfo].environment" in run_env_body
    assert "addEntriesFromDictionary:extraEnv" in run_env_body
    assert "task.environment = merged;" in run_env_body

    resolve_body = _extract_brace_block(checks_src, "static NSString * _Nullable PRResolveXcodeDeveloperDir(void)")
    assert "mdfind" not in resolve_body, "PRResolveXcodeDeveloperDir must not use mdfind"
    assert "dispatch_once" not in resolve_body, "PRResolveXcodeDeveloperDir must not permanently cache nil via dispatch_once"
    assert "@synchronized" in resolve_body, "PRResolveXcodeDeveloperDir must guard cache with @synchronized"
    assert "PRLogicClassifyEnvDeveloperDir(" in resolve_body, "PRResolveXcodeDeveloperDir must handle .app bundle DEVELOPER_DIR"

    xcode_ver_body = _extract_brace_block(checks_src, "static NSString *PRXcodeVersionString(void)")
    assert "PRXcodeDeveloperDirEnv()" in xcode_ver_body
    assert 'PRRunCommandWithTimeoutAndEnv(@"/usr/bin/xcodebuild", @[@"-version"], 10.0, extraEnv)' in xcode_ver_body

    env_hw_body = _extract_brace_block(checks_src, 'if ([checkID isEqualToString:@"env_hardware"])')
    assert "PRResolveXcodeDeveloperDir()" in env_hw_body
    assert "Resolved Xcode DEVELOPER_DIR:" in env_hw_body

    offline_body = _extract_brace_block(checks_src, 'else if ([checkID isEqualToString:@"gk_mac_offline"])')
    assert "PRXcodeDeveloperDirEnv()" in offline_body
    assert 'PRRunCommandWithTimeoutAndEnv(@"/usr/bin/xcrun", @[@"--find", @"stapler"], 10.0, xcodeEnv)' in offline_body
    assert 'PRRunCommandWithTimeoutAndEnv(@"/usr/bin/xcrun", @[@"stapler", @"validate", @"-v", candidate], 30.0, staplerEnv)' in offline_body
    assert "for (NSString *candidate in offlineTargets)" in offline_body, "gk_mac_offline must iterate over all selected targets"

    oracles_body = _extract_brace_block(checks_src, 'else if ([checkID isEqualToString:@"xcode_resource_oracles"])')
    assert "PRXcodeDeveloperDirEnv()" in oracles_body
    assert 'PRRunCommandWithTimeoutAndEnv(@"/usr/bin/xcrun", @[@"--find", tool], 10.0, xcodeEnv)' in oracles_body
    assert 'PRRunCommandWithTimeoutInDirAndEnv(@"/usr/bin/xcrun", args, workDir, PR_XCODE_ORACLE_TIMEOUT_SECONDS, xcodeEnv)' in oracles_body
    assert 'NSString *inRel = @"MainMenu.xib";' in oracles_body, "ibtool must compile bundled MainMenu.xib"
    assert 'outRel = @"MainMenu.nib";' in oracles_body, "ibtool must output MainMenu.nib"
    assert 'stringByAppendingPathComponent:@"MainMenu.xib"' in oracles_body, "ibtool must copy MainMenu.xib from fixturesRoot"

    simctl_body = _extract_brace_block(checks_src, 'else if ([checkID isEqualToString:@"simulator_simctl"])')
    assert "PRXcodeDeveloperDirEnv()" in simctl_body
    assert 'PRRunCommandWithTimeoutAndEnv(@"/usr/bin/xcrun", @[@"simctl", @"list", @"runtimes", @"-j"], kPRCommandTimeoutSeconds, xcodeEnv)' in simctl_body
    assert 'PRRunCommandWithTimeoutAndEnv(@"/usr/bin/xcrun", @[@"simctl", @"list", @"devices", @"available", @"-j"], kPRCommandTimeoutSeconds, xcodeEnv)' in simctl_body
    print("OK: compiled ParityChecksLogic.h C99 unit tests, fixture manifest, ARC/cast static checks passed")


def test_wave4e_multi_target_and_release_targets() -> None:
    import json
    import shutil
    import subprocess
    import tempfile
    # 1. Validate bundled release-targets.json schema and required entries.
    catalog_path = os.path.join(APP_DIR, "Resources", "release-targets.json")
    assert os.path.isfile(catalog_path), "Missing Resources/release-targets.json"
    with open(catalog_path, "r", encoding="utf-8") as fh:
        catalog = json.load(fh)
    assert catalog.get("schema") == "inix.parity-runner.release-targets.v1"
    assert catalog.get("repository") == "DynacomSolutions/iNIX"
    assert catalog.get("feedUrl") == "https://github.com/DynacomSolutions/iNIX/releases.atom"
    api_url = catalog.get("apiUrl", "")
    assert api_url.startswith("https://api.github.com/repos/DynacomSolutions/iNIX/releases")
    targets = catalog.get("targets")
    assert isinstance(targets, list) and len(targets) >= 2
    seen_ids = set()
    for t in targets:
        tid = t.get("id", "")
        assert tid and tid not in seen_ids, f"Duplicate or empty target id: {tid!r}"
        seen_ids.add(tid)
        assert t.get("name")
        assert t.get("tagPrefix")
        assert t.get("assetSuffix")
        assert t.get("kind") in ("pkg", "dmg", "app", "zip")
        assert isinstance(t.get("autoSelect"), bool)
        assert isinstance(t.get("verifySha256Sums"), bool)
    assert "inix-parity-runner-pkg" in seen_ids
    assert "inix-parity-runner-dmg" in seen_ids

    # 2. Validate Xcode 27.3 digests for actool, coremlc, ibtool, metal, and momc.
    manifest_path = os.path.join(APP_DIR, "Resources", "fixtures", "oracle-digests.json")
    with open(manifest_path, "r", encoding="utf-8") as fh:
        manifest = json.load(fh)
    oracles = manifest["oracles"]
    assert oracles["actool"]["expected_sha256_by_xcode"]["27.3"] == (
        "0443cf048e6de3cc56949e92c0267527393a706c2ff70f31f22e2217fc9269bd"
    )
    assert oracles["coremlc"]["expected_sha256_by_xcode"]["27.3"] == (
        "c312e5f6234e449044ffc876e900d0579550929300255e94c06311b05bd38fbe"
    )
    assert oracles["metal"]["expected_sha256_by_xcode"]["27.3"] == (
        "1bb0ba674398e73ab7020c77963b7b61d5dacd1d7db2ea4090224a3ea39066cf"
    )
    assert oracles["momc"]["expected_sha256_by_xcode"]["27.3"] == (
        "2b38aee0695b1d4e5a4cd9aaee843ef4d8131b7db8b7fdaf5dc279a6c8345117"
    )
    assert oracles["momc"]["linux_reference_ms_by_xcode"]["27.3"] == 92.779
    assert oracles["scntool"]["expected_sha256_by_xcode"]["27.3"] == (
        "58397fb73f8391b3c670be6fa80fcce74736f63fed8092eedcc493d1b1791aeb"
    )
    assert oracles["scntool"]["linux_parity_status"] == "verified_generator"
    assert oracles["scntool"]["linux_reference_ms_by_xcode"]["27.3"] == 8.17
    assert oracles["ibtool"]["fixture"] == "MainMenu.xib"
    assert oracles["ibtool"]["expected_sha256"] == (
        "23c82d51590b7a2da66caeae3e41db5c82dfd18c252278d8c0c13beeaa46a38e"
    )
    for xver in ("26", "27", "27.3"):
        assert oracles["ibtool"]["expected_sha256_by_xcode"][xver] == (
            "23c82d51590b7a2da66caeae3e41db5c82dfd18c252278d8c0c13beeaa46a38e"
        )
        assert oracles["ibtool"]["linux_reference_ms_by_xcode"][xver] == 7.209

    # 2a. Validate checked-in M3 Max Xcode 27.3 baseline matches oracle-digests.json on all 6/6 tools.
    baseline_path = os.path.join(APP_DIR, "Resources", "fixtures", "m3max-xcode27.3-baseline.json")
    assert os.path.isfile(baseline_path), "Missing Resources/fixtures/m3max-xcode27.3-baseline.json"
    with open(baseline_path, "r", encoding="utf-8") as fh:
        baseline = json.load(fh)
    assert baseline.get("schema") == "inix.parity-runner.m3max-baseline.v1"
    for tool in ("actool", "coremlc", "ibtool", "metal", "momc", "scntool"):
        b_entry = baseline["oracles"][tool]
        assert b_entry["mac_sha256"] == oracles[tool]["expected_sha256_by_xcode"]["27.3"], (
            f"m3max baseline sha256 mismatch for {tool}"
        )
        assert b_entry["mac_ms"] >= oracles[tool]["linux_reference_ms_by_xcode"]["27.3"], (
            f"m3max baseline mac_ms < linux_reference_ms for {tool}"
        )

    # 2b. Verify Checks.m wires BOTH two-step metal -> Shader.metallib pipeline AND PRCanonicalSCNData.
    with open(os.path.join(APP_DIR, "Sources", "Checks.m"), "r", encoding="utf-8") as fh:
        _checks_txt = fh.read()
    assert "PRCanonicalSCNData" in _checks_txt
    assert 'outRel = @"Shader.metallib";' in _checks_txt
    assert 'secondArgs = @[@"-sdk", @"macosx", @"metallib", airRel, @"-o", outRel];' in _checks_txt

    # 3. Compile and run ReleaseTargetsLogic.h C99 unit tests (positive + negative security cases).
    compiler = shutil.which("clang") or shutil.which("gcc")
    assert compiler, "C compiler (clang or gcc) required to compile ReleaseTargetsLogic.h unit tests"
    header_dir = os.path.join(APP_DIR, "Sources")
    c_src = r"""
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "ReleaseTargetsLogic.h"

int main(void) {
    /* Safe asset filename */
    assert(PRRelIsSafeAssetFilename("iNIX-Parity-Runner-1.2.0-arm64.pkg") == 1);
    assert(PRRelIsSafeAssetFilename("SHA256SUMS") == 1);
    assert(PRRelIsSafeAssetFilename("") == 0);
    assert(PRRelIsSafeAssetFilename(".") == 0);
    assert(PRRelIsSafeAssetFilename("..") == 0);
    assert(PRRelIsSafeAssetFilename("../evil.pkg") == 0);
    assert(PRRelIsSafeAssetFilename("sub/evil.pkg") == 0);
    assert(PRRelIsSafeAssetFilename("sub\\evil.pkg") == 0);
    assert(PRRelIsSafeAssetFilename("-flag.pkg") == 0);
    assert(PRRelIsSafeAssetFilename("bad..name.pkg") == 0);
    assert(PRRelIsSafeAssetFilename("bad\nname.pkg") == 0);
    assert(PRRelIsSafeAssetFilename("evil?x=1.pkg") == 0);
    assert(PRRelIsSafeAssetFilename("evil#frag.pkg") == 0);
    assert(PRRelIsSafeAssetFilename("evil%20name.pkg") == 0);
    assert(PRRelIsSafeAssetFilename("evil name.pkg") == 0);
    assert(PRRelIsSafeAssetFilename("iNIX+Parity_Runner-1.2.0.pkg") == 1);

    /* Safe tag name */
    assert(PRRelIsSafeTagName("inix-parity-runner-v1.2.0-42") == 1);
    assert(PRRelIsSafeTagName("macos27-gatekeeper-test-20270101") == 1);
    assert(PRRelIsSafeTagName("") == 0);
    assert(PRRelIsSafeTagName("..escape") == 0);
    assert(PRRelIsSafeTagName("a/b") == 0);
    assert(PRRelIsSafeTagName("-lead") == 0);
    assert(PRRelIsSafeTagName("tag with space") == 0);

    /* Strict stable parity-runner tag check & prerelease detection */
    assert(PRRelIsStableParityRunnerTag("inix-parity-runner-v1.2.0-25") == 1);
    assert(PRRelIsStableParityRunnerTag("inix-parity-runner-v0.1.0-1") == 1);
    assert(PRRelIsStableParityRunnerTag("inix-parity-runner-v1.2.0-25-pre") == 0);
    assert(PRRelIsStableParityRunnerTag("inix-parity-runner-v1.2.0-25-rc1") == 0);
    assert(PRRelIsStableParityRunnerTag("inix-parity-runner-v1.2.0-25-alpha") == 0);
    assert(PRRelIsStableParityRunnerTag("inix-parity-runner-v1.2.0-25-beta.1") == 0);
    assert(PRRelIsStableParityRunnerTag("inix-parity-runner-v1.2.0") == 0);
    assert(PRRelIsStableParityRunnerTag("inix-parity-runner-v1.2-5") == 0);
    assert(PRRelIsStableParityRunnerTag("inix-parity-runner-v1.2.0-abc") == 0);
    assert(PRRelIsStableParityRunnerTag("macos27-gatekeeper-test-20270101") == 0);

    assert(PRRelIsPrereleaseTag("inix-parity-runner-v1.2.0-25-pre") == 1);
    assert(PRRelIsPrereleaseTag("inix-parity-runner-v1.2.0-25-PRE") == 1);
    assert(PRRelIsPrereleaseTag("macos27-gatekeeper-test-v1-rc1") == 1);
    assert(PRRelIsPrereleaseTag("macos27-gatekeeper-test-v1-RC.2") == 1);
    assert(PRRelIsPrereleaseTag("test-v1-alpha") == 1);
    assert(PRRelIsPrereleaseTag("test-v1-beta2") == 1);
    assert(PRRelIsPrereleaseTag("test-v1-dev") == 1);
    assert(PRRelIsPrereleaseTag("test-v1-nightly") == 1);
    assert(PRRelIsPrereleaseTag("inix-parity-runner-v1.2.0-25") == 0);
    assert(PRRelIsPrereleaseTag("macos27-gatekeeper-test-20270101") == 0);
    assert(PRRelIsPrereleaseTag("tool-device-v1.0.0") == 0);

    /* Kind allow-list */
    assert(PRRelIsAllowedKind("pkg") == 1);
    assert(PRRelIsAllowedKind("dmg") == 1);
    assert(PRRelIsAllowedKind("app") == 1);
    assert(PRRelIsAllowedKind("zip") == 1);
    assert(PRRelIsAllowedKind("sh") == 0);
    assert(PRRelIsAllowedKind("exe") == 0);

    /* Strict HTTPS / GitHub API / Download / Redirect allow-lists */
    assert(PRRelIsAllowedGitHubAPIURL("https://api.github.com/repos/DynacomSolutions/iNIX/releases?per_page=20") == 1);
    assert(PRRelIsAllowedGitHubAPIURL("https://api.github.com:443/repos/DynacomSolutions/iNIX/releases") == 1);
    assert(PRRelIsAllowedGitHubAPIURL("http://api.github.com/repos/DynacomSolutions/iNIX/releases") == 0);
    assert(PRRelIsAllowedGitHubAPIURL("https://api.github.com:8443/repos/DynacomSolutions/iNIX/releases") == 0);
    assert(PRRelIsAllowedGitHubAPIURL("https://user@api.github.com/repos/DynacomSolutions/iNIX/releases") == 0);
    assert(PRRelIsAllowedGitHubAPIURL("https://evil.example/repos/DynacomSolutions/iNIX/releases") == 0);
    assert(PRRelIsAllowedGitHubAPIURL("https://api.github.com/repos/OtherOrg/iNIX/releases") == 0);
    assert(PRRelIsAllowedGitHubAPIURL("https://api.github.com/repos/DynacomSolutions/iNIX/../../other") == 0);

    /* Strict GitHub Atom feed allow-list */
    assert(PRRelIsAllowedGitHubFeedURL("https://github.com/DynacomSolutions/iNIX/releases.atom") == 1);
    assert(PRRelIsAllowedGitHubFeedURL("https://github.com:443/DynacomSolutions/iNIX/releases.atom") == 1);
    assert(PRRelIsAllowedGitHubFeedURL("http://github.com/DynacomSolutions/iNIX/releases.atom") == 0);
    assert(PRRelIsAllowedGitHubFeedURL("https://github.com:8443/DynacomSolutions/iNIX/releases.atom") == 0);
    assert(PRRelIsAllowedGitHubFeedURL("https://user@github.com/DynacomSolutions/iNIX/releases.atom") == 0);
    assert(PRRelIsAllowedGitHubFeedURL("https://github.com/DynacomSolutions/iNIX/releases.atom?foo=1") == 0);
    assert(PRRelIsAllowedGitHubFeedURL("https://github.com/DynacomSolutions/iNIX/releases.atom#frag") == 0);
    assert(PRRelIsAllowedGitHubFeedURL("https://github.com/DynacomSolutions/iNIX/../iNIX/releases.atom") == 0);
    assert(PRRelIsAllowedGitHubFeedURL("https://github.com/DynacomSolutions/iNIX/releases.atom/") == 0);
    assert(PRRelIsAllowedGitHubFeedURL("https://github.com/OtherOrg/iNIX/releases.atom") == 0);
    assert(PRRelIsAllowedGitHubFeedURL("https://evil.example/DynacomSolutions/iNIX/releases.atom") == 0);

    /* Atom release tag extraction (real GitHub Atom XML structure, unsafe rejection, dedup, order) */
    const char *atom_xml =
        "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n"
        "<feed xmlns=\"http://www.w3.org/2005/Atom\">\n"
        "  <entry>\n"
        "    <id>tag:github.com,2008:Repository/987654321/inix-parity-runner-v1.2.0-25</id>\n"
        "    <link rel=\"alternate\" type=\"text/html\" href=\"https://github.com/DynacomSolutions/iNIX/releases/tag/inix-parity-runner-v1.2.0-25\"/>\n"
        "    <content type=\"html\">&lt;a href=\"https://github.com/DynacomSolutions/iNIX/releases/tag/injected-tag\"&gt;notes&lt;/a&gt;</content>\n"
        "  </entry>\n"
        "  <entry>\n"
        "    <id>tag:github.com,2008:Repository/987654321/..evil</id>\n"
        "    <link rel=\"alternate\" href=\"https://github.com/DynacomSolutions/iNIX/releases/tag/a/b\"/>\n"
        "    <link rel=\"alternate\" href=\"https://github.com/DynacomSolutions/iNIX/releases/tag/bad tag\"/>\n"
        "    <link rel=\"alternate\" href=\"https://github.com/DynacomSolutions/iNIX/releases/tag/macos27-gatekeeper-test-20270101\"/>\n"
        "  </entry>\n"
        "  <entry>\n"
        "    <id>tag:github.com,2008:Repository/987654321/inix-parity-runner-v1.2.0-25</id>\n"
        "    <link rel='alternate' href='https://github.com/DynacomSolutions/iNIX/releases/tag/inix-parity-runner-v1.1.3-19'/>\n"
        "  </entry>\n"
        "</feed>\n";
    char extracted_tags[8][129];
    int extracted_count = PRRelExtractAtomReleaseTags(atom_xml, &extracted_tags[0][0], sizeof(extracted_tags[0]), 8);
    assert(extracted_count == 3);
    assert(strcmp(extracted_tags[0], "inix-parity-runner-v1.2.0-25") == 0);
    assert(strcmp(extracted_tags[1], "macos27-gatekeeper-test-20270101") == 0);
    assert(strcmp(extracted_tags[2], "inix-parity-runner-v1.1.3-19") == 0);
    assert(PRRelExtractAtomReleaseTags(NULL, &extracted_tags[0][0], sizeof(extracted_tags[0]), 8) == 0);
    assert(PRRelExtractAtomReleaseTags(atom_xml, &extracted_tags[0][0], sizeof(extracted_tags[0]), 0) == 0);

    assert(PRRelIsAllowedDownloadURL("https://github.com/DynacomSolutions/iNIX/releases/download/inix-parity-runner-v1.0.0/app.pkg") == 1);
    assert(PRRelIsAllowedDownloadURL("https://github.com/DynacomSolutions/Other/releases/download/v1/app.pkg") == 0);
    assert(PRRelIsAllowedDownloadURL("http://github.com/DynacomSolutions/iNIX/releases/download/v1/app.pkg") == 0);
    assert(PRRelIsAllowedDownloadURL("https://objects.githubusercontent.com/some/path") == 0);

    assert(PRRelIsAllowedRedirectURL("https://objects.githubusercontent.com/github-production-release-asset-123/abc") == 1);
    assert(PRRelIsAllowedRedirectURL("https://release-assets.githubusercontent.com/github-production-release-asset/123/abc") == 1);
    assert(PRRelIsAllowedRedirectURL("https://release-assets.githubusercontent.com/wrong/path") == 0);
    assert(PRRelIsAllowedRedirectURL("https://evil.example/github-production-release-asset/123") == 0);
    assert(PRRelIsAllowedRedirectURL("https://objects.githubusercontent.com/") == 0);

    /* Asset matching */
    assert(PRRelAssetMatchesTarget("inix-parity-runner-v1.1.0-5", "inix-parity-runner-v",
                                   "iNIX-Parity-Runner-1.1.0-arm64.pkg", "-arm64.pkg") == 1);
    assert(PRRelAssetMatchesTarget("inix-parity-runner-v1.1.0-5", "inix-parity-runner-v",
                                   "iNIX-Parity-Runner-1.1.0-arm64.dmg", "-arm64.pkg") == 0);
    assert(PRRelAssetMatchesTarget("other-v1.0.0", "inix-parity-runner-v",
                                   "iNIX-Parity-Runner-1.0.0-arm64.pkg", "-arm64.pkg") == 0);
    assert(PRRelAssetMatchesTarget("inix-parity-runner-v1.0.0", "inix-parity-runner-v",
                                   "../evil-arm64.pkg", "-arm64.pkg") == 0);

    /* SHA256SUMS parsing */
    char hex[65];
    const char *sums =
        "0123456789ABCDEF0123456789abcdef0123456789abcdef0123456789abcdef  iNIX-Parity-Runner-1.1.0-arm64.pkg\n"
        "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa *iNIX-Parity-Runner-1.1.0-arm64.dmg\r\n";
    assert(PRRelFindSHA256InChecksumsText(sums, "iNIX-Parity-Runner-1.1.0-arm64.pkg", hex) == 1);
    assert(strcmp(hex, "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef") == 0);
    assert(PRRelFindSHA256InChecksumsText(sums, "iNIX-Parity-Runner-1.1.0-arm64.dmg", hex) == 1);
    assert(strcmp(hex, "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa") == 0);
    assert(PRRelFindSHA256InChecksumsText(sums, "iNIX-Parity-Runner-1.1.0-arm64.zip", hex) == 0);
    assert(PRRelParseSHA256SumsLine("nothex  foo.pkg", "foo.pkg", hex) == 0);
    assert(PRRelParseSHA256SumsLine("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa  foo.pkg.evil", "foo.pkg", hex) == 0);

    /* Suffix-based asset lookup in SHA256SUMS */
    const char *mixed_sums =
        "badhex                                                          bad-arm64.zip\n"
        "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb  ../evil-arm64.zip\n"
        "ABCDEF0123456789ABCDEF0123456789ABCDEF0123456789ABCDEF0123456789  iNIX-Parity-Runner-1.2.0-arm64.zip\n"
        "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc *iNIX-Parity-Runner-1.2.0-arm64.dmg\r\n"
        "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd  iNIX-Parity-Runner-1.2.0-arm64.pkg\n";
    char found_name[256];
    char found_sha[65];
    assert(PRRelFindAssetInSha256Sums(mixed_sums, "-arm64.zip", found_name, sizeof(found_name), found_sha, sizeof(found_sha)) == 1);
    assert(strcmp(found_name, "iNIX-Parity-Runner-1.2.0-arm64.zip") == 0);
    assert(strcmp(found_sha, "abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789") == 0);
    assert(PRRelFindAssetInSha256Sums(mixed_sums, "-arm64.dmg", found_name, sizeof(found_name), found_sha, sizeof(found_sha)) == 1);
    assert(strcmp(found_name, "iNIX-Parity-Runner-1.2.0-arm64.dmg") == 0);
    assert(strcmp(found_sha, "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc") == 0);
    assert(PRRelFindAssetInSha256Sums(mixed_sums, "-arm64.pkg", found_name, sizeof(found_name), found_sha, sizeof(found_sha)) == 1);
    assert(strcmp(found_name, "iNIX-Parity-Runner-1.2.0-arm64.pkg") == 0);
    assert(strcmp(found_sha, "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd") == 0);
    assert(PRRelFindAssetInSha256Sums(mixed_sums, "-missing.pkg", found_name, sizeof(found_name), found_sha, sizeof(found_sha)) == 0);
    assert(PRRelFindAssetInSha256Sums(mixed_sums, "-arm64.zip", found_name, 4, found_sha, sizeof(found_sha)) == 0);

    /* Ordering and deduplication */
    assert(PRRelTargetSortRank("pkg") < PRRelTargetSortRank("dmg"));
    assert(PRRelTargetSortRank("dmg") < PRRelTargetSortRank("app"));
    assert(PRRelTargetSortRank("app") < PRRelTargetSortRank("zip"));
    assert(PRRelShouldDeduplicate("id-a", "/a", "id-a", "/b") == 1);
    assert(PRRelShouldDeduplicate("id-a", "/same", "id-b", "/same") == 1);
    assert(PRRelShouldDeduplicate("id-a", "/a", "id-b", "/b") == 0);

    puts("ReleaseTargetsLogic C99 tests: ALL PASSED");
    return 0;
}
"""
    with tempfile.TemporaryDirectory(prefix="inix-reltargets-c99-") as tmp:
        src_path = os.path.join(tmp, "test_reltargets.c")
        bin_path = os.path.join(tmp, "test_reltargets")
        with open(src_path, "w", encoding="utf-8") as fh:
            fh.write(c_src)
        base_cmd = [compiler, "-std=c99", "-Wall", "-Wextra", "-Werror", f"-I{header_dir}", src_path, "-o", bin_path]
        san_cmd = base_cmd[:-2] + ["-fsanitize=address,undefined", "-fno-omit-frame-pointer"] + base_cmd[-2:]
        san = subprocess.run(san_cmd, capture_output=True, text=True)
        if san.returncode != 0:
            plain = subprocess.run(base_cmd, capture_output=True, text=True)
            assert plain.returncode == 0, f"C99 compile failed: {plain.stderr}"
        run = subprocess.run([bin_path], capture_output=True, text=True)
        assert run.returncode == 0, f"C99 test binary failed: {run.stdout}\n{run.stderr}"

    # 4. Static brace-scoped wiring checks on AppDelegate.m, ReleaseTargets.m, Checks.m, build.sh.
    app_src = open(os.path.join(APP_DIR, "Sources", "AppDelegate.m"), "r", encoding="utf-8").read()
    rel_src = open(os.path.join(APP_DIR, "Sources", "ReleaseTargets.m"), "r", encoding="utf-8").read()
    checks_src = open(os.path.join(APP_DIR, "Sources", "Checks.m"), "r", encoding="utf-8").read()
    build_src = open(os.path.join(APP_DIR, "build.sh"), "r", encoding="utf-8").read()

    def _extract_brace_block(src: str, marker: str) -> str:
        idx = src.find(marker)
        assert idx != -1, f"Missing marker: {marker!r}"
        open_idx = src.find("{", idx)
        assert open_idx != -1, f"Missing opening brace after {marker!r}"
        depth = 0
        for pos in range(open_idx, len(src)):
            ch = src[pos]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return src[open_idx:pos + 1]
        raise AssertionError(f"Unbalanced braces after {marker!r}")

    # B1: strong recursive block retention in ensureSelectedRemoteTargetsDownloaded:
    ensure_body = _extract_brace_block(rel_src, "+ (void)ensureSelectedRemoteTargetsDownloaded:")
    assert "weakStep" not in ensure_body, "B1: weakStep releases recursive block under ARC and hangs Run All"
    assert "void (^done)(NSArray<PRTargetItem *> *, NSError *) = completion;" in ensure_body, (
        "B1: must copy completion to local done BEFORE clearing step = nil"
    )
    assert "step = nil;" in ensure_body, "B1: must break retain cycle with step = nil before calling done"
    assert ensure_body.find(") = completion;") < ensure_body.find("step = nil;"), (
        "B1: completion must be copied to local BEFORE step = nil (use-after-free otherwise)"
    )
    assert ensure_body.find("[failed copy];") != -1 and ensure_body.find("[failed copy];") < ensure_body.find("step = nil;"), (
        "B1: failed must be copied to local f BEFORE step = nil"
    )
    assert ensure_body.find("= firstErr;") != -1 and ensure_body.find("= firstErr;") < ensure_body.find("step = nil;"), (
        "B1: firstErr must be copied to local e BEFORE step = nil"
    )
    assert ensure_body.find("step = nil;") < ensure_body.find("if (done) done(f, e);"), (
        "B1: local done(f, e) must be invoked AFTER step = nil"
    )
    assert "if (step) step();" in ensure_body, "B1: must invoke step() strongly inside async completion"
    # B3: NEVER skip cached items in ensureSelectedRemoteTargetsDownloaded:
    assert "PRTargetStatusCached) {\n            continue;" not in ensure_body, (
        "B3: cached release targets must still be routed through downloadAndVerifyTarget:"
    )

    # N4: lstat BEFORE chmod in PRRelEnsurePrivateDir
    priv_dir_body = _extract_brace_block(rel_src, "static BOOL PRRelEnsurePrivateDir(")
    assert "lstat(" in priv_dir_body and "chmod(" in priv_dir_body
    assert priv_dir_body.rfind("lstat(") < priv_dir_body.find("chmod("), (
        "N4: lstat check must happen before chmod in PRRelEnsurePrivateDir"
    )
    assert "S_ISLNK(" in priv_dir_body and "S_ISDIR(" in priv_dir_body

    # B3 + N5: lstat regular-file check, SHA-256 verification, and main-queue mutation in downloadAndVerifyTarget:
    dl_verify_body = _extract_brace_block(rel_src, "+ (void)downloadAndVerifyTarget:")
    assert "lstat(destPath.fileSystemRepresentation" in dl_verify_body, "B3: must lstat destPath before reading/hashing"
    assert "S_ISREG(" in dl_verify_body and "S_ISLNK(" in dl_verify_body, "B3: must reject symlinks/non-regular cached files"
    assert "[PRUpdateChecker sha256HexForFileAtPath:destPath" in dl_verify_body, "B3: must re-hash cached file"
    assert "[PRUpdateChecker sha256HexForFileAtPath:tmpPath" in dl_verify_body, "Must hash downloaded temp file"
    assert "dispatch_async(dispatch_get_main_queue()" in dl_verify_body, "N5: UI-bound mutations must dispatch to main queue"
    assert "\n        item.localPath = destPath;" not in dl_verify_body, "N5: must not mutate item.localPath off main queue"
    assert "\n            item.expectedSHA256 = expectedSHA;" not in dl_verify_body, "N5: must not mutate item.expectedSHA256 off main queue"

    # N3: early byte caps via expectedContentLength + bounded constants
    assert "kPRMaxAtomFeedBytes" in rel_src
    assert "kPRMaxAPIResponseBytes" in rel_src
    assert "kPRMaxChecksumsBytes" in rel_src
    assert "kPRMaxReleaseAssetBytes" in rel_src
    sync_body = _extract_brace_block(rel_src, "+ (void)syncReleaseTargetsWithCompletion:")
    assert "PRRelIsAllowedGitHubFeedURL(" in sync_body
    assert "PRRelExtractAtomReleaseTags(" in sync_body
    assert "PRRelFindAssetInSha256Sums(" in sync_body
    assert "PRRelIsPrereleaseTag(" in sync_body
    assert "PRRelIsStableParityRunnerTag(" in sync_body
    assert "if (tagCount == 0)" in sync_body
    assert "if (failedTags.count > 0 || matched.count == 0)" in sync_body
    assert "expectedContentLength" in sync_body and "kPRMaxAtomFeedBytes" in sync_body
    assert "sumsCache" in sync_body
    sync_api_body = _extract_brace_block(rel_src, "+ (void)syncReleaseTargetsViaAPIWithSpecs:")
    assert "expectedContentLength" in sync_api_body and "kPRMaxAPIResponseBytes" in sync_api_body
    assert "rate limit" in sync_api_body.lower()
    small_dl_body = _extract_brace_block(rel_src, "+ (nullable NSData *)downloadSmallDataSynchronously:")
    assert "expectedContentLength" in small_dl_body and "maxBytes" in small_dl_body
    file_dl_body = _extract_brace_block(rel_src, "+ (BOOL)downloadFileSynchronously:")
    assert "expectedContentLength" in file_dl_body and "maxBytes" in file_dl_body
    assert "PRRelChmodRegularFileNoSymlink" in file_dl_body

    # Host / redirect allow-list in PRReleaseRedirectDelegate
    redirect_body = _extract_brace_block(rel_src, "- (void)URLSession:(NSURLSession *)session")
    assert "PRRelIsAllowedGitHubFeedURL(" in redirect_body
    assert "PRRelIsAllowedGitHubAPIURL(" in redirect_body
    assert "PRRelIsAllowedRedirectURL(" in redirect_body

    # Wave 4F: Atom-first zero-rate-limit discovery in UpdateChecker.m
    upd_src = open(os.path.join(APP_DIR, "Sources", "UpdateChecker.m"), "r", encoding="utf-8").read()
    assert "releases.atom" in upd_src
    upd_redirect_body = _extract_brace_block(upd_src, "- (void)URLSession:(NSURLSession *)session")
    assert "PRRelIsAllowedGitHubFeedURL(" in upd_redirect_body
    upd_check_body = _extract_brace_block(upd_src, "+ (void)checkForUpdatesWithCurrentVersion:")
    assert "PRRelIsAllowedGitHubFeedURL(" in upd_check_body
    assert "PRRelExtractAtomReleaseTags(" in upd_check_body
    assert "PRRelIsStableParityRunnerTag(" in upd_check_body
    assert "if (tagCount == 0)" in upd_check_body
    assert "if (!sawStableParityTag)" in upd_check_body
    upd_cand_loop = _extract_brace_block(upd_check_body, "for (NSDictionary<NSString *, id> *cand in candidates)")
    assert "if (shaData.length == 0 || !shaText || shaText.length == 0)" in upd_cand_loop
    assert "sawFetchFailure = YES;" in upd_cand_loop
    assert "PRRelFindAssetInSha256Sums(" in upd_cand_loop
    assert 'hasPrefix:@"iNIX-Parity-Runner-"' in upd_cand_loop
    assert "kPRMaxAtomFeedBytes" in upd_check_body
    assert "feedMode = YES;" in upd_check_body
    upd_fetch_body = _extract_brace_block(upd_src, "+ (nullable NSData *)fetchChecksumsSynchronously:")
    assert "kPRMaxUpdateChecksumsBytes" in upd_fetch_body
    upd_api_body = _extract_brace_block(upd_src, "+ (void)checkForUpdatesViaAPIWithCurrentVersion:")
    assert "rate limit" in upd_api_body.lower()

    # Release workflow marks prerelease tags with -pre and enforces strict X.Y.Z version input.
    repo_root = os.path.abspath(os.path.join(APP_DIR, "..", ".."))
    wf_path = os.path.join(repo_root, ".github", "workflows", "inix-parity-runner-release.yml")
    wf_src = open(wf_path, "r", encoding="utf-8").read()
    assert "inputs.prerelease && '-pre' || ''" in wf_src
    assert r're.fullmatch(r"\A[0-9]+\.[0-9]+\.[0-9]+\Z", version)' in wf_src

    # Wave 4G: Run button immediate disable/spinner, queued-run-after-sync, and perf_baseline wiring.
    run_controls_body = _extract_brace_block(app_src, "- (void)updateRunControlsState")
    assert "BOOL busy = (self.isRunning || self.runQueuedAfterSync);" in run_controls_body
    assert "self.runButton.enabled = NO;" in run_controls_body
    assert "self.jsonCopyButton.enabled = NO;" in run_controls_body
    assert "self.exportButton.enabled = NO;" in run_controls_body
    assert "[self.runSpinner startAnimation:nil];" in run_controls_body
    assert "[self.runSpinner stopAnimation:nil];" in run_controls_body
    assert "button.downloading" in run_controls_body

    apply_loc_body = _extract_brace_block(app_src, "- (void)applyLocalization")
    assert "if (self.runQueuedAfterSync)" in apply_loc_body
    assert 'text:@"summary.waiting_sync"' in apply_loc_body

    run_all_body = _extract_brace_block(app_src, "- (void)runAllChecks:")
    assert "if (self.isRunning) return;" in run_all_body
    assert "if (self.isSyncingReleases)" in run_all_body
    assert "self.runQueuedAfterSync = YES;" in run_all_body
    assert "self.isRunning = YES;" in run_all_body
    assert "self.isDownloadingTargets = YES;" in run_all_body
    assert "[self updateRunControlsState];" in run_all_body
    assert run_all_body.find("[self updateRunControlsState];") < run_all_body.find(
        "ensureSelectedRemoteTargetsDownloaded:"
    ), "Wave 4G: runButton must be disabled and spinner started BEFORE downloading targets"

    sync_clicked_body = _extract_brace_block(app_src, "- (void)syncReleasesClicked:")
    assert "if (self.runQueuedAfterSync)" in sync_clicked_body
    assert "self.runQueuedAfterSync = NO;" in sync_clicked_body
    assert "[self runAllChecks:nil];" in sync_clicked_body

    # perf_baseline must read real same-workload oracle timings against oracle-digests.json linux_reference_ms.
    for tool in ("coremlc", "momc", "ibtool"):
        lref = oracles[tool].get("linux_reference_ms")
        assert isinstance(lref, (int, float)) and lref >= 1.0, (
            f"linux_reference_ms for {tool} must be realistic (>= 1.0 ms), got {lref!r}"
        )
        assert isinstance(oracles[tool].get("linux_reference_note"), str) and oracles[tool]["linux_reference_note"].strip(), (
            f"Missing linux_reference_note provenance for {tool}"
        )
    assert "INIX_COREML_XCODE=27" in oracles["coremlc"]["linux_reference_note"]
    assert "reused from INIX_COREML_XCODE=27" in oracles["coremlc"]["linux_reference_note"]
    assert oracles["coremlc"]["linux_reference_ms"] == 33.469
    for xver in ("26", "27", "27.3"):
        assert oracles["coremlc"]["linux_reference_ms_by_xcode"][xver] == 33.469
    assert "INIX_COREDATA_XCODE=26, 27, 27.1, and 27.3" in oracles["momc"]["linux_reference_note"]
    assert "MainMenu.xib" in oracles["ibtool"]["linux_reference_note"]

    # Scope oracleResults wiring assertions inside both main.m (PRRunHeadless) and AppDelegate.m (runChecksWithSelectedTargets:).
    main_src = open(os.path.join(APP_DIR, "Sources", "main.m"), "r", encoding="utf-8").read()
    headless_body = _extract_brace_block(main_src, "static int PRRunHeadless(")
    assert 'windowInfo[@"oracleResults"] = r.metadata[@"oracles"];' in headless_body, (
        "main.m PRRunHeadless must forward xcode_resource_oracles results into windowInfo"
    )

    oracles_check_body = _extract_brace_block(checks_src, 'else if ([checkID isEqualToString:@"xcode_resource_oracles"])')
    assert "warmSamples" in oracles_check_body and "warm median of 3 runs" in oracles_check_body, (
        "N3: xcode_resource_oracles must compute warm median of 3 runs after warm-up for fast tools"
    )
    assert "warmMedianAvailable" in oracles_check_body, (
        "R2-N1: xcode_resource_oracles must record warmMedianAvailable so cold runs never feed perf_baseline"
    )
    assert 'entry[@"linux_reference_ms"]' in oracles_check_body and 'entry[@"linux_reference_ms_by_xcode"]' in oracles_check_body, (
        "F1: isRefTimedTool must be derived from manifest linux_reference_ms / linux_reference_ms_by_xcode so ibtool and future timed tools run warm medians"
    )
    assert 'BOOL isRefTimedTool = ([tool isEqualToString:@"coremlc"] || [tool isEqualToString:@"momc"]);' not in oracles_check_body, (
        "F1: isRefTimedTool must not hardcode only coremlc and momc"
    )

    perf_body = _extract_brace_block(checks_src, 'else if ([checkID isEqualToString:@"perf_baseline"])')
    assert 'windowInfo[@"oracleResults"]' in perf_body
    assert "PRLogicComputePerfRatio(" in perf_body
    assert "linux_reference_ms_by_xcode" in perf_body
    assert "PRLogicEvaluatePerfBaseline(" in perf_body
    assert "expectedTools" in perf_body and "comparedTools" in perf_body and "toolsBelowParity" in perf_body
    assert "warmMedianAvailable" in perf_body and "!warmFlag.boolValue" in perf_body, (
        "R2-N1: perf_baseline must treat tools without warmMedianAvailable as unmeasured"
    )
    assert "unmappedTools" in perf_body and "Excluded tools (no Linux reference timing)" in perf_body, (
        "R2-N2: perf_baseline must record and log unmappedTools excluded from the gate"
    )
    assert "floor(r * 1000.0) / 1000.0" in perf_body, "N4: must truncate ratios < 1.0 down to avoid printing 1.00x on warn"
    assert re.search(r"\bprobe(?:Duration)?Ms\b", perf_body) is None, (
        "perf_baseline must never reference probeMs or probeDurationMs"
    )

    # B4, B5, N6, and Wave 4H launch-time update auto-check in AppDelegate.m
    did_launch_body = _extract_brace_block(app_src, "- (void)applicationDidFinishLaunching:")
    assert "if (self.targetPath.length > 0)" in did_launch_body, "B5: must seed CLI --target into targetItems"
    assert "[self addLocalTargetPaths:@[self.targetPath]];" in did_launch_body, "B5: must call addLocalTargetPaths:@[self.targetPath]"
    assert "[self startUpdateCheck];" in did_launch_body, "Wave 4H: must trigger non-blocking update check on launch"
    start_upd_body = _extract_brace_block(app_src, "- (void)startUpdateCheck")
    assert "self.updateState == PRUpdateStateChecking" in start_upd_body, "F3: startUpdateCheck must guard against re-entry"
    assert "checkForUpdatesWithCurrentVersion:self.currentVersion" in start_upd_body
    assert "PRUpdateStateUpdateAvailable" in start_upd_body
    assert "downloadVerifyAndInstallRelease:" not in start_upd_body, "Launch update check must never auto-install"
    assert "updateButtonClicked:" not in start_upd_body, "F3: startUpdateCheck completion must not call updateButtonClicked:"
    upd_btn_body = _extract_brace_block(app_src, "- (void)updateButtonClicked:")
    assert "[self startUpdateCheck];" in upd_btn_body, "F3: updateButtonClicked: must delegate check/retry to startUpdateCheck"

    run_checks_body = _extract_brace_block(app_src, "- (void)runChecksWithSelectedTargets:")
    assert "self.lastRunTargetPaths = [targets copy];" in run_checks_body, "N6: must snapshot targets used for Run All"
    assert 'runInfo[@"oracleResults"] = updated.metadata[@"oracles"];' in run_checks_body, (
        "AppDelegate runChecksWithSelectedTargets: must forward xcode_resource_oracles results into runInfo"
    )
    assert "self.isRunning = NO;" in run_checks_body, "runChecksWithSelectedTargets: must reset isRunning when finished"
    assert "self.isDownloadingTargets = NO;" in run_checks_body, "runChecksWithSelectedTargets: must reset isDownloadingTargets"
    assert "PRCheckStatusFail" in run_checks_body and "failedRemoteItems" in run_checks_body, (
        "B4: failed remote downloads must be recorded as explicit PRCheckStatusFail results"
    )
    copy_json_body = _extract_brace_block(app_src, "- (void)copyReportJSON:")
    assert "targetPaths:self.lastRunTargetPaths" in copy_json_body, "N6: copyReportJSON must use snapshotted targets"
    export_body = _extract_brace_block(app_src, "- (void)exportReports:")
    assert "targetPaths:self.lastRunTargetPaths" in export_body, "N6: exportReports must use snapshotted targets"

    assert "NSTableView" in app_src and "targetsTable" in app_src
    assert "allowsMultipleSelection = YES;" in app_src
    assert "syncReleasesClicked:" in app_src
    assert "removeSelectedTargets:" in app_src
    assert "selectAllTargets:" in app_src
    assert "ensureSelectedRemoteTargetsDownloaded:" in app_src
    assert "border-left:" not in app_src and "border-left:" not in rel_src
    assert "ReleaseTargets.m" in build_src
    assert "release-targets.json" in build_src
    assert "kSecCodeInfoTeamIdentifier" in checks_src and "INIX_EXPECTED_TEAM_ID" in checks_src
    assert "runCheckWithID:(NSString *)checkID\n                      targetPaths:" in checks_src
    print("OK: Wave 4E release-targets.json, oracle-digests 27.3, ReleaseTargetsLogic.h C99 tests, and brace-scoped Obj-C wiring passed")


def test_wave4j_canonical_scn_checks() -> None:
    checks_src = open(os.path.join(APP_DIR, "Sources", "Checks.m"), "r", encoding="utf-8").read()
    # B2: PRCanonicalSCNData must use NSXMLParser on XML plist data, never re-parse XML with NSPropertyListSerialization.
    fn_start = checks_src.find("static NSData * _Nullable PRCanonicalSCNData(")
    assert fn_start >= 0, "PRCanonicalSCNData missing from Checks.m"
    fn_body = checks_src[fn_start:fn_start + 1500]
    assert "NSXMLParser" in fn_body, "PRCanonicalSCNData must parse XML with NSXMLParser"
    assert "PRSCNXMLPlistParser" in fn_body, "PRCanonicalSCNData must use PRSCNXMLPlistParser delegate"
    assert "delegate.rootObject" in fn_body, "PRCanonicalSCNData must encode parsed rootObject"
    assert fn_body.count("NSPropertyListSerialization propertyListWithData:") == 1, (
        "PRCanonicalSCNData must not re-parse XML plist with NSPropertyListSerialization"
    )
    assert "INIXSCN1" in fn_body, "PRCanonicalSCNData must write INIXSCN1 canonical header"

    # N4 & B2: unknown types return NO (never silently skipped), -0.0 normalized, UTF-8 byte order sort.
    enc_start = checks_src.find("static BOOL PREncodeCanonicalSCNValue(")
    assert enc_start >= 0, "PREncodeCanonicalSCNValue missing from Checks.m"
    enc_body = checks_src[enc_start:fn_start]
    assert "if (dv == 0.0) dv = 0.0;" in enc_body, "N4: must normalize -0.0 to +0.0"
    assert "strcmp(sa, sb)" in enc_body, "N4: must sort dictionary keys by UTF-8 byte order"
    assert "// Never silently drop unknown object types.\n    return NO;" in enc_body, (
        "B2: PREncodeCanonicalSCNValue must return NO on unknown object types"
    )

    # Verify NSXMLParser delegate preserves CF$UID dicts as plain NSDictionary and handles all plist tags.
    parser_start = checks_src.find("@implementation PRSCNXMLPlistParser")
    assert parser_start >= 0, "PRSCNXMLPlistParser implementation missing"
    parser_body = checks_src[parser_start:fn_start]
    for tag in ("dict", "array", "key", "string", "integer", "real", "true", "false", "data", "date"):
        assert f'@"{tag}"' in parser_body, f"PRSCNXMLPlistParser missing <{tag}> handling"

    # Verify PRSHA256HexForPath routes .scn through PRCanonicalSCNData and fails closed if nil.
    sha_start = checks_src.find("static NSString * _Nullable PRSHA256HexForPath(")
    assert sha_start >= 0
    sha_body = checks_src[sha_start:sha_start + 800]
    assert 'isEqualToString:@"scn"' in sha_body and "PRCanonicalSCNData(path)" in sha_body
    assert "if (!canon) return nil;" in sha_body

    # Verify oracle-digests.json scntool entry only contains verified 27.3 key (no fabricated 26/27).
    import json
    manifest_path = os.path.join(APP_DIR, "Resources", "fixtures", "oracle-digests.json")
    manifest = json.loads(open(manifest_path, "r", encoding="utf-8").read())
    scn = manifest["oracles"]["scntool"]
    by_xcode = scn.get("expected_sha256_by_xcode", {})
    assert list(by_xcode.keys()) == ["27.3"], f"scntool expected_sha256_by_xcode must only have 27.3, got {list(by_xcode.keys())}"
    assert re.fullmatch(r"[0-9a-f]{64}", by_xcode["27.3"]), "scntool 27.3 SHA-256 must be 64 lowercase hex chars"
    ms_by_xcode = scn.get("linux_reference_ms_by_xcode", {})
    assert list(ms_by_xcode.keys()) == ["27.3"] and 0.0 < ms_by_xcode["27.3"] < 10.0, (
        f"scntool 27.3 Linux reference timing must be < 10 ms, got {ms_by_xcode}"
    )
    print("OK: Wave 4J PRCanonicalSCNData (NSXMLParser, CF$UID safe, UTF-8 sort, -0.0 norm) and scntool manifest passed")


def main() -> int:
    test_localization()
    test_info_plist()
    test_icns_generator()
    test_sources_present()
    test_self_update_logic()
    test_pkg_gatekeeper_checks()
    test_parity_checks_logic_c99()
    test_wave4e_multi_target_and_release_targets()
    test_wave4j_canonical_scn_checks()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
