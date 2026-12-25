#!/usr/bin/env python3
"""Probe catalogues for the visionOS texture renditions (7.INIX-237): python3 scripts/assets/make_oracle_237.py DIR
Writes DIR/<name>.xcassets, each an AppIcon image stack of three 1024 px layers (Front, Middle, Back) whose alpha channels are the shapes below. The workflow
actool-oracle.yml (scope texture237) compiles them with actool on the Mac; scripts/assets/texture237.py reverses the signed distance and normal renditions from the cars.
Python 3.9 standard library only (the Mac runner's python3). Pure shapes: hard (alpha 0 or 255) and anti-aliased edges, thin features, the image border, noise."""
import math, os, struct, sys, zlib
N = 1024

class Rng:
    """xorshift32; the random module gives other numbers in other Python versions (the Mac runner has 3.9)."""
    def __init__(self, seed): self.s = seed & 0xFFFFFFFF or 1
    def next(self):
        s = self.s; s ^= (s << 13) & 0xFFFFFFFF; s ^= s >> 17; s ^= (s << 5) & 0xFFFFFFFF; self.s = s; return s
    def randrange(self, a, b=None):
        if b is None: a, b = 0, a
        return a + self.next() % (b - a)

def png(w, h, rgba):
    raw = b"".join(b"\0" + rgba[y * w * 4:(y + 1) * w * 4] for y in range(h))
    ch = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) + ch(b"IDAT", zlib.compress(raw, 6)) + ch(b"IEND", b"")

def blank(): return [bytearray(N) for _ in range(N)]
def fill(a, v): return [bytearray([v]) * N for _ in range(N)]
def rect(a, x0, y0, x1, y1, v=255):
    for y in range(max(y0, 0), min(y1, N)): a[y][max(x0, 0):min(x1, N)] = bytes([v]) * (min(x1, N) - max(x0, 0))
    return a
def put(a, x, y, v):
    if 0 <= x < N and 0 <= y < N: a[y][x] = v
def disc(a, cx, cy, r, hard=False, ring=None):
    """Union with a disc (anti-aliased by distance unless hard); ring: inner radius."""
    for y in range(max(int(cy - r - 2), 0), min(int(cy + r + 3), N)):
        for x in range(max(int(cx - r - 2), 0), min(int(cx + r + 3), N)):
            d = math.hypot(x - cx, y - cy); c = r - d if ring is None else min(r - d, d - ring)
            v = (255 if c >= 0 else 0) if hard else round(255 * max(0.0, min(1.0, c + 0.5)))
            if v > a[y][x]: a[y][x] = v
    return a
def band(a, x0, y0, x1, y1, w):
    """Anti-aliased line segment of half width w (distance coverage)."""
    dx, dy = x1 - x0, y1 - y0; L2 = dx * dx + dy * dy
    for y in range(max(int(min(y0, y1) - w - 2), 0), min(int(max(y0, y1) + w + 3), N)):
        for x in range(max(int(min(x0, x1) - w - 2), 0), min(int(max(x0, x1) + w + 3), N)):
            t = max(0.0, min(1.0, ((x - x0) * dx + (y - y0) * dy) / L2)); d = math.hypot(x - x0 - t * dx, y - y0 - t * dy)
            v = round(255 * max(0.0, min(1.0, w - d + 0.5)))
            if v > a[y][x]: a[y][x] = v
    return a
def halfplane(a, aa):
    """A slanted edge y > 0.4 x + 300 (anti-aliased by the distance to the line, or hard)."""
    for y in range(N):
        for x in range(N):
            c = (y - 0.4 * x - 300) / math.hypot(0.4, 1); a[y][x] = round(255 * max(0.0, min(1.0, c + 0.5))) if aa else (255 if c >= 0 else 0)
    return a

def p_square(): a = blank(); rect(a, 300, 200, 500, 600); rect(a, 700, 700, 701, 702); return a
def p_dots():
    a = blank(); put(a, 600, 400, 255); rect(a, 300, 700, 303, 703); rect(a, 800, 200, 802, 202); put(a, 100, 100, 128); put(a, 101, 101, 255); put(a, 900, 900, 255); put(a, 901, 900, 255); return a
def p_stripes():
    a = blank()
    for x0, w in ((100, 8), (200, 9), (300, 2), (400, 1), (500, 16), (600, 17)): rect(a, x0, 0, x0 + w, N)
    rect(a, 0, 700, N, 709); rect(a, 0, 800, N, 801); return a
def p_stripes_aa():
    a = blank()
    for x0, w, e0, e1 in ((100, 8, 100, 200), (300, 9, 40, 250), (500, 1, 128, 128), (600, 2, 1, 254)):
        rect(a, x0, 0, x0 + w, N); rect(a, x0 - 1, 0, x0, N, e0); rect(a, x0 + w, 0, x0 + w + 1, N, e1)
    rect(a, 0, 700, N, 709); rect(a, 0, 699, N, 700, 77); rect(a, 0, 709, N, 710, 177); return a
def p_halfplane(): a = blank(); rect(a, 400, 0, N, N); return a
def p_halfplane_aa(): a = blank(); rect(a, 400, 0, N, N); rect(a, 399, 0, 400, N, 100); return a
def p_slant_hard(): return halfplane(blank(), False)
def p_slant_aa(): return halfplane(blank(), True)
def p_diamond():
    a = blank()
    for y in range(N):
        for x in range(N):
            if abs(x - 512) + abs(y - 512) <= 300: a[y][x] = 255
    return a
def p_discs(): a = blank(); disc(a, 300, 700, 180); disc(a, 20, 200, 120); disc(a, 800, 300, 90, hard=True); disc(a, 700, 800, 100, ring=60); return a
def p_discs_hard(): a = blank(); disc(a, 300, 700, 180, True); disc(a, 20, 200, 120, True); disc(a, 1010, 1010, 60, True); disc(a, 600, 400, 150, True, ring=100); return a
def p_lines(): a = blank(); band(a, 100, 100, 900, 400, 3); band(a, 200, 900, 800, 850, 0.3); band(a, 0, 1000, 1023, 1023, 6); band(a, 500, 0, 500, 1023, 12); return a
def p_sparse():
    r = Rng(237); a = blank()
    for _ in range(3000): put(a, r.randrange(N), r.randrange(N), 255)
    return a
def p_noise():
    r = Rng(238); a = blank()
    for _ in range(40000): put(a, r.randrange(N), r.randrange(N), r.randrange(1, 256))
    return a
def p_empty(): return blank()
def p_half(): return fill(blank(), 128)
def p_checker():
    a = blank()
    for y in range(N):
        for x in range(N):
            if (x // 16 + y // 16) & 1: a[y][x] = 255
    return a
def p_hole(): a = fill(blank(), 255); rect(a, 500, 500, 505, 505, 0); rect(a, 0, 0, 1, 1, 0); put(a, 1023, 1023, 0); rect(a, 900, 0, 910, 3, 0); return a
def p_blobs():
    r = Rng(239); a = blank()
    for _ in range(14): disc(a, r.randrange(0, N), r.randrange(0, N), r.randrange(20, 160))
    return a
def p_diag():
    a = blank(); put(a, 500, 500, 255); put(a, 501, 501, 255); put(a, 600, 500, 255); put(a, 601, 500, 255); put(a, 603, 502, 255)
    rect(a, 200, 200, 210, 210); rect(a, 210, 210, 220, 220); return a

def _dots(f, alphas=(255,), count=18, step=55, start=40):
    a = blank()
    for k in range(count):
        x, y = f(k, start + step * k); put(a, x, y, alphas[k % len(alphas)])
    return a
def p_bl(): return _dots(lambda k, t: (k % 5, t))
def p_br(): return _dots(lambda k, t: (N - 1 - k % 5, t))
def p_bt(): return _dots(lambda k, t: (t, k % 5))
def p_bb(): return _dots(lambda k, t: (t, N - 1 - k % 5))
def p_bl_aa(): return _dots(lambda k, t: (k % 5, t), (128, 60, 200, 17))
def p_br_aa(): return _dots(lambda k, t: (N - 1 - k % 5, t), (128, 60, 200, 17))
def p_bt_aa(): return _dots(lambda k, t: (t, k % 5), (128, 60, 200, 17))
def p_bb_aa(): return _dots(lambda k, t: (t, N - 1 - k % 5), (128, 60, 200, 17))
def p_corners():
    a = blank()
    for x, y in ((0, 0), (1023, 0), (1022, 0), (0, 1023), (0, 1022), (1023, 1023), (1022, 1023), (1023, 1022)): put(a, x, y, 255)
    rect(a, 500, 0, 504, 2); rect(a, 500, 1022, 504, 1024); return a
def p_cols(): a = blank(); rect(a, 0, 0, 1, N); rect(a, N - 1, 0, N, N); return a
def p_rows(): a = blank(); rect(a, 0, 0, N, 1); rect(a, 0, N - 1, N, N); return a
def p_dot(): a = blank(); put(a, 512, 512, 255); return a
def p_cross(): a = blank(); rect(a, 400, 0, 401, N); rect(a, 0, 300, N, 301); return a
def p_diaglines():
    a = blank()
    for i in range(N): put(a, i, i, 255)
    for i in range(N): put(a, 1023 - i, i // 2 + 600 if i // 2 + 600 < N else 0, 255)
    return a
def p_square_disc(): a = blank(); rect(a, 412, 412, 612, 612); disc(a, 200, 800, 5, hard=True); return a
def p_slopes():
    a = blank()
    for y in range(N):
        for x in range(N):
            if y > 0.5 * x + 400: a[y][x] = 255
    return a
def p_slopes2():
    a = blank()
    for y in range(N):
        for x in range(N):
            if y > 0.3 * x + 100 and y < 0.3 * x + 500 and x > 100: a[y][x] = 255
    return a

def _ramp(sign, side, horizontal=False):
    """A straight opaque half plane whose edge pixels carry a sawtooth alpha: the distance field next to it has the uniform gradient (1, k/255) in bands of 100 edge pixels (k = 1 to 10).
    sign +1: alpha rises along the edge, -1: it falls. side 0: opaque to the right of column 300 (below row 300 when horizontal), 1: opaque to the left of column 700 (above row 700)."""
    a = blank()
    x0 = 300 if side == 0 else 700
    for t in range(N):
        k = 1 + min(t // 100, 9); ph = (t % 100) if True else 0
        v = (1 + k * ph) % 254 + 1 if sign > 0 else 254 - (k * ph) % 254
        for x in range(N):
            opaque = x > x0 if side == 0 else x < x0
            val = 255 if opaque else (v if x == x0 else 0)
            if horizontal: a[x][t] = val
            else: a[t][x] = val
    return a
def p_ramp_up(): return _ramp(1, 0)
def p_ramp_down(): return _ramp(-1, 0)
def p_ramp_up_r(): return _ramp(1, 1)
def p_ramp_down_r(): return _ramp(-1, 1)
def p_ramp_h_up(): return _ramp(1, 0, True)
def p_ramp_h_down(): return _ramp(-1, 1, True)
def p_opaque(): return fill(blank(), 255)
def p_grad():
    a = blank()
    for y in range(N):
        for x in range(N): a[y][x] = (x * 255) // (N - 1)
    return a

# catalogue name -> (Front, Middle, Back) pattern functions; the Back layer of the stack must fill it (opaque), "alltrans" probes whether actool insists on that
CATALOGUES = {
    "t1": (p_square, p_dots, p_opaque), "t2": (p_stripes, p_stripes_aa, p_opaque), "t3": (p_halfplane, p_halfplane_aa, p_opaque),
    "t4": (p_slant_hard, p_slant_aa, p_opaque), "t5": (p_diamond, p_discs, p_opaque), "t6": (p_discs_hard, p_lines, p_opaque),
    "t7": (p_sparse, p_noise, p_opaque), "t8": (p_empty, p_half, p_opaque), "t9": (p_checker, p_hole, p_opaque),
    "t10": (p_blobs, p_diag, p_opaque),
    "t12": (p_bl, p_br, p_opaque), "t13": (p_bt, p_bb, p_opaque), "t14": (p_corners, p_cols, p_opaque), "t15": (p_rows, p_bl_aa, p_opaque),
    "t16": (p_br_aa, p_bt_aa, p_opaque), "t17": (p_bb_aa, p_grad, p_opaque), "t18": (p_dot, p_cross, p_opaque), "t19": (p_diaglines, p_square_disc, p_opaque),
    "t20": (p_slopes, p_slopes2, p_opaque),
    "t21": (p_ramp_up, p_ramp_down, p_opaque), "t22": (p_ramp_up_r, p_ramp_down_r, p_opaque), "t23": (p_ramp_h_up, p_ramp_h_down, p_opaque),
}

def write_catalogue(root, name, pats, shade=(235, 90, 40)):
    cat = os.path.join(root, name + ".xcassets"); stack = os.path.join(cat, "AppIcon.solidimagestack")
    info = '{"info":{"author":"xcode","version":1}'
    os.makedirs(stack, exist_ok=True); open(os.path.join(cat, "Contents.json"), "w").write(info + "}")
    open(os.path.join(stack, "Contents.json"), "w").write(info + ',"layers":[{"filename":"Front.solidimagestacklayer"},{"filename":"Middle.solidimagestacklayer"},{"filename":"Back.solidimagestacklayer"}]}')
    for layer, p in zip(("Front", "Middle", "Back"), pats):
        d = os.path.join(stack, layer + ".solidimagestacklayer"); s = os.path.join(d, "Content.imageset"); os.makedirs(s, exist_ok=True)
        open(os.path.join(d, "Contents.json"), "w").write(info + "}")
        open(os.path.join(s, "Contents.json"), "w").write(info + ',"images":[{"filename":"layer.png","idiom":"vision","scale":"2x"}]}')
        a = p(); rgba = bytearray(N * N * 4)
        for y in range(N):
            for x in range(N): rgba[(y * N + x) * 4:(y * N + x) * 4 + 4] = bytes(shade) + bytes((a[y][x],))
        open(os.path.join(s, "layer.png"), "wb").write(png(N, N, bytes(rgba)))

def alpha(name, layer): return CATALOGUES[name][("Front", "Middle", "Back").index(layer)]()

if __name__ == "__main__":
    if len(sys.argv) < 2: sys.exit(__doc__)
    for n, pats in CATALOGUES.items():
        if len(sys.argv) > 2 and n not in sys.argv[2:]: continue
        write_catalogue(sys.argv[1], n, pats); print(n)
