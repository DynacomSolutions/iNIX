#!/usr/bin/env python3 -I
"""10.INIX-683: black-box probes for the macOS icon scaler forms left open by 10.INIX-672 (docs/research/inix-672-macos-icon-scaler-remainder.md section 6).

  make_oracle_683.py WORK      writes WORK/<case>/Assets.xcassets for every actool case, WORK/cases.txt and WORK/ci_jobs.tsv
Core Image jobs (ci_scale_669.swift):
  sweep   1-row and 1-column half images of isolated fetch pairs (as make_oracle_672 pairs): one large value B and a small value S of the other sign
          (and some of the same sign), S running over every half mantissa at 13 exponents below B, in both orders: the rounding of a bilinear fetch
          as a function of its inputs, in the horizontal and the vertical pass;
  d2      2D renders of 1024-pixel sources (half noise, and 8-bit PNGs as actool reads them) to 512, 256, 128 and 64 pixels as float: the fetch offset
          on both axes and chains of three or more stages, measured on floats rather than actool's 8-bit pixels;
  dec     identity renders of every probe PNG (float working format): how Core Image decodes grey, grey-alpha, palette, 16-bit and gAMA 1.0 PNGs.
actool cases: mac icon sets whose missing slots are scaled from grey, grey-alpha, palette (with and without tRNS), 16-bit RGBA and gAMA 1.0 sources,
smooth 1024-pixel sources for 3- to 6-stage chains, and 1024-pixel sources with sharp edges near every border (the actool fetch offset).
Nothing here touches an Apple binary: vm_683.sh runs actool and the public filter and prints what they write.
"""
import math, os, random, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from make_oracle_569 import png, put, MAC_SLOTS

def half(v): return struct.pack("<e", v)
def hv(v): return struct.unpack("<e", half(v))[0]

PAIR_POS = (9, 25, 41)
PAIR_N = 64
SWEEP_B = (0.6181640625, 0.75, 1.3291015625, 1.9990234375)  # half values (mantissa 1.236, 1.5, 1.329, 1.999), exponents -1 and 0


def sweep_values():
    """(a, b) per pair slot: every half mantissa of S at 13 exponents below B, opposite sign, both orders; then 6 exponents of the same sign for one B."""
    out = []
    for i, B in enumerate(SWEEP_B):
        sb = -1 if i % 2 else 1; eb = math.floor(math.log2(B))
        for e in range(1, 14):
            for m in range(1024, 2048):
                S = -sb * m * 2.0 ** (eb - e - 10)
                out.append((sb * B, S)); out.append((S, sb * B))
    B = SWEEP_B[2]; eb = 0
    for e in range(1, 7):
        for m in range(1024, 2048):
            S = m * 2.0 ** (eb - e - 10); out.append((B, S)); out.append((S, B))
    return out


def sweep_lines():
    vals = sweep_values(); slots = len(PAIR_POS) * 4; out = bytearray(); k = 0
    for j in range(0, len(vals), slots):
        v = [[0.0] * 4 for _ in range(PAIR_N)]
        for s, (a, b) in enumerate(vals[j:j + slots]):
            p, c = PAIR_POS[s // 4], s % 4; v[p][c], v[p + 1][c] = hv(a), hv(b)
        out += b"".join(half(x) for px in v for x in px); k += 1
    return bytes(out), k


def raw_noise(n, seed, opaque=False):
    r = random.Random(seed); out = bytearray()
    for _ in range(n * n):
        a = 1.0 if opaque else hv(r.random()); out += b"".join(half(r.random() * a) for _ in range(3)) + half(a)
    return bytes(out)


# ---- PNG sources
def ramp(i, px, ch):
    """Smooth ramps: every level appears; channel c runs along x, y or the diagonal at a slope of about 256 levels over the image."""
    k = 256 / px
    def f(x, y):
        v = [int((x * k + i * 17) % 256), int((y * k + i * 29) % 256), int(((x + y) * k / 2 + i * 41) % 256)]
        return v[:ch]
    return f


def smooth_alpha(px):
    return lambda x, y: 128 + int(127 * math.cos(2 * math.pi * x / px) * math.cos(2 * math.pi * y / px))


def src_png(form, i, px):
    """One source PNG of the given form, with smooth content."""
    rp = ramp(i, px, 3); al = smooth_alpha(px)
    if form == "grey": return png(px, px, lambda x, y: (rp(x, y)[0],), ctype=0)
    if form == "greya": return png(px, px, lambda x, y: (rp(x, y)[0], al(x, y)), ctype=4)
    if form == "rgba": return png(px, px, lambda x, y: tuple(rp(x, y)) + (al(x, y),))
    if form == "rgb": return png(px, px, lambda x, y: tuple(rp(x, y)), ctype=2)
    if form in ("pal", "palt"):
        r = random.Random(683 + i); pal = [(r.randrange(256), r.randrange(256), r.randrange(256)) for _ in range(256)]
        pal.sort(key=lambda c: c[0] * 3 + c[1] * 5 + c[2])  # neighbouring indices hold similar colours
        trns = [255 - (k * 7) % 256 if k % 3 else 255 for k in range(256)] if form == "palt" else None
        return png(px, px, lambda x, y: (rp(x, y)[0],), ctype=3, palette=pal, trns=trns)
    if form == "deep":  # 16-bit RGBA, not near grey
        return png(px, px, lambda x, y: tuple(min(65535, v * 257 + (x * 37 + y * 11) % 257) for v in rp(x, y)) + (al(x, y) * 257,), depth=16)
    if form == "gama":  # 8-bit RGBA with gAMA 1.0 only
        return png(px, px, lambda x, y: tuple(rp(x, y)) + (al(x, y),), extra=((b"gAMA", struct.pack(">I", 100000)),))
    raise ValueError(form)


def edges(i, px):
    """Sharp horizontal and vertical stripes of several periods near every border, smooth elsewhere: the fetches whose fraction the offset decides."""
    r = random.Random(6830 + i)
    rows = {y: r.randrange(256) for y in range(px)}; cols = {x: r.randrange(256) for x in range(px)}
    band = 48 + 8 * i
    def f(x, y):
        nearr = y < band or y >= px - band; nearc = x < band or x >= px - band
        a = rows[y] if nearr else 96 + (y * 64) // px
        b = cols[x] if nearc else 96 + (x * 64) // px
        return (a, b, (a + b) // 2, 255 if i % 2 == 0 else 160 + (a % 96))
    return png(px, px, f)


def mac_set(cat, slots):
    p = os.path.join(cat, "AppIcon.appiconset"); os.makedirs(p, exist_ok=True); imgs = []
    for pt, sc in MAC_SLOTS:
        e = {"idiom": "mac", "size": f"{pt}x{pt}", "scale": f"{sc}x"}
        if (pt, sc) in slots:
            fn = f"icon_{pt}x{pt}{'@2x' if sc == 2 else ''}.png"; open(os.path.join(p, fn), "wb").write(slots[(pt, sc)]); e["filename"] = fn
        imgs.append(e)
    put(p, {"images": imgs})


FORMS = ("grey", "greya", "pal", "palt", "deep", "gama", "rgba", "rgb")
MISSING = {(16, 1), (16, 2), (128, 1)}  # ic04 from 32@1x (32 px), ic11 from 32@2x (64 px), ic07 from 256@1x (256 px): one 2x stage each


def cases():
    c = {}
    for form in FORMS:  # one-stage scales from each source form; 512@2x stays 8-bit RGBA (actool adds a 16-bit rendition there for 16-bit)
        c[f"f_{form}"] = {sl: (src_png(form, j, sl[0] * sl[1]) if sl != (512, 2) or form not in ("deep",) else src_png("rgba", j, 1024))
                          for j, sl in enumerate(MAC_SLOTS) if sl not in MISSING}
    for form in ("grey", "pal", "rgba", "rgb"):  # chains of 2 to 6 stages from a smooth 1024-pixel source
        c[f"c_{form}"] = {(512, 2): src_png(form, 9, 1024)}
    for i in range(3):  # the fetch offset: sharp stripes near every border of a 1024-pixel source
        c[f"o_edge{i}"] = {(512, 2): edges(i, 1024)}
    return c


def main(work):
    os.makedirs(work, exist_ok=True); names = []; rows = []; os.makedirs(os.path.join(work, "src"), exist_ok=True)
    for case, slots in cases().items():
        cat = os.path.join(work, case, "Assets.xcassets"); put(cat, {}); mac_set(cat, slots); names.append(case)
        for (pt, sc), data in slots.items():  # identity decode of every source, and 2D renders of the 1024-pixel ones
            fn = f"src/{case}-{pt}-{sc}.png"; open(os.path.join(work, fn), "wb").write(data); px = pt * sc
            if px <= 256:
                rows.append(f"png\t{fn}\t{px}\thalve\tsw\tf\t1\trgbaf\tci/dec-{case}-{pt}-{sc}.rgbaf")
            if px == 1024 and (case.startswith(("c_", "o_"))):
                for t in ((512, 128) if case.startswith("o_") else (128,)): rows.append(f"png\t{fn}\t{t}\thalve\tsw\th\t1\trgbaf\tci/d2-{case}-{t}.rgbaf")
                rows.append(f"png\t{fn}\t{128}\thalve\tsw\th\t1\trgba8\tci/d2-{case}-128.rgba8")
    open(os.path.join(work, "cases.txt"), "w").write("\n".join(names) + "\n")
    data, k = sweep_lines(); open(os.path.join(work, "sweep.bin"), "wb").write(data)
    for kind in ("rows", "cols"): rows.append(f"{kind}\tsweep.bin\t{PAIR_N}\t{k}\t32\th\tsw\tci/sweep-{kind}.rgbaf")
    for seed, opq in ((6831, False), (6832, True)):
        f = f"n1024-{seed}.bin"; open(os.path.join(work, f), "wb").write(raw_noise(1024, seed, opq))
        for t in (256, 128, 64): rows.append(f"rawh\t{f}\t1024\t1024\th\t{t}\th\tsw\trgbaf\tci/d2-n{seed}-{t}.rgbaf")
    open(os.path.join(work, "ci_jobs.tsv"), "w").write("\n".join(rows) + "\n")
    print(work, len(names), "cases", len(rows), "ci jobs")


if __name__ == "__main__": main(sys.argv[1])
