#!/usr/bin/env python3
"""Probe catalogues for the tvOS ZZZZRadiosityImage renditions (7.INIX-239): python3 scripts/assets/make_oracle_239.py DIR [NAME...]
Writes DIR/<name>.xcassets, each a brand asset with a 400x240 and a 1280x768 app icon stack whose back layer fills the canvas (so actool accepts it), plus optional upper
layers. The workflow actool-oracle.yml (scope radiosity239) compiles them with actool on the Mac; scripts/assets/radiosity239.py reverses the renditions from the cars.
Python 3.9 standard library only (the Mac runner's python3)."""
import os, struct, sys, zlib

def png(w, h, rgba):
    raw = b"".join(b"\0" + rgba[y * w * 4:(y + 1) * w * 4] for y in range(h))
    ch = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) + ch(b"IDAT", zlib.compress(raw, 6)) + ch(b"IEND", b"")

class Rng:
    def __init__(self, seed): self.s = seed
    def next(self):
        s = self.s; s ^= (s << 13) & 0xFFFFFFFF; s ^= s >> 17; s ^= (s << 5) & 0xFFFFFFFF; self.s = s; return s

# a layer is fn(x, y, w, h) -> (r, g, b, a) on a w x h canvas of the 1x size; (x0, y0, lw, lh) is its frame
def solid(c): return lambda x, y, w, h: c
def rect(lw, lh, c, ox=None, oy=None): return (lw, lh, c, ox, oy)  # frame of lw x lh, centred unless ox, oy are given

def noise(seed):
    r = Rng(seed); cache = {}
    def f(x, y, w, h):
        if (x, y) not in cache: v = r.next(); cache[(x, y)] = (v & 255, (v >> 8) & 255, (v >> 16) & 255, 255)
        return cache[(x, y)]
    return f

W, H = 400, 240
def at(lw, lh, c, ox, oy): return ("fill", lambda x, y, w, h: c if ox <= x < ox + lw and oy <= y < oy + lh else (0, 0, 0, 0))

BLK, WHT, ORG = (0, 0, 0, 255), (255, 255, 255, 255), (235, 90, 40, 255)
CLEAR = ("fill", solid((0, 0, 0, 0)))
def sq(x, y, n, c=WHT): return at(n, n, c, x, y)
CATALOGUES = {  # name -> layers back to front; an app icon stack needs at least two layers, so every catalogue ends in a front layer
    "r_white": [("fill", solid(WHT)), CLEAR], "r_black": [("fill", solid(BLK)), CLEAR], "r_red": [("fill", solid((255, 0, 0, 255))), CLEAR], "r_green": [("fill", solid((0, 255, 0, 255))), CLEAR],
    "r_blue": [("fill", solid((0, 0, 255, 255))), CLEAR], "r_grey": [("fill", solid((128, 128, 128, 255))), CLEAR], "r_orange": [("fill", solid(ORG)), CLEAR],
    "r_half": [("fill", lambda x, y, w, h: WHT if x >= w // 2 else BLK), CLEAR],
    "r_hgrad": [("fill", lambda x, y, w, h: (x * 255 // (w - 1),) * 3 + (255,)), CLEAR],
    "r_vgrad": [("fill", lambda x, y, w, h: (y * 255 // (h - 1),) * 3 + (255,)), CLEAR],
    "r_noise": [("fill", noise(12345)), CLEAR],
    "r_checker": [("fill", lambda x, y, w, h: WHT if ((x // 8) + (y // 8)) & 1 else BLK), CLEAR],
    "r_two": [("fill", solid(ORG)), ("rect", 200, 120, (40, 90, 235, 255), None, None), ("rect", 40, 40, WHT, None, None)],
    "r_dot": [("fill", solid(BLK)), sq(200, 120, 1)], "r_rect8": [("fill", solid(BLK)), sq(196, 116, 8)],
    "r_clear": [("fill", solid(BLK)), ("rect", 100, 100, (0, 0, 0, 0), None, None)],
    "r_strip": [("fill", solid(BLK)), at(4, 240, WHT, 0, 0)], "r_edge": [("fill", solid(BLK)), at(400, 4, WHT, 0, 0)],
    "r_rect_a": [("fill", solid(BLK)), sq(180, 100, 40, (255, 255, 255, 128))], "r_rect_g": [("fill", solid(BLK)), sq(180, 100, 40, (128, 128, 128, 255))],
    "r_rect_r": [("fill", solid(BLK)), sq(180, 100, 40, (255, 0, 0, 255))],
    "r_rect80": [("fill", solid(BLK)), sq(160, 80, 80)], "r_rect160": [("fill", solid(BLK)), sq(120, 40, 160)], "r_rect16": [("fill", solid(BLK)), sq(192, 112, 16)],
    "r_rect24": [("fill", solid(BLK)), sq(188, 108, 24)],
}
# kernel probes: 1 px lines in one colour channel each on a black back layer (the cell values are linear per channel, so a catalogue carries three lines at once)
CH = ((255, 0, 0, 255), (0, 255, 0, 255), (0, 0, 255, 255))
def _lines(horizontal, slots):  # slots: [(position, channel)] -> front layer
    def f(x, y, w, h):
        for pos, ch in slots:
            if (y if horizontal else x) == pos: return CH[ch]
        return (0, 0, 0, 0)
    return ("fill", f)
for _i in range(10):  # horizontal lines at y = 4 j and 4 j + 128 (j = 0 to 27), slot j -> catalogue j // 3, channel j % 3
    CATALOGUES["hl_%02d" % _i] = [("fill", solid(BLK)), _lines(True, [(4 * j + o, j % 3) for j in range(3 * _i, min(3 * _i + 3, 28)) for o in (0, 128)])]
for _i in range(12):  # vertical lines at x = 4 j, 4 j + 132 and 4 j + 264 (j = 0 to 33)
    CATALOGUES["vl_%02d" % _i] = [("fill", solid(BLK)), _lines(False, [(4 * j + o, j % 3) for j in range(3 * _i, min(3 * _i + 3, 34)) for o in (0, 132, 264)])]
for _i in range(11):  # 1 px lines at every phase: horizontal lines at y = 100 + n and 228 + n (n = 3 i to 3 i + 2, one colour channel each), vertical lines at x = n, n + 128, n + 256
    _n = range(3 * _i, min(3 * _i + 3, 32))
    CATALOGUES["kh_%02d" % _i] = [("fill", solid(BLK)), _lines(True, [(100 + n + o, n % 3) for n in _n for o in (0, 128)])]
    CATALOGUES["kv_%02d" % _i] = [("fill", solid(BLK)), _lines(False, [(n + o, n % 3) for n in _n for o in (0, 128, 256)])]
# which layer carries a feature: the same white 40 px square in the back, middle or front layer of a three layer stack, and a half-size stack layer
CATALOGUES["b_sq"] = [("fill", lambda x, y, w, h: WHT if 180 <= x < 220 and 100 <= y < 140 else BLK), CLEAR, CLEAR]
CATALOGUES["m_sq"] = [("fill", solid(BLK)), at(40, 40, WHT, 180, 100), CLEAR]
CATALOGUES["f_sq"] = [("fill", solid(BLK)), CLEAR, at(40, 40, WHT, 180, 100)]
CATALOGUES["s_sq"] = [("fill", solid(BLK)), ("rect", 200, 120, BLK, None, None), at(40, 40, WHT, 180, 100)]
for _i in range(2): CATALOGUES["lv_%02d" % _i] = [("fill", solid((208 + 3 * _i, 209 + 3 * _i, 210 + 3 * _i, 255))), CLEAR]  # where the cell value drops by 128: between 207 and 214
for _i in range(13):  # flat colours: the mapping of an input level to the cell value of a plateau
    CATALOGUES["cal_%02d" % _i] = [("fill", solid((20 * _i, 20 * _i + 7, 20 * _i + 14, 255))), CLEAR]
for _x in (0, 100, 180, 300, 360):  # one 40 px square at nine places: where does a feature of the canvas land in the cells
    for _y in (0, 100, 200): CATALOGUES["r_s%d_%d" % (_x, _y)] = [("fill", solid(BLK)), sq(_x, _y, 40)]

# 7.INIX-430: stacks whose back layer does not fill the canvas (actool reports an error but exits 0 and still writes a car). Each probe is
# (small stack layers, large stack layers, small scales, large scales), layers back to front as (w, h) rects in 1x points, opaque, a different colour per layer.
PALETTE = [(255, 0, 0, 255), (0, 255, 0, 255), (0, 0, 255, 255), (255, 255, 0, 255)]
def _rects(*sizes): return [("rect", w, h, PALETTE[i % 4], None, None) for i, (w, h) in enumerate(sizes)]
_F = [("fill", solid(ORG)), CLEAR]  # a stack that fills its canvas (actool accepts it)
S, T = (20, 12), (64, 38)
for _n, (_s, _l, _ss, _ls) in {
    "p_s2_20": (_rects(S, S), _F, (1, 2), (1,)), "p_s3_20": (_rects(S, S, S), _F, (1, 2), (1,)), "p_s4_20": (_rects(S, S, S, S), _F, (1, 2), (1,)),
    "p_s3_20_1x": (_rects(S, S, S), _F, (1,), (1,)), "p_s2_20_1x": (_rects(S, S), _F, (1,), (1,)), "p_s2_64": (_rects(T, T), _F, (1, 2), (1,)),
    "p_s2_300": (_rects((300, 180), (300, 180)), _F, (1, 2), (1,)), "p_s2_399": (_rects((399, 239), (399, 239)), _F, (1, 2), (1,)),
    "p_s2_wide": (_rects((400, 12), (400, 12)), _F, (1, 2), (1,)), "p_s2_tall": (_rects((20, 240), (20, 240)), _F, (1, 2), (1,)),
    "p_s2_odd": (_rects((21, 13), (21, 13)), _F, (1, 2), (1,)), "p_s2_over": (_rects((500, 300), (500, 300)), _F, (1, 2), (1,)),
    "p_s2_up": (_rects(S, (100, 60)), _F, (1, 2), (1,)), "p_s2_down": (_rects((100, 60), S), _F, (1, 2), (1,)), "p_s3_up": (_rects(S, S, (100, 60)), _F, (1, 2), (1,)),
    "p_l2_64": (_F, _rects(T, T), (1, 2), (1,)), "p_l3_64": (_F, _rects(T, T, T), (1, 2), (1,)), "p_l4_64": (_F, _rects(T, T, T, T), (1, 2), (1,)),
    "p_l2_20": (_F, _rects(S, S), (1, 2), (1,)), "p_l3_20": (_F, _rects(S, S, S), (1, 2), (1,)), "p_l2_640": (_F, _rects((640, 384), (640, 384)), (1, 2), (1,)),
    "p_l3_640": (_F, _rects((640, 384), (640, 384), (640, 384)), (1, 2), (1,)), "p_l2_1279": (_F, _rects((1279, 767), (1279, 767)), (1, 2), (1,)),
    "p_l2_wide": (_F, _rects((1280, 38), (1280, 38)), (1, 2), (1,)), "p_l2_odd": (_F, _rects((65, 39), (65, 39)), (1, 2), (1,)),
    "p_l2_over": (_F, _rects((1400, 800), (1400, 800)), (1, 2), (1,)),
    "p_l2_up": (_F, _rects(T, (400, 240)), (1, 2), (1,)), "p_l2_down": (_F, _rects((400, 240), T), (1, 2), (1,)), "p_l3_up": (_F, _rects(T, T, (400, 240)), (1, 2), (1,)),
    "p_l3_64_2x": (_F, _rects(T, T, T), (1, 2), (1, 2)),
}.items(): CATALOGUES[_n] = {"small": _s, "large": _l, "ss": _ss, "ls": _ls}

def layer_png(kind, s, cw, ch):
    """PNG bytes of one layer at scale s (nearest-neighbour upscale of the 1x pixels)."""
    if kind[0] == "fill":
        w, h, fn = cw, ch, kind[1]
        row = lambda y: b"".join(bytes(fn(x // s, y // s, cw, ch)) for x in range(w * s))
        rows = {}
        out = b"".join(rows[y // s] if y // s in rows else rows.setdefault(y // s, row(y)) for y in range(h * s))  # 13.INIX-630: a row is built once per 1x row (setdefault alone built it every time)
        return png(w * s, h * s, out)
    _, lw, lh, c, ox, oy = kind
    return png(lw * s, lh * s, bytes(c) * (lw * s * lh * s))

def write_catalogue(root, name, layers):
    cat = os.path.join(root, name + ".xcassets"); b = os.path.join(cat, "Brand.brandassets")
    info = '"info":{"author":"xcode","version":1}'
    os.makedirs(b, exist_ok=True); open(os.path.join(cat, "Contents.json"), "w").write("{" + info + "}")
    open(os.path.join(b, "Contents.json"), "w").write('{"assets":[{"filename":"Icon - Large.imagestack","idiom":"tv","role":"primary-app-icon","size":"1280x768"},{"filename":"Icon - Small.imagestack","idiom":"tv","role":"primary-app-icon","size":"400x240"}],' + info + "}")
    if isinstance(layers, dict): small, large, ss, lsc = layers["small"], layers["large"], layers["ss"], layers["ls"]
    else: small, large, ss, lsc = layers, [("fill", solid(ORG)), CLEAR], (1, 2), (1,)  # the App Store stack: a filled layer and a clear one
    for stack, cw, ch, scales in (("Icon - Small", W, H, ss), ("Icon - Large", 1280, 768, lsc)):
        sd = os.path.join(b, stack + ".imagestack"); os.makedirs(sd, exist_ok=True)
        ls = small if stack == "Icon - Small" else large
        names = ["L%d" % i for i in range(len(ls))][::-1]  # front first in Contents.json
        open(os.path.join(sd, "Contents.json"), "w").write('{"layers":[' + ",".join('{"filename":"%s.imagestacklayer"}' % n for n in names) + "]," + info + "}")
        for n, kind in zip(reversed(names), ls):
            ld = os.path.join(sd, n + ".imagestacklayer"); s = os.path.join(ld, "Content.imageset"); os.makedirs(s, exist_ok=True)
            open(os.path.join(ld, "Contents.json"), "w").write("{" + info + "}")
            open(os.path.join(s, "Contents.json"), "w").write('{"images":[' + ",".join('{"filename":"l%d.png","idiom":"tv","scale":"%dx"}' % (k, k) for k in scales) + "]," + info + "}")
            for k in scales: open(os.path.join(s, "l%d.png" % k), "wb").write(layer_png(kind, k, cw, ch))

if __name__ == "__main__":
    if len(sys.argv) < 2: sys.exit(__doc__)
    for n, layers in CATALOGUES.items():
        if len(sys.argv) > 2 and n not in sys.argv[2:]: continue
        write_catalogue(sys.argv[1], n, layers); print(n)
