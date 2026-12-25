#!/usr/bin/env python3
"""4.INIX-647: checks the linear filtering model of docs/research/inix-647-metal-filtering.md against a capture of the fx647 plan.
    python3 fit_filter.py LOG        LOG: mac-xcode26.log here, or a Linux run of plan.txt. Prints, per kernel, how many output values the model gives exactly."""
import re, sys
import numpy as np

def load(log):
    return {m.group(1): bytes.fromhex(m.group(2)) for m in re.finditer(r'^HEX (fx@macosx:\S+) ([0-9a-f]+)$', open(log).read(), re.M)}

def apple_linear(T, p):
    """T: 16x16x4 integer texels; p: Nx2 normalised coordinates (float32). Clamp to edge."""
    u = np.float32(p * 16) - np.float32(0.5)                       # texel position in float
    q = np.floor(u.astype(np.float64) * 256 + 0.5)                 # rounded to 1/256 texel, half up
    i0 = np.floor(q / 256).astype(int); w = q - i0 * 256           # integer weights 0..255
    c = lambda z: np.clip(z, 0, 15)
    x0, y0, a, b = i0[:, 0], i0[:, 1], w[:, 0:1], w[:, 1:2]
    s = ((256 - a) * (256 - b) * T[c(y0), c(x0)] + a * (256 - b) * T[c(y0), c(x0 + 1)]
         + (256 - a) * b * T[c(y0 + 1), c(x0)] + a * b * T[c(y0 + 1), c(x0 + 1)])
    k = np.floor(s / 4096 + 0.5)                                   # 1/16 of a unorm step, half up
    return np.float32(k / 4080)                                    # the float nearest k / (16 * 255)

def nearest(T, p):
    x = np.clip(np.floor(np.float32(p * 16)), 0, 15).astype(int)
    return np.float32(T[x[:, 1], x[:, 0]] / 255)

D = load(sys.argv[1])
for k, out, fn in (("fx_filt_x", "buf0", apple_linear), ("fx_filt_y", "buf0", apple_linear), ("fx_filt_r", "buf0", apple_linear),
                   ("fx_filt_rh", "buf0", apple_linear), ("fx_filt_n", "buf0", nearest), ("fx_filt_n", "buf4", apple_linear)):
    cid = "fx@macosx:" + k
    T = np.frombuffer(D[cid + ".tex0"], np.uint8).reshape(16, 16, 4).astype(np.float64)
    p = np.frombuffer(D[cid + ".buf2"], np.float32).reshape(-1, 2)
    got = np.frombuffer(D[cid + "." + out], np.float16 if k == "fx_filt_rh" else np.float32).reshape(-1, 4)
    want = fn(T, p)
    if k == "fx_filt_rh": want = want.astype(np.float16)
    print(f"{k} {out}: {np.count_nonzero(want == got)} of {got.size} equal")
