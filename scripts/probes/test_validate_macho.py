#!/usr/bin/env python3
"""Standard-library tests for Mach-O result validation."""

import unittest

from validate_macho import ValidationError, validate_text


READOBJ_IOS = """Format: Mach-O 64-bit arm64
MachHeader {
  FileType: Executable (0x2)
}
BuildVersion {
  Cmd: LC_BUILD_VERSION
  Platform: IOS (0x2)
}
"""
OBJDUMP_ENTRY = """Load command 0
      cmd LC_MAIN
  entryoff 4096
"""


class ValidateMachOTests(unittest.TestCase):
    def test_accepts_expected_arm64_platform_and_entry(self):
        validate_text(READOBJ_IOS, OBJDUMP_ENTRY, "ios")

    def test_rejects_wrong_expected_platform(self):
        with self.assertRaisesRegex(ValidationError, "expected LC_BUILD_VERSION platform tvos"):
            validate_text(READOBJ_IOS, OBJDUMP_ENTRY, "tvos")

    def test_rejects_wrong_architecture(self):
        with self.assertRaisesRegex(ValidationError, "64-bit arm64"):
            validate_text(READOBJ_IOS.replace("arm64", "x86_64"), OBJDUMP_ENTRY, "ios")

    def test_refuses_x86_64_macOS_with_the_arm64_message(self):   # 10.INIX-919
        text = READOBJ_IOS.replace("arm64", "x86_64").replace("IOS (0x2)", "MACOS (0x1)")
        with self.assertRaisesRegex(ValidationError, "arm64 macOS apps only"):
            validate_text(text, OBJDUMP_ENTRY, "macos", "x86_64")

    def test_rejects_missing_entry_point(self):
        with self.assertRaisesRegex(ValidationError, "LC_MAIN"):
            validate_text(READOBJ_IOS, "Load command 0", "ios")

    def test_rejects_platform_without_build_version_command(self):
        text = READOBJ_IOS.replace("Cmd: LC_BUILD_VERSION\n  ", "")
        with self.assertRaisesRegex(ValidationError, "LC_BUILD_VERSION command"):
            validate_text(text, OBJDUMP_ENTRY, "ios")

    def test_requires_64_bit_metadata_when_format_omits_it(self):
        text = READOBJ_IOS.replace("Format: Mach-O 64-bit arm64", "Format: Mach-O arm64")
        text = text.replace("  FileType:", "  AddressSize: 32bit\n  FileType:")
        with self.assertRaisesRegex(ValidationError, "64-bit arm64"):
            validate_text(text, OBJDUMP_ENTRY, "ios")

    def test_accepts_llvm_xros_simulator_alias(self):
        text = READOBJ_IOS.replace("IOS (0x2)", "XrSimulator (0x8)")
        validate_text(text, OBJDUMP_ENTRY, "xros-simulator")


if __name__ == "__main__":
    unittest.main()
