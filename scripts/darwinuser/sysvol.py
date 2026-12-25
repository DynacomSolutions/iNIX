#!/usr/bin/env python3
"""4.INIX-596: read single files of the sealed macOS system volume ("Macintosh HD") of the public Cirrus image, without a Mac or a whole disk image.

  python3 -I scripts/darwinuser/sysvol.py ls  PATH          # one directory
  python3 -I scripts/darwinuser/sysvol.py get PATH OUTFILE  # one file (decmpfs files are decoded)
  python3 -I scripts/darwinuser/sysvol.py many < LINES      # lines `ls<TAB>PATH`, `get<TAB>PATH<TAB>OUTFILE` `tree<TAB>PATH<TAB>OUTDIR[<TAB>SKIPSUFFIX...]`
                                                            # or `closure<TAB>EXE<TAB>ROOT` (EXE and the libraries it needs outside the shared cache)
                                                            # or `bundles<TAB>ROOT` (Info.plist of every framework in the cache), one session
SYSVOL_NAME=Data reads the Data volume (Xcode lives there) with the same key-range search, which is far quicker than libfsapfs over the lazy layer reader.

dxrun needs /usr/lib/dyld and /System/Library/CoreServices/SystemVersion.plist, which live on the sealed system volume, not in the cryptex that
dyldcache.py reads. libfsapfs does not find files on a sealed volume, so this searches the volume's B-trees directly (the record layout of
dyldcache.APFS), one key range at a time instead of loading the whole tree. Needs INIX_PYDEPS (lazy layer reader); INIX_LAYER_CACHE keeps the layers."""
import collections, os, struct, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(HERE, "..", "sdk"))
U = struct.unpack_from
# 10.INIX-906: bounds of the two caches of Vol. blk keeps at most BLK_CACHE_MAX metadata blocks (4 KiB each, so 128 MiB), least recently used
# out first. omap_get keeps at most OMAP_MEMO_MAX answers (a few hundred bytes each, tens of MiB). File data is never cached.
BLK_CACHE_MAX = 32768
OMAP_MEMO_MAX = 262144
# 13.INIX-905: extents() keeps at most EXT_MEMO_MAX answers (the plan of a batch asks for the extents of a file, and the read asks again).
EXT_MEMO_MAX = 65536

class Vol:
    """The B-trees of one APFS volume. 10.INIX-906: blk keeps up to BLK_CACHE_MAX (32768) metadata blocks and omap_get up to OMAP_MEMO_MAX (262144)
    answers, least recently used out first, so a path lookup does not load a layer again for a node it has read. The disk is read only, so a
    cached block or answer never goes stale."""
    def __init__(s, f, name="Macintosh HD"):
        s.f = f; s.bcache = collections.OrderedDict(); s.omemo = collections.OrderedDict(); s.ememo = collections.OrderedDict(); b0 = s.blk(0); assert b0[32:36] == b"NXSB"; s.bs = U("<I", b0, 36)[0]
        best = max((U("<Q", b, 16)[0], b) for b in (s.blk(U("<Q", b0, 112)[0] + i) for i in range(U("<I", b0, 104)[0])) if b[32:36] == b"NXSB")
        s.nx = best[1]; s.cmap = U("<Q", s.nx, 160)[0]
        for k in range(100):
            oid = U("<Q", s.nx, 184 + 8 * k)[0]
            if not oid: continue
            v = s.blk(s.omap_get(s.cmap, oid))
            if v[32:36] == b"APSB" and (name is None or v[704:704 + 256].split(b"\0")[0].decode() == name): s.vsb = v; break
        else: raise KeyError(name)
        s.vomap = U("<Q", s.vsb, 128)[0]; s.root = U("<Q", s.vsb, 136)[0]; s.fext = U("<Q", s.vsb, 1032)[0]
        s.sealed = bool(U("<Q", s.vsb, 56)[0] & 0x20)  # APFS_INCOMPAT_SEALED_VOLUME
    def blk(s, n):
        """One metadata block (superblock, omap or B-tree node), from the cache when it is there. read_stream reads file data with s.f directly."""
        c = s.bcache; b = c.get(n)
        if b is not None: c.move_to_end(n); return b
        s.f.seek(n * 4096); b = s.f.read(4096); c[n] = b
        while len(c) > BLK_CACHE_MAX: c.popitem(last=False)
        return b
    def node(s, b):
        fl, lvl, nk = U("<HHI", b, 32); to, tl = U("<HH", b, 40); end = 4096 - (40 if fl & 1 else 0); ks = 56 + to + tl; out = []
        for i in range(nk):
            if fl & 4: ko, vo = U("<HH", b, 56 + to + 4 * i); out.append((ks + ko, 16, end - vo, 16))
            else: ko, kl, vo, vl = U("<HHHH", b, 56 + to + 8 * i); out.append((ks + ko, kl, end - vo, vl))
        return lvl, out
    def omap_get(s, omap, oid):
        k = (omap, oid); m = s.omemo
        if k in m: m.move_to_end(k); return m[k]
        r = s.omap_walk(omap, oid); m[k] = r
        while len(m) > OMAP_MEMO_MAX: m.popitem(last=False)
        return r
    def omap_walk(s, omap, oid):
        b = s.blk(U("<Q", s.blk(omap), 48)[0])
        while True:
            lvl, ents = s.node(b); best = None
            for ko, kl, vo, vl in ents:
                o, x = U("<QQ", b, ko)
                if lvl == 0 and o == oid: best = U("<IIQ", b, vo)[2] if best is None or True else best
                if lvl and o <= oid: best = U("<Q", b, vo)[0]
            if lvl == 0:
                if best is None: raise KeyError(hex(oid))
                return best
            b = s.blk(best)
    def search(s, root, key, kf, virtual):
        """All leaf records whose kf(keybytes) == key; kf gives a sortable tuple."""
        out = []
        def walk(oid):
            b = s.blk(s.omap_get(s.vomap, oid) if virtual else oid); lvl, ents = s.node(b)
            if not lvl:
                for ko, kl, vo, vl in ents:
                    if kf(b[ko:ko + kl]) == key: out.append((b[ko:ko + kl], b[vo:vo + vl]))
                return
            ks = [kf(b[ko:ko + kl]) for ko, kl, vo, vl in ents]
            for j, (ko, kl, vo, vl) in enumerate(ents):
                if ks[j] > key: break
                if j + 1 < len(ents) and ks[j + 1] < key: continue
                c = U("<Q", b, vo)[0]
                walk(c + (root if virtual and s.sealed else 0))
        walk(root); return out
    def fs(s, oid, typ):
        kf = lambda k: (U("<Q", k, 0)[0] & (1 << 60) - 1, U("<Q", k, 0)[0] >> 60)
        return s.search(s.root, (oid, typ), kf, True)
    def children(s, i): return {k[12:12 + (U("<I", k, 8)[0] & 0x3ff) - 1].decode(): U("<Q", v, 0)[0] for k, v in s.fs(i, 9)}
    def entries(s, i): return {k[12:12 + (U("<I", k, 8)[0] & 0x3ff) - 1].decode(): (U("<Q", v, 0)[0], U("<H", v, 16)[0] & 15) for k, v in s.fs(i, 9)}
    def lookup(s, path):
        i = 2
        for p in path.strip("/").split("/"):
            if p: i = s.children(i)[p]
        return i
    def xattrs(s, i): return {k[10:10 + U("<H", k, 8)[0] - 1].decode(): v for k, v in s.fs(i, 4)}
    def extents(s, sid):
        m = s.ememo
        if sid in m: m.move_to_end(sid); return m[sid]
        r = s.extents_walk(sid); m[sid] = r
        while len(m) > EXT_MEMO_MAX: m.popitem(last=False)
        return r
    def extents_walk(s, sid):
        if s.fext:
            r = s.search(s.fext, sid, lambda k: U("<Q", k, 0)[0], False)
            return sorted((U("<Q", k, 8)[0], U("<Q", v, 0)[0] & (1 << 56) - 1, U("<Q", v, 8)[0]) for k, v in r)
        r = s.fs(sid, 8)
        return sorted((U("<Q", k, 8)[0], U("<Q", v, 0)[0] & (1 << 56) - 1, U("<Q", v, 8)[0]) for k, v in r)
    def read_stream(s, sid, size, ext=None):
        out = bytearray()
        for la, ln, pa in (ext[sid] if ext and sid in ext else s.extents(sid)):
            out += b"\0" * (la - len(out)); s.f.seek(pa * 4096); out += s.f.read(ln)
        return bytes(out[:size])
    def meta(s, i):
        """13.INIX-905: (inode record, the decmpfs and resource fork xattrs) of inode i, the metadata get() reads, for a plan that asks first and reads later."""
        xa = s.xattrs(i); return s.fs(i, 3)[0][1], {k: v for k, v in xa.items() if k in ("com.apple.decmpfs", "com.apple.ResourceFork")}
    def dstream(s, ino):
        """(stream id, size) of a plain file's data, from its inode record (the dstream xfield)."""
        sid, size = U("<Q", ino, 8)[0], None
        nx, used = U("<HH", ino, 92); p = 96; types = []
        for k in range(nx): types.append(U("<BBH", ino, p + 4 * k))
        p += 4 * nx
        for t, fl, sz in types:
            if t == 8: size = U("<Q", ino, p)[0]
            p += (sz + 7) & ~7
        return sid, size or 0
    def data_key(s, ino, xa, ext=None):
        """13.INIX-905: the lowest physical block that get() reads with s.f for this file, or None when the content is all in the metadata
        (an empty file, or data inline in the decmpfs xattr). Disk layers are contiguous ranges of blocks, so reads in key order load each layer once.
        ext: a dict that receives the extent list of each stream, so that get(..., ext) reads without the extent memo."""
        sids = []
        def stream(v):
            fl, dl = U("<HH", v, 0)
            if not fl & 2: sids.append(U("<Q", v, 4)[0])
        if "com.apple.decmpfs" in xa:
            v = xa["com.apple.decmpfs"]; stream(v)
            if U("<H", v, 0)[0] & 2:
                h = v[4:4 + U("<H", v, 2)[0]]; magic, typ, size = U("<4sIQ", h)
                if typ in (1, 3, 7, 9, 11, 13) and len(h) > 16: return None
            if "com.apple.ResourceFork" in xa: stream(xa["com.apple.ResourceFork"])
        else:
            sid, size = s.dstream(ino)
            if size: sids.append(sid)
        pas = []
        for sid in sids:
            e = s.extents(sid)
            if ext is not None: ext[sid] = e
            pas += [pa for la, ln, pa in e]
        return min(pas) if pas else None
    def get(s, path, i=None, meta=None, ext=None):
        import dyldcache as C, apfs_extract as A
        i = i or s.lookup(path); ino, xa = meta or (s.fs(i, 3)[0][1], s.xattrs(i))
        def xval(v):
            fl, dl = U("<HH", v, 0)
            if fl & 2: return v[4:4 + dl]
            sid, sz = U("<QQ", v, 4); return s.read_stream(sid, sz, ext)
        if "com.apple.decmpfs" in xa:
            h = xval(xa["com.apple.decmpfs"]); magic, typ, size = U("<4sIQ", h); assert magic == b"fpmc"
            if typ in (1, 3, 7, 9, 11, 13) and len(h) > 16:  # inline: 1 and 9 raw, 3 zlib, 7 LZVN, 11 LZFSE, 13 LZBITMAP
                d = h[16:]
                # 10.INIX-711: a type 9 xattr holds one marker byte (0xcc seen) before the raw bytes; taking d[:size] kept the marker and cut the
                # last byte (ContainerManagerCommon's Container.User.Data.plist: containermanagerd then failed every query with INVALID_CONFIG_FILE)
                if typ == 9 and len(d) == size + 1: return d[1:]
                if typ in (1, 9): return d[:size]
                if typ == 3: return A._blk(3, d, size)
                if d[:1] in (b"\xff", b"\x06"): return d[1:]
                if typ == 7: return lzvn(d, size)
                return C.zbm_decompress(d) if typ == 13 else A._blk(typ, d, size)
            rf = xval(xa["com.apple.ResourceFork"]); out = []
            if typ == 4:  # zlib in a resource fork
                import zlib; base = U(">I", rf, 0)[0]; n = U("<I", rf, base + 4)[0]
                for k in range(n):
                    o, l = U("<II", rf, base + 8 + 8 * k); c = rf[base + 4 + o:base + 4 + o + l]; out.append(c[1:] if c[:1] == b"\xff" else zlib.decompress(c))
                return b"".join(out)
            nch = -(-size // 65536); offs = U("<%dI" % (nch + 1), rf, 0)
            for k in range(nch):
                c = rf[offs[k]:offs[k + 1]]; n = min(65536, size - k * 65536)
                if typ == 10: out.append(c)
                elif typ == 14: out.append(c[1:] if c[:1] == b"\xff" else C.zbm_decompress(c))
                elif typ in (8, 12) and c[:1] == b"\x06": out.append(c[1:])
                elif typ == 8: out.append(lzvn(c, n))
                else: out.append(A._blk(typ, c, n))
            return b"".join(out)
        if os.environ.get("SYSVOL_DEBUG"): print("inode", path, ino.hex(), sorted(xa), flush=True)
        sid, size = s.dstream(ino)  # dstream xfield: size of the data
        return s.read_stream(sid, size, ext)

def lzvn(src, n):
    """A raw LZVN block (decmpfs type 8), decoded from the opcode format as the lzfse reference decoder (BSD 3-clause) documents it."""
    out = bytearray(); i = 0; d = 0
    while len(out) < n:
        op = src[i]; L = M = 0
        if op == 0x06: break
        if op in (0x0e, 0x16): i += 1; continue
        if 0x70 <= op <= 0x7f or 0xd0 <= op <= 0xdf or op in (0x1e, 0x26, 0x2e, 0x36, 0x3e): raise ValueError("bad LZVN opcode %#x" % op)
        if 0xa0 <= op <= 0xbf: L = (op >> 3) & 3; M = ((op & 7) << 2 | (src[i + 1] & 3)) + 3; d = (src[i + 1] >> 2) | src[i + 2] << 6; i += 3
        elif op == 0xe0: L = src[i + 1] + 16; i += 2
        elif 0xe1 <= op <= 0xef: L = op & 15; i += 1
        elif op == 0xf0: M = src[i + 1] + 16; i += 2
        elif op >= 0xf1: M = op & 15; i += 1
        elif op & 7 == 6: L = op >> 6; M = ((op >> 3) & 7) + 3; i += 1
        elif op & 7 == 7: L = op >> 6; M = ((op >> 3) & 7) + 3; d = src[i + 1] | src[i + 2] << 8; i += 3
        else: L = op >> 6; M = ((op >> 3) & 7) + 3; d = (op & 7) << 8 | src[i + 1]; i += 2
        out += src[i:i + L]; i += L
        for _ in range(M): out.append(out[-d])
    return bytes(out[:n])

def layer_keep(layer_bytes, env=os.environ, cgroup_root="/sys/fs/cgroup", proc_cgroup="/proc/self/cgroup"):
    """10.INIX-891: how many decoded layers LazyDisk keeps. SYSVOL_KEEP wins. Else half the smallest cgroup memory limit (memory.high or
    memory.max of this cgroup or an ancestor) divided by the layer size, from 4 to 48. A kept layer is up to 512 MiB, and 48 of them
    under an 8 GiB MemoryHigh made the kernel throttle the process (one layer load took 2230 s)."""
    if env.get("SYSVOL_KEEP"): return int(env["SYSVOL_KEEP"])
    limit = where = None
    try:
        rel = next(l.strip()[3:] for l in open(proc_cgroup) if l.startswith("0::"))
        parts = [x for x in rel.split("/") if x]
        for n in range(len(parts), -1, -1):
            d = os.path.join(cgroup_root, *parts[:n])
            for name in ("memory.high", "memory.max"):
                try: v = open(os.path.join(d, name)).read().strip()
                except OSError: continue
                if v.isdigit() and (limit is None or int(v) < limit): limit, where = int(v), os.path.join(d, name)
    except (OSError, StopIteration): pass
    if limit is None:
        print("sysvol: keeping 48 decoded layers (no cgroup memory limit)", file=sys.stderr, flush=True)
        return 48
    keep = max(4, min(48, int(limit * 0.5 // layer_bytes)))
    print(f"sysvol: keeping {keep} decoded layers (limit {limit >> 20} MiB from {where})", file=sys.stderr, flush=True)
    return keep

def _progress_disk():
    import lazy_sdks as L
    class ProgressDisk(L.LazyDisk):
        """10.INIX-891: one stderr line per decoded layer load, so that stallbound.py sees progress during long silent work."""
        def layer(self, i):
            n = self.loads; d = super().layer(i)
            if self.loads != n: print(f"sysvol: layer {i} loaded ({self.loads} loads)", file=sys.stderr, flush=True)
            return d
    return ProgressDisk

def ProgressDisk(*a, **k): return _progress_disk()(*a, **k)

def open_vol(name=None):
    import lazy_sdks as L, apfs_extract as A
    # 9.INIX-643: DXROOT_PIN=xcode-27.1-cirrus reads the 27.1 image (same macOS, cryptex A19FE379, as 27.0; Xcode_27.1.app on its Data volume)
    L.PIN = L.xcode_images.PINS[os.environ.get("DXROOT_PIN", "xcode-27-cirrus")]
    import source_cache; source_cache.install(L)  # 13.INIX-905: layer blobs from our registry when it has them (a no-op unless the recipe sets INIX_SOURCE_CACHE_ORAS)
    reg = L.Registry(); man = reg.manifest()
    layer_bytes = max(int(l["annotations"]["org.cirruslabs.tart.uncompressed-size"]) for l in man["layers"] if l["mediaType"].endswith("disk.v2"))
    disk = ProgressDisk(reg.blob, man, layer_keep(layer_bytes))
    return Vol(A.Slice(disk, *A.gpt_container(disk)), name or os.environ.get("SYSVOL_NAME", "Macintosh HD")), reg

def tree(v, src, dst, skip=()):
    """Copy a directory: regular files, symbolic links and the executable bits. A file that exists is kept without a size check, so a stopped run
    resumes: a file is written as NAME.part and renamed, so a stop leaves only a .part file, which the next run overwrites.
    13.INIX-905: this is a batch of one tree (see batch)."""
    return batch(v, [("tree", src, dst, tuple(skip))], strict=True)[0]

def batch(v, items, strict=False):
    """13.INIX-905: fetch several `tree` and `get` items so that each disk layer is decoded once. items: ("tree", SRC, DST, SKIP) or ("get", PATH, OUTFILE).
    Plan first: walk every directory (metadata only), make the directories and links, and write each file whose content is in the metadata. A file
    that needs disk data is queued with the lowest physical block it reads. Then read the queue in block order: a layer is one contiguous range of
    blocks, so each layer is decoded once however the files lie in the directories (name order made a 33-layer tree load 69 layers with a 16 layer cache).
    The files are the same as with one item at a time, written in a different order. Returns the file count of each item (a get counts 1, not found 0).
    The caller keeps two items whose destinations overlap in different batches (many() does). A destination is compared as os.path.normpath(os.path.abspath(path)).
    One difference remains, for a KeyError while the data is read (a damaged file, not a missing path): one item at a time keeps the files that come before
    the failing file in directory order, and batch() keeps the files that come before it in block order. The failing item is reported ("not found") and its
    remaining files are not written in both cases. An error while the directories are walked (a KeyError for a damaged directory, or an OSError) writes the planned files first, as one item at a time has.
    strict: a missing path raises KeyError (closure() needs that) and the ">>" line is left out."""
    import time
    st = [{"n": 0, "b": 0, "dead": False, "failed": False, "t0": time.time()} for _ in items]; seen = set(); queue = []; cnt = [0]; planned = [0]
    norm = lambda p: os.path.normpath(os.path.abspath(p))
    sub = lambda kp, name: kp.rstrip("/") + "/" + name
    def emit(k, d, d2, mode, tail):
        if items[k][0] == "tree":
            with open(d2 + ".part", "wb") as f: f.write(d)
            os.rename(d2 + ".part", d2); os.chmod(d2, 0o755 if mode & 0o111 else 0o644)
        else:
            os.makedirs(os.path.dirname(os.path.abspath(d2)), exist_ok=True); open(d2, "wb").write(d)
            os.chmod(d2, 0o755 if mode & 0o111 else 0o644); print(len(d), "bytes", flush=True)
        st[k]["n"] += 1; st[k]["b"] += len(d); cnt[0] += 1
        if cnt[0] % 500 == 0: print(cnt[0], "files", sum(x["b"] for x in st), "bytes", tail[-60:], flush=True)
    def plan(k, c, s2, d2, tail):
        planned[0] += 1
        if planned[0] % 1000 == 0: print("plan", planned[0], "files", tail[-60:], flush=True)  # stallbound.py counts any output as progress
        ext = {}  # the extent lists of this file, kept in its queue entry (no need for the extent memo, which holds a limited number of files)
        if hasattr(v, "data_key"): ino, xa = v.meta(c); key = v.data_key(ino, xa, ext)
        else: ino, xa, key = v.fs(c, 3)[0][1], None, None  # a stand-in volume (a self-test) with get() and fs() only: no order, read at once
        mode = U("<H", ino, 80)[0]
        if key is None: emit(k, v.get(s2, c, (ino, xa)) if xa is not None else v.get(s2, c), d2, mode, tail)
        else: queue.append((key, k, c, s2, d2, mode, ino, xa, ext))
    def drain():
        queue.sort(key=lambda q: q[0])  # block order; the sort is stable, so files with one key keep the directory order
        for key, k, c, s2, d2, mode, ino, xa, ext in queue:
            if st[k]["dead"]: continue
            try: emit(k, v.get(s2, c, (ino, xa), ext), d2, mode, s2)
            except KeyError as e:
                if strict: raise
                print("not found", e, flush=True); st[k]["dead"] = st[k]["failed"] = True
    try:
        for k, it in enumerate(items):
            if not strict: print(">>", *it, flush=True)
            try:
                if it[0] == "get":
                    i = v.lookup(it[1]); seen.add(norm(it[2])); plan(k, i, it[1], it[2], it[1]); continue  # seen only after the lookup, as a missing path writes nothing
                stack = [(v.lookup(it[1]), it[1], it[2], norm(it[2]))]
                while stack:
                    i, sp, dp, kp = stack.pop(); os.makedirs(dp, exist_ok=True)
                    for name, (c, t) in sorted(v.entries(i).items()):
                        s2, d2, k2 = sp + "/" + name, dp + "/" + name, sub(kp, name)
                        if any(name.endswith(x) for x in it[3]): continue
                        if t == 4: stack.append((c, s2, d2, k2)); continue
                        if t == 10:
                            if not os.path.lexists(d2): os.symlink(v.xattrs(c)["com.apple.fs.symlink"][4:].split(b"\0")[0].decode(), d2)
                            continue
                        if t != 8 or k2 in seen or os.path.exists(d2): continue
                        seen.add(k2); plan(k, c, s2, d2, sp)
            except KeyError as e:
                if strict: raise
                print("not found", e, flush=True); st[k]["failed"] = True  # the files planned before the error are still read, as one item at a time writes them
    except Exception:
        # an error other than a missing path (a folder that cannot be made) ends the run: one line at a time has written the files of the earlier
        # lines and the files of this line before the error, so write the planned files first, then raise the first error
        try: drain()
        except Exception: pass
        raise
    drain()
    for k, it in enumerate(items):
        if it[0] == "tree" and not st[k]["failed"]: print("tree", it[1], st[k]["n"], "files", st[k]["b"], "bytes", flush=True)
    return [st[k]["n"] for k in range(len(items))]

def macho_deps(d):
    """LC_LOAD_DYLIB-like names and LC_RPATH entries of the arm64 slice (arm64e or arm64) of a Mach-O file."""
    off = 0
    if U("<I", d, 0)[0] == 0xbebafeca:
        sl = [U(">5I", d, 8 + 20 * k) for k in range(U(">I", d, 4)[0])]
        off = next((o for ct, cst, o, sz, al in sl if ct == 0x100000c and cst & 0xff == 2), None)
        off = off if off is not None else next(o for ct, cst, o, sz, al in sl if ct == 0x100000c)
    if U("<I", d, off)[0] != 0xfeedfacf: return [], []
    libs, rpaths, p = [], [], off + 32
    for k in range(U("<I", d, off + 16)[0]):
        c, sz = U("<II", d, p); no = U("<I", d, p + 8)[0]; name = d[p + no:p + sz].split(b"\0")[0].decode()
        if c in (0xc, 0x80000018, 0x80000023, 0x8000001f): libs.append(name)
        elif c == 0x8000001c: rpaths.append(name)
        p += sz
    return libs, rpaths

def closure(v, exe, root, skip=(".dSYM", "Headers", "Modules", "Frameworks", "PlugIns", "XPCServices", "_CodeSignature")):
    """Fetch a Darwin program and every dynamic library it needs that is not in the dyld shared cache (paths outside /usr/lib and
    /System), with each framework's bundle directory (Resources, Info.plist) but not its nested frameworks unless they are needed."""
    import time
    todo, seen, exe_rp = [(exe, exe)], set(), []
    while todo:
        path, ldr = todo.pop()
        if path in seen: continue
        seen.add(path); dst = root + path; t0 = time.time()
        # 10.INIX-906: a file or link already in the root is read from the root, with no volume lookup (a resume would otherwise load layers for it)
        if os.path.islink(dst): todo.append((os.path.normpath(os.path.join(os.path.dirname(path), os.readlink(dst))), ldr)); continue
        if not os.path.isfile(dst):
            i = v.lookup(path)
            if U("<H", v.fs(i, 3)[0][1], 80)[0] & 0o170000 == 0o120000:  # a symbolic link: make it, then follow it
                tgt = v.xattrs(i)["com.apple.fs.symlink"][4:].split(b"\0")[0].decode()
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                if not os.path.lexists(dst): os.symlink(tgt, dst)
                todo.append((os.path.normpath(os.path.join(os.path.dirname(path), tgt)), ldr)); continue
            if os.path.isdir(dst): print("closure", path, "directory (a link target; fetch its files with a tree line)", flush=True); continue   # 10.INIX-723
            d = v.get(path); os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst + ".part", "wb") as f: f.write(d)  # a stop leaves NAME.part, never a short file that a resume would keep
            os.rename(dst + ".part", dst); os.chmod(dst, 0o755)
        d = open(dst, "rb").read(); print("closure", path, len(d), "bytes %.1fs" % (time.time() - t0), flush=True)
        if ".framework/Versions/" in path:  # the bundle's standard links, which bundle and plug-in lookups go through
            fw, rest = path.split(".framework/Versions/", 1); fw = root + fw + ".framework"; ver = rest.split("/")[0]
            for ln, tgt in (("Versions/Current", ver), (os.path.basename(path), "Versions/Current/" + os.path.basename(path)), ("Resources", "Versions/Current/Resources")):
                if not os.path.lexists(fw + "/" + ln): os.symlink(tgt, fw + "/" + ln)
        if ".framework/" in path:  # Versions/A/Resources holds Info.plist and the bundle's resources
            try: tree(v, os.path.dirname(path) + "/Resources", root + os.path.dirname(path) + "/Resources", skip)
            except KeyError: pass
        if not d: print("closure empty", path, flush=True); continue
        libs, rpaths = macho_deps(d)
        if path == exe: exe_rp = rpaths
        # dyld searches the run paths of every image on the load chain; the main program's are the ones that matter here
        rp = [r.replace("@executable_path", os.path.dirname(exe)).replace("@loader_path", os.path.dirname(path)) for r in rpaths + exe_rp]
        for lib in libs:
            if lib.startswith("/usr/lib/") or lib.startswith("/System/"):
                # in the shared cache, except what Xcode installs under /Library/Apple (dyld looks there too), e.g. MobileDevice
                if not os.path.lexists(root + "/Library/Apple" + lib):  # 10.INIX-906: already fetched, so it is on the volume
                    try: v.lookup("/Library/Apple" + lib)
                    except KeyError: continue
                # the sealed volume links /System/Library/PrivateFrameworks/X.framework to ../../../Library/Apple/...; do the same
                link = lib[:lib.index(".framework/") + 10] if ".framework/" in lib else lib
                os.makedirs(os.path.dirname(root + link), exist_ok=True)
                if not os.path.lexists(root + link): os.symlink(os.path.relpath(root + "/Library/Apple" + link, os.path.dirname(root + link)), root + link)
                todo.append(("/Library/Apple" + lib, path)); continue
            cands = [lib.replace("@executable_path", os.path.dirname(exe)).replace("@loader_path", os.path.dirname(path))]
            if lib.startswith("@rpath/"): cands = [r + lib[6:] for r in rp + [os.path.dirname(exe)]]
            for c in cands:
                raw, c = c, os.path.normpath(c)
                if not os.path.lexists(root + c):  # 10.INIX-906: already in the root, so it is on the volume
                    try: v.lookup(c)
                    except KeyError: continue
                # dyld does not normalise `X/../lib.dylib`: the directory X has to exist (the Swift compiler libraries use such run paths)
                parts = raw.split("/")
                for k, part in enumerate(parts):
                    if part == ".." and k: os.makedirs(root + os.path.normpath("/".join(parts[:k])), exist_ok=True)
                todo.append((c, path)); break
            else: print("closure missing", lib, "from", path, flush=True)
    print("closure", exe, len(seen), "images", flush=True)

def bundles(v, root):
    """The bundle directories of the frameworks in the dyld shared cache: Info.plist and the standard links, without the binaries (they are in the cache).
    NSBundle and CFBundle find a framework by its directory and Info.plist; without them a lookup by identifier is nil (ibtool, ictool: DVTFoundation then
    localises a string of a nil bundle and crashes). The image paths come from the cache's .map file. A link on the sealed volume is made as a link."""
    import re
    names = sorted(set(re.findall(r"^(/\S.*\.(?:framework|bundle))/", open(root + "/System/Library/dyld/dyld_shared_cache_arm64e.map").read(), re.M)))
    got = 0
    for fw in names:
        try: i = v.lookup(fw)
        except KeyError: continue
        dst = root + fw
        if U("<H", v.fs(i, 3)[0][1], 80)[0] & 0o170000 == 0o120000:
            tgt = v.xattrs(i)["com.apple.fs.symlink"][4:].split(b"\0")[0].decode()
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            if not os.path.lexists(dst): os.symlink(tgt, dst)
            continue
        for sub in ("Versions/A/Resources", "Versions/C/Resources", "Resources", "Contents"):
            try: d = v.get(fw + "/" + sub + "/Info.plist")
            except KeyError: continue
            os.makedirs(dst + "/" + sub, exist_ok=True); open(dst + "/" + sub + "/Info.plist", "wb").write(d); got += 1
            if sub.startswith("Versions/"):
                ver, base = sub.split("/")[1], os.path.basename(fw).rsplit(".", 1)[0]
                for ln, tgt in (("Versions/Current", ver), (base, "Versions/Current/" + base), ("Resources", "Versions/Current/Resources")):
                    if not os.path.lexists(dst + "/" + ln): os.symlink(tgt, dst + "/" + ln)
                # 14.INIX-814: an umbrella framework (ApplicationServices) keeps its sub-frameworks under Versions/X/Frameworks and links them as Frameworks;
                # WebKit's dlopen of ApplicationServices.framework/Frameworks/ATS.framework/... (libFontRegistry) traps without it
                if any(n.startswith(fw + "/Versions/" + ver + "/Frameworks/") for n in names) and not os.path.lexists(dst + "/Frameworks"):
                    os.makedirs(dst + "/Versions/" + ver + "/Frameworks", exist_ok=True); os.symlink("Versions/Current/Frameworks", dst + "/Frameworks")
            break
    print("bundles", len(names), "in the cache map,", got, "Info.plist files", flush=True)

def run(v, w):
    print(">>", *w, flush=True)
    try:
        if w[0] == "tree": tree(v, w[1], w[2], tuple(w[3:]))
        elif w[0] == "closure": closure(v, w[1], w[2])
        elif w[0] == "bundles": bundles(v, w[1])
        elif w[0] == "readlink": print(v.xattrs(v.lookup(w[1]))["com.apple.fs.symlink"][4:].split(b"\0")[0].decode())
        elif w[0] == "ls":
            for n, i in sorted(v.children(v.lookup(w[1])).items()): print(n)
        else:
            # 10.INIX-753: the executable bits come from the image, as tree() copies them (a program fetched with get, such as securityd, must
            # stay runnable: dxrun's spawn refuses a file without them)
            d = v.get(w[1]); os.makedirs(os.path.dirname(os.path.abspath(w[2])), exist_ok=True); open(w[2], "wb").write(d)
            os.chmod(w[2], 0o755 if U("<H", v.fs(v.lookup(w[1]), 3)[0][1], 80)[0] & 0o111 else 0o644); print(len(d), "bytes")
    except KeyError as e: print("not found", e)

def many(v, lines):
    """13.INIX-905: run the lines of `many`. A run of tree and get lines is one batch (each layer decoded once). Any other line ends the batch, and so
    does a tree or get line whose destination overlaps the destination of a line in the batch (the same path, or one inside the other, in either
    direction), so that the last writer is the same as with one line at a time. Destinations are compared as os.path.normpath(os.path.abspath(path))."""
    pend, dests = [], []
    def flush():
        if pend: batch(v, list(pend))
        pend.clear(); dests.clear()
    def overlap(a, b): return a == b or a.startswith(b.rstrip("/") + "/") or b.startswith(a.rstrip("/") + "/")
    for ln in lines:
        w = ln.rstrip("\n").split("\t")
        if len(w) < 2: continue
        if w[0] == "tree" and len(w) >= 3: it = ("tree", w[1], w[2], tuple(w[3:]))
        elif w[0] == "get" and len(w) >= 3: it = ("get", w[1], w[2])
        else: flush(); run(v, w); continue
        d = os.path.normpath(os.path.abspath(it[2]))
        if any(overlap(d, e) for e in dests): flush()
        pend.append(it); dests.append(d)
    flush()

def main(a):
    v, reg = open_vol()
    if a == ["many"]: many(v, sys.stdin)
    elif len(a) in (2, 3): run(v, a)
    else: sys.exit(__doc__)
    print("downloaded", reg.down, file=sys.stderr)
if __name__ == "__main__": main(sys.argv[1:])
