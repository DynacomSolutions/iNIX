#!/usr/bin/env python3 -I
"""11.INIX-672: black-box probes for the rest of actool's macOS icon scaling (follow-up of 4.INIX-669, docs/research/inix-669-macos-icon-scaling.md).

  make_oracle_672.py WORK      writes WORK/<case>/Assets.xcassets for every actool case, WORK/cases.txt and WORK/ci_jobs.tsv
The Core Image jobs (ci_scale_669.swift kinds rows, cols and raw) are:
  pairs   1-row and 1-column half images that hold isolated pairs of values (one bilinear fetch each per output): the rounding of a fetch whose
          two inputs have opposite signs, in the horizontal and the vertical pass;
  edge    1-column noise and impulse images of 512 to 2048 rows, one and two 2x stages: where the error near the top edge of a tall source starts;
  noise   2D half noise of new seeds, one stage, to check a fetch rule found on the pairs.
The actool cases are macOS icon sets with 128 pt missing or only 512 pt @2x present, filled with noise, to check the model against actool.
Nothing here touches an Apple binary: vm_672.sh runs actool and the public filter and prints what they write.
"""
import json, os, random, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from make_oracle_569 import png, put, MAC_SLOTS, noise

def half(v): return struct.pack("<e", v)
def hv(v): return struct.unpack("<e", half(v))[0]

PAIR_POS = (9, 25, 41)  # odd memory rows: each pair is one bilinear fetch pair (2i-5+2q, 2i-4+2q) of six outputs, one fetch per output
PAIR_N, PAIR_K = 64, 2048

def pair_value(r):
    """(a, b) for one channel: mostly opposite signs with the opposite-sign value much smaller, some of equal sign and similar size."""
    big = (-1 if r.random() < 0.3 else 1) * 2 ** r.uniform(-9, 1.5)
    kind = r.random()
    if kind < 0.7: small = -big * 2 ** -r.uniform(0, 11)
    elif kind < 0.85: small = -big * r.uniform(0.3, 1.5)
    else: small = big * 2 ** -r.uniform(0, 8)
    a, b = (big, small) if r.random() < 0.5 else (small, big)
    return hv(a), hv(b)

def pair_lines(seed):
    r = random.Random(seed); out = bytearray()
    for _ in range(PAIR_K):
        v = [[0.0] * 4 for _ in range(PAIR_N)]
        for p in PAIR_POS:
            for c in range(4): v[p][c], v[p + 1][c] = pair_value(r)
        out += b"".join(half(x) for px in v for x in px)
    return bytes(out)

def noise_lines(n, k, seed):
    r = random.Random(seed); out = bytearray()
    for _ in range(k * n):
        a = hv(r.random()); out += b"".join(half(r.random() * a) for _ in range(3)) + half(a)
    return bytes(out)

def impulse_lines(n, rows, seed):
    """One line per entry of rows: a single impulse there (random magnitude per channel, 1/8 to 1)."""
    r = random.Random(seed); out = bytearray()
    for j in rows:
        v = [[0.0] * 4 for _ in range(n)]
        for c in range(4): v[j][c] = hv(2 ** r.uniform(-3, 0))
        out += b"".join(half(x) for px in v for x in px)
    return bytes(out)

def raw_noise(n, seed):
    r = random.Random(seed); out = bytearray()
    for _ in range(n * n):
        a = hv(r.random()); out += b"".join(half(r.random() * a) for _ in range(3)) + half(a)
    return bytes(out)

def mac_set(cat, slots):
    """slots: {(pt, scale): PNG bytes}; the others stay empty."""
    p = os.path.join(cat, "AppIcon.appiconset"); os.makedirs(p, exist_ok=True); imgs = []
    for pt, sc in MAC_SLOTS:
        e = {"idiom": "mac", "size": f"{pt}x{pt}", "scale": f"{sc}x"}
        if (pt, sc) in slots:
            fn = f"icon_{pt}x{pt}{'@2x' if sc == 2 else ''}.png"; open(os.path.join(p, fn), "wb").write(slots[(pt, sc)]); e["filename"] = fn
        imgs.append(e)
    put(p, {"images": imgs})

NZ = lambda px, s, alpha=True: png(px, px, noise(s, alpha))
def RGBP(px, i): return png(px, px, lambda x, y: ((x * 3 + i) % 256, (y * 5) % 256, (x ^ y) % 256), ctype=2)

def cases():
    c = {}
    for s in range(4):  # 128 pt missing: ic07 from the 256 px 256@1x, ic13 from the 512 px 256@2x (one stage each)
        c[f"v_no128_{s}"] = {sl: NZ(sl[0] * sl[1], 6700 + 10 * s + i, s != 3) for i, sl in enumerate(MAC_SLOTS) if sl[0] != 128}
    for s in range(3):  # only 512@2x: every entry from the 1024 px image (chains of 2 to 6 stages)
        c[f"v_only1024_{s}"] = {(512, 2): NZ(1024, 6800 + s, s != 2)}
    c["v_only1024_rgb"] = {(512, 2): RGBP(1024, 7)}
    c["v_only512"] = {(256, 2): NZ(512, 6900), (512, 1): NZ(512, 6901), (512, 2): NZ(1024, 6902)}  # 128@2x from 512 (one stage), the 1x slots from 512@1x
    return c

def main(work):
    os.makedirs(work, exist_ok=True); names = []
    for case, slots in cases().items():
        cat = os.path.join(work, case, "Assets.xcassets"); put(cat, {}); mac_set(cat, slots); names.append(case)
    open(os.path.join(work, "cases.txt"), "w").write("\n".join(names) + "\n")
    rows = []
    open(os.path.join(work, "pairs.bin"), "wb").write(pair_lines(6721))
    for kind in ("rows", "cols"): rows.append(f"{kind}\tpairs.bin\t{PAIR_N}\t{PAIR_K}\t32\th\tsw\tci/pairs-{kind}.rgbaf")
    rows.append(f"cols\tpairs.bin\t{PAIR_N}\t{PAIR_K}\t32\th\tgpu\tci/pairs-cols-gpu.rgbaf")
    for n in (512, 640, 768, 896, 1024, 2048):
        f = f"enoise{n}.bin"; open(os.path.join(work, f), "wb").write(noise_lines(n, 16, 6730 + n))
        for t in (n // 2, n // 4):
            for kind in ("cols", "rows"): rows.append(f"{kind}\t{f}\t{n}\t16\t{t}\th\tsw\tci/e{kind}-{n}-{t}.rgbaf")
    imp = list(range(0, 48)) + list(range(1024 - 48, 1024))
    open(os.path.join(work, "eimp1024.bin"), "wb").write(impulse_lines(1024, imp, 6740))
    for t in (512, 256): rows.append(f"cols\teimp1024.bin\t1024\t{len(imp)}\t{t}\th\tsw\tci/eimp-1024-{t}.rgbaf")
    for n, seed in ((256, 6750), (256, 6751), (256, 6752), (512, 6753)):
        f = f"vnoise{n}-{seed}.bin"; open(os.path.join(work, f), "wb").write(raw_noise(n, seed))
        rows.append(f"raw\t{f}\t{n}\t{n}\th\t{n // 2}\th\tsw\trgbaf\tci/vnoise-{n}-{seed}.rgbaf")
    open(os.path.join(work, "ci_jobs.tsv"), "w").write("\n".join(rows) + "\n")
    print(work, len(names), "cases", len(rows), "ci jobs")

if __name__ == "__main__": main(sys.argv[1])
