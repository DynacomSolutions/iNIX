#!/usr/bin/env python3
"""10.INIX-802: offline self-test for bin/codesign: a sign without --entitlements starts from an unsigned copy (rcodesign would keep the old entitlements, flags and identifier), a sign with --entitlements, --verify and -d leave the file alone.
A fake rcodesign (INIX_RCODESIGN) records its argv and a copy of the file it was asked to sign. No rcodesign needed.
   python3 -I scripts/tauri-apple/selftest_codesign.py
INIX_CODESIGN_UNDER_TEST=PATH tests another stand-in (default: scripts/tauri-apple/bin/codesign; its neighbours inix-unsign.py and lipo are taken from the repo then)."""
import os, plistlib, shutil, struct, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
BIN = os.path.join(HERE, "bin")
PAGE = 0x4000
FAKE = '''#!/bin/sh
printf '%s\\n' "$@" > "$FAKE_LOG/argv"
for last; do :; done
if [ -d "$last" ]; then last=$last/$FAKE_EXE; fi
[ -f "$last" ] && cp "$last" "$FAKE_LOG/seen"
exit 0
'''


def macho(cpu=0x100000C, signed=True):
    """as scripts/signing/selftest_unsign.py (but with a __LINKEDIT that fits the file, as llvm-lipo checks): thin 64-bit LE, __LINKEDIT and LC_CODE_SIGNATURE, the signature at the end of the file"""
    linkedit = struct.pack("<2I16s4Q4I", 0x19, 72, b"__LINKEDIT", 0x4000, PAGE, PAGE, 64 if signed else 0, 1, 1, 0, 0)
    cmds = [linkedit] + ([struct.pack("<4I", 0x1D, 16, PAGE, 64)] if signed else [])
    body = b"".join(cmds)
    head = struct.pack("<8I", 0xFEEDFACF, cpu, 0, 2, len(cmds), len(body), 0, 0) + body
    return head + b"\0" * (PAGE - len(head)) + (b"S" * 64 if signed else b"")


def is_stripped(b):
    return b[:4] == b"\xcf\xfa\xed\xfe" and struct.unpack_from("<I", b, 16)[0] == 1 and b"S" * 8 not in b


def thin_parts(d):
    if d[:4] == b"\xca\xfe\xba\xbe":
        n, = struct.unpack_from(">I", d, 4)
        for i in range(n):
            _, _, off, size, _ = struct.unpack_from(">5I", d, 8 + 20 * i)
            yield d[off:off + size]
    else:
        yield d


class T(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="selftest-codesign-")
        self.addCleanup(shutil.rmtree, self.d, True)
        self.log = os.path.join(self.d, "log"); os.mkdir(self.log)
        self.fake = os.path.join(self.d, "rcodesign")
        with open(self.fake, "w") as f: f.write(FAKE)
        os.chmod(self.fake, 0o755)
        self.exe = "X"

    def put(self, rel, data):
        p = os.path.join(self.d, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f: f.write(data)
        return p

    def run_cs(self, *args, env=None):
        sa = os.environ.get("INIX_CODESIGN_UNDER_TEST")
        if sa:  # another stand-in: give it the repo neighbours
            bd = os.path.join(self.d, "bin"); os.makedirs(bd, exist_ok=True)
            for n in ("lipo", "inix-unsign.py", "inix-adhoc.py"): shutil.copy(os.path.join(BIN, n), bd)
            shutil.copy(sa, os.path.join(bd, "codesign")); sa = os.path.join(bd, "codesign")
        e = {**os.environ, "INIX_RCODESIGN": self.fake, "FAKE_LOG": self.log, "FAKE_EXE": self.exe, **(env or {})}
        r = subprocess.run(["sh", sa or os.path.join(BIN, "codesign"), *args], capture_output=True, text=True, env=e)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def argv(self):
        with open(os.path.join(self.log, "argv")) as f: return f.read().split("\n")

    def seen(self):
        with open(os.path.join(self.log, "seen"), "rb") as f: return f.read()

    def test_a_thin_without_entitlements(self):
        p = self.put("f", macho())
        self.run_cs("--force", "-s", "-", p)
        self.assertTrue(is_stripped(self.seen()))
        self.assertNotIn("--entitlements-xml-file", self.argv())

    def test_b_thin_with_entitlements(self):
        p = self.put("f", macho()); e = self.put("E.plist", b"<plist/>")
        self.run_cs("--force", "-s", "-", "--entitlements", e, p)
        self.assertEqual(self.seen(), macho())
        a = self.argv(); self.assertEqual(a[a.index("--entitlements-xml-file") + 1], e)

    def bundle(self, binary_plist):
        self.exe = "Contents/MacOS/X"
        app = os.path.join(self.d, "X.app")
        info = plistlib.dumps({"CFBundleExecutable": "X"}, fmt=plistlib.FMT_BINARY if binary_plist else plistlib.FMT_XML)
        self.put("X.app/Contents/Info.plist", info)
        self.put("X.app/Contents/MacOS/X", macho())
        return app

    def test_c_bundle_xml_plist(self):
        app = self.bundle(False)
        self.run_cs("--force", "-s", "-", app)
        self.assertTrue(is_stripped(self.seen()))
        self.assertTrue(is_stripped(open(app + "/Contents/MacOS/X", "rb").read()))

    def test_c_bundle_binary_plist(self):
        app = self.bundle(True)
        self.run_cs("--force", "-s", "-", app)
        self.assertTrue(is_stripped(self.seen()))

    def test_c_bundle_flat_info_plist(self):
        app = os.path.join(self.d, "Y.framework")
        self.put("Y.framework/Info.plist", plistlib.dumps({"CFBundleExecutable": "Y"}))
        self.put("Y.framework/Y", macho()); self.exe = "Y"
        self.run_cs("--force", "-s", "-", app)
        self.assertTrue(is_stripped(self.seen()))

    def test_g_bundle_without_executable_is_not_stripped(self):
        a = os.path.join(self.d, "A.app"); os.makedirs(a)  # no Info.plist
        b = os.path.join(self.d, "B.app")
        self.put("B.app/Contents/Info.plist", plistlib.dumps({"CFBundleName": "B"}))
        self.put("B.app/Contents/MacOS/B", macho())
        for app in (a, b):
            self.run_cs("--force", "-s", "-", app)
            self.assertEqual(self.argv()[-2], app)  # the argv file ends with a newline
        self.assertEqual(open(b + "/Contents/MacOS/B", "rb").read(), macho())

    @unittest.skipUnless(shutil.which("llvm-lipo"), "llvm-lipo not found: the fat case needs it")
    def test_d_fat(self):
        lipo = shutil.which("llvm-lipo")
        a, b = self.put("a", macho(0x100000C)), self.put("b", macho(0x1000007))
        fat = os.path.join(self.d, "fat")
        subprocess.run([lipo, "-create", a, b, "-o", fat], check=True, capture_output=True)
        self.assertEqual(len(list(thin_parts(open(fat, "rb").read()))), 2)
        self.run_cs("--force", "-s", "-", fat, env={"INIX_CLANG": os.path.join(os.path.dirname(lipo), "clang")})
        parts = list(thin_parts(open(fat, "rb").read()))
        self.assertEqual(len(parts), 2)
        self.assertTrue(all(is_stripped(x) for x in parts))
        self.assertTrue(all(is_stripped(x) for x in thin_parts(self.seen())))

    def test_e_foreign_file(self):
        data = b"#!/bin/sh\necho hi\n"
        p = self.put("s.sh", data)
        self.run_cs("--force", "-s", "-", p)
        self.assertEqual(self.seen(), data)

    def test_f_verify_and_display_do_not_strip(self):
        p = self.put("f", macho())
        for mode in (["--verify"], ["-d"], ["-dvv"]):
            self.run_cs(*mode, p)
            self.assertEqual(open(p, "rb").read(), macho())
        self.assertNotIn("sign", self.argv()[:1])

    def bundle_cs(self, adhoc_src, rc_exit=0, with_adhoc=True):
        """`codesign --verify` of a bundle with a fake inix-adhoc.py and a fake rcodesign. Returns the process."""
        bd = os.path.join(self.d, "vbin"); os.makedirs(bd, exist_ok=True)
        shutil.copy(os.path.join(BIN, "codesign"), bd)
        ap = os.path.join(bd, "inix-adhoc.py")
        if os.path.exists(ap): os.remove(ap)
        if with_adhoc:
            with open(ap, "w") as f: f.write(adhoc_src)
        rc = os.path.join(self.d, "rc-verify"); open(rc, "w").write(f"#!/bin/sh\necho rc-says-no >&2\nexit {rc_exit}\n"); os.chmod(rc, 0o755)
        app = os.path.join(self.d, "A.app"); os.makedirs(os.path.join(app, "Contents/MacOS"), exist_ok=True)
        with open(os.path.join(app, "Contents/Info.plist"), "wb") as f: plistlib.dump({"CFBundleExecutable": "X"}, f)
        open(os.path.join(app, "Contents/MacOS/X"), "wb").write(macho())
        e = {**os.environ, "INIX_RCODESIGN": rc}
        return subprocess.run(["sh", os.path.join(bd, "codesign"), "--verify", "--deep", "--strict", app], capture_output=True, text=True, env=e)

    ADHOC_OK = "import sys; sys.exit(0)\n"
    ADHOC_BAD = "import sys; print('REJECT: resource changed'); sys.exit(1)\n"
    # ad hoc check refuses with 'not ad hoc'; the --identity pass accepts
    ADHOC_IDENTITY = "import sys\nif '--identity' in sys.argv: sys.exit(0)\nprint('REJECT: X: signature is not ad hoc'); sys.exit(1)\n"

    def test_g_bundle_verify_paths(self):
        r = self.bundle_cs(self.ADHOC_OK); self.assertEqual(r.returncode, 0, r.stderr)
        r = self.bundle_cs(self.ADHOC_BAD); self.assertEqual(r.returncode, 1); self.assertIn("resource changed", r.stderr)
        r = self.bundle_cs(self.ADHOC_OK, with_adhoc=False); self.assertEqual(r.returncode, 2); self.assertIn("inix-adhoc.py", r.stderr)
        # an identity signature: hashes pass, then the CMS check of rcodesign decides
        r = self.bundle_cs(self.ADHOC_IDENTITY, rc_exit=0); self.assertEqual(r.returncode, 0, r.stderr)
        r = self.bundle_cs(self.ADHOC_IDENTITY, rc_exit=1); self.assertEqual(r.returncode, 1); self.assertIn("CMS signature", r.stderr)


if __name__ == "__main__":
    r = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(T))
    bad = len(r.failures) + len(r.errors)
    print(f"selftest_codesign: {'FAIL' if bad else 'PASS'}: {r.testsRun} run, {bad} failed, {len(r.skipped)} skipped")
    sys.exit(1 if bad else 0)
