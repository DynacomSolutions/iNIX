"""Stdlib readers for the macOS distribution containers (INIX-124): cpio (odc, newc, pbzx), BOM, xar, UDIF .dmg; plain cpio and xar writers for fixtures. The installer package
that iNIX ships is written by apple_pkg.py, with Apple's bytes.

Formats follow the public descriptions cited in docs/research/inix-124-distribution-layouts.md. The BOM layout was cross-checked
against bomutils (GPL-2.0, not copied: structure facts only) and the xar layout against xar 1.6.1 (BSD) in the evidence run.
Python standard library only; nothing here signs anything.
"""
import hashlib, io, lzma, os, plistlib, stat, struct, xml.etree.ElementTree as ET, zlib

EPOCH = 1735689600  # fixed mtime (2025-01-01) so builds are reproducible

# ---------- POSIX cksum, as used by BOM file checksums ----------
_REV = bytes(int(f"{i:08b}"[::-1], 2) for i in range(256))

def cksum(data):
    """`cksum` of DATA. zlib.crc32 has the same polynomial and takes the bits of a byte in the other order, so it runs over the mirrored bytes; its two inversions are undone."""
    n = len(data); size = n.to_bytes((n.bit_length() + 7) // 8, "little")
    c = zlib.crc32(size.translate(_REV), zlib.crc32(data.translate(_REV), 0xFFFFFFFF))
    return int.from_bytes(c.to_bytes(4, "little").translate(_REV), "big")

# ---------- file tree ----------
def tree(root, uid=0, gid=0, mtime=EPOCH):
    """Sorted [(relpath starting with '.', mode, size, data-or-linktarget-or-None)] for root, with owner and time normalised by the caller."""
    out = [(".", stat.S_IFDIR | 0o755, 0, None)]
    for dp, dn, fn in os.walk(root):
        dn.sort()
        for n in sorted(dn + fn):
            p = os.path.join(dp, n); rel = "./" + os.path.relpath(p, root); st = os.lstat(p)
            if stat.S_ISLNK(st.st_mode): t = os.readlink(p); out.append((rel, st.st_mode, len(t), t))
            elif stat.S_ISDIR(st.st_mode): out.append((rel, stat.S_IFDIR | (st.st_mode & 0o7777), 0, None))
            else: out.append((rel, stat.S_IFREG | (st.st_mode & 0o7777), st.st_size, open(p, "rb").read()))
    return sorted(out, key=lambda e: e[0])

def store_modes(entries):
    """Entries from tree() as an installer package must carry them (10.INIX-603): group and other may read every file and enter every directory, and execute what the
    owner may execute. Apple's productbuild and pkgbuild copy the disk modes, so a 0600 file (a secret written with O_CREAT 0600, a mkdtemp directory) stays root-only once
    installed, and App Store Connect refuses the package with error 90255. Other bits (group write, setuid) are kept; links are unchanged."""
    out = []
    for rel, mode, size, data in entries:
        if stat.S_ISDIR(mode): mode |= 0o555
        elif stat.S_ISREG(mode): mode |= 0o444 | (0o111 if mode & 0o100 else 0)
        out.append((rel, mode, size, data))
    return out

# ---------- cpio odc ----------
def cpio_odc(entries, uid=0, gid=0, mtime=EPOCH):
    b = io.BytesIO(); ino = 0
    def put(name, mode, data, nlink=1):
        nonlocal ino; ino += 1; nm = name.encode() + b"\0"
        b.write(b"070707" + b"%06o%06o%06o%06o%06o%06o%06o%011o%06o%011o" % (0, ino, mode, uid, gid, nlink, 0, mtime, len(nm), len(data)) + nm + data)
    for rel, mode, size, data in entries:
        put(rel, mode, (data.encode() if isinstance(data, str) else data) or b"", 2 if stat.S_ISDIR(mode) else 1)
    put("TRAILER!!!", 0, b"", 1)
    return b.getvalue()

def pbzx(data):
    """Decode an Apple pbzx stream (xz chunks) to the cpio stream it wraps."""
    if data[:4] != b"pbzx": raise ValueError("not pbzx")
    p, out = 12, b""
    while p < len(data):
        _, ln = struct.unpack(">QQ", data[p:p + 16]); chunk = data[p + 16:p + 16 + ln]; p += 16 + ln
        out += lzma.decompress(chunk) if chunk[:6] == b"\xfd7zXZ\0" else chunk
    return out

def apple_double(path, data):
    """True for an AppleDouble file, by its name ("._name" holds the extended attributes of name) and its magic number. pkgbuild makes them while it packs, so the Bom has no size and no
    checksum for them."""
    return path.rpartition("/")[2].startswith("._") and data[:4] == b"\0\5\x16\7"


def cpio_list(data):
    """Parse an odc or newc cpio stream into [(name, mode, size, content)]."""
    p, out = 0, []
    while True:
        magic = data[p:p + 6]
        if magic == b"070707":
            mode, nsz, fsz = int(data[p + 18:p + 24], 8), int(data[p + 59:p + 65], 8), int(data[p + 65:p + 76], 8); p += 76; pad = lambda n: 0
        elif magic == b"070701":
            mode, fsz, nsz = int(data[p + 14:p + 22], 16), int(data[p + 54:p + 62], 16), int(data[p + 94:p + 102], 16); p += 110
            pad = lambda n: -n % 4
        else: raise ValueError("bad cpio magic %r" % magic)
        name = data[p:p + nsz - 1].decode(); p += nsz; p += pad(110 + nsz) if magic == b"070701" else 0
        body = data[p:p + fsz]; p += fsz + (pad(fsz) if magic == b"070701" else 0)
        if name == "TRAILER!!!": return out
        out.append((name, mode, fsz, body))

# ---------- BOM ----------
def bom_read(data):
    """Return [(path, type, mode, uid, gid, mtime, size, cksum, link)] from a BOM, or raise ValueError."""
    if data[:8] != b"BOMStore": raise ValueError("not a BOM")
    ver, nblk, ioff, ilen, voff, vlen = struct.unpack(">IIIIII", data[8:32])
    if ver != 1 or ioff + ilen != len(data) or voff + vlen > ioff: raise ValueError("BOM header offsets inconsistent")
    cnt = struct.unpack(">I", data[ioff:ioff + 4])[0]
    ptr = [struct.unpack(">II", data[ioff + 4 + 8 * i:ioff + 12 + 8 * i]) for i in range(cnt)]
    blk = lambda i: data[ptr[i][0]:ptr[i][0] + ptr[i][1]]
    live = sum(1 for a, l in ptr if l)
    if not live <= nblk <= live + live // 256: raise ValueError("BOM block count differs from header")  # macOS 14 counts the pages of a split tree twice
    p, vcount, vars_ = voff + 4, struct.unpack(">I", data[voff:voff + 4])[0], {}
    for _ in range(vcount):
        idx, ln = struct.unpack(">IB", data[p:p + 5]); vars_[data[p + 5:p + 5 + ln].decode()] = idx; p += 5 + ln
    for need in ("BomInfo", "Paths", "HLIndex", "VIndex", "Size64"):
        if need not in vars_: raise ValueError("BOM variable missing: " + need)
    t = blk(vars_["Paths"]); _, _, child, _, count = struct.unpack(">4sIIII", t[:20])
    node = blk(child)
    while struct.unpack(">H", node[:2])[0] == 0: node = blk(struct.unpack(">I", node[12:16])[0])  # descend to the first leaf
    files, infos = {}, []
    while True:
        isleaf, n, fwd, _ = struct.unpack(">HHII", node[:12])
        for i in range(n):
            i1, f = struct.unpack(">II", node[12 + 8 * i:20 + 8 * i]); pid, i2 = struct.unpack(">II", blk(i1)); fb = blk(f)
            infos.append((pid, struct.unpack(">I", fb[:4])[0], fb[4:].split(b"\0")[0].decode("utf-8", "surrogateescape"), blk(i2)))
        if not fwd: break
        node = blk(fwd)
    if len(infos) != count: raise ValueError("BOM path count differs from the tree header")
    names = {pid: (par, nm) for pid, par, nm, _ in infos}
    def full(pid): par, nm = names[pid]; return nm if par == 0 else full(par) + "/" + nm
    out = []
    for pid, par, nm, i2 in infos:
        ty, _, _, mode, uid, gid, mt, size, _, ck, ll = struct.unpack(">BBHHIIIIBII", i2[:31])
        out.append((full(pid), ty, mode, uid, gid, mt, size, ck, i2[31:31 + ll].rstrip(b"\0").decode("utf-8", "surrogateescape")))
    return out

# ---------- xar ----------
def xar_write(files, gz=(), dirmode=0o755, bare=()):
    """files: ordered {path: bytes}; a path with '/' nests inside directories created on the way. Unsigned, sha1, octet-stream (no recompression), as pkgbuild writes small members.
    gz: paths stored zlib-compressed with encoding application/x-gzip, as productbuild does for Bom, PackageInfo and Distribution. dirmode: mode of the directories (productbuild: 0700). bare: members written with only name, type and data, as productbuild writes the generated PackageInfo and Distribution."""
    heap = b""; root = ET.Element("toc"); ids = [0]; dirs = {}
    ck = ET.SubElement(root, "checksum", style="sha1"); ET.SubElement(ck, "size").text = "20"; ET.SubElement(ck, "offset").text = "0"
    ET.SubElement(root, "creation-time").text = "2025-01-01T00:00:00"; heap = b"\0" * 20
    def node(parent, name, kind, ):
        ids[0] += 1; f = ET.SubElement(parent, "file", id=str(ids[0]))
        return f
    def mkdir(path):
        if path in dirs: return dirs[path]
        par = mkdir(path.rsplit("/", 1)[0]) if "/" in path else root
        f = node(par, path, "directory"); stub(f, dirmode, "directory", path.rsplit("/", 1)[-1]); dirs[path] = f; return f
    def stub(f, mode, typ, name):
        for k, v in (("gid", 0), ("uid", 0), ("mode", "%04o" % mode), ("inode", 0), ("type", typ), ("name", name)): ET.SubElement(f, k).text = str(v)
    for path, data in files.items():
        par = mkdir(path.rsplit("/", 1)[0]) if "/" in path else root
        f = node(par, path, "file"); d = ET.Element("data"); sh = hashlib.sha1(data).hexdigest(); raw = data
        data = zlib.compress(raw, 9) if path in gz else raw
        e = ET.SubElement(d, "extracted-checksum", style="sha1"); e.text = sh
        e = ET.SubElement(d, "archived-checksum", style="sha1"); e.text = hashlib.sha1(data).hexdigest()
        ET.SubElement(d, "encoding", style="application/x-gzip" if path in gz else "application/octet-stream")
        for k, v in (("size", len(raw)), ("offset", len(heap)), ("length", len(data))): ET.SubElement(d, k).text = str(v)
        if path in bare:
            for k, v in (("name", path.rsplit("/", 1)[-1]), ("type", "file")): ET.SubElement(f, k).text = v
            f.append(d); heap += data
        else: f.append(d); heap += data; stub(f, 0o644, "file", path.rsplit("/", 1)[-1])
    toc = b'<?xml version="1.0" encoding="UTF-8"?>\n<xar>' + ET.tostring(root) + b"</xar>"
    ct = zlib.compress(toc, 9); heap = hashlib.sha1(ct).digest() + heap[20:]
    return struct.pack(">4sHHQQI", b"xar!", 28, 1, len(ct), len(toc), 1) + ct + heap

def xar_read(data):
    """Return {path: bytes-or-None-for-directories}, verifying header, sha1 of the TOC and of every member."""
    magic, hs, ver, clen, ulen, alg = struct.unpack(">4sHHQQI", data[:28])
    if magic != b"xar!" or hs != 28 or ver != 1 or alg != 1: raise ValueError("bad xar header")
    toc = zlib.decompress(data[hs:hs + clen])
    if len(toc) != ulen: raise ValueError("xar TOC length differs from header")
    heap = data[hs + clen:]; r = ET.fromstring(toc).find("toc")
    if heap[:20] != hashlib.sha1(data[hs:hs + clen]).digest(): raise ValueError("xar TOC checksum mismatch")
    out = {}
    def walk(el, pre):
        for f in el.findall("file"):
            name = pre + f.findtext("name"); typ = f.findtext("type")
            if typ == "directory": out[name] = None; walk(f, name + "/")
            else:
                d = f.find("data"); off, ln = int(d.findtext("offset")), int(d.findtext("length")); b = heap[off:off + ln]
                if d.find("encoding").get("style") == "application/x-gzip": b = zlib.decompress(b)
                if hashlib.sha1(b).hexdigest() != d.find("extracted-checksum").text: raise ValueError("xar member checksum mismatch: " + name)
                out[name] = b
    walk(r, ""); return out

# ---------- UDIF disk image ----------
def _be(fmt, *a): return struct.pack(">" + fmt, *a)

def dmg_write(image, out, name="disk image", chunk_sectors=2048):
    """Wrap a raw disk image (bytes) into a read-only zlib UDIF (UDZO) in the layout of libdmg-hfsplus `dmg build`, the layout every Mac accepted (10.INIX-732).
    The HFS+ volume is the Apple_HFS partition of the image's own Apple partition map ("ER" at 0 or "PM" at 512; start and count in the block size of the DDM),
    or the whole image when it has no map. udif.hfs_udif writes the new DDM, partition map, driver partition, volume and free partition around it.
    NAME and CHUNK_SECTORS are kept for the callers and no longer used: the partition names and the chunk size are libdmg's."""
    vol = image
    if image[0:2] == b"ER" or image[512:514] == b"PM":
        bs = struct.unpack(">H", image[2:4])[0] if image[0:2] == b"ER" else 512
        n = struct.unpack(">I", image[bs + 4:bs + 8])[0]; es = [image[bs * (i + 1):bs * (i + 1) + 96] for i in range(n)]
        hfs = next((e for e in es if e[:2] == b"PM" and e[48:80].split(b"\0")[0] == b"Apple_HFS"), None)
        if hfs is None: raise ValueError("the Apple partition map has no Apple_HFS partition")
        st, ct = struct.unpack(">II", hfs[8:16]); vol = image[st * bs:(st + ct) * bs]
    from udif import hfs_udif
    return hfs_udif(vol, out)

def dmg_read(path, verify=True):
    """Return (raw image bytes, info dict) after checking trailer, plist, chunk table and CRC32; raise ValueError on any inconsistency."""
    d = open(path, "rb").read(); k = d[-512:]
    if k[:4] != b"koly": raise ValueError("no koly trailer")
    ver, hs, flags, _, dofs, dlen, _, _, segn, segc = struct.unpack(">IIIQQQQQII", k[4:64])
    if ver != 4 or hs != 512: raise ValueError("bad koly version or size")
    xofs, xlen = struct.unpack(">QQ", k[216:232]); dcrc = struct.unpack(">I", k[88:92])[0]
    total = struct.unpack(">Q", k[492:500])[0]; sofs, slen = struct.unpack(">QQ", k[296:312])  # code signature (rcodesign layout): between the plist and the koly
    if (xofs + xlen != sofs or sofs + slen != len(d) - 512 if slen else xofs + xlen != len(d) - 512) or dofs + dlen != xofs: raise ValueError("koly offsets inconsistent")
    if verify and zlib.crc32(d[dofs:dofs + dlen]) & 0xFFFFFFFF != dcrc: raise ValueError("data fork CRC32 mismatch")
    blkx = plistlib.loads(d[xofs:xofs + xlen])["resource-fork"]["blkx"]
    img = b""; nsec = 0; pcrcs = b""; tabs = []
    for part in blkx:
        m = part["Data"]
        if m[:4] != b"mish": raise ValueError("bad mish")
        first, count, _ = struct.unpack(">QQQ", m[8:32]); tabs.append((int(part["ID"]), first, count, struct.unpack(">I", m[36:40])[0], part.get("Name", ""))); n = struct.unpack(">I", m[200:204])[0]; mcrc = struct.unpack(">I", m[72:76])[0]
        part_img = b""
        for i in range(n):
            t, _, s, c, off, ln = struct.unpack(">IIQQQQ", m[204 + 40 * i:244 + 40 * i])
            if t == 0xFFFFFFFF: break
            if s != len(part_img) // 512: raise ValueError("chunk sectors not contiguous")
            raw = b"\0" * (c * 512) if t in (0, 2) else d[dofs + off:dofs + off + ln] if t == 1 else zlib.decompress(d[dofs + off:dofs + off + ln]) if t == 0x80000005 else None
            if raw is None or len(raw) != c * 512: raise ValueError("bad chunk %#x" % t)
            part_img += raw
        if len(part_img) // 512 != count: raise ValueError("partition sector count differs")
        ignore_only = all(struct.unpack(">I", m[204 + 40 * i:208 + 40 * i])[0] in (2, 0xFFFFFFFF) for i in range(n))  # libdmg and hdiutil store CRC 0 for an Apple_Free gap
        if zlib.crc32(part_img) & 0xFFFFFFFF != mcrc and not (ignore_only and mcrc == 0) and verify: raise ValueError("partition CRC32 mismatch")
        img += part_img; nsec += count; pcrcs += _be("I", mcrc)
    if nsec != total: raise ValueError("sector count differs from trailer")
    if verify and struct.unpack(">I", k[360:364])[0] != zlib.crc32(pcrcs) & 0xFFFFFFFF: raise ValueError("master CRC32 mismatch")
    return img, dict(sectors=total, partitions=len(blkx), crc32=dcrc, blkx=tabs, keys=list(plistlib.loads(d[xofs:xofs + xlen])["resource-fork"]))
