"""UDIF disk image of one HFS+ volume, byte for byte the layout of libdmg-hfsplus `dmg build` (10.INIX-732). Python standard library only.

A Mac refused our earlier single-blkx dmg (hdiutil imageinfo: Bad file descriptor) and accepted every dmg that libdmg wrote (pinned commit 7ac55ec6, built by
scripts/distribute/dist.py). This is a port of buildDmg (dmg/dmglib.c) with createDriverDescriptorMap, createApplePartitionMap, writeATAPI, writeFreePartition
(dmg/partition.c), insertBLKX (dmg/io.c), the checksums (dmg/checksum.c) and the resources (dmg/resources.c). Same sector layout, same chunk size and zlib level,
same field values. Two values differ on purpose, and hfs_udif takes libdmg's as arguments; with them the file is libdmg's, every byte (selftest124.py, mo-hoxru0):
  segment ID  libdmg writes four rand() values without a seed, so all its images have one ID; here it is the MD5 of the volume
  digest      the SHA-1 in nsiz: libdmg's code uses 64-bit longs in a 64-byte workspace and so writes another value; here it is the true SHA-1 of the volume
The code signature fields stay 0 (rcodesign fills them).
Sectors: DDM 0, partition map 1..63, ATAPI driver 64..71, volume from 72, then 10 free sectors."""
import base64, hashlib, struct, zlib

DDM, APM, ATAPI, FREE, USER = 1, 63, 8, 10, 72  # sizes in sectors; USER = DDM + APM + ATAPI is the first sector of the volume
CHUNK = 0x200  # sectors per run (SECTORS_AT_A_TIME)
H = '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE plist PUBLIC "-//Apple Computer//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n<plist version="1.0">\n<dict>\n'
PLST = b"\0" * 517 + b"\1\0\1" + b"\0" * 512  # plstData of libdmg: 1032 bytes, bytes 517 and 519 are 1
F = "</dict>\n</plist>\n"
i32 = lambda v: (v & 0xFFFFFFFF) - (1 << 32) if v & 0x80000000 else v & 0xFFFFFFFF  # C printf("%d") of a uint32_t

def b64(d, tabs, width):
    """libdmg convertBase64: TABS tab characters, a line break plus TABS tabs after every WIDTH + 1 characters, a final line break. No break follows a last '='."""
    z = base64.b64encode(d).decode(); o = "\t" * tabs; n = 0
    for i, c in enumerate(z):
        o += c
        if i == len(z) - 1 and c == "=": break
        if n == width: o += "\n" + "\t" * tabs; n = 0
        else: n += 1
    return o + "\n"

def mk(c0, data):
    """MKBlockChecksum: for each big-endian dword d, c0 = d + rotl32(c0, 1), modulo 2^32. A run of zero dwords only rotates."""
    for o in range(0, len(data) // 4 * 4, 1 << 16):
        c = data[o:o + (1 << 16)]
        if not c.strip(b"\0"): r = (len(c) // 4) % 32; c0 = ((c0 << r) | (c0 >> (32 - r))) & 0xFFFFFFFF if r else c0; continue
        for d in struct.unpack(">%dI" % (len(c) // 4), c[:len(c) // 4 * 4]): c0 = (d + ((c0 >> 31) | (c0 << 1))) & 0xFFFFFFFF
    return c0

def blkx(df, raw, first, desc, block):
    """insertBLKX: compress RAW in runs of 512 sectors with zlib at the default level (stored when it would not shrink to fewer sectors), append to the data fork DF.
    Returns (mish table, CRC32 of RAW, MKBlock checksum of RAW). The run offsets are absolute: the data start of the table is 0."""
    n = len(raw) // 512; runs = b""; cur = 0
    for s in range(0, n, CHUNK):
        c = min(CHUNK, n - s); r = raw[s * 512:(s + c) * 512]; z = zlib.compress(r, -1)
        if len(z) // 512 > c: t, z = 1, r
        else: t = 0x80000005
        runs += struct.pack(">IIQQQQ", t, 0, s, c, len(df), len(z)); df += z
    runs += struct.pack(">IIQQQQ", 0xFFFFFFFF, 0, n, 0, len(df), 0); crc = zlib.crc32(raw) & 0xFFFFFFFF
    t = b"mish" + struct.pack(">IQQQIIIIIIII", 1, first, n, 0, 0x208, desc, 0, 0, 0, 0, 0, 0) + ck(crc) + struct.pack(">I", n // CHUNK + (n % CHUNK > 0) + 1) + runs
    return t, crc, mk(0, raw) if block else 0

def ck(c): return struct.pack(">II", 2, 32) + struct.pack(">I", c) + b"\0" * 124  # UDIFChecksum: CRC32 type, 32 words, the first one set

def nsiz(vol, part, bsum, sha=None, size=0, date=0, sig=0):
    """writeNSizResource. The volume entry writes its signature under a second `bytes` key; libdmg does that, so does this."""
    o = H
    if sha: o += "\t<key>SHA-1-digest</key>\n\t<data>\n" + b64(sha, 1, 42) + "\t</data>\n"
    o += "\t<key>block-checksum-2</key>\n\t<integer>%d</integer>\n" % i32(bsum)
    if vol: o += "\t<key>bytes</key>\n\t<integer>%d</integer>\n\t<key>date</key>\n\t<integer>%d</integer>\n" % (i32(size), i32(date))
    o += "\t<key>part-num</key>\n\t<integer>%d</integer>\n\t<key>version</key>\n\t<integer>6</integer>\n" % part
    if vol: o += "\t<key>bytes</key>\n\t<integer>%d</integer>\n" % i32(sig)
    return (o + F).encode()

def resources(rs):
    """writeResources. RS is [(key, [(attributes, id, name, data)])]."""
    o = H + "\t<key>resource-fork</key>\n\t<dict>\n"
    for k, items in rs:
        o += "\t\t<key>%s</key>\n\t\t<array>\n" % k
        for a, i, n, d in items:
            o += "\t\t\t<dict>\n\t\t\t\t<key>Attributes</key>\n\t\t\t\t<string>0x%04x</string>\n\t\t\t\t<key>Data</key>\n\t\t\t\t<data>\n" % a + b64(d, 4, 43)
            o += "\t\t\t\t</data>\n\t\t\t\t<key>ID</key>\n\t\t\t\t<string>%d</string>\n\t\t\t\t<key>Name</key>\n\t\t\t\t<string>%s</string>\n\t\t\t</dict>\n" % (i, n)
        o += "\t\t</array>\n"
    return (o + "\t</dict>\n" + F).encode()

def hfs_udif(volume, out, segment_id=None, digest=None):
    """Write the UDIF OUT around VOLUME (bytes of one HFS+ volume, padded with zeros to 512). Returns OUT. segment_id (16 bytes), digest (20 bytes): see above.
    The partition size is len(VOLUME), whatever the header says (a damaged header must still be written, so check.py can refuse it). With an H+ or HX header
    that matches the length the result is libdmg's. Without a header the layout is the same and the header-derived fields are 0."""
    hdr = volume[1024:1026] in (b"H+", b"HX") and len(volume) >= 1024 + 52; sig = struct.unpack(">H", volume[1024:1026])[0] if hdr else 0
    date, bs, tb, fb = struct.unpack(">IIII", volume[1024 + 20:1024 + 24] + volume[1024 + 40:1024 + 52]) if hdr else (0, 0, 0, 0)
    vol = volume + b"\0" * (-len(volume) % 512); ns = len(vol) // 512; vt = b"Apple_HFSX" if sig == 0x4858 else b"Apple_HFS"; df = bytearray(); rs = {}
    ddm = struct.pack(">HHIHHIHIHH", 0x4552, 512, ns + DDM + APM + ATAPI + FREE, 0, 0, 0, 1, DDM + APM, 4, 0x701).ljust(512, b"\0")
    ents = [(b"Apple", b"Apple_partition_map", DDM, APM, APM, 3, 0, 0, 0), (b"Macintosh", b"Apple_Driver_ATAPI", DDM + APM, ATAPI, 4, 0x303, 0x800, 0xFFFF, 0x444D4D59),
            (b"Mac_OS_X", vt, USER, ns, ns, 0x40000033, 0, 0, 0x676F6F6E), (b"", b"Apple_Free", USER + ns, FREE, 0, 0, 0, 0, 0)]
    apm = b"".join(struct.pack(">HHIII32s32sIIIIIIIIII16sI", 0x504D, 0, 4, st, ct, nm, ty, 0, dc, sts, 0, bsz, 0, 0, 0, 0, cs, b"", bc).ljust(512, b"\0") for nm, ty, st, ct, dc, sts, bsz, cs, bc in ents)
    apm = apm.ljust(APM * 512, b"\0"); atapi = b"\0" * (ATAPI * 512)
    blk = []; csum = []; ns_ = {}  # ns_: partition number -> nsiz record
    t, crc, m = blkx(df, ddm, 0, 0xFFFFFFFF, False); blk.append((0x50, -1, "Driver Descriptor Map (DDM : 0)", t, crc))
    for i, (nm, raw, first) in enumerate((("Apple (Apple_partition_map : 1)", apm, DDM), ("Macintosh (Apple_Driver_ATAPI : 2)", atapi, DDM + APM))):
        t, crc, m = blkx(df, raw, first, i, True); blk.append((0x50, i, nm, t, crc)); csum.append((0, i, "", struct.pack(">HII", 1, 2, m))); ns_[i] = nsiz(False, i, m)
    t, crc, m = blkx(df, vol, USER, 2, True); sha = digest or hashlib.sha1(vol).digest()
    blk.append((0x50, 2, "Mac_OS_X (%s : 3)" % vt.decode(), t, crc)); csum.append((0, 2, "", struct.pack(">HII", 1, 2, m)))
    ns_[2] = nsiz(True, 2, m, sha, (tb - fb) * bs, date, sig)
    fr = b"mish" + struct.pack(">IQQQIIIIIIII", 1, USER + ns, FREE, 0, 0, 3, 0, 0, 0, 0, 0, 0) + ck(0) + struct.pack(">I", 2) + struct.pack(">IIQQQQ", 2, 0, 0, FREE, len(df), 0) + struct.pack(">IIQQQQ", 0xFFFFFFFF, 0, FREE, 0, len(df), 0)
    blk.append((0x50, 3, " (Apple_Free : 4)", fr, 0))
    sz = struct.pack(">HIIB255sIIIIHH", 5, 1, 0, 0, b"", 0, 0, date, 0, sig, 1)
    pl = resources([("blkx", [(a, i, n, t) for a, i, n, t, _ in blk]), ("cSum", csum), ("nsiz", [(0, i, "", ns_[i]) for i in (0, 2, 1)]), ("plst", [(0x50, 0, "", PLST)]), ("size", [(0, 0, "", sz)])])
    dcrc = zlib.crc32(bytes(df)) & 0xFFFFFFFF; master = zlib.crc32(b"".join(struct.pack(">I", c) for *_, c in blk)) & 0xFFFFFFFF
    koly = b"koly" + struct.pack(">IIIQQQQQII", 4, 512, 1, 0, 0, len(df), 0, 0, 1, 1) + (segment_id or hashlib.md5(vol).digest()) + ck(dcrc) + struct.pack(">QQ", len(df), len(pl)) + b"\0" * 120
    koly += ck(master) + struct.pack(">IQ", 1, ns + DDM + APM + ATAPI + FREE) + b"\0" * 12
    assert len(koly) == 512, len(koly)
    open(out, "wb").write(bytes(df) + pl + koly); return out
