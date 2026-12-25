#!/usr/bin/env python3
"""4.INIX-513: compare the vimage389 outputs of a Mac run (scope vimage389: files `taps`, `probe 0` .. `probe 7`) with the model of vtexture.py, bit for bit.
Usage: compare_vimage_513.py DIR   (DIR = examples/asset-oracle-xcode27/vimage389)
1. taps: the 169 float32 bit patterns equal vtexture.KERNEL.
2. probe OX: the survivor matrix (for taps A < C: how many of the other 167 taps B = 1 survive A = +2^25, C = -2^25) equals what vtexture._dot's order gives: four float32 accumulators by kernel column modulo 4,
   rows in order, one fused multiply-add per tap, then (a0 + a1) + (a2 + a3). Exit status 1 when anything differs."""
import os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vtexture as T
f32 = T.f32
P = [0.5 if t % 3 == 0 else 1.0 if t % 3 == 1 else 2.0 for t in range(169)]
def model(a, c, ox=0):
    # Phase ox of the probe: only the output columns that are 2 modulo 4 (ox 0 and 4) follow this order; ox 1, 2, 3 (and 5, 6, 7) do not, and no lane shift or lane permutation of it fits them (4.INIX-513)."""
    cnt = 0
    for b in range(169):
        if b in (a, c): continue
        v = {a: 33554432.0 / P[a], c: -33554432.0 / P[c], b: 1.0 / P[b]}
        ch = [0.0] * 4
        for t in range(169):
            if t in v: ch[(t % 13) & 3] = f32(ch[(t % 13) & 3] + P[t] * v[t])  # tap value P[t] times the input; exact in double, one rounding
        r = f32(f32(ch[0] + ch[1]) + f32(ch[2] + ch[3]))
        cnt += 1 if r == 1.0 else 1000 if r != 0.0 else 0
    return cnt
def main(d, sample=0, phases=range(8)):
    """sample: check only that many pairs per probe (0 = all 14196); phases: the probe files to check."""
    import random
    bad = 0
    got = [int(x, 16) for x in open(os.path.join(d, "taps")).read().split()]
    want = [struct.unpack("<I", struct.pack("<f", T.KERNEL[i][j]))[0] for i in range(13) for j in range(13)]
    print("taps: %d of 169 equal" % sum(g == w for g, w in zip(got, want))); bad += got != want
    pairs = [(a, c) for a in range(169) for c in range(a + 1, 169)]
    if sample: pairs = random.Random(1).sample(pairs, sample)
    for ox in phases:
        exp = {(a, c): model(a, c, ox) for a, c in pairs}
        rows = [list(map(int, l.split())) for l in open(os.path.join(d, "probe-%d" % ox)).read().strip().split("\n")]
        diff = [(a, c, rows[a][c], exp[a, c]) for (a, c) in exp if rows[a][c] != exp[a, c]]
        print("probe %d: %d of %d pairs equal" % (ox, len(exp) - len(diff), len(exp)), diff[:3]); bad += bool(diff)
    return 1 if bad else 0
if __name__ == "__main__": sys.exit(main(sys.argv[1], *(int(a) for a in sys.argv[2:3])))
