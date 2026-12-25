#!/usr/bin/env python3
"""Unit tests for scripts/ci/check_oss_hygiene.py (mo-7a7td3)."""
from __future__ import annotations

import contextlib
import io
import os
import struct
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_oss_hygiene as hygiene  # noqa: E402


def _init_git_repo(root: str) -> None:
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=root, check=True)


class TestOssHygiene(unittest.TestCase):
    def test_clean_file_passes(self) -> None:
        findings = hygiene.check_file_entry(
            "docs/example.md",
            b"This is a clean public document using example.com and 192.0.2.1.\n",
            public_ci=True,
        )
        self.assertEqual(findings, [])

    def test_internal_ip_detected(self) -> None:
        findings = hygiene.check_file_entry("config.yaml", b"cluster_ip: 10.43.0.10\n")
        self.assertTrue(any(f[0] == "internal-infra" for f in findings))

    def test_internal_registry_detected(self) -> None:
        findings = hygiene.check_file_entry("build.sh", b"IMAGE=registry.s.dynacom.dev/app:v1\n")
        self.assertTrue(any(f[0] == "internal-infra" for f in findings))

    def test_private_host_path_detected(self) -> None:
        findings = hygiene.check_file_entry("run.sh", b"cd /home/thomas/work\n")
        self.assertTrue(any(f[0] == "internal-infra" for f in findings))

    def test_private_identifier_ergondev_detected(self) -> None:
        findings = hygiene.check_file_entry("notes.md", b"Built with ergondev tooling.\n")
        self.assertTrue(any(f[0] == "private-identifier" for f in findings))

    def test_private_identifier_ergon_and_rune(self) -> None:
        ergon_findings = hygiene.check_file_entry("notes.md", b"Internal Ergon service.\n")
        self.assertTrue(any(f[0] == "private-identifier" and "ergon" in f[3].lower() for f in ergon_findings))

        rune_upper = hygiene.check_file_entry("notes.md", b"Connect to Rune backend.\n")
        self.assertTrue(any(f[0] == "private-identifier" and "Rune" in f[3] for f in rune_upper))

        rune_lower = hygiene.check_file_entry("notes.md", b"Go uses rune for Unicode code points.\n")
        self.assertEqual(rune_lower, [])

    def test_forbidden_dylib_detected(self) -> None:
        findings = hygiene.check_file_entry("fixtures/libfoo.dylib", b"\xca\xfe\xba\xbe")
        self.assertTrue(any(f[0] == "forbidden-binary" for f in findings))

    def test_new_forbidden_extensions_detected(self) -> None:
        for ext in (".ipa", ".pkg", ".pfx", ".pem", ".key", ".provisionprofile", ".keychain", ".keychain-db"):
            findings = hygiene.check_file_entry(f"artifacts/sample{ext}", b"placeholder\n")
            self.assertTrue(any(f[0] == "forbidden-binary" for f in findings), ext)

    def test_extensionless_macho_and_fat_binary_detected(self) -> None:
        for magic in (
            b"\xfe\xed\xfa\xce",
            b"\xfe\xed\xfa\xcf",
            b"\xce\xfa\xed\xfe",
            b"\xcf\xfa\xed\xfe",
        ):
            findings = hygiene.check_file_entry("bin/tool", magic + b"\x00" * 12)
            self.assertTrue(any(f[0] == "forbidden-binary" for f in findings), magic)

        fat_bin = b"\xca\xfe\xba\xbe" + struct.pack(">I", 2) + b"\x00" * 16
        self.assertTrue(any(f[0] == "forbidden-binary" for f in hygiene.check_file_entry("bin/universal", fat_bin)))

        fat64_bin = b"\xca\xfe\xba\xbf" + struct.pack(">I", 1) + b"\x00" * 16
        self.assertTrue(any(f[0] == "forbidden-binary" for f in hygiene.check_file_entry("bin/universal64", fat64_bin)))

        # Java .class files start with 0xcafebabe followed by minor (u16) + major (u16, e.g. 65 for Java 21)
        java_class = b"\xca\xfe\xba\xbe" + struct.pack(">HH", 0, 65) + b"\x00" * 16
        self.assertEqual(hygiene.check_file_entry("classes/Main.class", java_class), [])

    def test_secrets_and_pem_detected_and_redacted(self) -> None:
        pem_line = ("-----BEGIN RSA " + "PRIVATE KEY-----\n").encode("ascii")
        gh_classic = ("TOKEN=" + "ghp_" + "A" * 36 + "\n").encode("ascii")
        gh_pat = ("TOKEN=" + "github_pat_" + "B" * 22 + "\n").encode("ascii")
        aws_key = ("KEY=" + "AKIA" + "0123456789ABCDEF" + "\n").encode("ascii")

        for sample in (pem_line, gh_classic, gh_pat, aws_key):
            findings = hygiene.check_file_entry("config.txt", sample)
            self.assertTrue(any(f[0] == "secret" for f in findings), sample)
            self.assertTrue(all("redacted" in f[3] for f in findings if f[0] == "secret"), findings)

    def test_pii_email_detected(self) -> None:
        findings = hygiene.check_file_entry("README.md", b"Contact: dev@gmail.com\n")
        self.assertTrue(any(f[0] == "pii-email" for f in findings))

    def test_private_runner_label_gated_by_public_ci(self) -> None:
        wf_path = ".github/workflows/ci.yml"
        wf_data = b"jobs:\n  build:\n    runs-on: k3s-runners\n"
        self.assertEqual(hygiene.check_file_entry(wf_path, wf_data, public_ci=False), [])
        findings = hygiene.check_file_entry(wf_path, wf_data, public_ci=True)
        self.assertTrue(any(f[0] == "private-runner-label" for f in findings))

    def test_public_ci_scans_all_of_dot_github(self) -> None:
        path = ".github/actionlint.yaml"
        data = b"self-hosted-runner:\n  labels:\n    - k3s-org-main\n    - rw-apple-1\n    - apple-xcode26\n    - mac-mini\n"
        self.assertEqual(hygiene.check_file_entry(path, data, public_ci=False), [])
        findings = hygiene.check_file_entry(path, data, public_ci=True)
        details = "\n".join(f[3] for f in findings if f[0] == "private-runner-label")
        for expected in ("k3s-org-main", "rw-apple-1", "apple-xcode26", "mac-mini"):
            self.assertIn(expected, details, findings)

    def test_self_excludes_checker_and_selftest(self) -> None:
        sample = b"registry.s.dynacom.dev ergondev dev@gmail.com 10.43.0.1\n"
        self.assertEqual(hygiene.check_file_entry("scripts/ci/check_oss_hygiene.py", sample, public_ci=True), [])
        self.assertEqual(hygiene.check_file_entry("scripts/ci/selftest_oss_hygiene.py", sample, public_ci=True), [])

    def test_empty_license_detected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lic = os.path.join(tmp, "LICENSE")
            with open(lic, "wb") as fh:
                fh.write(b"   \n")
            findings = hygiene.check_license(tmp)
            self.assertEqual(len(findings), 1)
            self.assertEqual(findings[0][0], "empty-license")

    def test_non_empty_license_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lic = os.path.join(tmp, "LICENSE")
            with open(lic, "wb") as fh:
                fh.write(b"Apache License\n")
            self.assertEqual(hygiene.check_license(tmp), [])

    def test_main_exit_codes_report_and_diff(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _init_git_repo(tmp)
            with open(os.path.join(tmp, "LICENSE"), "wb") as fh:
                fh.write(b"Apache-2.0\n")
            with open(os.path.join(tmp, "clean.txt"), "wb") as fh:
                fh.write(b"hello world\n")
            subprocess.run(["git", "add", "LICENSE", "clean.txt"], cwd=tmp, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "initial"], cwd=tmp, check=True)

            with open(os.path.join(tmp, "bad.txt"), "wb") as fh:
                fh.write(b"cluster_ip=10.43.0.10\n")
            subprocess.run(["git", "add", "bad.txt"], cwd=tmp, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "add bad"], cwd=tmp, check=True)

            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                rc_tree = hygiene.main(["--tree", "--repo-root", tmp])
            self.assertEqual(rc_tree, 1)
            self.assertIn("internal-infra", err.getvalue())

            err_strict = io.StringIO()
            with contextlib.redirect_stderr(err_strict):
                rc_strict = hygiene.main(["--tree", "--strict", "--repo-root", tmp])
            self.assertEqual(rc_strict, 1)

            out_report = io.StringIO()
            with contextlib.redirect_stdout(out_report):
                rc_report = hygiene.main(["--tree", "--report", "--repo-root", tmp])
            self.assertEqual(rc_report, 1)
            report_text = out_report.getvalue()
            self.assertIn("OSS hygiene report:", report_text)
            self.assertIn("internal-infra: 1", report_text)
            self.assertIn("TOTAL: 1", report_text)

            err_diff = io.StringIO()
            with contextlib.redirect_stderr(err_diff):
                rc_diff = hygiene.main(["--diff", "HEAD~1...HEAD", "--repo-root", tmp])
            self.assertEqual(rc_diff, 1)
            self.assertIn("bad.txt:1", err_diff.getvalue())

            with open(os.path.join(tmp, "clean2.txt"), "wb") as fh:
                fh.write(b"clean change\n")
            subprocess.run(["git", "add", "clean2.txt"], cwd=tmp, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "add clean2"], cwd=tmp, check=True)
            rc_diff_clean = hygiene.main(["--diff", "HEAD~1...HEAD", "--repo-root", tmp])
            self.assertEqual(rc_diff_clean, 0)

    def test_private_only_files_are_checked_for_publication(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _init_git_repo(tmp)
            os.makedirs(os.path.join(tmp, ".github", "workflows"))
            with open(os.path.join(tmp, ".github", "workflows", "ci.yml"), "wb") as fh:
                fh.write(b"env: {REGISTRY: 10.43.0.10}\n")
            subprocess.run(["git", "add", "."], cwd=tmp, check=True)
            for extra, want in (([], 0), (["--public-ci"], 1)):
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    self.assertEqual(hygiene.main(["--tree", "--repo-root", tmp, *extra]), want, extra)
                self.assertIn("ci.yml:1" if want else "1 private-only file(s) not checked", err.getvalue())

    def test_overlay_address_detected(self) -> None:
        for text, bad in ((b"inet 100.101.2.3\n", True), (b"inet 100.128.2.3\n", False), (b"version 1.100.70.1\n", False)):
            self.assertEqual(bool(hygiene.check_file_entry("log.txt", text)), bad, text)

    def test_allowed_fixture_is_bound_to_its_content(self) -> None:
        path = next(p for p in hygiene.ALLOWED_BINARIES if p.endswith(".ipa"))
        with open(os.path.join(hygiene.ROOT, path), "rb") as fh:
            data = fh.read()
        self.assertEqual(hygiene.check_file_entry(path, data), [])
        self.assertEqual(len(hygiene.check_file_entry(path, data + b"x")), 1)

    def test_redos_regression_100kb_base64_under_100ms(self) -> None:
        # 100 KB base64-like line without '@' plus a long dotted label chain
        payload = (b"A" * 102400) + b"\n" + (b"a." * 25000) + b"example\n"
        start = time.monotonic()
        findings = hygiene.check_file_entry("fixtures/large.xml", payload, public_ci=True)
        elapsed_ms = (time.monotonic() - start) * 1000.0
        self.assertEqual(findings, [])
        self.assertLess(elapsed_ms, 100.0, f"ReDoS regression: took {elapsed_ms:.1f}ms")


if __name__ == "__main__":
    unittest.main()
