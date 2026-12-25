#!/usr/bin/env python3 -I
"""10.INIX-718: the measured Core Image bilinear fetches behind scripts/assets/fetches_718.bin (the fixture of selftest_scaler_718.py).

  make_fixture_718.py SWEEP_ROWS SWEEP_COLS PAIRS_ROWS PAIRS_COLS OUT
  make_fixture_718.py --pair-midpoints PAIRS_ROWS PAIRS_COLS OUT

The four inputs are Core Image's float renders (sweep-rows.rgbaf, sweep-cols.rgbaf of 10.INIX-683, pairs-rows.rgbaf, pairs-cols.rgbaf of 10.INIX-672, Xcode 26 and 27
byte-identical), cut from the printed log of an xctest-oracle.yml run. The probe inputs come from make_oracle_683.sweep_values and make_oracle_672.pair_lines.
Each output holds one bilinear fetch of a pair of half values (a, b) at fraction FQ[q], times the f32 weight of its tap. The fetch is recovered by trying the half values
around the exact one against the render: the horizontal render (rows) passes through the half store and a vertical identity pass, the vertical one (cols) is the
last pass. One record per (a, b, q) with one consistent fetch: a and b as half bits, q, the fetch as half bits. A fetch that two half values explain is left out.
Kept: every fetch between a negative and a positive input whose truncated sum (ciscale_669.trunc_fetch) lies on a half tie with bits dropped (all of them round
away), every other mixed fetch that the 10.INIX-696 flip window covered (none of them flips), and mixed fetches at subnormal midpoints.
The --pair-midpoints mode saves the horizontal and vertical render samples as raw f32 bits
at each mixed-sign subnormal midpoint of normal inputs, including ambiguous horizontal samples.
Nothing here touches an Apple binary.
"""
import math, os, random, struct, sys, zlib, array
from pathlib import Path
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import make_oracle_683 as M683, make_oracle_672 as M672

FQ = [206 / 256, 170 / 256, 196 / 256, 60 / 256, 86 / 256, 50 / 256]
W32 = [struct.unpack("<f", struct.pack("<f", v))[0] for v in (0.0187452994287014, -0.10063599795103073, 0.5818910002708435)]
f32 = lambda x: struct.unpack("<f", struct.pack("<f", x))[0]
hv = M683.hv


def grid(a): return 2.0 ** (max(math.frexp(a)[1] - 1, -14) - 10)
def h_ra(x): return math.copysign(math.floor(abs(x) / grid(abs(x)) + 0.5) * grid(abs(x)), x) if x else 0.0
def h_rz(x): return math.copysign(math.floor(abs(x) / grid(abs(x))) * grid(abs(x)), x) if x else 0.0
def E(x): return math.frexp(abs(x))[1] - 1


def trunc_sum(a, b, f):
    """The sum Core Image rounds, and whether it lies on a half tie with bits dropped (ciscale_669.trunc_fetch for one fetch)."""
    pa, pb = a * (1 - f), b * f
    if a * b >= 0: return pa + pb, False
    big = abs(pa) >= abs(pb); PB, PS = (pa, pb) if big else (pb, pa)
    g = 2.0 ** (E(a if big else b) + E(1 - f if big else f) - 17)
    c = PB + math.copysign(math.floor(abs(PS) / g) * g, PS)
    return c, c != pa + pb and (abs(c) / grid(abs(c))) % 1 == 0.5


def vertical(H):
    s = f32(H + H); o = f32(W32[2] * s); o = f32(o + W32[1] * s); return f32(o + W32[0] * s)


def render_fetch(fetch, q, rows):
    weighted = f32(W32[min(q, 5 - q)] * fetch)
    return vertical(h_rz(weighted)) if rows else weighted


def observed(o, a, b, q, rows):
    """The half fetches (a list) that explain the render value o."""
    f = FQ[q]; base = h_ra(a * (1 - f) + b * f); u = grid(abs(base)) if base else 2.0 ** -24
    return [c for c in (base - u, base, base + u) if render_fetch(c, q, rows) == o]


def pairs_inputs():
    r = random.Random(6721); out = []
    for _ in range(M672.PAIR_K):
        for p in M672.PAIR_POS:
            for c in range(4): out.append((p, c) + tuple(M672.pair_value(r)))
    return out


def sample_index(j, p, channel, q):
    i = (p + 5 - 2 * q) // 2
    return (j * 32 + i) * 4 + channel


def pair_midpoints():
    """Yield the sample index, operands, tap and exact midpoint from the round-5 inputs."""
    pairs_per_line = len(M672.PAIR_POS) * 4
    for k, (p, channel, a, b) in enumerate(pairs_inputs()):
        if a * b >= 0 or min(abs(a), abs(b)) < 2.0 ** -14:
            continue
        for q, f in enumerate(FQ):
            value = a * (1 - f) + b * f
            if 0 < abs(value) < 2.0 ** -14 and abs(value) / 2.0 ** -24 % 1 == 0.5:
                yield sample_index(k // pairs_per_line, p, channel, q), a, b, q, value


def write_pair_midpoints(rows_path, cols_path, dest):
    rows, cols = (Path(path).read_bytes() for path in (rows_path, cols_path))
    if len(rows) != len(cols) or len(rows) != M672.PAIR_K * 32 * 4 * 4:
        raise ValueError("unexpected round-5 render size")
    with Path(dest).open("w", encoding="ascii", newline="\n") as out:
        out.write("sample\trows_f32_bits\tcols_f32_bits\n")
        for index, *_ in sorted(pair_midpoints()):
            row_bits = struct.unpack_from("<I", rows, index * 4)[0]
            col_bits = struct.unpack_from("<I", cols, index * 4)[0]
            out.write(f"{index}\t{row_bits:08x}\t{col_bits:08x}\n")


def records(path, items, rows):
    out = array.array("f"); out.frombytes(open(path, "rb").read()); res = []
    for s, (j, p, c, a, b) in enumerate(items):
        for q in range(6):
            o = out[sample_index(j, p, c, q)]
            res.append((a, b, q, observed(o, a, b, q, rows)))
    return res


def main(sr, sc, pr, pc, dest):
    sw = [(s // 12, M683.PAIR_POS[(s % 12) // 4], s % 4, hv(a), hv(b)) for s, (a, b) in enumerate(M683.sweep_values())]
    pi = [(k // 12, p, c, a, b) for k, (p, c, a, b) in enumerate(pairs_inputs())]
    got = {}
    for path, items, rows in ((sr, sw, True), (sc, sw, False), (pr, pi, True), (pc, pi, False)):
        for a, b, q, obs in records(path, items, rows):
            if a * b >= 0 or len(obs) != 1: continue
            f = FQ[q]; c, tie = trunc_sum(a, b, f); ex = a * (1 - f) + b * f; fr = abs(ex) / grid(abs(ex)) % 1 if ex else 0
            near = 0.4921875 <= fr < 0.5 and (0.5 - fr) * grid(abs(ex)) <= 2.0 ** (max(E(a), E(b)) - 18)
            subnormal_tie = 0 < abs(c) < 2.0 ** -14 and abs(c) / 2.0 ** -24 % 1 == 0.5
            if tie or near or subnormal_tie:
                prev = got.setdefault((a, b, q), obs[0]); assert prev == obs[0], (a, b, q)
    recs = sorted(got.items())
    buf = b"".join(struct.pack("<HHBH", *(struct.unpack("<H", struct.pack("<e", v))[0] for v in (a, b)), q, struct.unpack("<H", struct.pack("<e", o))[0]) for (a, b, q), o in recs)
    open(dest, "wb").write(zlib.compress(buf, 9)); print(dest, len(recs), "records", len(buf), "bytes")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--pair-midpoints"]:
        write_pair_midpoints(*sys.argv[2:])
    else:
        main(*sys.argv[1:6])
