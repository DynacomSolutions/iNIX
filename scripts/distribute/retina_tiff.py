#!/usr/bin/env python3
"""Multi-page Retina TIFF writer and reader for DMG backgrounds (pure stdlib).

Combines a 1x PNG and a 2x PNG into a 2-page TIFF 6.0 image with 72 DPI and 144 DPI
resolution tags, as macOS `tiffutil -cathidpicheck` does. The pages are the same, the bytes
are not known to be: scripts/ci/macos27_verify.sh captures a file of Apple's tool.
"""
import struct, zlib

# TIFF 6.0 tag IDs and field types
TAG_NEW_SUBFILE_TYPE = 254
TAG_IMAGE_WIDTH = 256
TAG_IMAGE_LENGTH = 257
TAG_BITS_PER_SAMPLE = 258
TAG_COMPRESSION = 259
TAG_PHOTOMETRIC = 262
TAG_STRIP_OFFSETS = 273
TAG_ORIENTATION = 274
TAG_SAMPLES_PER_PIXEL = 277
TAG_ROWS_PER_STRIP = 278
TAG_STRIP_BYTE_COUNTS = 279
TAG_X_RESOLUTION = 282
TAG_Y_RESOLUTION = 283
TAG_PLANAR_CONFIG = 284
TAG_RESOLUTION_UNIT = 296
TAG_EXTRA_SAMPLES = 338

TYPE_BYTE = 1
TYPE_ASCII = 2
TYPE_SHORT = 3
TYPE_LONG = 4
TYPE_RATIONAL = 5

_TYPE_SIZES = {TYPE_BYTE: 1, TYPE_ASCII: 1, TYPE_SHORT: 2, TYPE_LONG: 4, TYPE_RATIONAL: 8}


def decode_png(data):
    """Decode a non-interlaced 8- or 16-bit PNG to (width, height, spp, raw_bytes).

    Supports greyscale (0), RGB (2), palette (3), greyscale+alpha (4), and RGBA (6).
    Returns 8-bit chunky RGB (spp=3) or RGBA (spp=4) bytes.
    """
    if len(data) < 8 or data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG file")
    p, idat, hdr, plte, trns = 8, bytearray(), None, None, None
    while p + 8 <= len(data):
        n, t = struct.unpack_from(">I4s", data, p)
        if p + 12 + n > len(data):
            raise ValueError("truncated PNG chunk")
        body = data[p + 8:p + 8 + n]
        if t == b"IHDR":
            if n != 13:
                raise ValueError("bad PNG IHDR length")
            hdr = struct.unpack(">IIBBBBB", body)
        elif t == b"IDAT":
            idat += body
        elif t == b"PLTE":
            plte = body
        elif t == b"tRNS":
            trns = body
        elif t == b"IEND":
            break
        p += 12 + n
    if not hdr or not idat:
        raise ValueError("PNG has no IHDR or IDAT")
    w, h, depth, ctype, comp, flt, inter = hdr
    ch = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(ctype)
    if w < 1 or h < 1 or comp != 0 or flt != 0:
        raise ValueError("invalid PNG header")
    if inter != 0:
        raise ValueError("interlaced PNG is not supported")
    if depth not in (8, 16) or ch is None or (ctype == 3 and depth != 8):
        raise ValueError(f"unsupported PNG (bit depth {depth}, colour type {ctype})")
    if ctype == 3 and (not plte or len(plte) % 3 != 0):
        raise ValueError("palette PNG without valid PLTE")
    try:
        raw = zlib.decompress(bytes(idat))
    except zlib.error as e:
        raise ValueError(f"PNG data is damaged ({e})")
    bps = depth // 8
    stride = w * ch * bps
    if len(raw) != h * (stride + 1):
        raise ValueError("PNG data has the wrong length")

    bpp = ch * bps
    out = bytearray(h * stride)
    prev = bytes(stride)
    pos = 0
    for y in range(h):
        off = y * (stride + 1)
        f = raw[off]
        src = raw[off + 1:off + 1 + stride]
        if f == 0:
            row = bytearray(src)
        elif f == 1:
            row = bytearray(src)
            for i in range(bpp, stride):
                row[i] = (row[i] + row[i - bpp]) & 255
        elif f == 2:
            row = bytearray((src[i] + prev[i]) & 255 for i in range(stride))
        elif f == 3:
            row = bytearray(src)
            for i in range(bpp):
                row[i] = (row[i] + (prev[i] >> 1)) & 255
            for i in range(bpp, stride):
                row[i] = (row[i] + ((row[i - bpp] + prev[i]) >> 1)) & 255
        elif f == 4:
            row = bytearray(src)
            for i in range(bpp):
                row[i] = (row[i] + prev[i]) & 255
            for i in range(bpp, stride):
                a, b, c = row[i - bpp], prev[i], prev[i - bpp]
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                pr = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
                row[i] = (row[i] + pr) & 255
        else:
            raise ValueError(f"unknown PNG filter {f}")
        out[pos:pos + stride] = row
        pos += stride
        prev = row

    if depth == 16:
        s = bytearray((((out[i] << 8) | out[i + 1]) * 255 + 32767) // 65535 for i in range(0, len(out), 2))
    else:
        s = out

    if ctype == 2 and trns is None:
        return w, h, 3, bytes(s)
    if ctype == 6:
        return w, h, 4, bytes(s)
    if ctype == 2 and trns is not None and len(trns) >= 6:
        tr, tg, tb = struct.unpack_from(">HHH", trns, 0)
        if depth == 16:
            tr, tg, tb = (tr * 255 + 32767) // 65535, (tg * 255 + 32767) // 65535, (tb * 255 + 32767) // 65535
        rgba = bytearray(w * h * 4)
        for i in range(w * h):
            r, g, b = s[i * 3], s[i * 3 + 1], s[i * 3 + 2]
            a = 0 if (r == tr and g == tg and b == tb) else 255
            rgba[i * 4:i * 4 + 4] = bytes((r, g, b, a))
        return w, h, 4, bytes(rgba)
    if ctype == 0:
        if trns is not None and len(trns) >= 2:
            tg = struct.unpack_from(">H", trns, 0)[0]
            if depth == 16:
                tg = (tg * 255 + 32767) // 65535
            rgba = bytearray(w * h * 4)
            for i in range(w * h):
                v = s[i]
                rgba[i * 4:i * 4 + 4] = bytes((v, v, v, 0 if v == tg else 255))
            return w, h, 4, bytes(rgba)
        rgb = bytearray(w * h * 3)
        for i in range(w * h):
            v = s[i]
            rgb[i * 3:i * 3 + 3] = bytes((v, v, v))
        return w, h, 3, bytes(rgb)
    if ctype == 4:
        rgba = bytearray(w * h * 4)
        for i in range(w * h):
            v, a = s[i * 2], s[i * 2 + 1]
            rgba[i * 4:i * 4 + 4] = bytes((v, v, v, a))
        return w, h, 4, bytes(rgba)
    if ctype == 3:
        ncolors = len(plte) // 3
        if trns is not None:
            rgba = bytearray(w * h * 4)
            for i in range(w * h):
                idx = s[i]
                if idx >= ncolors:
                    raise ValueError("palette index out of range")
                a = trns[idx] if idx < len(trns) else 255
                rgba[i * 4:i * 4 + 4] = plte[idx * 3:idx * 3 + 3] + bytes((a,))
            return w, h, 4, bytes(rgba)
        rgb = bytearray(w * h * 3)
        for i in range(w * h):
            idx = s[i]
            if idx >= ncolors:
                raise ValueError("palette index out of range")
            rgb[i * 3:i * 3 + 3] = plte[idx * 3:idx * 3 + 3]
        return w, h, 3, bytes(rgb)
    raise ValueError(f"unsupported PNG colour type {ctype}")


def _encode_tag_values(ftype, values):
    if ftype == TYPE_SHORT:
        return b"".join(struct.pack("<H", v) for v in values)
    if ftype == TYPE_LONG:
        return b"".join(struct.pack("<I", v) for v in values)
    if ftype == TYPE_RATIONAL:
        return b"".join(struct.pack("<II", num, den) for num, den in values)
    raise ValueError(f"unsupported TIFF field type {ftype}")


def write_retina_tiff(img_1x, img_2x):
    """Build a 2-page little-endian TIFF 6.0 with 72 DPI (1x) and 144 DPI (2x) pages.

    img_1x and img_2x are (width, height, spp, raw_bytes) tuples with spp in (3, 4).
    """
    w1, h1, spp1, px1 = img_1x
    w2, h2, spp2, px2 = img_2x
    if (w2, h2) != (w1 * 2, h1 * 2):
        raise ValueError(f"2x background dimensions {w2}x{h2} must be 2x the 1x dimensions {w1}x{h1}")
    for w, h, spp, px in (img_1x, img_2x):
        if spp not in (3, 4) or len(px) != w * h * spp:
            raise ValueError("image pixel buffer does not match dimensions and samples per pixel")

    pages = [
        (w1, h1, spp1, zlib.compress(px1, 6), 72),
        (w2, h2, spp2, zlib.compress(px2, 6), 144),
    ]

    # Header: "II", 42, offset to IFD 0 (patched once laid out)
    buf = bytearray(b"II\x2a\x00\x00\x00\x00\x00")
    prev_next_off = 4

    for w, h, spp, strip, dpi in pages:
        if len(buf) & 1:
            buf.append(0)
        strip_off = len(buf)
        buf += strip
        if len(buf) & 1:
            buf.append(0)

        entries = [
            (TAG_NEW_SUBFILE_TYPE, TYPE_LONG, (0,)),
            (TAG_IMAGE_WIDTH, TYPE_LONG, (w,)),
            (TAG_IMAGE_LENGTH, TYPE_LONG, (h,)),
            (TAG_BITS_PER_SAMPLE, TYPE_SHORT, (8,) * spp),
            (TAG_COMPRESSION, TYPE_SHORT, (8,)),
            (TAG_PHOTOMETRIC, TYPE_SHORT, (2,)),
            (TAG_STRIP_OFFSETS, TYPE_LONG, (strip_off,)),
            (TAG_ORIENTATION, TYPE_SHORT, (1,)),
            (TAG_SAMPLES_PER_PIXEL, TYPE_SHORT, (spp,)),
            (TAG_ROWS_PER_STRIP, TYPE_LONG, (h,)),
            (TAG_STRIP_BYTE_COUNTS, TYPE_LONG, (len(strip),)),
            (TAG_X_RESOLUTION, TYPE_RATIONAL, ((dpi, 1),)),
            (TAG_Y_RESOLUTION, TYPE_RATIONAL, ((dpi, 1),)),
            (TAG_PLANAR_CONFIG, TYPE_SHORT, (1,)),
            (TAG_RESOLUTION_UNIT, TYPE_SHORT, (2,)),
        ]
        if spp == 4:
            entries.append((TAG_EXTRA_SAMPLES, TYPE_SHORT, (2,)))

        # Write out-of-line tag values first so IFD entries know their offsets
        packed_entries = []
        for tag, ftype, values in entries:
            raw_val = _encode_tag_values(ftype, values)
            if len(raw_val) <= 4:
                val_field = raw_val + b"\x00" * (4 - len(raw_val))
            else:
                if len(buf) & 1:
                    buf.append(0)
                val_off = len(buf)
                buf += raw_val
                val_field = struct.pack("<I", val_off)
            packed_entries.append(struct.pack("<HHI", tag, ftype, len(values)) + val_field)

        if len(buf) & 1:
            buf.append(0)
        ifd_off = len(buf)
        struct.pack_into("<I", buf, prev_next_off, ifd_off)
        buf += struct.pack("<H", len(packed_entries))
        for e in packed_entries:
            buf += e
        prev_next_off = len(buf)
        buf += struct.pack("<I", 0)

    return bytes(buf)


def parse_tiff(data):
    """Parse a TIFF 6.0 file into a list of page dicts {tag_id: value}.

    Raises ValueError on malformed headers, unsorted tags, cycles, or out-of-bounds reads.
    """
    if len(data) < 8:
        raise ValueError("TIFF shorter than header")
    if data[:2] == b"II":
        bo = "<"
    elif data[:2] == b"MM":
        bo = ">"
    else:
        raise ValueError("not a TIFF file")
    magic, ifd_off = struct.unpack_from(bo + "HI", data, 2)
    if magic != 42:
        raise ValueError(f"bad TIFF magic {magic}")

    pages = []
    seen = set()
    while ifd_off:
        if ifd_off in seen or ifd_off + 2 > len(data):
            raise ValueError("invalid or cyclic TIFF IFD offset")
        seen.add(ifd_off)
        count = struct.unpack_from(bo + "H", data, ifd_off)[0]
        end = ifd_off + 2 + count * 12 + 4
        if end > len(data):
            raise ValueError("TIFF IFD runs past end of file")
        tags = {}
        last_tag = -1
        for i in range(count):
            pos = ifd_off + 2 + i * 12
            tag, ftype, fcount = struct.unpack_from(bo + "HHI", data, pos)
            if tag <= last_tag:
                raise ValueError("TIFF IFD tags are not strictly sorted")
            last_tag = tag
            sz = _TYPE_SIZES.get(ftype)
            if sz is None:
                continue
            total = sz * fcount
            if total <= 4:
                raw = data[pos + 8:pos + 8 + total]
            else:
                voff = struct.unpack_from(bo + "I", data, pos + 8)[0]
                if voff + total > len(data):
                    raise ValueError(f"TIFF tag {tag} value runs past end of file")
                raw = data[voff:voff + total]
            if ftype == TYPE_BYTE:
                vals = list(raw)
            elif ftype == TYPE_ASCII:
                vals = [raw.rstrip(b"\x00").decode("ascii", "replace")]
            elif ftype == TYPE_SHORT:
                vals = list(struct.unpack(bo + f"{fcount}H", raw))
            elif ftype == TYPE_LONG:
                vals = list(struct.unpack(bo + f"{fcount}I", raw))
            elif ftype == TYPE_RATIONAL:
                vals = [struct.unpack_from(bo + "II", raw, j * 8) for j in range(fcount)]
            tags[tag] = vals[0] if fcount == 1 else tuple(vals)
        pages.append(tags)
        ifd_off = struct.unpack_from(bo + "I", data, ifd_off + 2 + count * 12)[0]
    if not pages:
        raise ValueError("TIFF has no pages")
    return pages


def read_page_pixels(data, page):
    """Decompress and return raw pixel bytes for a parsed TIFF page."""
    offsets = page[TAG_STRIP_OFFSETS]
    counts = page[TAG_STRIP_BYTE_COUNTS]
    if isinstance(offsets, int):
        offsets = (offsets,)
    if isinstance(counts, int):
        counts = (counts,)
    if len(offsets) != len(counts):
        raise ValueError("TIFF strip offsets and counts length mismatch")
    comp = page.get(TAG_COMPRESSION, 1)
    out = bytearray()
    for off, cnt in zip(offsets, counts):
        if off + cnt > len(data):
            raise ValueError("TIFF strip runs past end of file")
        chunk = data[off:off + cnt]
        if comp == 1:
            out += chunk
        elif comp == 8:
            out += zlib.decompress(chunk)
        else:
            raise ValueError(f"unsupported TIFF compression {comp}")
    return bytes(out)


def combine_pngs(path_1x, path_2x):
    """Read 1x and 2x PNG files and return a 2-page Retina TIFF (72 DPI and 144 DPI)."""
    with open(path_1x, "rb") as f1:
        img_1x = decode_png(f1.read())
    with open(path_2x, "rb") as f2:
        img_2x = decode_png(f2.read())
    return write_retina_tiff(img_1x, img_2x)
