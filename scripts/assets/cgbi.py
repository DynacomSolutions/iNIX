#!/usr/bin/env python3 -I
"""Apple CgBI PNG writer for the loose iOS app icon files (10.INIX-799).

Xcode 27's actool, given --compress-pngs, writes AppIcon60x60@2x.png and AppIcon76x76@2x~ipad.png beside Assets.car as CgBI PNGs.
Evidence: Xcode 27.0 (27A266a), oracle run 43515590944, examples/cgbi-799 (byte-equal for both files).
Format, for an 8-bit opaque RGB or RGBA source with an even height:
- PNG signature, a `CgBI` chunk (data 50 00 20 06), then the source chunks in source order with two changes.
- IHDR becomes width, height, bit depth 8, colour type 6, 0, 0, 0.
- The source IDAT chunks are replaced, at the place of the first one, by one `iDOT` chunk and two `IDAT` chunks.
- Other chunks (cHRM, bKGD, tEXt) are copied as they are.
- Every row has filter byte 0, then per pixel B, G, R, A (A = 255).
- h1 = height // 2. One raw deflate stream (level 9, wbits -15, memLevel 8, Z_FILTERED).
  IDAT 1 = rows[:h1] then a full flush. IDAT 2 = rows[h1:] then the end of the stream.
- iDOT data = 7 big-endian words: 2, 0, h1, 40, h1, height - h1, 40 + 12 + len(IDAT 1 data). The offset counts from the start of the iDOT chunk.
Every other form was not compared and raises CgbiError.
"""
import os, struct, sys, zlib
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE]
SIG = b"\x89PNG\r\n\x1a\n"
KNOWN = {b"IHDR", b"cHRM", b"bKGD", b"tEXt", b"IDAT", b"IEND"}


class CgbiError(Exception):
    pass


def chunk(kind, data): return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def cgbi(png, path="png"):
    """The CgBI form of an 8-bit opaque RGB or RGBA PNG of even height, or CgbiError for a form that was not compared."""
    import watchcar
    if png[:8] != SIG: raise CgbiError("not a PNG file")
    p, cs = 8, []
    while p + 8 <= len(png):
        n, t = struct.unpack(">I4s", png[p:p + 8])
        if p + 12 + n > len(png): raise CgbiError("PNG is cut short")
        cs.append((t, png[p + 8:p + 8 + n])); p += 12 + n
    if any(t == b"CgBI" for t, _ in cs): raise CgbiError("already a CgBI PNG")
    if not cs or cs[0][0] != b"IHDR" or len(cs[0][1]) != 13: raise CgbiError("PNG has no IHDR first")
    w, h, depth, ctype, _, _, inter = struct.unpack(">IIBBBBB", cs[0][1])
    if depth != 8: raise CgbiError(f"bit depth {depth}")
    if ctype not in (2, 6): raise CgbiError(f"colour type {ctype}")
    if inter: raise CgbiError("interlaced")
    odd = sorted({t.decode("latin-1") for t, _ in cs} - {t.decode() for t in KNOWN})
    if odd: raise CgbiError(f"chunk {', '.join(odd)}")
    if h < 2 or h % 2: raise CgbiError(f"height {h} is odd or below 2")
    try: _, _, rgba = watchcar.png_decode(png, path)
    except watchcar.CarError as e: raise CgbiError(str(e))
    if ctype == 6 and min(rgba[3::4], default=255) < 255: raise CgbiError("alpha below 255")
    bgra = bytearray(b"\xff") * (w * h * 4); bgra[0::4], bgra[1::4], bgra[2::4] = rgba[2::4], rgba[1::4], rgba[0::4]
    rows = [b"\0" + bytes(bgra[y * w * 4:(y + 1) * w * 4]) for y in range(h)]
    h1 = h // 2; z = zlib.compressobj(9, zlib.DEFLATED, -15, 8, zlib.Z_FILTERED)
    d1 = z.compress(b"".join(rows[:h1])) + z.flush(zlib.Z_FULL_FLUSH); d2 = z.compress(b"".join(rows[h1:])) + z.flush()
    idot = struct.pack(">7I", 2, 0, h1, 40, h1, h - h1, 40 + 12 + len(d1))
    out, done = [SIG, chunk(b"CgBI", bytes.fromhex("50002006"))], False
    for t, d in cs:
        if t == b"IHDR": out.append(chunk(t, struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)))
        elif t == b"IDAT":
            if not done: out += [chunk(b"iDOT", idot), chunk(b"IDAT", d1), chunk(b"IDAT", d2)]; done = True
        else: out.append(chunk(t, d))
    return b"".join(out)


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        z = zlib.compressobj(); raw = b"".join(b"\0" + bytes([10, 20, 30] * 4) for _ in range(4))
        png = SIG + chunk(b"IHDR", struct.pack(">IIBBBBB", 4, 4, 8, 2, 0, 0, 0)) + chunk(b"IDAT", z.compress(raw) + z.flush()) + chunk(b"IEND", b"")
        out = cgbi(png); assert out[8:16] == b"\0\0\0\x04CgBI" and cgbi(png) == out and b"iDOT" in out
        try: cgbi(out); raise AssertionError("expected CgbiError")
        except CgbiError as e: assert "already" in str(e)
        print("self-test ok")
    else: sys.exit("usage: cgbi.py --self-test")
