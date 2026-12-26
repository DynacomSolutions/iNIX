#!/usr/bin/env python3
"""The texture sets (`Name.textureset`) of an Assets.car, all platforms (7.INIX-460, 7.INIX-467): textureset() adds one to a car of unicar.py. Python 3 with numpy (the pixel conversion and the mip filter).

  texturecar.py CATALOGUE.xcassets... --compile DIR [--platform P] [--minimum-deployment-target V]
  texturecar.py --self-test

Reversed from actool 24127 (Xcode 26.0 (17A324), CoreUI 969/970) with the probe catalogues of make_oracle_460.py (docs/research/inix-460-texture-sets.md):

* A texture set holds one `.mipmapset` per idiom entry; the mipmap set lists the PNG levels (`base`, `mipmap-level-N`). The car holds one Texture Rendition per set, idiom and graphics class:
  a layout 1007 metadata rendition (part 0, `RTXT` data) and one layout 1008 rendition per mip level (part 181, dimension2 = level). iOS, tvOS and visionOS have three classes
  (none = RGBA8, APPLE1 = RGBA8, APPLE2 = ASTC 4x4), macOS and watchOS only the first.
* Levels: the chain halves every size (floor, at least 1) down to 1 x 1. A given level of the right size replaces the generated one; every generated level is filtered from the last given level
  (the base when none), not from the previous level. The rendition name of a generated level is the file name of the last level entry at or below it.
* Rows are stored bottom up (origin `top-left`, the default) or as in the file (`bottom-left`).
* Pixels: interpretation `color` (default) is premultiplied in linear light and stored sRGB encoded, all four channels (alpha too) through the sRGB curve, format RGBA8 Unorm sRGB; 8 bit
  samples and alpha are first quantised to 12 bit (`DEC12`, 7.INIX-467), 16 bit samples are not; on iOS an 8 bit RGBA PNG with alpha first goes through an 8 bit premultiply and unpremultiply; a
  `pixel-format` key in the texture entry gives linear premultiplied RGBA8 Unorm; interpretation `data` stores the straight bytes (RGBA8 Unorm). Mip levels are filtered with Lanczos 5 in
  linear light (colour) or on the byte values (data), the sample phase quantised, see `Resampler`.
* LZFSE: levels of 1024 pixels or more, in chunks of rows for large RGBA8 levels; smaller levels are stored raw.
Differences from actool, see the research documents (7.INIX-467, 7.INIX-477, 7.INIX-479): the mip filter is an emulation of vImage's (Resampler, from its disassembly), and every RGBA8 level is equal to actool's (mo-u65lcr: 10 512 levels
of 134 cars, both Xcode modes); the ASTC payload comes from `astc.py` (another encoder, same container and headers), so its bytes are never actool's."""
import json, math, os, re, struct, sys, zlib
from fractions import Fraction
if os.environ.get("INIX_PYDEPS"): sys.path.insert(0, os.environ["INIX_PYDEPS"])  # pip --target dir (CI installs numpy there); python3 -I drops PYTHONPATH
try: import numpy as np
except ImportError: np = None  # textureset() refuses then
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I does not put the script directory on the path
import astc, lzfse, unicar as U, watchcar as W
from watchcar import CarError

ELEMENT, PART_DATA = 41, 181
TARGETS = {"ios": "17.0", "mac": "14.0", "tv": "17.0", "watch": "10.0", "vision": "1.0", "catalyst": "17.0"}  # the deployment targets of the captures
FMT_RGBA8_LINEAR, FMT_RGBA8_SRGB, FMT_ASTC_SRGB, FMT_ASTC_LINEAR = 70, 71, 186, 204
LEVEL = re.compile("base|mipmap-level-[1-9][0-9]*")
ENTRY_KEYS = {"idiom", "filename", "pixel-format", "appearances", "unassigned"}  # keys of a texture entry that are understood (`appearances` is accepted and has no effect, measured); others are refused
SET_KEYS = {"interpretation", "origin", "pixel-format", "localizable"}  # a pixel-format in the set properties is accepted and ignored (measured; the key of the texture entry counts), and so is localizable (zy-tdev-*)

# ---- sRGB ----
def srgb_to_linear(v): c = v / 255.0; return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
DEC = [srgb_to_linear(v) for v in range(256)]

# ---- PNG ----
def png_decode(data, path="png"):
    """Non-interlaced 8 and 16 bit grey, grey+alpha, RGB, RGBA and palette PNGs -> (width, height, RGBA bytes, gamma_linear, grey source: a grey colour type or red = green = blue everywhere, 8 bit RGBA source). gAMA 1.0 (100000) marks linear pixel values (measured); other gamma values, iCCP, cHRM,
    tRNS, interlacing and bit depths below 8 are refused. 16 bit samples are rounded to 8 bit."""
    if data[:8] != b"\x89PNG\r\n\x1a\n": raise CarError(path, "not a PNG file")
    p, idat, hdr, plte, linear = 8, b"", None, None, False
    while p + 8 <= len(data):
        n, t = struct.unpack(">I4s", data[p:p + 8]); body = data[p + 8:p + 8 + n]
        if t == b"IHDR": hdr = struct.unpack(">IIBBBBB", body)
        elif t == b"IDAT": idat += body
        elif t == b"PLTE": plte = body
        elif t == b"gAMA":
            if struct.unpack(">I", body)[0] != 100000: raise CarError(path, "unsupported PNG gAMA value (only 1.0 was measured)")
            linear = True
        elif t in (b"iCCP", b"cHRM", b"tRNS"): raise CarError(path, f"unsupported PNG chunk {t.decode()}")
        p += 12 + n
    if not hdr or not idat: raise CarError(path, "PNG has no IHDR or IDAT")
    w, h, depth, ctype, _, _, inter = hdr
    ch = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(ctype)
    if depth not in (8, 16) or ch is None or inter or (ctype == 3 and depth != 8): raise CarError(path, f"unsupported PNG (bit depth {depth}, colour type {ctype}, interlace {inter})")
    if w <= 0 or h <= 0 or w * h > W.MAX_PIXELS: raise CarError(path, f"PNG dimensions {w}x{h} exceed pixel limit")
    if ctype == 3 and not plte: raise CarError(path, "palette PNG without PLTE")
    bps = depth // 8; stride = w * ch * bps; need = h * (stride + 1)
    raw = W.zlib_decompress(idat, need, path)
    if len(raw) != need: raise CarError(path, "PNG data has the wrong length")
    out, prev, bpp = bytearray(), bytearray(stride), ch * bps
    for y in range(h):
        f = raw[y * (stride + 1)]; row = bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for i in range(stride):
            a = row[i - bpp] if i >= bpp else 0; b = prev[i]; c = prev[i - bpp] if i >= bpp else 0
            if f == 1: row[i] = (row[i] + a) & 255
            elif f == 2: row[i] = (row[i] + b) & 255
            elif f == 3: row[i] = (row[i] + (a + b) // 2) & 255
            elif f == 4:
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c); row[i] = (row[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
            elif f != 0: raise CarError(path, f"PNG filter {f}")
        out += row; prev = row
    wide = None
    if depth == 16:
        s = [(((out[i] << 8) | out[i + 1]) * 255 + 32767) // 65535 for i in range(0, len(out), 2)]
        wide = [(out[i] << 8) | out[i + 1] for i in range(0, len(out), 2)]
    else: s = out
    rgba = bytearray(w * h * 4)
    for i in range(w * h):
        px = s[i * ch:(i + 1) * ch]
        if ctype == 3: px = list(plte[px[0] * 3:px[0] * 3 + 3])
        rgba[i * 4:i * 4 + 4] = bytes((px[0], px[0], px[0], 255)) if ctype == 0 else bytes((px[0], px[0], px[0], px[1])) if ctype == 4 else bytes((px[0], px[1], px[2], 255)) if len(px) == 3 else bytes(px)
    if wide is not None and ctype in (2, 6):  # 16 bit colour keeps its samples: the colour conversion starts from them (measured on RGBA, assumed for RGB)
        wide = np.array(wide, np.uint16).reshape(h, w, ch)
        if ch == 3: wide = np.concatenate([wide, np.full((h, w, 1), 65535, np.uint16)], axis=2)
    else: wide = None
    return w, h, bytes(rgba), linear, ctype in (0, 4) or W.is_gray(bytes(rgba)), ctype == 6 and depth == 8, wide

# ---- ARM reciprocal ----
def recip_nr(x, steps=2):
    """1 / x as the NEON code of Accelerate computes it (array or scalar, normal positive float32): FRECPE (the 8 bit estimate of the ARM pseudocode FPRecipEstimate), then `steps` Newton steps
    r = r * (2 - x * r) with the fused FRECPS. 7.INIX-477: reproduces the data interpretation's unpremultiply for all 32 639 distinct (p, alpha) pairs of an iOS car."""
    f = np.float32; x = np.array(x, f); u = x.view(np.uint32).astype(np.int64)
    est = (((1 << 19) // (2 * ((1 << 8) | ((u & 0x7fffff) >> 15)) + 1)) + 1) // 2; re = 253 - ((u >> 23) & 0xff)
    r = np.where(re > 0, (u & 0x80000000) | (re << 23) | ((est & 0xff) << 15), (u & 0x80000000) | 0x7f800000).astype(np.uint32).view(f)
    for _ in range(steps): r = (r * (np.float64(2.0) - x.astype(np.float64) * r.astype(np.float64)).astype(f)).astype(f)
    return r

# ---- the resampler ----
def _f32(x): return struct.unpack("<f", struct.pack("<f", x))[0]
def _sinc(x): return 1.0 if x == 0 else math.sin(math.pi * x) / (math.pi * x)
def _lanczos(x, a=5):
    x = abs(x); return 0.0 if x >= a else _sinc(x) * _sinc(x / a)

def _sinf(x):
    """libsystem_m's sinf on macOS 26 (arm64e, 7.INIX-479), float32 array -> float32 array: a double precision polynomial that is not correctly rounded in about 1.3 % of the arguments. |x| < pi/4: odd
    polynomial of degree 7 in x; else n = rint(x * 2/pi), r = x - n * pi/2 (one fused step), sine or cosine polynomial by the parity of n, negated for bit 1 of n. The fused operations are
    done in plain double (they change a result only when it lies within 1e-16 of a float32 rounding boundary)."""
    H = float.fromhex; S0, S1, S2 = H("-0x1.9943e0fc4818fp-13"), H("0x1.11073afd145ebp-7"), H("-0x1.555545268a02ap-3")
    C0, C1, C2, C3 = H("0x1.99169fc938f4ap-16"), H("-0x1.6c07f16945df4p-10"), H("0x1.55553c7899699p-5"), H("-0x1.ffffffcb82e97p-2")
    x = np.asarray(x, np.float32); d = x.astype(np.float64); bits = np.abs(x).view(np.uint32); out = np.zeros(x.shape, np.float64)
    tiny = bits < 0x39800000; small = ~tiny & (bits < 0x3f490fdb); big = bits >= 0x3f490fdb
    def sinp(r): r2 = r * r; r3 = r * r2; return (r2 * r3) * (r2 * S0 + S1) + (r3 * S2 + r)
    def cosp(r): r2 = r * r; r4 = r2 * r2; return r2 * (r4 * (r2 * C0 + C1) + (r2 * C2 + C3)) + 1.0
    out[tiny] = ((x[tiny] * np.float32(2.0 ** 26) + x[tiny]).astype(np.float32) * np.float32(2.0 ** -26)).astype(np.float64)
    out[small] = sinp(d[small])
    if big.any():
        db = d[big]; n = np.rint(db * H("0x1.45f306dc9c883p-1")); ni = n.astype(np.int64)
        r = (db.astype(np.longdouble) - n.astype(np.longdouble) * np.longdouble(H("0x1.921fb54442d18p+0"))).astype(np.float64)  # long double: the product n * pi/2 is exact
        res = np.where(ni & 1 == 1, cosp(r), sinp(r)); out[big] = np.where((ni >> 1) & 1 == 1, -res, res)
    return out.astype(np.float32)

class Resampler:
    """vImageScale_ARGBFFFF with kvImageHighQualityResampling (Lanczos 5), float32 planes, emulated from the disassembly of macOS 26's vImage in the dyld shared cache (7.INIX-479).
    Filter (vImageNewResamplingFilterForFunctionUsingBuffer): scale = float32(dst / src), inv = 1 / double(scale), K = int(2 * 5 * inv + .5) taps, N = 2^bits phases with
    bits = clamp(133 - exponent field of float32(inv), 0, 6); row r holds the weights of t_j = scale * ((1 - K/2 - r/N) + j) through the Lanczos function (`kernel`).
    Pass: the position of output i is a 32.32 fixed point number S0 + i * trunc(inv * 2^32); tap j reads source index (S >> 32) + j (clamped to the image, one tap each) with the row
    ((S & 0xffffffff) >> (32 - bits)). S0 is truncated from a double: horizontal (1 - K/2) + (inv / 2 - 1/2), plus half a phase step (2^31 >> bits); vertical (fma(dst - 1/2, 1 - inv, off * inv) - K/2) + 1 with
    off = float32((dst / src) * (src - dst)). Horizontal: acc = fma(w, s, acc) over the taps in order, from 0, taps outside the image reading the edge pixel one by one. Vertical: the float32 sums of the weights of the taps above the image and of those below it are formed first, then acc = first_row * sum_above, acc = fma(last_row, sum_below, acc) and the taps inside the image follow in order. Order of the passes: horizontal first when src_h * dst_w < src_w * dst_h,
    else vertical first; an axis of equal size is skipped. shortcut: windows lying wholly outside the image (vImage sums their weights first) do not occur when shrinking."""
    cache = {}
    @staticmethod
    def kernel(t):
        """vImage's Lanczos 5 table builder: float32 t array -> weights (sinf(px) * sinf(px / 5) / (t * (px * pi) / 5), px = t * pi; 1 for |t| < 2^-24, 0 for |t| >= 5), each scaled by
        float32(1 / their sequential float32 sum). The sines are Apple's `_sinf`."""
        f = np.float32; pi = f(math.pi)
        with np.errstate(all="ignore"):
            px = (t * pi).astype(f); sx = _sinf(px); sy = _sinf((px / f(5)).astype(f))
            w = ((sx * sy).astype(f) / ((t * (px * pi).astype(f)).astype(f) / f(5)).astype(f)).astype(f)
        w = np.where(np.abs(t) < f(2.0 ** -24), f(1), w); w = np.where(np.abs(t) >= 5, f(0), w).astype(f)
        return (w * (f(1) / np.cumsum(w, dtype=f)[-1])).astype(f)
    @classmethod
    def table(cls, n_src, n_dst, axis):
        """-> (weights float32 (n_dst, K), source positions int (n_dst, K) clamped to the image); axis "x" or "y" (they differ in the start position)."""
        key = (n_src, n_dst, axis)
        if key in cls.cache: return cls.cache[key]
        f = np.float32; F = Fraction
        scale = f(n_dst / n_src); inv = 1.0 / float(scale); K = int(inv * 5.0 * 2.0 + 0.5)
        bits = max(0, min(6, 133 - ((struct.unpack("<I", struct.pack("<f", inv))[0] >> 23) & 0xff))); N = 1 << bits
        rows = []
        for r in range(N):
            x0 = f(float(f(1) - f(K) * f(0.5)) - r * float(f(1.0) / f(N)))  # fused: exact
            rows.append(cls.kernel((f(min(scale, f(1))) * (x0 + np.arange(K, dtype=f)).astype(f)).astype(f)))
        if axis == "x": s0 = (1.0 - K / 2) + (inv * 0.5 - 0.5)
        else:
            off = float(f((n_dst / n_src) * (n_src - n_dst)))
            s0 = float(F(float(F(n_dst - 0.5) * F(1.0 - inv) + F(off * inv))) - F(K) / 2) + 1.0
        s = int(s0 * 4294967296.0) + (((1 << 31) >> bits) if axis == "x" else 0); inc = int(inv * 4294967296.0)  # the horizontal pass adds half a phase step: it rounds, the vertical one floors
        W = np.zeros((n_dst, K), f); P = np.zeros((n_dst, K), np.int64); E = np.zeros((2, n_dst), f)
        for i in range(n_dst):
            S = s + i * inc; w = rows[((S & 0xffffffff) >> (32 - bits)) & (N - 1)] if bits else rows[0]; base = S >> 32; j = np.arange(K); P[i] = np.clip(base + j, 0, n_src - 1)
            if axis == "x": W[i] = w
            else:  # vertical: the weights of the taps left of the image and of those right of it are summed first (float32, in order), the interior taps follow
                lo = (base + j < 0); hi = (base + j >= n_src); W[i] = np.where(lo | hi, f(0), w)
                for q, m in enumerate((lo, hi)):
                    for v in w[m]: E[q, i] = f(E[q, i] + v)
        cls.cache[key] = (W, P, E)
        return cls.cache[key]
    @classmethod
    def taps(cls, n_src, n_dst, axis):
        """[[(source position, weight)]] per output with the repeated edge taps merged (for tests and tools)."""
        W, P, E = cls.table(n_src, n_dst, axis); rows = []
        for i, (w, p) in enumerate(zip(W, P)):
            acc = {}
            for q, v in zip(p.tolist(), w.tolist()):
                if v: acc[q] = acc.get(q, 0.0) + v
            if axis == "y":
                for q, v in ((0, float(E[0, i])), (n_src - 1, float(E[1, i]))):
                    if v: acc[q] = acc.get(q, 0.0) + v
            rows.append(sorted(acc.items()))
        return rows
    @classmethod
    def axis(cls, planes, axis, n_dst):
        """planes float32 (channels, h, w); axis 1 = vertical, 2 = horizontal; every output is the float32 fused multiply-add sum acc = fma(w, s, acc) over the taps in order (float64 holds the exact
        float32 product, so the sum rounded once to float32 is the fused result). Done in blocks of the other axis so that the working set stays in cache."""
        W, P, E = cls.table(planes.shape[axis], n_dst, "y" if axis == 1 else "x"); shape = list(planes.shape); shape[axis] = n_dst; out = np.zeros(shape, np.float32)
        ks = [k for k in range(W.shape[1]) if W[:, k].any()]; other = 3 - axis; step = max(1, 1 << 15 >> max(n_dst.bit_length() - 1, 0)); step = max(step, 16)
        for b0 in range(0, planes.shape[other], step):
            sl = [slice(None)] * 3; sl[other] = slice(b0, b0 + step); sl = tuple(sl); blk = planes[sl]; acc = np.zeros(out[sl].shape, np.float64)
            if axis == 1:  # edge rows first: acc = first * sum(left weights), then acc = fma(last, sum(right weights), acc)
                acc = (blk[:, :1, :].astype(np.float64) * E[0].astype(np.float64)[None, :, None]).astype(np.float32).astype(np.float64)
                acc = (blk[:, -1:, :].astype(np.float64) * E[1].astype(np.float64)[None, :, None] + acc).astype(np.float32).astype(np.float64)
            for k in ks:
                w = W[:, k].astype(np.float64); s = blk[:, P[:, k], :] if axis == 1 else blk[:, :, P[:, k]]
                acc += (w[None, :, None] if axis == 1 else w[None, None, :]) * s; acc = acc.astype(np.float32).astype(np.float64)
            out[sl] = acc
        return out
    @classmethod
    def resize(cls, planes, w0, h0, w1, h1):
        """planes: array (channels, h0, w0) -> float32 (channels, h1, w1)."""
        p = np.asarray(planes, np.float32)
        if (w0, h0) == (w1, h1): return p
        if h0 == h1: return cls.axis(p, 2, w1)
        if w0 == w1: return cls.axis(p, 1, h1)
        return cls.axis(cls.axis(p, 2, w1), 1, h1) if h0 * w1 < w0 * h1 else cls.axis(cls.axis(p, 1, h1), 2, w1)

# ---- pixel conversion ----
# actool keeps every colour value and alpha as 12 bit fixed point (round(x * 4096) / 4096) before it works on them; the product, the filter and the sRGB encoding are exact beyond that.
# The encoded value is multiplied by 255 in float32 and floored (7.INIX-486; the epsilon of 7.INIX-471/479 was a stand-in for this rounding).
Q = 4096.0
DEC12 = np.rint(np.array(DEC) * Q) / Q if np is not None else None
def q12(x): return np.rint(x * Q) / Q
def encode_np(l):
    l = np.clip(l, 0.0, 1.0)
    return np.where(l >= 1.0, 1.0, np.where(l <= 0.0031308, l * 12.92, 1.055 * np.power(l, 1 / 2.4) - 0.055))
def srgb8(l): return np.clip(np.floor((encode_np(l).astype(np.float32) * np.float32(255)).astype(np.float32)), 0, 255).astype(np.uint8)  # float32 product, no epsilon (7.INIX-486): the rounding of the product decides the near-integers
def lin8(l): return np.clip(np.floor(l * 255 + 0.5), 0, 255).astype(np.uint8)
def lin8_f32(l): return np.clip(np.floor(np.asarray(l, np.float32) * np.float32(255) + np.float32(0.5)), 0, 255).astype(np.uint8)  # float32 arithmetic: the rounding of the product decides the ties

class Tex:
    """One texture entry: the converted RGBA8 levels as actool stores them."""
    def __init__(self, mode, linear_pixel_format, bottom_origin, roundtrip=False):
        """roundtrip: the 8 bit premultiply and unpremultiply of the source (data: every platform with graphics classes, assumed for tvOS and visionOS; colour: iOS and visionOS, not tvOS, measured)"""
        self.mode, self.pf_linear, self.bottom, self.roundtrip = mode, linear_pixel_format, bottom_origin, roundtrip and W.XCODE != 27  # 4.INIX-513: actool 25098 keeps the bytes on every platform (lutdata--iphoneos level 0 is the identity; 0 of 1.1 million colour bytes differ in noise, noisedata, lutdata)
    def prep(self, rgba, rgba8=True):
        """iOS family, data interpretation: texels with alpha below 255 go through premultiplication and back (round half up, then round half to nearest, zero alpha gives black); macOS keeps the bytes (measured on iOS
        only; 6.7 percent of the bytes of the mip levels of a random translucent texture stay one level off, see the research document)."""
        if not (self.roundtrip and rgba8): return rgba, None
        px = np.frombuffer(rgba, np.uint8).reshape(-1, 4).copy(); al = px[:, 3].astype(np.int64)[:, None]
        p = (2 * px[:, :3].astype(np.int64) * al + 255) // 510  # premultiplied byte, round half up (exact)
        f = np.float32; c = f(1) / f(255)
        # data: unpremultiply in float32 as a product with the reciprocal of alpha computed by the NEON estimate and two Newton steps (7.INIX-477; 7.INIX-471 had the exact reciprocal: 87 of 32 639 distinct
        # (p, alpha) ties off, the exact division 220; this form has none)
        rec = np.zeros(256, f); rec[1:] = recip_nr(np.arange(1, 256, dtype=f) * c)
        with np.errstate(divide="ignore", invalid="ignore"):
            q = np.minimum(np.floor((p.astype(f) * c).astype(f) * rec[al] * f(255) + f(.5)), 255) if self.mode == "data" else np.minimum((p * 510 + al) // np.maximum(2 * al, 1), 255)  # colour: exact division (the float form is worse there, measured)
        m = (al[:, 0] != 255)
        pre = None
        if self.mode == "data":  # the mip filter works on the unrounded float of the unpremultiply, not on the stored byte; the product is not clamped to 1, an alpha-equal pixel gives 1.0000001 (7.INIX-487; 3 knife-edge bytes of lutdata iOS) (7.INIX-477: lutdata iOS, 105 of 64 512 bytes off against 13 059 on the bytes)
            u = ((p.astype(f) * c).astype(f) * rec[al]).astype(f); u = np.where(m[:, None], u, px[:, :3].astype(f) * c).astype(f)
            pre = np.moveaxis(np.concatenate([u, px[:, 3:4].astype(f) * c], axis=1).reshape(-1, 4), 1, 0)
        px[m, :3] = np.where(al[m] == 0, 0, q[m]).astype(np.uint8)
        return px.tobytes(), pre
    def premul(self, w, h, rgba, lin_src, wide=None):
        """colour -> (premultiplied linear RGB, alpha) planes, shape (4, h, w), from 12 bit values; wide: the 16 bit samples (h, w, 4) of a 16 bit PNG"""
        if wide is not None:
            x = wide / 65535.0
            lin = x[..., :3] if lin_src else np.where(x[..., :3] <= 0.04045, x[..., :3] / 12.92, ((x[..., :3] + 0.055) / 1.055) ** 2.4)  # 16 bit samples are not quantised (measured)
            al = x[..., 3]
            return np.concatenate([np.moveaxis(lin * al[..., None], 2, 0), al[None]])
        px = np.frombuffer(rgba, np.uint8).reshape(h, w, 4)
        lin = px[..., :3] / 255.0 if lin_src else DEC12[px[..., :3]]  # linear PNG values (gAMA 1.0) are not quantised (measured)
        al = q12(px[..., 3] / 255.0)
        return np.concatenate([np.moveaxis(lin * al[..., None], 2, 0), al[None]])
    def source_planes(self, w, h, rgba, lin_src, wide=None, pre=None):
        """float planes the mip filter works on: colour -> premultiplied linear RGB + alpha; data -> straight 0..1 (iOS family: the premultiplied bytes of `prep`, unpremultiplied again after the filter)."""
        if self.mode == "data" and pre is not None: return pre.reshape(4, h, w)
        if self.mode == "data": return np.moveaxis(np.frombuffer(rgba, np.uint8).reshape(h, w, 4).astype(np.float32) * (np.float32(1) / np.float32(255)), 2, 0)  # byte times float32(1 / 255), as Apple converts
        return self.premul(w, h, rgba, lin_src, wide).astype(np.float32)
    def to_bytes(self, pl):
        """planes (4, h, w) -> stored RGBA8 bytes"""
        return (lin8(pl) if self.mode == "data" or self.pf_linear else srgb8(pl)).transpose(1, 2, 0).tobytes()
    def base_bytes(self, w, h, rgba, lin_src, wide=None):
        """level 0 / given levels: colour -> sRGB encoded premultiplied, linear format -> linear premultiplied, data -> as is"""
        if self.mode == "data": return rgba
        pl = self.premul(w, h, rgba, lin_src, wide)
        if not self.pf_linear: return self.to_bytes(pl)
        out = lin8(pl).transpose(1, 2, 0).copy(); out[..., 3] = np.frombuffer(rgba, np.uint8).reshape(h, w, 4)[..., 3]  # the linear format keeps the alpha byte
        return out.tobytes()
    def level_bytes(self, planes, w, h):
        """filtered float32 planes -> stored bytes (the data and linear formats round in float32)"""
        return (lin8_f32(planes) if self.mode == "data" or self.pf_linear else srgb8(planes.astype(np.float64))).transpose(1, 2, 0).tobytes()

def chain_sizes(w, h):
    s = [(w, h)]
    while s[-1] != (1, 1): s.append((max(s[-1][0] // 2, 1), max(s[-1][1] // 2, 1)))
    return s

def build_levels(tex, base, given):
    """base: (w, h, rgba, lin, filename); given: {level: same}; returns [(filename, w, h, stored RGBA bytes)] for all levels, rows flipped unless the origin is bottom-left."""
    out, last, name = [], None, base[4]
    for lv, (w, h) in enumerate(chain_sizes(base[0], base[1])):
        g = base if lv == 0 else given.get(lv)
        if lv and g is not None:
            name = g[4]  # a given level names the levels from there on
            if (g[0], g[1]) != (w, h): raise CarError(g[4], f"mip level {lv} is {g[0]} x {g[1]} but the chain needs {w} x {h} (actool takes it with a result this writer does not reproduce)")
        if g is not None:
            rgba, pre = tex.prep(g[2] if tex.bottom else flip_rows(g[2], w, h), g[6])
            wide = g[7] if g[7] is None or tex.bottom else g[7][::-1]
            out.append((name, w, h, tex.base_bytes(w, h, rgba, g[3], wide))); last = (w, h, tex.source_planes(w, h, rgba, g[3], wide, pre))
        else: out.append((name, w, h, tex.level_bytes(Resampler.resize(last[2], last[0], last[1], w, h), w, h)))
    return out

def flip_rows(rgba, w, h): return b"".join(rgba[y * w * 4:(y + 1) * w * 4] for y in range(h - 1, -1, -1))

# ---- payloads ----
def chunk_rows(w, h, nbytes, cap=3):
    """Rows per LZFSE chunk of an RGBA8 level, from the 18 sizes of the chunks probe and the earlier 7 (docs/research/inix-460-texture-sets.md): 1 chunk below 16 KiB, then the parts of watchcar.cut_parts (mo-u65lcr);
    chunk rows = floor(h / n), the last chunk takes the rest (so 128 x 128 gives 42, 42, 42, 2)."""
    n = 1 if nbytes < 16384 else W.cut_parts(nbytes)
    n = min(n, cap)  # watchOS: at most two chunks (100 x 75 gives 37, 37, 1 there and 25, 25, 25 elsewhere)
    return max(h // n, 1) if n > 1 else h

def mlec_level(pix, w, h, astc_fmt, cap=3):
    """The MLEC data of a layout 1008 rendition: raw when row bytes times height (pixel rows, also for ASTC) is below 4096, else LZFSE; RGBA8 data of 16 KiB and more in chunks of rows."""
    if (-(-w // 4) * 16 if astc_fmt else w * 4) * h < 4096: return b"MLEC" + struct.pack("<III", 0, 0, len(pix)) + pix
    rows = h if astc_fmt else chunk_rows(w, h, len(pix), cap)
    if rows >= h:
        z = W.lzfse_pack(pix); return b"MLEC" + struct.pack("<III", 0, 4, len(z)) + z
    bpr = len(pix) // h; chunks = []
    for y in range(0, h, rows):
        k = min(rows, h - y); z = W.lzfse_pack(pix[y * bpr:(y + k) * bpr]); chunks.append(struct.pack("<IIII", 0, 0, k, len(z)) + z)
    return b"MLEC" + struct.pack("<III", 1, 4, len(chunks)) + b"KCBC" + b"KCBC".join(chunks)

KEY_ORDER = (1, 2, 9, 12, 17, 15, 16, 23)  # element, part, dimension2, scale, identifier, idiom, subtype, graphic class: the order of the pairs in the RTXT keys (measured)
def key_pairs(key):
    return b"".join(struct.pack("<HH", a, key[a]) for a in KEY_ORDER if key.get(a))

def rtxt(fmt, levels, ident, cls, idiom):
    """Layout 1007 data: 'RTXT', pixel format, level count, the key of level 0 and of each further level (attribute, value pairs, zero terminated)."""
    def k(extra):
        d = {1: ELEMENT, 2: PART_DATA, 12: 1, 17: ident}
        if cls: d[23] = cls
        if idiom: d[15] = idiom
        d.update(extra); return key_pairs(d) + bytes(4)
    base = k({})
    out = b"RTXT" + struct.pack("<7I", 0, fmt, 1, 1, (levels << 16) | 1, len(base), 0) + base
    for lv in range(1, levels):
        kk = k({9: lv}); out += struct.pack("<II", len(kk), 0) + kk
    return out

def csi_1007(name, w, h, interp, opaque, data):
    t = W.tlv(1004, struct.pack("<If", 0, 1.0)) + W.tlv(1006, struct.pack("<I", 1)) + W.tlv(1014, struct.pack("<III", 0, interp, int(opaque)))
    return W.csi(1007, name, 0, w, h, 0, b"BGRA", t, data)

def csi_1008(fname, w, h, rowbytes, data, gray=False):
    """gray: the base PNG is grey (colour type 0 or 4): the header says GA8 and colour space 2 though the data is RGBA8 (measured)."""
    t = W.tlv(1004, struct.pack("<If", 0, 1.0)) + W.tlv(1006, struct.pack("<I", 1)) + W.tlv(1007, struct.pack("<I", rowbytes))
    c = bytearray(W.csi(1008, fname, 0, w, h, 100, W.GA8 if gray else b"BGRA", t, data))
    if not gray: c[28:32] = bytes(4)
    return bytes(c)

# ---- catalogue ----
def mip_files(folder):
    """A mipmap set: ({level: file}, what actool says about its entries and files). Level 0 is the base. Of several entries for one level actool takes one that names no file, else the file whose name comes first; the others,
    those of an unknown level and the images without an entry are unassigned children (zy-ts*, zy-tw1, zy-tw4, zy-tw6)."""
    es = [e for e in U.contents(folder).get("levels") or [] if isinstance(e, dict)]; has = U.winners(es, ".mipmapset"); name = os.path.basename(folder)[:-len(".mipmapset")]; files, said, lost = {}, [], []
    for i, e in enumerate(es):
        fn, label = e.get("filename"), str(e.get("mipmap-level")); known = LEVEL.fullmatch(label); at = f"[{label if known else ''}]"; there = bool(fn) and W.safe_isfile(folder, fn); ext = os.path.splitext(str(fn))[1]
        if not known or i not in has: at += f"[{'2d' if i in has else '1d'}][{fn or '(null)'}]"; lost.append(at)
        elif there and ext.lower() in U.IMAGE_TYPES: files[0 if label == "base" else int(label[13:])] = fn
        if fn and not there: said.append(f'{at}: warning: The file "{fn}" for the image set "{name}" does not exist.')
        if fn and ext not in U.IMAGE_TYPES: said.append(f'{at}: warning: The mipmap set "{name}" references a file "{fn}", but that file does not have a valid extension.')
    lost += [f"(null)[2d][{f}]" for f in os.listdir(folder) if f not in {e.get("filename") for e in es} and os.path.splitext(f)[1] in U.IMAGE_TYPES]
    if lost: said.append(f"{min(lost)}: warning: The mipmap set \"{name}\" has {'an unassigned child' if len(lost) == 1 else f'{len(lost)} unassigned children'}.")
    return files, said

def mipmap_sets(car, folder):
    """The mipmap sets of a texture set that the car gets, [(key attributes, entry, {level: file})], and the names of its unassigned items. There is one slot for each idiom, whatever else the entries say. Of several mipmap sets
    for it actool takes the one whose name comes first, before it looks for the folder; a folder that two entries name goes to neither. The other entries, one without an idiom and a mipmap set without an entry are the
    unassigned items (zy-tw1, zy-tw8, zy-ts*). The rest are the rules of image sets: an entry of the platform's own idiom replaces the universal one, or stands beside it when the car is for several devices (zy-tdev-*)."""
    es = [e for e in U.contents(folder).get("textures") or [] if isinstance(e, dict) and e.get("filename")]; found = []
    for k in (k for e in es for k in e):
        if k not in ENTRY_KEYS: raise CarError(folder, f"unsupported texture entry key '{k}'")
    own = [i for i in W.slot_winners(es, lambda e: (e.get("idiom"), bool(e.get("unassigned")))) if es[i].get("idiom") and not es[i].get("unassigned")]; names = [es[i]["filename"] for i in own]; own = {i for i in own if names.count(es[i]["filename"]) == 1}
    spare = [e["filename"] for i, e in enumerate(es) if i not in own] + [n for n in os.listdir(folder) if n.endswith(".mipmapset") and n not in {e["filename"] for e in es}]
    for e in (es[i] for i in sorted(own)):
        mip_dir = W.safe_path(folder, e["filename"]) if W.safe_isdir(folder, e["filename"]) else None
        files = mip_files(mip_dir)[0] if mip_dir and os.path.isfile(os.path.join(mip_dir, "Contents.json")) else {}
        if 0 in files: found.append({"idiom": e["idiom"], "filename": (e, files)})  # one without a base is not compiled (zy-tw3, zy-tw4, zy-tw5)
    return [(k, *e["filename"]) for k, e in U.assign(car, folder, found, "texture set", frozenset())], sorted(spare)

def remarks(car, folder, at):
    """What actool says about a texture set (at: its path in the lines): when it looks at all sets, when it looks at those of the platform, which are the mipmap sets that the car gets, and about unknown values."""
    taken, spare = mipmap_sets(car, folder); taken = {e["filename"] for _, e, _ in taken}; name = os.path.basename(folder)[:-len(".textureset")]; every, own = [f'{at}: warning: The texture set "{name}" has an unassigned item "{n.removesuffix(".mipmapset")}".' for n in spare], []; unknown = []
    for n in sorted(os.listdir(folder)):
        p = os.path.join(folder, n)
        if not n.endswith(".mipmapset") or not os.path.isfile(os.path.join(p, "Contents.json")): continue
        lines = [f"{at}/{n}/{t}" for t in mip_files(p)[1]]; every += lines; own += lines if n in taken else []
        unknown += [f':.: warning: Unknown mipmap-level value "{v}"' for v in (e.get("mipmap-level") for e in U.contents(p).get("levels") or [] if isinstance(e, dict)) if v and not LEVEL.fullmatch(str(v))]
    return every, own, unknown

def picture(folder, fn):
    """A level: (width, height, RGBA, gAMA linear, file name, grey source, 8 bit RGBA source, 16 bit samples)."""
    path = W.safe_path(folder, fn); w, h, rgba, lin, gray, rgba8, wide = png_decode(W.read_file(folder, fn), path)
    return w, h, rgba, lin, os.path.basename(path), gray, rgba8, wide

def textureset(car, folder, name):
    """Adds a texture set to a car of unicar.py: for each mipmap set and graphics class a layout 1007 rendition, which lists the levels, and a layout 1008 rendition for each level. There are no classes on macOS, nor on watchOS in
    Xcode 26 (4.INIX-513), and Car.thin leaves one on Mac Catalyst."""
    if np is None: raise CarError(folder, "texture sets need python3 numpy (7.INIX-467)")
    props = U.contents(folder).get("properties") or {}; interp, origin = props.get("interpretation", "color"), props.get("origin"); plat = car.plat; ident = None
    for k in props:
        if k not in SET_KEYS: raise CarError(folder, f"unsupported texture set property '{k}'")
    if interp not in ("color", "data"): raise CarError(folder, f"unsupported texture interpretation '{interp}' (color or data)")
    if origin not in (None, "top-left", "bottom-left"): raise CarError(folder, f"unsupported texture origin '{origin}'")
    classes = (0,) if plat.mac or plat.name == "watch" and W.XCODE != 27 else (0, 1, 2)
    for at, e, files in mipmap_sets(car, folder)[0]:
        mip_dir = W.safe_path(folder, e["filename"])
        given = {lv: picture(mip_dir, fn) for lv, fn in files.items()}; base = given.pop(0); linear = "pixel-format" in e
        levels = build_levels(Tex(interp, linear, origin == "bottom-left", len(classes) > 1 and (interp == "data" or plat.name != "tv")), base, given)
        if len(levels) > 15: raise CarError(folder, "texture too large")
        if given and max(given) >= len(levels): raise CarError(os.path.join(folder, e["filename"]), f"mip level {max(given)} of a texture with {len(levels)} levels (actool stops with an exception)")  # zy-tsdeep-ios
        opaque = all(base[2][i] == 255 for i in range(3, len(base[2]), 4)); plain = FMT_RGBA8_LINEAR if interp == "data" or linear else FMT_RGBA8_SRGB
        if ident is None: ident = car.facet(name, 0, ELEMENT)
        for cls in (0,) if linear or plat.thin else classes:
            fmt = (FMT_ASTC_LINEAR if interp == "data" else FMT_ASTC_SRGB) if cls == 2 else plain
            key = lambda part, dim: {a: v for a, v in ((U.ELEM, ELEMENT), (U.PART, part), (U.DIM2, dim), (U.SCALE, 1), (U.IDIOM, at.get(U.IDIOM)), (U.IDENT, ident), (U.GFX, cls)) if v}
            car.add(key(0, 0), csi_1007(name, base[0], base[1], 2 if interp == "color" else 0, opaque, rtxt(fmt, len(levels), ident, cls, at.get(U.IDIOM))))
            if cls == 2: car.recoded.add(folder)
            for lv, (fname, w, h, pix) in enumerate(levels):
                if cls == 2: pix = astc.encode_image(pix, w, h)
                car.add(key(PART_DATA, lv), csi_1008(fname, w, h, -(-w // 4) * 16 if cls == 2 else w * 4, mlec_level(pix, w, h, cls == 2, W.CHUNK_WAYS), base[5]))  # 4.INIX-513: two chunks at most on watchOS in Xcode 26

def compile_catalogues(docs, mdt=None, platform="macosx"):
    """(Assets.car bytes or None, partial Info.plist dict) from unicar.py, for the tests and tools of the texture sets."""
    return U.compile_catalogues(docs, mdt or TARGETS.get(U.PLATFORM.get(platform)), platform)[:2]

# ---- reading, for the comparison with actool ----
def read_car(data):
    """-> (BOM blocks of the variables, [rendition dicts]); each rendition: rawkey, key {attribute: value}, layout, hdr (184 bytes), tlv (bytes), data, w, h, name."""
    import car as carmod
    b = carmod.Bom(data); kf = b.block(b.vars["KEYFORMAT"]); n, = struct.unpack("<I", kf[8:12]); toks = struct.unpack(f"<{n}I", kf[12:12 + 4 * n])
    out = []
    for kb, vb in b.tree("RENDITIONS"):
        key, c = b.block(kb), b.block(vb); tl, = struct.unpack("<I", c[168:172]); dl, = struct.unpack("<I", c[180:184])
        out.append(dict(rawkey=key, key={carmod.ATTR[t]: v for t, v in zip(toks, struct.unpack(f"<{n}H", key[:2 * n])) if v}, layout=struct.unpack("<H", c[36:38])[0], hdr=c[:184], tlv=c[184:184 + tl],
                        data=c[184 + tl:184 + tl + dl], w=struct.unpack("<I", c[12:16])[0], h=struct.unpack("<I", c[16:20])[0], name=c[40:168].split(b"\0")[0].decode()))
    return {v: b.block(i) for v, i in b.vars.items() if v != "RENDITIONS"}, out

def decode_mlec(d):
    """-> (kind, pixel bytes, chunk rows): kind raw / lzfse / chunks."""
    ver, typ, n = struct.unpack("<III", d[4:16])
    if typ == 0: return "raw", d[16:16 + n], None
    if not ver & 1: return "lzfse", lzfse.decode(d[16:16 + n]), None
    q, pix, rows = 16, b"", []
    for _ in range(n):
        _, _, r, ln = struct.unpack("<IIII", d[q + 4:q + 20]); pix += lzfse.decode(d[q + 20:q + 20 + ln]); rows.append(r); q += 20 + ln
    return "chunks", pix, rows

def compare_cars(mine, ora):
    """Measured differences between a car written here and the actool car (same catalogue, platform)."""
    import math
    vm, rm = read_car(mine); vo, ro = read_car(ora)
    km = {r["rawkey"]: r for r in rm}; res = dict(whole_equal=mine == ora, blocks_equal=vm == vo, renditions=len(ro), keys_equal=set(km) == {r["rawkey"] for r in ro},
                                                    meta_equal=0, hdr_equal=0, framing_equal=0, rgba=0, rgba_pixels_equal=0, rgba_bytes=0, rgba_bytes_differ=0, rgba_colour_differ=0, rgba_max_diff=0, streams_equal=0, streams_checked=0,
                                                    astc=0, astc_framing_equal=0, astc_psnr_vs_actool=[], plain=0, plain_equal=0)
    for b in ro:
        a = km.get(b["rawkey"])
        if a is None: continue
        if b["layout"] in (12, 1009): res["plain"] += 1; res["plain_equal"] += a["hdr"] + a["tlv"] + a["data"] == b["hdr"] + b["tlv"] + b["data"]; continue  # image and colour renditions: whole
        if b["layout"] == 1007: res["meta_equal"] += a["hdr"] + a["tlv"] + a["data"] == b["hdr"] + b["tlv"] + b["data"]; continue
        res["hdr_equal"] += a["hdr"][:180] == b["hdr"][:180] and a["tlv"] == b["tlv"]
        ka, pa, fa = decode_mlec(a["data"]); kb, pb, fb = decode_mlec(b["data"]); res["framing_equal"] += (ka, fa) == (kb, fb)
        astc_class = b["key"].get("graphic_class") == 2
        if astc_class:
            res["astc"] += 1; res["astc_framing_equal"] += (ka, fa) == (kb, fb)
            if len(pa) == len(pb):
                da, _ = astc.decode_image(pa, b["w"], b["h"]); db, _ = astc.decode_image(pb, b["w"], b["h"])
                se = sum((x - y) ** 2 for x, y in zip(da, db)); res["astc_psnr_vs_actool"].append(round(99.0 if not se else 10 * math.log10(255 ** 2 / (se / len(da))), 2))
            continue
        res["rgba"] += 1; res["rgba_bytes"] += len(pb)
        if pa == pb:
            res["rgba_pixels_equal"] += 1; res["streams_checked"] += 1; res["streams_equal"] += a["data"] == b["data"]
        else:
            res["rgba_bytes_differ"] += sum(1 for x, y in zip(pa, pb) if x != y); res["rgba_colour_differ"] += sum(1 for i, (x, y) in enumerate(zip(pa, pb)) if x != y and i % 4 != 3); res["rgba_max_diff"] = max(res["rgba_max_diff"], max(abs(x - y) for x, y in zip(pa, pb)))
    return res

def main(argv):
    docs, out, plat, mdt = [], None, "macosx", None
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--compile": out = argv[i + 1]; i += 2
        elif a == "--xcode": W.set_xcode(argv[i + 1]); i += 2
        elif a == "--platform": plat = argv[i + 1]; i += 2
        elif a == "--minimum-deployment-target": mdt = argv[i + 1]; i += 2
        elif a == "--self-test": return self_test()
        else: docs.append(a); i += 1
    if not docs or not out: sys.exit(__doc__)
    try: car, _ = compile_catalogues(docs, mdt, plat)
    except CarError as e: print(e, file=sys.stderr); return 1
    os.makedirs(out, exist_ok=True)
    if car: open(os.path.join(out, "Assets.car"), "wb").write(car)
    return 0

def self_test():
    """Compiles probe catalogues of make_oracle_460.py and compares them with the committed actool cars (examples/asset-oracle/t460): everything but pixel and ASTC payload bytes must be equal."""
    if np is None:
        # CI must not lose this coverage silently (7.INIX-472)
        if os.environ.get("CI") or os.environ.get("GITHUB_ACTIONS"): print("error: python3 numpy is not installed in CI", file=sys.stderr); return 1
        print("skip: python3 numpy is not installed"); return 0
    import tempfile, shutil, make_oracle_460
    repo = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../..")
    root = W.oracle_path(repo, "t460"); work = tempfile.mkdtemp()
    try:
        make_oracle_460.write(work, ["noisedata", "origin", "sizes", "explicit", "multi", "idioms", "noise", "pixfmt", "pngs", "idiommac", "mixed", "lutdata"])
        # colour bytes (red, green, blue) against actool: the share that differs. The alpha byte of an opaque texture is left out of it, see the research document (float32 sum of the filter weights).
        for name, tol in (("noisedata--macosx", 0.0001), ("origin--macosx", 0.03), ("sizes--macosx", 0.001), ("explicit--macosx", 0.002), ("multi--macosx", 0), ("idioms--iphoneos", 0), ("noise--watchos", 0.0001),
                          ("noise--iphoneos", 0.0002), ("pixfmt--iphoneos", 0), ("pngs--macosx", 0), ("idiommac--macosx", 0), ("noisedata--iphoneos", 0.02)):
            cat, plat = name.split("--")
            ora = open(os.path.join(root, name, "Assets.car"), "rb").read()
            mine, _ = compile_catalogues([os.path.join(work, cat + ".xcassets")], None, plat); r = compare_cars(mine, ora)
            assert r["blocks_equal"] and r["keys_equal"], (name, "bom blocks or rendition keys differ")
            n1008 = r["rgba"] + r["astc"]
            assert r["hdr_equal"] == n1008 and r["framing_equal"] == n1008 and r["meta_equal"] == r["renditions"] - n1008, (name, r)
            assert r["rgba_colour_differ"] <= (0 if W.XCODE == 27 else tol) * r["rgba_bytes"] and r["rgba_max_diff"] <= (0 if W.XCODE == 27 else 5), (name, "pixels", r["rgba_colour_differ"], r["rgba_bytes"], r["rgba_max_diff"])
            assert all(p >= 10 for p in r["astc_psnr_vs_actool"]), (name, r["astc_psnr_vs_actool"])
        # the data interpretation at 2:1 is exact; level 0 of a colour texture is exact for all 65 536 (value, alpha) pairs (the lut probe)
        assert compare_cars(*[compile_catalogues([os.path.join(work, "noisedata.xcassets")], None, "macosx")[0], open(os.path.join(root, "noisedata--macosx", "Assets.car"), "rb").read()])["rgba_bytes_differ"] <= 8
        # image sets and colour sets in the same car (7.INIX-467): the BOM, keys, image and colour renditions equal actool's; only the alpha byte of the generated levels of the opaque texture differs
        # 7.INIX-471: the same on watchOS, tvOS and visionOS (oracle cars in t471, the simulators share the device cars)
        for plat in ("macosx", "iphoneos", "iphonesimulator", "watchos", "appletvos", "xros"):
            src = "mixed--" + {"iphonesimulator": "iphoneos"}.get(plat, plat)
            ora = open(os.path.join(root if os.path.exists(os.path.join(root, src)) else os.path.join(root, "../t471"), src, "Assets.car"), "rb").read()
            mine, _ = compile_catalogues([os.path.join(work, "mixed.xcassets")], None, plat); r = compare_cars(mine, ora)
            assert r["blocks_equal"] and r["keys_equal"] and r["plain"] == 2 and r["plain_equal"] == 2 and r["rgba_colour_differ"] == 0 and len(mine) == len(ora), (plat, r)
        # 7.INIX-477: the iOS data interpretation of all 65 536 (value, alpha) pairs: level 0 (unpremultiply with the NEON reciprocal) is equal byte for byte, the mip levels (filtered from the unrounded
        # unpremultiplied floats) within 0.6 percent; the float32 mip filter of the data interpretation on macOS is exact on noise
        mine, _ = compile_catalogues([os.path.join(work, "lutdata.xcassets")], None, "iphoneos"); ora = open(os.path.join(root, "../t471/lutdata--iphoneos/Assets.car"), "rb").read(); r = compare_cars(mine, ora)
        l0 = lambda car: [decode_mlec(x["data"])[1] for x in read_car(car)[1] if x["layout"] == 1008 and not x["key"].get("dimension2") and x["key"].get("graphic_class") != 2]
        assert l0(mine) == l0(ora) and len(l0(ora)) == 2 and r["rgba_bytes_differ"] <= (0 if W.XCODE == 27 else 0.006 * r["rgba_bytes"]), ("lutdata iOS", r["rgba_bytes_differ"], r["rgba_bytes"])
        assert recip_nr(np.float32(3), 0) == np.float32(0.3330078125) and recip_nr(np.float32(255) * (np.float32(1) / np.float32(255))) == 1  # FRECPE of the ARM manual, two Newton steps
        # refusals: unknown keys, unsupported properties
        for body, why in (({"properties": {"interpretation": "hdr"}}, "interpretation"), ({"properties": {"mipmaps": "x"}}, "property"), ({"textures": [{"idiom": "universal", "filename": "A.mipmapset", "x": 1}]}, "entry key")):
            d = os.path.join(work, "neg.xcassets"); shutil.rmtree(d, ignore_errors=True); os.makedirs(os.path.join(d, "A.textureset", "A.mipmapset"))
            doc = {"info": {"version": 1, "author": "xcode"}, "textures": [{"idiom": "universal", "filename": "A.mipmapset"}]}; doc.update(body); json.dump(doc, open(os.path.join(d, "A.textureset", "Contents.json"), "w"))
            try: compile_catalogues([d], None, "macosx")
            except CarError as e: assert why in str(e), e
            else: raise AssertionError(why)
        # the sample phase never leaves the image and the weights sum to one
        for n_src, n_dst in ((100, 50), (75, 37), (33, 16), (7, 3), (1, 1)):
            for mode in ("x", "y"):
                for t in Resampler.taps(n_src, n_dst, mode): assert abs(sum(w for _, w in t) - 1) < 1e-5 and all(0 <= q < n_src for q, _ in t)
        print("ok")
    finally: shutil.rmtree(work, ignore_errors=True)

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
