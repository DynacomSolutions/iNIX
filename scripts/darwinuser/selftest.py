#!/usr/bin/env python3
"""Self-tests of mkroot.py patch and prebind on synthetic shared caches.

Checks that a plain and an authenticated v5 chained pointer become the pointers dyld writes at slide 0 with the keys disabled, that the
page starts become NO_REBASE, that a second run changes nothing, that a hard-linked copy of the file keeps its old bytes, and that a slide
info version other than 5 is refused."""
import contextlib, io, os, struct, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import mkroot

BASE = 0x180000000

def header(maps):
    """A cache header: magic, sharedRegionStart, and the mapping-and-slide table at 0x400 (56-byte entries)."""
    h = bytearray(0x4000)
    h[:16] = b"dyld_v1  arm64e\0"
    struct.pack_into("<Q", h, 0xe0, BASE)
    struct.pack_into("<II", h, 0x138, 0x400, len(maps))
    for i, (a, sz, fo, so, ss) in enumerate(maps):
        struct.pack_into("<QQQQQQII", h, 0x400 + 56 * i, a, sz, fo, so, ss, 0, 3, 3)
    return h

def build(d, version=5):
    os.makedirs(d)
    with open(os.path.join(d, "dyld_shared_cache_arm64e"), "wb") as f: f.write(header([(BASE, 0x4000, 0, 0, 0)]))
    data = bytearray(0x8000)                                          # two 16 KiB pages at 0x180100000
    plain = 0x1234 | 0xab << 34 | 2 << 52                             # runtimeOffset 0x1234, high8 0xab, next 2 words
    auth = 0x5678 | 0x9a5c << 34 | 1 << 50 | 1 << 51 | 1 << 63        # runtimeOffset 0x5678, diversity, addrDiv, keyIsData, end of chain
    struct.pack_into("<QQ", data, 0x10, plain, 0x7777)                # the word between the two is not a pointer and must stay
    struct.pack_into("<Q", data, 0x20, auth)
    slide = struct.pack("<IIIIQ", version, 0x4000, 2, 0, 0x8000000000000000) + struct.pack("<HH", 0x10, 0xffff)
    so = 0x4000 + len(data)
    h = header([(0x180100000 - 0x4000, 0x4000, 0, 0, 0), (0x180100000, 0x8000, 0x4000, so, len(slide))])
    with open(os.path.join(d, "dyld_shared_cache_arm64e.02.dylddata"), "wb") as f: f.write(h + data + slide)
    return so

def check_patch_count(root):
    d = root + mkroot.D
    os.makedirs(d)
    cache = bytearray(0x4000)
    struct.pack_into("<II", cache, 0x10, 0x400, 1)
    struct.pack_into("<QQQ", cache, 0x400, BASE, len(cache), 0)
    struct.pack_into("<II", cache, 0x1c0, 0x500, 101)
    for i in range(101):
        struct.pack_into("<Q", cache, 0x500 + i * 32, BASE + (0x2000 if i == 0 else 0x2100))

    # The first image has two TPIDR_EL0 reads. The other image has no load commands.
    struct.pack_into("<8I", cache, 0x2000, 0xfeedfacf, 0x0100000c, 2, 6, 1, 152, 0, 0)
    segment = 0x2020
    struct.pack_into("<II", cache, segment, 0x19, 152)
    struct.pack_into("<I", cache, segment + 64, 1)
    section = segment + 72
    struct.pack_into("<QQ", cache, section + 32, BASE + 0x3000, 8)
    struct.pack_into("<I", cache, section + 64, 0x80000400)
    struct.pack_into("<8I", cache, 0x2100, 0xfeedfacf, 0x0100000c, 0, 6, 0, 0, 0, 0)
    struct.pack_into("<II", cache, 0x3000, mkroot.MRS_TPIDR | 2, mkroot.MRS_TPIDR | 4)

    path = os.path.join(d, "dyld_shared_cache_arm64e")
    with open(path, "wb") as f:
        f.write(cache)
    with contextlib.redirect_stdout(io.StringIO()) as out:
        mkroot.patch(root)
    assert "svc 0 mrs 0 cpu 2 sections" in out.getvalue(), out.getvalue()
    with open(path, "rb") as f:
        f.seek(0x3000)
        assert struct.unpack("<II", f.read(8)) == (mkroot.MOVZ0 | 2, mkroot.MOVZ0 | 4)


def main():
    with tempfile.TemporaryDirectory() as t:
        root = os.path.join(t, "root"); d = root + mkroot.D; so = build(d)
        p = os.path.join(d, "dyld_shared_cache_arm64e.02.dylddata"); keep = os.path.join(t, "shared"); os.link(p, keep)
        before = open(p, "rb").read()
        with contextlib.redirect_stdout(io.StringIO()) as out: mkroot.prebind(root)
        assert "pre-bound pages 1 pointers 2" in out.getvalue(), out.getvalue()
        b = open(p, "rb").read()
        assert struct.unpack_from("<Q", b, 0x4010)[0] == BASE + 0x1234 | 0xab << 56          # plain: target and high8
        assert struct.unpack_from("<Q", b, 0x4018)[0] == 0x7777                              # skipped by the chain
        assert struct.unpack_from("<Q", b, 0x4020)[0] == BASE + 0x5678                       # auth: the target, unsigned
        assert struct.unpack_from("<HH", b, so + 24) == (0xffff, 0xffff)                     # NO_REBASE everywhere
        assert b[:0x4010] == before[:0x4010] and b[0x4028:so + 24] == before[0x4028:so + 24] # nothing else moved
        assert open(keep, "rb").read() == before and os.stat(p).st_nlink == 1                # the hard link kept its own copy
        assert not os.path.exists(p + ".prebind")
        with contextlib.redirect_stdout(io.StringIO()) as out: mkroot.prebind(root)
        assert open(p, "rb").read() == b and "pre-bound pages 0 pointers 0" in out.getvalue()  # idempotent
        root3 = os.path.join(t, "root3"); build(root3 + mkroot.D, version=3)
        try:
            with contextlib.redirect_stdout(io.StringIO()): mkroot.prebind(root3)
            raise AssertionError("slide info v3 was accepted")
        except SystemExit as e:
            assert "version 3" in str(e), e
        assert not os.path.exists(root3 + mkroot.D + "dyld_shared_cache_arm64e.02.dylddata.prebind")
        check_patch_count(os.path.join(t, "patchroot"))
    print("darwinuser prebind and patch selftest: ok")

if __name__ == "__main__":
    main()
