#!/usr/bin/env python3
"""Assets.car writer for texture sets (`Name.textureset`), all platforms (7.INIX-460, 7.INIX-467). Python 3 with numpy (the pixel conversion and the mip filter).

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
Differences from actool, see the research documents (7.INIX-467, 7.INIX-477, 7.INIX-479): the mip filter is an emulation of vImage's (Resampler, from its disassembly), equal to actool's RGBA8 level bytes except 11 of 9 384 168 in the committed oracle cars; the ASTC payload comes
from `astc.py` (another encoder, same container and headers) and LZFSE streams of very repetitive data are not Apple's bytes."""
import json, math, os, plistlib, struct, sys, zlib
from fractions import Fraction
if os.environ.get("INIX_PYDEPS"): sys.path.insert(0, os.environ["INIX_PYDEPS"])  # pip --target dir (CI installs numpy there); python3 -I drops PYTHONPATH
try: import numpy as np
except ImportError: np = None  # compile_catalogues refuses texture sets then
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I does not put the script directory on the path
import astc, lzfse, watchcar as W
from watchcar import CarError

SIM = "Xcode 26.0 (17A324) via AssetCatalogSimulatorAgent"
IOS_TOKENS = (7, 13, 12, 15, 16, 9, 23, 17, 1, 2)  # appearance, localization, scale, idiom, subtype, dimension2, graphic class, identifier, element, part
PLATFORMS = {
    "macosx": dict(coreui=969, car="@(#)PROGRAM:CoreUI  PROJECT:CoreUI-969 [LAR]", author="Xcode 26.0 (17A324) via AssetCatalogAgent-AssetRuntime", tail=(2, 1, 1), meta="macosx", mdt="14.0",
                   tokens=(7, 13, 1, 2, 3, 17, 9, 11, 12), classes=(0,), idioms={"universal": 0, "mac": 7},
                   theme="@(#)PROGRAM:CoreThemeDefinition  PROJECT:CoreThemeDefinition-652 [LAR] [IIO-2773.0.4.1][LAR] AppleJPEG[1][32]  CMPhoto[1][174]]"),
    "iphoneos": dict(coreui=970, car="@(#)PROGRAM:CoreUI  PROJECT:CoreUI-970.1", author=SIM, tail=(2, 1, 2), meta="ios", mdt="17.0", tokens=IOS_TOKENS, classes=(0, 1, 2),
                     idioms={"universal": 0, "iphone": 1, "ipad": 2}, theme="@(#)PROGRAM:CoreThemeDefinition  PROJECT:CoreThemeDefinition-652  [IIO-2773.0.1.2]"),
    "watchos": dict(coreui=969, car="@(#)PROGRAM:CoreUI  PROJECT:CoreUI-969.1", author=SIM, tail=(2, 1, 2), meta="watch", mdt="10.0", tokens=(7, 13, 12, 15, 16, 9, 17, 1, 2), classes=(0,),
                    idioms={"universal": 0, "watch": 5}, theme="@(#)PROGRAM:CoreThemeDefinition  PROJECT:CoreThemeDefinition-651  [IIO-2773.0.2.1]"),
    "appletvos": dict(coreui=969, car="@(#)PROGRAM:CoreUI  PROJECT:CoreUI-969", author=SIM, tail=(2, 1, 2), meta="atv", mdt="17.0", tokens=IOS_TOKENS, classes=(0, 1, 2),
                      idioms={"universal": 0, "tv": 3}, theme="@(#)PROGRAM:CoreThemeDefinition  PROJECT:CoreThemeDefinition-651  [IIO-2772]"),
    "xros": dict(coreui=969, car="@(#)PROGRAM:CoreUI  PROJECT:CoreUI-969", author=SIM, tail=(1, 1, 4), meta="vision", mdt="1.0", tokens=IOS_TOKENS, classes=(0, 1, 2),
                 idioms={"universal": 0, "vision": 8}, theme="@(#)PROGRAM:CoreThemeDefinition  PROJECT:CoreThemeDefinition-651  [IIO-2772]"),
}
for _a, _b in (("iphonesimulator", "iphoneos"), ("watchsimulator", "watchos"), ("appletvsimulator", "appletvos"), ("xrsimulator", "xros")): PLATFORMS[_a] = PLATFORMS[_b]
ELEMENT, PART_META, PART_DATA, ELEMENT_ASSET, PART_COLOUR = 41, 0, 181, 85, 217  # element 41 texture, 85 image or colour
FMT_RGBA8_LINEAR, FMT_RGBA8_SRGB, FMT_ASTC_SRGB, FMT_ASTC_LINEAR = 70, 71, 186, 204
ENTRY_KEYS = {"idiom", "filename", "pixel-format", "appearances"}  # keys of a texture entry that are understood (`appearances` is accepted and has no effect, measured); others are refused
SET_KEYS = {"interpretation", "origin", "pixel-format"}  # a pixel-format in the set properties is accepted and ignored (measured; the key of the texture entry counts)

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
    if ctype == 3 and not plte: raise CarError(path, "palette PNG without PLTE")
    try: raw = zlib.decompress(idat)
    except zlib.error as e: raise CarError(path, f"PNG data is damaged ({e})")
    bps = depth // 8; stride = w * ch * bps
    if len(raw) != h * (stride + 1): raise CarError(path, "PNG data has the wrong length")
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
    """Rows per LZFSE chunk of an RGBA8 level, from the 18 sizes of the chunks probe and the earlier 7 (docs/research/inix-460-texture-sets.md): 1 chunk below 16 KiB, 2 chunks to about 20 KB, 3 above;
    chunk rows = floor(h / n), the last chunk takes the rest (so 128 x 128 gives 42, 42, 42, 2). shortcut: a size rule, not Apple's; other sizes untested."""
    n = 1 if nbytes < 16384 else 2 if nbytes < 20000 else 3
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
PLAIN_PLATFORMS = tuple(PLATFORMS)  # mixed catalogues were compared with actool on every platform (examples/asset-oracle/t460/mixed--macosx, --iphoneos; t471/mixed--watchos, --appletvos, --xros)

def load_sets(docs, platform):
    """-> ([(set name, [(idiom value, entry dict, mipmapset dir)], interpretation, origin)] sorted by name, [(name, kind, dir)] of the image sets and colour sets, sorted by name)."""
    pinfo = PLATFORMS[platform]; found, plain = {}, {}
    def walk(root, prefix):
        for n in sorted(os.listdir(root)):
            p = os.path.join(root, n)
            if not os.path.isdir(p): continue
            stem, ext = os.path.splitext(n)
            if ext == "":
                try: ns = prefix + (stem + "/" if json.load(open(os.path.join(p, "Contents.json")))["properties"]["provides-namespace"] else "")
                except (OSError, KeyError, ValueError, TypeError): ns = prefix
                walk(p, ns)
            elif ext == ".textureset":
                if prefix + stem in found: raise CarError(p, f"texture set {prefix + stem} appears twice")
                found[prefix + stem] = p
            elif ext in (".imageset", ".colorset") and platform in PLAIN_PLATFORMS:
                if prefix + stem in plain: raise CarError(p, f"asset {prefix + stem} appears twice")
                plain[prefix + stem] = (ext[1:-3], p)
            else: raise CarError(p, f"unsupported asset type '{ext}' ({n}); a catalogue with texture sets compiles texture sets, image sets and colour sets (7.INIX-460, 7.INIX-467, 7.INIX-471)")
    for d in docs:
        if not os.path.isdir(d): raise CarError(d, "asset catalogue not found")
        walk(d, "")
    sets = []
    for name in sorted(found, key=lambda s: s.encode()):
        p = found[name]
        try: doc = json.load(open(os.path.join(p, "Contents.json")))
        except (OSError, ValueError) as e: raise CarError(p, f"Contents.json is missing or not JSON ({e})")
        props = doc.get("properties", {})
        for k in props:
            if k not in SET_KEYS: raise CarError(p, f"unsupported texture set property '{k}'")
        interp = props.get("interpretation", "color"); origin = props.get("origin")
        if interp not in ("color", "data"): raise CarError(p, f"unsupported texture interpretation '{interp}' (color or data)")
        if origin not in (None, "top-left", "bottom-left"): raise CarError(p, f"unsupported texture origin '{origin}'")
        entries = []
        for e in doc.get("textures", []):
            for k in e:
                if k not in ENTRY_KEYS: raise CarError(p, f"unsupported texture entry key '{k}'")
            idiom = e.get("idiom", "universal")
            if idiom not in pinfo["idioms"]:
                if idiom in ("universal", "iphone", "ipad", "mac", "tv", "watch", "vision", "car"): continue  # an entry for another platform: actool skips it
                raise CarError(p, f"unknown idiom '{idiom}'")
            if "filename" not in e: raise CarError(p, "texture entry without filename")
            entries.append((pinfo["idioms"][idiom], e, os.path.join(p, e["filename"])))
        if len({e[0] for e in entries}) != len(entries): raise CarError(p, "two texture entries for one idiom")
        if entries: sets.append((name, entries, interp, origin, p))  # a set without an entry for the platform leaves no facet and no rendition
    return sets, [(n, *plain[n]) for n in sorted(plain, key=lambda n: n.encode())]

def load_images(path):
    """An image set -> [(scale, file name, w, h, RGBA)]: universal PNG entries, one per scale (the kind watchcar.ios_imageset compared with actool)."""
    c = W.load(os.path.join(path, "Contents.json")); imgs = [e for e in c.get("images", []) if e.get("filename")]
    if set(c) - {"images", "info"} or not imgs: raise CarError(path, "unsupported image set: only an images list with files is supported")
    seen = set()
    for e in imgs:
        sc = e.get("scale", "1x")
        if set(e) - {"filename", "idiom", "scale"} or e.get("idiom", "universal") != "universal" or sc not in ("1x", "2x", "3x") or sc in seen:
            raise CarError(path, f"unsupported image set entry {e}: only universal images, one per scale, were compared with actool")
        seen.add(sc)
    out = []
    for e in imgs:
        w, h, rgba = W.read_png(path, e, path); g = W.Rgba(rgba); g.gray = W.is_gray(rgba); out.append((int(e.get("scale", "1x")[0]), e["filename"], w, h, g))
    return out

def load_colour(path):
    """A colour set -> [r, g, b, a]: one universal sRGB entry (what visioncar.load_colour measured for visionOS and the mixed oracle cars hold)."""
    c = W.load(os.path.join(path, "Contents.json")); cols = c.get("colors", [])
    bad = lambda why: CarError(path, f"unsupported colour set: {why}; one universal sRGB entry was compared with actool")
    if set(c) - {"colors", "info"} or len(cols) != 1 or set(cols[0]) - {"color", "idiom"} or cols[0].get("idiom", "universal") != "universal": raise bad("entry or attributes")
    col = cols[0]["color"]
    if col.get("color-space") != "srgb" or set(col) - {"color-space", "components"}: raise bad("colour space")
    try: comps = [float(col["components"][k]) for k in ("red", "green", "blue", "alpha")]
    except (KeyError, TypeError, ValueError): raise bad("components (red, green, blue, alpha as decimals)")
    if not all(0 <= x <= 1 for x in comps): raise bad("component outside 0 to 1")
    return comps

def load_levels(msdir, path):
    try: doc = json.load(open(os.path.join(msdir, "Contents.json")))
    except (OSError, ValueError) as e: raise CarError(msdir, f"mipmap set Contents.json is missing or not JSON ({e})")
    base, given, order = None, {}, []
    for lv in doc.get("levels", []):
        fn, label = lv.get("filename"), lv.get("mipmap-level")
        if not fn: continue
        try: w, h, rgba, lin, gray, rgba8, wide = png_decode(open(os.path.join(msdir, fn), "rb").read(), os.path.join(msdir, fn))
        except OSError: raise CarError(os.path.join(msdir, fn), "mip level file not found")
        if label == "base": base = (w, h, rgba, lin, fn, gray, rgba8, wide)
        elif isinstance(label, str) and label.startswith("mipmap-level-") and label[13:].isdigit() and int(label[13:]) >= 1: given[int(label[13:])] = (w, h, rgba, lin, fn, gray, rgba8, wide)
        elif isinstance(label, str) and label.isdigit(): continue  # 4.INIX-545, 11.INIX-599: actool 25098 and the Xcode 26.0 actool warn 'Unknown mipmap-level value "1"' and drop the level (probe m-levels, 5 platforms, both modes)
        else: raise CarError(msdir, f"unsupported mip level '{label}'")
    if base is None: raise CarError(msdir, "mipmap set without a base level")
    return base, given

def compile_catalogues(docs, mdt=None, platform="macosx"):
    """Return (Assets.car bytes or None, partial Info.plist dict). Raises CarError."""
    if np is None: raise CarError(docs[0] if docs else ".", "texture sets need python3 numpy (7.INIX-467)")
    if platform not in PLATFORMS: raise CarError(docs[0] if docs else ".", f"unsupported platform '{platform}'")
    pi = PLATFORMS[platform]; mdt = mdt or pi["mdt"]
    if W.XCODE == 27 and pi["meta"] == "watch": pi = dict(pi, tokens=IOS_TOKENS, classes=(0, 1, 2))  # 4.INIX-513: actool 25098 gives watchOS textures the graphics classes and the key format of iOS (noise--watchos: 96 renditions, were 32)
    sets, plain = load_sets(docs, platform)
    if not sets and not plain: return None, {}
    # the graphics class is part of the key format when a texture has classes (not for a linear pixel-format texture alone, which has none)
    has_class = any("pixel-format" not in e[1] and len(pi["classes"]) > 1 for _, entries, *_ in sets for e in entries)
    tokens = pi["tokens"] if has_class or 23 not in pi["tokens"] else tuple(t for t in pi["tokens"] if t != 23)
    if not sets: tokens = tuple(t for t in tokens if t != 9)  # 4.INIX-545, 11.INIX-599: a car of image sets and colour sets alone has no dimension2 in its key format (probe control-image, 5 platforms, Xcode 26.0 and 27.0)
    rend, facets, bmk = [], {}, {}
    for name, entries, interp, origin, path in sets:
        ident = W.name_hash(name)
        if ident in {f[2] for f in facets.values()}: raise CarError(path, "two assets share the CoreUI name identifier")
        facets[name] = (ELEMENT, None, ident)
        masks = {"dimension2": 0, "graphic_class": 0, "idiom": 0, "scale": 2}
        for idiom, e, ms in entries:
            base, given = load_levels(ms, path)
            pf_linear = "pixel-format" in e
            tex = Tex(interp, pf_linear, origin == "bottom-left", len(pi["classes"]) > 1 and (interp == "data" or pi["meta"] != "atv"))
            levels = build_levels(tex, base, given)
            if len(levels) > 15: raise CarError(path, "texture too large")
            opaque = all(base[2][i] == 255 for i in range(3, len(base[2]), 4))
            fmt = FMT_RGBA8_LINEAR if (interp == "data" or pf_linear) else FMT_RGBA8_SRGB
            for cls in (pi["classes"] if not pf_linear else (0,)):
                use_astc = cls == 2
                f = (FMT_ASTC_LINEAR if interp == "data" else FMT_ASTC_SRGB) if use_astc else fmt
                masks["graphic_class"] |= 1 << cls; masks["idiom"] |= 1 << idiom
                def key(part, dim):
                    d = {1: ELEMENT, 2: part, 9: dim, 12: 1, 15: idiom, 17: ident, 23: cls}
                    return struct.pack(f"<{len(tokens)}H", *[d.get(t, 0) for t in tokens])
                rend.append((key(PART_META, 0), csi_1007(name, base[0], base[1], 2 if interp == "color" else 0, opaque, rtxt(f, len(levels), ident, cls, idiom if 15 in tokens else 0))))
                for lv, (fname, w, h, pix) in enumerate(levels):
                    if use_astc: pix = astc.encode_image(pix, w, h); rowbytes = -(-w // 4) * 16
                    else: rowbytes = w * 4
                    rend.append((key(PART_DATA, lv), csi_1008(fname, w, h, rowbytes, mlec_level(pix, w, h, use_astc, 2 if pi["meta"] == "watch" and W.XCODE != 27 else 3), base[5])))  # 4.INIX-513: three chunks on watchOS too in mode 27 (CHUNK_WAYS of watchcar)
                masks["dimension2"] |= (1 << len(levels)) - 1
        bmk[ident] = masks
    for name, kind, path in plain:  # image sets and colour sets (7.INIX-467): the renditions of the other writers, one key format for all
        ident = W.name_hash(name)
        if ident in {f[2] for f in facets.values()}: raise CarError(path, "two assets share the CoreUI name identifier")
        part = PART_DATA if kind == "image" else PART_COLOUR; facets[name] = (ELEMENT_ASSET, part, ident); masks = {"dimension2": 1, "graphic_class": 1, "idiom": 1, "scale": 0}
        def key(scale, part=part):
            d = {1: ELEMENT_ASSET, 2: part, 12: scale, 17: ident}
            return struct.pack(f"<{len(tokens)}H", *[d.get(t, 0) for t in tokens])
        if kind == "image":
            for scale, fname, w, h, rgba in load_images(path):
                masks["scale"] |= 1 << scale; rend.append((key(scale), image_csi(fname, scale, w, h, rgba)))
        else: masks["scale"] = 2; rend.append((key(1), colour_csi(name, load_colour(path))))
        bmk[ident] = masks
    rend.sort(key=lambda t: t[0])
    hdr = bytearray(436); hdr[0:4] = b"RATC"; struct.pack_into("<IIII", hdr, 4, pi["coreui"], 17, 0, len(rend))
    meta = bytearray(1028); meta[0:4] = b"META"
    for off, st in ((260, mdt), (516, pi["meta"]), (772, pi["theme"])): meta[off:off + len(st)] = st.encode()
    W.stamp(hdr, meta, pi["coreui"], pi["car"], pi["author"], pi["theme"], pi["meta"] == "ios")
    struct.pack_into("<III", hdr, 424, *pi["tail"])
    fl = sorted(((W.file_spelling(n), f) for n, f in facets.items()), key=lambda t: t[0].encode())
    ios_plain = bool(plain) and pi["meta"] != "macosx"  # the iOS, watchOS, tvOS and visionOS cars with image sets or colour sets hold the appearance table (UIAppearanceAny), the macOS ones do not
    B = [("CARHEADER", bytes(hdr)), ("RENDITIONS", None), (None, None), ("FACETKEYS", None), (None, None)] + ([("APPEARANCEKEYS", None), (None, None)] if ios_plain else [])
    nxt = len(B) + 1
    def pairs(items):
        nonlocal nxt
        out = []
        for k, v in items: out.append((nxt + 1, nxt)); B.append((None, k)); B.append((None, v)); nxt += 2
        return out
    appear = [(b"UIAppearanceAny", struct.pack("<H", 0))] if ios_plain else []
    ap_e = pairs(appear)
    fc_e = pairs([(n.encode(), facet_value(f)) for n, f in fl])
    B.append(("KEYFORMAT", b"tmfk" + struct.pack("<II", 0, len(tokens)) + b"".join(struct.pack("<I", t) for t in tokens))); nxt += 1
    rn_e = pairs(rend); B.append(("EXTENDED_METADATA", bytes(meta)))
    rend_keys = [k for k, _ in rend]; fkeys = [n.encode() for n, _ in fl]; fixed = len({len(k) for k in fkeys}) == 1  # equal length facet names are stored like fixed length keys
    B[1] = ("RENDITIONS", W.tree(3, 4096, len(rend_keys), 0, len(rend_keys[0]))); B[2] = (None, W.leaf(rn_e, 4096, rend_keys))
    B[3] = ("FACETKEYS", W.tree(5, 4096, len(fl), 0, len(fkeys[0]) if fixed else 0xFFFFFFFF)); B[4] = (None, W.leaf(fc_e, 4096, fkeys if fixed else None))
    if ios_plain: B[5] = ("APPEARANCEKEYS", W.tree(7, 4096, 1, 0, len(appear[0][0]))); B[6] = (None, W.leaf(ap_e, 4096, [appear[0][0]]))
    hi = len(B) + 1; B.append(("BITMAPKEYS", None)); B.append((None, None)); ents = []
    for ident, m in sorted(bmk.items()):
        vals = {7: 0xFFFFFFFF, 13: 1, 12: m["scale"], 15: m["idiom"], 16: 1, 9: m["dimension2"], 23: m["graphic_class"], 17: 0xFFFFFFFF, 1: 0xFFFFFFFF, 2: 0xFFFFFFFF, 3: 1, 11: 1}
        B.append((None, struct.pack("<4I", 1, 0, 4 * len(tokens) + 4, len(tokens)) + b"".join(struct.pack("<I", vals[t]) for t in tokens))); ents.append((len(B), ident))
    B[hi - 1] = ("BITMAPKEYS", W.tree(hi + 1, 1024, len(bmk), 1, 0)); B[hi] = (None, W.leaf(ents, 1024))
    return W.bom(B), {}

def facet_value(f):
    """texture facets hold element and identifier, image and colour facets also the part"""
    attrs = [(1, f[0])] + ([(2, f[1])] if f[1] else []) + [(17, f[2])]
    return struct.pack("<HHH", 0, 0, len(attrs)) + b"".join(struct.pack("<HH", a, v) for a, v in attrs)

def image_csi(fname, scale, w, h, rgba):
    """Layout 12 image rendition. watchcar.mlec keeps images of up to 256 pixel bytes raw; actool does not for an image set (7.INIX-467, the 8 by 8 image of mixed--*): it takes the smallest of the deepmap2
    forms, and when none is smaller than the pixels it stores them in the uncompressed form `1 1 10 4`. shortcut: measured on one 8 by 8 noise image; grey images stay on watchcar.bitmap_csi."""
    c = W.bitmap_csi(fname, 16, w, h, scale * 100, rgba, rgba.gray)
    pix, stride = W.pixels_bgra(rgba, w, h)
    if rgba.gray or len(pix) > 256: return c
    rows = [pix[y * stride:y * stride + 4 * w] for y in range(h)]; opaque = rgba[3::4].count(255) == w * h
    body = b"dmp2" + bytes((1, 1, 10, 4)) + struct.pack("<HH", w, h) + b"".join(rows)
    stored = b"MLEC" + struct.pack("<III", 2 if opaque else 0, 11, 16 + len(body)) + struct.pack("<IIII", 1, 4, len(body), 0) + body
    data = min([x for x in (W.deepmap2(rows, w, h, opaque), W.raw_dm2(rows, w, h, opaque), stored) if x], key=len)  # a tie goes to the first form
    tl, = struct.unpack("<I", c[168:172]); out = bytearray(c[:184 + tl] + data); struct.pack_into("<I", out, 180, len(data)); return bytes(out)

def colour_csi(name, comps):
    """Layout 1009 colour (sRGB, rounded to float32 and stored as doubles as actool does); equal to actool's rendition byte for byte."""
    return W.csi(1009, name, 0, 0, 0, 0, b"", W.tlv(1004, struct.pack("<II", 0, 0)) + W.tlv(1006, struct.pack("<I", 1)), b"RLOC" + struct.pack("<III4d", 1, 1, 4, *struct.unpack("<4f", struct.pack("<4f", *comps))))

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
        # refusals: other asset types in the same catalogue, unknown keys, unsupported properties
        for body, why in (({"properties": {"interpretation": "hdr"}}, "interpretation"), ({"properties": {"mipmaps": "x"}}, "property"), ({"textures": [{"idiom": "universal", "filename": "A.mipmapset", "x": 1}]}, "entry key")):
            d = os.path.join(work, "neg.xcassets"); shutil.rmtree(d, ignore_errors=True); os.makedirs(os.path.join(d, "A.textureset", "A.mipmapset"))
            doc = {"info": {"version": 1, "author": "xcode"}, "textures": [{"idiom": "universal", "filename": "A.mipmapset"}]}; doc.update(body); json.dump(doc, open(os.path.join(d, "A.textureset", "Contents.json"), "w"))
            try: compile_catalogues([d], None, "macosx")
            except CarError as e: assert why in str(e), e
            else: raise AssertionError(why)
        d = os.path.join(work, "neg.xcassets"); shutil.rmtree(d); os.makedirs(os.path.join(d, "A.appiconset"))
        try: compile_catalogues([d], None, "macosx")
        except CarError as e: assert "unsupported asset type '.appiconset'" in str(e)
        else: raise AssertionError("appiconset")
        # the sample phase never leaves the image and the weights sum to one
        for n_src, n_dst in ((100, 50), (75, 37), (33, 16), (7, 3), (1, 1)):
            for mode in ("x", "y"):
                for t in Resampler.taps(n_src, n_dst, mode): assert abs(sum(w for _, w in t) - 1) < 1e-5 and all(0 <= q < n_src for q, _ in t)
        print("ok")
    finally: shutil.rmtree(work, ignore_errors=True)

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
