#!/usr/bin/env python3
"""10.INIX-796: Finder .DS_Store writer and reader (buddy allocator "Bud1" file, DSDB B-tree) and a version 2 Alias record, for the dmg Finder layout.
Formats: Wim Lewis's .DS_Store notes, Apple's Alias Manager AliasRecord. Standard library only.

  write(records) -> bytes        one leaf node; the layout of the ds_store package that dmgbuild ships, with Finder's own header size
  read(data) -> records          any valid tree (leaf and internal nodes); ValueError on any inconsistency
  buddy(data) -> dict            the allocator: blocks, table of contents, free lists. tiles() checks they cover [0, 2**31) once
  alias(...) / parse_alias(b)    Alias Manager record version 2, the value of a background picture alias
  layout_records(...)            the records of a dmg root folder: window, icon view, background, two icon positions

A record is (file name str, code 4 bytes, type 4 bytes, value). Value types: long and shor (int, 4 bytes), bool, blob (bytes), type (4 bytes),
ustr (str), comp and dutc (int, 8 bytes).
"""
import plistlib, struct

SPACE = 1 << 31
HEAD = b"\x00\x00\x10\x0c\x00\x00\x00\x87\x00\x00\x20\x0b\x00\x00\x00\x00"
INFO_AT, MASTER_AT, NODE_AT, NODE_SIZE = 2048, 32, 4096, 4096


def encode(rec):
    name, code, typ, v = rec; n = name.encode("utf-16-be"); out = struct.pack(">I", len(n) // 2) + n + code + typ
    if typ in (b"long", b"shor"): return out + struct.pack(">I", v)
    if typ == b"bool": return out + (b"\x01" if v else b"\x00")
    if typ == b"blob": return out + struct.pack(">I", len(v)) + v
    if typ == b"type": return out + v
    if typ == b"ustr": return out + struct.pack(">I", len(v)) + v.encode("utf-16-be")
    if typ in (b"comp", b"dutc"): return out + struct.pack(">Q", v)
    raise ValueError(f"unknown record type {typ!r}")


def decode(b, o):
    """(record, next offset) of the record at b[o:]."""
    def take(n):
        nonlocal o
        if n < 0 or o + n > len(b): raise ValueError("record runs past the end of the block")
        o += n; return b[o - n:o]
    n = struct.unpack(">I", take(4))[0]; name = take(2 * n).decode("utf-16-be"); code = take(4); typ = take(4)
    if typ in (b"long", b"shor"): v = struct.unpack(">I", take(4))[0]
    elif typ == b"bool": v = take(1) != b"\x00"
    elif typ == b"blob": v = take(struct.unpack(">I", take(4))[0])
    elif typ == b"type": v = take(4)
    elif typ == b"ustr": v = take(2 * struct.unpack(">I", take(4))[0]).decode("utf-16-be")
    elif typ in (b"comp", b"dutc"): v = struct.unpack(">Q", take(8))[0]
    else: raise ValueError(f"unknown record type {typ!r}")
    return (name, code, typ, v), o


def order(records): return sorted(records, key=lambda r: (r[0].lower(), r[1]))


def write(records):
    recs = order(records); body = b"".join(encode(r) for r in recs)
    if 8 + len(body) > NODE_SIZE: raise ValueError(f"{len(recs)} records do not fit in one {NODE_SIZE} byte node")
    addrs = [INFO_AT | 11, MASTER_AT | 5, NODE_AT | 12]
    free = [[] for _ in range(32)]
    for k in list(range(6, 11)) + list(range(13, 31)): free[k] = [1 << k]
    info = struct.pack(">II", 3, 0) + b"".join(struct.pack(">I", addrs[i] if i < 3 else 0) for i in range(256))
    info += struct.pack(">IB", 1, 4) + b"DSDB" + struct.pack(">I", 1) + b"".join(struct.pack(">I", len(f)) + b"".join(struct.pack(">I", x) for x in f) for f in free)
    master = struct.pack(">5I", 2, 0, len(recs), 1, NODE_SIZE)
    f = bytearray(4 + NODE_AT + NODE_SIZE); f[0:4] = struct.pack(">I", 1); f[4:8] = b"Bud1"; f[8:20] = struct.pack(">III", INFO_AT, INFO_AT, INFO_AT); f[20:36] = HEAD
    f[4 + INFO_AT:4 + INFO_AT + len(info)] = info; f[4 + MASTER_AT:4 + MASTER_AT + 20] = master
    node = struct.pack(">II", 0, len(recs)) + body; f[4 + NODE_AT:4 + NODE_AT + len(node)] = node
    out = bytes(f); tiles(buddy(out)); return out


def _u32(b, o):
    if o < 0 or o + 4 > len(b): raise ValueError("read past the end of the file")
    return struct.unpack_from(">I", b, o)[0]


def buddy(data):
    """{"blocks": [(address, size)], "toc": {name: block number}, "free": [[address] x 32], "root": None} of the allocator file (read() sets root)."""
    if len(data) < 36 or _u32(data, 0) != 1 or data[4:8] != b"Bud1": raise ValueError("not a Bud1 file")
    off, size, off2 = struct.unpack_from(">III", data, 8)
    if off != off2: raise ValueError("the two info block addresses differ")
    if size < 8 or off + 4 + size > len(data): raise ValueError("info block outside the file")
    b = data[off + 4:off + 4 + size]; n = _u32(b, 0)
    if n > 1 << 16: raise ValueError("too many blocks")
    padded = -(-n // 256) * 256; ents = [_u32(b, 8 + 4 * i) for i in range(padded)]; p = 8 + 4 * padded
    blocks = [(e & ~0x1f, 1 << (e & 0x1f)) for e in ents[:n]]; toc = {}; cnt = _u32(b, p); p += 4
    for _ in range(cnt):
        if p >= len(b): raise ValueError("table of contents runs past the info block")
        ln = b[p]; toc[b[p + 1:p + 1 + ln].decode("latin-1")] = _u32(b, p + 1 + ln); p += 5 + ln
    free = []
    for _ in range(32):
        c = _u32(b, p); p += 4
        if c > 1 << 20: raise ValueError("free list too long")
        free.append([_u32(b, p + 4 * i) for i in range(c)]); p += 4 * c
    return {"blocks": blocks, "toc": toc, "free": free, "root": None}


def tiles(info):
    """Header [0, 32), the blocks and the free lists cover [0, 2**31) exactly once. Raises ValueError otherwise."""
    spans = [(0, 32)] + list(info["blocks"]) + [(a, 1 << k) for k, f in enumerate(info["free"]) for a in f]; at = 0
    for a, s in sorted(spans):
        if a != at: raise ValueError(f"gap or overlap at {at} (next span starts at {a})")
        at = a + s
    if at != SPACE: raise ValueError(f"spans end at {at}, not {SPACE}")
    return True


def block(data, info, i):
    if not 0 <= i < len(info["blocks"]): raise ValueError(f"block number {i} out of range")
    a, s = info["blocks"][i]
    if a + 4 + s > len(data): raise ValueError(f"block {i} lies outside the file")
    return data[a + 4:a + 4 + s]


def read(data):
    info = buddy(data)
    if "DSDB" not in info["toc"]: raise ValueError("no DSDB entry in the table of contents")
    m = block(data, info, info["toc"]["DSDB"]); root, levels, nrec, nnode, page = struct.unpack_from(">5I", m, 0); out = []; seen = set()
    def walk(i, depth):
        if i in seen or depth > 32: raise ValueError("loop in the tree")
        seen.add(i); nd = block(data, info, i); p, cnt = struct.unpack_from(">II", nd, 0); o = 8
        if p == 0:
            for _ in range(cnt): r, o = decode(nd, o); out.append(r)
        else:
            for _ in range(cnt):
                walk(_u32(nd, o), depth + 1); r, o = decode(nd, o + 4); out.append(r)
            walk(p, depth + 1)
    walk(root, 0)
    if len(out) != nrec: raise ValueError(f"{len(out)} records found, the master block says {nrec}")
    info["root"] = info["blocks"][root]; return out


# --- Alias Manager record, version 2 ---

FIXED = ">h28pI2shI64pII4s4shhI2s10s"


def _pas(s, n): return s.replace(":", "/").encode("utf-8")[:n]


def _tag(t, d): return struct.pack(">HH", t, len(d)) + d + (b"\x00" if len(d) & 1 else b"")


def _ustr(s): return struct.pack(">H", len(s)) + s.encode("utf-16-be")


def alias(volname, vol_date, name, cnid, date, folder, folder_cnid):
    """Version 2 alias of the file `name` (catalog ID cnid, HFS date) in the top-level folder `folder` (ID folder_cnid) of the volume `volname`."""
    fx = struct.pack(FIXED, 0, _pas(volname, 27), vol_date, b"H+", 5, folder_cnid, _pas(name, 63), cnid, date, b"\0" * 4, b"\0" * 4, -1, -1, 0, b"\0\0", b"\0" * 10)
    assert 8 + len(fx) == 150, len(fx)
    fo, vn, nm = folder.replace(":", "/"), volname.replace(":", "/"), name.replace(":", "/")
    body = (_tag(0, fo.encode()) + _tag(16, struct.pack(">Q", vol_date << 16)) + _tag(17, struct.pack(">Q", date << 16)) + _tag(1, struct.pack(">I", folder_cnid))
            + _tag(2, f"{vn}:{fo}:{nm}".encode()) + _tag(14, _ustr(name)) + _tag(15, _ustr(volname)) + _tag(18, f"/{fo}/{nm}".encode()) + _tag(19, f"/Volumes/{vn}".encode())
            + struct.pack(">Hh", 0xFFFF, 0))
    return struct.pack(">4xHH", 8 + len(fx) + len(body), 2) + fx + body


def parse_alias(b):
    if len(b) < 150: raise ValueError("alias shorter than its fixed part")
    ln, ver = struct.unpack_from(">HH", b, 4)
    if ver != 2: raise ValueError(f"alias version {ver}, not 2")
    if ln != len(b): raise ValueError(f"alias length field {ln}, data {len(b)}")
    kind, vn, vd, fs, _dt, fcnid, nm, cnid, date = struct.unpack_from(FIXED, b, 8)[:9]; tags = {}; p = 150
    while True:
        if p + 4 > len(b): raise ValueError("alias tags run past the end")
        t, n = struct.unpack_from(">Hh", b, p); p += 4
        if t == 0xFFFF: break
        if n < 0 or p + n > len(b): raise ValueError("alias tag runs past the end")
        tags[t] = b[p:p + n]; p += n + (n & 1)
    d = lambda t: tags[t].decode("utf-8") if t in tags else None
    return {"version": ver, "kind": kind, "volname": vn.decode("utf-8", "replace"), "vol_date": vd, "fs": fs, "folder_cnid": fcnid, "name": nm.decode("utf-8", "replace"),
            "cnid": cnid, "date": date, "tags": tags, "folder": d(0), "carbon_path": d(2), "posix_path": d(18), "mount": d(19)}


# --- the records of a dmg root folder ---

def _plist(d): return plistlib.dumps(d, fmt=plistlib.FMT_BINARY)


def layout_records(volname, vol_date, app_name, layout, bg=None):
    """layout: {"window": (w, h), "window_pos": (x, y), "app": (x, y), "applications": (x, y), "icon_size", "text_size"}.
    bg: {"name", "cnid", "date", "folder_cnid"} of /.background/NAME in the image, or None. Iloc x and y are the icon centre in the window."""
    (w, h), (x, y) = layout["window"], layout["window_pos"]
    bwsp = {"WindowBounds": "{{%d, %d}, {%d, %d}}" % (x, y, w, h), "ShowToolbar": False, "ShowStatusBar": False, "ShowSidebar": False, "ShowPathbar": False,
            "ShowTabView": False, "ContainerShowSidebar": False, "PreviewPaneVisibility": False, "SidebarWidth": 0}
    icvp = {"viewOptionsVersion": 1, "backgroundType": 2 if bg else 0, "backgroundColorRed": 1.0, "backgroundColorGreen": 1.0, "backgroundColorBlue": 1.0, "gridOffsetX": 0.0,
            "gridOffsetY": 0.0, "gridSpacing": 100.0, "arrangeBy": "none", "showIconPreview": True, "showItemInfo": False, "labelOnBottom": True,
            "textSize": float(layout["text_size"]), "iconSize": float(layout["icon_size"]), "scrollPositionX": 0.0, "scrollPositionY": 0.0}
    if bg: icvp["backgroundImageAlias"] = alias(volname, vol_date, bg["name"], bg["cnid"], bg["date"], ".background", bg["folder_cnid"])
    iloc = lambda p: struct.pack(">IIII", p[0], p[1], 0xFFFFFFFF, 0xFFFF0000)
    return [(".", b"bwsp", b"blob", _plist(bwsp)), (".", b"icvl", b"type", b"icnv"), (".", b"icvp", b"blob", _plist(icvp)), (".", b"vSrn", b"long", 1),
            (".", b"vstl", b"type", b"icnv"), (app_name, b"Iloc", b"blob", iloc(layout["app"])), ("Applications", b"Iloc", b"blob", iloc(layout["applications"]))]
