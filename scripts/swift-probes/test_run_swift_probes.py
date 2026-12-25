import os
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_swift_probes as swift_probes


def readobj(arch="arm64", platform_name="IOS"):
    return f"""Format: Mach-O 64-bit {arch}
AddressSize: 64bit
FileType: Executable
Platform: {platform_name}
LC_BUILD_VERSION
"""


class SwiftProbeValidationTests(unittest.TestCase):
    def test_compiler_arguments_select_both_swift_and_clang_resources(self):
        args = swift_probes.swift_common_args(
            "swiftc", swift_probes.TARGETS[2], Path("MacOSX27.sdk"), Path("apple-swift"),
            Path("clang-headers"), Path("clang-resource"), Path("modules"), Path("clang-cache"))
        self.assertIn("-resource-dir", args)
        self.assertIn("apple-swift", args)
        self.assertIn("clang-headers", args)
        self.assertEqual(args.count("-Xcc"), 5)

    def test_compiler_arguments_can_use_clang_resources_embedded_in_swift_resource_dir(self):
        args = swift_probes.swift_common_args(
            "swiftc", swift_probes.TARGETS[0], Path("iPhoneOS.sdk"), Path("overlay/usr/lib/swift"),
            Path("linux-clang-headers"), None, Path("modules"), Path("clang-cache"))
        self.assertEqual(args.count("-resource-dir"), 1)
        self.assertEqual(args[args.index("-resource-dir") + 1], "overlay/usr/lib/swift")
        self.assertNotIn("clang-resource", args)
        self.assertIn("linux-clang-headers", args)

    def test_target_selection_defaults_and_isolates_in_requested_order(self):
        self.assertEqual(swift_probes.select_targets(None), swift_probes.TARGETS)
        selected = swift_probes.select_targets(["macos-arm64", "ios-arm64"])
        self.assertEqual([target["name"] for target in selected], ["macos-arm64", "ios-arm64"])
        with self.assertRaisesRegex(swift_probes.ProbeError, "arm64 macOS apps only"):   # 10.INIX-919
            swift_probes.select_targets(["macos-x86_64"])
        with self.assertRaisesRegex(swift_probes.ProbeError, "more than once"):
            swift_probes.select_targets(["ios-arm64", "ios-arm64"])

    def test_sdk_discovery_accepts_versioned_directory_and_resolves_alias(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as temp:
            root = Path(temp)
            sdk = root / "MacOSX27.0.sdk"
            sdk.mkdir()
            (sdk / "SDKSettings.json").write_text('{"Version":"27.0"}')
            (root / "MacOSX.sdk").symlink_to(sdk, target_is_directory=True)
            self.assertEqual(swift_probes.locate_sdk(root, "MacOSX"), sdk.resolve())
            self.assertEqual(swift_probes.read_sdk_version(sdk), "27.0")

    def test_sdk_discovery_fails_on_multiple_versions(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as temp:
            root = Path(temp)
            for name, version in (("MacOSX26.sdk", "26.0"), ("MacOSX27.sdk", "27.0")):
                sdk = root / name
                sdk.mkdir()
                (sdk / "SDKSettings.json").write_text(f'{{"Version":"{version}"}}')
            with self.assertRaisesRegex(swift_probes.ProbeError, "found 2"):
                swift_probes.locate_sdk(root, "MacOSX")

    def test_macho_validation_checks_architecture_platform_and_build_version(self):
        target = swift_probes.TARGETS[0]
        swift_probes.validate_macho(target, readobj())
        with self.assertRaisesRegex(swift_probes.ProbeError, "arm64 Mach-O"):
            swift_probes.validate_macho(target, readobj(arch="x86_64"))
        with self.assertRaisesRegex(swift_probes.ProbeError, "platform"):
            swift_probes.validate_macho(target, readobj(platform_name="TVOS"))
        with self.assertRaisesRegex(swift_probes.ProbeError, "LC_BUILD_VERSION"):
            swift_probes.validate_macho(target, readobj().replace("LC_BUILD_VERSION", ""))

    @unittest.skipIf(len(Path(__file__).resolve().parents) < 3, "repository layout is absent in the container copy")
    def test_package_fixture_contains_three_platform_products_without_dependencies(self):
        examples = Path(__file__).resolve().parents[2] / "examples"
        package_file = examples / "swift-app-probes" / "Package.swift"
        package = package_file.read_text()
        for name in ("IOSProbe", "TVOSProbe", "MacOSProbe"):
            self.assertIn(name, package)
        self.assertIn(".tvOS(.v17)", package)
        self.assertNotIn("package(url:", package)
        self.assertIn("UIApplicationMain", (examples / "swift-app-probes" / "tvos" / "main.swift").read_text())

    @unittest.skipIf(len(Path(__file__).resolve().parents) < 3, "repository layout is absent in the container copy")
    def test_current_api_inventory_matches_fixture_symbols_and_scope(self):
        examples = Path(__file__).resolve().parents[2] / "examples" / "current-api-probes"
        inventory = json.loads((examples / "inventory.json").read_text())
        source = (examples / "macos27.m").read_text()
        canary = inventory["canaries"][0]
        self.assertEqual(canary["minimum_sdk_version"], "27.0")
        self.assertEqual(canary["platform"], "macOS")
        self.assertIn("NSViewCornerRadius", source)
        self.assertIn("fixedRadius:", source)
        self.assertIn("containerConcentricRadiusWithMinimum:", source)
        self.assertIn("not a complete API coverage claim", inventory["scope"])


if __name__ == "__main__":
    unittest.main()
