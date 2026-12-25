"""INIX-441: minimal read-only APFS reader for sealed volumes (header-less, hashed B-tree nodes), which libfsapfs cannot open.

Walks the volume object map and file-system tree of one APFS volume to build a path index (inodes, directory records, extents, decmpfs xattrs) and
reads the first bytes of a file. Enough for Mach-O header scans; not a general APFS driver (no encryption, snapshots, sibling links or sparse files).
`dev` is a file object with seek/read; `base` is the byte offset of the APFS container in it.
"""
import struct

BS = 4096
INODE, XATTR, FILE_EXTENT, DIR_REC = 3, 4, 8, 9
UF_COMPRESSED = 0x20


def node_entries(b, root_override=None):
    """(level, flags, [(key bytes, value bytes)]) of one B-tree node block. Fixed-size omap entries use 16-byte keys and 16 (leaf) or 8 byte values."""
    flags, level, n = struct.unpack_from("<HHI", b, 32)
    toc_off, toc_len = struct.unpack_from("<HH", b, 40)
    ks, end = 56 + toc_off + toc_len, BS - (40 if flags & 1 else 0)
    out = []
    for i in range(n):
        if flags & 4:
            ko, vo = struct.unpack_from("<HH", b, 56 + toc_off + 4 * i)
            kl, vl = 16, (16 if flags & 2 else 8)
        else:
            ko, kl, vo, vl = struct.unpack_from("<HHHH", b, 56 + toc_off + 8 * i)
        out.append((b[ks + ko:ks + ko + kl], b[end - vo:end - vo + vl] if vo != 0xFFFF else b""))
    return level, flags, out


def xfield(blob, want):
    """Value bytes of extended field type `want` in an inode or dir-record xfield blob, or None."""
    if len(blob) < 4: return None
    n, _ = struct.unpack_from("<HH", blob, 0)
    pos = 4 + 4 * n
    for i in range(n):
        t, _, sz = struct.unpack_from("<BBH", blob, 4 + 4 * i)
        if t == want: return blob[pos:pos + sz]
        pos += (sz + 7) & ~7
    return None


class Vol:
    def __init__(self, dev, base):
        self.dev, self.base = dev, base
        sb = self.blk(0)
        assert sb[32:36] == b"NXSB", "not an APFS container"
        omap = self.blk(struct.unpack_from("<Q", sb, 160)[0])
        self.cmap = struct.unpack_from("<Q", omap, 48)[0]
        fs_oid = struct.unpack_from("<4Q", sb, 184)[0]
        (_, self.xid), pa = self.omap(self.cmap, fs_oid, 1 << 62)
        v = self.blk(pa)
        assert v[32:36] == b"APSB", "not a volume superblock"
        self.name = v[704:960].split(b"\0")[0].decode()
        self.incompat = struct.unpack_from("<Q", v, 56)[0]
        o = struct.unpack_from("<QQ", v, 128)
        self.vmap = struct.unpack_from("<Q", self.blk(o[0]), 48)[0]
        self.root = o[1]
        self.fext = struct.unpack_from("<Q", v, 1032)[0] if self.incompat & 0x20 else 0

    def blk(self, n):
        self.dev.seek(self.base + n * BS)
        return self.dev.read(BS)

    def omap(self, tree, oid, maxxid):
        """((oid, xid), paddr) of the newest mapping of oid with xid <= maxxid."""
        b = self.blk(tree)
        while True:
            level, _, es = node_entries(b)
            best = None
            for k, v in es:
                o, x = struct.unpack_from("<QQ", k)
                if o <= oid and (o < oid or x <= maxxid) and (best is None or (o, x) > best[0]): best = ((o, x), v)
            if best is None: raise KeyError(oid)
            if level == 0:
                if best[0][0] != oid: raise KeyError(oid)
                return best[0], struct.unpack_from("<Q", best[1], 8)[0]
            b = self.blk(struct.unpack_from("<Q", best[1])[0])

    def leaves(self, root, resolve=True):
        """All (key, value) leaf entries of a tree, in order. The file-system tree is addressed by virtual oid through the volume object map; in a
        sealed volume the child pointers of its hashed index nodes are offsets from the root oid (found by experiment, not documented). The extent
        tree (resolve=False) holds plain physical block numbers."""
        def go(blkno):
            level, _, es = node_entries(self.blk(blkno))
            for k, v in es:
                if level == 0: yield k, v
                else:
                    c = struct.unpack_from("<Q", v)[0]
                    yield from go(self.omap(self.vmap, root + c, self.xid)[1] if resolve else c)
        yield from go(self.omap(self.vmap, root, self.xid)[1] if resolve else root)

    def index(self):
        """Walk the file-system tree: self.kids[parent][name] = id, self.inode[id] = (mode, bsd_flags, private_id, size), extents by id, decmpfs xattrs."""
        self.kids, self.inode, self.ext, self.xa = {}, {}, {}, {}
        for k, v in self.leaves(self.root):
            kid = struct.unpack_from("<Q", k)[0]; oid, t = kid & 0x0FFFFFFFFFFFFFFF, kid >> 60
            if t == DIR_REC:
                ln = struct.unpack_from("<I", k, 8)[0] & 0x3FF
                self.kids.setdefault(oid, {})[k[12:12 + ln].split(b"\0")[0].decode("utf-8", "replace")] = struct.unpack_from("<Q", v)[0]
            elif t == INODE:
                ds = xfield(v[92:], 8)
                self.inode[oid] = (struct.unpack_from("<H", v, 80)[0], struct.unpack_from("<I", v, 68)[0], struct.unpack_from("<Q", v, 8)[0], struct.unpack_from("<Q", ds)[0] if ds else 0)
            elif t == FILE_EXTENT:
                self.ext.setdefault(oid, []).append((struct.unpack_from("<Q", k, 8)[0], struct.unpack_from("<Q", v)[0] & 0x00FFFFFFFFFFFFFF, struct.unpack_from("<Q", v, 8)[0]))
            elif t == XATTR:
                nl = struct.unpack_from("<H", k, 8)[0]; nm = k[10:10 + nl].split(b"\0")[0].decode()
                if nm in ("com.apple.decmpfs", "com.apple.ResourceFork"): self.xa[(oid, nm)] = v
        if self.fext:
            for k, v in self.leaves(self.fext, resolve=False):
                self.ext.setdefault(struct.unpack_from("<Q", k)[0], []).append((struct.unpack_from("<Q", k, 8)[0], struct.unpack_from("<Q", v)[0] & 0x00FFFFFFFFFFFFFF, struct.unpack_from("<Q", v, 8)[0]))
        for e in self.ext.values(): e.sort()

    def read(self, extents, size, n):
        """First n bytes of a data stream given its (logical, length, physical block) extents; holes read as zeros."""
        out = bytearray()
        for lo, ln, pb in extents:
            if lo >= n: break
            if lo > len(out): out += bytes(lo - len(out))
            self.dev.seek(self.base + pb * BS); out += self.dev.read(ln)
        return bytes(out[:min(n, size)])

    def head(self, fid, n=4096):
        """First n bytes of file id fid; decmpfs-compressed files are decoded for their first 64 KiB block (types 3, 7, 8, 11, 12). None if not decodable."""
        mode, bsd, pid, size = self.inode[fid]
        if not bsd & UF_COMPRESSED: return self.read(self.ext.get(pid, []), size, n)
        x = self.xa.get((fid, "com.apple.decmpfs"))
        if x is None or len(x) < 4 + 16: return None
        h = x[4:4 + struct.unpack_from("<H", x, 2)[0]]
        magic, typ, usize = struct.unpack_from("<4sIQ", h)
        if magic != b"fpmc": return None
        import apfs_extract as A
        try:
            if typ in (3, 7, 11): return A._blk(typ, h[16:], usize)[:n]
            if typ in (8, 12):
                r = self.xa.get((fid, "com.apple.ResourceFork"))
                if r is None or not struct.unpack_from("<H", r)[0] & 1: return None
                sid = struct.unpack_from("<Q", r, 4)[0]; rsz = struct.unpack_from("<Q", r, 12)[0]; ex = self.ext.get(sid, [])
                head = self.read(ex, rsz, 4)
                cnt = struct.unpack_from("<I", head)[0] // 4 - 1
                offs = struct.unpack_from("<2I", self.read(ex, rsz, 4 * (cnt + 1)))
                return A._blk(typ, self.read(ex, rsz, offs[1])[offs[0]:], min(65536, usize))[:n]
        except Exception: return None
        return None


def lookup(vol, path):
    """File id of an absolute path (case-sensitive), or None."""
    cur = 2
    for part in [p for p in path.split("/") if p]:
        cur = vol.kids.get(cur, {}).get(part)
        if cur is None: return None
    return cur
