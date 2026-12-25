#!/usr/bin/env python3
"""The tvOS ZZZZRadiosityImage cells (7.INIX-239, exact since 4.INIX-400). Python 3 standard library only.

actool writes, next to every ZZZZFlattenedImage of an app icon stack (part 208), a "blurred" ZZZZRadiosityImage (part 209, MLEC data type 6): a coarse grid of 32 x 32 pixel
cells, four little-endian int16 (B, G, R, A) per cell, that CoreUI reads back as a smooth, blurred copy of the flattened icon. The algorithm, read from the arm64 disassembly of
CoreThemeDefinition (-[TDRadiosityImageRenditionSpec createCSIRepresentationWithCompression:colorSpaceID:document:], -[TDFlattenedImageRenditionSpec drawFlattenedImageIntoContext:document:])
and CoreUI (+[CUINamedLayerStack _doRadiosityBlurOnPixelBuffer:...], _encodeRadiosity, Xcode 26.0, docs/research/inix-400-radiosity-filter.md) and equal to actool's cells bit for bit
on 99 probe catalogues at 1x and 2x (docs/research/artifacts/inix-239/cells.json.gz) and on the committed App Store cars:
  1. Plane. The plane is the flattened image plus a margin of m = 40 x scale pixels on every side, ceil(width / 32) x ceil(height / 32) cells of it. The flattened picture is drawn
     into the plane clipped to its own rectangle at (m, m) from the top left, but with the vertical flip taken from the plane height, so canvas row y lands in plane row y - m and
     everything above plane row m is clipped away (canvas rows above 2m never appear). Canvas column x lands in plane column x + m. Premultiplied BGRA, 8 bits.
  2. Blur. vImageConvolve_ARGB8888 with a separable Gaussian kernel of 2n + 1 taps, n = 40 x scale, sigma = n / 2: g(i) = exp(-i^2 / (2 sigma^2)) / (sigma sqrt(2 pi)), scaled so that
     g(0) + 2 sum g(i) maps to 16384 and truncated to integers (the weights then sum to a little under 16384, which is why a flat value v above a threshold comes out as v - 2). Horizontal
     pass, then vertical pass, zero outside the plane (kvImageBackgroundColorFill), 8-bit result per pass: (sum + 8192) >> 14. All four channels, alpha included.
  3. Cells (_encodeRadiosity, quality 40): each 8-bit sample becomes a float32 and is weighted by the row weight, then by the column weight, where the weight of a plane index i is
     0.22497506 when i mod 32 is in 8..23 and -0.16247506 otherwise (float32 constants of CoreUI). Rows are summed per cell row in float32 with fused multiply-add in row order, then
     columns per cell the same way. The cell is the sum times 64, truncated towards zero, stored as the low 16 bits (int16, B, G, R, A).
  4. Header float 0.7255510687828064 (float32 0x3f39bdb7), the cell size 32, MLEC data type 6, version 0.
Shortcut: the float32 fused multiply-add is computed in double and rounded once to float32 (array('f')); the two roundings differ only when the exact sum needs more than 53 bits, which the
operand sizes rule out here; every grid checked against actool matches. Not checked: layers with partial alpha drawn by CoreGraphics (tvcar's
composite() stands in for it, as for the flattened image) and stacks other than 400 x 240 and 1280 x 768 points."""
import math, os, struct, sys
from array import array
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

CELL = 32
CONST = 0.7255510687828064  # the float in the header, the same in every cell grid measured
W_OUT, W_IN = -0.16247506439685822, 0.22497506439685822  # float32 weights of CoreUI (quality 40): outer and inner half of every 32 pixel cell

def margin(scale): return 40 * scale

def grid(w, h, scale):
    """(plane width, plane height, columns, rows) for a flattened image of w x h pixels."""
    pw, ph = w + 2 * margin(scale), h + 2 * margin(scale)
    return pw, ph, (pw + CELL - 1) // CELL, (ph + CELL - 1) // CELL

def kernel(scale):
    """The 2n + 1 integer taps of vImage's Gaussian (n = 40 x scale, sigma n / 2, scaled to 16384, truncated)."""
    n = 40 * scale; s = n / 2
    g = [math.exp(-(i * i) / (s * (2 * s))) * (1 / (s * math.sqrt(2 * math.pi))) for i in range(n + 1)]
    tot = g[0]
    for i in range(1, n + 1): tot += 2 * g[i]
    f = 16384 / tot
    return [int(x * f) for x in g[:0:-1]] + [int(g[0] * f)] + [int(x * f) for x in g[1:]]

def _slots(vals):  # 32 bit little-endian slots of a sequence of non-negative ints
    a = array("I", iter(vals)); assert a.itemsize == 4  # iter(): array() would read a bytes object as raw machine words
    if sys.byteorder == "big": a.byteswap()
    return int.from_bytes(a.tobytes(), "little")

def _unslots(x, count):
    a = array("I"); a.frombytes(x.to_bytes(4 * count, "little"))
    if sys.byteorder == "big": a.byteswap()
    return a

def _conv(vals, k, lead, step, count):
    """Convolution of the sequence vals with the integer taps k spaced `step` slots apart, as one big-integer product (Kronecker substitution: a slot holds at most 255 x 16384,
    no carries). Returns the `count` rounded 8 bit samples that start `lead` slots into the product."""
    taps = [0] * (step * (len(k) - 1) + 1); taps[::step] = k
    # 10.INIX-893: (v + 8192) >> 14 for every slot at once: the constant adds 8192 to each slot (a slot stays below 2 ** 23, so no carry), the shift puts bits 14 to 21 of a slot into the low byte of
    # that slot (v + 8192 >> 14 is at most 255), and every fourth byte of the result is the sample. The other bytes hold bits of the next slot and are dropped.
    n = len(vals) + len(taps)
    raw = (_slots(vals) * _slots(taps) + _round_slots(n) >> 14).to_bytes(4 * n, "little")
    win = raw[4 * lead:4 * (lead + count)]
    # a sample above 255 sets a bit from 8 to 17 of its slot (bytes 1 and 2): bytes() raised ValueError for it, so this does too
    if win[1::4].strip(b"\0") or win[2::4].translate(_LOW2).strip(b"\0"): raise ValueError("bytes must be in range(0, 256)")
    return raw[0:4 * n:4][lead:lead + count]

_LOW2 = bytes(b & 3 for b in range(256))

_ROUND = {}
def _round_slots(n):
    r = _ROUND.get(n)
    if r is None: r = _ROUND[n] = int.from_bytes(b"\x00\x20\x00\x00" * n, "little")
    return r

def plane(pix, stride, w, h, scale, pic=None):
    """The premultiplied BGRA plane (bytes, rows of 4 x plane width) of a flattened image of w x h pixels, see the module text. pic = (width, height) of the picture in `pix` when
    it is taller than the flattened image (7.INIX-430: a layer reaching below the back layer): at most w columns and all pic_h rows from picture row 2m on are drawn (as far as the plane reaches)."""
    m, (pw, ph, nx, ny) = margin(scale), grid(w, h, scale)
    pic_w, pic_h = pic or (w, h); cw = min(w, pic_w)
    out = bytearray(4 * pw * ph)
    for y in range(2 * m, min(pic_h, ph + m)): out[4 * pw * (y - m) + 4 * m:4 * pw * (y - m) + 4 * (m + cw)] = pix[y * stride:y * stride + 4 * cw]
    return out, pw, ph

def blur(pl, pw, ph, scale):
    """The plane after the horizontal and the vertical Gaussian pass (8 bit per pass, zero outside)."""
    k, n, row = kernel(scale), 40 * scale, 4 * pw
    mid = bytearray(row * ph)
    for y in range(ph):
        r = pl[y * row:(y + 1) * row]
        if any(r): mid[y * row:(y + 1) * row] = _conv(r, k, 4 * n, 4, row)  # four interleaved channels: taps 4 slots apart
    out = bytearray(row * ph)
    for j in range(row):
        c = mid[j::row]
        if any(c): out[j::row] = _conv(c, k, n, 1, ph)
    return out

def _f32(x): return struct.unpack("f", struct.pack("f", x))[0]

def encode(pl, pw, ph):
    """The cell bytes (int16 B, G, R, A per cell, row-major) of a blurred plane."""
    nx, ny = (pw + CELL - 1) // CELL, (ph + CELL - 1) // CELL; row = 4 * pw
    wt = [W_IN if 8 <= i % CELL < 24 else W_OUT for i in range(max(pw, ph))]
    cols = []  # per cell row: the weighted sum of its plane rows, float32 per sample
    for cr in range(ny):
        acc = array("f", bytes(4 * row))
        for y in range(CELL * cr, min(CELL * cr + CELL, ph)):
            r = pl[y * row:(y + 1) * row]
            if any(r): w = wt[y]; acc = array("f", [w * p + a for p, a in zip(r, acc)])  # shortcut: fused multiply-add via double, see the module text
        cols.append(acc)
    out = bytearray()
    for acc in cols:  # 13.INIX-630: column i of every cell at once (the same weight wt[i], the same float32 step per cell and channel, in the same column order)
        cell = [array("f", bytes(4 * nx)) for _ in range(4)]
        for i in range(min(CELL, pw)):
            w = wt[i]
            for c in range(4):
                v = acc[4 * i + c::4 * CELL]; q = cell[c]; q[:len(v)] = array("f", [w * p + a for p, a in zip(v, q)])
        for cx in range(nx): out += struct.pack("<4h", *(((int(cell[c][cx] * 64) + 32768) & 0xFFFF) - 32768 for c in range(4)))
    return bytes(out)

def cells(pix, stride, w, h, scale, pic=None):
    """The cell bytes for premultiplied BGRA pixels `pix` (rows of `stride` bytes, w x h pixels, or the larger picture `pic`, see plane())."""
    pl, pw, ph = plane(pix, stride, w, h, scale, pic)
    return encode(blur(pl, pw, ph, scale), pw, ph)

def payload(pix, stride, w, h, scale, pic=None):
    """The MLEC bytes of the rendition (data type 6) and the plane size."""
    pw, ph, nx, ny = grid(w, h, scale)
    body = struct.pack("<HHIf", pw, ph, CELL, CONST) + cells(pix, stride, w, h, scale, pic)
    return b"MLEC" + struct.pack("<III", 0, 6, len(body)) + body, pw, ph

def read_cells(data):
    """(plane width, plane height, [(b, g, r, a)]) of a type 6 MLEC payload (ours or actool's). Raises ValueError."""
    if data[:4] != b"MLEC": raise ValueError("no MLEC data")
    ver, typ, n = struct.unpack("<III", data[4:16])
    if typ != 6 or ver != 0: raise ValueError(f"not a blurred payload (version {ver}, type {typ})")
    w, h, cell, _ = struct.unpack("<HHIf", data[16:28])
    cnt = ((w + cell - 1) // cell) * ((h + cell - 1) // cell)
    if n != 12 + 8 * cnt or len(data) != 16 + n: raise ValueError("blurred payload size does not match its grid")
    return w, h, [struct.unpack_from("<4h", data, 28 + 8 * i) for i in range(cnt)]


def golden(names=None, out=print):
    """Compare cells() with the actool cells of docs/research/artifacts/inix-239/cells.json.gz (99 make_oracle_239.py catalogues, tvOS stack at 1x and 2x). Returns the mismatches."""
    import gzip, json, tempfile, shutil
    import make_oracle_239 as probes, tvcar, watchcar
    here = os.path.dirname(os.path.abspath(__file__))
    ref = json.load(gzip.open(os.path.join(here, "..", "..", "docs/research/artifacts/inix-239/cells.json.gz"), "rt"))
    tmp = tempfile.mkdtemp(prefix="inix400-", dir=os.environ.get("INIX_TEST_TMPDIR") or None); bad = []
    try:
        for name in names or sorted(ref):
            probes.write_catalogue(tmp, name, probes.CATALOGUES[name])
            sd = os.path.join(tmp, name + ".xcassets", "Brand.brandassets", "Icon - Small.imagestack")
            for s in (1, 2):
                layers, cw, ch = [], 400, 240
                for fn in reversed([l["filename"] for l in watchcar.load(os.path.join(sd, "Contents.json"))["layers"]]):
                    cs = os.path.join(sd, fn, "Content.imageset"); lw, lh, rgba = watchcar.read_png(cs, {"filename": "l%d.png" % s}, cs)
                    layers.append(((cw * s - lw) // 2, (ch * s - lh) // 2, lw, lh, rgba))
                pix, stride = watchcar.pixels_bgra(tvcar.composite(cw * s, ch * s, layers), cw * s, ch * s)
                raw = cells(pix, stride, cw * s, ch * s, s); got = [struct.unpack_from("<4h", raw, 8 * i) for i in range(len(raw) // 8)]
                want = [tuple(c) for c in ref[name][str(s)]]
                if got != want: bad.append((name, s, sum(a != b for a, b in zip(got, want))))
                out("%s %dx %s" % (name, s, "ok" if got == want else "DIFFERENT"))
            shutil.rmtree(os.path.join(tmp, name + ".xcassets"))
    finally: shutil.rmtree(tmp, ignore_errors=True)
    return bad

def oracle_car(path):
    """Compare cells() with the radiosity renditions of an actool car, computed from the car's own flattened images (real layer art, any size). Returns [(idiom, flattened size, equal)]."""
    import car as carlib, watchcar
    b = carlib.Bom(open(path, "rb").read()); csi, out = {}, []
    for k, v in b.tree("RENDITIONS"):
        key, c = b.block(k), b.block(v); csi[(c[40:168].split(b"\0")[0].decode(), struct.unpack("<H", key[6:8])[0])] = c
    for (name, idiom), c in sorted(csi.items()):
        if not name.startswith("ZZZZFlattenedImage-"): continue
        sc = int(name[19]); w, h, rows = watchcar.csi_pixels(c); rc = csi[("ZZZZRadiosityImage-%d.0.0" % sc, idiom)]
        tl, = struct.unpack("<I", rc[168:172]); pw, ph, want = read_cells(rc[184 + tl:])
        raw = cells(rows if isinstance(rows, bytes) else b"".join(rows), 4 * w, w, h, sc)
        out.append((idiom, (w, h), (pw, ph) == grid(w, h, sc)[:2] and [struct.unpack_from("<4h", raw, 8 * i) for i in range(len(raw) // 8)] == want))
    return out

def self_test():
    # grid sizes measured from actool: 400x240 at 1x and 2x, 1280x768 at 1x
    assert grid(400, 240, 1) == (480, 320, 15, 10) and grid(800, 480, 2) == (960, 640, 30, 20) and grid(1280, 768, 1) == (1360, 848, 43, 27)
    # the integer taps: 81 and 161 of them, symmetric, a little under 16384 in total (hence the gain of v - 2 above a threshold), the centre tap first measured by 4.INIX-400
    for s in (1, 2):
        k = kernel(s); assert len(k) == 80 * s + 1 and k == k[::-1] and 16384 - 2 * len(k) < sum(k) < 16384, (s, sum(k))
    # the big-integer convolution equals the direct one
    k = [1, 5, 9, 5, 1]; v = [3, 0, 255, 7, 8, 1]
    want = [sum(k[j] * v[i - j] for j in range(5) if 0 <= i - j < 6) for i in range(10)]
    assert list(_conv(v, [x * 512 for x in k], 0, 1, 10)) == [(x * 512 + 8192) >> 14 for x in want], want
    # a flat white image: exactly actool's plateau (253 x 64 in every channel) and nothing in the cells below the (shifted) content, the payload reads back
    w, h = 400, 240; pix = b"\xff" * (w * h * 4)
    data, pw, ph = payload(pix, w * 4, w, h, 1)
    gw, gh, c = read_cells(data); assert (gw, gh, len(c)) == (480, 320, 150) and (pw, ph) == (480, 320), (gw, gh, len(c))
    assert c[4 * 15 + 7] == (16192,) * 4 and c[9 * 15 + 7] == (0, 0, 0, 0) and c[8 * 15 + 7] == (0, 0, 0, 0), c[4 * 15 + 7]
    assert c[0] == (85, 85, 85, 85) and c[15 + 1] == (8340,) * 4, (c[0], c[16])  # corner and edge cells of actool's r_white
    # actool's cells of make_oracle_239.py catalogues, bit for bit (a few; `radiosity239.py --golden` runs all 99 at both scales)
    assert not golden(("r_two", "r_noise", "kh_03", "cal_08", "r_rect_a"), out=lambda m: None), "cells differ from actool's"
    # the flattened images of actool's own cars (4.INIX-018 fixture: real art, a 64 x 38 App Store idiom image; 4.INIX-239 catalogues: the 1280 x 768 App Store stack): all cells equal
    here = os.path.dirname(os.path.abspath(__file__)); ora = os.path.join(here, "..", "..", "examples/asset-oracle")
    got = oracle_car(os.path.join(ora, "tvos-whole/car/Assets.car")) + oracle_car(os.path.join(ora, "tvos-r239/r_two/Assets.car"))
    assert len(got) == 6 and all(ok for _, _, ok in got) and {(6, (64, 38)), (6, (1280, 768))} <= {(i, sz) for i, sz, _ in got}, got
    # a damaged or foreign payload is refused
    for bad in (data[:-1], data[:8] + struct.pack("<I", 4) + data[12:], b"XXXX" + data[4:]):
        try: read_cells(bad); raise SystemExit("bad payload accepted")
        except ValueError: pass
    print("radiosity239 self-test: ok")

if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: self_test()
    elif sys.argv[1:] == ["--golden"]:
        bad = golden(); print("golden: %d mismatching grids" % len(bad), bad); sys.exit(1 if bad else 0)
    else: sys.exit(__doc__)
