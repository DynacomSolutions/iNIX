#!/usr/bin/env python3
"""Model of actool's macOS icon scaling (4.INIX-669), used by icnsmac.py for one 2x stage.

Found black-box from oracle outputs only (docs/research/inix-669-macos-icon-scaling.md).
actool's scaled icns entries equal Core Image CILanczosScaleTransform (working space
extendedLinearSRGB, working format RGBAh, clampedToExtent source, RGBA8 sRGB premultiplied
render). scale_bounded() reproduces one 2x stage and bounds the error of each value from
fetches near a half-precision tie; certain() says which 8-bit pixels that error cannot
change, and the stand-in refuses any image with an uncertain pixel. 10.INIX-672 chains the
stages. 10.INIX-696 gives the y offset per chain length (y_offset) and narrows the legacy
flip window (NEAR_B).

    python3 ciscale_669.py in.png out-size   # prints the RGBA8 rows (unpremultiplied) as hex
"""
import math, os, sys, zlib
try: import numpy as np
except ImportError:  # python3 -I drops PYTHONPATH; CI puts the pinned wheel in INIX_PYDEPS (scripts/ci/numpy-requirements.txt)
    if os.environ.get("INIX_PYDEPS") and os.environ["INIX_PYDEPS"] not in sys.path: sys.path.append(os.environ["INIX_PYDEPS"])
    import numpy as np

# Six bilinear pairs per output (Lanczos-3, taps 2i-5 .. 2i+6 about centre 2i+1), pair weights
# fitted to Core Image's matrices (they sum to 1.0000006) and pair fractions quantised to /256.
S = [0.018745298918155854, -0.10063599795951744, 0.5818910010407916,
     0.5818910007546404, -0.10063599837886868, 0.018745298941661145]
# The f32 weights Core Image applies (single-impulse probes), symmetric pairs equal.
W32 = [float(np.float32(v)) for v in (0.0187452994287014, -0.10063599795103073, 0.5818910002708435)]
FQ = [206 / 256, 170 / 256, 196 / 256, 60 / 256, 86 / 256, 50 / 256]


def _grid(a):
    # 10.INIX-893: floor(log2 a) is the exponent that frexp reads (a = m * 2^ex, 0.5 <= m < 1), exactly and without a logarithm; 2^(e - 10) is ldexp.
    # 13.INIX-905: the same two steps on the IEEE bits (exponent field - 1023 is floor(log2) for every normal value, and a subnormal one clamps to -14 as before),
    # which is faster. Inputs are finite: every call passes the absolute value of a finite number.
    a = np.asarray(a, np.float64); shape = a.shape
    b = np.where(a > 0, a, 1.0).reshape(-1).view(np.int64)
    e = np.maximum(((b >> 52) & 0x7ff) - 1023, -14)
    return ((e + (1023 - 10)) << 52).view(np.float64).reshape(shape)


def h_rz(x):
    """Round to half precision toward zero (intermediate images)."""
    x = np.asarray(x, np.float64); a = np.abs(x); u = _grid(a)
    return np.sign(x) * np.floor(a / u) * u


def h_ra(x):
    """Round to half precision, ties away from zero (each bilinear fetch)."""
    x = np.asarray(x, np.float64); a = np.abs(x); u = _grid(a)
    return np.sign(x) * np.floor(a / u + 0.5) * u


# 10.INIX-696: Core Image's f32 sRGB curve for the 8-bit levels, as f32 steps from the correctly rounded f32 value. Read from its identity renders in the
# float working format (c683 dec-f_grey, dec-f_greya, dec-f_pal; c696 dec-f_greyt, dec-s_greyt; Xcode 26 and 27 alike): one value per level in every
# pixel, and colour = f32(curve * f32(alpha)) exactly in every grey-alpha and palette pixel. The model used the correctly rounded value before, and the
# half store of grey 137 (one step high in Core Image) times an alpha came out one half step low (c696 c_greya, 1024 -> 128 px, one actool pixel off).
CURVE8_STEPS = [0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0, -1, 3, -2, 0, 1, -1, 0, 2, 2, -5, -3, -1, 1, -2, 2, 0, -1, -4, 0, -2, -3, 1, -2, -2, 1, 4, 0, 1, 5, 4, 0, -1, 2, 1, 0, 2, 2, 2, 1, 2, 4, -2, 2, 2, -2, -1, 0, 0, -2, -2, -4, 0, 2, 0, 1, 2, -3, -2, -4, -3, 2, 2, 2, 1, 2, -1, 0, -1, 0, 1, 0, 0, 0, 1, -1, 1, 1, 1, 2, 0, 1, -1, 0, 0, -1, -2, -2, -2, 1, 0, 1, 3, -1, 3, 1, 1, 0, 1, 0, -1, 1, 0, 0, 0, -1, -3, -3, 2, 1, 0, -1, -1, 0, -1, -2, -1, -1, 1, 4, 2, 3, 2, 2, 2, 3, 2, 1, 0, 1, 1, 1, 0, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, -1, -1, 2, 2, 3, 1, 1, 1, 1, 0, 1, 2, 2, 1, 1, 1, 1, 1, -1, 1, 0, 0, 0, -1, -1, -2, -1, 0, -2, -2, -1, -1, -1, 0, 1, 1, 1, 1, 1, 0, 0, 1, 0, 0, -1, 0, 0, 0, 0, 0, 0, -1, 0, -1, -1, -1, 0, -1, -1, -1, -1, -2, -1, -1, -1, 0, 1, 1, 0, 0, -1, 0, 0, 0, 0, -1, -1, -1, -1, -1, -1, -1, -2, -1, -2, -2, -2, -1, -1, -2, -1, -2, -2, -2, -3, -3, -3, -1, 0]
# The curves Core Image's identity renders do not show exactly: the 8-bit RGB source as actool decodes it (the identity render takes the 12-bit table
# there, actool the exact curve, 10.INIX-672) and the 16-bit curve (65536 levels; up to 11 f32 steps from the correctly rounded value, c696 dec-*16).
# A value of theirs within CURVE_EPS (relative, at least 32 f32 steps) of a half boundary may be stored one half step either side.
CURVE_EPS = 2.0 ** -18


def _curve8():
    k = np.arange(256) / 255
    ref = np.where(k <= 0.04045, k / 12.92, ((k + 0.055) / 1.055) ** 2.4).astype(np.float32)
    return (ref.view(np.int32).astype(np.int64) + np.array(CURVE8_STEPS)).astype(np.int32).view(np.float32).astype(np.float64)


_C16 = []


def curve16():
    """10.INIX-718: Core Image's f32 sRGB curve for the 65536 16-bit levels, read from its identity renders of 512 and 1024 px 16-bit grey sources
    (make_oracle_718.py, every level present, one value each; the two renders agree): f32 steps from the correctly rounded value,
    -14 to +5 on macOS 26.7.3 / Xcode 26.6 arm64 (curve16_718.bin, zlib-compressed int8; earlier Xcode 26.0/27.0 agreed in the linear region <= 2650 and at 65535 and differed by -13 to +8 f32 steps above 2650)."""
    if not _C16:
        k = np.arange(65536) / 65535; ref = np.where(k <= 0.04045, k / 12.92, ((k + 0.055) / 1.055) ** 2.4).astype(np.float32)
        st = np.frombuffer(zlib.decompress(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "curve16_718.bin"), "rb").read()), np.int8)
        _C16.append((ref.view(np.int32).astype(np.int64) + st).astype(np.int32).view(np.float32).astype(np.float64))
    return _C16[0]


def decode(rgba8, rgb=False, bound=False, ci_curve=False):
    """8-bit sRGB PNG pixels to the premultiplied linear half source Core Image samples. An RGBA PNG (colour type 6) goes through a
    12-bit table; an RGB one (colour type 2, no tRNS) converts exactly (10.INIX-672, c672 v_only1024_rgb, Xcode 26 and 27). 10.INIX-683 (c683 f_*, c_*):
    grey, grey-alpha and palette without tRNS convert exactly too (rgb=True); a palette with tRNS takes the table, as RGBA.
    ci_curve: the exact curve is Core Image's measured one (CURVE8_STEPS: grey, grey-alpha, palette); else the correctly rounded one, known within CURVE_EPS.
    bound: also return each value's error bound (decode_bound)."""
    k = np.arange(256) / 255
    lin = np.where(k <= 0.04045, k / 12.92, ((k + 0.055) / 1.055) ** 2.4)
    lut = (_curve8() if ci_curve and rgb else (lin if rgb else np.round(lin * 4095) / 4095)).astype(np.float32).astype(np.float64)
    a = (rgba8[..., 3:4] / 255).astype(np.float32).astype(np.float64)
    c = (lut[rgba8[..., :3]] * a).astype(np.float32).astype(np.float64)
    x = np.concatenate([c, a], -1); out = h_rz(x)
    if not bound: return out
    eps = CURVE_EPS if rgb and not ci_curve else 0.0
    return out, decode_bound(x, np.concatenate([(rgba8[..., :3] == 0) | (rgba8[..., :3] == 255), np.ones_like(rgba8[..., 3:4], bool)], -1), eps)


def decode_exact(k, alpha, bound=False, eps=0.0):
    """10.INIX-683: the decode of the 16-bit RGBA source (k, alpha: samples over 65535) and, with the sRGB curve left out, of the 8-bit RGBA source with only
    gAMA 1.0 (samples over 255): f32 linear colour times f32 alpha, as decode with rgb=True (c683 f_deep, f_gama; Xcode 26 and 27).
    bound: also return each value's error bound (decode_bound with eps: CURVE_EPS for the 16-bit curve, 0 for linear samples, which the identity
    renders show exact, c683 dec-f_gama, c696 dec-*_g)."""
    k = np.asarray(k, np.float64); alpha = np.asarray(alpha, np.float64)
    a = alpha[..., None].astype(np.float32).astype(np.float64)
    c = (k.astype(np.float32).astype(np.float64) * a).astype(np.float32).astype(np.float64)
    x = np.concatenate([c, a], -1); out = h_rz(x)
    if not bound: return out
    return out, decode_bound(x, np.concatenate([(k == 0) | (k == 1), np.ones_like(a, bool)], -1), eps)


def decode_bound(x, exact, eps):
    """The error bound of h_rz(x) for decoded f32 values x known within eps (relative; exact: values known exactly, alpha among them, which every
    identity render matches): one half step where x lies that close to a half boundary."""
    a = np.abs(x); u = _grid(a); r = a / u; fr = r - np.floor(r); m = eps * a / u
    return np.where(~exact & (a > 0) & ((fr > 1 - m) | (fr < m)), u, 0.0)


def srgb_linear(k):
    k = np.asarray(k, np.float64); return np.where(k <= 0.04045, k / 12.92, ((k + 0.055) / 1.055) ** 2.4)


AMBIG = 0.4921875  # 10.INIX-696: 0.5 - 2^-7, the c683 sweep's smallest flip fraction (0.49222); was 0.485 (INIX-669). a vertical-pass fetch this far or more into a half step, below the tie, may round up in Core Image (4.INIX-669 2D noise probes: every flip at 0.492 or more)
NEAR_B = 18  # 10.INIX-696 (c683 sweep, 1.4 M fetches, 4810 flips): every flip lay at most 255/256 * 2^(E - 18) below the tie, E the exponent of the larger of its two inputs
OPPOSITE = True  # count only fetches between a negative and a positive input: all 119 flips in the 2D noise probes were (4.INIX-669)
# 10.INIX-718: a fetch between a negative and a positive input keeps the larger product exact and drops the smaller product's bits below
# 2^(E_I + E_W - 17) (toward zero), E_I and E_W the exponents of the larger product's input and weight, then rounds to half, ties away. Fitted on the c683 sweep
# (1.28 M mixed fetches, 4810 flips) and c672 pairs (250 k, 781 flips): every fetch off that sum's tie rounds as the sum does. One exactly on the tie with dropped
# bits rounds away from zero too: round 9 recovered every fetch from the float renders (sweep 2 x 712 704, pairs 2 x 147 456; Xcode 27, Xcode 26 byte-equal) and
# this model, ties away included, gives each of them (the vertical pass: 2592 of 2592 such fetches up; the horizontal one: 2218 up, 374 that the half store hides).
# The subnormal midpoints still need bounds on both neighbours. False keeps the 10.INIX-696 window.
TRUNC = True
TIE = 2.5e-5  # an 8-bit write this close to a rounding tie may go either way (Core Image's f32 sRGB encode; seen up to 4e-6 in 4.INIX-669, 1.29e-5 in actool c672 v_no128; actool agreed at 3.29e-5 in c569 m_no16)


# 10.INIX-672: the fractions are the exact Lanczos-3 pair fractions F_q, rounded to /256 from an f32 sample coordinate. Below
# 1024 that is FQ; from 1024 up the f32 coordinate puts F_1 and F_4 (169.514/256, 86.486/256) on a /256 tie, which rounds away
# (1-D probes of 512 to 2048 rows, both axes, Xcode 26 and 27). The coordinate reaches 1024 earlier by OFFSET pixels per axis.
_L3 = lambda d: 1.0 if d == 0 else 3 * math.sin(math.pi * d) * math.sin(math.pi * d / 3) / (math.pi * d) ** 2
F = [_L3((2 * q - 4.5) / 2) / (_L3((2 * q - 5.5) / 2) + _L3((2 * q - 4.5) / 2)) for q in range(6)]
OFFSET = {"x": 1.0, "y": 15.0}  # actool (c672 v_only1024, Xcode 26 and 27): x up to 2, y in (14, 16]; the 1-D CI probes (cols) gave y in (4, 6], x in (0, 2]
# 10.INIX-696: the y offset grows with the stages still to run: 5 * 2^k - 4 for a stage followed by k - 1 more (6, 16, 36, 76, ...). Fitted on Core Image's
# 2D float renders of 1024-pixel half noise (c683 d2-n6831, d2-n6832: 2 stages (14, 16], 3 stages (34, 36], 4 stages (75, 76]) and checked on actool (c683 o_edge*, c_*).
# x stays in (0, 2] at 2 and 3 stages. Below 1024 the offset changes no fraction.
def y_offset(k): return 5.0 * 2 ** k - 4


YCHAIN = True  # 10.INIX-696: per-stage y offset (y_offset); False keeps the single OFFSET["y"] of 10.INIX-672


def _f32(v): return np.asarray(v, np.float64).astype(np.float32).astype(np.float64)


def fractions(t, axis_name, reverse, s=None):
    """Per-output fetch fractions [q][o] of a pass writing t outputs. reverse: memory order runs against Core Image's (the y axis).
    s: the coordinate offset (default OFFSET[axis_name])."""
    s = OFFSET[axis_name] if s is None else s; o = np.arange(t, dtype=np.float64); out = []
    for q in range(6):
        qc, oc = (5 - q, t - 1 - o) if reverse else (q, o)
        X = _f32(2 * oc + s + _f32(2 * qc - 4.5 + F[qc])) - s
        b = np.floor(X - 0.5); fr = np.floor((X - 0.5 - b) * 256 + 0.5) / 256
        out.append(1 - fr if reverse else fr)
    return out


def _frac(q, n, ndim, fr):
    f = np.full(n, FQ[q])
    if fr is not None:
        tab, off = fr; f[off:off + len(tab[q])] = tab[q]
    return f.reshape((-1,) + (1,) * (ndim - 1))


def _ex(x): return np.floor(np.log2(np.where(x != 0, np.abs(x), 2.0 ** -40)))


def trunc_fetch(a, b, f):
    """10.INIX-718: (the sum Core Image rounds for the bilinear fetch a (1 - f) + b f, True where that sum lies on a half tie with bits dropped)."""
    pa, pb = a * (1 - f), b * f; big = np.abs(pa) >= np.abs(pb)
    PB, PS = np.where(big, pa, pb), np.where(big, pb, pa)
    g = 2.0 ** (_ex(np.where(big, a, b)) + _ex(np.where(big, 1 - f, f)) - 17)
    mix = a * b < 0
    c = np.where(mix, PB + np.sign(PS) * np.trunc(np.abs(PS) / g) * g, pa + pb)
    m = np.abs(c); u = _grid(m)
    return c, mix & (c != pa + pb) & (m / u % 1 == 0.5)


def _fetch_sum(a, b, f):
    return trunc_fetch(a, b, f)[0] if TRUNC else a * (1 - f) + b * f


def _fetch_bounds(c, rounded, a_lo, b_lo, a_hi, b_hi, f):
    # The mixed-sign truncation is monotone in each operand. A growing dominant
    # magnitude can coarsen the grid and only reduces the opposing term.
    varying = (a_lo != a_hi) | (b_lo != b_hi)
    if varying.any():
        lo = _fetch_sum(a_lo, b_lo, f)
        hi = _fetch_sum(a_hi, b_hi, f)
        fl, fh = h_ra(lo), h_ra(hi)
    else:
        lo = hi = c
        fl = fh = rounded
    if not TRUNC:
        mag = np.maximum(np.abs(lo), np.abs(hi))
        largest = np.maximum(np.maximum(np.abs(a_lo), np.abs(b_lo)), np.maximum(np.abs(a_hi), np.abs(b_hi)))
        eb = np.floor(np.log2(np.maximum(largest, 2.0 ** -24)))
        mixed = ((a_lo < 0) & (b_hi > 0)) | ((b_lo < 0) & (a_hi > 0))
        window = np.where(varying | mixed | (not OPPOSITE),
                          np.minimum((0.5 - AMBIG) * _grid(mag), 2.0 ** (eb - NEAR_B)), 0)
        return h_ra(lo - window), h_ra(hi + window)

    # At a subnormal midpoint, the other neighbour is towards zero.
    # The sum identifies the tie even when the away result is normal.
    step = 2.0 ** -24
    lo_tie = (lo > 0) & (lo < 2.0 ** -14) & (fl - lo == step / 2)
    hi_tie = (hi < 0) & (hi > -2.0 ** -14) & (hi - fh == step / 2)
    return fl - np.where(lo_tie, step, 0), fh + np.where(hi_tie, step, 0)


def _f32_outward(lo, hi, varying):
    """Round to f32 and widen uncertain endpoints by one f32 step."""
    lo32, hi32 = lo.astype(np.float32), hi.astype(np.float32)
    np.nextafter(lo32, np.float32(-np.inf), out=lo32, where=varying)
    np.nextafter(hi32, np.float32(np.inf), out=hi32, where=varying)
    return lo32.astype(np.float64), hi32.astype(np.float64)


BAND = 128  # the lines that _halve works on at a time


def _halve(x, axis, bounds=None, fr=None):
    """_halve_lines() in bands of lines, which do not depend on each other: a 1024 pixel icon needs a quarter of the memory."""
    band = lambda a, i: a[i:i + BAND] if axis else a[:, i:i + BAND]
    shape = list(x.shape); shape[axis] = shape[axis] // 2 - 6
    out = [np.empty(shape) for _ in range(1 if bounds is None else 3)]
    for i in range(0, x.shape[1 - axis], BAND):
        got = _halve_lines(band(x, i), axis, bounds and tuple(band(b, i) for b in bounds), fr)
        for a, part in zip(out, (got,) if bounds is None else (got[0], *got[1])): band(a, i)[...] = part
    return out[0] if bounds is None else (out[0], tuple(out[1:]))


def _halve_lines(x, axis, bounds=None, fr=None):
    """Halve along one padded axis, with optional lower and upper input bounds.

    Core Image sums symmetric fetches in f32. It then multiplies the centre
    pair and applies two fused multiply-adds from the centre outwards.
    fr holds the fraction table and the padded index of its first output.
    """
    x = np.moveaxis(x, axis, 0)
    if bounds is not None:
        x_lo, x_hi = (np.moveaxis(endpoint, axis, 0) for endpoint in bounds)
    n = x.shape[0] // 2 - 6

    def fetch(q):
        f = _frac(q, n, x.ndim, fr)
        a = slice(1 + 2 * q, 1 + 2 * (q + n), 2)
        b = slice(2 + 2 * q, 2 + 2 * (q + n), 2)
        c = _fetch_sum(x[a], x[b], f)
        rounded = h_ra(c)
        limits = None if bounds is None else _fetch_bounds(c, rounded, x_lo[a], x_lo[b], x_hi[a], x_hi[b], f)
        return rounded, limits

    o = lo = hi = 0.0
    for q in (2, 1, 0):
        left, left_bounds = fetch(q)
        right, right_bounds = fetch(5 - q)
        pair = _f32(left + right)
        weight = W32[q]
        # Keep the f32 product exact in float64 until the fused addition.
        o = _f32(o + weight * pair)
        if bounds is not None:
            left_lo, left_hi = left_bounds
            right_lo, right_hi = right_bounds
            pair_lo, pair_hi = _f32_outward(left_lo + right_lo, left_hi + right_hi,
                                            (left_lo != left_hi) | (right_lo != right_hi))
            if weight < 0:
                pair_lo, pair_hi = pair_hi, pair_lo
            lo, hi = _f32_outward(lo + weight * pair_lo, hi + weight * pair_hi,
                                  (lo != hi) | (pair_lo != pair_hi))
    o = np.moveaxis(o, 0, axis)
    if bounds is None:
        return o
    return o, (np.moveaxis(lo, 0, axis), np.moveaxis(hi, 0, axis))


def _pad(n, t):
    k = int(round(math.log2(n // t))); pad = 6 * 2 ** k + 8
    while True:  # every stage offset must stay even
        o, ok = pad, True
        for _ in range(k):
            ok = ok and o % 2 == 0; o = o // 2 - 3
        if ok and o >= 0: return k, pad
        pad += 1


def scale(x, t):
    """Halve a square premultiplied image n -> t (t = n / 2^k); source extended by edge replication."""
    return scale_bounded(x, t)[0]


def _rz_bounded(o, bounds):
    """Round the value and both endpoints towards zero in half precision."""
    return h_rz(o), tuple(h_rz(endpoint) for endpoint in bounds)


def scale_bounded(x, t=None, d0=None):
    """Return a scaled image and its lower and upper bounds against Core Image.

    Each stage halves both axes. The source error d0 from decode_bound is optional.
    """
    n = x.shape[0]; t = t or n // 2; k, pad = _pad(n, t)
    x = np.pad(x, ((pad, pad), (pad, pad), (0, 0)), mode="edge")
    off = pad; size = n
    bounds = (x, x)
    if d0 is not None and np.any(d0):
        d = np.pad(np.asarray(d0, np.float64), ((pad, pad), (pad, pad), (0, 0)), mode="edge")
        bounds = (x - d, x + d)
    for s in range(k):
        off = off // 2 - 3; size //= 2
        i, bounds = _halve(x, 1, bounds, (fractions(size, "x", False), off))
        i, bounds = _rz_bounded(i, bounds)
        x, bounds = _halve(i, 0, bounds, (fractions(size, "y", True, y_offset(k - s) if YCHAIN else None), off))
        if s < k - 1:
            x, bounds = _rz_bounded(x, bounds)
    crop = np.s_[off:off + t, off:off + t]
    return x[crop], tuple(endpoint[crop] for endpoint in bounds)


SRGB_BREAKPOINT = 0.0031308


def _encoded(c, a):
    u = np.clip(np.where(a[..., None] > 0, np.clip(c, 0, None) / np.where(a > 0, a, 1)[..., None], 0), 0, 1)
    e = np.where(u <= SRGB_BREAKPOINT, 12.92 * u, 1.055 * u ** (1 / 2.4) - 0.055)
    return e * np.maximum(a, 0)[..., None] * 255


def _byte(v):
    return np.clip(np.floor(v + 0.5), 0, 255).astype(np.int64)


def _unpremultiply(p, a):
    return np.where(a > 0, np.minimum(255, (p * 510 + a) // np.maximum(2 * a, 1)), 0)


def certain(lo, hi):
    """Check whether each channel's interval gives a single final byte."""
    a_lo, a_hi = lo[..., 3], hi[..., 3]
    c_lo, c_hi = lo[..., :3], hi[..., :3]
    alo = _byte(np.clip(a_lo, 0, 1) * 255 - TIE)
    ahi = _byte(np.clip(a_hi, 0, 1) * 255 + TIE)
    lo, hi = _encoded(c_lo, a_lo), _encoded(c_hi, a_hi)

    # Each branch is non-decreasing in colour and alpha. At c = a * SRGB_BREAKPOINT
    # the curve drops, so include the right limit and the exact value there.
    alpha_floor = np.maximum(a_lo, 0)[..., None]
    knee_alpha_lo = np.maximum(alpha_floor, c_lo / SRGB_BREAKPOINT)
    knee_alpha_hi = np.minimum(a_hi[..., None], c_hi / SRGB_BREAKPOINT)
    crosses = (knee_alpha_lo <= knee_alpha_hi) & (knee_alpha_hi > 0)
    crosses &= c_hi > alpha_floor * SRGB_BREAKPOINT
    left = 12.92 * SRGB_BREAKPOINT
    right = 1.055 * SRGB_BREAKPOINT ** (1 / 2.4) - 0.055
    lo = np.where(crosses, np.minimum(lo, right * knee_alpha_lo * 255), lo)
    hi = np.where(crosses, np.maximum(hi, left * knee_alpha_hi * 255), hi)

    # With a fixed alpha byte, zero alpha and saturation can give the same
    # final colour on both sides of a premultiplied write tie.
    alpha = alo[..., None]
    lo, hi = _byte(lo - TIE), _byte(hi + TIE)
    return (alo == ahi) & (_unpremultiply(lo, alpha) == _unpremultiply(hi, alpha)).all(-1)


def write(o):
    """Float result to actool's 8-bit pixels: premultiplied sRGB write, then integer unpremultiply."""
    a = o[..., 3]
    a8 = _byte(np.clip(a, 0, 1) * 255)[..., None]
    p = _byte(_encoded(o[..., :3], a))
    return np.concatenate([_unpremultiply(p, a8), a8], -1).astype(np.uint8)


def enlarge(x, t):
    """A square premultiplied linear image drawn at a larger size t: Lanczos-3 with repeated edges. NOT compared with Core Image; icnsmac.py names every icon that comes from here."""
    n = x.shape[0]; c = (np.arange(t) + 0.5) * n / t - 0.5; q = np.floor(c)[:, None] + np.arange(-2, 4); k = np.sinc(c[:, None] - q) * np.sinc((c[:, None] - q) / 3); k /= k.sum(1, keepdims=True); q = np.clip(q, 0, n - 1).astype(int)
    for _ in range(2): x = np.einsum("tk,tkyc->ytc", k, x[q])
    a = np.clip(x[..., 3:], 0, 1); return np.concatenate([np.clip(x[..., :3], 0, a), a], -1)


def source_slot(present, pt, sc):
    """The slot actool scales from for a missing (or wrong-size) slot, or None. present: set of (pt, sc). The next larger point size at the same scale; without one, a 2x slot takes what the 1x slot of its size has or
    takes, if there is any 1x icon. After that the largest smaller size at the same scale; a 1x slot without any 1x icon takes the 2x icon of its size or the next larger one (mo-u65lcr: 17 sets in selftest_scaler_718.py)."""
    at = lambda s: sorted(p for p, q in present if q == s)
    for p in at(sc):
        if p > pt: return p, sc
    if sc == 2 and at(1): return (pt, 1) if (pt, 1) in present else source_slot(present, pt, 1)
    small = [p for p in at(sc) if p < pt]
    if small: return small[-1], sc
    return (next((p for p in at(2) if p >= pt), at(2)[-1]), 2) if sc == 1 and at(2) else None


if __name__ == "__main__":
    sys.path.insert(0, __import__("os").path.dirname(__file__))
    import icnsmac
    w, h, rows = icnsmac.decode_mac_png(open(sys.argv[1], "rb").read())
    out = write(scale(decode(np.frombuffer(b"".join(rows), np.uint8).reshape(h, w, 4)), int(sys.argv[2])))
    for r in out: print(r.tobytes().hex())
