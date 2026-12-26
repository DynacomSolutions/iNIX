"""AppIcon.icns of a Mac Catalyst app (10.INIX-544): what `actool --platform macosx --ui-framework-family uikit --target-device ipad --app-icon NAME` writes next to Assets.car.

Measured on Xcode 26.0 and 27.0 (the icns of both are byte-equal; probes scripts/catalyst-lab/probes.py, oracle examples/asset-oracle-catalyst, docs/research/inix-544-catalyst-actool.md):
  * four entries in the order ic13 (256 px, 128 pt at 2x), ic11 (32 px, 16 pt at 2x), ic04 (16 px, 16 pt at 1x, `ARGB` run-length planes) and ic07 (128 px, 128 pt at 1x). A PNG entry has IHDR, sRGB,
    eXIf (the pixel size) and IDAT chunks of 16384 bytes, written as libpng does: per row the filter of the smallest sum of absolute values (ties to the lowest), zlib level 1, the window shrunk to the data;
    re-encoding the pixels of 288 oracle entries gives 288 byte-equal entries;
  * the source of a slot (P points, scale S): the ipad icon of scale S with the smallest point size of at least P, else the marketing icon, else the largest ipad icon of scale S, else an icon of the other scale (see pick);
  * the source is flattened on white in sRGB space, scaled into the body square of Apple's macOS icon template (208, 28, 14 and 104 px, at 24, 2, 1 and 12 px from the corner) and drawn into the template:
    shape and shadow are the template's alpha plane A (exact), interior pixels (A = 255) are the scaled colour, pixels with 0 < A < 255 take their value F(c) from the template table, which holds the 256
    outputs of every such pixel (a pixel's value depends on the level of its channel alone: the channels do not influence each other). The table comes from `make_icns_template_544.py`.
What is exact: the encoders, the shape, and every pixel of an icon of one colour (checked on the 32 colour probes and 3 uniform ones). What is not: scaling. Apple's filter is a two-stage Lanczos-3 in linear light
as far as measured (about 95 percent of the interior channels equal on noise, none off by more than 1, the outer rows worse), so an icon that is not one colour differs from Xcode's in a few percent of the body
pixels; that is stated by `compare()` of the self-test, not hidden.
shortcut: the size of the ipad icons and the marketing icon is taken from the PNG, any square size; non-square or interlaced or 16-bit PNGs are refused.
"""
import math, os, struct, sys, zlib
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import watchcar as W

class IcnsError(Exception):
    def __init__(self, path, msg): super().__init__(f"{path}: error: {msg}"); self.path, self.msg = path, msg


def icon_entries(folder, plat=None):
    """The entries of an app icon set, without the files that are missing; plat: see watchcar.icon_entries."""
    try: return W.icon_entries(folder, plat)
    except W.CarError as e: raise IcnsError(folder, str(e).split(": error: ")[-1])


SLOTS = (("ic13", 128, 2, 256), ("ic11", 16, 2, 32), ("ic04", 16, 1, 16), ("ic07", 128, 1, 128))  # file order of Xcode's icns: type, points, scale, pixels
TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icns_template_544.bin")


def exif(w, h):
    return (b"MM\0*\0\0\0\x08" + struct.pack(">HHHII", 1, 0x8769, 4, 1, 0x1A) + b"\0\0\0\0" + struct.pack(">H", 2) + struct.pack(">HHII", 0xA002, 4, 1, w) + struct.pack(">HHII", 0xA003, 4, 1, h) + b"\0\0\0\0")


def _filter(ft, row, prev, bpp):
    out = bytearray(len(row))
    for i, x in enumerate(row):
        a = row[i - bpp] if i >= bpp else 0; b = prev[i]; c = prev[i - bpp] if i >= bpp else 0
        if ft == 0: v = x
        elif ft == 1: v = x - a
        elif ft == 2: v = x - b
        elif ft == 3: v = x - ((a + b) >> 1)
        else:
            p = a + b - c; pa, pb, pc = abs(p - a), abs(p - b), abs(p - c); v = x - (a if pa <= pb and pa <= pc else b if pb <= pc else c)
        out[i] = v & 255
    return bytes(out)


def png_libpng(w, h, rows, ex=None):
    """RGBA 8-bit PNG as ImageIO writes it (sRGB, eXIf, one IDAT). ex: other eXIf bytes (iconscale.py: the loose iOS icons carry ColorSpace as well)."""
    prev, raw = bytes(len(rows[0])), bytearray()
    for r in rows:
        best = None
        for ft in range(5):
            f = _filter(ft, r, prev, 4); s = sum(x if x < 128 else 256 - x for x in f)
            if best is None or s < best[0]: best = (s, ft, f)
        raw += bytes([best[1]]) + best[2]; prev = r
    bits, half = 15, 1 << 14
    while len(raw) + 262 <= half and bits > 9: half >>= 1; bits -= 1  # libpng png_deflate_claim: shrink the window to the data
    z = zlib.compressobj(1, zlib.DEFLATED, bits, 8, 0); idat = z.compress(bytes(raw)) + z.flush()
    ch = lambda k, d: struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d))
    return b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) + ch(b"sRGB", b"\0") + ch(b"eXIf", ex if ex is not None else exif(w, h)) + b"".join(ch(b"IDAT", idat[i:i + 16384]) for i in range(0, len(idat), 16384)) + ch(b"IEND", b"")  # ImageIO's IDAT chunks hold 16384 bytes


def rle_plane(p):
    """icns run-length coding of one channel: a run of 3 to 130 equal bytes is (0x80 + n - 3, byte), anything else is a literal block of up to 128 bytes (n - 1, bytes)."""
    out, i, n = bytearray(), 0, len(p)
    lit = bytearray()
    def flush():
        nonlocal lit
        while lit: out.extend([min(len(lit), 128) - 1]); out.extend(lit[:128]); lit = lit[128:]
    while i < n:
        j = i
        while j < n and p[j] == p[i] and j - i < 130: j += 1
        if j - i >= 3: flush(); out.extend([0x80 + j - i - 3, p[i]]); i = j
        else: lit.append(p[i]); i += 1
    flush(); return bytes(out)


def argb16(rows):
    """`ic04`: 'ARGB' and the run-length planes A, R, G, B of the 16 by 16 straight RGBA pixels."""
    flat = b"".join(rows)
    return b"ARGB" + b"".join(rle_plane(bytes(flat[k::4])) for k in (3, 0, 1, 2))


def entry(kind, data): return kind.encode() + struct.pack(">I", 8 + len(data)) + data


def icns_file(entries): body = b"".join(entries); return b"icns" + struct.pack(">I", 8 + len(body)) + body


# ---- reading ----
def decode_png(png):
    w, h, rgba = W.png_decode(png, "png")
    return w, h, [bytes(rgba[y * w * 4:(y + 1) * w * 4]) for y in range(h)]


def unrle(d, n):
    out, i = bytearray(), 0
    while len(out) < n:
        c = d[i]; i += 1
        if c < 128: out += d[i:i + c + 1]; i += c + 1
        else: out += bytes([d[i]]) * (c - 125); i += 1
    return bytes(out), i


def decode_argb16(b):
    d, pos, pl = b[4:], 0, []
    for _ in range(4):
        p, u = unrle(d[pos:], 256); pos += u; pl.append(p)
    return 16, 16, [b"".join(bytes([pl[1][y * 16 + x], pl[2][y * 16 + x], pl[3][y * 16 + x], pl[0][y * 16 + x]]) for x in range(16)) for y in range(16)]


def entries(icns):
    assert icns[:4] == b"icns" and struct.unpack(">I", icns[4:8])[0] == len(icns), "not an icns file"
    p, out = 8, {}
    while p < len(icns):
        t, n = icns[p:p + 4].decode(), struct.unpack(">I", icns[p + 4:p + 8])[0]; out[t] = icns[p + 8:p + n]; p += n
    return out


# ---- the template ----
_T = {}


def template():
    """{px: (x0, size, A rows, {pixel index: 256 output levels})} from icns_template_544.bin."""
    if _T: return _T
    if not os.path.exists(TEMPLATE): raise IcnsError(TEMPLATE, "the macOS icon template table is missing (make_icns_template_544.py builds it from the oracle probes)")
    d = zlib.decompress(open(TEMPLATE, "rb").read()); n = struct.unpack("<I", d[:4])[0]; p = 4
    for _ in range(n):
        px, x0, size, npart = struct.unpack("<HHHI", d[p:p + 10]); p += 10
        A = [d[p + y * px:p + (y + 1) * px] for y in range(px)]; p += px * px
        idx = struct.unpack(f"<{npart}I", d[p:p + 4 * npart]); p += 4 * npart
        rows = {i: d[p + 256 * k:p + 256 * (k + 1)] for k, i in enumerate(idx)}; p += 256 * npart
        _T[px] = (x0, size, A, rows)
    return _T


# ---- sources and scaling ----
def pick(icons, pts, scale, market):
    """icons: [(points, scale, image)] of the ipad entries; the source of a slot (P points at scale S), as measured on probes s1 to s7: the ipad icon of scale S with the smallest size of at least P points;
    else the marketing icon; else the largest ipad icon of scale S; else, among the icons of the other scale, the smallest of at least P points, else the largest."""
    same = sorted((p, im) for p, sc, im in icons if sc == scale)
    for p, im in same:
        if p >= pts: return im
    if market is not None: return market
    if same: return same[-1][1]
    other = sorted((p, im) for p, sc, im in icons if sc != scale)
    for p, im in other:
        if p >= pts: return im
    return other[-1][1] if other else None


def lanczos3(t):
    t = abs(t)
    if t == 0: return 1.0
    return 0.0 if t >= 3 else 3 * math.sin(math.pi * t) * math.sin(math.pi * t / 3) / (math.pi * math.pi * t * t)


def weights(nout, nin):
    """Rows of normalised Lanczos-3 weights for nin -> nout (the kernel scales with the reduction; edge samples are clamped)."""
    r = max(nin / nout, 1.0); W_ = []
    for i in range(nout):
        c = (i + 0.5) * nin / nout; acc = {}
        for j in range(int(math.floor(c - 3 * r)), int(math.ceil(c + 3 * r))):
            jj = min(max(j, 0), nin - 1)  # edge samples repeat the edge pixel (4.INIX-547: probes r256-e* and the multi-stage edge rows)
            if 0 <= jj < nin: acc[jj] = acc.get(jj, 0.0) + lanczos3((j + 0.5 - c) / r)
        t = sum(acc.values()); W_.append({k: v / t for k, v in acc.items()})
    return W_


def _np():
    try: import numpy
    except ImportError:
        p = os.environ.get("INIX_PYDEPS")
        if p and p not in sys.path: sys.path.append(p)
        try: import numpy
        except ImportError: raise IcnsError("icns", "scaling a source that is not one colour needs numpy (INIX_PYDEPS, scripts/ci/numpy-requirements.txt)")
    return numpy


def srgb_dec(np, v): v = v / 255.0; return np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)
def srgb_enc(np, l): l = np.clip(l, 0.0, 1.0); return 255.0 * np.where(l <= 0.0031308, l * 12.92, 1.055 * l ** (1 / 2.4) - 0.055)


STAGE_GAIN = 0.9993  # fitted: every stage (two passes) of Apple's resampler comes out 0.07 percent darker than the normalised kernel; not understood (docs/research/inix-547-reflection-and-icns.md)


def scale(w, rows, target):
    """rows: RGBA bytes rows of a w x w image -> target x target rows of 8-bit RGB tuples composited on white. Measured against Actool (4.INIX-547, docs/research/inix-547-reflection-and-icns.md section 5):
    the colour is premultiplied in linear light, filtered with Lanczos-3 (kernel scaled by the reduction, edges clamped, no clamping of the intermediates), halving while the size is at least twice
    the target; the colour is un-premultiplied by the filtered alpha (an overshoot above 1 is folded back, 2 - alpha), encoded and composited on white in gamma space. About 97 percent of the
    pixels equal, every difference one level: not byte-exact, so render() refuses it unless INIX_ICNS_APPROXIMATE=1."""
    np = _np(); raw = np.frombuffer(b"".join(bytes(r) for r in rows), dtype=np.uint8).reshape(w, w, 4).astype(np.float64)
    al = raw[:, :, 3:4] / 255.0; cur = np.concatenate([srgb_dec(np, raw[:, :, :3]) * al, al], axis=2); m = w
    while m != target:
        nxt = m // 2 if m >= 2 * target and m % 2 == 0 else target; Wm = np.zeros((nxt, m))
        for i, row in enumerate(weights(nxt, m)):
            for j, v in row.items(): Wm[i, j] = v
        cur = np.einsum("kj,ijc->ikc", Wm, np.einsum("ij,jkc->ikc", Wm, cur)); cur[:, :, :3] *= STAGE_GAIN; m = nxt
    A = cur[:, :, 3:4]; Ac = np.clip(A, 0.0, 1.0); fold = np.where(A > 1.0, 2.0 - A, A)
    out = np.floor(srgb_enc(np, cur[:, :, :3] / np.maximum(fold, 1e-9)) * Ac + 255.0 * (1.0 - Ac) + 0.5).clip(0, 255).astype(int)
    return [[tuple(int(v) for v in px) for px in row] for row in out]


def flatten(w, h, rows):
    """RGBA rows -> RGB rows composited on white in sRGB space (a translucent icon mixes with white)."""
    out = []
    for r in rows:
        line = []
        for x in range(w):
            a = r[4 * x + 3]
            line.append(tuple((r[4 * x + k] * a + 255 * (255 - a) + 127) // 255 for k in range(3)) if a != 255 else tuple(r[4 * x:4 * x + 3]))
        out.append(line)
    return out


def render(slot_px, src, near=False):
    """One entry: the RGBA rows of the template with the source scaled into the body square. near: a source that has to be scaled is taken too (scale())."""
    x0, size, A, F = template()[slot_px]
    w, h, rows = src; assert w == h, "square icons only"
    flat = flatten(w, h, rows)
    if all(px == flat[0][0] for r in flat for px in r): body = [[flat[0][0]] * size for _ in range(size)]  # one colour: nothing to scale
    elif w == size: body = flat
    elif near or os.environ.get("INIX_ICNS_APPROXIMATE") == "1": body = scale(w, rows, size)
    else: raise IcnsError("icns", f"a {w} px source scaled to {size} px: Apple's resampler is not reproduced byte for byte (4.INIX-547, docs/research/inix-547-reflection-and-icns.md), so the entry is refused; INIX_ICNS_APPROXIMATE=1 writes the near-equal pixels instead")
    out = []
    for y in range(slot_px):
        line = bytearray()
        for x in range(slot_px):
            a = A[y][x]
            if a == 0: line += b"\0\0\0\0"; continue
            c = body[min(max(y - x0, 0), size - 1)][min(max(x - x0, 0), size - 1)]
            line += bytes(c) + bytes([255]) if a == 255 else bytes(F[y * slot_px + x][v] for v in c) + bytes([a])
        out.append(bytes(line))
    return out


# ---- the catalogue ----
def compile_catalogues(docs, app_icon, doubts=None):
    """compile_set() of the .appiconset named app_icon at the top of one of the catalogues, or None when they have no such set."""
    return next((compile_set(W.safe_path(d, app_icon + ".appiconset"), doubts) for d in docs if W.safe_isdir(d, app_icon + ".appiconset")), None)

def compile_set(folder, doubts=None):
    """AppIcon.icns bytes for an app icon set. Raises IcnsError. doubts: a list that takes (file, what can differ) for each picture that has to be scaled; without it such a picture raises IcnsError."""
    imgs = icon_entries(folder, "ios")
    icons, market, files = [], None, {}
    for e in imgs:
        fn = e.get("filename")
        if not fn or e.get("appearances") or e.get("idiom") not in ("ipad", "ios-marketing", "universal"): continue  # universal: one icon for all sizes, which the car holds as an iPad icon of 1024 pt (n4-cat-named)
        try: p = W.safe_path(folder, fn); im = decode_png(W.read_file(folder, fn))
        except (OSError, ValueError, W.CarError) as ex: raise IcnsError(folder, f"image '{fn}': {ex}")
        if im[0] != im[1]: raise IcnsError(folder, f"image '{fn}' is not square: {im[0]}x{im[1]}")
        files[id(im)] = p
        if e["idiom"] == "ios-marketing": market = im
        else: icons.append((W.pts(e["size"])[0], int(e.get("scale", "1x")[0]), im))
    out = []
    for kind, pts, sc, px in SLOTS:
        src = pick(icons, pts, sc, market)
        if src is None: raise IcnsError(folder, f"no icon for {kind} ({pts} pt at {sc}x), no marketing icon and no ipad icon of that scale: not compared with the Catalyst actool")
        try: rows = render(px, src)
        except IcnsError:
            if doubts is None: raise
            rows = render(px, src, True); doubts.append((files[id(src)], f"the icon of {px}x{px} pixels that is scaled from this file can differ from actool's by one level in single pixels"))
        out.append(entry(kind, argb16(rows) if kind == "ic04" else png_libpng(px, px, rows)))
    return icns_file(out)


# ---- 4.INIX-569: the AppIcon.icns of a macOS app (`actool --platform macosx --app-icon NAME`) ----
MAC_SLOTS = (("ic13", 128, 2), ("ic11", 16, 2), ("ic04", 16, 1), ("ic07", 128, 1))  # entry, points, scale of the mac slot it copies


def mac_icns(docs, app_icon):
    """AppIcon.icns bytes for the mac .appiconset named app_icon (None when there is none). The four entries copy the straight RGBA pixels of the 128 pt and
    16 pt images at 2x and 1x (examples/asset-oracle*/c552/i_macos, c569/m_*); encoders as for Mac Catalyst. Raises IcnsError for what was not compared."""
    for doc in docs:
        if not W.safe_isdir(doc, app_icon + ".appiconset"): continue
        folder = W.safe_path(doc, app_icon + ".appiconset")
        imgs = icon_entries(folder)
        slots = {}
        for e in imgs:
            if e.get("idiom") != "mac" or not e.get("filename"): continue
            pt, sc = int(W.pts(e.get("size", "0x0"))[0]), int(e.get("scale", "1x")[0])
            try: slots[(pt, sc)] = (W.safe_path(folder, e["filename"]), e["filename"])
            except W.CarError as ex: raise IcnsError(folder, ex.msg)
        out = []
        for kind, pt, sc in MAC_SLOTS:
            slot = slots.get((pt, sc))
            if slot is None: raise IcnsError(folder, f"no image in the {pt} pt {sc}x slot: the source actool takes for {kind} then was not compared (INIX-569)")
            path, fn = slot
            try: data = W.read_file(folder, fn)
            except W.CarError as ex: raise IcnsError(folder, ex.msg)
            check_plain_png(data, path)
            w, h, rows = decode_png(data)
            if (w, h) != (pt * sc, pt * sc): raise IcnsError(folder, f"image '{os.path.basename(path)}' is {w}x{h} pixels, the {pt} pt {sc}x slot needs {pt * sc}x{pt * sc}: actool's scaling was not compared (INIX-569)")
            out.append(entry(kind, argb16(rows) if kind == "ic04" else png_libpng(w, h, rows)))
        return icns_file(out)
    return None


PLAIN_CHUNKS = {b"IHDR", b"PLTE", b"tRNS", b"IDAT", b"IEND"}  # replaced after the c569 m_* probes: the formats whose pixels actool copies unchanged


def check_plain_png(data, path):
    if data[:8] != b"\x89PNG\r\n\x1a\n": raise IcnsError(path, "not a PNG file")
    ctype, depth, inter = data[25], data[24], data[28]
    if (ctype, depth) != (6, 8) or inter: raise IcnsError(path, f"PNG colour type {ctype}, {depth}-bit{', interlaced' if inter else ''}: only 8-bit RGBA was compared for macOS icons (INIX-569)")
    p = 8
    while p < len(data):
        n = struct.unpack(">I", data[p:p + 4])[0]; t = data[p + 4:p + 8]
        if t not in PLAIN_CHUNKS: raise IcnsError(path, f"PNG chunk {t.decode('latin-1')}: colour-managed PNGs were not compared for macOS icons (INIX-569)")
        p += 12 + n
