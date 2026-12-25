#!/usr/bin/env python3
"""Read-only parser for Assets.car (BOM container + CoreUI trees); rendition-key comparison for 4.INIX-018.
Usage: car.py dump FILE.car | compare A.car B.car | --self-test.
Format sources: Timac 2018 reverse engineering, xtool-org/AssetKit docs/coreui-970-format.md, checked against actool output (docs/research/inix-018-assets.md)."""
import json, struct, sys
from collections import Counter

ATTR = {1: "element", 2: "part", 3: "size", 4: "direction", 6: "value", 7: "appearance", 8: "dimension1", 9: "dimension2", 10: "state", 11: "layer",
        12: "scale", 13: "localization", 14: "presentation_state", 15: "idiom", 16: "subtype", 17: "identifier", 18: "previous_value", 19: "previous_state",
        20: "hue", 21: "glyph_weight", 22: "glyph_size", 23: "graphic_class", 24: "memory_class", 25: "graphics_feature_set", 26: "display_gamut", 27: "deployment_target"}
PIXEL = lambda v: struct.pack("<I", v)[::-1].decode("latin1") if v else ""

class CarError(Exception): pass

class Bom:
    def __init__(self, data):
        if data[:8] != b"BOMStore": raise CarError("not a BOMStore")
        if len(data) < 32:
            raise CarError("truncated BOM header")
        self.d = data
        _, _, index_offset, index_length, vo, vl = struct.unpack_from(">IIIIII", data, 8)
        if index_length < 4 or index_offset + index_length > len(data):
            raise CarError("truncated BOM block index")
        n, = struct.unpack_from(">I", data, index_offset)
        if 4 + 8 * n > index_length:
            raise CarError("truncated BOM block index entries")
        self.idx = []
        for i in range(n):
            offset, length = struct.unpack_from(">II", data, index_offset + 4 + 8 * i)
            if offset + length > len(data):
                raise CarError(f"block {i} outside file")
            self.idx.append((offset, length))
        n, = struct.unpack(">I", data[vo:vo + 4]); p = vo + 4; self.vars = {}
        for _ in range(n):
            b, l = struct.unpack(">IB", data[p:p + 5]); self.vars[data[p + 5:p + 5 + l].decode()] = b; p += 5 + l
    def block(self, i):
        a, l = self.idx[i]
        return self.d[a:a + l]
    def tree(self, name):  # yields (key_bytes_or_block, value_bytes) from a BOM tree, following leaf pages
        t = self.block(self.vars[name])
        if t[:4] != b"tree": raise CarError(name + ": not a tree")
        node, bsize = struct.unpack(">II", t[8:16])
        while True:
            pg = self.block(node); leaf, cnt, fwd, _ = struct.unpack(">HHII", pg[:12])
            if leaf: break
            node, = struct.unpack(">I", pg[12:16])  # first child of an inner page: leftmost descent
        out = []
        while True:
            for i in range(cnt):
                v, k = struct.unpack(">II", pg[12 + 8 * i:20 + 8 * i]); out.append((k, v))
            if not fwd: break
            pg = self.block(fwd); leaf, cnt, fwd, _ = struct.unpack(">HHII", pg[:12])
        return out

def atlases(data, names=False):
    """{(scale, idiom, subtype, gray, dimension1): ((sheet width, height, name), [member rectangles (x, y, w, h)])} read from the raw 1003 and 1004 renditions of an actool car; names=True appends the rendition name of each member."""
    b = Bom(data); kf = b.block(b.vars["KEYFORMAT"]); n, = struct.unpack("<I", kf[8:12]); toks = struct.unpack(f"<{n}I", kf[12:12 + 4 * n]); sheets, members = {}, {}
    for kb, vb in b.tree("RENDITIONS"):
        key, c = b.block(kb), b.block(vb); k = {ATTR[t]: v for t, v in zip(toks, struct.unpack(f"<{n}H", key[:2 * n]))}
        layout, = struct.unpack("<H", c[36:38]); tl, = struct.unpack("<I", c[168:172])
        if layout == 1004:
            sheets[(k.get("scale", 0), k.get("idiom", 0), k.get("subtype", 0), k.get("graphics_feature_set", 0), k.get("dimension1", 0))] = (*struct.unpack("<II", c[12:20]), c[40:168].split(b"\0")[0].decode())
        if layout == 1003:
            t, p = c[184:184 + tl], 0
            while p < len(t):
                tag, ln = struct.unpack("<II", t[p:p + 8])
                if tag == 1010:
                    body = t[p + 8:p + 8 + ln]; x, y, w, h = struct.unpack("<4I", body[8:24]); m, = struct.unpack("<H", body[26:28]); pr = struct.unpack(f"<{m // 2}H", body[30:30 + m]); a = dict(zip(pr[0::2], pr[1::2]))
                    members.setdefault((a.get(12, 0), a.get(15, 0), a.get(16, 0), a.get(25, 0), a.get(8, 0)), []).append((x, y, w, h, c[40:168].split(b"\0")[0].decode()) if names else (x, y, w, h))
                p += 8 + ln
    return {sk: (v, members.get(sk, [])) for sk, v in sheets.items()}

def parse(data):
    try: return _parse(data)
    except (struct.error, IndexError, KeyError, UnicodeDecodeError) as e: raise CarError(f"malformed car: {e!r}")

def _parse(data):
    bom = Bom(data); hdr = bom.block(bom.vars["CARHEADER"])
    if hdr[:4] != b"RATC": raise CarError("CARHEADER magic")
    kf = bom.block(bom.vars["KEYFORMAT"])
    if kf[:4] != b"tmfk": raise CarError("KEYFORMAT magic")
    n, = struct.unpack("<I", kf[8:12]); toks = list(struct.unpack(f"<{n}I", kf[12:12 + 4 * n]))
    ver = struct.unpack("<IIII", hdr[4:20])  # coreui, storage, schema? (observed order)
    facets = {}
    for k, v in bom.tree("FACETKEYS"):
        name = bom.block(k); val = bom.block(v)
        cnt, = struct.unpack("<H", val[4:6]); facets[name.decode()] = {ATTR.get(a, f"attr{a}"): x for a, x in (struct.unpack("<HH", val[6 + 4 * i:10 + 4 * i]) for i in range(cnt))}
    appearances = {}
    if "APPEARANCEKEYS" in bom.vars:
        for k, v in bom.tree("APPEARANCEKEYS"): appearances[bom.block(k).decode()] = struct.unpack("<H", bom.block(v)[:2])[0]
    ids = {f["identifier"]: n for n, f in facets.items() if "identifier" in f}
    rend = []
    for k, v in bom.tree("RENDITIONS"):
        key = bom.block(k); csi = bom.block(v)
        if csi[:4] != b"ISTC": raise CarError("CSI magic")
        a = {ATTR.get(t, f"attr{t}"): x for t, x in zip(toks, struct.unpack(f"<{len(toks)}H", key[:2 * len(toks)]))}
        flags, w, h, sc, pf, cs = struct.unpack("<IIIII I", csi[8:32])
        layout, = struct.unpack("<H", csi[36:38]); name = csi[40:168].split(b"\0")[0].decode("latin1")
        rend.append({"key": a, "name": name, "facet": ids.get(a.get("identifier")), "layout": layout, "width": w, "height": h, "scale_pct": sc, "pixel_format": PIXEL(pf), "flags": flags, "bytes": len(csi)})
    return {"header": {"coreui": ver[0], "storage": ver[1]}, "keyformat": [ATTR.get(t, f"attr{t}") for t in toks], "appearances": appearances, "facets": facets, "renditions": rend, "vars": sorted(bom.vars)}

DROP = ("identifier", "dimension1", "dimension2")  # identifier is a name hash that differs between writers; dimensions index atlas packing

def sig(r, deep):
    k = [r["facet"] or r["name"], sorted((a, v) for a, v in r["key"].items() if a not in DROP and v)]  # a zero value equals an absent attribute: keyformats differ in width between catalogues
    return json.dumps(k + ([r["layout"], r["pixel_format"]] if deep else []))

def compare(a, b, deep=False):
    """Multiset comparison of renditions by (facet name, key attributes[, layout, pixel format]); atlas ZZZZPackedAsset renditions are skipped."""
    keep = lambda c: Counter(sig(r, deep) for r in c["renditions"] if not r["name"].startswith("ZZZZPackedAsset") and not (r["facet"] or "").startswith("ZZZZPackedAsset"))
    ca, cb = keep(a), keep(b)
    return {"identical": ca == cb, "common": sum((ca & cb).values()), "only_a": sorted((ca - cb).elements()), "only_b": sorted((cb - ca).elements())}

if __name__ == "__main__":
    if sys.argv[1:2] == ["dump"]: print(json.dumps(parse(open(sys.argv[2], "rb").read()), indent=1))
    elif sys.argv[1:2] == ["compare"]:
        c = compare(parse(open(sys.argv[2], "rb").read()), parse(open(sys.argv[3], "rb").read()), "--deep" in sys.argv); print(json.dumps({**c, "only_a": c["only_a"][:5], "only_b": c["only_b"][:5], "n_only_a": len(c["only_a"]), "n_only_b": len(c["only_b"])}, indent=1)); sys.exit(0 if c["identical"] else 1)
    else: sys.exit(__doc__)
