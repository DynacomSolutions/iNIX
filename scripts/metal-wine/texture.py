"""Texture helpers for the TextureConverter checks (standard library only): deterministic test PNGs, a KTX2 reader, a BC1 decoder and PSNR."""
import math, struct, zlib

# vkFormat -> (block width, block height, bytes per block, family); only the formats TextureConverter wrote in the 4.INIX-170 run
BLOCK = {}
for _f, _bytes, _fam in ((131, 8, "BC1"), (132, 8, "BC1"), (133, 8, "BC1"), (134, 8, "BC1"), (135, 16, "BC2"), (137, 16, "BC3"), (138, 16, "BC3"), (139, 8, "BC4"), (141, 16, "BC5"),
                         (145, 16, "BC7"), (146, 16, "BC7"), (147, 8, "ETC2_RGB8"), (148, 8, "ETC2_RGB8"), (149, 8, "ETC2_RGB8A1"), (150, 8, "ETC2_RGB8A1"), (151, 16, "EAC_RGBA8"),
                         (153, 8, "EAC_R11"), (155, 16, "EAC_RG11")):
    BLOCK[_f] = (4, 4, _bytes, _fam)
for _i, (_bw, _bh) in enumerate(((4, 4), (5, 4), (5, 5), (6, 5), (6, 6), (8, 5), (8, 6), (8, 8), (10, 5), (10, 6), (10, 8), (10, 10), (12, 10), (12, 12))):
    for _s in (0, 1): BLOCK[157 + 2 * _i + _s] = (_bw, _bh, 16, f"ASTC{_bw}x{_bh}")
for _f, _n in ((9, 1), (16, 2), (23, 3), (37, 4), (43, 4), (44, 4)): BLOCK[_f] = (1, 1, _n, f"{_n}x8")  # uncompressed 8-bit UNORM, 1 to 4 channels
# 4.INIX-232: HDR. BC6H, ASTC HDR (VK_EXT_texture_compression_astc_hdr: 1000066000 + block size index) and float RGBA
BLOCK[143], BLOCK[144] = (4, 4, 16, "BC6U"), (4, 4, 16, "BC6S")
for _i, (_bw, _bh) in enumerate(((4, 4), (5, 4), (5, 5), (6, 5), (6, 6), (8, 5), (8, 6), (8, 8), (10, 5), (10, 6), (10, 8), (10, 10), (12, 10), (12, 12))): BLOCK[1000066000 + _i] = (_bw, _bh, 16, f"ASTC{_bw}x{_bh}_HDR")
BLOCK[97], BLOCK[109] = (1, 1, 8, "4xf16"), (1, 1, 16, "4xf32")


def png(w, h, f, alpha=True):
    """Encode an 8-bit RGB(A) PNG from f(x, y) -> tuple; same bytes on every run."""
    raw = b"".join(b"\0" + b"".join(bytes(f(x, y)) for x in range(w)) for y in range(h))
    ch = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6 if alpha else 2, 0, 0, 0)) + ch(b"IDAT", zlib.compress(raw, 9)) + ch(b"IEND", b"")


def rgba_gradient(x, y): return (x * 4, y * 4, (x + y) * 2, 255 - x * 2)


def pixels_rgba(w, h, f=rgba_gradient):
    return [tuple(f(x, y)) + ((255,) if len(f(x, y)) == 3 else ()) for y in range(h) for x in range(w)]


def ktx2(b):
    """Parse a KTX2 container: header fields and the byte range of every level (level 0 first)."""
    if b[:12] != b"\xabKTX 20\xbb\r\n\x1a\n": raise ValueError("not KTX2")
    vk, ts, w, h, d, layers, faces, nlev, scheme = struct.unpack_from("<9I", b, 12)
    lv = [struct.unpack_from("<3Q", b, 80 + 24 * i) for i in range(max(nlev, 1))]
    return {"vk": vk, "w": w, "h": h, "depth": d, "layers": layers, "faces": faces, "levels": nlev, "scheme": scheme,
            "ranges": [(o, o + l, u) for o, l, u in lv], "data": b}


def check_layout(k):
    """Return problems: unknown format, supercompression, or level sizes that differ from the block arithmetic (per layer, face and depth slice)."""
    if k["vk"] not in BLOCK: return [f"vkFormat {k['vk']} unknown"]
    if k["scheme"]: return [f"supercompression {k['scheme']}"]
    bw, bh, nb, _ = BLOCK[k["vk"]]
    bad = []
    for i, (s, e, u) in enumerate(k["ranges"]):
        w, h, d = max(k["w"] >> i, 1), max(k["h"] >> i, 1), max(k["depth"] >> i, 1)
        want = -(-w // bw) * -(-h // bh) * nb * d * max(k["layers"], 1) * k["faces"]
        if e - s != want or u != want or e > len(k["data"]): bad.append(f"level {i}: {e - s} bytes, want {want}")
    return bad


def level_rgba8(k, i=0):
    """Level I of an uncompressed 8-bit texture as RGBA tuples (missing channels: 0, alpha 255)."""
    s, e, _ = k["ranges"][i]; n = BLOCK[k["vk"]][2]
    return [tuple(k["data"][i:i + n]) + (0,) * (3 - n) * (n < 3) + (255,) * (n < 4) for i in range(s, e, n)]


def level0_rgba8(k): return level_rgba8(k, 0)


def level_f32(k, i=0):
    """Level I of a 32-bit float RGBA texture (vkFormat 109) as a list of 4-tuples."""
    s, e, _ = k["ranges"][i]
    return [struct.unpack_from("<4f", k["data"], o) for o in range(s, e, 16)]


def ktx2_write(vk, w, h, levels, depth=0, layers=0, faces=1):
    """Smallest valid KTX2 for tests: no data format descriptor, no supercompression; LEVELS is a list of byte strings, level 0 first."""
    n = len(levels); off = 80 + 24 * n; idx, body = b"", b""
    for d in levels: idx += struct.pack("<3Q", off + len(body), len(d), len(d)); body += d
    return b"\xabKTX 20\xbb\r\n\x1a\n" + struct.pack("<9I", vk, 1, w, h, depth, layers, faces, n, 0) + struct.pack("<4I", 0, 0, 0, 0) + struct.pack("<2Q", 0, 0) + idx + body


def bc1_level0(k):
    """Decode level 0 of a BC1 texture to RGBA tuples (opaque, or 1-bit alpha when c0 <= c1)."""
    s, e, _ = k["ranges"][0]; w, h = k["w"], k["h"]
    out = [(0, 0, 0, 0)] * (w * h)
    c565 = lambda c: (((c >> 11) * 255 + 15) // 31, (((c >> 5) & 63) * 255 + 31) // 63, ((c & 31) * 255 + 15) // 31)
    for bi, off in enumerate(range(s, e, 8)):
        c0, c1, bits = struct.unpack_from("<HHI", k["data"], off)
        a, b = c565(c0), c565(c1)
        pal = [a + (255,), b + (255,), tuple((2 * x + y) // 3 for x, y in zip(a, b)) + (255,), tuple((x + 2 * y) // 3 for x, y in zip(a, b)) + (255,)] if c0 > c1 else \
              [a + (255,), b + (255,), tuple((x + y) // 2 for x, y in zip(a, b)) + (255,), (0, 0, 0, 0)]
        bx, by = (bi % (-(-w // 4))) * 4, (bi // (-(-w // 4))) * 4
        for p in range(16):
            x, y = bx + p % 4, by + p // 4
            if x < w and y < h: out[y * w + x] = pal[(bits >> (2 * p)) & 3]
    return out


def psnr(a, b, channels):
    """PSNR in dB over the given channel indices; 99.0 for identical data."""
    se = n = 0
    for p, q in zip(a, b):
        for c in channels: se += (p[c] - q[c]) ** 2; n += 1
    return 99.0 if se == 0 else round(10 * math.log10(255 * 255 * n / se), 2)


def hdr_value(x, y, w=64, h=64):
    """A float RGB test pattern above 1.0 (the HDR range): a ramp to 8, a second ramp to 2, and a constant."""
    return (8.0 * x / (w - 1), 2.0 * y / (h - 1), 0.5)


def radiance_hdr(w, h, f=hdr_value):
    """Radiance RGBE (.hdr) file, flat (not run-length encoded) scanlines; same bytes on every run."""
    def rgbe(r, g, b):
        m = max(r, g, b)
        if m < 1e-32: return bytes(4)
        mant, e = math.frexp(m)
        return bytes(int(c * mant / m * 256) for c in (r, g, b)) + bytes([e + 128])
    return b"#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n" + f"-Y {h} +X {w}\n".encode() + b"".join(rgbe(*f(x, y, w, h)) for y in range(h) for x in range(w))


def exr(w, h, f=hdr_value, half=False):
    """OpenEXR scanline file, no compression, channels A B G R (alpha 1), 32-bit float or half; same bytes on every run."""
    ty, nb = (1, 2) if half else (2, 4)
    pk = (lambda v: struct.pack("<e", v)) if half else (lambda v: struct.pack("<f", v))
    attr = lambda n, t, d: n + b"\0" + t + b"\0" + struct.pack("<I", len(d)) + d
    chans = b"".join(c + b"\0" + struct.pack("<iBBBBii", ty, 0, 0, 0, 0, 1, 1) for c in (b"A", b"B", b"G", b"R")) + b"\0"
    box = struct.pack("<4i", 0, 0, w - 1, h - 1)
    head = b"v/1\x01" + struct.pack("<I", 2) + attr(b"channels", b"chlist", chans) + attr(b"compression", b"compression", b"\0") + attr(b"dataWindow", b"box2i", box) + \
        attr(b"displayWindow", b"box2i", box) + attr(b"lineOrder", b"lineOrder", b"\0") + attr(b"pixelAspectRatio", b"float", struct.pack("<f", 1)) + \
        attr(b"screenWindowCenter", b"v2f", struct.pack("<2f", 0, 0)) + attr(b"screenWindowWidth", b"float", struct.pack("<f", 1)) + b"\0"
    rows = []
    for y in range(h):
        px = [f(x, y, w, h) for x in range(w)]
        rows.append(struct.pack("<ii", y, 4 * w * nb) + b"".join(pk(1.0) for _ in px) + b"".join(pk(p[2]) for p in px) + b"".join(pk(p[1]) for p in px) + b"".join(pk(p[0]) for p in px))
    off, offs = len(head) + 8 * h, []
    for r in rows: offs.append(struct.pack("<Q", off)); off += len(r)
    return head + b"".join(offs) + b"".join(rows)
