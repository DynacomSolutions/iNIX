#!/usr/bin/env python3
"""7.INIX-479: read the macOS dyld shared cache out of the public Cirrus `macos-tahoe-xcode` image on Linux, without the Mac, an Apple login or a full disk image.

  python3 -I scripts/sdk/dyldcache.py os-dmg OUT.dmg                # stream the cryptex os.dmg (7 GB, a raw APFS container) from the Preboot volume of the image
  python3 -I scripts/sdk/dyldcache.py ls  DMG PATH                  # list a directory of the cryptex volume
  python3 -I scripts/sdk/dyldcache.py map DMG                       # the cache's mappings (address, size, subcache file)
  python3 -I scripts/sdk/dyldcache.py dump DMG ADDR LEN OUT         # LEN bytes at virtual address ADDR (hex) of the cache, e.g. one dylib's __TEXT from dyld_shared_cache_arm64e.map

libfsapfs cannot read the sealed cryptex volume, so this has a small APFS reader of its own: the fs tree is hashed (nodes without object header, child oids relative to the root oid) and
the files are decmpfs type 14 (LZBITMAP, decoder written from the format as libzbitmap by Corellium (MIT) documents it) in 64 KiB chunks, decoded on demand. Needs INIX_PYDEPS with pyfsapfs and
pyliblzfse only for `os-dmg` (the lazy layer reader of lazy_sdks.py); the rest is the standard library. shortcut: no self-test with committed data (a block of the cache is 64 KiB of Apple code);
`dump` of a dylib's __TEXT and a disassembly (`llvm-objcopy -I binary` then `llvm-objdump -d`) is the check."""
import mmap, os, re, struct, sys

HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
U = struct.unpack_from
OS_DMG = "/A19FE379-BE62-4297-9A39-3934CC88214B/cryptex1/current/os.dmg"  # Preboot volume of xcode-27-cirrus; the id is the macOS install's

def os_dmg(out):
    import lazy_sdks as L, apfs_extract as A, pyfsapfs
    L.PIN = L.xcode_images.PINS[os.environ.get("DXROOT_PIN", "xcode-27-cirrus")]  # 9.INIX-643: the 27.1 image has the same cryptex id
    import source_cache; source_cache.install(L)  # 13.INIX-905: layer blobs from our registry when it has them (a no-op unless the recipe sets INIX_SOURCE_CACHE_ORAS)
    reg = L.Registry(); disk = L.LazyDisk(reg.blob, reg.manifest(), 3)
    c = pyfsapfs.container(); c.open_file_object(A.Slice(disk, *A.gpt_container(disk)))
    v = c.get_volume(1); e = v.get_file_entry_by_path(OS_DMG)
    if e is None or os.environ.get("DXROOT_PIN", "xcode-27-cirrus").startswith("macos"):
        # 9.INIX-684: the older images (macos13-cirrus, macos15-cirrus) have another install id; take the one directory of Preboot that holds cryptex1/current/os.dmg
        root = v.get_file_entry_by_path("/"); found = [x.name for x in (root.get_sub_file_entry(k) for k in range(root.number_of_sub_file_entries))
                                                          if re.fullmatch(r"[0-9A-F-]{36}", x.name or "") and v.get_file_entry_by_path(f"/{x.name}/cryptex1/current/os.dmg")]
        assert len(found) == 1, f"expected one install id with cryptex1/current/os.dmg, found {found}"
        e = v.get_file_entry_by_path(f"/{found[0]}/cryptex1/current/os.dmg")
    n = e.size; done = 0; e.seek_offset(0)
    with open(out, "wb") as f:
        while done < n: b = e.read_buffer(min(32 << 20, n - done)); f.write(b); done += len(b)
    return n

def zbm_decompress(src):
    """LZBITMAP block ("ZBM\\x09", chunks of up to 32 KiB, back references may reach into the previous chunk)."""
    if src[:4] != b"ZBM\x09": raise ValueError("not LZBITMAP")
    u24 = lambda b, o: b[o] | b[o + 1] << 8 | b[o + 2] << 16
    out = bytearray(); pos = 4
    while True:
        ln, dl = u24(src, pos), u24(src, pos + 3); ch = src[pos:pos + ln]
        if dl == 0: return bytes(out)
        if ln == dl + 6: out += ch[6:]
        else:
            m1, m2, m3 = u24(ch, 6), u24(ch, 9), u24(ch, 12); data = 15; end = dl + len(out); period = 8; n3 = 0
            bit = lambda i: (ch[ln - 17 + (i >> 3)] >> (i & 7)) & 1
            bm = [(sum(bit(k * 10 + j) << j for j in range(8)), bit(k * 10 + 8) | bit(k * 10 + 9) << 1) for k in range(13)]  # 13 bitmaps with the byte count of a new period
            def nib():
                nonlocal n3
                v = (ch[m3 + (n3 >> 1)] >> (4 * (n3 & 1))) & 15; n3 += 1; return v
            def apply(b, pb):
                nonlocal data, m1, period
                if pb:
                    period = 0
                    for i in range(pb): period |= ch[m1] << (8 * i); m1 += 1
                for i in range(8):
                    if len(out) == end: break
                    if b >> i & 1: out.append(ch[data]); data += 1
                    else:
                        if period == 0 or len(out) < period: raise ValueError("bad period")
                        out.append(out[-period])
            while len(out) < end:
                num = nib(); rep = 1
                if end - len(out) > 8:
                    x = nib()
                    if x != 15: n3 -= 1
                    else:
                        rep = 4
                        while x == 15: x = nib(); rep += x
                for _ in range(rep):
                    if num < 3: b = ch[m2]; m2 += 1; apply(b, num)
                    else: apply(*bm[num - 3])
        pos += ln

class APFS:
    """The cryptex container read through its sealed volume's trees (all records into dicts)."""
    def __init__(s, path):
        s.f = open(path, "rb"); s.m = mmap.mmap(s.f.fileno(), 0, access=mmap.ACCESS_READ); b0 = s.m[:4096]; assert b0[32:36] == b"NXSB"; s.bs = U("<I", b0, 36)[0]
        best = max((U("<Q", b, 16)[0], b) for b in (s.blk(U("<Q", b0, 112)[0] + i) for i in range(U("<I", b0, 104)[0])) if b[32:36] == b"NXSB")  # newest checkpoint
        s.nx = best[1]; cmap = s.omap(U("<Q", s.nx, 160)[0]); s.vsb = s.blk(cmap[U("<Q", s.nx, 184)[0]][1]); assert s.vsb[32:36] == b"APSB"
        s.vmap = s.omap(U("<Q", s.vsb, 128)[0]); s.load()
    def blk(s, n): return s.m[n * s.bs:(n + 1) * s.bs]
    def node(s, b):
        fl, lvl, nk = U("<HHI", b, 32); to, tl = U("<HH", b, 40); end = s.bs - (40 if fl & 1 else 0); ks = 56 + to + tl; out = []
        for i in range(nk):
            if fl & 4: ko, vo = U("<HH", b, 56 + to + 4 * i); out.append((ks + ko, 16, end - vo, 16))
            else: ko, kl, vo, vl = U("<HHHH", b, 56 + to + 8 * i); out.append((ks + ko, kl, end - vo, vl))
        return lvl, out
    def omap(s, oid):
        res = {}
        def walk(p):
            b = s.blk(p); lvl, ents = s.node(b)
            for ko, kl, vo, vl in ents:
                if lvl: walk(U("<Q", b, vo)[0])
                else:
                    o, x = U("<QQ", b, ko); _, _, pa = U("<IIQ", b, vo)
                    if o not in res or x > res[o][0]: res[o] = (x, pa)
        walk(U("<Q", s.blk(oid), 48)[0]); return res
    def records(s, root, virtual=True):
        def walk(oid, rel):
            b = s.blk(s.vmap[oid][1] if virtual else oid); lvl, ents = s.node(b)
            for ko, kl, vo, vl in ents:
                if lvl: yield from walk(U("<Q", b, vo)[0] + (root if virtual else 0), rel)  # sealed trees store child oids relative to the root oid
                else: yield b[ko:ko + kl], b[vo:vo + vl]
        yield from walk(root, 0)
    def load(s):
        s.inode, s.drec, s.xattr, s.ext = {}, {}, {}, {}
        for k, v in s.records(U("<Q", s.vsb, 136)[0]):
            h = U("<Q", k, 0)[0]; t, i = h >> 60, h & (1 << 60) - 1
            if t == 3: s.inode[i] = v
            elif t == 9: s.drec[(i, k[12:12 + (U("<I", k, 8)[0] & 0x3ff) - 1].decode())] = U("<Q", v, 0)[0]
            elif t == 4: s.xattr[(i, k[10:10 + U("<H", k, 8)[0] - 1].decode())] = v
        fext = U("<Q", s.vsb, 1032)[0]  # file extents of a sealed volume live in the fext tree
        for k, v in (s.records(fext, virtual=False) if fext else ()):
            i, la = U("<QQ", k, 0); s.ext.setdefault(i, []).append((la, U("<Q", v, 0)[0] & (1 << 56) - 1, U("<Q", v, 8)[0]))
    def lookup(s, path):
        i = 2
        for p in path.strip("/").split("/"):
            if p: i = s.drec[(i, p)]
        return i
    def xa(s, i, name):
        v = s.xattr.get((i, name))
        if v is None: return None
        fl, dl = U("<HH", v, 0); return ("inline", v[4:4 + dl]) if fl & 2 else ("stream", U("<Q", v, 4)[0], U("<Q", v, 12)[0])
    def read(s, sid, off, n):
        out = bytearray()
        for la, ln, pa in sorted(s.ext.get(sid, [])):
            a, e = max(off, la), min(off + n, la + ln)
            if a < e: out += b"\0" * (a - off - len(out)) + s.m[pa * s.bs + a - la:pa * s.bs + e - la]
        return bytes(out)

class CFile:
    """A decmpfs file (type 14 LZBITMAP, 8/12 LZFSE in the resource fork) read at random; 64 KiB chunks decoded on demand."""
    def __init__(s, a, path):
        import apfs_extract as A; s.A, s.a = A, a; i = a.lookup(path); magic, s.typ, s.size = U("<4sIQ", a.xa(i, "com.apple.decmpfs")[1]); assert magic == b"fpmc" and s.typ in (8, 12, 14), s.typ
        r = a.xa(i, "com.apple.ResourceFork"); s.rsid = r[1]; s.offs = U("<%dI" % (-(-s.size // 65536) + 1), a.read(s.rsid, 0, 4 * (-(-s.size // 65536) + 1))); s.cache = {}
    def chunk(s, i):
        if i not in s.cache:
            if len(s.cache) > 64: s.cache.clear()
            raw = s.a.read(s.rsid, s.offs[i], s.offs[i + 1] - s.offs[i]); s.cache[i] = raw[1:] if s.typ == 14 and raw[:1] == b"\xff" else zbm_decompress(raw) if s.typ == 14 else s.A._blk(s.typ, raw, min(65536, s.size - i * 65536))  # 4.INIX-596: a chunk that does not compress is stored after one 0xff byte
        return s.cache[i]
    def read(s, off, n):
        out = []; end = min(off + n, s.size)
        while off < end: t = s.chunk(off // 65536)[off % 65536:][:end - off]; out.append(t); off += len(t)
        return b"".join(out)

class Cache:
    """The arm64e dyld shared cache of the cryptex: virtual address -> bytes, over the main file and its subcaches."""
    D = "/System/Library/dyld/"
    def __init__(s, dmg):
        s.a = APFS(dmg); d = s.a.lookup(s.D); s.maps = []
        for n in sorted(n for (p, n) in s.a.drec if p == d and re.fullmatch(r"dyld_shared_cache_arm64e(\.\d+(\.\w+)?)?", n)):
            f = CFile(s.a, s.D + n); h = f.read(0, 0x2000); mo, mc = U("<II", h, 0x10)
            s.maps += [(*U("<QQQ", h, mo + 32 * i), f, n) for i in range(mc)]
    def read(s, addr, n):
        out = b""
        while n > 0:
            for ad, sz, fo, f, _ in s.maps:
                if ad <= addr < ad + sz: c = min(n, ad + sz - addr); out += f.read(fo + addr - ad, c); addr += c; n -= c; break
            else: raise KeyError(hex(addr))
        return out

def main(a):
    if a[:1] == ["os-dmg"] and len(a) == 2: print(os_dmg(a[1]), "bytes")
    elif a[:1] == ["ls"] and len(a) == 3:
        x = APFS(a[1]); i = x.lookup(a[2]); print("\n".join(sorted(n for (p, n) in x.drec if p == i)))
    elif a[:1] == ["cat"] and len(a) == 4:  # 4.INIX-509: a file of the cryptex volume (the cache's .map text lists every dylib with its addresses)
        x = APFS(a[1]); f = CFile(x, a[2]); open(a[3], "wb").write(f.read(0, f.size))
    elif a[:1] == ["map"] and len(a) == 2:
        for ad, sz, fo, f, n in Cache(a[1]).maps: print(hex(ad), hex(sz), hex(fo), n)
    elif a[:1] == ["dump"] and len(a) == 5: open(a[4], "wb").write(Cache(a[1]).read(int(a[2], 16), int(a[3], 0)))
    else: sys.exit(__doc__)

if __name__ == "__main__": main(sys.argv[1:])
