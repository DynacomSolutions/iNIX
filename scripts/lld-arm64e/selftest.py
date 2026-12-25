#!/usr/bin/env python3
"""Offline self-test for scripts/lld-arm64e/check.py (synthetic Mach-O headers, no toolchain)."""
import os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check

def image(sub, cmds):
    body = b"".join(struct.pack("<II", c, 8) for c in cmds)
    return struct.pack("<IIIIIIII", 0xFEEDFACF, 0x0100000C, sub, 2, len(cmds), len(body), 0, 0) + body

good = check.macho_info(image(0x80000002, [check.LC_DYLD_CHAINED_FIXUPS]))
assert good[1] == 2 and check.verdict(good, "arm64e") == []
assert check.verdict(check.macho_info(image(0, [check.LC_DYLD_CHAINED_FIXUPS])), "arm64e") == ["cpusubtype 0"]
assert check.verdict(check.macho_info(image(2, [check.LC_DYLD_INFO_ONLY])), "arm64e") == ["no LC_DYLD_CHAINED_FIXUPS", "legacy LC_DYLD_INFO"]
assert check.verdict(check.macho_info(image(0, [check.LC_DYLD_CHAINED_FIXUPS])), "arm64") == []
try: check.macho_info(b"\0" * 64); raise SystemExit("bad magic accepted")
except ValueError: pass
print("lld-arm64e selftest: ok")
