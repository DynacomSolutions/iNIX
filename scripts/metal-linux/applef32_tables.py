#!/usr/bin/env python3
"""Build runtime/applef32.bin.z, the Apple float32 maths tables (4.INIX-646).

Apple's GPU rcp, rsqrt, exp2 and log2 read a table: the result depends only on
the mantissa (and exponent parity for rsqrt, exponent 0/-1/1 for log2). Each
table entry here is the difference between Apple's result bits and the bits of
a fixed reference made of float64 + - * only, the same arithmetic air2spv.py
emits, so the runtime adds a 2- or 4-bit delta and lands on Apple's bits.

Input: a directory of fx646 raw dumps captured on a Mac (int8 deltas of Apple
against float(double function), one per input, stride 1), as written by
scripts/metal-linux/capture646.sh and capture646-log2.sh.

  applef32_tables.py DUMPDIR [OUT]
"""
import math
import sys
import zlib

import numpy as np

D = np.float64
LN2, LOG2E, SQRT2 = D(0.6931471805599453), D(1.4426950408889634), D(1.4142135623730951)
EXPC = [D(1.0 / math.factorial(j)) for j in range(15)]
LOGC = [D(1.0 / (2 * k + 1)) for k in range(13)]


def rcp_n(v, y, n):
    for _ in range(n):
        y = y * (D(2) - v * y)
    return y


def rcp_ref(v):  # v in [1, 2)
    return rcp_n(v, D(24 / 17) - D(8 / 17) * v, 5)


def rsqrt_ref(v):  # v in [1, 4)
    y = D(1.2) - D(0.18) * v
    for _ in range(7):
        t = v * y
        t = t * y
        t = D(1.5) - D(0.5) * t
        y = y * t
    return y


def exp2f_ref(f):  # f in [0, 1): 2^f
    t = (f - D(0.5)) * LN2
    p = EXPC[14]
    for j in range(13, -1, -1):
        p = p * t + EXPC[j]
    return p * SQRT2


def log2_ref(m):  # m in [1, 2)
    hi = m >= SQRT2
    t = np.where(hi, m * D(0.5), m)
    c = np.where(hi, D(1), D(0))
    inv = rcp_n(t + D(1), np.full_like(t, D(0.5)), 5)
    s = (t - D(1)) * inv
    s2 = s * s
    p = LOGC[12]
    for k in range(11, -1, -1):
        p = p * s2 + LOGC[k]
    return c + (s * p) * D(2) * LOG2E


def fbits(a):
    return np.asarray(a, dtype=np.float32).view(np.uint32).astype(np.int64)


def pack(x, bits):
    per = 32 // bits
    x = (x.astype(np.int64) & ((1 << bits) - 1)).astype(np.uint32).reshape(-1, per)
    w = np.zeros(len(x), np.uint32)
    for j in range(per):
        w |= x[:, j] << np.uint32(bits * j)
    return w.astype("<u4").tobytes()


def main():
    src = sys.argv[1].rstrip("/") + "/"
    out = sys.argv[2] if len(sys.argv) > 2 else "applef32.bin.z"

    def apple(name, base, ref):  # Apple's bits: float(double function) plus the dump
        d = np.fromfile(f"{src}{name}-{base}-s1.i8", dtype=np.int8).astype(np.int64)
        return fbits(ref.astype(np.float32)) + d

    m = np.arange(1 << 23)
    v = 1 + m / 2.0**23
    v2 = np.concatenate([v, 2 * v])
    lg = log2_ref(v)
    t = {
        "rcp": apple("u_rcp", "3f800000", 1 / v) - fbits(rcp_ref(v)),
        "rsqrt": apple("u_rsqrt", "3f800000", 1 / np.sqrt(v2)) - fbits(rsqrt_ref(v2)),
        "exp2": apple("u_exp2", "3f800000", np.exp2(v)) - (1 << 23) - fbits(exp2f_ref(m / 2.0**23)),
        "log0": apple("u_log2", "3f800000", np.log2(v)) - fbits(lg),
        "logm1": apple("u_log2", "3f000000", np.log2(v / 2)) - fbits(lg - 1),
        "log1": (apple("u_log2", "40000000", np.log2(v * 2)) - fbits(lg + 1))[: 1 << 18],
    }
    for k, x in t.items():
        print(k, len(x), dict(zip(*np.unique(x, return_counts=True))))
    blob = b"".join([pack(t["rcp"], 2), pack(t["rsqrt"], 2), pack(t["exp2"], 2),
                     pack(t["log0"], 4), pack(t["logm1"], 4), pack(t["log1"], 4)])
    assert len(blob) == 0x1020000, hex(len(blob))
    open(out, "wb").write(zlib.compress(blob, 9))


if __name__ == "__main__":
    main()
