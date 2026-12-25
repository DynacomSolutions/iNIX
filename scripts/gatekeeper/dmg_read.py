#!/usr/bin/env python3
"""10.INIX-591: read the .app out of a pure HFS+ UDIF disk image with no mount and no third-party tool, so static_inputs.py can check what is inside a dmg. Standard library only.

  extract_apps(dmg, dest) -> [app directory]     Unsupported when the image is not one this reader can read in full; it never returns part of an app.

The UDIF chunks are decoded by scripts/hfsdmg/udif_info.py (zlib, raw, zero). The HFS+ layout is Apple's Technical Note TN1150: volume header at 1024, catalog B-tree leaf records, eight inline extents.
A fork with more extents (the extents overflow file), a compressed file and an APFS image are refused.
"""
import bisect, os, struct, sys, zlib
from array import array

HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [os.path.join(os.path.dirname(HERE), "hfsdmg"), os.path.join(os.path.dirname(HERE), "lib")]
import safe_extract, udif_info

ROOT_CNID, FOLDER, FILE, UF_COMPRESSED = 2, 1, 2, 0x20


class Unsupported(Exception): pass


def hfs_partition(path):
    """The Apple_HFS partition of a UDIF image, to read and slice like bytes. Decoded once for a file (udif_info.image)."""
    try: im = udif_info.image(path)
    except ValueError as e: raise Unsupported(str(e))
    parts = [i for i, b in enumerate(im.tables) if "Apple_HFS" in b.get("Name", "")]
    if len(parts) != 1: raise Unsupported(f"{len(parts)} Apple_HFS partitions in the image (APFS is not read)")
    try: return im.part(parts[0])
    except (ValueError, OSError, zlib.error, struct.error) as e: raise Unsupported(f"UDIF chunks not decoded: {e}")


def fork_runs(vol, block, fork):
    """(size, [(offset in the fork, offset in the volume, length)]) of a fork, checked against the volume. Nothing is read yet."""
    size, _clump, total = struct.unpack_from(">QII", fork, 0); runs = []; at = 0
    for i in range(8):
        start, n = struct.unpack_from(">II", fork, 16 + 8 * i)
        if not n: continue
        if (start + n) * block > len(vol): raise Unsupported("an extent lies outside the volume")
        runs.append((at, start * block, n * block)); at += n * block
    if at < total * block: raise Unsupported("a fork continues in the extents overflow file")
    if size > at: raise Unsupported("a fork is larger than its extents")
    if size > len(vol): raise Unsupported("a fork is larger than the volume")
    return size, runs


def fork_chunks(vol, size, runs, off=0):
    """The bytes off..size of a fork in pieces of at most 1 MiB."""
    for at, pos, n in runs:
        a, end = max(off - at, 0), min(n, size - at)
        while a < end: b = min(a + (1 << 20), end); yield vol[pos + a:pos + b]; a = b


def fork_bytes(vol, block, fork): return b"".join(fork_chunks(vol, *fork_runs(vol, block, fork)))


class Window:
    """Part of an mmap, sliced like bytes with no copy of the whole."""
    def __init__(self, buf, off, n): self.buf, self.off, self.n = buf, off, max(0, min(n, len(buf) - off))
    def __len__(self): return self.n
    def __getitem__(self, s): a, b, _ = s.indices(self.n); return self.buf[self.off + a:self.off + max(a, b)]


class Catalog:
    """The folder and file records of a catalog as (parent id, name, record bytes), read from the volume each time they are iterated. No record is kept:
    a few kilobytes of a compressed image can state millions of them."""
    SIZE = {FOLDER: 88, FILE: 248, 3: 10, 4: 10}  # TN1150: the least bytes of each record type; 3 and 4 are the thread records, which name no entry

    def __init__(self, vol):
        head = vol[1024:1536]
        if head[:2] not in (b"H+", b"HX"): raise Unsupported("not an HFS+ volume")
        self.vol, self.block = vol, struct.unpack_from(">I", head, 40)[0]; self.size, self.runs = fork_runs(vol, self.block, head[272:352])
        self.first, self.node = struct.unpack_from(">I4xH", self.read(14, 106), 10)
        if self.node < 512 or self.node & 1: raise Unsupported(f"catalog nodes of {self.node} bytes")

    def read(self, off, n): return b"".join(fork_chunks(self.vol, min(self.size, off + n), self.runs, off))

    def walk(self):
        """(offset, end) in the catalog and the parsed key of every folder and file record, in key order."""
        n = self.first; left = self.size // self.node; last = 0
        while n:
            if not left: raise Unsupported("the catalog leaf chain does not end")
            left -= 1; nd = self.read(n * self.node, self.node)
            if len(nd) != self.node or nd[8] != 0xFF: raise Unsupported("catalog leaf chain reaches a non-leaf node")
            count = struct.unpack_from(">H", nd, 10)[0]
            if 14 + 2 * (count + 1) > self.node: raise Unsupported("a catalog node holds more records than fit")
            offs = [struct.unpack_from(">H", nd, self.node - 2 * (i + 1))[0] for i in range(count + 1)]  # the last one is the start of the free space
            if offs[0] < 14 or offs[-1] > self.node - 2 * (count + 1) or any(a >= b or a & 1 for a, b in zip(offs, offs[1:])): raise Unsupported("the records of a catalog node overlap or are not aligned")
            for o, end in zip(offs, offs[1:]):
                parent, name, d = self.key(nd, o, end); kind = struct.unpack_from(">h", nd, d)[0]
                if end - d < self.SIZE.get(kind, end): raise Unsupported(f"a catalog record of type {kind} with {end - d} bytes")
                if parent < last: raise Unsupported("the catalog is not in key order")
                last = parent
                if kind in (FOLDER, FILE): yield n * self.node + o, end - o, parent, name, nd[d:end]
            n = struct.unpack_from(">I", nd, 0)[0]

    @staticmethod
    def key(nd, o, end):
        klen = struct.unpack_from(">H", nd, o)[0]; parent, nlen = struct.unpack_from(">IH", nd, o + 2)
        if klen < 6 + 2 * nlen or o + 2 + klen > end: raise Unsupported("the name of a catalog record is longer than its key")
        d = o + 2 + klen
        name = nd[o + 8:o + 8 + 2 * nlen].decode("utf-16-be")
        if ":" in name: raise Unsupported(f"the catalog holds the name {name!r}: HFS+ has no name with a colon")
        return parent, name.replace("/", ":"), d + (d & 1)  # a slash on the disk is a colon for every program (TN1150, as the Mac and Linux show it)

    def __iter__(self): return ((parent, name, rec) for _, _, parent, name, rec in self.walk())


def catalog(vol):
    """(block size, Catalog) of a volume. The volume must stay open while the records are iterated."""
    c = Catalog(vol); return c.block, c


def extract_apps(path, dest):
    """Write every top-level .app of the image under dest, with modes and symlinks. Any malformed structure is Unsupported."""
    return extract_volume(hfs_partition(path), dest)


def extract_volume(vol, dest):
    """As _volume. Any malformed structure is Unsupported."""
    try: return _volume(vol, dest)
    except (struct.error, IndexError, ValueError, MemoryError) as e: raise Unsupported(f"image structure not readable: {type(e).__name__}: {e}")


def _volume(vol, dest):
    """Write the whole HFS+ volume VOL (bytes, or an object like it) under dest; returns its top-level .app directories (10.INIX-726: live726.py's attach lane)."""
    block, cat = catalog(vol); os.makedirs(dest, exist_ok=True); tree = safe_extract.Tree(dest, outside_links=True); apps = []; total = 0
    parents, at, size = array("I"), array("Q"), array("H")  # the place of each record, in key order: the records of one folder are together
    for off, n, parent, _name, rec in cat.walk():
        parents.append(parent); at.append(off); size.append(n)
        if struct.unpack_from(">h", rec, 0)[0] == FILE: total += struct.unpack_from(">Q", rec, 88)[0]
    if total > len(vol): raise Unsupported(f"the files claim {total} bytes, more than the volume holds")
    tree.room(total); todo = [(ROOT_CNID, "", "")]; ids = {ROOT_CNID}
    while todo:  # from the root folder down, so a record with no parent folder is never reached
        cnid, up, name = todo.pop(); folder = f"{up}/{name}" if up else name; placed = set()
        for i in range(bisect.bisect_left(parents, cnid), bisect.bisect_right(parents, cnid)):
            raw = cat.read(at[i], size[i]); _, name, d = cat.key(raw, 0, size[i]); rec = raw[d:]
            if cnid == ROOT_CNID and name.startswith("\0"): continue  # the HFS+ private data folder, which no program sees
            if "\0" in name or name in (".", ".."): raise Unsupported(f"no file can have the name {name!r}")
            rel = f"{folder}/{name}" if folder else name; kind = struct.unpack_from(">h", rec, 0)[0]; mode = struct.unpack_from(">H", rec, 42)[0]
            if rec[41] & UF_COMPRESSED: raise Unsupported(f"{name} is a compressed file")
            if kind == FILE and rec[48:56] in (b"hlnkhfs+", b"fdrpMACS"): raise Unsupported(f"{name} is a hard link")  # its content lies in the private data folder
            if name in placed: raise Unsupported(f"{name} occurs twice in one folder")
            placed.add(name)
            if kind == FOLDER:
                child = struct.unpack_from(">I", rec, 8)[0]
                if child in ids: raise Unsupported(f"two folders have the ID {child}")
                ids.add(child); todo.append((child, folder, name)); tree.folder(rel)
                if cnid == ROOT_CNID and name.endswith(".app"): apps.append(os.path.join(dest, rel))
            elif rec[48:52] == b"slnk":
                if struct.unpack_from(">Q", rec, 88)[0] > safe_extract.PATH_MAX: raise Unsupported(f"{name} is a symlink with a target that is too long")
                tree.link(rel, fork_bytes(vol, block, rec[88:168]).decode())
            else: tree.file(rel, fork_chunks(vol, *fork_runs(vol, block, rec[88:168])), 0o755 if mode & 0o111 else 0o644)
    tree.finish()  # the links, after every file
    return sorted(apps)
