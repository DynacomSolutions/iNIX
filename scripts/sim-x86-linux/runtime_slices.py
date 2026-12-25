#!/usr/bin/env python3 -I
"""INIX-441: CPU slices of the simulator runtime binaries inside a public Cirrus tart image (read-only; nothing from the image is executed).

  python3 -I scripts/sim-x86-linux/runtime_slices.py scan TAG OUT.json [--host-only]     # needs pyfsapfs + pyliblzfse (xcode-27-cirrus/venv-128)
  python3 -I scripts/sim-x86-linux/runtime_slices.py --self-test

Reads ghcr.io/cirruslabs/macos-tahoe-xcode:TAG through scripts/sdk/lazy_sdks.py (layers fetched on demand, digest checked). The iOS simulator runtime is an
Apple Disk Image (UDIF) asset on the image's Data volume; Dmg below is a lazy read-only file object over its chunks, so the 8 GB image is never written out.
Only Mach-O headers (first 4 KiB of each file) are parsed. INIX_LAYER_CACHE=DIR keeps fetched blobs on disk; delete it afterwards.
"""
import bisect, bz2, collections, hashlib, io, json, os, plistlib, re, stat, struct, sys, zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import probe, apfs_sealed as S  # noqa: E402

KEY = re.compile(r"^(dyld_sim|launchd_sim|launchd_sim_trampoline|SpringBoard|CoreSimulator|CoreSimulatorService|SimulatorKit|SimulatorTrampoline)$")
ASSETS = "/System/Library/AssetsV2"


class Dmg:
    """Read-only file object over a UDIF disk image held in file object `f` (read_at(off, n) -> bytes). Chunk types: zero, raw, zlib, bzip2, lzfse."""
    def __init__(self, read_at, size, keep=32):
        self.read_at, self.keep, self.cache, self.pos = read_at, keep, collections.OrderedDict(), 0
        koly = read_at(size - 512, 512)
        if koly[:4] != b"koly": raise ValueError("not a UDIF image")
        xo, xl = struct.unpack(">QQ", koly[216:232])
        plist = plistlib.loads(read_at(xo, xl))
        ch = []
        for b in plist["resource-fork"]["blkx"]:
            d = b["Data"]
            if d[:4] != b"mish": raise ValueError("bad blkx")
            base, = struct.unpack(">Q", d[8:16]); n, = struct.unpack(">I", d[200:204])
            for i in range(n):
                t, _, s, c, o, l = struct.unpack(">IIQQQQ", d[204 + 40 * i:244 + 40 * i])
                if t not in (0x7ffffffe, 0xffffffff): ch.append((base + s, c, t, o, l))
        ch.sort()
        self.chunks, self.starts = ch, [c[0] * 512 for c in ch]
        self.size = (ch[-1][0] + ch[-1][1]) * 512 if ch else 0

    def chunk(self, i):
        if i in self.cache: self.cache.move_to_end(i); return self.cache[i]
        _, cnt, t, o, l = self.chunks[i]; n = cnt * 512
        if t in (0, 2): out = bytes(n)
        else:
            raw = self.read_at(o, l)
            if t == 1: out = raw
            elif t == 0x80000005: out = zlib.decompress(raw)
            elif t == 0x80000006: out = bz2.decompress(raw)
            elif t == 0x80000007:
                import liblzfse
                out = liblzfse.decompress(raw)
            else: raise ValueError("unsupported chunk type %#x" % t)
        if len(out) != n: raise ValueError("chunk %d size mismatch" % i)
        self.cache[i] = out
        while len(self.cache) > self.keep: self.cache.popitem(last=False)
        return out

    def read(self, n=-1):
        n = self.size - self.pos if n < 0 else min(n, self.size - self.pos); out = []
        while n > 0:
            i = bisect.bisect_right(self.starts, self.pos) - 1
            if i < 0 or self.pos >= self.starts[i] + self.chunks[i][1] * 512:  # gap between chunks reads as zeros
                nxt = self.starts[i + 1] if i + 1 < len(self.starts) else self.size
                c = min(n, nxt - self.pos); out.append(bytes(c))
            else:
                o = self.pos - self.starts[i]; c = min(n, self.chunks[i][1] * 512 - o); out.append(self.chunk(i)[o:o + c])
            self.pos += c; n -= c
        return b"".join(out)

    def seek(self, o, w=0): self.pos = {0: o, 1: self.pos + o, 2: self.size + o}[w]
    def tell(self): return self.pos
    def get_size(self): return self.size


def gpt_largest(f):
    """(offset, size) of the largest GPT partition; the runtime image's partitions are unnamed, so apfs_extract.gpt_container does not fit."""
    f.seek(512); h = f.read(92)
    if h[:8] != b"EFI PART": return 0, f.get_size()
    lba, n, sz = struct.unpack_from("<QII", h, 72); f.seek(lba * 512); best = (0, 0)
    for _ in range(n):
        e = f.read(sz)
        if e[:16] != bytes(16):
            a, b = struct.unpack_from("<QQ", e, 32); best = max(best, ((b - a + 1) * 512, a * 512))
    return best[1], best[0]


def lzvn_decode(b, n):
    """Raw LZVN (no bvx magic; decmpfs types 7 and 8) through the lzvn_decode symbol of the pyliblzfse extension. State layout is liblzfse's lzvn_decoder_state."""
    import ctypes, liblzfse
    class St(ctypes.Structure):
        _fields_ = [("src", ctypes.c_void_p), ("src_end", ctypes.c_void_p), ("dst", ctypes.c_void_p), ("dst_begin", ctypes.c_void_p), ("dst_end", ctypes.c_void_p), ("dst_current", ctypes.c_void_p), ("L", ctypes.c_size_t), ("M", ctypes.c_size_t), ("D", ctypes.c_size_t), ("D_prev", ctypes.c_int64), ("end_of_stream", ctypes.c_int)]
    lib, src, dst = ctypes.CDLL(liblzfse.__file__), ctypes.create_string_buffer(b + bytes(64), len(b) + 64), ctypes.create_string_buffer(n + 64)  # padded: the decoder reads ahead
    st = St(ctypes.addressof(src), ctypes.addressof(src) + len(b), ctypes.addressof(dst), ctypes.addressof(dst), ctypes.addressof(dst) + n, ctypes.addressof(dst), 0, 0, 0, 0, 0)
    lib.lzvn_decode(ctypes.byref(st))
    if st.dst - ctypes.addressof(dst) != n: raise ValueError("lzvn size mismatch")
    return dst.raw[:n]


def scan_volume(vol, root, only=None, limit=40):
    """Walk a pyfsapfs volume under `root` (only the top-level entries matching regex `only`); Mach-O slices from the first 4 KiB of each regular file."""
    import apfs_extract as A
    _blk = A._blk
    A._blk = lambda typ, b, n: lzvn_decode(b, n) if typ in (7, 8) and b[:3] != b"bvx" and b[:1] != b"\x06" else _blk(typ, b, n)
    hist, keys, x86, total, comp = {}, [], [], 0, 0
    def walk(e, path):
        nonlocal total, comp
        for c in e.sub_file_entries:
            p = path + "/" + c.name; m = c.file_mode
            if path == root.rstrip("/") and only and not re.search(only, c.name): continue
            if stat.S_ISDIR(m): walk(c, p)
            elif stat.S_ISREG(m) and c.size >= 8:
                if c.has_extended_attribute_by_name("com.apple.decmpfs"):
                    if c.size > 64 << 20: comp += 1; continue  # shortcut: not decoded, listed in the count
                    try: head = A.read_file(c)[:4096]
                    except ValueError: comp += 1; continue  # undecodable block type (raw LZVN)
                else:
                    c.seek_offset(0); head = c.read_buffer(4096)
                a = probe.archs_f(io.BytesIO(head))
                if not a: continue
                total += 1; k = "+".join(sorted(a)); hist[k] = hist.get(k, 0) + 1
                if KEY.match(c.name): keys.append({"path": p, "archs": a})
                if "x86_64" in a or "i386" in a: x86.append({"path": p, "archs": a})
    top = vol.get_root_directory() if root == "/" else vol.get_file_entry_by_path(root)
    if top is None: return {"absent": True}
    walk(top, root if root != "/" else "")
    return {"macho_files": total, "arch_sets": dict(sorted(hist.items())), "decmpfs_files_not_read": comp, "key_binaries": sorted(keys, key=lambda k: k["path"]),
            "x86_or_i386_file_count": len(x86), "x86_or_i386_files_first": sorted(x86, key=lambda k: k["path"])[:limit]}


def scan_sealed(vol, limit=40):
    """Same result shape as scan_volume, for a sealed volume read by apfs_sealed (first 4 KiB of every regular file; decmpfs files decoded)."""
    vol.index(); hist, keys, x86, total, undec, caches = {}, [], [], 0, 0, []
    stack, files = [(2, "")], []
    while stack:
        did, path = stack.pop()
        for name, fid in vol.kids.get(did, {}).items():
            ino = vol.inode.get(fid)
            if ino is None: continue
            p = path + "/" + name
            if stat.S_ISDIR(ino[0]): stack.append((fid, p))
            elif stat.S_ISREG(ino[0]) and ino[3] >= 8:
                ex = vol.ext.get(ino[2]); files.append((ex[0][2] if ex else 0, fid, p, name))
    for _, fid, p, name in sorted(files):  # physical order: each layer is read about once
        b = vol.head(fid)
        if b is None: undec += 1; continue
        if b[:7] == b"dyld_v1": caches.append({"path": p, "magic": b[:16].rstrip(b"\0 ").decode("ascii", "replace")}); continue
        a = probe.archs_f(io.BytesIO(b))
        if not a: continue
        total += 1; k = "+".join(sorted(a)); hist[k] = hist.get(k, 0) + 1
        if KEY.match(name): keys.append({"path": p, "archs": a})
        if "x86_64" in a or "i386" in a: x86.append({"path": p, "archs": a})
    return {"macho_files": total, "arch_sets": dict(sorted(hist.items())), "files_not_decoded": undec, "files_indexed": len(vol.inode), "dyld_shared_caches": sorted(caches, key=lambda c: c["path"]), "key_binaries": sorted(keys, key=lambda k: k["path"]),
            "x86_or_i386_file_count": len(x86), "x86_or_i386_files_first": sorted(x86, key=lambda k: k["path"])[:limit]}


def scan(tag, out, runtimes=True):
    sys.path.insert(0, os.path.join(HERE, "..", "sdk"))
    import lazy_sdks as L, apfs_extract as A, pyfsapfs
    reg = L.Registry()
    raw = reg.get("manifests", tag).read(); digest = "sha256:" + hashlib.sha256(raw).hexdigest()
    disk = L.LazyDisk(reg.blob, json.loads(raw), 2)
    c = pyfsapfs.container(); c.open_file_object(A.Slice(disk, *A.gpt_container(disk)))
    vol = next(c.get_volume(i) for i in range(c.number_of_volumes) if c.get_volume(i).name == "Data")
    res = {"schema": "inix-441-v1", "image": "ghcr.io/cirruslabs/macos-tahoe-xcode:" + tag, "manifest": digest, "note": "headers only; nothing executed", "host_frameworks": {}, "runtimes": {}}
    xc = [e.name for e in vol.get_file_entry_by_path("/Applications").sub_file_entries if e.name.startswith("Xcode") and e.name.endswith(".app")]
    res["xcode_apps"] = xc
    for root, only in [("/Library/Developer/PrivateFrameworks", "CoreSimulator|SimulatorKit")] + [("/Applications/%s/Contents/%s" % (x, d), "CoreSimulator|SimulatorKit") for x in xc[:1] for d in ("Developer/Library/PrivateFrameworks", "SharedFrameworks")]:
        try: res["host_frameworks"][root] = scan_volume(vol, root, only)
        except Exception as ex: res["host_frameworks"][root] = {"error": repr(ex)}
    res["assets_listing"] = {}
    for d in vol.get_file_entry_by_path(ASSETS).sub_file_entries:
        if "SimulatorRuntime" not in d.name: continue
        for a in d.sub_file_entries:
            if not a.name.endswith(".asset"): continue
            rd = f"{ASSETS}/{d.name}/{a.name}/AssetData/Restore"
            res["assets_listing"][f"{d.name}/{a.name}"] = [{"name": f.name, "size": f.size} for f in vol.get_file_entry_by_path(rd).sub_file_entries]
            if not runtimes or not d.name.startswith("com_apple_MobileAsset_iOSSimulatorRuntime"): continue
            for f in vol.get_file_entry_by_path(rd).sub_file_entries:
                if not f.name.endswith(".dmg"): continue
                def read_at(o, n, f=f): f.seek_offset(o); return f.read_buffer(n)
                dmg = Dmg(read_at, f.size)
                info = {"dmg_size": f.size, "build_manifest_sha256": None}
                try:
                    info["build_manifest_sha256"] = hashlib.sha256(vol.get_file_entry_by_path(rd + "/BuildManifest.plist").read_buffer(1 << 20)).hexdigest()
                except Exception: pass
                off, sz = gpt_largest(dmg)
                sv = S.Vol(dmg, off); info["volumes"] = [sv.name]; info["incompat_features"] = hex(sv.incompat)
                try: info["scan"] = scan_sealed(sv)
                except Exception as ex: info["scan"] = {"error": repr(ex)}
                res["runtimes"][f"{d.name}/{a.name}"] = info
                print(json.dumps({k: (v if k != "scan" else {a: b for a, b in v.items() if a != "x86_or_i386_files_first"}) for k, v in info.items()}, default=str)[:1500], flush=True)
    res["layer_bytes_downloaded"] = reg.down
    json.dump(res, open(out, "w"), indent=1, sort_keys=True)


def self_test():
    raw, z, zero = os.urandom(1024), b"Z" * 1536, bytes(512)
    img = raw + zlib.compress(z); off_z = len(raw)
    def mish(base, chunks):
        h = b"mish" + struct.pack(">IQQQII", 1, base, 5, 0, 0, 0).ljust(196, b"\0")[:196] + struct.pack(">I", len(chunks))
        return h + b"".join(struct.pack(">IIQQQQ", *c) for c in chunks) + struct.pack(">IIQQQQ", 0xffffffff, 0, 5, 0, 0, 0)
    # raw (sectors 0..1), zlib (2..4), zero (5)
    chunks = [(1, 0, 0, 2, 0, 1024), (0x80000005, 0, 2, 3, off_z, len(img) - off_z), (0, 0, 5, 1, 0, 0)]
    pl = plistlib.dumps({"resource-fork": {"blkx": [{"Data": mish(0, chunks)}]}})
    koly = bytearray(512); koly[:4] = b"koly"; koly[216:232] = struct.pack(">QQ", len(img), len(pl))
    blob = img + pl + bytes(koly)
    d = Dmg(lambda o, n: blob[o:o + n], len(blob), keep=1)
    assert d.get_size() == 3072, d.get_size()
    d.seek(1000); assert d.read(30) == raw[1000:] + z[:6]
    d.seek(0, 2); d.seek(-512, 2); assert d.read() == zero
    # gap: drop the zlib chunk and check zero fill between chunks
    d.chunks, d.starts = [d.chunks[0], d.chunks[2]], [0, 5 * 512]; d.size = 3072
    d.seek(1020); assert d.read(8) == raw[1020:] + bytes(4)
    gpt = bytearray(1024 + 512); gpt[512:520] = b"EFI PART"; struct.pack_into("<QII", gpt, 512 + 72, 2, 2, 128)
    gpt[1024:1040] = b"\1" * 16; struct.pack_into("<QQ", gpt, 1024 + 32, 40, 79); gpt[1152:1168] = b"\2" * 16; struct.pack_into("<QQ", gpt, 1152 + 32, 80, 200)
    g = io.BytesIO(bytes(gpt).ljust(2048, b"\0")); g.get_size = lambda: 2048
    assert gpt_largest(g) == (80 * 512, 121 * 512), gpt_largest(g)
    ent = lambda ko, kl, vo, vl: struct.pack("<HHHH", ko, kl, vo, vl)
    nd = bytearray(BS_ := 4096); struct.pack_into("<HHI", nd, 32, 0x3, 0, 2); struct.pack_into("<HH", nd, 40, 0, 16); nd[56:72] = ent(0, 2, 3, 3) + ent(2, 2, 6, 3)
    nd[72:76] = b"abcd"; nd[BS_ - 40 - 6:BS_ - 40 - 3] = b"xyz"; nd[BS_ - 40 - 3:BS_ - 40] = b"uvw"
    assert S.node_entries(bytes(nd))[2] == [(b"ab", b"uvw"), (b"cd", b"xyz")], S.node_entries(bytes(nd))[2]
    xf = struct.pack("<HHBBH", 1, 16, 8, 0, 8) + struct.pack("<Q", 777)
    assert S.xfield(xf, 8) == struct.pack("<Q", 777) and S.xfield(xf, 9) is None
    try:
        import liblzfse  # noqa: F401  (only where pyliblzfse is installed)
        assert lzvn_decode(b"\xe5hello\x06" + bytes(7), 5) == b"hello"
    except ImportError: pass
    try: Dmg(lambda o, n: bytes(512), 512)
    except ValueError: pass
    else: raise AssertionError("bad UDIF accepted")
    print("runtime_slices self-test: 8 checks ok")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["--self-test"]: self_test()
    elif a[:1] == ["scan"] and len(a) in (3, 4): scan(a[1], a[2], a[3:] != ["--host-only"])
    else: sys.exit(__doc__)
