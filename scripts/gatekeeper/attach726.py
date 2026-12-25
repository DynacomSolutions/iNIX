#!/usr/bin/env python3
"""10.INIX-726: a Linux route for `hdiutil attach -nobrowse -readonly -mountpoint MNT IMAGE` and `hdiutil detach MNT`.

On a Mac, attach hands the image to the kernel's disk image driver, diskarbitrationd and the HFS+ file system. None of these exists
under dxrun (10.INIX-693: `hdiutil: attach failed - Device not configured`). This lane gives the same observable result by a Linux route,
in user space, with the standard library only:

  - the UDIF image is decoded (scripts/hfsdmg/udif_info.py: zlib, raw and zero chunks) into the whole disk, every blkx at its sector;
  - the partition map is read: Apple partition map (Inside Macintosh: Devices, "ER" driver descriptor and "PM" entries) or GPT;
  - the Apple_HFS partition's volume is written at MNT by dmg_read.extract_volume (TN1150), then made read-only (no write bits);
  - before it attaches, hdiutil checks the image. The lane does the same: the CRC32 of each blkx table's decoded data must equal the
    stored UDIF checksum, and the master checksum is the CRC32 of those stored checksums. It prints hdiutil's lines for this;
  - the lines printed have hdiutil's layout: the checksum lines, the scheme, then one line per partition with the mount point on the
    HFS one. The device number is printed as `diskN`: there is no device node;
  - the Mac oracle (run 42808374106) put no quarantine attribute on the files of a volume attached from a quarantined image, so the
    lane adds none either. It also refused (`hdiutil: attach failed - error -192`) an Apple partition map with 2048-byte blocks. xorriso wrote
    that map there before 10.INIX-732 (scripts/bundle/assemble.py make_macos_dmg now asks for 512-byte blocks), so the lane refuses that map too.

It is not Apple's hdiutil, and the observable result is checked against the Mac oracle (oracle726.sh) by live726.py compare.

  python3 -I scripts/gatekeeper/attach726.py attach IMAGE MNT
  python3 -I scripts/gatekeeper/attach726.py detach MNT
  python3 -I scripts/gatekeeper/attach726.py selftest
"""
import os, shutil, stat, struct, sys, tempfile, zlib

HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(os.path.dirname(HERE), "hfsdmg"))
import dmg_read, udif_info

MOUNT_QTN = "user.dxrun.mount.quarantine"  # 10.INIX-730: the mount's quarantine, which dxrun reports for its files (fs.c qtn_mount_value)
QTN = "user.darwin.com.apple.quarantine"  # dxrun's host attribute for the Darwin com.apple.quarantine (10.INIX-693, bsd.c do_xattr)
HFS_GUID = bytes.fromhex("005346480000aa11aa1100306543ecac")  # 48465300-0000-11AA-AA11-00306543ECAC, mixed-endian as stored on disk
GPT_NAMES = {HFS_GUID: "Apple_HFS", bytes.fromhex("28732ac11ff8d211ba4b00a0c93ec93b"): "EFI"}


class Unsupported(Exception): pass


def disk(path):
    """The whole disk of a UDIF image, every blkx table decoded at its first sector, and the lines that hdiutil prints for its checksums."""
    lines, stored = [], []
    try:
        im = udif_info.image(path)
        if not im.tables: raise Unsupported("no blkx tables")
        d = im.disk()
        for b in im.tables:
            name = b.get("Name", ""); want = struct.unpack_from(">I", b["Data"], 0x48)[0]; stored.append(want); got = disk_checksum(path, b["Data"], im.fork)
            if got != want: raise Unsupported(f"checksum of {name} is {got:08X}, the image says {want:08X} (hdiutil: checksum failed)")
            lines += [f"Checksumming {name}\u2026", f"{name + ':':>37} verified   CRC32 ${want:08X}"]
    except (ValueError, OSError, zlib.error, struct.error) as e: raise Unsupported(f"not a UDIF image that can be read: {e}")
    lines.append(f"verified   CRC32 ${zlib.crc32(b''.join(struct.pack('>I', c) for c in stored)) & 0xFFFFFFFF:08X}")
    return d, lines


def disk_checksum(path, blkx, fork_off):
    """The UDIF CRC covers decoded chunks in order, read in pieces; sparse ignore chunks contribute no bytes."""
    crc = 0; zeros = bytes(1 << 20)
    with open(path, "rb") as f:
        for i in range(struct.unpack_from(">I", blkx, 200)[0]):
            t, _c, _so, sc, co, cl = struct.unpack_from(">IIQQQQ", blkx, 204 + 40 * i); left = sc * 512
            if t == 0xFFFFFFFF: break
            if t in (2, 0x7FFFFFFE): continue
            if t == 0:
                while left: n = min(left, len(zeros)); crc = zlib.crc32(zeros[:n], crc); left -= n
                continue
            if t not in (1, 0x80000005): raise Unsupported(f"chunk type {t:#x} not decoded")
            for d in udif_info.pieces(f, fork_off + co, cl, t == 0x80000005):
                left -= len(d); crc = zlib.crc32(d, crc)
                if left < 0: break
            if left: raise Unsupported("decoded UDIF chunk has an unexpected size")
    return crc & 0xFFFFFFFF


MAP_MAX = 4 << 20  # bytes of a partition map. Linux refuses a larger GPT too (block/partitions/efi.c: KMALLOC_MAX_SIZE); a real map has 16 KiB


def partitions(d):
    """(scheme, [(type, byte offset, byte length)]) of the disk's partition map, in map order."""
    if len(d) < 1536: raise Unsupported(f"a disk of {len(d)} bytes")
    if d[0:2] == b"ER" or d[512:514] == b"PM":
        bs = struct.unpack(">H", d[2:4])[0] if d[0:2] == b"ER" else 512
        if bs != 512: raise Unsupported(f"an Apple partition map with {bs}-byte blocks: the Mac refuses it (hdiutil: attach failed - error -192)")
        out = []; n = struct.unpack(">I", d[bs + 4:bs + 8])[0] if d[bs:bs + 2] == b"PM" else 0
        if n * bs > MAP_MAX: raise Unsupported(f"an Apple partition map of {n} entries")
        for i in range(1, n + 1):
            e = d[i * bs:i * bs + 512]
            if e[:2] != b"PM": raise Unsupported(f"APM entry {i} has no PM signature")
            start, count = struct.unpack_from(">II", e, 8)
            out.append((e[48:80].split(b"\0")[0].decode("ascii", "replace"), start * bs, count * bs))
        if not out: raise Unsupported("an empty Apple partition map")
        return "Apple_partition_scheme", out
    if d[512:520] == b"EFI PART":
        lba, n, size = struct.unpack("<QII", d[584:600]); out = []
        if size < 128 or lba * 512 + n * size > len(d): raise Unsupported("the GUID partition table lies outside the disk")
        if n * size > MAP_MAX: raise Unsupported(f"a GUID partition table of {n} entries of {size} bytes")
        for i in range(n):
            e = d[lba * 512 + i * size:lba * 512 + (i + 1) * size]
            if e[:16] == b"\0" * 16: continue
            first, last = struct.unpack_from("<QQ", e, 32)
            out.append((GPT_NAMES.get(e[:16], e[:16].hex()), first * 512, (last - first + 1) * 512))
        return "GUID_partition_scheme", out
    if d[1024:1026] in (b"H+", b"HX"): return None, [("Apple_HFS", 0, len(d))]
    raise Unsupported("no Apple partition map, GPT or bare HFS+ volume")


def darwin_xattrs(p):
    """The attribute names a Darwin program sees on P under dxrun: the host's user.darwin.* names without the prefix (bsd.c do_xattr)."""
    return [x[len("user.darwin."):] for x in os.listxattr(p) if x.startswith("user.darwin.")]


def walk(top):
    for r, ds, fs in os.walk(top):
        for x in ds + fs: yield os.path.join(r, x)


def attach(image, mnt):
    d, lines = disk(image); scheme, parts = partitions(d)
    hfs = [p for p in parts if p[0] in ("Apple_HFS", "Apple_HFSX") and d[p[1] + 1024:p[1] + 1026] in (b"H+", b"HX")]
    if len(hfs) != 1: raise Unsupported(f"{len(hfs)} HFS+ partitions in the image")
    made, own = [], []  # what this call put there: folders, and entries of the mount point. After an error only these are removed
    try:
        todo = []; p = os.path.join(os.getcwd(), mnt.rstrip("/") or "/")
        while not os.path.lexists(p): todo.append(p); p = os.path.dirname(p)
        for p in reversed(todo): os.mkdir(p); made.append(p)
        if os.listdir(mnt): raise Unsupported(f"{mnt} is not empty")
        stage = tempfile.mkdtemp(prefix=".attach726-", dir=mnt); own.append(stage)
        dmg_read.extract_volume(dmg_read.Window(d, hfs[0][1], hfs[0][2]), stage)
        for x in os.listdir(stage):
            to = os.path.join(mnt, x)
            if os.path.lexists(to): raise Unsupported(f"{to} was made by another process")
            os.rename(os.path.join(stage, x), to); own.append(to)
        os.rmdir(stage)
    except BaseException as e:
        for p in own: shutil.rmtree(p, ignore_errors=True) if os.path.isdir(p) and not os.path.islink(p) else os.unlink(p)
        for p in reversed(made):
            try: os.rmdir(p)
            except OSError: break  # another process uses it
        if isinstance(e, (Unsupported, dmg_read.Unsupported, OSError)): raise Unsupported(f"not attached at {mnt}: {e}") from e
        raise
    # 10.INIX-730: a quarantined image gives a quarantined mount. The files get no attribute (the Mac lists none), but dxrun answers the
    # Quarantine policy for them with the image's value, as the Mac does (oracle730.sh), from this host attribute on the mount point
    try: os.setxattr(mnt, MOUNT_QTN, os.getxattr(image, QTN))
    except OSError: pass
    paths = [mnt] + list(walk(mnt))
    for p in reversed(paths):  # read-only, children before their folder
        if not os.path.islink(p): os.chmod(p, stat.S_IMODE(os.lstat(p).st_mode) & ~0o222)
    if scheme: lines.append(f"{'/dev/diskN':<20}\t{scheme:<31}\t")
    shown = [p for p in parts if p[0] not in ("Apple_Free", "Apple_Void")] if scheme else parts
    for i, p in enumerate(shown, 1):
        dev = f"/dev/diskNs{i}" if scheme else "/dev/diskN"
        lines.append(f"{dev:<20}\t{p[0]:<31}\t" + (os.path.realpath(mnt) if p is hfs[0] else ""))
    return lines


def detach(mnt):
    if not os.path.isdir(mnt): raise Unsupported(f"{mnt} is not attached")
    for p in [mnt] + list(walk(mnt)):
        if not os.path.islink(p): os.chmod(p, stat.S_IMODE(os.lstat(p).st_mode) | 0o200)
    shutil.rmtree(mnt)
    return ['"diskN" ejected.']


# hdiutil attach of the quarantined CatalystLab-notarised.dmg on the Mac (oracle726.sh, run 42808374106; mac-oracle.txt), device number
# written as N and the mount point as MNT
MAC_ATTACH = """Checksumming Driver Descriptor Map (DDM : 0)\u2026
     Driver Descriptor Map (DDM : 0): verified   CRC32 $6A56B9FF
Checksumming Apple (Apple_partition_map : 1)\u2026
     Apple (Apple_partition_map : 1): verified   CRC32 $3C75E4B6
Checksumming Macintosh (Apple_Driver_ATAPI : 2)\u2026
  Macintosh (Apple_Driver_ATAPI : 2): verified   CRC32 $C71C0011
Checksumming Mac_OS_X (Apple_HFS : 3)\u2026
            Mac_OS_X (Apple_HFS : 3): verified   CRC32 $DCDEFBE2
Checksumming  (Apple_Free : 4)\u2026
                    (Apple_Free : 4): verified   CRC32 $00000000
verified   CRC32 $47146623
/dev/diskN          \tApple_partition_scheme         \t
/dev/diskNs1        \tApple_partition_map            \t
/dev/diskNs2        \tApple_Driver_ATAPI             \t
/dev/diskNs3        \tApple_HFS                      \tMNT""".split("\n")


def selftest():
    global disk_checksum
    repo = os.path.dirname(os.path.dirname(HERE)); n = 0
    dmg = os.path.join(repo, "docs/research/artifacts/inix-591/CatalystLab-notarised.dmg")
    scheme, parts = partitions(disk(dmg)[0])
    assert scheme == "Apple_partition_scheme" and [p[0] for p in parts] == ["Apple_partition_map", "Apple_Driver_ATAPI", "Apple_HFS", "Apple_Free"], parts; n += 1
    t = tempfile.mkdtemp(prefix="inix726-")
    try:
        crc_img = os.path.join(t, "crc-input")
        first, last = b"A" * 512, b"B" * 512
        enc_first, enc_last = zlib.compress(first), zlib.compress(last)
        with open(crc_img, "wb") as f:
            f.write(enc_first + enc_last)
        crc_blkx = bytearray(204 + 40 * 4)
        struct.pack_into(">I", crc_blkx, 200, 4)
        struct.pack_into(">IIQQQQ", crc_blkx, 204, 0x80000005, 0, 0, 1, 0, len(enc_first))
        struct.pack_into(">IIQQQQ", crc_blkx, 244, 2, 0, 1, 1, 0, 0)
        struct.pack_into(">IIQQQQ", crc_blkx, 284, 0x80000005, 0, 2, 1, len(enc_first), len(enc_last))
        struct.pack_into(">IIQQQQ", crc_blkx, 324, 0xFFFFFFFF, 0, 0, 0, 0, 0)
        assert disk_checksum(crc_img, crc_blkx, 0) == zlib.crc32(first + last) & 0xFFFFFFFF
        n += 1
        img = os.path.join(t, "d.dmg"); shutil.copy(dmg, img); mnt = os.path.join(t, "mnt")
        try: os.setxattr(img, QTN, b"0083;6a000000;Safari;")  # quarantined, as in the oracle
        except OSError: pass
        lines = attach(img, mnt)
        assert [l.replace(os.path.realpath(mnt), "MNT") for l in lines] == MAC_ATTACH, lines; n += 1
        assert os.listdir(mnt) == ["IOSLab.app"] and os.path.isfile(os.path.join(mnt, "IOSLab.app/Contents/MacOS/IOSLab")); n += 1
        assert all(not (os.lstat(p).st_mode & 0o222) for p in [mnt] + list(walk(mnt)) if not os.path.islink(p)); n += 1
        assert not any(darwin_xattrs(p) for p in [mnt] + list(walk(mnt)) if not os.path.islink(p)), "the Mac shows no attribute on the volume"; n += 1
        assert os.getxattr(mnt, MOUNT_QTN) == os.getxattr(img, QTN), "10.INIX-730: the mount carries the image's quarantine for dxrun"; n += 1
        if os.getuid() != 0:
            try: open(os.path.join(mnt, "x"), "w"); raise AssertionError("wrote on the volume")
            except PermissionError: n += 1
        try: attach(img, mnt); raise AssertionError("attach on a used mount point")
        except Unsupported: n += 1
        assert detach(mnt) == ['"diskN" ejected.'] and not os.path.exists(mnt); n += 1
        real = disk_checksum
        disk_checksum = lambda path, blkx, fork: real(path, blkx, fork) ^ 1
        try: attach(img, mnt); raise AssertionError("attach with a bad checksum")
        except Unsupported as e: assert "checksum failed" in str(e); n += 1
        finally: disk_checksum = real
        apm2048 = bytearray(4096); apm2048[0:4] = b"ER\x08\x00"; apm2048[2048:2050] = b"PM"
        try: partitions(bytes(apm2048)); raise AssertionError("a 2048-byte Apple partition map")
        except Unsupported as e: assert "-192" in str(e); n += 1
        bad = bytearray(open(dmg, "rb").read()); bad[-512:-508] = b"xxxx"; open(img, "wb").write(bad)
        try: attach(img, mnt); raise AssertionError("attach without a koly trailer")
        except Unsupported: n += 1
    finally:
        for p in list(walk(t)):
            if not os.path.islink(p): os.chmod(p, 0o700)
        shutil.rmtree(t, ignore_errors=True)
    print(f"attach726 selftest: {n} checks OK")
    return 0


def main(a):
    if a[:1] == ["selftest"]: return selftest()
    try:
        if a[:1] == ["attach"] and len(a) == 3: print("\n".join(attach(a[1], a[2]))); return 0
        if a[:1] == ["detach"] and len(a) == 2: print("\n".join(detach(a[1]))); return 0
    except Unsupported as e:
        print(f"attach726: {e}", file=sys.stderr); return 1
    sys.exit(__doc__)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
