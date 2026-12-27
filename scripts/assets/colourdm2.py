#!/usr/bin/env python3
"""actool's second deepmap2 form for large colour bitmaps (body header bytes `2 1 10 4`, 7.INIX-440), written and read without Apple's library. Python 3 standard library only.
Read from the four v149 oracle payloads (v149-lab, v149-one, v149-two and v311-i-mixed, the same 1024 x 1024 Back layer) and from the 23 probe catalogues of the actool-oracle scope vision440
(scripts/assets/make_oracle_440.py, docs/research/inix-238-visionos-grey.md, section 7.INIX-440).

MLEC body: `dmp2`, `2 1 10 4`, then per band of rows the LZFSE stream of the band. The first band is written as u16 width, u16 band height and u32 stream length, every further band as
a u32 stream length (the last band holds the remaining rows). A band of h rows decodes to: the alpha plane (w * h bytes, the pixel alpha, so 128 for a translucent layer), h row mode bytes, the
high bytes of the residual codes (3 * w * h bytes, 0 or 1), the low bytes of the residual codes (3 * w * h, three per pixel in raster order) and zero padding to a multiple of 16.
Each premultiplied pixel (R, G, B) becomes three integers by a lifting transform with halved chroma: co = B - R, s1 = trunc(co / 2), t = R + s1, cg = G - t, s2 = trunc(cg / 2), y = t + s2.
The halving drops the low bit of co and cg, so the form is lossy and actool does it (19968 colours of the oracle image become 9180 triples). A residual is the difference to a prediction as
the code 2 * |d| + (d < 0), nine bits (-1 is 3, +1 is 2). Row modes: 2 predicts the left triple (zero at the start of the row), 3 the triple above (zero in the first row of a band), 4 the
rounded mean trunc((left + above + 1) / 2) per value (C division, so it rounds towards zero; the triple above at the start of a row; never in the first row of a band) and 1 an edge predictor chosen
the neighbour on the side of the smaller gradient, chosen from y alone and applied to all three values (7.INIX-482; not the median edge predictor of LOCO-I that 7.INIX-440 assumed): with a = left,
b = above, c = above-left, the left one when |b - c| <= |a - c|, else the one above. actool picks per row the mode with the least cost (row_cost, the float32 sum of logf(1 + |d|) in vImage's order of addition, 7.INIX-493; a smaller cost wins, so exact ties go to 0, 2, 3, 4, 1 in that order). 15949 of 15949 rows of the committed streams agree.
shortcut: only bitmaps of width 1024 (the band height 291 is measured at that width only). The choice between this form and the palette form (`4 1 10 4`, at most 256 colours) is not
understood: 'at most 256 colours means palette' holds for 21 of the 23 probe layer sets (2 are GA8), the exception is gx-slow (8 colours in blocks of 128 px), which actool stores in this form."""
import math, multiprocessing, operator, struct, sys, os
from array import array
from itertools import accumulate, chain
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I does not put the script directory on the path
import lzfse

WIDTH = 1024
BAND_BYTES = 1 << 21  # a band holds the most rows whose decoded stream rows fit 2 MiB, a row being 7 * w + 1 bytes rounded up to a multiple of 16 (7.INIX-445: exact for the 29 widths 16 to 4096 of the wid-* probes)

def band_rows(w, k=7): return BAND_BYTES // (-(-(k * w + 1) // 16) * 16)  # k bytes per pixel in a band stream: 7 for colour, 3 for the grey form (7.INIX-473)

def triple(r, g, b):
    s1 = int((b - r) / 2); t = r + s1; s2 = int((g - t) / 2); return t + s2, s1, s2

def _code(d): return 2 * abs(d) + (d < 0)

def _predict(mode, cur, up, x, zero=(0, 0, 0)):  # zero has one value for the grey form (7.INIX-473)
    left = cur[x - 1] if x else zero; above = up[x]
    if mode == 0: return zero
    if mode == 2: return left
    if mode == 3: return above
    if mode == 4: return tuple(int((left[k] + above[k] + 1) / 2) for k in range(len(zero))) if x else above  # C-style division: rounds towards zero
    ul = up[x - 1] if x else zero; a, b, c = left[0], above[0], ul[0]
    return left if abs(b - c) <= abs(a - c) else above  # the neighbour on the side of the smaller gradient, the left one on a tie (7.INIX-473: grey form; 7.INIX-482: also the colour form, y alone chooses)

def row_codes(tri, y, mode, w, zero):
    """The 9-bit residual codes (three per pixel, raster order) of row y under a row mode."""
    up = tri[y - 1] if y else zero; out = []
    for x in range(w):
        p = _predict(mode, tri[y], up, x, zero[0]); t = tri[y][x]; out += [_code(t[k] - p[k]) for k in range(len(zero[0]))]
    return out

def _f32(x): return struct.unpack("<f", struct.pack("<f", x))[0]

_LOGF = {}
def _logf(d):
    v = _LOGF.get(d)
    if v is None: v = _LOGF[d] = _f32(math.log(1.0 + d))
    return v

def row_cost(codes, mode=0, k=3):
    """The cost of a row mode (7.INIX-470 grey, 7.INIX-482 colour, 7.INIX-493 exact): the float32 sum of logf(1 + |d|) over all values of the row, |d| the residual before the sign code, added in the order of
    vImage's row functions (read from vImageDeepmap2Encode in the dyld cache and run on a Darwin runner: logf is the correctly rounded float32, and the sums equal the real ones in 400 of 400 random
    rows for modes 0, 2, 3 and 4 and 399 of 400 for mode 1): sequentially, except mode 1 of the three value form, which adds the first three values one by one and then each further triple as (a + b) + c
    before it joins the sum. A smaller cost wins (the ties are exact float32 ties), in the order 0, 2, 3, 4, 1. 15949 of 15949 rows of the 55 committed band streams choose the stored mode; the double sum
    log2(1 + |d|) of 7.INIX-470 chose 47 of them wrong, and a density rule on 3 / 1 ties (7.INIX-465) is gone."""
    L = [_logf(c >> 1) for c in codes]; s = 0.0
    if mode == 1 and k == 3:
        for v in L[:3]: s = _f32(s + v)
        for i in range(3, len(L), 3): s = _f32(s + _f32(_f32(L[i] + L[i + 1]) + L[i + 2]))
    else:
        for v in L: s = _f32(s + v)
    return s

# 13.INIX-630: lookup tables for band_stream, which works on flat rows of ints (k values per pixel) instead of per pixel tuples; the same codes, costs (same floats summed in the same order),
# modes and stream bytes as the per pixel row_codes and _predict above, which stay the reference (selftest_atlas.py and the tvcar self-test compare the streams with actool's).
_N = 1 << 11  # every difference and sum of band values lies in (-_N, _N): values are bytes, lifted chroma half differences of bytes
_CODE = [2 * d for d in range(_N)] + [2 * (_N - j) + 1 for j in range(_N)]  # _CODE[d] == _code(d), negative d by Python's negative index
_HALF = [s >> 1 for s in range(_N)] + [-((_N - j) >> 1) for j in range(_N)]  # _HALF[s] == int(s / 2): rounds towards zero
_LOGF32 = [_logf(c >> 1) for c in range(2 * _N)]  # the row_cost term of a code (float32 logf, 7.INIX-493)

def _row_cost_flat(codes, mode, k):
    """row_cost by table: the same float32 terms added in the same order. An array('f') element stores the double sum of two float32 values rounded to float32; that sum is exact in double
    here (terms below 8, sums below 2 ** 24), so each step equals the float32 addition of row_cost."""
    L = list(map(_LOGF32.__getitem__, codes)); acc = array("f", (0.0,))
    if mode == 1 and k == 3:
        for v in L[:3]: acc[0] += v
        t = array("f", (0.0,))
        for i in range(3, len(L), 3): t[0] = L[i] + L[i + 1]; t[0] += L[i + 2]; acc[0] += t[0]
    else:
        for v in L: acc[0] += v
    return acc[0]
_HI = bytes(c >> 8 for c in range(2 * _N)).ljust(2 * _N, b"\0"); _LO = bytes(c & 255 for c in range(2 * _N))

def _flat_codes(cur, pred):
    return list(map(_CODE.__getitem__, map(operator.sub, cur, pred)))

def _row_flat(r, w, grey):
    if grey: return list(r[0:2 * w:2])
    bs, gs, rs = r[0:4 * w:4], r[1:4 * w:4], r[2:4 * w:4]
    s1 = list(map(_HALF.__getitem__, map(operator.sub, bs, rs))); t = list(map(operator.add, rs, s1))
    s2 = list(map(_HALF.__getitem__, map(operator.sub, gs, t))); out = [0] * (3 * w)
    out[0::3] = map(operator.add, t, s2); out[1::3] = s1; out[2::3] = s2
    return out

def _numpy():
    """numpy, or None. The stand-ins run with python3 -I, so INIX_PYDEPS can name the folder that holds it."""
    if os.environ.get("INIX_PYDEPS") and os.environ["INIX_PYDEPS"] not in sys.path: sys.path.insert(0, os.environ["INIX_PYDEPS"])
    try: import numpy
    except ImportError: return None
    return numpy

def band_stream(rows, w, grey=False, wide=False):
    """The decoded stream of one band: rows is a list of w * 4 byte BGRA rows (premultiplied). grey (7.INIX-473): rows of w * 2 bytes, grey and alpha, the same stream with one value per pixel, no lifting
    (so 3 w h + h bytes before the padding). wide (mo-u65lcr): rows of w * 4 little-endian 16 bit words, red, green and blue in 512ths and the alpha byte, for the 2 1 10 20 form. numpy gives the same bytes many times faster when it is present."""
    np = _numpy()
    return band_stream_py(rows, w, grey, wide) if np is None else band_stream_np(np, rows, w, grey, wide)

def band_stream_np(np, rows, w, grey=False, wide=False):
    """band_stream_py for all rows of the band at once. ufunc.accumulate adds float32 values strictly one after the other, so each row cost is the exact float32 sum of row_cost."""
    h, k = len(rows), 1 if grey else 3; px = np.frombuffer(b"".join(rows), "<i2" if wide else np.uint8).reshape(h, w, 2 if grey else 4); v = px.astype(np.int32)
    half = lambda x: (x + (x < 0)) >> 1  # int(x / 2): rounds towards zero
    if grey: cur = v[:, :, :1]
    else:
        s1 = half(v[:, :, 0] - v[:, :, 2]); t = v[:, :, 2] + s1; s2 = half(v[:, :, 1] - t); cur = np.stack((t + s2, s1, s2), 2)
    up = np.zeros_like(cur); up[1:] = cur[:-1]; left = np.zeros_like(cur); left[:, 1:] = cur[:, :-1]
    mean = up.copy(); mean[:, 1:] = half(cur[:, :-1] + up[:, 1:] + 1)
    a, b, c = left[:, :, 0], up[:, :, 0], np.zeros((h, w), np.int32); c[:, 1:] = up[:, :-1, 0]
    order = (0, 2, 3, 4, 1); preds = (np.zeros_like(cur), left, up, mean, np.where((abs(b - c) <= abs(a - c))[:, :, None], left, up))
    table = np.array(_LOGF32, np.float32); cost = np.empty((5, h), np.float32); codes = []
    for i, p in enumerate(preds):
        d = (cur - p).reshape(h, w * k); d = np.where(d < 0, -2 * d + 1, 2 * d); codes.append(d); L = table[d]
        if order[i] == 1 and k == 3: L = np.concatenate((L[:, :3], (L[:, 3::3] + L[:, 4::3]) + L[:, 5::3]), 1)
        cost[i] = np.add.accumulate(L, 1, np.float32)[:, -1]
    cost[2:, 0] = np.inf  # the first row has no row above to predict from
    best = cost.argmin(0); pick = np.stack(codes)[best, np.arange(h)]  # argmin takes the first of equal costs, in the order above
    body = px[:, :, -1].astype(np.uint8).tobytes() + bytes(order[i] for i in best) + (pick >> 8).astype(np.uint8).tobytes() + (pick & 255).astype(np.uint8).tobytes()
    return body + bytes(-len(body) % 16)

def band_stream_py(rows, w, grey=False, wide=False):
    """band_stream with the standard library only: the reference for band_stream_np."""
    h, k = len(rows), 1 if grey else 3; zero = [0] * (k * w)
    if wide: rows = [struct.unpack(f"<{4 * w}h", r) for r in rows]
    flat = [_row_flat(r, w, grey) for r in rows]
    modes, hi, lo = bytearray(h), bytearray(), bytearray()
    for y in range(h):
        cur, up = flat[y], flat[y - 1] if y else zero; best = None; got = {}
        for mode in ((0, 2, 3, 4, 1) if y else (0, 2)):  # the first row has no row above to predict from; a smaller cost wins, so ties go to the first (7.INIX-493)
            if mode == 0: codes = _flat_codes(cur, zero)
            elif mode == 3: codes = _flat_codes(cur, up)
            elif mode == 2: codes = _flat_codes(cur, zero[:k] + cur[:-k])
            elif mode == 4: codes = _flat_codes(cur, up[:k] + list(map(_HALF.__getitem__, map(operator.add, cur[:-k], map((1).__add__, up[k:])))))
            else:  # the left prediction where |b - c| <= |a - c| on the first value (a left, b above, c above-left; zero outside the row), else the one above: per pixel the mode 2 or the mode 3 codes
                a, b = [0] + cur[0:-k:k], up[0::k]; c = [0] + b[:-1]
                pick = list(map(operator.le, map(abs, map(operator.sub, b, c)), map(abs, map(operator.sub, a, c))))
                c2, c3 = got[2], got[3]
                if k == 1: codes = [p if s else q for s, p, q in zip(pick, c2, c3)]
                else: codes = list(chain.from_iterable(p if s else q for s, p, q in zip(pick, zip(c2[0::3], c2[1::3], c2[2::3]), zip(c3[0::3], c3[1::3], c3[2::3]))))
            got[mode] = codes; cost = _row_cost_flat(codes, mode, k)
            if best is None or cost < best[0]: best = (cost, mode, codes)
            if not cost: break  # nothing beats a row of zero codes (costs are never negative)
        modes[y] = best[1]; hi += bytes(map(_HI.__getitem__, best[2])); lo += bytes(map(_LO.__getitem__, best[2]))
    body = b"".join(bytes(r[1::2] if grey else r[3::4]) for r in rows) + bytes(modes) + hi + lo
    return body + bytes(-len(body) % 16)

_DEC = [-(c >> 1) if c & 1 else c >> 1 for c in range(1 << 16)]  # the signed residual of a 16 bit code (high byte << 8 | low byte)

def stream_triples(s, w, h, k=3):
    """Inverse of band_stream: (alpha plane, row modes, rows of (y, s1, s2) triples). ValueError for a stream that is not understood. k=1: the grey form, rows of (grey,).
    13.INIX-630: rows are decoded whole (modes 0, 2 and 3) or value by value (1 and 4), with the predictions of _predict."""
    n = w * h
    if len(s) < (1 + 2 * k) * n + h or any(s[(1 + 2 * k) * n + h:]): raise ValueError("colour deepmap2: stream not understood")
    modes, hi, lo = s[n:n + h], s[n + h:n + h + k * n], s[n + h + k * n:n + h + 2 * k * n]; rows, zero, kw = [], [0] * (k * w), k * w
    up = zero
    for y in range(h):
        m = modes[y]
        if m not in (0, 1, 2, 3, 4): raise ValueError(f"colour deepmap2: row mode {m}")
        d = list(map(_DEC.__getitem__, map(operator.or_, map((256).__mul__, hi[y * kw:(y + 1) * kw]), lo[y * kw:(y + 1) * kw])))
        if m == 0: cur = d
        elif m == 3: cur = list(map(operator.add, up, d))
        elif m == 2:
            cur = [0] * kw
            for i in range(k): cur[i::k] = accumulate(d[i::k])
        else:
            cur = d
            for x in range(w):
                j = k * x
                if m == 4:
                    if x:
                        for i in range(k): t = cur[j - k + i] + up[j + i] + 1; cur[j + i] += t >> 1 if t >= 0 else -((-t) >> 1)
                    else:
                        for i in range(k): cur[i] += up[i]
                else:
                    if x: a_, b_, c_ = cur[j - k], up[j], up[j - k]
                    else: a_, b_, c_ = 0, up[0], 0
                    if abs(b_ - c_) <= abs(a_ - c_):
                        if x:
                            for i in range(k): cur[j + i] += cur[j - k + i]
                    else:
                        for i in range(k): cur[j + i] += up[j + i]
        rows.append(cur); up = cur
    return s[:n], bytes(modes), [list(zip(*(r[i::k] for i in range(k)))) for r in rows]

def pixel_streams(pix, h, w, stride):
    """The decoded band streams of premultiplied BGRA rows pix (row stride bytes)."""
    bh, out = band_rows(w), []
    for y in range(0, h, bh):
        s = band_stream([pix[r * stride:r * stride + 4 * w] for r in range(y, min(y + bh, h))], w)
        out.append(s)
    return out

def lzvn_or_lzfse(s): return lzfse.lzvn_encode(s) if len(s) < 4096 else lzfse.encode(s)  # a band under 4096 bytes is a bare LZVN op stream (wid-512x583: the last band of one row)

def compress_bands(ss):
    """lzvn_or_lzfse of each band, on all cores when there is more than one large band. The encoder stays the one of lzfse.py: liblzfse 1.0 cuts its blocks at other places than actool."""
    n = min(len(ss), len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else 1)  # fork is safe on Linux only
    if n < 2 or sum(map(len, ss)) < 1 << 19 or multiprocessing.current_process().daemon: return [lzvn_or_lzfse(s) for s in ss]
    with multiprocessing.get_context("fork").Pool(n) as pool: return pool.map(lzvn_or_lzfse, ss, 1)

def mlec_colour(pix, h, w, stride, opaque=None):
    """The MLEC bytes (type 11; version word 2 for opaque pixels, else 0) of pixel_streams, or None. opaque: None works it out from the pixels."""
    ss = pixel_streams(pix, h, w, stride)
    parts = []
    for i, z in enumerate(compress_bands(ss)): parts.append((struct.pack("<HHI", w, min(h, band_rows(w)), len(z)) if i == 0 else struct.pack("<I", len(z))) + z)
    body = b"dmp2" + bytes((2, 1, 10, 4)) + b"".join(parts)
    if opaque is None: opaque = all(pix[y * stride + 3:y * stride + 4 * w:4].count(255) == w for y in range(h))
    return b"MLEC" + struct.pack("<III", 2 * opaque, 11, 16 + len(body)) + struct.pack("<IIII", 1, 4, len(body), 0) + body

def band_streams(body):
    """The decoded band streams of a `dmp2` body with header 2 1 10 4 (MLEC bytes from offset 32): [(rows, stream)]."""
    if body[:4] != b"dmp2" or body[4:8] != bytes((2, 1, 10, 4)): raise ValueError("colour deepmap2 payload expected")
    w, bh, ln = struct.unpack("<HHI", body[8:16]); q, out = 16, []
    while True:
        z = body[q:q + ln]; out.append(lzfse.decode(z) if z[:3] == b"bvx" else lzfse.lzvn_decode(z, -1)); q += ln
        if q >= len(body): return w, bh, out
        ln, = struct.unpack("<I", body[q:q + 4]); q += 4

def streams(csi):
    """The decoded band streams of a rendition (layout 12 or 1004 CSI bytes) in the 2 1 10 4 form, else None."""
    tl, = struct.unpack("<I", csi[168:172]); d = csi[184 + tl:]
    if d[:4] != b"MLEC" or d[8:12] != struct.pack("<I", 11) or d[36:40] != bytes((2, 1, 10, 4)): return None
    return band_streams(d[32:16 + struct.unpack("<I", d[12:16])[0]])[2]
