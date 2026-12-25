"""The two icon files actool writes beside Assets.car for a single-size iOS app icon (4.INIX-635): AppIcon60x60@2x.png (120 px) and AppIcon76x76@2x~ipad.png (152 px),
scaled from the 1024 px image and listed in CFBundleIconFiles.

Measured on Xcode 26.0 (docs/research/inix-635-icon-scaling.md; probe harness scripts/assets/cg635, runs 41525597245 and 41525809658): ibtoold draws the 1024 image into an
8-bit premultiplied sRGB CGBitmapContext of the target size with kCGInterpolationHigh (IBCreateCGImageOfPointSizeWithCommands). That resampler, as reproduced here:
  * the colour is premultiplied, (c * a + 127) // 255, and the four channels are filtered alike;
  * separable, the rows first, then the columns of the 8-bit intermediate; the mapping is align-corners, centre c = j * (N - 1) / (n - 1);
  * the kernel is Lanczos-2, sinc(x) sinc(x / 2) with x = (q - c) / scale, over |x| < 2; the tap q = floor(c + 0.5) takes the value 1 in place of the kernel; the weights are
    normalised, rounded to Q14 (floor(w * 16384 + 0.5)) and the centre tap takes the remainder so they sum to 16384; taps outside the image are clamped to the edge pixel;
  * each pass is (sum + 8192) >> 14, clamped to 0..255; after the second pass the alpha is raised to the largest of the premultiplied colours (the filter overshoots at an edge, and a colour above its
    alpha is no colour); the colour is un-premultiplied, min(255, (p * 255 + a // 2) // a), and is 0 where a = 0.
The PNG is written as icnscat.png_libpng writes ImageIO's (libpng filter choice, zlib level 1, 16384-byte IDAT chunks) with the eXIf of actool's loose icons (ColorSpace, width, height).
Byte-equal to actool on every loose icon of the corpus: examples/asset-oracle{,-xcode27}/c569/n_* and the i01 to i09 runs of 4.INIX-608 (selftest_608.py), Xcode 26 and 27 alike.
mo-u65lcr: every PNG form goes the same way: grey, RGB, palette, tRNS, Adam7 and 16 bits. A 16-bit sample is rounded, (v + 128) // 257, also where Assets.car has the dithered one. 16 forms with ramps, hard edges and translucent
parts were compared with actool 25098 (make_unified_digests.py, kind icon): the two files have the same bytes.
"""
import hashlib, os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

SIZES = ((120, "60x60@2x.png"), (152, "76x76@2x~ipad.png"))
SOURCE = 1024
# sha256 of the int64 little-endian Q14 weight matrices for 1024 -> 120 and 1024 -> 152: a libm whose sin rounds a weight the other way is refused, not trusted
WEIGHTS_SHA = {120: "d37c49dafef410f734644c49c7e97d4841e6f9ae2b40a5395ad1c600f25412a6", 152: "c59fb3625e77d2b61270aed90d1d77cda0ea98af80263e0f38924956f4c21b13"}


class ScaleError(Exception):
    pass


def _np():
    try: import numpy
    except ImportError:
        p = os.environ.get("INIX_PYDEPS")
        if p and p not in sys.path: sys.path.append(p)
        try: import numpy
        except ImportError: raise ScaleError("scaling the iOS app icon to its 120 and 152 px files needs numpy (INIX_PYDEPS, scripts/ci/numpy-requirements.txt)")
    return numpy


def weights(np, n, N=SOURCE):
    s = (N - 1) / (n - 1); m = np.zeros((n, N), np.int64)
    for j in range(n):
        c = j * s; q = np.arange(int(np.floor(c - 2 * s)), int(np.ceil(c + 2 * s)) + 1); x = (q - c) / s; keep = np.abs(x) < 2; q, x = q[keep], x[keep]
        k = np.sinc(x) * np.sinc(x / 2); centre = q == int(np.floor(c + 0.5)); k[centre] = 1.0; k = k / k.sum()
        iw = np.floor(k * 16384 + 0.5).astype(np.int64); iw[centre] += 16384 - iw.sum()
        for qq, v in zip(q, iw): m[j, min(max(int(qq), 0), N - 1)] += v
    return m


def _pass(np, m, a):
    """a: (rows, N, 4) -> (rows, n, 4). Float64 products and sums of these integers are exact (below 2**53)."""
    acc = np.einsum("jx,yxc->yjc", m.astype(np.float64), a.astype(np.float64), optimize=True)
    return np.clip(np.floor((acc + 8192) / 16384), 0, 255).astype(np.int64)


def exif(w, h):
    return b"MM\0*\0\0\0\x08\0\x01\x87i\0\x04\0\0\0\x01\0\0\0\x1a\0\0\0\0\0\x03\xa0\x01\0\x03\0\0\0\x01\0\x01\0\0\xa0\x02\0\x04\0\0\0\x01" + struct.pack(">I", w) + b"\xa0\x03\0\x04\0\0\0\x01" + struct.pack(">I", h) + b"\0\0\0\0"


def scaled(rgba, n, np=None):
    """1024 x 1024 straight RGBA bytes -> n x n straight RGBA bytes as actool draws them."""
    np = np or _np()
    m = weights(np, n); d = hashlib.sha256(m.astype("<i8").tobytes()).hexdigest()
    if d != WEIGHTS_SHA[n]: raise ScaleError(f"the {n} px weights computed here (sha256 {d}) are not the measured ones; refusing rather than writing other pixels")
    s = np.frombuffer(bytes(rgba), np.uint8).reshape(SOURCE, SOURCE, 4).astype(np.int64); a = s[..., 3:]
    p = np.concatenate([(s[..., :3] * a + 127) // 255, a], 2)
    o = _pass(np, m, np.swapaxes(_pass(np, m, p), 0, 1))  # rows, then columns (the swap makes the second pass act on the columns; its result is transposed back below)
    o = np.swapaxes(o, 0, 1); a = o.max(axis=2, keepdims=True)
    rgb = np.where(a > 0, np.minimum(255, (o[..., :3] * 255 + a // 2) // np.maximum(a, 1)), 0)
    return np.concatenate([rgb, a], 2).astype(np.uint8).tobytes()


def loose_files(name, png, path="png"):
    """name: the app icon set name; png: the bytes of its 1024 px image -> {file name: PNG bytes}."""
    import icnscat, unicar
    np = _np(); w, h, px = unicar.png_pixels(png, path); out = {}
    if (w, h) != (SOURCE, SOURCE): raise ScaleError(f"{path}: the 120 and 152 px icon files are scaled from a {SOURCE} px image, this one has {w}x{h} pixels")
    if px.deep:  # 16 bits: rounded, not dithered as in the car
        v, ch = px.deep; v = (np.array(v, np.int64).reshape(-1, ch) + 128) // 257; px = np.concatenate([v[:, :3] if ch > 2 else v[:, :1].repeat(3, 1), v[:, -1:] if ch in (2, 4) else np.full((len(v), 1), 255)], 1).astype(np.uint8).tobytes()
    for n, suffix in SIZES:
        small = scaled(px, n, np); rows = [small[y * n * 4:(y + 1) * n * 4] for y in range(n)]
        out[name + suffix] = icnscat.png_libpng(n, n, rows, exif(n, n))
    return out
