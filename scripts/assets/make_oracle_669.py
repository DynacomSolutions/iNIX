#!/usr/bin/env python3 -I
"""4.INIX-669: black-box probe catalogues for the resampling actool applies when a macOS app icon set lacks sizes.

  make_oracle_669.py WORK      writes WORK/<case>/Assets.xcassets for every case, WORK/cases.txt and WORK/ci_jobs.tsv
Every case is a macOS AppIcon set with some slots left empty, filled with crafted images (constant blocks, single-pixel dots,
flat colours per slot) so that the scaled icns entries expose the kernel, the rounding and the choice of source slot. ci_jobs.tsv
lists the same sources for ci_scale_669.swift, which scales them with the public Core Image filter CILanczosScaleTransform for
comparison. Nothing here touches an Apple binary: vm_669.sh only runs actool and prints what it writes.
"""
import os, random, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from make_oracle_569 import png, flat, put, MAC_SLOTS, noise

def blocks(n, b, f):
    """n px square of b px blocks; block k (row-major) is f(k), k < (n // b) ** 2."""
    g = n // b
    return png(n, n, lambda x, y: f((y // b) * g + x // b))

def grey_k(k): return (k % 256,) * 3 + (255,)
def alpha_w(k): return (255, 255, 255, k % 256)
def alpha_c(k): return (200, 100, 50, k % 256)
# 1024 px chains: 256 blocks of 64 px, value k
def dots(n, step, fg, bg):
    """bg everywhere; fg at (step*i + i % 2 ..., step*j + j % 2 ...) so both pixel phases appear."""
    return png(n, n, lambda x, y: fg if (x % step == (x // step) % 2 and y % step == (y // step) % 2) else bg)

BLACK, WHITE, CLEAR = (0, 0, 0, 255), (255, 255, 255, 255), (0, 0, 0, 0)
NOISE = lambda px, s: png(px, px, noise(s))
R, G, B, Y = (220, 30, 30, 255), (30, 200, 60, 255), (30, 60, 220, 255), (230, 220, 30, 255)

def full(f512=None, **over):
    """All ten slots, noise below 512 px; over maps 'pt@sc' to PNG bytes or None (empty slot)."""
    s = {}
    for i, (pt, sc) in enumerate(MAC_SLOTS):
        px = pt * sc; k = f"{pt}@{sc}"
        s[k] = NOISE(px, 7000 + i) if px < 512 else (f512 or flat(px, px, B))
    s.update(over); return s

def cases():
    c = {}
    g256, g512 = blocks(256, 16, grey_k), blocks(512, 32, grey_k)
    # 128 pt missing: ic07 (128 px) from the 256 px image, ic13 (256 px) from a 512 px image
    c["k_grey"] = full(f512=g512, **{"128@1": None, "128@2": None, "256@1": g256})
    c["k_alphaw"] = full(f512=blocks(512, 32, alpha_w), **{"128@1": None, "128@2": None, "256@1": blocks(256, 16, alpha_w)})
    c["k_alphac"] = full(f512=blocks(512, 32, alpha_c), **{"128@1": None, "128@2": None, "256@1": blocks(256, 16, alpha_c)})
    c["k_dotw"] = full(f512=dots(512, 16, WHITE, BLACK), **{"128@1": None, "128@2": None, "256@1": dots(256, 16, WHITE, BLACK)})
    c["k_dota"] = full(f512=dots(512, 16, WHITE, CLEAR), **{"128@1": None, "128@2": None, "256@1": dots(256, 16, WHITE, CLEAR)})
    # 16 pt missing: ic11 (32 px) and ic04 (16 px)
    c["k_grey16"] = full(**{"16@1": None, "16@2": None, "32@1": blocks(32, 2, grey_k), "32@2": blocks(64, 4, grey_k)})
    c["k_dot16"] = full(**{"16@1": None, "16@2": None, "32@1": dots(32, 8, WHITE, BLACK), "32@2": dots(64, 8, WHITE, BLACK)})
    # 1024 px only: chains to 256, 128, 32 and 16
    only = lambda img: {k: (img if k == "512@2" else None) for k in (f"{p}@{s}" for p, s in MAC_SLOTS)}
    c["c_grey"] = only(blocks(1024, 64, grey_k))
    c["c_alphaw"] = only(blocks(1024, 64, alpha_w))
    c["c_dotw"] = only(dots(1024, 64, WHITE, BLACK))
    c["c_dota"] = only(dots(1024, 64, WHITE, CLEAR))
    # source choice: flat colours per slot
    c["t_512"] = full(**{"128@1": None, "128@2": None, "256@2": flat(512, 512, R), "512@1": flat(512, 512, G), "256@1": flat(256, 256, Y), "512@2": flat(1024, 1024, B)})
    c["t_eq"] = full(**{"128@2": None, "128@1": flat(128, 128, Y), "256@1": flat(256, 256, R), "256@2": flat(512, 512, G), "512@1": flat(512, 512, B)})
    c["t_32"] = full(**{"16@1": None, "16@2": None, "32@1": flat(32, 32, R), "32@2": flat(64, 64, G), "128@1": flat(128, 128, B)})
    c["t_64"] = full(**{"16@1": None, "16@2": None, "32@1": None, "32@2": flat(64, 64, G), "128@1": flat(128, 128, B)})
    c["t_16a"] = full(**{"16@2": None, "16@1": flat(16, 16, Y), "32@1": flat(32, 32, R), "32@2": flat(64, 64, G)})
    c["t_16b"] = full(**{"16@1": None, "16@2": flat(32, 32, Y), "32@1": flat(32, 32, R), "32@2": flat(64, 64, G)})
    c["t_256"] = full(**{"256@1": None, "128@2": flat(256, 256, Y), "256@2": flat(512, 512, R), "512@1": flat(512, 512, G)})
    return c

CI = [  # source file in the set, target px
    ("k_grey", "256@1", 128), ("k_grey", "256@2", 256), ("k_alphaw", "256@1", 128), ("k_alphac", "256@1", 128), ("k_dotw", "256@1", 128), ("k_dota", "256@1", 128),
    ("k_grey16", "32@2", 32), ("k_grey16", "32@1", 16), ("c_grey", "512@2", 256), ("c_grey", "512@2", 128), ("c_grey", "512@2", 32), ("c_grey", "512@2", 16),
    ("c_dotw", "512@2", 256), ("c_dotw", "512@2", 32), ("c_alphaw", "512@2", 128)]

MATS = [(32, 16), (64, 32), (128, 64), (256, 128), (512, 256), (1024, 256), (1024, 128), (1024, 32), (1024, 16), (64, 16), (128, 32), (256, 32), (512, 32), (512, 16), (256, 64)]

def half(v): return struct.pack("<e", v)

def raw_noise(path, n, seed):
    """n x n premultiplied linear RGBA halves: alpha uniform, colour uniform in [0, alpha]."""
    r = random.Random(seed); out = bytearray()
    for _ in range(n * n):
        a = struct.unpack("<e", half(r.random()))[0]
        out += b"".join(half(r.random() * a) for _ in range(3)) + half(a)
    open(path, "wb").write(out)

def rawline(n, seed):
    r = random.Random(seed); out = bytearray()
    for _ in range(n):
        a = struct.unpack("<e", half(r.random()))[0]; out += b"".join(half(r.random() * a) for _ in range(3)) + half(a)
    return bytes(out)

IMPK = 512

def implines(n, seed):
    """IMPK half lines of length n: single impulses (lines 0-191), impulse pairs (192-383) and sparse lines of 3 to 6 values (384-511);
    each channel draws its own magnitude, positive or negative, from 2^-14 to 8."""
    r = random.Random(seed); lines = []
    mag = lambda: struct.unpack("<e", half((-1 if r.random() < 0.25 else 1) * 2 ** r.uniform(-14, 3)))[0]
    for i in range(IMPK):
        v = [[0.0] * 4 for _ in range(n)]
        pos = [16 + i % 12] if i < 192 else [16 + i % 12, 16 + i % 12 + 1 + (i // 12) % 12] if i < 384 else r.sample(range(8, n - 8), r.randint(3, 6))
        for p in pos:
            for c in range(4): v[p][c] = mag()
        lines.append(b"".join(half(x) for px in v for x in px))
    return b"".join(lines)

def raw_encode(path):
    """Identity-render inputs for the linear-to-sRGB 8-bit write: every half in [0, 1] opaque, then per alpha k/255 a stride of colours in [0, alpha]."""
    vals = []
    for h in range(0x3C01): vals.append((struct.unpack("<e", struct.pack("<H", h))[0],) * 3 + (1.0,))
    for k in range(1, 256):
        a = struct.unpack("<e", half(k / 255))[0]; top = struct.unpack("<H", half(a))[0]
        for h in range(0, top + 1, max(1, top // 400)): c = struct.unpack("<e", struct.pack("<H", h))[0]; vals.append((c, c, c, a))
    w = 256; vals += [(1.0, 1.0, 1.0, 1.0)] * (-len(vals) % w)
    open(path, "wb").write(b"".join(half(v) for px in vals for v in px)); return w, len(vals) // w

def fname(k): pt, sc = k.split("@"); return f"icon_{pt}x{pt}{'@2x' if sc == '2' else ''}.png"

def main(work):
    names = []
    for case, slots in cases().items():
        cat = os.path.join(work, case, "Assets.xcassets"); put(cat, {})
        p = os.path.join(cat, "AppIcon.appiconset"); os.makedirs(p, exist_ok=True); imgs = []
        for pt, sc in MAC_SLOTS:
            k = f"{pt}@{sc}"; e = {"idiom": "mac", "size": f"{pt}x{pt}", "scale": f"{sc}x"}
            if slots.get(k):
                open(os.path.join(p, fname(k)), "wb").write(slots[k]); e["filename"] = fname(k)
            imgs.append(e)
        put(p, {"images": imgs}); names.append(case)
    open(os.path.join(work, "cases.txt"), "w").write("\n".join(names) + "\n")
    rows = []
    for case, slot, t in CI:
        src = os.path.join(case, "Assets.xcassets", "AppIcon.appiconset", fname(slot))
        for out in ("rgba8", "rgbaf"): rows.append("\t".join([src, str(t), "direct", "sw", "h", "1", out, f"ci/{case}-{slot}-{t}-direct-sw-h.{out}"]))
    rows = ["png\t" + r for r in rows]
    # round 2: the filter's matrices in float and half working formats, half noise, PNG noise, and the 8-bit write
    for n, m in MATS:
        for wf in ("f", "h"): rows.append(f"mat\t{n}\t{m}\t{wf}\tsw\tci/mat-{n}-{m}-{wf}.f32")
    for n, seed in ((64, 1), (256, 2), (512, 3), (1024, 4)):
        raw_noise(os.path.join(work, f"noise{n}.bin"), n, seed)
        for t in ((32,) if n == 64 else (128,) if n == 256 else (256,) if n == 512 else (256, 128, 32, 16)):
            for wf in ("h", "f"):
                for out in ("rgbaf", "rgba8"): rows.append(f"raw\tnoise{n}.bin\t{n}\t{n}\th\t{t}\t{wf}\tsw\t{out}\tci/raw-{n}-{t}-{wf}-sw.{out}")
            rows.append(f"raw\tnoise{n}.bin\t{n}\t{n}\th\t{t}\th\tgpu\trgbaf\tci/raw-{n}-{t}-h-gpu.rgbaf")
    for n, seed in ((64, 11), (256, 12), (1024, 13)):
        open(os.path.join(work, f"pnoise{n}.png"), "wb").write(png(n, n, noise(seed)))
        for t in ((32,) if n == 64 else (128,) if n == 256 else (256, 128, 32, 16)):
            for out in ("rgbaf", "rgba8"): rows.append(f"png\tpnoise{n}.png\t{t}\tdirect\tsw\th\t1\t{out}\tci/png-{n}-{t}.{out}")
            rows.append(f"png\tpnoise{n}.png\t{n}\tdirect\tsw\th\t1\trgbaf\tci/png-{n}-id.rgbaf")
    # round 3: the horizontal and the vertical pass alone (1-row and 1-column images of half noise)
    for n, k, ts, seed in ((64, 256, (32,), 21), (256, 64, (128,), 22), (1024, 16, (256, 16), 23)):
        f = f"lines{n}.bin"; open(os.path.join(work, f), "wb").write(b"".join(rawline(n, seed + r) for r in range(k)))
        for t in ts:
            for kind in ("rows", "cols"): rows.append(f"{kind}\t{f}\t{n}\t{k}\t{t}\th\tsw\tci/{kind}-{n}-{t}.rgbaf")
    # round 4: impulses and sparse lines for the exact f32 arithmetic of one pass, and cropped renders of multi-stage chains (the top-edge error)
    open(os.path.join(work, "imp64.bin"), "wb").write(implines(64, 31))
    for kind in ("rows", "cols"): rows.append(f"{kind}\timp64.bin\t64\t{IMPK}\t32\th\tsw\tci/{kind}-imp-64-32.rgbaf")
    rows.append(f"cols\timp64.bin\t64\t{IMPK}\t32\th\tgpu\tci/cols-imp-64-32-gpu.rgbaf")
    for n, k, t, crops in ((1024, 16, 256, ((0, 256), (128, 128), (192, 64), (240, 16), (248, 8), (252, 4), (255, 1), (0, 128), (0, 250))),
                           (1024, 16, 16, ((0, 16), (8, 8), (12, 4), (15, 1), (0, 15))), (256, 64, 64, ((0, 64), (56, 8), (63, 1))), (256, 64, 32, ((0, 32), (31, 1)))):
        for y0, hh in crops: rows.append(f"colsr\tlines{n}.bin\t{n}\t{k}\t{t}\t{y0}\t{hh}\th\tsw\tci/colsr-{n}-{t}-{y0}-{hh}.rgbaf")
    w, h = raw_encode(os.path.join(work, "enc.bin"))
    for wf in ("h", "f"): rows.append(f"raw\tenc.bin\t{w}\t{h}\th\t{w}\t{wf}\tsw\trgba8\tci/enc-{wf}.rgba8")
    open(os.path.join(work, "ci_jobs.tsv"), "w").write("\n".join(rows) + "\n")
    print(work, len(names), "cases", len(rows), "ci jobs")

if __name__ == "__main__": main(sys.argv[1])
