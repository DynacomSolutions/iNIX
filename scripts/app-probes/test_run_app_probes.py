import hashlib
import os
import struct
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_app_probes as app_probes


def macho(arch="arm64", platform="IOS"):
    return f"""Format: Mach-O 64-bit {arch}
AddressSize: 64bit
FileType: Executable
Platform: {platform}
"""


def objdump(framework="UIKit", commands="LC_BUILD_VERSION LC_MAIN LC_LOAD_DYLIB LC_CODE_SIGNATURE", install_name=None):
    if install_name is None:
        install_name = f"/System/Library/Frameworks/{framework}.framework/{framework}"
    return f"Load command list: {commands}\nname {install_name}"


def captured_appkit_objdump_excerpt():
    # This is the exact load-command layout emitted in both macOS targets by
    # llvm-objdump 23.1.4 in app27-container2, including field indentation.
    return """          cmd LC_LOAD_DYLIB
      cmdsize 88
         name /System/Library/Frameworks/AppKit.framework/Versions/C/AppKit (offset 24)
   time stamp 0 Thu Jan  1 00:00:00 1970
      current version 2775.10.103
compatibility version 45.0.0"""


class MachOValidationTests(unittest.TestCase):
    def test_ios_executable_requires_expected_platform_entry_and_framework(self):
        target = app_probes.TARGETS[0]
        app_probes.validate_macho(target, macho(), objdump())
        with self.assertRaisesRegex(app_probes.ProbeError, "build platform"):
            app_probes.validate_macho(target, macho(platform="TVOS"), objdump())
        with self.assertRaisesRegex(app_probes.ProbeError, "LC_MAIN"):
            app_probes.validate_macho(target, macho(), objdump(commands="LC_BUILD_VERSION LC_UUID LC_LOAD_DYLIB LC_CODE_SIGNATURE"))
        with self.assertRaisesRegex(app_probes.ProbeError, "UIKit dependency"):
            app_probes.validate_macho(target, macho(), objdump(framework="Foundation"))

    def test_simulator_targets_require_simulator_platform(self):
        for target, good in ((app_probes.TARGETS[3], "IOSSimulator"), (app_probes.TARGETS[4], "TVOSSimulator")):
            app_probes.validate_macho(target, macho(platform=good), objdump())
            with self.assertRaisesRegex(app_probes.ProbeError, "build platform"):
                app_probes.validate_macho(target, macho(platform=good[:-9]), objdump())

    def test_framework_dependency_accepts_versioned_appkit_install_name(self):
        target = app_probes.TARGETS[2]
        app_probes.validate_macho(
            target, macho(platform="MACOS"),
            "Load command list: LC_BUILD_VERSION LC_MAIN LC_LOAD_DYLIB LC_CODE_SIGNATURE\n"
            + captured_appkit_objdump_excerpt(),
        )

    def test_actual_container_appkit_load_command_excerpt_is_accepted(self):
        objdump_text = "Load command list: LC_BUILD_VERSION LC_MAIN LC_LOAD_DYLIB LC_CODE_SIGNATURE\n" + captured_appkit_objdump_excerpt()
        for target in app_probes.TARGETS[2:3]:
            app_probes.validate_macho(target, macho(arch="arm64", platform="MACOS"), objdump_text)

    def test_framework_dependency_rejects_similarly_named_framework(self):
        target = app_probes.TARGETS[2]
        with self.assertRaisesRegex(app_probes.ProbeError, "AppKit dependency"):
            app_probes.validate_macho(
                target, macho(platform="MACOS"),
                objdump(framework="AppKit", install_name="/System/Library/Frameworks/NotAppKit.framework/AppKit"),
            )

    def test_mac_x86_64_target_is_refused_with_the_arm64_message(self):   # 10.INIX-919
        self.assertNotIn("macos-x86_64", [target["name"] for target in app_probes.TARGETS])
        with self.assertRaisesRegex(app_probes.ProbeError, "arm64 macOS apps only"):
            app_probes.select_targets(["macos-x86_64"])


class TargetAndSDKDiscoveryTests(unittest.TestCase):
    def test_target_selection_defaults_to_all_and_preserves_explicit_order(self):
        self.assertEqual(app_probes.select_targets(None), app_probes.TARGETS)
        selected = app_probes.select_targets(["macos-arm64", "ios-arm64"])
        self.assertEqual([target["name"] for target in selected], ["macos-arm64", "ios-arm64"])
        with self.assertRaisesRegex(app_probes.ProbeError, "more than once"):
            app_probes.select_targets(["macos-arm64", "macos-arm64"])

    def test_sdk_discovery_accepts_versioned_name_and_deduplicates_alias(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as temp:
            root = Path(temp)
            versioned = root / "MacOSX27.sdk"
            versioned.mkdir()
            (versioned / "SDKSettings.json").write_text('{"Version":"27.0"}')
            (root / "MacOSX.sdk").symlink_to(versioned, target_is_directory=True)
            self.assertEqual(app_probes.locate_sdk(root, "MacOSX"), versioned.resolve())

    def test_sdk_discovery_rejects_multiple_distinct_versions(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as temp:
            root = Path(temp)
            for name, version in (("MacOSX26.sdk", "26.0"), ("MacOSX27.sdk", "27.0")):
                sdk = root / name
                sdk.mkdir()
                (sdk / "SDKSettings.json").write_text(f'{{"Version":"{version}"}}')
            with self.assertRaisesRegex(app_probes.ProbeError, "found 2"):
                app_probes.locate_sdk(root, "MacOSX")

    def test_code_directory_special_slots_bind_info_and_resource_envelope(self):
        info = b"Info plist"
        resources = b"CodeResources envelope"
        raw = bytearray(44 + 3 * 32)
        raw[0:4] = (0xFADE0C02).to_bytes(4, "big")
        raw[4:8] = len(raw).to_bytes(4, "big")
        raw[16:20] = len(raw).to_bytes(4, "big")
        raw[12:16] = (2).to_bytes(4, "big")
        raw[24:28] = (3).to_bytes(4, "big")
        raw[36] = 32
        raw[37] = 2
        raw[44:76] = hashlib.sha256(resources).digest()
        raw[108:140] = hashlib.sha256(info).digest()
        slots = app_probes.parse_code_directory_specials(bytes(raw), info, resources)
        self.assertEqual(slots[1], hashlib.sha256(info).hexdigest())
        self.assertEqual(slots[3], hashlib.sha256(resources).hexdigest())
        with self.assertRaisesRegex(app_probes.ProbeError, "Info.plist"):
            app_probes.parse_code_directory_specials(bytes(raw), b"changed", resources)

    def test_code_directory_checks_every_signed_code_page(self):
        code = bytes(range(64))
        info, requirements, resources = b"Info", b"requirements", b"resources"
        page_size, page_count = 16, 4
        hash_offset = 44 + 3 * 32
        raw = bytearray(hash_offset + page_count * 32)
        raw[0:4] = (0xFADE0C02).to_bytes(4, "big")
        raw[4:8] = len(raw).to_bytes(4, "big")
        raw[8:12] = (0x20001).to_bytes(4, "big")
        raw[12:16] = (2).to_bytes(4, "big")
        raw[16:20] = hash_offset.to_bytes(4, "big")
        raw[24:28] = (3).to_bytes(4, "big")
        raw[28:32] = page_count.to_bytes(4, "big")
        raw[32:36] = len(code).to_bytes(4, "big")
        raw[36:38] = bytes((32, 2))
        raw[39] = 4
        for slot, value in ((1, info), (2, requirements), (3, resources)):
            start = hash_offset - slot * 32
            raw[start:start + 32] = hashlib.sha256(value).digest()
        for index in range(page_count):
            start = hash_offset + index * 32
            raw[start:start + 32] = hashlib.sha256(code[index * page_size:(index + 1) * page_size]).digest()
        verified = app_probes.parse_code_directory_specials(bytes(raw), info, resources, requirements, code)
        self.assertEqual(verified["verified_code_pages"], page_count)
        code = bytearray(code)
        code[20] ^= 1
        with self.assertRaisesRegex(app_probes.ProbeError, "page hash mismatch"):
            app_probes.parse_code_directory_specials(bytes(raw), info, resources, requirements, bytes(code))
        with self.assertRaisesRegex(app_probes.ProbeError, "code limit must end"):
            app_probes.parse_code_directory_specials(bytes(raw), info, resources, requirements, code[:-1])
        raw[24:28] = (4).to_bytes(4, "big")
        with self.assertRaisesRegex(app_probes.ProbeError, "SHA-256"):
            app_probes.parse_code_directory_specials(bytes(raw), info, resources, requirements, bytes(code))

    def test_code_directory_rejects_scatter_vectors(self):
        info, requirements, resources, code = b"Info", b"requirements", b"resources", b"code"
        hash_offset = 44 + 3 * 32
        raw = bytearray(hash_offset + 32)
        raw[:4] = (0xFADE0C02).to_bytes(4, "big")
        raw[4:8] = len(raw).to_bytes(4, "big")
        raw[8:12] = (0x20100).to_bytes(4, "big")
        raw[12:16] = (2).to_bytes(4, "big")
        raw[16:20] = hash_offset.to_bytes(4, "big")
        raw[24:28] = (3).to_bytes(4, "big")
        raw[28:32] = (1).to_bytes(4, "big")
        raw[32:36] = len(code).to_bytes(4, "big")
        raw[36:38] = bytes((32, 2))
        raw[1 * 32 + 44:2 * 32 + 44] = hashlib.sha256(requirements).digest()
        raw[2 * 32 + 44:3 * 32 + 44] = hashlib.sha256(info).digest()
        raw[3 * 32 + 44:4 * 32 + 44] = hashlib.sha256(resources).digest()
        raw[44 + 3 * 32:44 + 4 * 32] = hashlib.sha256(code).digest()
        raw[44:48] = (1).to_bytes(4, "big")
        with self.assertRaisesRegex(app_probes.ProbeError, "scatter vectors"):
            app_probes.parse_code_directory_specials(bytes(raw), info, resources, requirements, code)


class EmbeddedSignatureTests(unittest.TestCase):
    def make_macho(self, payload=b"ad-hoc-app"):
        info, requirements, resources = b"Info", b"\xfa\xde\x0c\x01\x00\x00\x00\x0c\x00\x00\x00\x00", b"Resources"
        code_limit = 4096
        header = bytearray(code_limit)
        header[:4] = b"\xcf\xfa\xed\xfe"
        header[16:20] = (1).to_bytes(4, "little")
        header[20:24] = (16).to_bytes(4, "little")
        struct.pack_into("<IIII", header, 32, 0x1D, 16, code_limit, 0)
        header[48:48 + min(len(payload), code_limit - 48)] = payload[:code_limit - 48]
        hash_offset = 44 + 3 * 32
        code_directory = bytearray(hash_offset + 32)
        code_directory[:4] = (0xFADE0C02).to_bytes(4, "big")
        code_directory[4:8] = len(code_directory).to_bytes(4, "big")
        code_directory[8:12] = (0x20001).to_bytes(4, "big")
        code_directory[12:16] = (2).to_bytes(4, "big")
        code_directory[16:20] = hash_offset.to_bytes(4, "big")
        code_directory[24:28] = (3).to_bytes(4, "big")
        code_directory[28:32] = (1).to_bytes(4, "big")
        code_directory[32:36] = code_limit.to_bytes(4, "big")
        code_directory[36:38] = bytes((32, 2))
        code_directory[39] = 12
        for slot, value in ((1, info), (2, requirements), (3, resources)):
            start = hash_offset - slot * 32
            code_directory[start:start + 32] = hashlib.sha256(value).digest()
        code_directory[hash_offset:hash_offset + 32] = hashlib.sha256(header).digest()
        requirement_blob = requirements
        cms_blob = b"\xfa\xde\x0b\x01\x00\x00\x00\x08"
        blobs = [(0, bytes(code_directory)), (2, requirement_blob), (0x10000, cms_blob)]
        offset = 12 + len(blobs) * 8
        indexes, content = [], bytearray()
        for kind, blob in blobs:
            indexes.append(struct.pack(">II", kind, offset + len(content)))
            content.extend(blob)
        superblob_length = offset + len(content)
        superblob = struct.pack(">III", 0xFADE0CC0, superblob_length, len(blobs)) + b"".join(indexes) + content
        struct.pack_into("<I", header, 44, len(superblob))
        # The signature load command lies inside the signed bytes, so recompute its page digest.
        code_directory[hash_offset:hash_offset + 32] = hashlib.sha256(header).digest()
        blobs[0] = (0, bytes(code_directory))
        content = bytearray()
        indexes = []
        for kind, blob in blobs:
            indexes.append(struct.pack(">II", kind, offset + len(content)))
            content.extend(blob)
        superblob_length = offset + len(content)
        superblob = struct.pack(">III", 0xFADE0CC0, superblob_length, len(blobs)) + b"".join(indexes) + content
        struct.pack_into("<I", header, 44, len(superblob))
        return bytes(header) + superblob, info, resources

    def test_embedded_ad_hoc_signature_validates_pages_slots_and_empty_cms(self):
        binary, info, resources = self.make_macho()
        result = app_probes.parse_macho_adhoc_signature(binary, info, resources)
        self.assertTrue(result["adhoc_flag"])
        self.assertEqual(result["cms_blob"], "absent-or-empty")
        self.assertEqual(result["code_directory_special_slots_sha256"]["verified_code_pages"], 1)
        corrupted = bytearray(binary)
        corrupted[100] ^= 1
        with self.assertRaisesRegex(app_probes.ProbeError, "page hash mismatch"):
            app_probes.parse_macho_adhoc_signature(bytes(corrupted), info, resources)

    def test_rcodesign_empty_adhoc_cms_failure_is_narrowly_classified(self):
        signature = {"cms_blob": "absent-or-empty", "adhoc_flag": True}
        record = {"exit_code": 1, "stdout": "CMS error: missing further values (at position 0)\n",
                  "stderr": "(the verify command is known to be buggy and gives misleading results; we highly recommend using Apple's tooling until this message is removed)\nError: problems reported during verification"}
        self.assertEqual(app_probes.rcodesign_verify_status(record, signature)["status"], "pass")
        record["stdout"] = "certificate verification failed"
        with self.assertRaisesRegex(app_probes.ProbeError, "outside its observed"):
            app_probes.rcodesign_verify_status(record, signature)
        record["stdout"] = "CMS error: missing further values (at position 0)\nextra diagnostic"
        with self.assertRaisesRegex(app_probes.ProbeError, "outside its observed"):
            app_probes.rcodesign_verify_status(record, signature)


class BundleAndPackageTests(unittest.TestCase):
    def test_mobile_ipa_contains_bundle_metadata_resource_and_executable(self):
        import plistlib

        target = app_probes.TARGETS[0]
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as temp:
            root = Path(temp)
            app = root / "iNIXProbe-ios.app"
            (app / "Resources").mkdir(parents=True)
            (app / "Info.plist").write_bytes(plistlib.dumps(app_probes.bundle_info(target)))
            executable = app / app_probes.APP_NAME
            executable.write_bytes(b"signed Mach-O fixture")
            executable.chmod(0o755)
            (app / "Resources" / "probe.txt").write_bytes(app_probes.RESOURCE_BYTES)
            (app / "_CodeSignature").mkdir()
            sealed = {"files2": {
                "Resources/probe.txt": {"hash2": hashlib.sha256((app / "Resources" / "probe.txt").read_bytes()).digest()},
            }}
            (app / "_CodeSignature" / "CodeResources").write_bytes(plistlib.dumps(sealed))
            special_slots = {
                1: hashlib.sha256((app / "Info.plist").read_bytes()).hexdigest(),
                3: hashlib.sha256((app / "_CodeSignature" / "CodeResources").read_bytes()).hexdigest(),
            }
            executable, _digest = app_probes.validate_bundle(target, app, special_slots)
            self.assertEqual(executable.name, app_probes.APP_NAME)
            (root / "work").mkdir()
            package = app_probes.package(target, app, root / "probe.ipa", root)
            self.assertEqual(package["path"], "probe.ipa")
            self.assertTrue(any(name.startswith("Payload/iNIXProbe-ios.app/") for name in package["entries"]))
            executable_info = zipfile.ZipFile(root / "probe.ipa").getinfo("Payload/iNIXProbe-ios.app/iNIXProbe")
            self.assertNotEqual((executable_info.external_attr >> 16) & 0o111, 0)
            sealed = plistlib.loads(zipfile.ZipFile(root / "probe.ipa").read("Payload/iNIXProbe-ios.app/_CodeSignature/CodeResources"))
            self.assertIn("Resources/probe.txt", sealed["files2"])
            sealed["files2"]["Resources/probe.txt"]["hash2"] = b"wrong"
            (app / "_CodeSignature" / "CodeResources").write_bytes(plistlib.dumps(sealed))
            with self.assertRaisesRegex(app_probes.ProbeError, "SHA-256"):
                app_probes.validate_bundle(target, app, special_slots)

    def test_bundle_metadata_mismatch_fails_closed(self):
        import plistlib

        target = app_probes.TARGETS[2]
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as temp:
            app = Path(temp) / "Probe.app"
            (app / "Contents" / "MacOS").mkdir(parents=True)
            (app / "Contents" / "Resources").mkdir()
            info = app_probes.bundle_info(target)
            info["CFBundleIdentifier"] = "org.example.wrong"
            (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps(info))
            (app / "Contents" / "PkgInfo").write_bytes(b"APPL????")
            (app / "Contents" / "MacOS" / app_probes.APP_NAME).write_bytes(b"fixture")
            (app / "Contents" / "Resources" / "probe.txt").write_bytes(app_probes.RESOURCE_BYTES)
            with self.assertRaisesRegex(app_probes.ProbeError, "CFBundleIdentifier"):
                app_probes.validate_bundle(target, app, {})

    def test_current_sdk_profile_rejects_diagnostic_xcode_26_version(self):
        self.assertFalse(app_probes.version_at_least("26.0", app_probes.CURRENT_MINIMUMS["iPhoneOS"]))
        self.assertFalse(app_probes.version_at_least("26.0", app_probes.CURRENT_MINIMUMS["MacOSX"]))


if __name__ == "__main__":
    unittest.main()
