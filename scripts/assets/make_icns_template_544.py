#!/usr/bin/env python3 -I
"""Build scripts/assets/icns_template_544.bin from the actool icns of the template probes (10.INIX-544).

  make_icns_template_544.py --oracle examples/asset-oracle-catalyst/xcode26 --out scripts/assets/icns_template_544.bin
Input: AppIcon.icns of the probes v00..v85 (scripts/catalyst-lab/probes.py: marketing icon and every icon of the set in the colour (3j, 3j+1, 3j+2), so each probe maps three levels).
The template, per entry size (256, 32, 16, 128): the alpha plane A (colour independent, checked on every probe), and for each pixel with 0 < A < 255 the straight output value F(c) for the 256
levels c of one channel. The probes showed that the three channels do not influence each other (100752 of 100752 channel values equal the grey of the same level) and that A and F do not depend
on the colour, so F and A decide every pixel of an icon whose source colour is known. Interior pixels (A = 255) are the source colour, outside (A = 0) clear.
Format: zlib of: u32 count of entries; per entry: u16 px, u16 body x0, u16 body size, u32 npartial; A plane px*px bytes; npartial u32 pixel indexes; npartial * 256 bytes.
"""
import argparse, os, struct, sys, zlib
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import icnscat as I

SIZES = (("ic13", 256), ("ic11", 32), ("ic04", 16), ("ic07", 128))


def entries(icns):
    p, out = 8, {}
    while p < len(icns):
        t, n = icns[p:p + 4].decode(), struct.unpack(">I", icns[p + 4:p + 8])[0]; out[t] = icns[p + 8:p + n]; p += n
    return out


def decode(kind, data):
    if kind == "ic04": return I.decode_argb16(data)
    return I.decode_png(data)


def build(oracle):
    out = [struct.pack("<I", len(SIZES))]
    for kind, px in SIZES:
        A, F = None, {}  # F[pixel index] -> bytearray(256) of out values, None where unknown
        for j in range(86):
            f = os.path.join(oracle, f"v{j:02d}-AppIcon.icns")
            w, h, rows = decode(kind, entries(open(f, "rb").read())[kind]); assert (w, h) == (px, px)
            a = [[rows[y][4 * x + 3] for x in range(w)] for y in range(h)]
            if A is None: A = a
            elif A != a: raise SystemExit(f"{f}: the alpha plane of {kind} differs from v00's")
            for y in range(h):
                for x in range(w):
                    if 0 < A[y][x] < 255:
                        row = F.setdefault(y * w + x, [None] * 256)
                        for k in range(3):
                            lv = 3 * j + k
                            if lv < 256: row[lv] = rows[y][4 * x + k]
        xs = [x for y in range(px) for x in range(px) if A[y][x] == 255]; ys = [y for y in range(px) for x in range(px) if A[y][x] == 255]
        x0, size = min(xs), max(xs) - min(xs) + 1; assert min(ys) == x0 and max(ys) - min(ys) + 1 == size
        idx = sorted(F)
        for i in idx:
            if None in F[i]: raise SystemExit(f"{kind}: pixel {i} lacks levels {[k for k, v in enumerate(F[i]) if v is None]}")
        out.append(struct.pack("<HHHI", px, x0, size, len(idx)) + bytes(v for r in A for v in r))
        out.append(b"".join(struct.pack("<I", i) for i in idx)); out.append(b"".join(bytes(F[i]) for i in idx))
    return zlib.compress(b"".join(out), 9)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--oracle", required=True); ap.add_argument("--out", required=True); a = ap.parse_args()
    data = build(a.oracle); open(a.out, "wb").write(data); print(a.out, len(data), "bytes")
