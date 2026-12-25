"""10.INIX-526: AppIcon.icns for a Mac Catalyst app, from the marketing image of an iOS .appiconset. Standard library only.

actool --platform macosx --ui-framework-family uikit writes Resources/AppIcon.icns next to Assets.car (Xcode 26.0 and 27.0, run 40830493965 and 40822488218): types ic07 (128 px PNG), ic13 (256 px PNG),
ic11 (32 px PNG) and ic04 (16 px, 'ARGB' run-length data), carrying the iOS icon inside Apple's macOS icon template (rounded mask, shading). The viraptor actool reports AppIcon.icns but writes nothing.
This writer scales the marketing image down with a box filter and stores 16, 32, 128 and 256 px PNG entries (icp4, ic11, ic07, ic13). It does NOT apply Apple's template, so pixels differ from Xcode's.
shortcut: 8-bit non-interlaced RGB/RGBA sources only (what the committed catalogues use); a 16-bit, palette or interlaced image raises ValueError; upgrade when a lab needs them.
"""
import struct, zlib

TYPES = ((16, b"icp4"), (32, b"ic11"), (128, b"ic07"), (256, b"ic13"))


def decode(png):
    """(width, height, rows of RGBA bytes) of an 8-bit non-interlaced RGB or RGBA PNG."""
    if png[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    p, idat, hdr = 8, b"", None
    while p < len(png):
        n, k = struct.unpack(">I4s", png[p:p + 8]); body = png[p + 8:p + 8 + n]; p += 12 + n
        if k == b"IHDR": hdr = struct.unpack(">IIBBBBB", body)
        elif k == b"IDAT": idat += body
    w, h, depth, ctype, _, _, inter = hdr
    if depth != 8 or ctype not in (2, 6) or inter:
        raise ValueError(f"unsupported PNG (depth {depth}, colour type {ctype}, interlace {inter})")
    bpp = 3 if ctype == 2 else 4; raw = zlib.decompress(idat); stride = w * bpp; rows, prev = [], bytes(stride); q = 0
    for _ in range(h):
        f, line = raw[q], bytearray(raw[q + 1:q + 1 + stride]); q += 1 + stride
        for i in range(stride):
            a = line[i - bpp] if i >= bpp else 0; b = prev[i]; c = prev[i - bpp] if i >= bpp else 0
            if f == 1: line[i] = (line[i] + a) & 255
            elif f == 2: line[i] = (line[i] + b) & 255
            elif f == 3: line[i] = (line[i] + (a + b) // 2) & 255
            elif f == 4:
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        prev = bytes(line)
        rows.append(prev if bpp == 4 else b"".join(prev[x:x + 3] + b"\xff" for x in range(0, stride, 3)))
    return w, h, rows


def scale(src, size):
    """Box-filter the (w, h, rows) image to size by size pixels (the source side must be a multiple of size)."""
    w, h, rows = src
    if w != h or w % size:
        raise ValueError(f"{w}x{h} does not scale to {size} by an integer factor")
    k = w // size; out = []
    for y in range(size):
        line = bytearray()
        for x in range(size):
            acc = [0, 0, 0, 0]
            for dy in range(k):
                r = rows[y * k + dy]
                for dx in range(k):
                    for c in range(4): acc[c] += r[(x * k + dx) * 4 + c]
            line += bytes(v // (k * k) for v in acc)
        out.append(bytes(line))
    return size, size, out


def encode(img):
    w, h, rows = img
    chunk = lambda k, d: struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(b"".join(b"\0" + r for r in rows), 9)) + chunk(b"IEND", b"")


def make_icns(marketing_png):
    src = decode(marketing_png); body = b""
    for size, t in TYPES:
        d = encode(scale(src, size)); body += t + struct.pack(">I", 8 + len(d)) + d
    return b"icns" + struct.pack(">I", 8 + len(body)) + body


def read_icns(data):
    """[(type, width, height)] of the PNG entries of an icns file."""
    assert data[:4] == b"icns" and struct.unpack(">I", data[4:8])[0] == len(data)
    p, out = 8, []
    while p < len(data):
        t, n = data[p:p + 4], struct.unpack(">I", data[p + 4:p + 8])[0]; b = data[p + 8:p + n]
        out.append((t.decode(), *(struct.unpack(">II", b[16:24]) if b[:4] == b"\x89PNG" else (0, 0)))); p += n
    return out


if __name__ == "__main__":
    import sys
    sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
    import labfiles
    src = labfiles.png(1024, (0x1F, 0x6F, 0xEB, 0xFF))
    d = make_icns(src)
    got = read_icns(d)
    assert got == [("icp4", 16, 16), ("ic11", 32, 32), ("ic07", 128, 128), ("ic13", 256, 256)], got
    w, h, rows = decode(encode(scale(decode(src), 16)))
    assert (w, h) == (16, 16) and all(r == bytes((0x1F, 0x6F, 0xEB, 0xFF)) * 16 for r in rows), "solid colour survives scaling"
    try: scale((100, 100, []), 16); raise SystemExit("expected ValueError")
    except ValueError: pass
    print("icns self-test: 4 entries, sizes 16/32/128/256, solid colour preserved, non-integer factor refused")
