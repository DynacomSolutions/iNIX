#!/usr/bin/env python3
"""4.INIX-635: probe images for cgscale.c (CoreGraphics kCGInterpolationHigh, the scaler of actool's loose iOS icons) and their spec lines. Standard library only (runs on the Mac).
probes.py SET OUT_DIR -> writes OUT_DIR/*.png and prints the spec lines (name png dst_px scale fmt rows)."""
import os, struct, sys, zlib

def chunk(t, d): return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))

def png(w, h, rowfn, ctype=6):
    raw = bytearray()
    for y in range(h): raw.append(0); raw += rowfn(y)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, ctype, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + chunk(b"IEND", b"")

def nuke(alpha):
    def row(y):
        out = bytearray()
        for x in range(1024): out += bytes(((x // 4) % 256, (y // 4) % 256, ((x + y) // 8) % 256) + ((255,) if alpha else ()))
        return out
    return png(1024, 1024, row, 6 if alpha else 2)

def vline(n, p, val=255, bg=0, alpha=255):
    r = bytearray(bytes((bg, bg, bg, alpha)) * n); r[4 * p:4 * p + 4] = bytes((val, val, val, alpha)); r = bytes(r)
    return png(n, n, lambda y: r)

def hline(n, p, val=255, bg=0):
    a, b = bytes((bg, bg, bg, 255)) * n, bytes((val, val, val, 255)) * n
    return png(n, n, lambda y: b if y == p else a)

def level(n, v):
    r = bytes((v, v, v, 255)) * n
    return png(n, n, lambda y: r)

def sets(name):
    P = []  # (name, bytes, dst, scale, fmt, rows)
    if name == "A":
        for a in (0, 1):
            img = nuke(a)
            for dst in (120, 152):
                P.append((f"nuke{a}-{dst}-8", img, dst, 2, "8", "all"))
        for p in list(range(0, 136)) + [1023, 1022, 1021, 1020, 1019, 1018, 1017, 1016, 1015, 1014, 1013, 1012]:
            img = vline(1024, p)
            for dst in (120, 152):
                for fmt in ("8", "f"): P.append((f"v{p:04d}-{dst}-{fmt}", img, dst, 2, fmt, "40"))
        for p in (0, 1, 2, 3, 7, 64, 500, 1023):
            img = hline(1024, p)
            for dst in (120, 152): c = p * dst // 1024; P.append((f"h{p:04d}-{dst}-f", img, dst, 2, "f", ",".join(str(i) for i in range(max(0, c - 6), min(dst, c + 7)))))
        for v in (1, 2, 3, 50, 128, 200, 254):
            P.append((f"lvl{v:03d}-152-8", level(1024, v), 152, 2, "8", "40"))
    return P

if __name__ == "__main__":
    out = sys.argv[2]; os.makedirs(out, exist_ok=True); cache = {}
    for n, img, dst, sc, fmt, rows in sets(sys.argv[1]):
        k = cache.setdefault(img, os.path.join(out, f"src{len(cache)}.png"))
        if not os.path.exists(k): open(k, "wb").write(img)
        print(n, k, dst, sc, fmt, rows)
