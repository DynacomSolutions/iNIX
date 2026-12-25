#!/usr/bin/env python3
"""Offline self-test for unsign.py (10.INIX-182): a synthetic Mach-O with __LINKEDIT and LC_CODE_SIGNATURE loses the signature and stays well formed; unsigned and foreign input is handled.
   python3 -I scripts/signing/selftest_unsign.py"""
import os, struct, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unsign

PAGE = 0x4000


def macho(signed=True, trailing=0):
    linkedit = struct.pack("<2I16s4Q4I", 0x19, 72, b"__LINKEDIT", 0x4000, PAGE, PAGE, PAGE + 64, 1, 1, 0, 0)
    cmds = [linkedit] + ([struct.pack("<4I", 0x1D, 16, PAGE, 64)] if signed else [])
    body = b"".join(cmds)
    head = struct.pack("<8I", 0xFEEDFACF, 0x100000C, 0, 2, len(cmds), len(body), 0, 0) + body
    return head + b"\0" * (PAGE - len(head)) + (b"S" * 64 if signed else b"") + b"\0" * trailing


class T(unittest.TestCase):
    def test_signature_removed(self):
        out = unsign.unsign_thin(macho())
        ncmds, sizeofcmds = struct.unpack_from("<2I", out, 16)
        self.assertEqual((ncmds, sizeofcmds, len(out)), (1, 72, PAGE))
        self.assertEqual(struct.unpack_from("<I", out, 32)[0], 0x19)
        self.assertEqual(struct.unpack_from("<Q", out, 32 + 48)[0], 0)  # __LINKEDIT now ends where the signature began
        self.assertNotIn(b"S" * 8, out)

    def test_unsigned_is_unchanged(self):
        self.assertEqual(unsign.unsign_thin(macho(signed=False)), macho(signed=False))

    def test_refusals(self):
        with self.assertRaises(ValueError): unsign.unsign_thin(b"\xce\xfa\xed\xfe" + b"\0" * 60)  # 32-bit
        with self.assertRaises(ValueError): unsign.unsign_thin(macho(trailing=8))  # data after the signature


if __name__ == "__main__": unittest.main()
