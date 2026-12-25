#!/usr/bin/env python3
"""Probe catalogues for the deepmap2 gaps of 7.INIX-465 and 7.INIX-473 (7.INIX-470): python3 scripts/assets/make_oracle_470.py DIR [NAME...]
Writes DIR/<name>.xcassets; the workflow actool-oracle.yml (scope deepmap470) compiles them, vi-* for visionOS and tv-* for tvOS. Python 3.9 standard library only (the Mac runner's python3).
  vi-tie-*  visionOS image sets of 256 opaque colours of ONE hash slot (XOR of the BGRA bytes), only two channels varying (R and G, R and B, or G and B: the third and alpha fixed), placed at random
            in 128 x 128 pixels: the order of tied palette entries is read off the palette of each car as a function of the colour value.
  vi-rc-*   visionOS image sets (256 x 400, integer content only) for the row mode cost of the colour deepmap2 form: smooth waves with noise of amplitude k on all or one channel, ramps, tiles, translucent ramps.
  tv-pal-*  tvOS stacks with a 640 x 384 translucent layer of other colours (the 181 colour layer of t240_L_trans: slot order of tied entries).
  tv-gn-*   tvOS Top Shelf images of grey, grey+alpha and colour noise with other seeds and levels (row mode cost of the grey and colour forms, the misses of t240_S_gnoise, colnoise12, gmix).
  tv-mx-*   tvOS stacks like t240_L_mixed (grey and translucent layers over a ramp) with other sizes, for the row 41 mode of its 1.0.0 sheet."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from make_oracle_237 import Rng
from make_oracle_445 import imageset
import make_oracle_240 as M

# ---- vi-tie-*
def tie_pixels(kind, fixed, k, seed=1):
    """256 colours of one slot: kind 'rg' (R = i, G = i ^ k, B = fixed), 'rb' (R = i, B = i ^ k, G = fixed) or 'gb'; every colour once, then random picks, 128 x 128 RGBA."""
    r = Rng(seed); order = list(range(256))
    for i in range(255, 0, -1): j = r.next() % (i + 1); order[i], order[j] = order[j], order[i]
    ids = order + [r.next() & 255 for _ in range(128 * 128 - 256)]
    def px(i):
        a, b = i, i ^ k
        return {"rg": (a, b, fixed), "rb": (a, fixed, b), "gb": (fixed, a, b)}[kind] + (255,)
    return b"".join(bytes(px(i)) for i in ids)
TIE = {"vi-tie-rg-a": ("rg", 0x10, 0x55), "vi-tie-rg-b": ("rg", 0x77, 0xA3), "vi-tie-rg-z": ("rg", 0, 0), "vi-tie-rb-a": ("rb", 0x20, 0x3C), "vi-tie-rb-b": ("rb", 0xC8, 0x81),
       "vi-tie-gb-a": ("gb", 0x40, 0x0F), "vi-tie-gb-b": ("gb", 0x05, 0xF0), "vi-tie-gb-z": ("gb", 0xFF, 0)}

# ---- vi-rc-*
W, H = 256, 400
def tri(v, p): return abs(v % (2 * p) - p) * 255 // p
def rc_pixels(name):
    kind, k = RC[name]; r = Rng(sum(map(ord, name))); out = bytearray()
    for y in range(H):
        for x in range(W):
            n = [(r.next() >> 8) % (2 * k + 1) - k if k else 0 for _ in range(3)]
            if kind in ("all", "r", "g", "b"):
                c = [tri(x * 3 + y, 97) // 2 + tri(y * 2, 61) // 3 + 40, tri(x + y * 2, 83) // 2 + tri(x * 2, 53) // 4 + 40, tri(x * 2 + y * 3, 131) * 3 // 4 + 20]
                c = [c[i] + (n[i] if kind == "all" or "rgb"[i] == kind else 0) for i in range(3)]; a = 255
            elif kind == "hx": c = [x * 255 // (W - 1) + n[0], 60 + n[1], 200 + n[2]]; a = 255
            elif kind == "vy": c = [30 + n[0], y * 255 // (H - 1) + n[1], 200 + n[2]]; a = 255
            elif kind == "tile":
                key = (x // 16 * 7919 + y // 16 * 104729) & 0xFFFF; q = Rng(key + 3).next(); c = [(q >> 3) & 255, (q >> 11) & 255, (q >> 19) & 255]; a = 255
            else:  # tr: translucent ramp with noise on the colour
                c = [x * 255 // (W - 1) + n[0], 60 + n[1], 200 + n[2]]; a = 255 - y * 127 // (H - 1)
            out += bytes([max(0, min(255, v)) for v in c] + [a])
    return bytes(out)
RC = {}
for _k in (0, 1, 2, 3, 5, 8, 16, 40): RC["vi-rc-all%d" % _k] = ("all", _k)
for _c in "rgb":
    for _k in (2, 8): RC["vi-rc-%s%d" % (_c, _k)] = (_c, _k)
for _k in (0, 2, 6): RC["vi-rc-hx%d" % _k] = ("hx", _k); RC["vi-rc-vy%d" % _k] = ("vy", _k); RC["vi-rc-tr%d" % _k] = ("tr", _k)
RC["vi-rc-tile"] = ("tile", 0)

# ---- tv-*
def half(rgb, a0, a1): return ("half", rgb, a0, a1)
_layer = M.layer
def layer(cw, ch, s, spec):
    if spec[0] == "rect" and isinstance(spec[3], tuple) and spec[3][0] == "half":
        _, rgb, a0, a1 = spec[3]; pw, ph = spec[1] * s, spec[2] * s
        return M.png(pw, ph, M.vgrad(pw, ph, lambda y, h: tuple(rgb) + (a0 + y * (a1 - a0) // (h - 1),)))
    return _layer(cw, ch, s, spec)
M.layer = layer
_noise_png = M.noise_png
def noise_png(w, h, kind, seed):
    """kinds gn<levels> (grey noise), gna<levels> (grey + alpha), cn (colour noise on a ramp as `col`)"""
    if kind.startswith("gna") and kind[3:].isdigit(): return M.png(w, h, M.noise(w, 2, seed, int(kind[3:]), alpha=True), 4)
    if kind.startswith("gn") and kind[2:].isdigit(): return M.png(w, h, M.noise(w, 1, seed, int(kind[2:])), 0)
    return _noise_png(w, h, kind, seed)
M.noise_png = noise_png
_write = M.write
TV = {}
for _i, (_rgb, _a0, _a1) in enumerate((((230, 80, 60), 40, 220), ((10, 200, 90), 40, 220), ((255, 255, 255), 40, 220), ((128, 0, 255), 10, 250), ((200, 200, 40), 100, 255), ((230, 80, 60), 0, 255))):
    TV["tv-pal-%d" % _i] = dict(small=[M.RAMP, M.rect(200, 120, half(_rgb, _a0, _a1))], large=[M.RAMP, M.rect(640, 384, half(_rgb, _a0, _a1))], ss=(1,), ls=(1,))
for _kind in ("gn256", "gn16", "gn4", "gna256", "gna16", "col", "gnoise"):
    for _s in (1, 2): TV["tv-gn-%s-%d" % (_kind, _s)] = dict(small=M.SMALL3[:2], large=M.LARGE3[:2], shelf=M.shelf(M.T, (1, _kind), (2, _kind)))
GR, HF = M.rect(100, 60, "grey"), M.rect(100, 60, "half")
TV["tv-mx-a"] = dict(small=[M.RAMP, M.rect(100, 60, "grey"), M.rect(100, 60, "half")], large=[M.RAMP, M.rect(320, 192, "grey"), M.rect(320, 192, "half")])
TV["tv-mx-b"] = dict(small=[M.RAMP, M.rect(100, 60, (255, 255, 255, 255)), M.rect(100, 60, "grey"), M.rect(100, 60, "half")], large=[M.RAMP, M.rect(320, 192, (255, 255, 255, 255)), M.rect(320, 192, "grey"), M.rect(320, 192, "half")])
TV["tv-mx-c"] = dict(small=[M.RAMP, M.rect(100, 60, "grey"), M.rect(100, 60, "half"), M.rect(60, 40, "half")], large=[M.RAMP, M.rect(320, 192, "grey"), M.rect(320, 192, "half"), M.rect(200, 120, "half")])
TV["tv-mx-d"] = dict(small=M.CATALOGUES["t240_L_mixed"]["small"], large=M.CATALOGUES["t240_L_mixed"]["large"], ss=(1,), ls=(1,))
TV["tv-mx-e"] = dict(small=[M.RAMP, M.rect(100, 60, "greya"), M.rect(100, 60, "grey"), M.rect(100, 60, "half")], large=[M.RAMP, M.rect(320, 192, "greya"), M.rect(320, 192, "grey"), M.rect(320, 192, "half")])

def all_names(): return sorted(TIE) + sorted(RC) + sorted(TV)

def write(root, name):
    if name in TIE: kind, fixed, k = TIE[name]; imageset(root, name, 128, 128, tie_pixels(kind, fixed, k, sum(map(ord, name))))
    elif name in RC: imageset(root, name, W, H, rc_pixels(name))
    elif name in TV: _write(root, name, **TV[name])
    else: raise SystemExit("unknown probe " + name)

if __name__ == "__main__":
    if len(sys.argv) < 2: sys.exit(__doc__)
    for n in all_names():
        if len(sys.argv) > 2 and not any(n == a or (a.endswith("*") and n.startswith(a[:-1])) for a in sys.argv[2:]): continue
        write(sys.argv[1], n); print(n, flush=True)
