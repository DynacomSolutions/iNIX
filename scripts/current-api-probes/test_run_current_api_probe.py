import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_current_api_probe as probe


class CurrentApiProbeTests(unittest.TestCase):
    def make_sdk(self, root: Path, name: str, version: str) -> Path:
        sdk = root / name
        sdk.mkdir()
        (sdk / "SDKSettings.json").write_text(json.dumps({"Version": version}))
        return sdk

    def test_orchestration_links_sdk27_and_requires_api_missing_from_sdk26(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as temp:
            root = Path(temp)
            sdk27 = self.make_sdk(root, "MacOSX27.sdk", "27.0")
            sdk26 = self.make_sdk(root, "MacOSX26.sdk", "26.0")
            source = root / "macos27.m"
            source.write_text("NSViewCornerRadius canary")
            output = root / "out"
            calls = []

            def fake_run(command, **kwargs):
                calls.append(command)
                if command[-1] == "--version":
                    text = "clang test version" if "clang" in command[0] else "LLD test version"
                    return probe.subprocess.CompletedProcess(command, 0, text, "")
                if "-isysroot" in command and str(sdk26) in command:
                    return probe.subprocess.CompletedProcess(command, 1, "", "unknown type name 'NSViewCornerRadius'")
                result = root / command[command.index("-o") + 1]
                result.write_bytes(b"test artifact")
                return probe.subprocess.CompletedProcess(command, 0, "", "")

            with patch.object(probe.platform, "system", return_value="Linux"), \
                 patch.object(probe.platform, "machine", return_value="x86_64"), \
                 patch.object(probe.shutil, "which", side_effect=lambda name: f"/usr/bin/{name}"), \
                 patch.object(probe.subprocess, "run", side_effect=fake_run):
                manifest = probe.execute("clang", "ld64.lld", sdk27, sdk26, source, output)

            self.assertEqual(manifest["result"], "pass")
            self.assertEqual(len(manifest["checks"]), 5)
            self.assertIn("-dylib", calls[3])
            self.assertEqual(manifest["checks"][-1]["expected"], "failure")
            self.assertFalse((output / "macos26.o").exists())
            self.assertTrue((output / "macos27-canary.dylib").is_file())

    def test_relative_source_is_resolved_before_commands_run_from_output_directory(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as temp:
            root = Path(temp)
            sdk27 = self.make_sdk(root, "MacOSX27.sdk", "27.0")
            sdk26 = self.make_sdk(root, "MacOSX26.sdk", "26.0")
            source = root / "macos27.m"
            source.write_text("NSViewCornerRadius canary")
            output = root / "out"
            relative_source = Path(os.path.relpath(source, Path.cwd()))
            seen_sources = []

            def fake_run(command, **kwargs):
                if command[-1] == "--version":
                    return probe.subprocess.CompletedProcess(command, 0, "tool version", "")
                if "-c" in command:
                    seen_sources.append(command[command.index("-c") + 1])
                if "-isysroot" in command and str(sdk26) in command:
                    return probe.subprocess.CompletedProcess(command, 1, "", "unknown type name 'NSViewCornerRadius'")
                if "-o" in command:
                    Path(command[command.index("-o") + 1]).write_bytes(b"test artifact")
                return probe.subprocess.CompletedProcess(command, 0, "", "")

            with patch.object(probe.platform, "system", return_value="Linux"), \
                 patch.object(probe.platform, "machine", return_value="x86_64"), \
                 patch.object(probe.shutil, "which", side_effect=lambda name: f"/usr/bin/{name}"), \
                 patch.object(probe.subprocess, "run", side_effect=fake_run):
                manifest = probe.execute("clang", "ld64.lld", sdk27, sdk26, relative_source, output)

            self.assertEqual(manifest["result"], "pass")
            self.assertEqual(seen_sources, [str(source.resolve()), str(source.resolve())])

    def test_negative_compile_does_not_pass_for_unrelated_error_mentioning_api(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as temp:
            root = Path(temp)
            sdk27 = self.make_sdk(root, "MacOSX27.sdk", "27.0")
            sdk26 = self.make_sdk(root, "MacOSX26.sdk", "26.0")
            source = root / "macos27.m"
            source.write_text("NSViewCornerRadius canary")
            output = root / "out"
            calls = 0

            def fake_run(command, **kwargs):
                nonlocal calls
                calls += 1
                if command[-1] == "--version":
                    return probe.subprocess.CompletedProcess(command, 0, "tool version", "")
                if "-isysroot" in command and str(sdk26) in command:
                    return probe.subprocess.CompletedProcess(command, 1, "", "cannot open input file near NSViewCornerRadius")
                result = Path(command[command.index("-o") + 1])
                result.write_bytes(b"test artifact")
                return probe.subprocess.CompletedProcess(command, 0, "", "")

            with patch.object(probe.platform, "system", return_value="Linux"), \
                 patch.object(probe.platform, "machine", return_value="x86_64"), \
                 patch.object(probe.shutil, "which", side_effect=lambda name: f"/usr/bin/{name}"), \
                 patch.object(probe.subprocess, "run", side_effect=fake_run):
                with self.assertRaisesRegex(probe.ProbeError, "reason other than"):
                    probe.execute("clang", "ld64.lld", sdk27, sdk26, source, output)

    def test_sdk_versions_must_match_requested_positive_and_negative_inputs(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as temp:
            root = Path(temp)
            sdk27 = self.make_sdk(root, "sdk27", "26.0")
            sdk26 = self.make_sdk(root, "sdk26", "26.0")
            with self.assertRaisesRegex(probe.ProbeError, "exactly one macOS 27.0 SDK"):
                probe.execute("clang", "ld64.lld", sdk27, sdk26, root / "source.m", root / "out")


if __name__ == "__main__":
    unittest.main()
