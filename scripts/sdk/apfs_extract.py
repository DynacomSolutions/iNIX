#!/usr/bin/env python3
"""Extract a path subtree from an APFS container image on Linux (read-only, no root, no FUSE).

  apfs_extract.py IMAGE VOLUME_NAME SRC_PREFIX OUT_DIR [GLOB ...]   extract SRC_PREFIX/<match> under OUT_DIR
  apfs_extract.py --selftest

Needs pyfsapfs (pip libfsapfs-python) and pyliblzfse, or INIX_LIBLZFSE=path to liblzfse.so. libfsapfs fails on some LZFSE/LZVN
decmpfs files, so the decmpfs xattr and resource fork are decoded here (types 3, 7, 8, 11, 12).
GLOBs are fnmatch patterns on the path relative to SRC_PREFIX; a directory match takes its subtree.
"""
import contextlib, fnmatch, os, stat, struct, sys, zlib

def decmpfs(attrs, size_hint):
    """attrs: (decmpfs bytes, resource fork bytes or None) -> file bytes."""
    h, rf = attrs
    magic, typ, usize = struct.unpack_from("<4sIQ", h)
    if magic != b"fpmc": raise ValueError("bad decmpfs magic")
    inline = h[16:]
    if typ in (3, 7, 11):
        return _blk(typ, inline, usize)
    if typ in (8, 12):
        n = -(-usize // 65536)
        offs = struct.unpack_from("<%dI" % (n + 1), rf)
        return b"".join(_blk(typ, rf[offs[i]:offs[i + 1]], min(65536, usize - i * 65536)) for i in range(n))
    raise ValueError("unsupported decmpfs type %d" % typ)

def lzfse_decompress(b, n):
    """n bytes from an LZFSE or LZVN stream. pyliblzfse where installed; else the C library named by INIX_LIBLZFSE (INIX-313: CI pods have no Python.h to build pyliblzfse)."""
    try:
        import liblzfse
        return liblzfse.decompress(b)
    except ImportError:
        import ctypes
        lib = ctypes.CDLL(os.environ["INIX_LIBLZFSE"]); lib.lzfse_decode_scratch_size.restype = ctypes.c_size_t
        lib.lzfse_decode_buffer.restype = ctypes.c_size_t
        dst, scratch = ctypes.create_string_buffer(n), ctypes.create_string_buffer(lib.lzfse_decode_scratch_size())
        if lib.lzfse_decode_buffer(dst, n, b, len(b), scratch) != n: raise ValueError("lzfse decode failed")
        return dst.raw

def _blk(typ, b, n):
    if typ == 3: return b[1:] if b[:1] == b"\xff" else zlib.decompress(b)
    if b[:1] == b"\x06" and typ in (7, 8): return b[1:]  # stored LZVN block
    if b[:3] != b"bvx": raise ValueError("raw LZVN block unsupported, type %d" % typ)
    out = lzfse_decompress(b, n)
    if len(out) != n: raise ValueError("size mismatch")
    return out

def read_file(e):
    if e.has_extended_attribute_by_name("com.apple.decmpfs"):
        x = e.get_extended_attribute_by_name("com.apple.decmpfs"); h = x.read_buffer(x.size)
        rf = None
        if e.has_extended_attribute_by_name("com.apple.ResourceFork"):
            r = e.get_extended_attribute_by_name("com.apple.ResourceFork"); rf = r.read_buffer(r.size)
        return decmpfs((h, rf), e.size)
    return e.read_buffer(e.size) if e.size else b""

def walk(e, rel):
    yield rel, e
    if stat.S_ISDIR(e.file_mode):
        for c in e.sub_file_entries: yield from walk(c, rel + "/" + c.name)

class Slice:
    """Read-only window on a raw disk image (the GPT partition holding the container), as the file object libfsapfs reads."""
    def __init__(self, path, off, size): self.f, self.off, self.size, self.pos = (open(path, "rb") if isinstance(path, str) else path), off, size, 0
    def read(self, n=-1):
        n = self.size - self.pos if n < 0 else min(n, self.size - self.pos)
        self.f.seek(self.off + self.pos); b = self.f.read(n); self.pos += len(b); return b
    def seek(self, o, w=0): self.pos = {0: o, 1: self.pos + o, 2: self.size + o}[w]
    def tell(self): return self.pos
    def get_size(self): return self.size

def gpt_container(path):
    """(offset, size) of the first APFS-sized GPT partition named Container; a bare container image gives (0, file size).
    path may be a file object with read, seek and get_size (INIX-313: the lazy layer reader)."""
    with (open(path, "rb") if isinstance(path, str) else contextlib.nullcontext(path)) as f:
        f.seek(512)
        h = f.read(92)
        if h[:8] != b"EFI PART": return 0, os.path.getsize(path) if isinstance(path, str) else path.get_size()
        lba, n, sz = struct.unpack_from("<QII", h, 72); f.seek(lba * 512)
        for _ in range(n):
            e = f.read(sz)
            if e[56:].decode("utf-16le").strip("\0") == "Container":
                a, b = struct.unpack_from("<QQ", e, 32); return a * 512, (b - a + 1) * 512
    raise ValueError("no Container partition")

def extract(image, volume, prefix, out, globs):
    import pyfsapfs
    c = pyfsapfs.container(); c.open_file_object(Slice(image, *gpt_container(image)))
    vol = next(c.get_volume(i) for i in range(c.number_of_volumes) if c.get_volume(i).name == volume)
    root = vol.get_file_entry_by_path(prefix)
    taken = []
    for rel, e in walk(root, ""):
        rel = rel.lstrip("/")
        if rel and any(fnmatch.fnmatchcase(rel, g) for g in globs): taken.append((rel, e))
    return sum(write_tree(e0, rel0, out) for rel0, e0 in taken)

def disk_offset(e):
    """Lowest physical byte offset of the data or resource fork of e (INIX-313: lets a lazy reader visit each layer once)."""
    best = None
    for src in [e] + [e.get_extended_attribute_by_name(n) for n in ("com.apple.ResourceFork", "com.apple.decmpfs") if e.has_extended_attribute_by_name(n)]:
        for i in range(src.number_of_extents):
            o = src.get_extent(i)[0]; best = o if best is None else min(best, o)
    return best or 0

def write_tree(e0, rel0, out, ordered=False):
    """Create dirs and symlinks of e0's subtree under OUT/rel0, write its regular files, return their count. Use collect_tree and write_files to order several trees together."""
    return write_files(collect_tree(e0, rel0, out), ordered)

def collect_tree(e0, rel0, out):
    files = []
    for rel, e in walk(e0, rel0):
        dst = os.path.join(out, rel); m = e.file_mode
        if stat.S_ISDIR(m): os.makedirs(dst, exist_ok=True)
        elif stat.S_ISLNK(m):
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            if os.path.lexists(dst): os.unlink(dst)
            os.symlink(e.symbolic_link_target, dst)
        elif stat.S_ISREG(m): files.append((dst, e, m))
    return files

def write_files(files, ordered=False):
    """ordered: by physical offset, so a lazy reader over the layers visits each layer about once."""
    for dst, e, m in (sorted(files, key=lambda t: disk_offset(t[1])) if ordered else files):
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "wb") as f: f.write(read_file(e))
        os.chmod(dst, m & 0o777 | 0o200)
    return len(files)

def selftest():
    import liblzfse
    d = bytes(range(256)) * 300
    h = struct.pack("<4sIQ", b"fpmc", 11, len(d))
    assert decmpfs((h + liblzfse.compress(d), None), len(d)) == d
    z = zlib.compress(d)
    assert decmpfs((struct.pack("<4sIQ", b"fpmc", 3, len(d)) + z, None), len(d)) == d
    blocks = [liblzfse.compress(d[:65536]), liblzfse.compress(d[65536:])]
    o, offs = 4 * 3, []
    for b in blocks: offs.append(o); o += len(b)
    rf = struct.pack("<3I", *offs, o) + b"".join(blocks)
    assert decmpfs((struct.pack("<4sIQ", b"fpmc", 12, len(d)) + b"", rf), len(d)) == d
    print("selftest ok")

if __name__ == "__main__":
    if sys.argv[1:] == ["--selftest"]: selftest()
    else: print(extract(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5:] or ["*"]), "files")
