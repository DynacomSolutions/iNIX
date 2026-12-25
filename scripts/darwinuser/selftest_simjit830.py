#!/usr/bin/env python3
"""10.INIX-830: self-test of mkroot.py simjitperm on a synthetic simulator shared cache (no Apple file needed).

In the iOS simulator, WebKit's JSC reads S3_6_C15_C1_5 (SPRR) to check the JIT write-protect state. The macOS root has the jitperm rewrite and dxrun
announced SPRR in the commpage, so the unpatched simulator cache hit the real `mrs` (SIGILL, insn 0xd53ef1a2). Checks that, in the simulator cache,
`mrs Xt, S3_6_C15_C1_5` (0xd53ef1a2) and `mrs Xt, S3_4_C15_C2_7` become `movz Xt, #0`, both `msr` become nop, other words stay, the marker is
written, and a second run changes nothing."""
import contextlib, io, os, struct, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import mkroot

BASE = 0x180000000
IMG, NIMG = 0x400, 120
WORDS = [0xd53ef1a2, 0xd51ef1a1, 0xd53cf2e3, 0xd51cf2e4, 0xd503201f, 0xd53bd060, 0xd2800005]   # 3 rewrites + 2 msr, then words that stay
WANT = [0xd2800002, 0xd503201f, 0xd2800003, 0xd503201f, 0xd503201f, 0xd53bd060, 0xd2800005]

def build(cdir):
    os.makedirs(cdir)
    size = 0x4000 + NIMG * IMG
    f = bytearray(size)
    f[:16] = b"dyld_sim\0\0\0\0\0\0\0\0"
    struct.pack_into("<II", f, 0x10, 0x4000 - 64, 1)                       # one mapping at 0x4000 - 64
    struct.pack_into("<QQQ", f, 0x4000 - 64, BASE, size, 0)                # address, size, file offset 0
    struct.pack_into("<II", f, 0x1c0, 0x2000, NIMG)                        # image table
    for i in range(NIMG):
        a = BASE + 0x4000 + i * IMG; o = 0x4000 + i * IMG
        struct.pack_into("<Q", f, 0x2000 + 32 * i, a)
        struct.pack_into("<IIIII", f, o, 0xfeedfacf, 0, 0, 0, 1)           # magic, ..., ncmds = 1
        c = o + 32
        struct.pack_into("<II", f, c, 0x19, 72 + 80); struct.pack_into("<I", f, c + 64, 1)   # LC_SEGMENT_64 with one section
        s = c + 72
        struct.pack_into("<QQ", f, s + 32, a + 0x100, 4 * len(WORDS)); struct.pack_into("<I", f, s + 64, 0x80000400)
        for k, w in enumerate(WORDS): struct.pack_into("<I", f, o + 0x100 + 4 * k, w)
    open(os.path.join(cdir, mkroot.SIMBASE), "wb").write(f)

def main():
    with tempfile.TemporaryDirectory() as t:
        root = os.path.join(t, "simroot"); cdir = root + mkroot.SIMD; build(cdir)
        with contextlib.redirect_stdout(io.StringIO()) as out: mkroot.main(["simjitperm", root])
        assert "msr->nop %d mrs->movz %d" % (2 * NIMG, 2 * NIMG) in out.getvalue(), out.getvalue()
        b = open(os.path.join(cdir, mkroot.SIMBASE), "rb").read()
        for i in range(NIMG):
            got = list(struct.unpack_from("<%dI" % len(WORDS), b, 0x4000 + i * IMG + 0x100))
            assert got == WANT, (i, [hex(x) for x in got])
        assert open(cdir + mkroot.JITMARK).read().strip() == str(4 * NIMG)
        with contextlib.redirect_stdout(io.StringIO()) as out: mkroot.main(["simjitperm", root])
        assert "marker present" in out.getvalue() and open(os.path.join(cdir, mkroot.SIMBASE), "rb").read() == b
    print("darwinuser simjitperm selftest: ok")

if __name__ == "__main__":
    main()
