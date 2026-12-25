#!/usr/bin/env python3
"""Small unit tests for SDK probe Mach-O inspection requirements."""

import unittest
import tempfile
import json
import sys
from pathlib import Path
from unittest.mock import patch

import run_sdk_probes
from run_sdk_probes import (
    CURRENT_SDK_MINIMUMS,
    ProbeError,
    TARGETS,
    execute_canary,
    minimum_versions,
    source_for,
    validate_inspection,
    version_at_least,
)


READOBJ = """Format: Mach-O arm64
AddressSize: 64bit
MachHeader {
  FileType: Dylib (0x6)
}
BuildVersion {
  Cmd: LC_BUILD_VERSION
  Platform: ios (0x2)
}
"""
OBJDUMP = """Load command 0
      cmd LC_ID_DYLIB
"""


class SDKProbeValidationTests(unittest.TestCase):
    def test_accepts_64bit_ios_dynamic_library(self):
        validate_inspection(TARGETS[0], READOBJ, OBJDUMP)

    def test_rejects_absent_build_version_command(self):
        with self.assertRaisesRegex(ProbeError, "LC_BUILD_VERSION"):
            validate_inspection(TARGETS[0], READOBJ.replace("Cmd: LC_BUILD_VERSION\n", ""), OBJDUMP)

    def test_rejects_wrong_platform(self):
        with self.assertRaisesRegex(ProbeError, "expected LC_BUILD_VERSION ios"):
            validate_inspection(TARGETS[0], READOBJ.replace("Platform: ios", "Platform: tvos"), OBJDUMP)

    def test_rejects_missing_install_name_command(self):
        with self.assertRaisesRegex(ProbeError, "LC_ID_DYLIB"):
            validate_inspection(TARGETS[0], READOBJ, "Load command 0")

    def test_canary_uses_logical_tool_roles_and_exported_module_cache(self):
        commands = []

        def fake_run(command, cwd, records, timeout):
            commands.append(command)
            records.append({"command": command, "exit_code": 0})
            if command[0] == "/tools/ld64.lld":
                Path(command[command.index("-o") + 1]).write_bytes(b"fixture")
            if command[0] == "/tools/llvm-readobj":
                return {"exit_code": 0, "stdout": READOBJ}
            if command[0] == "/tools/llvm-objdump":
                return {"exit_code": 0, "stdout": OBJDUMP}
            return {"exit_code": 0, "stdout": ""}

        tools = {
            "clang": "/tools/clang",
            "linker": "/tools/ld64.lld",
            "readobj": "/tools/llvm-readobj",
            "objdump": "/tools/llvm-objdump",
        }
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            (output / "work").mkdir()
            with patch.object(run_sdk_probes, "run", side_effect=fake_run):
                result = execute_canary(TARGETS[0], output, "27.0", output, tools, 30, False)

        self.assertEqual(result["status"], "pass")
        self.assertEqual([command[0] for command in commands], list(tools.values()))
        compile_command = commands[0]
        cache_flag = next(flag for flag in compile_command if flag.startswith("-fmodules-cache-path="))
        self.assertEqual(Path(cache_flag.split("=", 1)[1]), output / "work" / "module-cache")

    def test_current_profile_is_platform_specific_and_version_comparison_normalises_parts(self):
        self.assertEqual(minimum_versions(True, ["iPhoneOS=27.2"])["iPhoneOS"], "27.2")
        self.assertEqual(CURRENT_SDK_MINIMUMS["iPhoneSimulator"], "27.1")
        self.assertEqual(CURRENT_SDK_MINIMUMS["MacOSX"], "27.0")
        self.assertTrue(version_at_least("27.1", "27.1.0"))
        self.assertFalse(version_at_least("26.4", "27.0"))
        with self.assertRaisesRegex(ProbeError, "minimum SDK must be"):
            minimum_versions(False, ["unknown=27.0"])

    def test_scaffold_examples_match_exact_generated_canaries_and_inventory(self):
        repository = Path(__file__).resolve().parents[2]
        examples = repository / "examples" / "sdk-probes"
        inventory = json.loads((Path(__file__).parent / "canary-inventory.json").read_text())
        self.assertIn("!scripts/sdk-probes/canary-inventory.json", (repository / ".dockerignore").read_text().splitlines())
        by_framework = {item["framework"]: item for item in inventory["platform_framework_canaries"]}
        self.assertEqual(inventory["foundation_baseline"]["expression"], "[NSDate date]")
        self.assertEqual(source_for(TARGETS[0], False), (examples / "foundation.m").read_text())
        for framework, filename, target in (
            ("UIKit", "uikit.m", TARGETS[0]),
            ("WatchKit", "watchkit.m", TARGETS[4]),
            ("AppKit", "appkit.m", TARGETS[8]),
        ):
            self.assertIn(target["name"], by_framework[framework]["targets"])
            self.assertEqual(source_for(target, True), (examples / filename).read_text())

    def test_old_sdk_canaries_build_for_diagnostics_but_current_acceptance_fails(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            sdk_root = root / "sdk-input"
            sdk_root.mkdir()
            output = root / "output"
            strict_output = root / "strict-output"
            clang = root / "clang"
            header = bytearray(20)
            header[:4] = b"\x7fELF"
            header[4:6] = bytes([2, 1])
            header[18:20] = (62).to_bytes(2, "little")
            clang.write_bytes(header)
            sdk_names = {target["sdk"] for target in TARGETS}
            tool_paths = {"clang": str(clang), "ld64.lld": "/tools/ld64.lld", "llvm-readobj": "/tools/llvm-readobj", "llvm-objdump": "/tools/llvm-objdump"}
            canary_calls = []

            def fake_which(tool):
                return tool_paths[tool]

            def fake_canary(*args, **kwargs):
                canary_calls.append((args[0]["name"], args[-1]))
                return {"status": "pass", "commands": [], "diagnostics": []}

            with (
                patch.object(sys, "argv", ["run_sdk_probes.py", "--sdk-root", str(sdk_root), "--output-dir", str(output), "--require-current-sdk", "--continue-on-failure"]),
                patch.object(run_sdk_probes.platform, "system", return_value="Linux"),
                patch.object(run_sdk_probes.platform, "machine", return_value="x86_64"),
                patch.object(run_sdk_probes.shutil, "which", side_effect=fake_which),
                patch.object(run_sdk_probes, "run", return_value={"exit_code": 0, "stdout": "tool version", "stderr": ""}),
                patch.object(run_sdk_probes, "locate_sdk", side_effect=lambda _root, name: sdk_root / name),
                patch.object(run_sdk_probes, "sdk_version", side_effect=lambda sdk: ("26.0", sdk / "SDKSettings.json")),
                patch.object(run_sdk_probes, "sha256", return_value="input-hash"),
                patch.object(run_sdk_probes, "execute_canary", side_effect=fake_canary),
            ):
                result = run_sdk_probes.main()
                sys.argv[:] = ["run_sdk_probes.py", "--sdk-root", str(sdk_root), "--output-dir", str(strict_output), "--require-current-sdk"]
                strict_result = run_sdk_probes.main()

            report = json.loads((output / "sdk-probe-results.json").read_text())
            self.assertEqual(result, 0)  # continue-on-failure retains useful diagnostic evidence
            self.assertEqual(report["build_result"], "pass")
            self.assertEqual(report["acceptance_result"], "fail")
            self.assertEqual(report["result"], "fail")
            self.assertEqual(len(canary_calls), len(TARGETS) * 4)
            self.assertTrue(all(target["acceptance"]["status"] == "fail" for target in report["targets"]))
            strict_report = json.loads((strict_output / "sdk-probe-results.json").read_text())
            self.assertEqual(strict_result, 1)
            self.assertEqual(strict_report["build_result"], "pass")
            self.assertEqual(strict_report["acceptance_result"], "fail")


if __name__ == "__main__":
    unittest.main()
