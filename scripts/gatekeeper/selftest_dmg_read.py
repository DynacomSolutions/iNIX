#!/usr/bin/env python3
"""mo-v3vqcw: dmg_read.py and attach726.py on HFS+ volumes whose structures lie (offline). The good volume is the committed applink756.dmg; each case edits a copy of it."""
import os, shutil, struct, sys, tempfile, tracemalloc

HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE)); sys.path.insert(0, HERE)
import attach726, dmg_read

GOOD = bytes(dmg_read.hfs_partition(os.path.join(REPO, "scripts/distribute/fixtures/applink756.dmg"))[:])
CAT = 1024 + 272; fails = []


def check(name, ok, why=""):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f": {why}"))
    if not ok: fails.append(name)


top = tempfile.mkdtemp(prefix="dmgread-", dir=os.environ.get("INIX_TEST_TMPDIR") or None); n = 0
try:
    def extract(vol):
        global n
        n += 1; d = os.path.join(top, str(n)); return dmg_read.extract_volume(vol, d), d

    apps, d = extract(GOOD); files = sorted(os.path.relpath(os.path.join(r, f), d) for r, _, fs in os.walk(d) for f in fs)
    check("good volume", len(apps) == 1 and "A.app/Contents/MacOS/A" in files, files)
    block, recs = dmg_read.catalog(GOOD); rec = max((r for _, _, r in recs if r[:2] == b"\0\2"), key=lambda r: struct.unpack_from(">Q", r, 88)[0]); at = GOOD.index(rec[:200]) + 88
    check("one record", GOOD.count(rec[:200]) == 1)
    blocks = len(GOOD) // block

    def refused(name, *edits):
        v = bytearray(GOOD)
        for off, raw in edits: v[off:off + len(raw)] = raw
        try: extract(bytes(v))
        except dmg_read.Unsupported: check(name, True); return
        except Exception as e: check(name, False, f"{type(e).__name__}: {e}"); return
        check(name, False, "extracted")

    whole = struct.pack(">II", 0, blocks)
    refused("eight extents of the whole volume", (at, struct.pack(">QII", len(GOOD) * 8, 0, blocks * 8) + whole * 8))
    refused("a file larger than its extents", (at, struct.pack(">Q", struct.unpack_from(">Q", rec, 88)[0] + (1 << 40))))
    refused("an extent outside the volume", (at + 16, struct.pack(">I", 1 << 31)))
    refused("a file as large as the volume, beside the others", (at, struct.pack(">QII", len(GOOD) // block * block, 0, blocks) + whole + bytes(56)))
    refused("a catalog larger than its extents", (CAT, struct.pack(">Q", 1 << 50)))
    refused("a block size of zero", (1024 + 40, bytes(4)))
    start = struct.unpack_from(">I", GOOD, CAT + 16)[0] * block; first, size = struct.unpack_from(">I4xH", GOOD, start + 24); node = start + first * size
    refused("a node with more records than fit", (node + 10, b"\xff\xff"))
    refused("two records at one offset", (node + size - 4, GOOD[node + size - 2:node + size]))
    rec0 = node + struct.unpack_from(">H", GOOD, node + size - 2)[0]
    refused("a name longer than its key", (rec0 + 6, b"\xff\xff"))
    refused("a key longer than its record", (rec0, b"\x7f\xff"))
    refused("a node size of zero", (start + 32, bytes(2)))

    # record types: a short record and an unknown type are refused, and the leaf chain must end
    kind = rec0 + 2 + struct.unpack_from(">H", GOOD, rec0)[0]
    refused("a record of an unknown type", (kind, b"\0\x09"))
    refused("a leaf chain that does not end", (node, struct.pack(">I", first)))

    # a catalog of many records is walked, not kept: 16 MiB of file records in a volume that holds nothing else
    ns = 4096; count = (ns - 16) // (10 + 248 + 2); nodes = (16 << 20) // ns
    def leaf(i):
        nd = bytearray(ns); nd[0:4] = struct.pack(">I", i + 1 if i + 1 < nodes else 0); nd[8] = 0xFF; nd[10:12] = struct.pack(">H", count)
        for r in range(count):
            o = 14 + 258 * r; nd[o:o + 10] = struct.pack(">HIHH", 8, 99, 1, 65); nd[o + 10:o + 12] = b"\0\2"; nd[ns - 2 * (r + 1):ns - 2 * r] = struct.pack(">H", o)
        nd[ns - 2 * (count + 1):ns - 2 * count] = struct.pack(">H", 14 + 258 * count); return bytes(nd)
    head = bytearray(ns); head[1024:1026] = b"H+"; head[1064:1068] = struct.pack(">I", ns); head[CAT:CAT + 80] = struct.pack(">QII", nodes * ns, 0, nodes) + struct.pack(">II", 1, nodes) + bytes(56)
    h0 = bytearray(ns); h0[14:44] = struct.pack(">HIIIIH", 1, 1, 0, 1, nodes - 1, ns) + bytes(10)
    big = bytes(head) + bytes(h0) + b"".join(leaf(i) for i in range(1, nodes))
    tracemalloc.start(); records = sum(1 for _ in dmg_read.catalog(big)[1]); apps, d = extract(big); peak = tracemalloc.get_traced_memory()[1]; tracemalloc.stop()
    check("many records", records == count * (nodes - 1) and apps == [] and os.listdir(d) == [] and peak < 6 << 20, (records, peak))

    # the partition map: a table of millions of entries is refused before it is read
    gpt = bytearray(1024); gpt[512:520] = b"EFI PART"; gpt[512 + 72:512 + 88] = struct.pack("<QII", 2, (8 << 20) // 128, 128)
    apm = bytearray(16 << 20); apm[0:4] = b"ER\x02\0"; apm[512:520] = b"PM\0\0" + struct.pack(">I", 30000)
    for name, disk in (("a GPT of 65536 entries", bytes(gpt) + bytes(8 << 20)), ("an Apple map of 30000 entries", bytes(apm))):
        try: attach726.partitions(disk); check(name, False, "read")
        except attach726.Unsupported as e: check(name, "entries" in str(e), e)

    # a failed attach leaves the mount point as it was: absent, or an empty folder, also behind a symlink
    real_disk, real_volume = attach726.disk, dmg_read.extract_volume
    def half(_vol, dest): os.mkdir(dest + "/d"); open(dest + "/d/f", "w").close(); os.symlink("/etc", dest + "/l"); raise dmg_read.Unsupported("late error")
    attach726.disk, dmg_read.extract_volume = (lambda _p: (GOOD, [])), half
    try:
        own = os.path.join(top, "own"); os.mkdir(own); ln = os.path.join(top, "ln"); os.symlink("own", ln); new = os.path.join(top, "new")
        for name, m, stays in (("own folder", own, True), ("linked folder", ln, True), ("new folder", new, False)):
            try: attach726.attach("x.dmg", m); check("late error, " + name, False, "attached")
            except attach726.Unsupported as e: check("late error, " + name, "late error" in str(e) and os.path.lexists(m) == stays and os.listdir(own) == [], e)
        nofolder = os.path.join(top, "file"); open(nofolder, "w").close()
        try: attach726.attach("x.dmg", nofolder); check("a file as mount point", False, "attached")
        except attach726.Unsupported: check("a file as mount point", os.path.isfile(nofolder))
    finally: attach726.disk, dmg_read.extract_volume = real_disk, real_volume

    # only what attach made is removed: a file of another process stays, new parent folders go, and any error cleans up
    def other(vol, dest): real_volume(vol, dest); open(os.path.join(os.path.dirname(dest), "theirs"), "w").close(); raise dmg_read.Unsupported("late error")
    def clash(vol, dest): real_volume(vol, dest); os.mkdir(os.path.join(os.path.dirname(dest), "A.app"))
    def memory(vol, dest): open(dest + "/part", "w").close(); raise MemoryError
    attach726.disk = lambda _p: (GOOD, [])
    try:
        for name, stub, want in (("a file of another process", other, ["theirs"]), ("a folder of another process", clash, ["A.app"]), ("no memory left", memory, [])):
            m = os.path.join(top, "m-" + name.replace(" ", "-")); os.mkdir(m); dmg_read.extract_volume = stub
            try: attach726.attach("x.dmg", m); check(name, False, "attached")
            except (attach726.Unsupported, MemoryError) as e: check(name, os.listdir(m) == want and all(not os.path.isdir(os.path.join(m, x)) or os.listdir(os.path.join(m, x)) == [] for x in want), (e, os.listdir(m)))
        dmg_read.extract_volume = half
        try: attach726.attach("x.dmg", os.path.join(top, "p1/p2/m")); check("new parent folders", False, "attached")
        except attach726.Unsupported: check("new parent folders", not os.path.lexists(os.path.join(top, "p1")))
        dmg_read.extract_volume = real_volume; m = os.path.join(top, "q1/m"); attach726.attach("x.dmg", m)
        check("an attached volume", sorted(os.listdir(m)) == sorted(os.listdir(os.path.join(top, "1"))) and "A.app" in os.listdir(m), os.listdir(m)); attach726.detach(m)
    finally: attach726.disk, dmg_read.extract_volume = real_disk, real_volume

    # names: a slash on the disk is a colon, and a name that no file can have is refused, never left out
    fw = "F.framework".encode("utf-16-be")
    def renamed(ch): v = bytearray(GOOD); i = v.find(fw); assert i > 0; v[i + 2:i + 4] = ch.encode("utf-16-be"); return bytes(v)
    _, d = extract(renamed("/")); check("a slash in a name", any("F:framework" in ds for _, ds, _ in os.walk(d)))
    for name, ch in (("a colon in a name", ":"), ("a NUL in a name", "\0")):
        try: extract(renamed(ch)); check(name, False, "extracted")
        except dmg_read.Unsupported: check(name, True)
    refused("a hard link", (at - 88 + 48, b"hlnkhfs+"))

    # a refused volume leaves no mount folder
    mnt = os.path.join(top, "mnt"); real = attach726.disk; attach726.disk = lambda _p: (GOOD[:CAT] + struct.pack(">Q", 1 << 50) + GOOD[CAT + 8:], [])
    try: attach726.attach("x.dmg", mnt); check("attach", False, "attached")
    except attach726.Unsupported: check("attach", not os.path.exists(mnt), "the mount folder is still there")
    finally: attach726.disk = real
finally: shutil.rmtree(top, ignore_errors=True)
sys.exit(1 if fails else 0)
