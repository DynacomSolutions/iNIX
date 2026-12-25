#!/usr/bin/env python3
"""Deterministic OSS hygiene guardrail checker (mo-7a7td3).

Modes:
  --staged           Check only staged/added/modified files in the git index.
  --diff REV_RANGE   Check files added/modified in a git diff range (e.g. origin/main...HEAD).
  --tree             Check all tracked files in the git repository.
  --strict           Also check that the root LICENSE file is present and not empty.
  --public-ci        The tree must be ready to publish: also check the files that the cutover replaces or
                     removes (PRIVATE_ONLY), and private runner labels inside .github/.
  --report           Print grouped violation counts by category.

Exit status: 1 on any violation, in every mode. Without --public-ci, --tree names the PRIVATE_ONLY files it
left out. A binary fixture that iNIX made itself is allowed by path and SHA-256 (ALLOWED_BINARIES).

Standard library only.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import os
import re
import struct
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

SELF_EXCLUDES = {
    "scripts/ci/check_oss_hygiene.py",
    "scripts/ci/selftest_oss_hygiene.py",
    # They hold the forbidden names as data, to refuse them in public workflows.
    "scripts/ci/selftest_public_ci.py",
    "scripts/ci/switch-to-public-ci.sh",
}

# Files that only the private repository has: scripts/ci/switch-to-public-ci.sh --apply replaces or removes them.
PRIVATE_ONLY = (".github/workflows/", ".github/actionlint.yaml", ".github/scripts/registry-release-login.sh", ".gitleaks-baseline.json")

# Fixtures with a forbidden extension that hold nothing of Apple's: iNIX built them from its own files.
ALLOWED_BINARIES = {
    "scripts/distribute/fixtures/applink756.dmg": "88096d1bccddb7131787d055bf00548a7f5776d317a493c384556c8e83c50179",
    "scripts/distribute/fixtures/layout796.dmg": "b8416c74df3ba8e10e7a8eaa586207cf944d158e48bcf1dd29674da3a60911cc",
    "scripts/distribute/fixtures/upload/ios/placeholder.ipa": "dc9b948517b2527a7d4186d50de90d1549c751ca3b0aa7608b7b22f42ca3056b",
}

FORBIDDEN_EXTENSIONS = {
    ".dylib",
    ".nib",
    ".car",
    ".metallib",
    ".air",
    ".mom",
    ".omo",
    ".dmg",
    ".ipa",
    ".pkg",
    ".p12",
    ".pfx",
    ".pem",
    ".key",
    ".mobileprovision",
    ".provisionprofile",
    ".cer",
    ".der",
    ".keychain",
    ".keychain-db",
}

MACHO_SINGLE_MAGICS = (
    b"\xfe\xed\xfa\xce",  # 0xfeedface (MH_MAGIC)
    b"\xfe\xed\xfa\xcf",  # 0xfeedfacf (MH_MAGIC_64)
    b"\xce\xfa\xed\xfe",  # 0xcefaedfe (MH_CIGAM)
    b"\xcf\xfa\xed\xfe",  # 0xcffaedfe (MH_CIGAM_64)
)

MACHO_FAT_MAGICS = (
    b"\xca\xfe\xba\xbe",  # 0xcafebabe (FAT_MAGIC)
    b"\xca\xfe\xba\xbf",  # 0xcafebabf (FAT_MAGIC_64)
)

# Content regex rules: (category, description, compiled_regex)
INTERNAL_INFRA_RULES = [
    ("internal-infra", "dynacom.dev hostname", re.compile(r"(?<![A-Za-z0-9.-])(?:[A-Za-z0-9-]+\.)*dynacom\.dev\b", re.IGNORECASE)),
    ("internal-infra", "cluster DNS (*.svc.cluster.local)", re.compile(r"(?<![A-Za-z0-9.-])(?:[A-Za-z0-9-]+\.)+svc\.cluster\.local\b", re.IGNORECASE)),
    ("internal-infra", "cluster service IP (10.43.x.x)", re.compile(r"\b10\.43\.\d{1,3}\.\d{1,3}\b")),
    ("internal-infra", "overlay network address (100.64.0.0/10)", re.compile(r"(?<![\d.])100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.(?!100\.100\b)\d{1,3}\.\d{1,3}\b")),
    ("internal-infra", "internal host name", re.compile(r"\b(?:hq0|hq1|eu2|eu3|eu4|macbook-m3-max)\b", re.IGNORECASE)),
    ("internal-infra", "private host path", re.compile(r"(?:/home/Storage/|/home/thomas/|/Users/dynacom/|/Users/admin/falcondev-runner)")),
]

PRIVATE_ID_RULES = [
    ("private-identifier", "ergondev", re.compile(r"\bergondev\b", re.IGNORECASE)),
    ("private-identifier", "ergon", re.compile(r"\bergon\b", re.IGNORECASE)),
    ("private-identifier", "Rune", re.compile(r"\bRune\b")),
    ("private-identifier", "k3s-ergon-priority", re.compile(r"\bk3s-ergon-priority\b", re.IGNORECASE)),
    ("private-identifier", "Apple team ID", re.compile(r"\b3HAUJ9AR87\b")),
    ("private-identifier", "r2.byteleap.co", re.compile(r"\br2\.byteleap\.co\b", re.IGNORECASE)),
    ("private-identifier", "private product/repo identifier", re.compile(r"\b(?:AppSwitcher|DisplayTap|Glasshaven|Playarr|mobile-distribution)\b")),
]

SECRET_RULES = [
    ("secret", "PEM private key header", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    ("secret", "GitHub classic token", re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{36,}\b")),
    ("secret", "GitHub fine-grained token", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{22,}\b")),
    ("secret", "AWS access key ID", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
]

PII_RULES = [
    ("pii-email", "personal email address", re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@(?:gmail\.com|t-mcfarlane\.com)\b", re.IGNORECASE)),
]

PUBLIC_CI_RULES = [
    (
        "private-runner-label",
        "private CI runner label",
        re.compile(r"\b(?:k3s-[a-z0-9-]+|rw-apple-[a-z0-9-]+|apple-xcode[a-z0-9-]*|self-hosted|apple-builder|mac-vm|mac-mini)\b"),
    ),
]

# Mandatory literal substrings (any-of) per rule description to avoid scanning huge logs with
# variable-prefix regexes when the required literal is absent. Format: desc -> (needles, ignore_case)
_RULE_PREFILTERS: dict[str, tuple[tuple[str, ...], bool]] = {
    "dynacom.dev hostname": (("dynacom.dev",), True),
    "cluster DNS (*.svc.cluster.local)": (("svc.cluster.local",), True),
    "cluster service IP (10.43.x.x)": (("10.43.",), False),
    "internal host name": (("hq0", "hq1", "eu2", "eu3", "eu4", "macbook-m3-max"), True),
    "private host path": (("/home/Storage/", "/home/thomas/", "/Users/dynacom/", "/Users/admin/falcondev-runner"), False),
    "ergondev": (("ergondev",), True),
    "ergon": (("ergon",), True),
    "Rune": (("Rune",), False),
    "k3s-ergon-priority": (("k3s-ergon-priority",), True),
    "Apple team ID": (("3HAUJ9AR87",), False),
    "r2.byteleap.co": (("r2.byteleap.co",), True),
    "private product/repo identifier": (("AppSwitcher", "DisplayTap", "Glasshaven", "Playarr", "mobile-distribution"), False),
    "PEM private key header": (("PRIVATE KEY-----",), False),
    "GitHub classic token": (("ghp_", "gho_", "ghu_", "ghs_", "ghr_"), False),
    "GitHub fine-grained token": (("github_pat_",), False),
    "AWS access key ID": (("AKIA",), False),
    "personal email address": (("gmail.com", "t-mcfarlane.com"), True),
}


def _passes_prefilter(desc: str, text: str, text_lower: str) -> bool:
    pref = _RULE_PREFILTERS.get(desc)
    if pref is None:
        return True
    needles, ignore_case = pref
    haystack = text_lower if ignore_case else text
    return any(n in haystack for n in needles)


def _git(repo_root: str, args: list[str]) -> bytes:
    proc = subprocess.run(
        ["git", *args],
        cwd=repo_root,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )
    return proc.stdout


def list_staged_files(repo_root: str) -> list[str]:
    out = _git(repo_root, ["diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z"])
    return [p for p in out.decode("utf-8", errors="surrogateescape").split("\0") if p]


def list_diff_files(repo_root: str, rev_range: str) -> list[str]:
    out = _git(repo_root, ["diff", "--name-only", "--diff-filter=ACMR", "--no-renames", "-z", rev_range])
    return [p for p in out.decode("utf-8", errors="surrogateescape").split("\0") if p]


def list_tracked_files(repo_root: str) -> list[str]:
    out = _git(repo_root, ["ls-files", "-z"])
    return [p for p in out.decode("utf-8", errors="surrogateescape").split("\0") if p]


def read_staged_blob(repo_root: str, rel_path: str) -> bytes | None:
    proc = subprocess.run(
        ["git", "show", f":{rel_path}"],
        cwd=repo_root,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if proc.returncode != 0:
        return None
    return proc.stdout


def read_worktree_file(repo_root: str, rel_path: str) -> bytes | None:
    full = os.path.join(repo_root, rel_path)
    if not os.path.isfile(full):
        return None
    with open(full, "rb") as fh:
        return fh.read()


def is_binary(data: bytes) -> bool:
    return b"\0" in data[:8192]


def is_macho_binary(data: bytes) -> bool:
    if len(data) < 4:
        return False
    magic = data[:4]
    if magic in MACHO_SINGLE_MAGICS:
        return True
    if magic in MACHO_FAT_MAGICS and len(data) >= 8:
        nfat_arch = struct.unpack(">I", data[4:8])[0]
        return 1 <= nfat_arch <= 20
    return False


def check_file_entry(
    rel_path: str,
    data: bytes | None,
    *,
    public_ci: bool = False,
) -> list[tuple[str, str, int, str]]:
    """Return list of (category, rel_path, line_no, detail)."""
    norm = rel_path.replace("\\", "/")
    if norm in SELF_EXCLUDES:
        return []

    findings: list[tuple[str, str, int, str]] = []

    _, ext = os.path.splitext(norm)
    if data is not None and norm in ALLOWED_BINARIES and hashlib.sha256(data).hexdigest() == ALLOWED_BINARIES[norm]:
        return findings
    if ext.lower() in FORBIDDEN_EXTENSIONS:
        findings.append(("forbidden-binary", norm, 0, f"forbidden extension {ext.lower()}"))
    elif data is not None and is_macho_binary(data):
        findings.append(("forbidden-binary", norm, 0, "Mach-O binary magic header"))

    if data is None or is_binary(data):
        return findings

    text = data.decode("utf-8", errors="replace")
    text_lower = text.lower()
    rules = list(INTERNAL_INFRA_RULES) + list(PRIVATE_ID_RULES) + list(SECRET_RULES)
    if "@" in text:
        rules.extend(PII_RULES)
    if public_ci and norm.startswith(".github/"):
        rules.extend(PUBLIC_CI_RULES)

    # Fast pre-filter: check mandatory literal substrings before running regexes.
    active_rules = [
        r for r in rules if _passes_prefilter(r[1], text, text_lower) and r[2].search(text)
    ]
    if not active_rules:
        return findings

    for line_no, line in enumerate(text.splitlines(), 1):
        line_lower = line.lower()
        for category, desc, pattern in active_rules:
            if category == "pii-email" and "@" not in line:
                continue
            if not _passes_prefilter(desc, line, line_lower):
                continue
            m = pattern.search(line)
            if m:
                if category == "secret":
                    findings.append((category, norm, line_no, f"{desc} (redacted)"))
                else:
                    findings.append((category, norm, line_no, f"{desc}: {m.group(0)}"))

    return findings


def check_license(repo_root: str) -> list[tuple[str, str, int, str]]:
    lic = os.path.join(repo_root, "LICENSE")
    if not os.path.isfile(lic):
        return [("empty-license", "LICENSE", 0, "root LICENSE file is missing")]
    with open(lic, "rb") as fh:
        content = fh.read().strip()
    if not content:
        return [("empty-license", "LICENSE", 0, "root LICENSE file is empty")]
    return []


def run_check(
    repo_root: str,
    *,
    staged: bool = False,
    diff: str | None = None,
    tree: bool = False,
    strict: bool = False,
    public_ci: bool = False,
) -> list[tuple[str, str, int, str]]:
    if staged:
        paths = list_staged_files(repo_root)
        reader = read_staged_blob
    elif diff is not None:
        paths = list_diff_files(repo_root, diff)
        reader = read_worktree_file
    elif tree:
        paths = list_tracked_files(repo_root)
        reader = read_worktree_file
    else:
        raise ValueError("Specify --staged, --diff, or --tree")

    if not public_ci:
        left_out = [p for p in paths if p.startswith(PRIVATE_ONLY)]
        paths = [p for p in paths if not p.startswith(PRIVATE_ONLY)]
        if left_out and tree:
            print(f"note: {len(left_out)} private-only file(s) not checked; --public-ci checks them", file=sys.stderr)

    findings: list[tuple[str, str, int, str]] = []
    for rel_path in paths:
        findings.extend(check_file_entry(rel_path, reader(repo_root, rel_path), public_ci=public_ci))

    if strict:
        findings.extend(check_license(repo_root))

    return findings


def format_report(findings: list[tuple[str, str, int, str]]) -> str:
    counts = Counter(cat for cat, _, _, _ in findings)
    lines = ["OSS hygiene report:"]
    if not counts:
        lines.append("  0 violations")
        return "\n".join(lines)
    for cat in sorted(counts):
        lines.append(f"  {cat}: {counts[cat]}")
    lines.append(f"  TOTAL: {len(findings)}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Deterministic OSS hygiene checker.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--staged", action="store_true", help="Check staged files in git index")
    mode.add_argument("--diff", metavar="REV_RANGE", help="Check files added/modified in git diff REV_RANGE")
    mode.add_argument("--tree", action="store_true", help="Check all tracked files in git")
    parser.add_argument("--strict", action="store_true", help="Also fail on a missing or empty LICENSE")
    parser.add_argument("--public-ci", action="store_true", help="Also check the private-only files, and private runner labels in .github/")
    parser.add_argument("--report", action="store_true", help="Print grouped violation counts by category")
    parser.add_argument("--repo-root", default=ROOT, help="Repository root path")
    args = parser.parse_args(argv)

    findings = run_check(
        args.repo_root,
        staged=args.staged,
        diff=args.diff,
        tree=args.tree,
        strict=args.strict,
        public_ci=args.public_ci,
    )

    if args.report:
        print(format_report(findings))
    else:
        for cat, rel_path, line_no, detail in findings:
            loc = f"{rel_path}:{line_no}" if line_no else rel_path
            print(f"[{cat}] {loc}: {detail}", file=sys.stderr)

    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
