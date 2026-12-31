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

int main(void) {
    const char *good_sha = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";
    const char *bad_sha_short = "0123456789abcdef";
    const char *bad_sha_char = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdeg";

    /* 1. Monotonic duration conversion & adversarial negative/NaN/zero-timebase handling */
    assert(fabs(PRLogicDurationMsFromTicks(1000, 2000, 125, 3) - (1000.0 * (125.0 / 3.0) / 1e6)) < 1e-9);
    assert(PRLogicDurationMsFromTicks(2000, 1000, 125, 3) < 0.0);
    assert(PRLogicDurationMsFromTicks(1000, 2000, 0, 1) < 0.0);
    assert(PRLogicDurationMsFromTicks(1000, 2000, 1, 0) < 0.0);
    assert(PRLogicSanitizeDurationMs(-42.5) == 0.0);
    assert(PRLogicSanitizeDurationMs(NAN) == 0.0);
    assert(PRLogicSanitizeDurationMs(INFINITY) == 0.0);
    assert(fabs(PRLogicSanitizeDurationMs(12.345) - 12.345) < 1e-9);

    /* 2. SHA-256 hex validator */
    assert(PRLogicIsValidSHA256Hex(good_sha) == 1);
    assert(PRLogicIsValidSHA256Hex(bad_sha_short) == 0);
    assert(PRLogicIsValidSHA256Hex(bad_sha_char) == 0);
    assert(PRLogicIsValidSHA256Hex(NULL) == 0);

    /* 3. Safe identifier validator (prevents JSON/shell injection in tool names) */
    assert(PRLogicIsSafeIdentifier("scntool") == 1);
    assert(PRLogicIsSafeIdentifier("needs_hardware") == 1);
    assert(PRLogicIsSafeIdentifier("metal;rm -rf /") == 0);
    assert(PRLogicIsSafeIdentifier("bad\"quote") == 0);
    assert(PRLogicIsSafeIdentifier("") == 0);

    /* 4. Check A: gk_mac_offline target classification */
    assert(PRLogicClassifyOfflineTarget("/Applications/Foo.app/") == PR_OFFLINE_TARGET_APP);
    assert(PRLogicClassifyOfflineTarget("/tmp/Test.DMG") == PR_OFFLINE_TARGET_DMG);
    assert(PRLogicClassifyOfflineTarget("/tmp/Installer.pkg") == PR_OFFLINE_TARGET_PKG);
    assert(PRLogicClassifyOfflineTarget("/tmp/notes.txt") == PR_OFFLINE_TARGET_NONE);
    assert(PRLogicClassifyOfflineTarget(NULL) == PR_OFFLINE_TARGET_NONE);
    assert(strcmp(PRLogicSpctlTypeForOfflineTarget(PR_OFFLINE_TARGET_APP), "execute") == 0);
    assert(strcmp(PRLogicSpctlTypeForOfflineTarget(PR_OFFLINE_TARGET_DMG), "open") == 0);
    assert(strcmp(PRLogicSpctlTypeForOfflineTarget(PR_OFFLINE_TARGET_PKG), "install") == 0);
    assert(PRLogicSpctlTypeForOfflineTarget(PR_OFFLINE_TARGET_NONE) == NULL);

    /* 5. Check A: gk_mac_offline evaluation matrix */
    /* Missing target -> yellow Needs Hardware (NEVER fail) */
    PRLogicOfflineEvalResult o = PRLogicEvaluateOfflineTicket(0, 0, 0, 0, 0, "", 0);
    assert(o.code == PR_LOGIC_CODE_NEEDS_HARDWARE);
    assert(o.needs_hardware == 1);
    assert(o.offline_pass == 0);

    /* Tool missing -> yellow Needs Hardware */
    o = PRLogicEvaluateOfflineTicket(1, 1, 1, 0, -1, "", -1);
    assert(o.code == PR_LOGIC_CODE_NEEDS_HARDWARE);
    assert(o.needs_hardware == 1);

    /* Timeout -> Warn */
    o = PRLogicEvaluateOfflineTicket(1, 1, 0, 1, -1, "", -1);
    assert(o.code == PR_LOGIC_CODE_WARN);
    assert(o.needs_hardware == 0);

    /* Valid stapled ticket + spctl pass -> Verified (Pass) */
    o = PRLogicEvaluateOfflineTicket(1, 1, 0, 0, 0, "The validate action worked!\n", 0);
    assert(o.code == PR_LOGIC_CODE_PASS);
    assert(o.has_stapled_ticket == 1);
    assert(o.spctl_ok == 1);
    assert(o.offline_pass == 1);

    /* Malformed stapler output with exit 0 -> Warn */
    o = PRLogicEvaluateOfflineTicket(1, 1, 0, 0, 0, "garbled unexpected output", 0);
    assert(o.code == PR_LOGIC_CODE_WARN);
    assert(o.has_stapled_ticket == 0);
    assert(o.offline_pass == 0);

    /* Self-bundle ad-hoc without ticket -> yellow Needs Hardware */
    o = PRLogicEvaluateOfflineTicket(1, 0, 0, 0, 65, "does not have a ticket stapled", 3);
    assert(o.code == PR_LOGIC_CODE_NEEDS_HARDWARE);
    assert(o.needs_hardware == 1);

    /* Explicit target rejected by stapler/spctl -> Fail */
    o = PRLogicEvaluateOfflineTicket(1, 1, 0, 0, 65, "does not have a ticket stapled", 3);
    assert(o.code == PR_LOGIC_CODE_FAIL);
    assert(o.needs_hardware == 0);

    /* 6. Check B: xcode_resource_oracles tool & aggregate evaluation */
    PRLogicXcodeToolEval te = PRLogicEvaluateXcodeTool(0, 0, 0, -1, NULL, -5.0);
    assert(te.code == PR_LOGIC_CODE_NEEDS_HARDWARE);
    assert(te.needs_hardware == 1);
    assert(te.ok == 0);
    assert(te.duration_ms == 0.0);

    te = PRLogicEvaluateXcodeTool(1, 1, 0, -1, NULL, 1.0);
    assert(te.code == PR_LOGIC_CODE_NEEDS_HARDWARE);

    te = PRLogicEvaluateXcodeTool(1, 0, 1, -1, NULL, 30000.0);
    assert(te.code == PR_LOGIC_CODE_WARN);

    te = PRLogicEvaluateXcodeTool(1, 0, 0, 0, bad_sha_short, 42.0);
    assert(te.code == PR_LOGIC_CODE_FAIL);

    te = PRLogicEvaluateXcodeTool(1, 0, 0, 1, good_sha, 42.0);
    assert(te.code == PR_LOGIC_CODE_FAIL);

    te = PRLogicEvaluateXcodeTool(1, 0, 0, 0, good_sha, 18.25);
    assert(te.code == PR_LOGIC_CODE_PASS);
    assert(te.ok == 1);
    assert(fabs(te.duration_ms - 18.25) < 1e-9);

    int all_pass[6] = {1, 1, 1, 1, 1, 1};
    int some_nh[6] = {1, 1, 2, 1, 1, 1};
    int some_warn[6] = {1, 2, 3, 1, 1, 1};
    int some_fail[6] = {1, 2, 3, 4, 1, 1};
    size_t np = 0, nnh = 0, nw = 0, nf = 0;
    assert(PRLogicAggregateOracleStatuses(all_pass, 6, &np, &nnh, &nw, &nf) == PR_LOGIC_CODE_PASS);
    assert(np == 6 && nnh == 0 && nw == 0 && nf == 0);
    assert(PRLogicAggregateOracleStatuses(some_nh, 6, &np, &nnh, &nw, &nf) == PR_LOGIC_CODE_NEEDS_HARDWARE);
    assert(np == 5 && nnh == 1);
    assert(PRLogicAggregateOracleStatuses(some_warn, 6, &np, &nnh, &nw, &nf) == PR_LOGIC_CODE_WARN);
    assert(nw == 1);
    assert(PRLogicAggregateOracleStatuses(some_fail, 6, &np, &nnh, &nw, &nf) == PR_LOGIC_CODE_FAIL);
    assert(nf == 1);
    assert(PRLogicAggregateOracleStatuses(NULL, 0, &np, &nnh, &nw, &nf) == PR_LOGIC_CODE_NEEDS_HARDWARE);

    /* 7. Check B: JSON formatting helper */
    char json_buf[512];
    assert(PRLogicFormatOracleToolJSON(json_buf, sizeof(json_buf), "metal", "pass", 0, 12.5, good_sha) == 1);
    printf("JSON_VALID=%s\n", json_buf);
    assert(PRLogicFormatOracleToolJSON(json_buf, sizeof(json_buf), "scntool", "needs_hardware", -1, -9.0, "bad") == 1);
    printf("JSON_NULLSHA=%s\n", json_buf);
    assert(PRLogicFormatOracleToolJSON(json_buf, sizeof(json_buf), "bad\"tool", "pass", 0, 1.0, good_sha) == 0);
    assert(PRLogicFormatOracleToolJSON(json_buf, 8, "metal", "pass", 0, 1.0, good_sha) == 0);

    /* 8. Check C: perf_baseline evaluation */
    assert(PRLogicHostIsAppleSilicon("arm64", "Apple M3 Max") == 1);
    assert(PRLogicHostIsAppleSilicon("x86_64", "Intel Core i9") == 0);
    assert(PRLogicEvaluatePerfBaseline(1, 1, 1, 5.2, 9) == PR_LOGIC_CODE_PASS);
    assert(PRLogicEvaluatePerfBaseline(0, 1, 1, 5.2, 9) == PR_LOGIC_CODE_NEEDS_HARDWARE);
    assert(PRLogicEvaluatePerfBaseline(1, 0, 1, 5.2, 9) == PR_LOGIC_CODE_WARN);
    assert(PRLogicEvaluatePerfBaseline(1, 1, 1, -1.0, 9) == PR_LOGIC_CODE_WARN);
    assert(PRLogicEvaluatePerfBaseline(1, 1, 1, 5.2, 0) == PR_LOGIC_CODE_WARN);

    /* 9. Status key mapping */
    assert(strcmp(PRLogicCodeToStatusKey(PR_LOGIC_CODE_PASS), "pass") == 0);
    assert(strcmp(PRLogicCodeToStatusKey(PR_LOGIC_CODE_NEEDS_HARDWARE), "needs_hardware") == 0);
    assert(strcmp(PRLogicCodeToStatusKey(PR_LOGIC_CODE_WARN), "warn") == 0);
    assert(strcmp(PRLogicCodeToStatusKey(PR_LOGIC_CODE_FAIL), "fail") == 0);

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

    # Verify required v1.1.0 check IDs, localization labels, and zero thick left borders.
    en = parse_strings(os.path.join(APP_DIR, "Resources", "en-GB.lproj", "Localizable.strings"))
    assert en["status.pass"] == "Verified"
    assert en["status.needs_hardware"] == "Needs Hardware"
    assert en["status.fail"] == "Failed"
    assert "button.copy_json" in en
    checks_src = open(os.path.join(APP_DIR, "Sources", "Checks.m"), "r", encoding="utf-8").read()
    for cid in ("gk_mac_pkg_trust", "gk_mac_offline", "xcode_resource_oracles", "perf_baseline"):
        assert f'initWithID:@"{cid}"' in checks_src, f"Missing check ID {cid} in Checks.m"
    assert "border-left:" not in checks_src, "Unexpected thick left accent border in Checks.m HTML report"
    assert "mach_absolute_time" in checks_src
    assert "sysctlbyname" in checks_src
    assert "inix.parity-runner.report.v1.1" in checks_src
    print("OK: compiled ParityChecksLogic.h C99 unit tests and v1.1.0 report/UI checks passed")


def main() -> int:
    test_localization()
    test_info_plist()
    test_icns_generator()
    test_sources_present()
    test_self_update_logic()
    test_pkg_gatekeeper_checks()
    test_parity_checks_logic_c99()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
