#!/usr/bin/env python3
"""Probe catalogues for the gaps of 7.INIX-440 and 7.INIX-430 (7.INIX-445): python3 scripts/assets/make_oracle_445.py DIR [NAME...]
Writes DIR/<name>.xcassets. Name prefixes (the workflow actool-oracle.yml, scope vision440, compiles them on the Mac):
  pal-*  visionOS AppIcon stacks of three 1024 px layers (Back is the probe, Middle its alpha 128 twin, Front the channels rotated): which images actool keeps in the palette form and
         which in the second deepmap2 form, and more translucent ramps for the row mode cost.
  wid-*  one visionOS image set (2x) of a many colour gradient, widths 16 to 4096: the form and the band height at other widths.
  lz-*   one visionOS image set (2x, few colours, under 4096 pixels): the LZVN op streams of actool's index planes.
  tv-*   tvOS brand assets whose App Store stack (1280x768) has a small back layer, so the flattened image is tiny: the row-run form (MLEC type 1).
Python 3.9 standard library only (the Mac runner's python3)."""
import json, math, os, shutil, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from make_oracle_237 import png, Rng
import make_oracle_239 as T

N = 1024
BASE = (30, 60, 200)

# ---- pal-*: a probe is (kind, fn): 'x' fn(x) -> colour for every row, 'y' fn(y) -> colour for every column, 'xy' fn(x, y) -> colour; a colour is (r, g, b) or (r, g, b, a)
def ramp(v): return v * 255 // (N - 1)
def table(k):
    """k pairwise different colours."""
    return [((i * 37) % 256, (i // 256) * 50 + 10, (i * 7) % 256) for i in range(k)]
def rnd(k, block, seed):
    r = Rng(seed); t = table(k); cache = {}
    def f(x, y):
        key = (x // block, y // block)
        if key not in cache: cache[key] = t[r.next() % k]
        return cache[key]
    return f
def dots(n, seed):
    r = Rng(seed); d = {}
    for i in range(n): d[(r.next() % N, r.next() % N)] = (i % 256, 200 + i // 256, 3)
    return lambda x, y: d.get((x, y), BASE)
def wave(x, y): return (int(128 + 100 * math.sin(x / 97.0)), int(128 + 100 * math.sin(y / 61.0)), int(128 + 60 * math.sin((x + y) / 150.0)))

PAL = {}
for _n in (2, 3, 4, 5, 6, 8, 9, 12, 16, 32, 64, 128): PAL["bx%d" % _n] = ("x", lambda x, n=_n: (30 + x * n // N, 60, 200))   # bx8 is gx-slow of 7.INIX-440
for _n in (2, 3, 4, 8, 12): PAL["bw%d" % _n] = ("x", lambda x, n=_n: (30 + (x * n // N) * 20, 60, 200))
PAL["bg8"] = ("x", lambda x: (30, 60 + x * 8 // N, 200)); PAL["bb8"] = ("x", lambda x: (30, 60, 100 + x * 8 // N))
PAL["bx8hi"] = ("x", lambda x: (200 + x * 8 // N, 60, 200)); PAL["bx8rgb"] = ("x", lambda x: (30 + x * 8 // N, 60 + x * 8 // N, 200 + x * 8 // N))
for _n in (2, 4, 8, 16, 64): PAL["by%d" % _n] = ("y", lambda y, n=_n: (30 + y * n // N, 60, 200))
PAL["bxy8"] = ("xy", lambda x, y: (30 + (x + y) * 8 // (2 * N), 60, 200))
PAL["chk8"] = ("xy", lambda x, y: (30 + ((x // 128) + (y // 128)) % 8, 60, 200))
PAL["c3"] = ("x", lambda x: [(255, 0, 0), (0, 255, 0), (0, 0, 255)][x * 3 // N])
for _k in (4, 16, 200, 256, 257, 300, 1000): PAL["rnd%d" % _k] = ("xy", rnd(_k, 1, 100 + _k))
for _k in (8, 64, 300): PAL["tile%d" % _k] = ("xy", rnd(_k, 16, 200 + _k))
PAL["dots100"] = ("xy", dots(100, 7)); PAL["dots300"] = ("xy", dots(300, 8))
PAL["wave"] = ("xy", wave)
PAL["gd"] = ("xy", lambda x, y: (ramp((x + y) // 2), 60, 200))
# translucent ramps (alpha in the fourth value)
PAL["trB"] = ("xy", lambda x, y: (30, ramp(x), 200, 255 - ramp(y) // 2))
PAL["trC"] = ("xy", lambda x, y: (ramp(y), 60, 200, 255 - ramp(x) // 4))
PAL["trD"] = ("xy", lambda x, y: (ramp(x), 60, 200, 255 - ramp(y)))
PAL["trE"] = ("xy", lambda x, y: (ramp(x), ramp(y), ramp((x + y) // 2), 200))
PAL["trF"] = ("xy", lambda x, y: (ramp(x), ramp(x), ramp(x), 255 - ramp(y) // 2))
PAL["trG"] = ("x", lambda x: (ramp(x), 60, 200, 128 + x // 8))
PAL["trH"] = ("xy", lambda x, y: (ramp(x), 60, 200, 255 - ramp(y) // 8))

def layer_rows(kind, fn, mode):
    """The 1024 RGBA rows of the Back (mode 0), Middle (1: alpha 128) or Front (2: channels rotated, alpha 255) layer."""
    def conv(c):
        c = tuple(c) + ((255,) if len(c) == 3 else ())
        if mode == 1: return c[:3] + (128,)
        if mode == 2: return (c[1], c[2], c[0], 255)
        return c
    if kind == "x":
        row = b"".join(bytes(conv(fn(x))) for x in range(N)); return [row] * N
    if kind == "y": return [bytes(conv(fn(y))) * N for y in range(N)]
    return [b"".join(bytes(conv(fn(x, y))) for x in range(N)) for y in range(N)]

def write_pal(root, name):
    kind, fn = PAL[name[4:]]
    cat = os.path.join(root, name + ".xcassets"); stack = os.path.join(cat, "AppIcon.solidimagestack")
    info = '{"info":{"author":"xcode","version":1}'
    os.makedirs(stack, exist_ok=True); open(os.path.join(cat, "Contents.json"), "w").write(info + "}")
    open(os.path.join(stack, "Contents.json"), "w").write(info + ',"layers":[{"filename":"Front.solidimagestacklayer"},{"filename":"Middle.solidimagestacklayer"},{"filename":"Back.solidimagestacklayer"}]}')
    for mode, lay in ((0, "Back"), (1, "Middle"), (2, "Front")):
        d = os.path.join(stack, lay + ".solidimagestacklayer"); s = os.path.join(d, "Content.imageset"); os.makedirs(s, exist_ok=True)
        open(os.path.join(d, "Contents.json"), "w").write(info + "}")
        open(os.path.join(s, "Contents.json"), "w").write(info + ',"images":[{"filename":"layer.png","idiom":"vision","scale":"2x"}]}')
        open(os.path.join(s, "layer.png"), "wb").write(png(N, N, b"".join(layer_rows(kind, fn, mode))))

# ---- wid-*: image sets of other widths
BAND = 2090000
WIDTHS = (16, 32, 64, 100, 128, 200, 255, 256, 257, 300, 384, 500, 512, 513, 640, 768, 800, 1000, 1023, 1025, 1100, 1280, 1500, 1536, 2000, 2048, 2500, 3000, 4096)
def wid_size(w):
    bh = BAND // (7 * w + 1)
    return w, max(64, min(int(2.3 * bh) + 5, 1000000 // w))
WID = {"wid-%d" % w: wid_size(w) for w in WIDTHS}
for _h in (290, 291, 292, 582, 583, 873, 874): WID["wid-1024x%d" % _h] = (1024, _h)   # the band height 291 at width 1024: one band, two bands, three bands
for _w, _h in ((256, 1166), (256, 1167), (256, 1168), (512, 583), (512, 584), (512, 585)): WID["wid-%dx%d" % (_w, _h)] = (_w, _h)
for _w, _h in ((64, 64), (128, 128), (190, 190), (256, 256), (400, 300)): WID["wid-small%dx%d" % (_w, _h)] = (_w, _h)
WIDB = {"wid-b8-%dx%d" % (w, h): (w, h) for w, h in ((1024, 1024), (512, 512), (256, 256), (1000, 600), (2048, 400), (640, 384))}   # eight colour bands: palette or deepmap2 at other widths
def bands8(w, h):
    row = b"".join(bytes((30 + x * 8 // w, 60, 200, 255)) for x in range(w)); return row * h
def grad(w, h):
    wx, hy, s = max(w - 1, 1), max(h - 1, 1), max(w + h - 2, 1)
    cols = [(x * 255 // wx, x * 255 // s) for x in range(w)]
    out = bytearray()
    for y in range(h):
        g = y * 255 // hy
        for x in range(w): out += bytes((cols[x][0], g, (x + y) * 255 // s, 255))
    return bytes(out)

def imageset(root, name, w, h, data, scale="2x", idiom="vision"):
    cat = os.path.join(root, name + ".xcassets"); s = os.path.join(cat, "I.imageset"); os.makedirs(s, exist_ok=True)
    info = '"info":{"author":"xcode","version":1}'
    open(os.path.join(cat, "Contents.json"), "w").write("{" + info + "}")
    open(os.path.join(s, "Contents.json"), "w").write('{"images":[{"filename":"i.png","idiom":"%s","scale":"%s"}],%s}' % (idiom, scale, info))
    open(os.path.join(s, "i.png"), "wb").write(png(w, h, data))

# ---- lz-*: small few colour pictures (rgb values; the plane actool stores is what is read back)
A_, B_, C_, D_ = (200, 30, 30, 255), (30, 200, 30, 255), (30, 30, 200, 255), (230, 230, 30, 255)
def pic(w, h, f): return b"".join(bytes(f(x, y)) for y in range(h) for x in range(w))
def rr(seed, k, w, h):
    r = Rng(seed); cs = [(40 + 13 * i, 250 - 12 * i, 60 + 9 * i, 255) for i in range(k)]
    return pic(w, h, lambda x, y: cs[r.next() % k])
def runs(seed, w, h, mx):
    r = Rng(seed); cs = [A_, B_, C_]; out = []; n = 0; c = 0
    while len(out) < w * h:
        n = 1 + r.next() % mx; c = (c + 1 + r.next() % 2) % 3; out += [c] * n
    return b"".join(bytes(cs[i]) for i in out[:w * h])
LZ = {
    "lz-u9x8": (9, 8, lambda: pic(9, 8, lambda x, y: A_)), "lz-u10x10": (10, 10, lambda: pic(10, 10, lambda x, y: A_)), "lz-u12x12": (12, 12, lambda: pic(12, 12, lambda x, y: A_)),
    "lz-u16x16": (16, 16, lambda: pic(16, 16, lambda x, y: A_)), "lz-u21x13": (21, 13, lambda: pic(21, 13, lambda x, y: A_)), "lz-u24x24": (24, 24, lambda: pic(24, 24, lambda x, y: A_)),
    "lz-u31x31": (31, 31, lambda: pic(31, 31, lambda x, y: A_)), "lz-u33x31": (33, 31, lambda: pic(33, 31, lambda x, y: A_)), "lz-u40x40": (40, 40, lambda: pic(40, 40, lambda x, y: A_)),
    "lz-u48x48": (48, 48, lambda: pic(48, 48, lambda x, y: A_)), "lz-u56x56": (56, 56, lambda: pic(56, 56, lambda x, y: A_)), "lz-u9x9": (9, 9, lambda: pic(9, 9, lambda x, y: A_)),
    "lz-u10x9": (10, 9, lambda: pic(10, 9, lambda x, y: A_)), "lz-u11x9": (11, 9, lambda: pic(11, 9, lambda x, y: A_)), "lz-u13x7": (13, 7, lambda: pic(13, 7, lambda x, y: A_)),
}
for _n, _f in {
    "h2": lambda x, y: (A_, B_)[y & 1], "h3": lambda x, y: (A_, B_, C_)[y % 3], "v2": lambda x, y: (A_, B_)[x & 1], "v3": lambda x, y: (A_, B_, C_)[x % 3],
    "v5": lambda x, y: (A_, B_, C_, D_, A_)[x % 5], "v7": lambda x, y: (A_, B_, C_, D_, A_, B_, C_)[x % 7], "chk1": lambda x, y: (A_, B_)[(x + y) & 1],
    "chk4": lambda x, y: (A_, B_)[(x // 4 + y // 4) & 1], "diag3": lambda x, y: (A_, B_, C_)[(x + y) % 3], "half": lambda x, y: A_ if x < 20 else B_,
    "halfy": lambda x, y: A_ if y < 12 else B_, "frame": lambda x, y: A_ if x in (0, 39) or y in (0, 23) else B_,
    "dot": lambda x, y: A_ if (x, y) == (20, 12) else B_, "dots": lambda x, y: A_ if x % 9 == 4 and y % 7 == 3 else B_,
    "grad16": lambda x, y: (x // 3 * 15 % 256, 60, 100, 255), "gradv": lambda x, y: (y * 10 % 256, 60, 100, 255),
    "ring": lambda x, y: A_ if 40 < (x - 20) ** 2 + (y - 12) ** 2 < 100 else B_, "bands4": lambda x, y: (A_, B_, C_, D_)[x // 10],
    "step": lambda x, y: A_ if x + y < 30 else B_,
}.items(): LZ["lz-" + _n] = (40, 24, lambda f=_f: pic(40, 24, f))
for _s, (_k, _w, _h) in enumerate(((2, 32, 32), (2, 40, 24), (3, 32, 32), (3, 40, 24), (4, 32, 32), (16, 32, 32), (16, 40, 24), (2, 10, 10), (2, 20, 12), (3, 50, 50))):
    LZ["lz-r%d-%dx%d" % (_k, _w, _h)] = (_w, _h, lambda s=_s, k=_k, w=_w, h=_h: rr(900 + s, k, w, h))
for _s, _m in enumerate((3, 6, 12, 40)): LZ["lz-runs%d" % _m] = (40, 24, lambda s=_s, m=_m: runs(70 + s, 40, 24, m))

# ---- tv-*: App Store stack (1280x768) with a small back layer; the flattened image is the back layer composited with the layers above it
WHITE0 = (0, 0, 0, 0)
def tv_pic(w, h, f): return ("img", w, h, f)
def tv_uniform(w, h): return tv_pic(w, h, lambda x, y: (235, 90, 40, 255))
TV = {}
for _w, _h in ((1, 1), (2, 2), (3, 3), (4, 4), (8, 8), (10, 10), (16, 15), (15, 16), (16, 16), (17, 16), (12, 20), (20, 12), (40, 6), (31, 8), (25, 10), (21, 12), (24, 12), (32, 8), (20, 13), (21, 13), (20, 20), (30, 30), (32, 16), (64, 38)):
    TV["tv-u%dx%d" % (_w, _h)] = tv_uniform(_w, _h)
for _n, _f in {
    "half": lambda x, y: A_ if x < 10 else B_, "halfy": lambda x, y: A_ if y < 6 else B_, "bands3": lambda x, y: (A_, B_, C_)[x * 3 // 20],
    "grad": lambda x, y: (x * 12, 60, 100, 255), "rows2": lambda x, y: (A_, B_)[y & 1], "chk2": lambda x, y: (A_, B_)[(x // 2 + y // 2) & 1],
    "dot": lambda x, y: A_ if (x, y) == (7, 5) else B_, "tr": lambda x, y: (235, 90, 40, 128), "trg": lambda x, y: (235, 90, 40, 20 * y + 15),
    "hole": lambda x, y: (0, 0, 0, 0) if x < 4 and y < 4 else (235, 90, 40, 255), "clear": lambda x, y: (0, 0, 0, 0),
    "rowsame": lambda x, y: (A_, B_, C_, D_)[x % 4], "rowdiff": lambda x, y: (x * 10 + y, y * 20, x * y % 256, 255),
}.items(): TV["tv-c20x12-" + _n] = tv_pic(20, 12, _f)
_r = Rng(5)
_nz2, _nz16, _nzall = [(A_, B_)[_r.next() & 1] for _ in range(20 * 12)], [(40 + 10 * (_r.next() % 16), 80, 120, 255) for _ in range(20 * 12)], [(_r.next() & 255, _r.next() & 255, _r.next() & 255, 255) for _ in range(20 * 12)]
TV["tv-c20x12-noise2"] = tv_pic(20, 12, lambda x, y: _nz2[y * 20 + x]); TV["tv-c20x12-noise16"] = tv_pic(20, 12, lambda x, y: _nz16[y * 20 + x])
TV["tv-c20x12-noiseall"] = tv_pic(20, 12, lambda x, y: _nzall[y * 20 + x])
for _w, _h in ((8, 8), (16, 16), (24, 12), (32, 16)):
    _rr = Rng(11); _p = [(_rr.next() & 255, _rr.next() & 255, 40, 255) for _ in range(_w * _h)]
    TV["tv-n%dx%d" % (_w, _h)] = tv_pic(_w, _h, lambda x, y, p=_p, w=_w: p[y * w + x])
    TV["tv-g%dx%d" % (_w, _h)] = tv_pic(_w, _h, lambda x, y, w=_w, h=_h: (x * 255 // (w - 1), y * 255 // (h - 1), 90, 255))

for _n in ("u20x12", "c20x12-half", "c20x12-noise2", "n16x16"): TV["tv-x2-" + _n.replace("c20x12-", "c").replace("u20x12", "u")] = TV["tv-" + _n]   # the same pictures at 1x and 2x

def tv_layer_png(kind, s, cw, ch):
    if kind[0] == "img":
        _, w, h, f = kind
        return png(w * s, h * s, b"".join(bytes(f(x // s, y // s)) for y in range(h * s) for x in range(w * s)))
    return _orig_layer_png(kind, s, cw, ch)
_orig_layer_png = T.layer_png
T.layer_png = tv_layer_png

def write_tv(root, name):
    img = TV[name]; w, h = img[1], img[2]
    # the App Store stack: the picture, then a transparent layer of its size; the small stack fills its canvas (so only the large stack is odd)
    T.write_catalogue(root, name, {"small": T._F, "large": [img, ("img", w, h, lambda x, y: WHITE0)], "ss": (1, 2), "ls": (1, 2) if name.startswith("tv-x2-") else (1,)})

def all_names():
    return ["pal-" + n for n in PAL] + sorted(WID) + sorted(WIDB) + sorted(LZ) + sorted(TV)

def write(root, name):
    if name.startswith("pal-"): write_pal(root, name)
    elif name in WID: w, h = WID[name]; imageset(root, name, w, h, grad(w, h))
    elif name in WIDB: w, h = WIDB[name]; imageset(root, name, w, h, bands8(w, h))
    elif name in LZ: w, h, f = LZ[name]; imageset(root, name, w, h, f())
    elif name in TV: write_tv(root, name)
    else: raise SystemExit("unknown probe " + name)

if __name__ == "__main__":
    if len(sys.argv) < 2: sys.exit(__doc__)
    for n in all_names():
        if len(sys.argv) > 2 and not any(n == a or (a.endswith("*") and n.startswith(a[:-1])) for a in sys.argv[2:]): continue
        write(sys.argv[1], n); print(n, flush=True)
