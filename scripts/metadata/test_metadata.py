#!/usr/bin/env python3
"""Self-test for macho.py (INIX-011): python3 -I scripts/metadata/test_metadata.py. Uses canned llvm-objdump text and a synthetic ad-hoc signature; needs no SDK or toolchain."""
import argparse, os, struct, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import macho

HDR = """Mach header
      magic cputype cpusubtype  caps    filetype ncmds sizeofcmds      flags
MH_MAGIC_64   ARM64        ALL  0x00     EXECUTE     9       500   NOUNDEFS DYLDLINK TWOLEVEL PIE
Load command 0
      cmd LC_DYLD_CHAINED_FIXUPS
  cmdsize 16
Load command 1
          cmd LC_RPATH
      cmdsize 40
         path @executable_path/Frameworks (offset 12)
Load command 2
     cmd LC_UUID
 cmdsize 24
    uuid 4C4C441E-5555-3144-A154-175A478E80DB
Load command 3
       cmd LC_BUILD_VERSION
   cmdsize 32
  platform iossimulator
       sdk 27.0
     minos 27.0
Load command 4
          cmd LC_LOAD_DYLIB
      cmdsize 56
         name @rpath/Core.framework/Core (offset 24)
Load command 5
          cmd LC_FUNCTION_STARTS
Load command 6
          cmd LC_MAIN
Load command 7
          cmd LC_SYMTAB
"""

def args(**k):
    d = dict(arch="arm64", kind="exe", platform="iossimulator", minos="27.0", sdk="27.0", fixups="chained", install_name=None, rpath="@executable_path/Frameworks", dylib=["Core.framework/Core"], plist=None, plist_key=[])
    d.update(k); return argparse.Namespace(**d)

class T(unittest.TestCase):
    def setUp(self):
        h, c = macho.parse_headers(HDR); self.m = {"header": h, "cmds": c, "ok": True, "signature": ("absent", "")}
    def test_parse(self):
        self.assertEqual(self.m["header"]["filetype"], "EXECUTE"); self.assertEqual(self.m["cmds"][3]["sdk"], "27.0"); self.assertEqual(self.m["cmds"][1]["path"], "@executable_path/Frameworks")
    def test_positive(self):
        c = macho.check_image(self.m, args()); self.assertTrue(all(c.values()), [k for k, v in c.items() if not v])
    def test_wrong_platform_sdk_fixups_rpath_rejected(self):
        for kw, key in ((dict(platform="ios"), "platform"), (dict(sdk="26.0"), "sdk"), (dict(fixups="dyldinfo"), "LC_DYLD_INFO"), (dict(rpath="@loader_path"), "LC_RPATH"), (dict(arch="x86_64"), "cputype")):
            c = macho.check_image(self.m, args(**kw)); self.assertTrue(any(key in k and not v for k, v in c.items()), (kw, c))
    def test_signature(self):
        cd = struct.pack(">IIII", 0xfade0c02, 20, 0x20400, 0x20002); blob = struct.pack(">III", 0xfade0cc0, 12 + 8 + len(cd), 1) + struct.pack(">II", 0, 20) + cd
        with tempfile.NamedTemporaryFile() as f:
            f.write(b"\0" * 8 + blob); f.flush(); cmds = [{"cmd": "LC_CODE_SIGNATURE", "dataoff": "8", "datasize": str(len(blob))}]
            self.assertEqual(macho.adhoc_signature(f.name, cmds)[0], "adhoc")
            f.seek(8 + 20 + 12); f.write(struct.pack(">I", 0)); f.flush()  # clear the ad-hoc flag
            self.assertEqual(macho.adhoc_signature(f.name, cmds)[0], "other")
        self.assertEqual(macho.adhoc_signature("/dev/null", [])[0], "absent")

if __name__ == "__main__": unittest.main()
