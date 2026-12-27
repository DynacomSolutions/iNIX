#!/usr/bin/env python3 -I
"""AppIcon.icns of a native macOS app (4.INIX-608): what `actool --platform macosx --target-device mac --app-icon NAME` writes next to Assets.car for a 10-size mac icon set.

The encoders and the file are those of icnscat.py (10.INIX-544): entries ic13 (128 pt at 2x), ic11 (16 pt at 2x), ic04 (16 pt at 1x, `ARGB` run-length planes) and ic07 (128 pt at 1x), in that order.
Unlike the Catalyst file nothing is scaled or drawn into a template: each entry holds the pixels of the mac icon of its slot (examples/asset-fixtures-608 m01, m02; vm_608.sh on Xcode 26.0 and 27.0),
after an 8-bit premultiply and unpremultiply (both rounded): translucent pixels move by a few levels, opaque ones keep their values, fully transparent ones become 0.

11.INIX-569 (examples/asset-oracle{,-xcode27}/c569 m_*, the same icns from actool in Xcode 26.0 and 27.0): the ic04 payload is the `ARGB` stream cut after its first 1024 bytes of
run-length data (1028 bytes in all; a noisy 16 px icon runs a few bytes longer and loses its tail); a 16-bit PNG becomes 8-bit as (v + 128) // 257 per channel; a PNG with only gAMA 1.0 (100000,
linear) has its colour channels mapped by GAMA_LINEAR, measured for all 256 levels (c569 m_gama; close to the sRGB encode but not equal to any rounding of it). Other colour chunks are
checked as for the car (watchcar.colour_check); the interlaced or 1, 2 and 4-bit forms are refused. 10.INIX-696 (c696, Xcode 26 and 27) adds the unscaled 16-bit grey,
grey-alpha and RGB forms, tRNS on grey and RGB and gAMA 1.0 on every 8-bit form (decode_mac_png); Row 10.395 adds unscaled 16-bit RGB and RGBA with gAMA 1.0 alone.
"""
import concurrent.futures, os, struct, sys, zlib
from bisect import bisect_right
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import icnscat
from icnscat import IcnsError


def through_premultiply(row):
    out = bytearray(row)
    for i in range(0, len(out), 4):
        a = out[i + 3]
        if a == 255: continue
        for k in range(3): out[i + k] = min(255, ((out[i + k] * a * 2 + 255) // 510 * 510 + a) // (2 * a)) if a else 0
    return bytes(out)


GAMA_LINEAR = bytes((0,13,22,28,34,38,42,46,50,53,56,59,61,64,66,69,71,73,75,77,79,81,83,85,87,88,90,92,93,95,96,98,99,101,102,104,105,106,108,109,110,112,113,114,115,117,118,119,120,121,122,124,125,126,127,128,129,130,131,132,133,134,135,136,137,138,139,140,141,142,143,144,145,146,147,148,148,149,150,151,152,153,154,155,155,156,157,158,159,159,160,161,162,163,163,164,165,166,167,167,168,169,170,170,171,172,173,173,174,175,175,176,177,178,178,179,180,180,181,182,183,183,184,185,185,186,187,187,188,189,189,190,190,191,192,192,193,194,194,195,196,196,197,197,198,199,199,200,200,201,202,202,203,203,204,205,205,206,206,207,207,208,209,209,210,210,211,211,212,213,213,214,214,215,215,216,216,217,218,218,219,219,220,220,221,221,222,222,223,223,224,224,225,225,226,227,227,228,228,229,229,230,230,231,231,232,232,233,233,234,234,235,235,236,236,237,237,238,238,239,239,239,240,240,241,241,242,242,243,243,244,244,245,245,246,246,246,247,247,248,248,249,249,250,250,251,251,251,252,252,253,253,254,254,255,255))
ARGB_CUT = 4 + 1024
SCALE_WORKERS = 2  # 13.INIX-905: threads for the scaled entries of one icon set (compile_catalogues)


# First 16-bit linear sample for each 8-bit sRGB code from 1 to 255.
# Measured from the unscaled RGB ic13 of f_rgb16_g on Xcode 26 and 27.
GAMA_LINEAR_16_THRESHOLDS = (
    10, 30, 50, 70, 90, 110, 130, 150, 170, 189, 209, 230,
    253, 276, 301, 327, 354, 382, 412, 443, 475, 509, 544, 580,
    618, 657, 698, 740, 783, 828, 875, 923, 972, 1023, 1075, 1129,
    1185, 1242, 1300, 1360, 1422, 1486, 1551, 1617, 1685, 1755, 1827, 1900,
    1975, 2052, 2130, 2210, 2292, 2376, 2461, 2548, 2637, 2727, 2820, 2914,
    3010, 3108, 3207, 3309, 3412, 3518, 3625, 3734, 3844, 3957, 4072, 4188,
    4307, 4427, 4550, 4674, 4800, 4928, 5059, 5191, 5325, 5461, 5599, 5740,
    5882, 6026, 6173, 6321, 6471, 6624, 6778, 6935, 7094, 7255, 7418, 7583,
    7750, 7919, 8091, 8265, 8440, 8618, 8798, 8981, 9165, 9352, 9541, 9732,
    9925, 10121, 10318, 10518, 10720, 10925, 11132, 11341, 11552, 11765, 11981, 12199,
    12420, 12643, 12868, 13095, 13325, 13557, 13791, 14028, 14267, 14508, 14752, 14998,
    15247, 15498, 15751, 16007, 16265, 16525, 16788, 17053, 17321, 17592, 17864, 18139,
    18417, 18697, 18980, 19264, 19552, 19842, 20134, 20429, 20727, 21027, 21329, 21634,
    21942, 22252, 22564, 22880, 23197, 23518, 23840, 24166, 24494, 24824, 25158, 25493,
    25832, 26173, 26516, 26862, 27211, 27563, 27917, 28273, 28633, 28995, 29359, 29727,
    30097, 30469, 30845, 31223, 31603, 31987, 32373, 32762, 33153, 33547, 33944, 34344,
    34747, 35152, 35560, 35970, 36384, 36800, 37219, 37640, 38065, 38492, 38922, 39355,
    39790, 40229, 40670, 41114, 41561, 42011, 42463, 42918, 43377, 43837, 44301, 44768,
    45238, 45710, 46185, 46663, 47144, 47628, 48115, 48605, 49097, 49593, 50091, 50592,
    51096, 51604, 52114, 52627, 53142, 53661, 54183, 54708, 55235, 55766, 56300, 56836,
    57376, 57918, 58464, 59012, 59564, 60118, 60675, 61236, 61799, 62366, 62935, 63508,
    64083, 64662, 65244,
)


def _gamma16_row(row):
    rgba = bytearray()
    for i in range(0, len(row), 4):
        rgba.extend(bisect_right(GAMA_LINEAR_16_THRESHOLDS, sample) for sample in row[i:i + 3])
        rgba.append((row[i + 3] + 128) // 257)
    return bytes(rgba)


def unfilter(raw, h, stride, bpp):
    out, prev = bytearray(), bytearray(stride)
    for y in range(h):
        f = raw[y * (stride + 1)]; row = bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for i in range(stride):
            a = row[i - bpp] if i >= bpp else 0; b = prev[i]; c = prev[i - bpp] if i >= bpp else 0
            if f == 1: row[i] = (row[i] + a) & 255
            elif f == 2: row[i] = (row[i] + b) & 255
            elif f == 3: row[i] = (row[i] + (a + b) // 2) & 255
            elif f == 4:
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                row[i] = (row[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
            elif f: raise ValueError(f"PNG filter {f}")
        out += row; prev = row
    return bytes(out)


PNG_CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
PNG_DEPTHS = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}
PNG_SINGLE_CHUNKS = {b"IHDR", b"gAMA", b"PLTE", b"tRNS"}


def _png_chunks(png, any_form=False):
    """Check PNG chunks for the mac icon reader and planner. any_form: also the interlaced forms and those of 1, 2 and 4 bits."""
    if png[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG file")
    p, chunks, idat, idat_done = 8, {}, [], False
    while p < len(png):
        if p + 12 > len(png):
            raise ValueError("truncated PNG chunk")
        size, kind = struct.unpack_from(">I4s", png, p)
        end = p + 8 + size
        name = kind.decode("latin1")
        if end + 4 > len(png):
            raise ValueError(f"truncated PNG {name} chunk")
        crc, = struct.unpack_from(">I", png, end)
        if zlib.crc32(png[p + 4:end]) != crc:
            raise ValueError(f"invalid CRC for PNG {name} chunk")
        if p == 8 and kind != b"IHDR":
            raise ValueError("PNG must start with IHDR")
        if kind in PNG_SINGLE_CHUNKS and kind in chunks:
            raise ValueError(f"duplicate PNG {name} chunk")
        if kind in (b"gAMA", b"PLTE", b"tRNS") and idat:
            raise ValueError(f"PNG {name} chunk after IDAT")
        if kind == b"PLTE" and b"tRNS" in chunks:
            raise ValueError("PNG tRNS chunk before PLTE")
        if kind == b"IDAT" and idat_done:
            raise ValueError("non-contiguous PNG IDAT chunk")
        body = png[p + 8:end]
        if kind == b"IDAT":
            idat.append(body)
        else:
            if idat:
                idat_done = True
            chunks.setdefault(kind, body)
        p = end + 4
        if kind == b"IEND":
            if size or p != len(png):
                raise ValueError("invalid PNG IEND chunk")
            break

    if len(chunks.get(b"IHDR", b"")) != 13:
        raise ValueError("missing or invalid PNG IHDR chunk")
    if not idat or b"IEND" not in chunks:
        raise ValueError("PNG has no IDAT or IEND")
    header = struct.unpack(">IIBBBBB", chunks[b"IHDR"])
    w, h, depth, ctype, compression, filtering, interlace = header
    if not (0 < w <= 0x7fffffff and 0 < h <= 0x7fffffff):
        raise ValueError("invalid PNG dimensions")
    if depth not in (PNG_DEPTHS.get(ctype, ()) if any_form else (8,) if ctype == 3 else (8, 16)) or ctype not in PNG_CHANNELS or interlace > any_form:
        raise ValueError(f"unsupported PNG (bit depth {depth}, colour type {ctype}, interlace {interlace})")
    if compression or filtering:
        raise ValueError("unsupported PNG compression or filtering method")
    if b"gAMA" in chunks and (len(chunks[b"gAMA"]) != 4 or chunks[b"gAMA"] == b"\0" * 4):
        raise ValueError("invalid PNG gAMA chunk")
    if b"cHRM" in chunks and len(chunks[b"cHRM"]) != 32:
        raise ValueError("invalid PNG cHRM chunk")
    palette = chunks.get(b"PLTE", b"")
    if b"PLTE" in chunks:
        if ctype in (0, 4):
            raise ValueError(f"PLTE in a PNG of colour type {ctype}")
        if not palette or len(palette) > 768 or len(palette) % 3:
            raise ValueError("invalid PNG PLTE chunk")
    elif ctype == 3:
        raise ValueError("missing PNG PLTE chunk")
    if b"tRNS" in chunks:
        trns = chunks[b"tRNS"]
        if ctype == 3:
            if not 0 < len(trns) <= len(palette) // 3:
                raise ValueError("invalid PNG palette tRNS length")
        elif ctype in (0, 2):
            if len(trns) != 2 * PNG_CHANNELS[ctype]:
                raise ValueError(f"invalid PNG tRNS length for colour type {ctype}")
        else:
            raise ValueError(f"tRNS in a PNG of colour type {ctype}")
    return header, chunks, idat


def _linear_gamma(chunks):
    return chunks.get(b"gAMA") == struct.pack(">I", 100000) and not {b"sRGB", b"iCCP", b"cHRM"} & chunks.keys()


def _rgba_samples(header, chunks, idat):
    """10.INIX-696: (width, height, max sample, [RGBA samples per row]) of a grey, grey-alpha, RGB or RGBA PNG at 8 or 16 bits, a tRNS colour giving alpha 0
    (else the maximum). Palette PNGs are left to icnscat.decode_png."""
    w, h, depth, ctype, *_ = header
    if w <= 0 or h <= 0 or w * h > icnscat.W.MAX_PIXELS:
        raise ValueError(f"PNG image {w}x{h} exceeds pixel limit")
    nch = PNG_CHANNELS[ctype]
    bpp = nch * depth // 8
    stride = w * bpp
    data = icnscat.W.zlib_decompress(b"".join(idat), max_bytes=h * (stride + 1) + 1, path="png")
    if len(data) != h * (stride + 1):
        raise ValueError("PNG data has the wrong length")
    raw = unfilter(data, h, stride, bpp)
    mx = (1 << depth) - 1
    v = list(raw) if depth == 8 else list(struct.unpack(f">{len(raw) // 2}H", raw))
    key = None
    if b"tRNS" in chunks:
        # PNG stores each key sample in 16 bits. Ignore bits above the bit depth.
        key = tuple(sample & mx for sample in struct.unpack(f">{nch}H", chunks[b"tRNS"]))
    rows = []
    for y in range(h):
        r = v[y * w * nch:(y + 1) * w * nch]; out = []
        for x in range(w):
            px = r[x * nch:(x + 1) * nch]
            c = px[:1] * 3 if ctype in (0, 4) else px[:3]
            a = px[-1] if ctype in (4, 6) else (0 if key is not None and tuple(px[:len(key)]) == key else mx)
            out += c + [a]
        rows.append(out)
    return w, h, mx, rows


def _turned(png, w, h, rows, n=4):
    """(width, height, rows of n items per pixel) with the orientation of the file applied: actool turns the picture for the icns, and keeps the pixels and the orientation apart in the car (mo-u65lcr)."""
    o = icnscat.W.orientation(png)
    if o == 1: return w, h, rows
    px = [[r[i:i + n] for i in range(0, n * w, n)] for r in rows]
    if o > 4: px = [list(c) for c in zip(*px)]; w, h = h, w  # 5 to 8 swap the axes first
    if o in (2, 3, 6, 7): px = [r[::-1] for r in px]
    if o in (3, 4, 7, 8): px = px[::-1]
    join = (lambda r: b"".join(r)) if isinstance(rows[0], (bytes, bytearray)) else (lambda r: [v for p in r for v in p]); return w, h, [join(r) for r in px]


def decode_mac_png(png):
    """(width, height, RGBA rows) as actool reads a mac icon PNG for the icns: icnscat.decode_png, plus the 16-bit and gAMA 1.0 forms (module docstring).
    10.INIX-696 (c696 f_*, ic13 unscaled, Xcode 26 and 27): 16-bit grey, grey-alpha and RGB become 8-bit as (v + 128) // 257 too; a tRNS colour on grey or RGB
    (8 or 16-bit) gives alpha 0; gAMA 1.0 alone maps the colour through the measured table for the sample depth."""
    header, ch, idat = _png_chunks(png, True)
    w, h, depth, ctype, *_, interlace = header
    linear = _linear_gamma(ch)
    if interlace or depth < 8:  # mo-u65lcr (nx-a, nx-b, nx-c): the pixels are those of the plain forms
        if linear: raise ValueError(f"unsupported PNG (bit depth {depth}, colour type {ctype}, interlace {interlace}) with gAMA 1.0")
        import unicar
        w, h, px = unicar.png_pixels(png, "png")
        if px.deep: v, n = px.deep; v = [(x + 128) // 257 for x in v]; px = bytes(x for i in range(0, len(v), n) for x in ((v[i:i + 3] if n > 2 else v[i:i + 1] * 3) + (v[i + n - 1:i + n] if n in (2, 4) else [255])))
        return _turned(png, w, h, [bytes(px[y * w * 4:(y + 1) * w * 4]) for y in range(h)])
    icnscat.W.colour_check(png, "png", allow_linear_gamma=linear)
    if linear and ((depth == 16 and ctype not in (2, 6)) or (b"tRNS" in ch and ctype in (0, 2))):
        raise ValueError(f"PNG with gAMA 1.0 at bit depth {depth}, colour type {ctype}{' with tRNS' if b'tRNS' in ch else ''}: "
                         "its unscaled entry needs an actool capture (10.395)")
    if depth == 16 or (b"tRNS" in ch and ctype in (0, 2)):
        w, h, mx, rows = _rgba_samples(header, ch, idat)
        if linear and depth == 16:
            return _turned(png, w, h, [_gamma16_row(r) for r in rows])
        rows = [bytes(((v + 128) // 257 if mx == 65535 else v) for v in r) for r in rows]
    else:
        w, h, rows = icnscat.decode_png(png)
    if linear: rows = [bytes(GAMA_LINEAR[x] if i % 4 != 3 else x for i, x in enumerate(r)) for r in rows]
    return _turned(png, w, h, rows)


MAC_SLOTS = ((16, 1), (16, 2), (32, 1), (32, 2), (128, 1), (128, 2), (256, 1), (256, 2), (512, 1), (512, 2))
SCALE_MAX = 1024  # 10.INIX-672: the largest source actool's scaled entries were reproduced from (Core Image Lanczos 2x stages, chained; module ciscale_669)
# 10.INIX-696: chains of 3 to 6 stages from 1024 too, with the per-stage y offset of ciscale_669.y_offset (INIX-672 refused them: c672 v_only1024_2 ic07 left
# 2 channels outside the error bound with one offset for every chain length).


def _png_head(folder, fn):
    """(width, height, bit depth, gAMA 1.0 alone, colour type, tRNS present)."""
    header, chunks, _ = _png_chunks(icnscat.W.read_file(folder, fn), True)
    w, h, depth, ctype, *_, interlace = header
    return w, h, depth, _linear_gamma(chunks) or bool(interlace) and "interlaced", ctype, b"tRNS" in chunks


# 10.INIX-683 (c683, Xcode 26 and 27): the source forms whose decode before the scale was matched with actool: (colour type, tRNS, bit depth, gAMA 1.0 alone)
# -> decode mode and the largest source in pixels compared. Modes: "table" (the 12-bit table of an 8-bit RGBA source), "exact" (the sRGB curve on v/255),
# "deep" (the sRGB curve on v/65535) and "linear" (v/255 or v/65535, no curve). 10.INIX-696: "exact" takes Core Image's measured 8-bit curve
# (ciscale_669.CURVE8_STEPS); "rgb" is the exact curve of an RGB source, and "deep" the 16-bit one, known only within ciscale_669.CURVE_EPS, so a value that
# close to a half boundary leaves its pixels uncertain. 10.INIX-696 (c696 f_*, s_*, c_*, Xcode 26 and 27) adds 16-bit grey, grey-alpha
# and RGB and tRNS on 16-bit grey and RGB (deep), tRNS on 8-bit grey (exact) and RGB (table, as RGBA), and gAMA 1.0 on grey-alpha, palette with tRNS and
# 16-bit RGBA (linear). gAMA 1.0 on an opaque source (grey, RGB, palette without tRNS) fits no decode tried (c696 f_rgb_g, f_grey_g, f_pal_g, f_rgb16_g) and is
# refused, as is every form not listed. 10.INIX-718: an RGB source takes Core Image's 8-bit curve too ("exact"; c683 f_rgb, c_rgb, c672 v_only1024_rgb and
# c569 m_only1024 byte-equal on Xcode 26 and 27 with no curve bound), so "rgb" is no longer used; "deep" takes Core Image's measured 16-bit curve
# (ciscale_669.curve16, round 8 identity renders), exact, so 16-bit sources go up to SCALE_MAX (c696 s_*16, c_*16 refused only for 8-bit write ties).
SCALE_FORMS = {(6, False, 8, False): ("table", SCALE_MAX), (2, False, 8, False): ("exact", SCALE_MAX), (0, False, 8, False): ("exact", SCALE_MAX),
               (4, False, 8, False): ("exact", SCALE_MAX), (3, False, 8, False): ("exact", SCALE_MAX), (3, True, 8, False): ("table", SCALE_MAX),
               (0, True, 8, False): ("exact", 512), (2, True, 8, False): ("table", SCALE_MAX),
               (6, False, 16, False): ("deep", SCALE_MAX), (0, False, 16, False): ("deep", SCALE_MAX), (4, False, 16, False): ("deep", SCALE_MAX), (2, False, 16, False): ("deep", SCALE_MAX),
               (0, True, 16, False): ("deep", SCALE_MAX), (2, True, 16, False): ("deep", SCALE_MAX),
               (6, False, 8, True): ("linear", SCALE_MAX), (4, False, 8, True): ("linear", 256), (3, True, 8, True): ("linear", 256), (6, False, 16, True): ("linear", 256)}


def _source(folder, fn):
    """(the premultiplied linear half image Core Image scales for a mac icon PNG of a SCALE_FORMS form, its error bound) (10.INIX-683, 10.INIX-696)."""
    import numpy as np, ciscale_669
    png = icnscat.W.read_file(folder, fn)
    header, chunks, idat = _png_chunks(png)
    w, h, depth, ctype, *_ = header
    linear = _linear_gamma(chunks)
    form = SCALE_FORMS.get((ctype, b"tRNS" in chunks, depth, linear))
    if not form:
        raise ValueError("no verified actool scaling rule for this form")
    if w > form[1] or h > form[1]:
        raise ValueError(f"source size {w}x{h} exceeds verified limit {form[1]} for this form")
    mode = form[0]
    if mode in ("table", "exact", "rgb"):
        w, h, rows = decode_mac_png(png)  # 8-bit, not gAMA 1.0: the RGBA rows, tRNS applied
        return ciscale_669.decode(np.frombuffer(b"".join(rows), np.uint8).reshape(h, w, 4), mode != "table", bound=True, ci_curve=mode == "exact")
    icnscat.W.colour_check(png, "png", allow_linear_gamma=linear)
    if ctype == 3:  # palette with tRNS and gAMA 1.0: the palette samples, linear
        w, h, rows = _turned(png, *icnscat.decode_png(png)); k = np.frombuffer(b"".join(rows), np.uint8).reshape(h, w, 4) / 255
    else:
        w, h, mx, rows = _rgba_samples(header, chunks, idat); w, h, rows = _turned(png, w, h, rows); k = np.array(rows, np.float64).reshape(h, w, 4) / mx
    if mode == "deep":  # 10.INIX-718: Core Image's measured 16-bit curve (ciscale_669.curve16); CURVE_EPS bounds cross-macOS-version f32 drift (< 2^-20)
        return ciscale_669.decode_exact(ciscale_669.curve16()[np.array(rows, np.int64).reshape(h, w, 4)[..., :3]], k[..., 3], bound=True, eps=ciscale_669.CURVE_EPS)
    return ciscale_669.decode_exact(k[..., :3], k[..., 3], bound=True)


def sizes(folder):
    """({(points, scale)} of the icons of the right size, [(points, scale, file, width, height)] of the others, {(points, scale): (file, _png_head)}) of a mac app icon set."""
    imgs = icnscat.icon_entries(folder)
    present, wrong, files = set(), [], {}
    for e in imgs:
        if e.get("idiom") != "mac" or not e.get("filename"): continue
        try: pt, sc = int(e["size"].split("x")[0]), int(e["scale"][0])
        except (KeyError, ValueError, IndexError): continue
        try:
            head = _png_head(folder, e["filename"])
        except (OSError, ValueError, icnscat.W.CarError) as exc:
            raise IcnsError(folder, f"image '{e['filename']}': {exc}") from exc
        files[(pt, sc)] = (e["filename"], head)
        if head[:2] == (pt * sc, pt * sc): present.add((pt, sc))
        else: wrong.append((pt, sc, e["filename"], head[0], head[1]))
    return present, wrong, files


def _source_slot(present, pt, sc):
    """The slot actool scales from for a missing (or wrong-size) slot, or None. Mirrors ciscale_669.source_slot without importing numpy (mo-c8kw1s)."""
    at = lambda s: sorted(p for p, q in present if q == s)
    for p in at(sc):
        if p > pt: return p, sc
    if sc == 2 and at(1): return (pt, 1) if (pt, 1) in present else _source_slot(present, pt, 1)
    small = [p for p in at(sc) if p < pt]
    if small: return small[-1], sc
    return (next((p for p in at(2) if p >= pt), at(2)[-1]), 2) if sc == 1 and at(2) else None


def plan(folder, doubts=None):
    """4.INIX-669: ({(points, scale): (file, file to scale from or None)} for the four icns slots, [(points, scale, file, width, height)] of the wrong-size images) of a mac
    app icon set with sizes missing or wrong, or IcnsError for what was not compared with actool (Xcode 26.0 and 27.0, c569 m_no16 and m_wrong).
    A missing or wrong-size slot takes the icon of another slot (ciscale_669.source_slot); actool scales it with Core Image's Lanczos (ciscale_669), reproduced byte for byte for 2x stages (chained, 10.INIX-672) from a
    source of at most SCALE_MAX pixels only, so every other case is refused. actool also enlarges a small icon when the set has no larger one for the slot: that was not compared with a Mac, so it is refused too.
    With a list as doubts nothing is refused here: _scaled() writes such an entry as well as it can and says so (mo-u65lcr). Images of the wrong size are left out, however many there are (nw-two, nw-part, nw-all)."""
    present, wrong, files = sizes(folder)
    out = {}
    for kind, pts, sc, px in icnscat.SLOTS:
        if (pts, sc) in present: out[(pts, sc)] = (files[(pts, sc)][0], None); continue
        src = _source_slot(present, pts, sc)
        if not src: raise IcnsError(folder, f"no mac icon to scale into {kind} ({pts} pt at {sc}x)")
        fn, (w, h, depth, linear, ctype, trns) = files[src]
        form = SCALE_FORMS.get((ctype, trns, depth, linear))
        if doubts is not None: out[(pts, sc)] = (fn, fn); continue
        if w == h < px: raise IcnsError(folder, f"unsupported mac app icon: actool enlarges '{fn}' ({w}x{h}) for {kind} ({pts} pt at {sc}x), which was not compared with a Mac: add an icon of {px}x{px} pixels (mo-u65lcr)")
        if not form or w != h or w % px or (w // px) & (w // px - 1) or w > form[1]:
            raise IcnsError(folder, f"unsupported mac app icon: {kind} ({pts} pt at {sc}x) would be scaled from '{fn}' ({w}x{h}, {depth}-bit, colour type {ctype}"
                                    f"{', tRNS' if trns else ''}{', gAMA 1.0' if linear else ''}); actool's Core Image scaling is reproduced only by 2x steps from a square "
                                    f"source of a verified form ({f'at most {form[1]} pixels for this one' if form else 'no verified actool scaling rule for this form'}; "
                                    "INIX-669, INIX-672, INIX-683, INIX-696)")
        out[(pts, sc)] = (fn, fn)
    return out, wrong


def _slots_given(folder):
    try: imgs = icnscat.icon_entries(folder)
    except IcnsError: return []
    return [(int(e["size"].split("x")[0]), int(e["scale"][0])) for e in imgs if e.get("idiom") == "mac" and e.get("filename") and e.get("size") and e.get("scale")]


def _doubtful(folder, fn, px, doubts):
    """The rows of an entry that was not compared with a Mac, and what can differ, for doubts: an enlarged icon, a PNG form without a measured scaling rule, or rounding that is not certain."""
    import numpy as np, ciscale_669 as C
    path = icnscat.W.safe_path(folder, fn); form = ""
    try: src, d0 = _source(folder, fn)
    except ValueError:
        w, h, rows = decode_mac_png(icnscat.W.read_file(folder, fn))
        src, d0 = C.decode(np.frombuffer(b"".join(rows), np.uint8).reshape(h, w, 4), True, bound=True, ci_curve=True); form = " from a PNG form whose scaling was not compared with actool"
    if len(src) < px: doubts.append((path, f"actool enlarges this icon to {px}x{px} pixels, and the picture here is not the same: add an icon of that size")); return [r.tobytes() for r in C.write(C.enlarge(src, px))]
    o, bounds = C.scale_bounded(src, px, d0); unsure = int((~C.certain(*bounds)).sum())
    doubts.append((path, f"the icon of {px}x{px} pixels is scaled{form}; it can differ" if form else f"the icon of {px}x{px} pixels that is scaled from this file can differ from actool's by one level in {unsure} pixels")); return [r.tobytes() for r in C.write(o)]


def _scaled(folder, fn, px, doubts=None):
    """The RGBA rows of a scaled entry. doubts: a list for what was not compared with a Mac; without it that raises IcnsError."""
    try: return _certain(folder, fn, px)
    except IcnsError:
        if doubts is None: raise
        try: import numpy, ciscale_669
        except ImportError: raise IcnsError(folder, f"scaling '{fn}' to {px}x{px} needs numpy (INIX_PYDEPS, scripts/ci/numpy-requirements.txt; INIX-669)")
        try: return _doubtful(folder, fn, px, doubts)
        except (OSError, ValueError, zlib.error, icnscat.W.CarError) as ex: raise IcnsError(folder, f"image '{fn}': {ex}")


def _certain(folder, fn, px):
    try: import numpy as np, ciscale_669
    except ImportError: raise IcnsError(folder, f"scaling '{fn}' to {px}x{px} needs numpy (INIX_PYDEPS, scripts/ci/numpy-requirements.txt; INIX-669)")
    try: src, d0 = _source(folder, fn)
    except (OSError, ValueError, zlib.error, icnscat.W.CarError) as ex: raise IcnsError(folder, f"image '{fn}': {ex}")
    h, w = src.shape[:2]
    if w != h or w < px or w % px or (w // px) & (w // px - 1): raise IcnsError(folder, f"image '{fn}' is {w}x{h} pixels, only 2x steps to {px}x{px} are modelled (INIX-669, INIX-672)")
    o, bounds = ciscale_669.scale_bounded(src, px, d0)
    if not ciscale_669.certain(*bounds).all():
        raise IcnsError(folder, f"cannot reproduce Core Image's rounding for '{fn}' scaled to {px}x{px} with certainty (INIX-669)")
    out = [r.tobytes() for r in ciscale_669.write(o)]  # already through the 8-bit premultiply and unpremultiply
    if w == px:  # nothing to scale: the pixels must be the same with and without Core Image, because it is not known whether actool calls it (they are for every opaque pixel)
        plain = [through_premultiply(r) for r in decode_mac_png(icnscat.W.read_file(folder, fn))[2]]
        if any(bytes(a) != bytes(b) for a, b in zip(out, plain)): raise IcnsError(folder, f"cannot tell how actool rounds the translucent pixels of '{fn}' in an entry of the same size (mo-u65lcr)")
    return out


def compile_catalogues(docs, app_icon, doubts=None):
    """compile_set() of the .appiconset named app_icon at the top of one of the catalogues, or None when they have no such set."""
    return next((compile_set(icnscat.W.safe_path(d, app_icon + ".appiconset"), doubts) for d in docs if icnscat.W.safe_isdir(d, app_icon + ".appiconset")), None)

def compile_set(folder, doubts=None):
    """AppIcon.icns bytes for an app icon set. Raises IcnsError. doubts: a list that takes (file, what can differ) for each entry that was not compared with a Mac; without it such an entry raises IcnsError too."""
    imgs = icnscat.icon_entries(folder)
    icons = {(e.get("size"), e.get("scale")): e.get("filename") for e in imgs if e.get("idiom") == "mac" and e.get("filename")}
    scale = {}
    if set(_slots_given(folder)) != set(MAC_SLOTS):
        scale = {k: v[1] for k, v in plan(folder, doubts)[0].items() if v[1]}  # 4.INIX-669
    else:
        planned, wrong = plan(folder, doubts)
        if wrong:
            scale = {k: v[1] for k, v in planned.items() if v[1]}
    out = []
    # 13.INIX-905: the scaled entries are independent, so two threads run them (numpy drops the GIL in its array loops). The smallest entries cost most (the
    # longest chain of stages, the widest padding), so they start first. Each result is read in slot order, so the first error raised is the one a serial run raises.
    # Two workers keep the peak memory near the 4.5 GB of the two largest stages.
    jobs = sorted(((px, scale[(pts, sc)]) for _, pts, sc, px in icnscat.SLOTS if (pts, sc) in scale))
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=SCALE_WORKERS) if len(jobs) > 1 else None
    futures = {job: pool.submit(_scaled, folder, job[1], job[0], doubts) for job in jobs} if pool else {}
    try:
        return _entries(folder, icons, scale, futures, doubts)
    finally:
        if doubts: doubts.sort()
        if pool: pool.shutdown(wait=True, cancel_futures=True)


def _entries(folder, icons, scale, futures, doubts):
    out = []
    for kind, pts, sc, px in icnscat.SLOTS:
        if (pts, sc) in scale:
            job = (px, scale[(pts, sc)])
            rows = futures[job].result() if job in futures else _scaled(folder, scale[(pts, sc)], px, doubts)
            out.append(icnscat.entry(kind, icnscat.argb16(rows)[:ARGB_CUT] if kind == "ic04" else icnscat.png_libpng(px, px, rows))); continue
        fn = icons.get((f"{pts}x{pts}", f"{sc}x"))
        if not fn: raise IcnsError(folder, f"no mac icon for {kind} ({pts} pt at {sc}x)")
        try: w, h, rows = decode_mac_png(icnscat.W.read_file(folder, fn))
        except (OSError, ValueError, zlib.error, icnscat.W.CarError) as ex: raise IcnsError(folder, f"image '{fn}': {ex}")
        if (w, h) != (px, px): raise IcnsError(folder, f"image '{fn}' is {w}x{h} pixels, the entry needs {px}x{px}")
        rows = [through_premultiply(r) for r in rows]
        out.append(icnscat.entry(kind, icnscat.argb16(rows)[:ARGB_CUT] if kind == "ic04" else icnscat.png_libpng(px, px, rows)))
    return icnscat.icns_file(out)
