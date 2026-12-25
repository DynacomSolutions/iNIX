#!/usr/bin/env python3
"""4.INIX-542: a CPU renderer for the passes RenderBox runs behind IconRendering (numpy; the Mac is only the oracle).

What is modelled, from the display list that IconRendering hands RenderBox (docs/research/artifacts/inix-542/ictool-tree-xcode26.txt, `RB_PRINT_TREE=1 ictool`):
  * the continuous-corner rounded rectangle (Apple's three-Bezier corner, extent 1.528665 r) and its signed inner distance;
  * the lit rim of the layerless picture: a stroke of width 44 centred on the edge, clipped to the inner 22 px (a linear coverage ramp 1 - d/22 inside; the outside band is
    fully covered up to 22 px), drawn as `plus_lighter` white at alpha 0.08 and two conic gradient strokes of colour 1.09961 (extended) over it, all blended in the gamma encoded values;
  * 8 bit quantisation of the result.
Measured against the cars of Xcode 26.0 (the 256 level table of 4.INIX-527, 102 697 rim pixels; examples/asset-oracle/icon527/colours.txt) and ictool's own PNG: scripts/assets/eval_render_542.py.

What is not modelled: the dither noise (a 32 px periodic additive texture in RenderBox's final pass, measured ±1 to ±4 levels depending on the channel), which is why the result is exact for
about 88 percent of the rim pixels and within one level for 99.9 percent; Xcode 27's generation of the passes (the parameters are in GENERATIONS once measured)."""
import numpy as np

# the continuous corner: unit-radius Bezier control points of Apple's continuous rounded rectangle (UIBezierPath / CALayer cornerCurve .continuous), top left corner, x right, y down
_SEG = (((1.528665, 0), (1.088493, 0), (0.868407, 0), (0.631494, 0.074911)),
        ((0.631494, 0.074911), (0.37282, 0.16906), (0.16906, 0.37282), (0.074911, 0.631494)),
        ((0.074911, 0.631494), (0, 0.868407), (0, 1.088493), (0, 1.528665)))

G1 = [1, .970703, .884277, .743652, .554688, .324463, .0617981] + [0] * 19 + [.0617981, .324463, .554688, .743652, .884277, .970703, 1]  # the 33 stops of the conic gradients (ictool tree)
G2 = [1, .93457, .740234, .424561] + [0] * 25 + [.424561, .740234, .93457, 1]

GENERATIONS = {  # per Xcode generation: corner radius of the rim shape, band width, plus_lighter alpha, conic colour, (alpha, stops, start angle) of the conic strokes
    26: dict(radius=230.4, band=22.0, add=0.0800171, white=1.09961, strokes=((0.600098, G1, -2.35619), (0.399902, G2, 0.785398))),
}

def _gen27():
    """Xcode 27: the generation 26 list ictool 27 prints (rbcpu_27.json, from docs/research/artifacts/inix-542/ictool27-tree-gen26-fillonly.txt): three `draw-layer`s of a conic stroke whose alpha goes through a
    gradient-effect curve (alpha stops of the conic, then the 65 stop curve), blended normally in the encoded values. The car of Xcode 27 follows this list with the rim radius 230.4 (4.INIX-558)."""
    import json, os
    return dict(radius=230.4, band=22.0, layers=json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "rbcpu_27.json"))))

GENERATIONS[27] = _gen27()

_CACHE = {}

def corner_polyline(r, n=96):
    t = np.linspace(0, 1, n)[:, None]; pts = []
    for p0, p1, p2, p3 in _SEG:
        p0, p1, p2, p3 = (np.array(p, float) for p in (p0, p1, p2, p3))
        pts.append((1 - t) ** 3 * p0 + 3 * (1 - t) ** 2 * t * p1 + 3 * (1 - t) * t ** 2 * p2 + t ** 3 * p3)
    return np.vstack(pts) * r

def inner_distance(r, n=1024):
    """Signed distance of the pixel centres of an n x n canvas to the edge of the continuous rounded rectangle filling it: positive inside."""
    key = ("D", r, n)
    if key in _CACHE: return _CACHE[key]
    c = corner_polyline(r); ext = c[:, 0].max()
    ys, xs = np.mgrid[0:n, 0:n] + .5
    fx = np.minimum(xs, n - xs); fy = np.minimum(ys, n - ys)
    D = np.minimum(fx, fy)
    m = (fx < ext) & (fy < ext); px = fx[m]; py = fy[m]; best = np.full(px.shape, 1e9)
    a, b = c[:-1], c[1:]; ab = b - a; l2 = (ab ** 2).sum(1) + 1e-12
    for i in range(0, len(a), 24):  # distance to the polyline segments
        aa, bb, d, ll = a[i:i + 24], b[i:i + 24], ab[i:i + 24], l2[i:i + 24]
        t = np.clip(((px[:, None] - aa[:, 0]) * d[:, 0] + (py[:, None] - aa[:, 1]) * d[:, 1]) / ll, 0, 1)
        best = np.minimum(best, np.hypot(px[:, None] - (aa[:, 0] + t * d[:, 0]), py[:, None] - (aa[:, 1] + t * d[:, 1])).min(1))
    o = np.argsort(c[:, 1]); xe = np.interp(py, c[o, 1], c[o, 0])  # the edge x at this row decides inside or outside
    D[m] = np.where(px >= xe, best, -best)
    D = D.astype(np.float32); _CACHE[key] = D
    return D

def conic(stops, angle, n=1024):
    """The conic gradient of RenderBox: the stops are spaced evenly over a turn, clockwise (y down) from `angle`, about the canvas centre."""
    key = ("C", angle, n, tuple(stops))
    if key not in _CACHE:
        ys, xs = np.mgrid[0:n, 0:n] + .5
        t = ((np.arctan2(ys - n / 2, xs - n / 2) - angle) / (2 * np.pi)) % 1.0
        _CACHE[key] = np.interp(t * (len(stops) - 1), np.arange(len(stops)), stops).astype(np.float32)
    return _CACHE[key]

def coverage(g, n=1024):
    key = ("V", g["radius"], n)
    if key not in _CACHE:
        D = inner_distance(g["radius"], n)
        _CACHE[key] = (np.clip(1 - D / g["band"], 0, 1) * np.clip(D + g["band"] + .5, 0, 1)).astype(np.float32)  # the outer edge of the stroke is anti aliased
    return _CACHE[key]

_P3 = np.array([[0.8224621, 0.177538, 0], [0.0331941, 0.9668058, 0], [0.0170827, 0.0723974, 0.9105199]])  # linear sRGB -> linear display P3
_P3I = np.linalg.inv(_P3)

def _dec(e):
    s = np.sign(e); e = np.abs(e); return s * np.where(e <= .04045, e / 12.92, ((e + .055) / 1.055) ** 2.4)

def _enc(l):
    s = np.sign(l); l = np.abs(l); return s * np.where(l <= .0031308, 12.92 * l, 1.055 * l ** (1 / 2.4) - .055)

def p3_round_trip(c):
    """Outside the rim the fill is not the input: it goes through an 8 bit display-P3 buffer (sRGB -> P3, quantised to 8 bits, back): 90.8 percent of 1500 measured interior channels
    equal this (81.2 percent equal the input), the rest is the dither. c: (..., 3) in 0..255 -> float (..., 3) in 0..255."""
    q = np.floor(_enc(_dec(np.asarray(c, float) / 255.) @ _P3.T) * 255 + .5) / 255.
    return np.clip(_enc(_dec(q) @ _P3I.T), 0, 1) * 255

def _layers27(g, cov, ang_of, v):
    """The three layers of the Xcode 27 list over v (encoded, 0..1); cov and the angle map are arrays or scalars."""
    for L in g["layers"]:
        conic_a = ang_of(L["angle"], L["conic"])
        a = np.interp(conic_a * cov, np.linspace(0, 1, len(L["curve"])), L["curve"]) * L["alpha"]
        v = v * (1 - a[..., None] if np.ndim(a) else 1 - a) + (L["colour"] * a[..., None] if np.ndim(a) else L["colour"] * a)
    return v

def rim_light(background, gen=26, n=1024, trip=True):
    """background: float array (n, n, 3) or (n, 1, 3) of the fill in 0..255 -> uint8 (n, n, 3): the lit layerless light picture."""
    g = GENERATIONS[gen]; cov = coverage(g, n)
    if "layers" in g:
        bg = np.broadcast_to(np.asarray(background, np.float32), (n, n, 3)) / 255.
        v = _layers27(g, cov, lambda ang, st: conic(st, ang, n), bg.copy())
        return np.floor(np.clip(v, 0, 1) * 255 + .5).astype(np.uint8)
    bg = np.broadcast_to(np.asarray(background, np.float64), (n, n, 3)) / 255.
    v = bg + g["add"] * cov[..., None]
    for alpha, stops, ang in g["strokes"]:
        a = (alpha * conic(stops, ang, n) * cov)[..., None]; v = v * (1 - a) + g["white"] * a
    out = np.floor(np.clip(v, 0, 1) * 255 + .5)
    return np.where(cov[..., None] > 0, out, np.floor(p3_round_trip(bg * 255) + .5) if trip else np.floor(bg * 255 + .5)).astype(np.uint8)

def rim_pixel(c, y, x, gen=26, n=1024):
    """The model for one pixel (y, x) and an fill colour c = (r, g, b) in 0..255; used by the colour pipeline test."""
    g = GENERATIONS[gen]; cov = float(coverage(g, n)[y, x])
    if "layers" in g:
        ys, xs = y + .5 - n / 2, x + .5 - n / 2; th = np.arctan2(ys, xs)
        def ang_of(ang, st): return float(np.interp(((th - ang) / (2 * np.pi)) % 1.0 * (len(st) - 1), np.arange(len(st)), st))
        return np.floor(np.clip(_layers27(g, cov, ang_of, np.asarray(c, float) / 255.), 0, 1) * 255 + .5).astype(int)
    v = np.asarray(c, float) / 255. + g["add"] * cov
    for alpha, stops, ang in g["strokes"]:
        a = alpha * float(conic(stops, ang, n)[y, x]) * cov; v = v * (1 - a) + g["white"] * a
    return np.floor(np.clip(v, 0, 1) * 255 + .5).astype(int) if cov > 0 else np.floor(p3_round_trip(c) + .5).astype(int)


# ---- 4.INIX-563: the layers of the light picture (translucency ramp, shadow), a proxy from ictool's lists fitted to the cars of Xcode 26 and 27 ----
LAYERS = True  # switch for the layer model (eval_render_542.py compares with and without)
_LAYER_PARAMS = {26: dict(shadow=(16, 20, 10.0)), 27: dict(shadow=(16, 20, 10.0))}  # (offset in px, sigma in px, depth in levels at opacity 0.5) of the shadow

def _layer_tables():
    if "LT" not in _CACHE:
        import json, os
        d = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "rbcpu_layers.json")))
        _CACHE["LT"] = (np.array(d["f_half"]), np.array(d["f_one"]))
    return _CACHE["LT"]

def _translucency(t):
    """f(r), r = row within the layer (0..511 of 512): how much of the background shows through a glass layer, measured on white squares at translucency 0.5 and 1.0 (probes sq-base, sq-transl1) and 0 (sq-transloff: none);
    in between linear in t. The same table fits both generations and the coloured disc."""
    f5, f1 = _layer_tables()
    if t <= 0: return np.zeros(512)
    return f5 * (t / .5) if t <= .5 else f5 + (f1 - f5) * ((t - .5) / .5)

def _gblur(a, sg):
    r = int(3 * sg); k = np.exp(-0.5 * (np.arange(-r, r + 1) / sg) ** 2); k /= k.sum()
    out = np.apply_along_axis(lambda v: np.convolve(v, k, "same"), 0, a)
    return np.apply_along_axis(lambda v: np.convolve(v, k, "same"), 1, out)

BAND = True
_BAND_PEAK = (75.0, 16.0)  # lit band 8 to 20 px inside the edge of a rectangular glass layer: peak levels on the top and left sides, on the bottom and right (light from the top left)

def _edge_band(l):
    """The lit band of a rectangular glass layer (square probes, white and grey layers): from 8 px inside the edge a highlight falling linearly to 0 at 20 px, added equally to the channels, strong (75 levels) on the top and
    left edges and weak (16) on the bottom and right. Only layers whose alpha is a full opaque rectangle get it; other shapes would need the signed distance of the alpha (not done)."""
    A = l["A"]; mx = A.max()
    if mx < 0.3: return 0.0
    ys, xs = np.nonzero(A > 0.5 * mx)
    if len(ys) == 0: return 0.0
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    if (A[y0:y1, x0:x1] < 0.99 * mx).any(): return 0.0
    Y, X = np.mgrid[y0:y1, x0:x1]; dl, dt, dr, db = X - x0, Y - y0, x1 - 1 - X, y1 - 1 - Y; d = np.minimum.reduce([dl, dt, dr, db])
    peak = np.where(np.minimum(dl, dt) <= np.minimum(dr, db), _BAND_PEAK[0], _BAND_PEAK[1]); g = np.clip((20 - d) / 12., 0, 1) * (d >= 8)
    out = np.zeros(A.shape + (3,)); out[y0:y1, x0:x1] = (peak * g)[..., None]
    return out

def _edge_ring(P, l):
    """Xcode 27: the pixels 6 and 7 inside the edge of a rectangular glass layer show the layer's own colour with no translucency (probes sq-base, sq-opacity5; the wider band of Xcode 26 is not there)."""
    A = l["A"]; mx = A.max()
    if mx < 0.3 or mx > 0.99: return P  # only layers with an opacity below 1 (probe sq-opacity5); on opaque layers the ring made the coloured square worse
    ys, xs = np.nonzero(A > 0.5 * mx)
    if len(ys) == 0: return P
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    if (A[y0:y1, x0:x1] < 0.99 * mx).any(): return P
    Y, X = np.mgrid[y0:y1, x0:x1]; d = np.minimum.reduce([X - x0, Y - y0, x1 - 1 - X, y1 - 1 - Y]); m = (d >= 6) & (d < 8)
    P = P.copy(); sub = P[y0:y1, x0:x1]; c = l["C"][y0:y1, x0:x1]; a = (l["A"][y0:y1, x0:x1] / mx)[..., None] * 0.5; sub[m] = (sub * (1 - a) + c * a)[m]; return P

def compose_layers(light, groups, gen=26):
    """light: uint8 (1024, 1024, 3), the layerless light picture; groups: bottom to top, each dict(t=translucency value or 0, shadow=opacity or None, layers=[dict(A=alpha (1024, 1024) 0..1, C=colour (1024, 1024, 3) 0..255,
    glass=bool, y0=top row, h=height in rows)]), the layers bottom to top. Returns uint8 (1024, 1024, 3). Blending in the encoded sRGB values (the P3 encoded blend is worse: coloured disc rms 5 against 2.4 levels).
    A glass layer shows the background through it by the translucency table; the group's shadow is the layer alpha weighted by the luminance of its colour, moved by (16, 16) px, blurred (sigma 20) and subtracted (8 levels at 0.5).
    Not modelled: the lit edge of a layer (an 8 px band at its edge, the glass highlight) and the specular pass."""
    P = light.astype(np.float64); P0 = P.copy(); off, sg, amp = _LAYER_PARAMS[gen]["shadow"]
    for g in groups:
        if g["shadow"] is not None and g["layers"]:
            U = np.maximum.reduce([l["A"] * (l["C"] @ np.array([0.2126, 0.7152, 0.0722]) / 255.) for l in g["layers"]])
            if U.sum() >= 20000:  # small layers (the 32 px glyph, 530 px) throw a shadow the model overstates: left out (probes base, glass-off)
                P -= amp * (g["shadow"] / 0.5) * _gblur(np.roll(np.roll(U, off, 0), off, 1), sg)[..., None]
        for l in g["layers"]:
            f = _translucency(g["t"] if l["glass"] else 0.0); r = np.clip(((np.arange(1024) - l["y0"]) * 512 // max(l["h"], 1)), 0, 511).astype(int)
            w = (l["A"] * (1 - f[r])[:, None])[..., None]; P = P * (1 - w) + l["C"] * w
            if l["glass"] and BAND and g.get("specular", True): P = P + _edge_band(l)  # 7.INIX-563: the band is the specular pass (car of sq-base minus car of sq-speculoff is the band, section 7 of the note); `specular: false` has none
            if l["glass"] and BAND and gen == 27: P = _edge_ring(P, l)
    ch = (np.abs(P - P0) > 1e-9).any(2)
    return np.where(ch[..., None], np.floor(np.clip(P, 0, 255) + .5), light).astype(np.uint8)
