#!/usr/bin/env python3
"""Apple's `ditto -c -k --norsrc ROOT OUT.zip`, the last command of an Xcode export (it writes the .ipa), byte for byte on Linux (mo-ogshjc).

  python3 -I ditto_zip.py write [--keep-parent] [--utc-offset SECONDS] ROOT OUT.zip   pack a directory as ditto does (times, modes and order as on a Mac)
  python3 -I ditto_zip.py verify FILE...                                              rebuild each ditto archive from its own members and compare every byte
  python3 -I ditto_zip.py --self-test

ditto writes one fixed container, so the archive is a function of the tree: paths, modes, owners, access and modification times, contents and the time zone.
  order      a directory entry, then its content; the names of one directory in the order APFS returns them (order_key), not alphabetical
  directory  version needed 1.0, stored, no flags; 'UX' extra field
  file       version needed 2.0, deflate of zlib level 6, flag 8: crc and sizes are 0 in the local header and follow the data (PK 07 08); 'UX' extra field
  empty file version needed 1.0, stored, no flags, no data and nothing behind it; 'UX' extra field
  symlink    version needed 1.0, the target stored, crc and sizes in the local header, no extra field
  all        version made by 2.1 on UNIX, external attributes mode << 16 | 0x4000, no comments; DOS time is the local time rounded up to an even second
  'UX'       the Info-ZIP type 1 field: access and modification time (local header: then user and group ID)

Measured, not guessed: `verify` rebuilds the public Xcode exports and ditto archives listed in parity_oracles.json to the same bytes. Four cases are in none of them:
an empty file, a name that is not ASCII, a time before 1980 and a time after 2037. Their members equal those of Apple's own ditto (macOS 26), which ran on Linux. The
order of names that are not ASCII comes from APFS, so it needs a Mac: scripts/ci/macos27_verify.sh captures it.
`write` packs as with --norsrc, which an Xcode export passes; verify also knows archives with extended attributes ("._" members, or __MACOSX/ with --sequesterRsrc).
Not covered: more than 65,535 members or 4 GiB. `save` then writes a standard zip64 archive and says so. Standard library only.
"""
import argparse, hashlib, io, os, stat, struct, sys, unicodedata, zlib

OWNER = (501, 20)  # the first user account of a Mac and the group staff: what an export made on a developer's Mac records
COUNT, FIELD = 0xFFFF, 1 << 32  # what the 16-bit and 32-bit fields of the format hold


class TooBig(ValueError): """The archive passes COUNT or FIELD. ditto lets the fields wrap then, and a reader that trusts them loses members."""


# ---------- directory order ----------
_CRC32C = []
for _i in range(256):
    _c = _i
    for _ in range(8): _c = (_c >> 1) ^ 0x82F63B78 if _c & 1 else _c >> 1
    _CRC32C.append(_c)


def order_key(name, case_sensitive=False):
    """Sort key of NAME among its siblings. ditto reads a directory in the order of the file system. APFS keeps directory records in a B-tree keyed by a 22-bit hash
    (CRC-32C, without the final inversion, of the decomposed name as UTF-32; case-folded unless the volume is case-sensitive), then the length, then the name."""
    s = unicodedata.normalize("NFD", name)
    if not case_sensitive: s = unicodedata.normalize("NFD", s.casefold())
    c = 0xFFFFFFFF
    for b in s.encode("utf-32-le"): c = _CRC32C[(c ^ b) & 255] ^ (c >> 8)
    raw = name.encode("utf-8", "surrogateescape")
    return (c & 0x3FFFFF) << 10 | (len(raw) + 1) & 0x3FF, raw


# ---------- writer ----------
class Member:
    """One path of the tree. data: the content of a file or the target of a symlink (bytes, or a function that reads them when they are packed); None for a directory."""
    __slots__ = ("path", "mode", "atime", "mtime", "uid", "gid", "data")

    def __init__(self, path, mode, atime, mtime, data=None, uid=OWNER[0], gid=OWNER[1]):
        self.path, self.mode, self.atime, self.mtime, self.data, self.uid, self.gid = path, mode, int(atime), int(mtime), data, uid, gid


def deflate(data):
    c = zlib.compressobj(6, zlib.DEFLATED, -15, 8, zlib.Z_DEFAULT_STRATEGY); return c.compress(data) + c.flush()


def deflate_is_reference():
    """False when Python is linked to a zlib that makes other deflate streams (zlib-ng, zlib-rs): such an archive unpacks the same but has other bytes than Apple's."""
    text = b"".join(b"%d:%s;" % (i * i % 977, b"iNIX"[: i % 5]) for i in range(4000))
    return hashlib.sha256(deflate(text)).hexdigest() == "fa5ccc52588ca19787d69732d2a4096dc00157f7824fdef4bb225c17a1c5fa79"


def dos_time(mtime, utc_offset=0):
    """(time, date) words: the local time, rounded up to an even second. Before 1980 the first DOS date; the year has 7 bits, so 2108 becomes 1980 again."""
    import calendar, time
    t = mtime + utc_offset; t += t & 1
    if t < calendar.timegm((1980, 1, 1, 0, 0, 0)): return 0, 0x21
    y, mo, d, h, mi, s = time.gmtime(t)[:6]
    return h << 11 | mi << 5 | s >> 1, (y - 1980 << 9 | mo << 5 | d) & 0xFFFF


def ordered(members, case_sensitive=False, doubles=False):
    """MEMBERS (any order) as ditto visits them. A missing parent directory is an error: ditto never writes a path without its directory.
    doubles: the archive was made without --norsrc. Then a "._name" member (AppleDouble, the extended attributes of name) follows its file, or the content of its directory.
    With --sequesterRsrc it is below __MACOSX/, and a directory there comes when its first file needs it."""
    kids = {}; by = {}; aside = {}
    for m in members:
        if m.path in by or m.path in aside: raise ValueError("two members have the path " + m.path)
        if doubles and m.path.split("/")[0] == "__MACOSX": aside[m.path] = m; continue
        by[m.path] = m; kids.setdefault(m.path.rpartition("/")[0], []).append(m)

    def place(m):
        name = m.path.rpartition("/")[2]; double = doubles and name.startswith("._"); return order_key(name[2:] if double else name, case_sensitive), double

    def after(m):
        folder, _, name = ("__MACOSX/" + m.path).rpartition("/"); double = aside.pop(f"{folder}/._{name}", None)
        if double: yield from (x for x in [aside.pop("/".join(folder.split("/")[:i + 1]), None) for i in range(folder.count("/") + 1)] if x); yield double
    for p in kids:
        if p and (p not in by or not stat.S_ISDIR(by[p].mode)): raise ValueError("no directory entry for " + p)
    out = []; todo = [iter(sorted(kids.get("", []), key=place))]
    while todo:
        m = next(todo[-1], None)
        if m is None: todo.pop(); continue
        out.append(m)
        if aside: todo.append(after(m))
        if m.path in kids: todo.append(iter(sorted(kids[m.path], key=place)))
    if aside: raise ValueError(f"{min(aside)}: no file that it belongs to")
    return out


def pack(members, utc_offset=0, case_sensitive=False, doubles=False):
    """The archive bytes. utc_offset: seconds east of UTC of the Mac that runs ditto, or a function of the modification time (summer time)."""
    out = io.BytesIO(); write(out, members, utc_offset, case_sensitive, doubles); return out.getvalue()


def write(out, members, utc_offset=0, case_sensitive=False, doubles=False):
    """Write the archive to the binary file OUT, one member in memory at a time."""
    zone = utc_offset if callable(utc_offset) else lambda _t: utc_offset
    central = bytearray(); n = at = 0; members = ordered(members, case_sensitive, doubles)
    if len(members) > COUNT: raise TooBig(f"{len(members)} members")
    for m in members:
        isdir, link = stat.S_ISDIR(m.mode), stat.S_ISLNK(m.mode)
        name = (m.path + "/" * isdir).encode("utf-8", "surrogateescape"); t, d = dos_time(m.mtime, zone(m.mtime)); content = m.data() if callable(m.data) else m.data
        times = struct.pack("<II", m.atime & 0xFFFFFFFF, m.mtime & 0xFFFFFFFF)  # 32 bits: a time after January 2038 wraps
        if isdir or not content or link:  # ditto stores an empty file; it compresses every other one
            body = content or b""; crc = zlib.crc32(body); need, flag, method = 10, 0, 0; tail = b""; packed = body; head = (crc, len(body), len(body))
        else:
            body = content; crc = zlib.crc32(body); packed = deflate(body); need, flag, method = 20, 8, 8; head = (0, 0, 0)
            tail = struct.pack("<4sIII", b"PK\7\x08", crc, len(packed), len(body)) if len(body) < FIELD else b""
        if max(len(body), at + len(packed)) >= FIELD: raise TooBig(m.path + " passes the 4 GiB of a zip")
        ux = b"" if link else b"UX" + struct.pack("<H", 8) + times; uxl = b"" if link else b"UX" + struct.pack("<H", 12) + times + struct.pack("<HH", m.uid & 0xFFFF, m.gid & 0xFFFF)
        local = struct.pack("<4sHHHHHIIIHH", b"PK\3\4", need, flag, method, t, d, *head, len(name), len(uxl)) + name + uxl
        for part in (local, packed, tail): out.write(part)
        central += struct.pack("<4sHHHHHHIIIHHHHHII", b"PK\1\2", 0x0315, need, flag, method, t, d, crc, len(packed), len(body), len(name), len(ux), 0, 0, 0, m.mode << 16 | 0x4000, at) + name + ux
        at += len(local) + len(packed) + len(tail); n += 1
    if at + len(central) >= FIELD: raise TooBig("the archive passes 4 GiB")
    out.write(central); out.write(struct.pack("<4sHHHHIIH", b"PK\5\6", 0, 0, n, n, len(central), at, 0))


def save(path, members, utc_offset=0):
    """Write the archive file PATH. Returns None, or the reason when it is not ditto's layout: a big archive becomes a zip64 one, which every reader opens."""
    try:
        with open(path, "wb") as f: write(f, members, utc_offset)
        return None
    except TooBig as e: why = str(e)
    import time, zipfile
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for m in ordered(members):
            isdir, link = stat.S_ISDIR(m.mode), stat.S_ISLNK(m.mode); zi = zipfile.ZipInfo(m.path + "/" * isdir, time.gmtime(min(max(m.mtime + utc_offset, 315532800), 4354819198))[:6])
            zi.create_system = 3; zi.external_attr = m.mode << 16 | 0x10 * isdir; zi.compress_type = zipfile.ZIP_STORED if isdir or link else zipfile.ZIP_DEFLATED
            z.writestr(zi, b"" if isdir else m.data() if callable(m.data) else m.data)
    return why + ": a zip64 archive, not the layout of Apple's ditto"


def scan(root, prefix="", when=None, owner=OWNER):
    """The members below directory ROOT, stored below PREFIX. when: one time for every member, or None for the times on disk (whole seconds).
    The access time recorded is the modification time: reading the tree to pack it would change the real one."""
    out = []
    def add(p, arc):
        st = os.lstat(p); t = int(st.st_mtime) if when is None else when
        if stat.S_ISDIR(st.st_mode):
            out.append(Member(arc, st.st_mode, t, t, None, *owner))
            for n in os.listdir(p): add(os.path.join(p, n), arc + "/" + n)
        elif stat.S_ISLNK(st.st_mode): out.append(Member(arc, stat.S_IFLNK | 0o755, t, t, os.fsencode(os.readlink(p)), *owner))
        elif stat.S_ISREG(st.st_mode): out.append(Member(arc, st.st_mode, t, t, lambda: _content(p), *owner))
        else: raise ValueError(p + " is not a file, a directory or a symlink")
    for n in os.listdir(root): add(os.path.join(root, n), prefix + n)
    return out


def _content(path):
    with open(path, "rb") as f: return f.read()


# ---------- reader ----------
def read(data):
    """(members in archive order, {modification time: UTC offset}) of a ditto archive. ValueError for any other zip."""
    i = data.rfind(b"PK\5\6")
    if i < 0: raise ValueError("not a zip archive")
    _, _, _, n, _, p, _ = struct.unpack("<HHHHIIH", data[i + 4:i + 22]); out = []; zones = {}
    import calendar
    for _ in range(n):
        if data[p:p + 4] != b"PK\1\2": raise ValueError("bad central directory")
        made, _, _, method, t, d, crc, csz, usz, nl, el, cl, _, _, attr, off = struct.unpack("<HHHHHHIIIHHHHHII", data[p + 4:p + 46])
        name = data[p + 46:p + 46 + nl].decode("utf-8", "surrogateescape"); ux = data[p + 46 + nl:p + 46 + nl + el]; p += 46 + nl + el + cl; mode = attr >> 16
        if made != 0x0315 or attr & 0xFFFF != 0x4000 or data[off:off + 4] != b"PK\3\4": raise ValueError(f"{name}: not written by ditto")
        lnl, lel = struct.unpack("<HH", data[off + 26:off + 30]); lx = data[off + 30 + lnl:off + 30 + lnl + lel]; at = off + 30 + lnl + lel; raw = data[at:at + csz]
        body = zlib.decompress(raw, -15) if method == 8 else raw
        if len(body) != usz or zlib.crc32(body) != crc: raise ValueError(f"{name}: damaged data")
        shown = calendar.timegm((1980 + (d >> 9), d >> 5 & 15, d & 31, t >> 11, t >> 5 & 63, (t & 31) * 2))
        if stat.S_ISLNK(mode): atime = mtime = shown; uid, gid = OWNER; zones.setdefault(mtime, 0)
        else:
            if ux[:4] != b"UX\x08\0" or lx[:4] != b"UX\x0c\0" or len(lx) != 16: raise ValueError(f"{name}: no UX extra field")
            atime, mtime = struct.unpack("<ii", ux[4:12]); uid, gid = struct.unpack("<HH", lx[12:16]); zones[mtime] = shown - mtime - (mtime & 1)
        out.append(Member(name.rstrip("/"), mode, atime, mtime, None if stat.S_ISDIR(mode) else body, uid, gid))
    return out, zones


def verify(path):
    """(True, note) when pack() makes the same bytes from the members of PATH. Taken from the file: paths, modes, owners, times, contents and the time zone."""
    with open(path, "rb") as f: data = f.read()
    members, zones = read(data)
    doubles = any(m.path.rpartition("/")[2].startswith("._") for m in members)
    mine = pack(members[::-1], lambda t: zones[t], doubles=doubles)  # reversed: the order must come from order_key, not from the file
    links = sum(stat.S_ISLNK(m.mode) for m in members); note = f"{len(members)} members, {links} symlinks, {len(data)} bytes" + ", made without --norsrc" * doubles
    if mine == data: return True, note
    at = next((i for i, (a, b) in enumerate(zip(mine, data)) if a != b), min(len(mine), len(data)))
    return False, f"{note}; first difference at byte {at}, {len(mine)} bytes rebuilt"


# ---------- self-test ----------
def self_test():
    import tempfile, zipfile
    bad = []
    def ok(name, cond, note=""):
        print(("ok   " if cond else "FAIL ") + name + ("" if cond else f" ({note})")); bad.extend([] if cond else [name])
    def refused(name, fn, text):
        try: fn(); ok(name, False, "accepted")
        except ValueError as e: ok(name, text in str(e), e)
    ok("the deflate streams of this Python are those of the reference zlib", deflate_is_reference(), "another zlib: archives unpack the same but differ from Apple's")
    # orders read from real Xcode exports
    for want in (["BCSymbolMaps", "Payload"], ["Payload", "Symbols"]): ok("order of " + ", ".join(want), sorted(want[::-1], key=order_key) == want, sorted(want, key=order_key))
    ok("the order ignores case on a default volume", order_key("Info.plist")[0] >> 10 == order_key("INFO.PLIST")[0] >> 10 and order_key("Info.plist", True)[0] != order_key("INFO.PLIST", True)[0])
    # every byte of a small archive, written out by hand: odd second, so the DOS time is rounded up
    D, F, L = stat.S_IFDIR | 0o755, stat.S_IFREG | 0o644, stat.S_IFLNK | 0o755; T = 1700000001
    got = pack([Member("P/l", L, T, T, b"f"), Member("P", D, T, T), Member("P/f", F, T - 5, T, b"hello hello hello")])
    dos = struct.pack("<HH", 22 << 11 | 13 << 5 | 11, 43 << 9 | 11 << 5 | 14); ut = struct.pack("<ii", T, T); uf = struct.pack("<ii", T - 5, T); own = b"\xf5\1\x14\0"
    z = deflate(b"hello hello hello"); crc = struct.pack("<I", zlib.crc32(b"hello hello hello")); lc = struct.pack("<I", zlib.crc32(b"f")); n = struct.pack
    loc = {"P": b"PK\3\4\x0a\0\0\0\0\0" + dos + bytes(12) + b"\2\0\x10\0P/UX\x0c\0" + ut + own,
           "P/f": b"PK\3\4\x14\0\x08\0\x08\0" + dos + bytes(12) + b"\3\0\x10\0P/fUX\x0c\0" + uf + own + z + b"PK\7\x08" + crc + n("<II", len(z), 17),
           "P/l": b"PK\3\4\x0a\0\0\0\0\0" + dos + lc + b"\1\0\0\0\1\0\0\0\3\0\0\0P/lf"}
    cen = {"P": (b"\x0a\0\0\0\0\0" + dos + bytes(12) + b"\2\0\x0c\0", D, b"P/UX\x08\0" + ut),
           "P/f": (b"\x14\0\x08\0\x08\0" + dos + crc + n("<II", len(z), 17) + b"\3\0\x0c\0", F, b"P/fUX\x08\0" + uf),
           "P/l": (b"\x0a\0\0\0\0\0" + dos + lc + b"\1\0\0\0\1\0\0\0\3\0\0\0", L, b"P/l")}
    names = ["P"] + sorted(["P/f", "P/l"], key=lambda x: order_key(x[2:])); body = b""; cd = b""
    for x in names: a, m, t = cen[x]; cd += b"PK\1\2\x15\3" + a + bytes(6) + n("<II", m << 16 | 0x4000, len(body)) + t; body += loc[x]
    ok("a directory, a file and a symlink have the bytes written out by hand", got == body + cd + b"PK\5\6\0\0\0\0\3\0\3\0" + n("<IIH", len(cd), len(body), 0))
    with zipfile.ZipFile(io.BytesIO(got)) as zf: ok("another zip reader opens it", zf.testzip() is None and zf.read("P/f") == b"hello hello hello" and [i.filename for i in zf.infolist()] == ["P/"] + names[1:])
    ok("the time zone moves only the DOS time", dos_time(T, 3600)[0] - dos_time(T)[0] == 1 << 11 and dos_time(0) == (0, 0x21))
    late = [Member("a", F, 1 << 31, 1 << 31, b"x"), Member("b", F, 2208988800, 4354819201, b"y")]; back = {m.path: (m.atime, m.mtime) for m in read(pack(late))[0]}
    ok("times after 2037 wrap in 32 bits", back == {"a": (-(1 << 31),) * 2, "b": (2208988800 - (1 << 32), 4354819201 - (1 << 33) + (1 << 32))} and dos_time(4354819201) == (1, 0x21), back)  # the last one is in 2108
    got = pack([Member("e", F, 0, 0, b"", 501, 20)]); lo = b"PK\3\4\x0a\0\0\0\0\0\0\0\x21\0" + bytes(12) + b"\1\0\x10\0eUX\x0c\0" + bytes(8) + n("<HH", 501, 20); ce = b"PK\1\2\x15\3\x0a\0\0\0\0\0\0\0\x21\0" + bytes(12) + b"\1\0\x0c\0" + bytes(6) + n("<II", F << 16 | 0x4000, 0) + b"eUX\x08\0" + bytes(8)
    ok("an empty file of 1970 is stored and has the first DOS date", got == lo + ce + b"PK\5\6\0\0\0\0\1\0\1\0" + n("<IIH", len(ce), len(lo), 0), got.hex())
    refused("a path without its directory", lambda: pack([Member("a/b", F, T, T, b"")]), "no directory entry")
    refused("the same path twice", lambda: pack([Member("a", F, T, T, b""), Member("a", F, T, T, b"")]), "two members")
    with tempfile.TemporaryDirectory(prefix="ditto-zip-", dir=os.environ.get("INIX_TEST_TMPDIR") or None) as d:
        r = os.path.join(d, "r"); os.makedirs(os.path.join(r, "Payload/A.app")); f = os.path.join(r, "Payload/A.app/x")
        with open(f, "wb") as h: h.write(b"x" * 5000)
        os.chmod(f, 0o755); os.symlink("x", os.path.join(r, "Payload/A.app/y")); one = pack(scan(r, when=T), 7200); out = os.path.join(d, "o.zip")
        ok("the same tree gives the same bytes", one == pack(scan(r, when=T), 7200)); ok("a mode change changes them", os.chmod(f, 0o644) or one != pack(scan(r, when=T), 7200))
        def check(b):
            with open(out, "wb") as h: h.write(b)
            return verify(out)
        ok("verify accepts it, with its time zone", check(one)[0], check(one)[1])
        for name, value in (("COUNT", 3), ("FIELD", 200)):  # the limits, made small
            true = globals()[name]; globals()[name] = value
            try: note = save(out, scan(r, when=T))
            finally: globals()[name] = true
            with zipfile.ZipFile(out) as zf: got = {i.filename: (i.external_attr >> 16, i.compress_type, zf.read(i)) for i in zf.infolist()}
            ok(f"more than {name} gives a zip64 archive that says so", "zip64" in (note or "") and got == {"Payload/": (os.stat(r + "/Payload").st_mode, 0, b""), "Payload/A.app/": (os.stat(r + "/Payload/A.app").st_mode, 0, b""), "Payload/A.app/x": (F, 8, b"x" * 5000), "Payload/A.app/y": (L, 0, b"x")}, f"{note} {got}")
        ok("save writes ditto's bytes, without a note", save(out, scan(r, when=T), 7200) is None and verify(out)[0])
        i = one.find(b"PK\1\2"); worse = bytearray(one); worse[i + 36] ^= 1  # internal attributes: not taken from the file by read()
        ok("verify finds one changed byte", not check(bytes(worse))[0])
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as zf: zf.writestr("a", "b")
        refused("verify refuses a zip of another program", lambda: check(b.getvalue()), "not written by ditto")
        tree = [Member("d", D, T, T), Member("d/b", F, T, T, b"b"), Member("d/a", F, T, T, b"a"), Member("d/c", D, T, T), Member("d/c/x", F, T, T, b"x")]; near = [Member("d/._a", F, T, T, b"q"), Member("d/._c", F, T, T, b"q"), Member("._d", F, T, T, b"q")]
        aside = [Member("__MACOSX/" + m.path, F, T, T, b"q") for m in near] + [Member("__MACOSX", D, T, T), Member("__MACOSX/d", D, T, T)]
        for name, more in (("beside their files", near), ("below __MACOSX (--sequesterRsrc)", aside)):
            b = pack(tree + more, doubles=True); order = [m.path for m in read(b)[0]]; own = lambda p: ("__MACOSX/" if more is aside else "") + p
            ok("extended attributes " + name, order.index(own("d/._a")) - order.index("d/a") == (3 if more is aside and order.index("d/a") < order.index("d/c") else 1) and order[-1] == own("._d") and order.index(own("d/._c")) > order.index("d/c/x") and check(b)[0], " ".join(order))
        refused("attributes without their file", lambda: pack(tree + [Member("__MACOSX", D, T, T), Member("__MACOSX/._z", F, T, T, b"q")], doubles=True), "no file that it belongs to")
    print("ditto_zip self-test:", "FAILED " + ", ".join(bad) if bad else "passed"); return bool(bad)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Apple's ditto zip container, byte for byte"); ap.add_argument("--self-test", action="store_true"); sub = ap.add_subparsers(dest="cmd")
    w = sub.add_parser("write"); w.add_argument("root"); w.add_argument("out"); w.add_argument("--keep-parent", action="store_true"); w.add_argument("--utc-offset", type=int, default=0)
    v = sub.add_parser("verify"); v.add_argument("file", nargs="+"); a = ap.parse_args(argv)
    if a.self_test: return self_test()
    if a.cmd == "write":
        top = []; prefix = ""
        if a.keep_parent:
            st = os.stat(a.root); base = os.path.basename(os.path.abspath(a.root)); top = [Member(base, st.st_mode, st.st_mtime, st.st_mtime)]; prefix = base + "/"
        members = top + scan(a.root, prefix)  # before OUT exists, in case it lies in ROOT
        try:
            with open(a.out, "wb") as f: write(f, members, a.utc_offset)
        except TooBig as e: sys.exit(f"ditto_zip: {e}: what ditto writes then is not known")
        with open(a.out, "rb") as f: print(f"{hashlib.sha256(f.read()).hexdigest()}  {a.out}")
        return 0
    if a.cmd != "verify": ap.error("give a command: write, verify or --self-test")
    bad = 0
    for p in a.file:
        try: same, note = verify(p)
        except (OSError, ValueError, zlib.error, struct.error) as e: same, note = False, str(e)
        print(("same " if same else "DIFF ") + p + ": " + note); bad += not same
    return bool(bad)


if __name__ == "__main__": sys.exit(main())
