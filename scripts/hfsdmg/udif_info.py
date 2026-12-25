#!/usr/bin/env python3
"""Dump the structure of a UDIF .dmg as JSON (INIX-136): koly trailer, blkx partitions and chunk types, and the
Apple partition map (DDM + PM entries) read from the decoded image.

  python3 -I udif_info.py FILE.dmg          print JSON
  python3 -I udif_info.py --self-test
"""
import json, os, plistlib, shutil, struct, sys, tempfile, zlib

CHUNK = {0: "zero", 1: "raw", 2: "ignore", 0x80000004: "adc", 0x80000005: "zlib", 0x80000006: "bzip2", 0x80000007: "lzfse", 0x80000008: "lzma", 0x7FFFFFFE: "comment", 0xFFFFFFFF: "end"}

def max_bytes():
    """The largest disk that is decoded: $INIX_DMG_MAX_BYTES, default 64 GiB. An image states its own size, so a few hundred bytes can claim terabytes."""
    return int(os.environ.get("INIX_DMG_MAX_BYTES") or 64 << 30)

def trailer(f, limit=True):
    """(data fork offset, plist offset, plist length, sector count) of the koly trailer. Raises ValueError when there is none, or when the disk is too large to
    decode (limit=False: a caller that reads only the structure)."""
    size = f.seek(0, 2)
    if size < 512: raise ValueError("no koly trailer")
    f.seek(-512, 2); k = f.read(512)
    if k[:4] != b"koly": raise ValueError("no koly trailer")
    xo, xl = struct.unpack(">QQ", k[216:232]); sectors = struct.unpack(">Q", k[492:500])[0]
    if xo + xl > size: raise ValueError("the plist lies outside the file")
    if limit and sectors * 512 > max_bytes(): raise ValueError(f"the image claims {sectors * 512} bytes, more than the limit of {max_bytes()} (INIX_DMG_MAX_BYTES)")
    return struct.unpack(">Q", k[24:32])[0], xo, xl, sectors

def resource_plist(raw, size):
    """The plist of an image of SIZE bytes, with every blkx table checked for its type and header. Raises ValueError for anything else."""
    try:
        pl = plistlib.loads(raw); tabs = pl["resource-fork"]["blkx"]; stored = 0
        if not all(isinstance(k, str) for d in (pl, pl["resource-fork"]) for k in d): raise ValueError("a key that is not a string")
        for b in tabs:
            if not all(isinstance(b.get(k, ""), (str, int)) for k in ("ID", "Attributes")): raise ValueError("malformed blkx table")
            if not isinstance(b["Data"], bytes) or len(b["Data"]) < 204 or not isinstance(b.get("Name", ""), str): raise ValueError("malformed blkx table")
            if 204 + 40 * struct.unpack(">I", b["Data"][200:204])[0] > len(b["Data"]): raise ValueError("a blkx table is shorter than its chunk count")
            for i in range(struct.unpack(">I", b["Data"][200:204])[0]):
                t, cl = struct.unpack(">I28xQ", b["Data"][204 + 40 * i:244 + 40 * i])
                if t in (1, 0x80000005): stored += cl
        if stored > size: raise ValueError(f"the chunks claim {stored} stored bytes, more than the file holds")  # chunks that share bytes: the time would be chunks x bytes
    except Exception as e: raise ValueError(f"no blkx tables: {type(e).__name__}: {e}")
    return pl

PIECE = 1 << 20

def pieces(f, pos, n, packed):
    """n bytes of f from pos, inflated when packed, in pieces of at most 1 MiB. The position of f is set again for each read, because the caller also reads f."""
    z = zlib.decompressobj() if packed else None; end = pos + n
    while pos < end:
        f.seek(pos); raw = f.read(min(PIECE, end - pos))
        if not raw: raise ValueError("the file ends inside a chunk")
        pos += len(raw)
        if z is None: yield raw; continue
        while raw and not z.eof:
            d = z.decompress(raw, PIECE); raw = z.unconsumed_tail
            if d: yield d
        if z.eof: return
    while z is not None and not z.eof:  # what zlib still holds
        d = z.decompress(z.unconsumed_tail, PIECE)
        if not d: raise ValueError("a compressed chunk is cut off")
        yield d

def extents(f, blkx, fork_off, sectors):
    """Check one blkx table against the size of the disk. Return (first sector, sector count, iterator of (byte offset, data) of its chunks that hold data)."""
    if len(blkx) < 204: raise ValueError("short blkx table")
    sec0, nsec = struct.unpack(">QQ", blkx[8:24]); n = struct.unpack(">I", blkx[200:204])[0]
    if sec0 + nsec > sectors: raise ValueError(f"a blkx table ends at sector {sec0 + nsec}, after the {sectors} sectors of the disk")
    if 204 + 40 * n > len(blkx): raise ValueError("a blkx table is shorter than its chunk count")
    def chunks():
        at = 0  # chunks are in sector order and never overlap, so a table decodes to its own size once
        for i in range(n):
            t, _c, so, sc, co, cl = struct.unpack(">IIQQQQ", blkx[204 + 40 * i:244 + 40 * i])
            if t == 0xFFFFFFFF: return
            if t == 0x7FFFFFFE: continue
            if so + sc > nsec: raise ValueError("a chunk lies outside its blkx table")
            if so < at: raise ValueError("the chunks of a blkx table overlap or are not in order")
            at = so + sc
            if t in (0, 2): continue
            if t not in (1, 0x80000005): raise ValueError(f"chunk type {t:#x} not decoded")
            f.seek(0, 2); end = f.tell()
            if fork_off + co + cl > end: raise ValueError("a chunk lies outside the file")
            got = 0  # in pieces: one chunk can state the size of the whole disk
            for d in pieces(f, fork_off + co, cl, t == 0x80000005):
                if got + len(d) > sc * 512: raise ValueError(f"a chunk of {sc} sectors holds more bytes")
                yield so * 512 + got, d; got += len(d)
            if got != sc * 512: raise ValueError(f"a chunk of {sc} sectors holds {got} bytes")
    return sec0, nsec, chunks()

def write_chunks(f, blkx, fork_off, sectors, t, base=0):
    """Write the chunks of one table to the file t from byte base. Zeros stay a hole, so an image of zeros needs no disk space."""
    for o, d in extents(f, blkx, fork_off, sectors)[2]:
        if d.count(0) != len(d): t.seek(base + o); t.write(d)

def room(tables):
    """Refuse tables whose stored chunks hold more bytes than the disk of the temporary files has free."""
    need = 0
    for b in tables:
        d = b["Data"]
        for i in range(struct.unpack(">I", d[200:204])[0]):
            t, _c, _so, sc = struct.unpack(">IIQQ", d[204 + 40 * i:228 + 40 * i])
            if t == 0xFFFFFFFF: break
            if t in (1, 0x80000005): need += sc * 512
    free = shutil.disk_usage(tempfile.gettempdir()).free
    if need > free: raise ValueError(f"the image holds {need} bytes, and the disk has {free} bytes free")

def decode(f, blkx, fork_off):
    """Return (first sector, decoded bytes) of one blkx table (zlib, raw, zero, ignore only; others raise ValueError). f is the whole .dmg."""
    sec0, nsec, chunks = extents(f, blkx, fork_off, trailer(f)[3]); out = bytearray(nsec * 512)
    for o, d in chunks: out[o:o + len(d)] = d
    return sec0, bytes(out)

class Decoded:
    """Decoded bytes in an unlinked temporary file, sliced like bytes. Not an mmap: on a tmpfs a mapped hole takes a page of memory when it is read, and an
    image of a few kilobytes can state 64 GiB of holes."""
    def __init__(self, f, n): f.flush(); self.fd = os.dup(f.fileno()); self.n = n
    def __del__(self):
        if hasattr(self, "fd"): os.close(self.fd)
    def __len__(self): return self.n
    def __getitem__(self, s):
        if not isinstance(s, slice): return self._read(range(self.n)[s], 1)[0]
        a, b, step = s.indices(self.n)
        if step != 1: raise ValueError("a slice of a decoded image has no step")
        return self._read(a, max(0, b - a))
    def _read(self, pos, n):
        out = []
        while n:
            d = os.pread(self.fd, min(n, 1 << 30), pos)
            if not d: raise ValueError("the temporary file of the image was cut")
            out.append(d); pos += len(d); n -= len(d)
        return out[0] if len(out) == 1 else b"".join(out)
    def crc(self):
        c = 0
        for o in range(0, self.n, PIECE): c = zlib.crc32(self[o:o + PIECE], c)
        return c

class Image:
    """A .dmg whose partitions are decoded once each, into an unlinked temporary file."""
    def __init__(self, path):
        self.path = path
        with open(path, "rb") as f:
            self.fork, xo, xl, self.sectors = trailer(f); f.seek(xo)
            self.tables = resource_plist(f.read(xl), os.fstat(f.fileno()).st_size)["resource-fork"]["blkx"]
        end = 0  # tables that overlap would decode to more than the disk, once for each table
        for s, n in sorted(struct.unpack(">QQ", b["Data"][8:24]) for b in self.tables):
            if n and s < end: raise ValueError("two blkx tables overlap")
            end = max(end, s + n)
        if end > self.sectors: raise ValueError(f"a blkx table ends at sector {end}, after the {self.sectors} sectors of the disk")
        self._parts = {}

    def part(self, i):
        """The decoded bytes of table i, as an object that is read and sliced like bytes."""
        if i not in self._parts:
            b = self.tables[i]; nsec = struct.unpack(">Q", b["Data"][16:24])[0]; room([b])
            with open(self.path, "rb") as f, tempfile.TemporaryFile() as t:
                t.truncate(nsec * 512); write_chunks(f, b["Data"], self.fork, self.sectors, t)
                self._parts[i] = Decoded(t, nsec * 512)
        return self._parts[i]

    def disk(self):
        """The whole disk, every table at its first sector, as an object that is read and sliced like bytes."""
        end = max((sum(struct.unpack(">QQ", b["Data"][8:24])) for b in self.tables), default=0) * 512
        if not end: raise ValueError("an empty disk")
        room(self.tables)
        with open(self.path, "rb") as f, tempfile.TemporaryFile() as t:
            t.truncate(end)
            for b in self.tables: write_chunks(f, b["Data"], self.fork, self.sectors, t, struct.unpack(">Q", b["Data"][8:16])[0] * 512)
            return Decoded(t, end)

_last = (None, None)

def image(path):
    """The Image of path. The last one is kept, so the checks of one verification share its decoded partitions. A changed file is read again."""
    global _last
    st = os.stat(path); key = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
    if _last[0] != key: _last = (key, Image(path))
    return _last[1]

def apm(img):
    """Parse DDM (block 0) and partition map entries; None when the image has no Apple partition map."""
    if img[:2] != b"ER": return None
    bs, nb = struct.unpack(">HI", img[2:8]); ps = bs
    parts = []; i = 1
    while True:
        e = img[i * ps:i * ps + 512]
        if e[:2] != b"PM": break
        if len(e) < 512: raise ValueError("a partition map entry lies outside the first sectors")
        _r, n, start, length = struct.unpack(">HIII", e[2:16])
        parts.append({"name": e[16:48].rstrip(b"\0").decode(), "type": e[48:80].rstrip(b"\0").decode(), "start": start, "blocks": length})
        if i >= n: break
        i += 1
    return {"ddm_block_size": bs, "ddm_blocks": nb, "partitions": parts}

def info(path):
    with open(path, "rb") as f:
        dfo, xo, xl, sectors = trailer(f, limit=False); f.seek(-512, 2); k = f.read(512)
        ver, hsz, flags = struct.unpack(">III", k[4:16]); dfl = struct.unpack(">Q", k[32:40])[0]
        f.seek(xo); pl = resource_plist(f.read(xl), os.fstat(f.fileno()).st_size); res = {"koly": {"version": ver, "header_size": hsz, "flags": flags, "data_fork_len": dfl, "xml_offset": xo, "xml_len": xl, "sector_count": sectors, "image_variant": struct.unpack(">I", k[488:492])[0]}, "blkx": []}
        for b in pl["resource-fork"]["blkx"]:
            d = b["Data"]; n = struct.unpack(">I", d[200:204])[0]; kinds = {}
            for i in range(n):
                t = struct.unpack(">I", d[204 + 40 * i:208 + 40 * i])[0]; kinds[CHUNK.get(t, hex(t))] = kinds.get(CHUNK.get(t, hex(t)), 0) + 1
            res["blkx"].append({"name": b.get("Name"), "id": b.get("ID"), "attributes": b.get("Attributes"), "sectors": struct.unpack(">Q", d[16:24])[0], "chunks": kinds})
        res["plist_keys"] = sorted(pl.keys()); res["resource_fork_keys"] = sorted(pl["resource-fork"].keys())
        head = bytearray(64 * 512)  # the map lives in the first sectors: stitch the small leading partitions together
        try:
            for b in pl["resource-fork"]["blkx"]:
                if struct.unpack(">Q", b["Data"][8:16])[0] < 64 and struct.unpack(">Q", b["Data"][16:24])[0] <= 64:
                    s0, d = decode(f, b["Data"], dfo); head[s0 * 512:s0 * 512 + len(d)] = d
            res["apm"] = apm(bytes(head))
        except (ValueError, zlib.error) as e: res["apm"] = f"undecoded: {e}"
    return res

def self_test():
    sec = bytearray(512 * 4); sec[0:2] = b"ER"; sec[2:8] = struct.pack(">HI", 512, 4)
    pm = bytearray(512); pm[0:2] = b"PM"; pm[4:16] = struct.pack(">III", 1, 1, 3); pm[16:16 + 3] = b"foo"; pm[48:48 + 9] = b"Apple_HFS"
    sec[512:1024] = pm
    r = apm(bytes(sec)); assert r and r["partitions"][0]["type"] == "Apple_HFS" and r["partitions"][0]["blocks"] == 3, r
    assert apm(b"\0" * 2048) is None
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bundle"))
    import archive as ar
    d = tempfile.mkdtemp(prefix="udifinfo-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
    try:
        p = os.path.join(d, "t.dmg"); ar.dmg_write(bytes(sec) + b"\0" * 4096, p)
        r = info(p); assert r["koly"]["version"] == 4 and r["blkx"] and r["apm"]["partitions"][2]["name"] == "Mac_OS_X" and r["apm"]["partitions"][2]["type"] == "Apple_HFS", r["apm"]  # 10.INIX-732: dmg_write wraps the Apple_HFS partition ("foo") in the libdmg map
        bad = os.path.join(d, "bad.dmg"); open(bad, "wb").write(b"x" * 1024)
        try: info(bad); assert False
        except ValueError: pass
        # mo-v3vqcw: one decode per partition, and no claim of the file is trusted
        im = image(p); hfs = next(i for i, b in enumerate(im.tables) if "Apple_HFS" in b["Name"]); vol = im.part(hfs)
        with open(p, "rb") as f: assert vol[:] == decode(f, im.tables[hfs]["Data"], im.fork)[1]
        assert image(p) is im and im.part(hfs) is vol
        good = open(p, "rb").read(); tab = bytearray(im.tables[hfs]["Data"])
        def refused(why, edit, data=good):
            t = bytearray(tab); edit(t)
            q = os.path.join(d, "claim.dmg"); open(q, "wb").write(data)
            with open(q, "rb") as f:
                try: decode(f, bytes(t), im.fork)
                except ValueError: return
            raise AssertionError("decoded: " + why)
        refused("a table of 4 TiB", lambda t: t.__setitem__(slice(16, 24), struct.pack(">Q", 1 << 33)))
        refused("a chunk count above the table", lambda t: t.__setitem__(slice(200, 204), struct.pack(">I", 1 << 30)))
        refused("a chunk outside the table", lambda t: t.__setitem__(slice(212, 220), struct.pack(">Q", 1 << 40)))
        refused("a chunk outside the file", lambda t: t.__setitem__(slice(228, 236), struct.pack(">Q", 1 << 40)))
        refused("chunks out of order", lambda t: t.__setitem__(slice(200, 204 + 80), struct.pack(">I", 2) + struct.pack(">IIQQQQ", 0, 0, 1, 1, 0, 0) + struct.pack(">IIQQQQ", 0, 0, 0, 1, 0, 0)))
        # one zlib chunk of 256 MiB: no piece is larger than 1 MiB
        z = zlib.compressobj(9); big = b"".join(z.compress(bytes(PIECE)) for _ in range(256)) + z.flush(); q = os.path.join(d, "big"); open(q, "wb").write(big)
        with open(q, "rb") as f:
            sizes = [len(x) for x in pieces(f, 0, len(big), True)]; assert sum(sizes) == 256 << 20 and max(sizes) <= PIECE, (sum(sizes), max(sizes))
            for n in (1, len(big) // 2, len(big) - 1):
                try: list(pieces(f, 0, n, True)); raise AssertionError("a cut chunk was read")
                except ValueError: pass
        refused("a disk of 4 TiB", lambda t: None, good[:-20] + struct.pack(">Q", 1 << 33) + good[-12:])
        def image_of(raw):
            """the good image with another plist"""
            k = bytearray(good[-512:]); k[216:232] = struct.pack(">QQ", len(good) - 512, len(raw)); q = os.path.join(d, "plist.dmg"); open(q, "wb").write(good[:-512] + raw + bytes(k)); return q
        tabs = [dict(b) for b in im.tables]; pl = lambda t: plistlib.dumps({"resource-fork": {"blkx": t}}); assert len(Image(image_of(pl(tabs))).tables) == len(tabs)
        for why, raw in {"the same table twice": pl(tabs + [tabs[hfs]]), "broken XML": b"<?xml version='1.0'?><plist><dict>", "a table with no data": pl([{"Name": "x"}]), "no table": plistlib.dumps([1]),
                         "an ID of bytes": pl([dict(tabs[hfs], ID=b"x")]), "a key that is a number": plistlib.dumps({"resource-fork": {"blkx": tabs}, "zz": 1}, fmt=plistlib.FMT_BINARY).replace(b"\x52zz", b"\x11\0\0"),
                         "chunks that share their bytes": pl([dict(tabs[hfs], Data=bytes(tab[:200]) + struct.pack(">I", 50) + struct.pack(">IIQQQQ", 0x80000005, 0, 0, 0, 0, len(good) // 2) * 50)]),
                         "a chunk count above the table": pl([dict(tabs[hfs], Data=bytes(tab[:200]) + struct.pack(">I", 1 << 20) + bytes(tab[204:]))])}.items():
            for read in (Image, info):
                if why == "the same table twice" and read is info: continue  # info() lists the tables that are there
                try: read(image_of(raw))
                except ValueError: continue
                raise AssertionError("read: " + why)
        for off in (216, 224):  # the plist offset and length of the trailer
            q = os.path.join(d, "trailer.dmg"); at = len(good) - 512 + off; open(q, "wb").write(good[:at] + b"\xff" * 8 + good[at + 8:])
            try: info(q); raise AssertionError("read a trailer that points outside the file")
            except ValueError: pass
        # zeros in a zlib chunk stay a hole of the temporary file, and stored bytes above the free space are refused before anything is written
        z = zlib.compress(bytes(8 << 20)); q = os.path.join(d, "zeros"); open(q, "wb").write(z)
        blkx = bytes(16) + struct.pack(">Q", 8 << 11) + bytes(176) + struct.pack(">I", 1) + struct.pack(">IIQQQQ", 0x80000005, 0, 0, 8 << 11, 0, len(z))
        with open(q, "rb") as f, tempfile.TemporaryFile(dir=d) as t:
            t.truncate(8 << 20); write_chunks(f, blkx, 0, 8 << 11, t); t.flush(); assert os.fstat(t.fileno()).st_blocks == 0, os.fstat(t.fileno()).st_blocks
        room([{"Data": blkx}])
        try: room([{"Data": blkx[:220] + struct.pack(">Q", 1 << 50) + blkx[228:]}]); raise AssertionError("accepted more bytes than the disk has free")
        except ValueError: pass
        assert vol.crc() == zlib.crc32(vol[:]) and vol[1024] == vol[:][1024] and vol[-1] == vol[:][-1] and vol[5:3] == b"" and len(vol) == len(vol[:])
        try: apm(b"ER" + struct.pack(">H", 32766) + bytes(32762) + b"PM"); raise AssertionError("read a cut partition map entry")
        except ValueError: pass
        whole = im.disk(); s = struct.unpack(">Q", im.tables[hfs]["Data"][8:16])[0] * 512; assert whole[s:s + len(vol)] == vol[:]
        q = os.path.join(d, "same.dmg"); open(q, "wb").write(good); st = os.stat(q); one = image(q)
        with open(q, "r+b") as f: f.write(good)
        os.utime(q, ns=(st.st_atime_ns, st.st_mtime_ns)); assert image(q) is not one, "an image that was written again came from the cache"
    finally:
        shutil.rmtree(d, ignore_errors=True)
    print("ok   udif_info self-test")

if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: self_test()
    else:
        try: print(json.dumps(info(sys.argv[1]), indent=1))
        except ValueError as e: sys.exit(f"udif_info: {e}")
