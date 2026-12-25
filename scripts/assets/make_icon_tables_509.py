#!/usr/bin/env python3
"""4.INIX-509: build scripts/assets/icon_tables_509.bin, the measured base images of actool's flattened icon renders, from the cars of the icon503 probe runs.
  make_icon_tables_509.py DIR26 DIR27 [OUT]      DIR26 / DIR27: extract_oracle.py output of the icon503 runs (Xcode 26.0 and 27.0) with the cars of fillonly-black, fillonly-white and fillonly-gNNN (NNN = 032 .. 224)
What it holds, per Xcode version (the layerless icon is a function of the fill alone, found by the probes: docs/research/inix-509-icon-render.md):
  * light: the grey fill levels 0, 32, ..., 224, 255 (R = G = B in every probe) rendered by actool for every pixel where some level differs from the identity (the lit rim, 100 to 140 thousand pixels);
  * dark and tinted: the whole 1024 px picture in three planes (the same for every fill; Xcode 27 adds a fixed noise of one level that differs per channel).
Not Apple's algorithm: a table of its output for the layerless case, which iconcar.render completes with the layers."""
import os, struct, sys, zlib
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import car, watchcar
LEVELS = (0, 32, 64, 96, 128, 160, 192, 224, 255)

def picture(path, appearance, planes=False):
    """The flattened phone image of an appearance: one grey channel (1024 * 1024 bytes, the rounded mean of the channels, which differ by 1 in places in Xcode 27) or, with planes, the three channels one after the other."""
    b = car.Bom(open(path, "rb").read()); kf = b.block(b.vars["KEYFORMAT"]); n, = struct.unpack("<I", kf[8:12]); toks = struct.unpack(f"<{n}I", kf[12:12 + 4 * n])
    for kb, vb in b.tree("RENDITIONS"):
        k, c = b.block(kb), b.block(vb); a = {car.ATTR[t]: v for t, v in zip(toks, struct.unpack(f"<{n}H", k[:2 * n]))}
        if c[40:57] == b"AppIcon1024x1024_" and a.get("idiom") == 1 and a.get("appearance", 0) == appearance and a.get("display_gamut", 0) == 0:
            if c[24:28] == watchcar.GA8: raw = watchcar.ga8_bytes(c); g = bytes(raw[0::2]); return g * 3 if planes else g
            w, h, rows = watchcar.csi_pixels(c); r_, g_, b_ = bytearray(), bytearray(), bytearray()
            for r in rows: r_ += r[2::4]; g_ += r[1::4]; b_ += r[0::4]
            if planes: return bytes(r_ + g_ + b_)
            return bytes((x + y + z + 1) // 3 for x, y, z in zip(r_, g_, b_))
    raise ValueError(f"{path}: no image for appearance {appearance}")

def build(root):
    pics = {g: picture(os.path.join(root, {0: "fillonly-black", 255: "fillonly-white"}.get(g, f"fillonly-g{g:03d}"), "car", "Assets.car"), 0) for g in LEVELS}
    band = bytearray(1024 * 1024 // 8); idx = []
    for i in range(1024 * 1024):
        if any(pics[g][i] != g for g in LEVELS): band[i >> 3] |= 1 << (i & 7); idx.append(i)
    lut = bytes(pics[g][i] for g in LEVELS for i in idx)
    white = os.path.join(root, "fillonly-white", "car", "Assets.car")
    return [bytes(band), lut, picture(white, 1, True), picture(white, 10, True)]

def main(a):
    out = a[2] if len(a) > 2 else os.path.join(HERE, "icon_tables_509.bin"); blob = b"ICT5"
    for v, root in ((26, a[0]), (27, a[1])):
        secs = build(root); blob += struct.pack("<II", v, len(secs))
        for s in secs: z = zlib.compress(s, 9); blob += struct.pack("<II", len(s), len(z)) + z
    open(out, "wb").write(blob); print(out, len(blob), "bytes")

if __name__ == "__main__":
    if len(sys.argv) not in (3, 4): sys.exit(__doc__)
    main(sys.argv[1:])
