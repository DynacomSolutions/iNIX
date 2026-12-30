#!/usr/bin/env python3
"""Assets.car writer for the visionOS solid image stack app icon (7.INIX-149). Python 3 standard library only; imports the BOM, CSI, PNG and
LZFSE helpers of watchcar.py (4.INIX-141) and writes the iOS-style key format (appearance, localization, scale, idiom, subtype, dimension1, identifier, element, part).

  visioncar.py CATALOGUE.xcassets... --compile DIR [--minimum-deployment-target V] --app-icon NAME [--platform xros|xrsimulator] [--output-partial-info-plist FILE]
  visioncar.py --fixture DIR     write the oracle fixture catalogues (valid 1024 px layers) under DIR
  visioncar.py --self-test

Also (7.INIX-289) `.imageset` (one PNG, idiom vision, scale 2x) and `.colorset` (one sRGB colour, idiom vision) beside or without an app icon; the colour
rendition equals actool's byte for byte, the image rendition differs only by atlas packing (actool packs bitmaps next to other bitmaps, the writer stores layout 12).
Without an app icon the key format has no dimension1 (checked against actool 24127, examples/asset-oracle/v289-*, 7.INIX-310).

Supported: `.solidimagestack` app icons of two or three layers, each layer a `.solidimagestacklayer` with one `.imageset` holding one 1024x1024 px (or, since 5.INIX-599, 32x32 px)
image (idiom vision, scale 2x). Everything else fails with `PATH: error: ...` and nothing is written. Measured against actool 24127 (Xcode 26.0,
CoreUI 969) on the macOS VM runner, run 39072062362 (examples/asset-oracle/v149-*; docs/research/inix-149-visionos-icon.md). Written per icon: the stack
rendition (layout 1018, 512x512 pt), one layout 12 bitmap per layer, the flattened composite (layout 0, `ZZZZFlattenedImage-2.1.0-gamut0`; pixel-exact
against actool) and, since 7.INIX-237, the four texture renditions per layer (layouts 1007 and 1008, dimension1 1 signed distance field R32Float, dimension1 2 normals RG8Snorm;
vtexture.py: both fields equal actool's bit for bit). Layer bitmaps use LZFSE and always BGRA where actool uses deepmap2 and Gray for grey layers;
loading by CoreUI was not tested (INIX-238).
"""
import array, json, math, os, plistlib, struct, sys, zlib
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import watchcar as W
import vtexture as T
import colourdm2 as CD
from watchcar import CarError

INFO = {"author": "xcode", "version": 1}

def png(w, h, rgba):
    """Deterministic RGBA PNG from a flat bytes buffer."""
    raw = b"".join(b"\0" + rgba[y * w * 4:(y + 1) * w * 4] for y in range(h))
    ch = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) + ch(b"IDAT", zlib.compress(raw, 9)) + ch(b"IEND", b"")

def layer_pixels(kind, n=1024):
    """back: opaque diagonal gradient; ring and disc: shapes on transparent ground with an anti-aliased edge."""
    out = bytearray()
    for y in range(n):
        for x in range(n):
            if kind == "back": px = (30 + 120 * x // n, 60 + 100 * y // n, 200 - 80 * (x + y) // (2 * n), 255)
            else:
                d = math.hypot(x - n / 2, y - n / 2)
                lo, hi = (0, 260) if kind == "disc" else (300, 380)
                a = max(0.0, min(1.0, min(d - lo, hi - d) + 0.5)) if kind == "ring" else max(0.0, min(1.0, hi - d + 0.5))
                px = (240, 200, 40, round(255 * a)) if kind == "disc" else (250, 250, 250, round(255 * a))
            out += bytes(px)
    return bytes(out)

def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "wb").write((json.dumps(data, indent=2, sort_keys=True) + "\n").encode() if isinstance(data, (dict, list)) else data)

def fixture_stack(root, name, layers):
    """layers: front to back, as (layer name, kind)."""
    s = f"{root}/{name}.solidimagestack"
    write(s + "/Contents.json", {"info": INFO, "layers": [{"filename": f"{n}.solidimagestacklayer"} for n, _ in layers]})
    for n, kind in layers:
        write(f"{s}/{n}.solidimagestacklayer/Contents.json", {"info": INFO})
        write(f"{s}/{n}.solidimagestacklayer/Content.imageset/Contents.json", {"images": [{"filename": "layer.png", "idiom": "vision", "scale": "2x"}], "info": INFO})
        write(f"{s}/{n}.solidimagestacklayer/Content.imageset/layer.png", png(1024, 1024, layer_pixels(kind)))

def fixtures(out):
    """Catalogue of examples/visionos-lab (three layers) plus the two-layer and one-layer cases for the oracle."""
    for cat, stacks in (("Assets.xcassets", [("AppIcon", [("Front", "disc"), ("Middle", "ring"), ("Back", "back")])]),
                        ("two.xcassets", [("AppIcon", [("Front", "disc"), ("Back", "back")])]), ("one.xcassets", [("AppIcon", [("Back", "back")])])):
        write(f"{out}/{cat}/Contents.json", {"info": INFO})
        for name, layers in stacks: fixture_stack(f"{out}/{cat}", name, layers)

# ---- constants measured from actool output (docs/research/inix-149-visionos-icon.md) ----
COREUI, STORAGE = 969, 17
KEYFORMAT = (7, 13, 12, 15, 16, 8, 17, 1, 2)  # appearance, localization, scale, idiom, subtype, dimension1, identifier, element, part
IDIOM_VISION, ELEMENT_ICON, ELEMENT_LAYER, PART_IMAGE, PART_FLATTENED = 8, 85, 41, 181, 208
ELEMENT_ASSET, PART_COLOR, MARKER_IMAGE, MARKER_COLOR, IM_VISION = 85, 217, 4, 2, 0x100
SIZE_PX, SIZE_PT, MAX_LAYERS, PLATFORMS = 1024, 512, 3, ("xros", "xrsimulator")
MEASURED_SIZES = (32, 1024)  # 5.INIX-599: layer sizes with an oracle car (examples/asset-oracle*/visionos--AppIcon.solidimagestack: 32; v149-*: 1024)
FLATTENED = "ZZZZFlattenedImage-2.1.0-gamut0"  # its rows are cut in three parts: 341 rows at 1024 px

def mlec_chunks(pix, h, rows, ver=3):
    """MLEC with LZFSE chunks of `rows` image rows, as actool writes the flattened image (version word 3) and the texture renditions (1)."""
    bpr, chunks = len(pix) // h, []
    for y in range(0, h, rows):
        n = min(rows, h - y); z = W.lzfse_pack(pix[y * bpr:(y + n) * bpr]); chunks.append(struct.pack("<IIII", 0, 0, n, len(z)) + z)
    return b"MLEC" + struct.pack("<III", ver, 4, len(chunks)) + b"KCBC" + b"KCBC".join(chunks)

def composite(layers):
    """Premultiplied BGRA of the layers laid over each other, bottom layer first; each is (w, h, RGBA). Pixel-exact against actool: a layer is premultiplied
    with rounding, then added to the rounded remainder of what lies below. The picture has the size of the bottom layer in whole points; the others lie in its middle and are cut at its edges (vs-mix, vs-odd2, vs-bigodd, vs-smbig).
    It lies on black: no pixel of it is translucent (vs-clear)."""
    size = layers[0][:2]; w, h = (v // 2 * 2 for v in size); out = bytearray(w * h * 4)
    for lw, lh, rgba in layers:
        x0, y0 = (2 * v for v in frame(*size, lw, lh)[:2]); first, last = max(0, -x0), min(lw, w - x0)
        for y in range(max(0, -y0), min(lh, h - y0)):
            to = ((y + y0) * w + x0 - y * lw) * 4
            for i in range((y * lw + first) * 4, (y * lw + last) * 4, 4):
                a = rgba[i + 3]
                if a == 255: out[i + to:i + to + 4] = bytes((rgba[i + 2], rgba[i + 1], rgba[i], 255))
                elif a:
                    k = 255 - a
                    for c in range(3): out[i + to + c] = (rgba[i + 2 - c] * a + 127) // 255 + (out[i + to + c] * k + 127) // 255
    out[3::4] = b"\xff" * (w * h); return bytes(out)

def frame(w, h, lw, lh):
    """(x, y, width, height) in points of a layer of lw x lh pixels in the middle of a stack of w x h pixels. actool rounds half a point of the size to the even number and moves the origin down to a whole point
    (mo-u65lcr: layers of 77 x 51 to 1200 x 1100 pixels, vs-odd2, vs-mix, vs-wee, vs-back, vs-big, vs-rect)."""
    return (2 * w - 2 * lw) // 8, (2 * h - 2 * lh) // 8, round(lw / 2), round(lh / 2)

def flattened_rgba(layers):
    """Straight RGBA of the flattened image for a sheet; only an opaque result is known (premultiplied equals straight there)."""
    if W.Rgba(layers[0][2])[3::4].strip(b"\xff"): raise CarError(".", "the bottom layer of this stack is translucent and small enough for an atlas sheet: its pixels on the sheet were not measured against actool")
    pre = composite(layers); out = bytearray(len(pre))
    for i in range(0, len(pre), 4): out[i:i + 4] = bytes((pre[i + 2], pre[i + 1], pre[i], 255))
    return _grey(bytes(out))

def flattened_csi(layers):
    w, h = (v // 2 * 2 for v in layers[0][:2]); stride = (w * 4 + 31) // 32 * 32
    t = (W.tlv(1001, struct.pack("<5I", 1, 0, 0, 0, 0)) + W.tlv(1004, struct.pack("<If", 0, 1.0)) + W.tlv(1006, struct.pack("<I", 1)) + W.tlv(1007, struct.pack("<I", stride)))
    pix = composite(layers)
    if stride != w * 4: pix = b"".join(pix[y * w * 4:(y + 1) * w * 4] + bytes(stride - w * 4) for y in range(h))
    if w * h < W.CUT_PIXELS: return W.csi(0, FLATTENED, 0, w, h, 200, b"BGRA", t, W.mlec(pix, h, w, stride, True, chunk_px=True))  # 5.INIX-599: a small opaque flattened image is one LZFSE stream, version word 2 (32 px car)
    return W.csi(0, FLATTENED, 0, w, h, 200, b"BGRA", t, mlec_chunks(pix, h, h // W.cut_parts(len(pix))))

TEXTURE_FORMATS = {1: (55, 4), 2: (32, 2)}  # dimension1 -> (pixel format code, bytes per pixel): R32Float distance field, RG8Snorm normals

def texture_rtxt(ident, dim):
    """Layout 1007 data (60 bytes): the texture's pixel format and the key of its layout 1008 rendition."""
    key = ((1, ELEMENT_LAYER), (2, PART_IMAGE), (8, dim), (12, 2), (17, ident), (15, IDIOM_VISION))
    return b"RTXT" + struct.pack("<7I", 0, TEXTURE_FORMATS[dim][0], 1, 1, 0x10001, 0x1C, 0) + b"".join(struct.pack("<HH", a, v) for a, v in key) + bytes(4)

def texture_meta_csi(name, ident, dim, bottom, n=SIZE_PX):
    """Layout 1007: header and TLVs equal to actool's, with the width of the layer in the place of the height too; TLV 1014 holds 1 in a layer whose pixels are all opaque (the bottom layer of the 1024 px cars, both layers of the 32 px car) and 0 elsewhere."""
    t = W.tlv(1004, struct.pack("<If", 0, 1.0)) + W.tlv(1006, struct.pack("<I", 1)) + W.tlv(1014, struct.pack("<III", 0, 0, int(bottom)))
    return W.csi(1007, name, 0, n, n, 0, b"BGRA", t, texture_rtxt(ident, dim))

def texture_mlec(pix, w, h):
    """Texture data: raw below 4096 bytes, one LZFSE stream below 4096 pixels, else two or three parts of whole rows and the rows that are left (mo-u65lcr: 32 sizes, vs-size, vs-cut)."""
    if len(pix) < 4096: return b"MLEC" + struct.pack("<III", 0, 0, len(pix)) + pix
    if w * h < W.CUT_PIXELS: z = W.lzfse_pack(pix); return b"MLEC" + struct.pack("<III", 0, 4, len(z)) + z
    return mlec_chunks(pix, h, h // W.cut_parts(len(pix)), 1)

def texture_csi(fname, dim, pix, n=SIZE_PX, h=None):
    """Layout 1008: the texture rows in LZFSE chunks, 341 rows for a layer of 1024 pixels (MLEC version word 1, not the 3 of the flattened image). Colour space 0 as in actool. n, h: the pixels of the layer (h: n when it is not given)."""
    stride = TEXTURE_FORMATS[dim][1] * n; h = h or n
    t = W.tlv(1004, struct.pack("<If", 0, 1.0)) + W.tlv(1006, struct.pack("<I", 1)) + W.tlv(1007, struct.pack("<I", stride))
    c = bytearray(W.csi(1008, fname, 0, n, h, 200, b"BGRA", t, texture_mlec(pix, n, h)))
    c[28:32] = bytes(4)
    return bytes(c)

_TEXTURES = {}  # (width, alpha plane) -> textures; a catalogue often holds the same layer image in several icons and the work takes seconds per layer

def layer_textures(rgba, w):
    """[(dimension1, bytes)] for one layer of w pixels a row: distance field (R32Float) and normals (RG8Snorm) of its alpha plane."""
    alpha = bytes(rgba[3::4]); h = len(alpha) // w
    if (w, alpha) not in _TEXTURES:
        sdf = T.distance_field(alpha, w, h); _TEXTURES[w, alpha] = [(1, T.sdf_bytes(sdf)), (2, T.normal_field(sdf, w, h))]
    return _TEXTURES[w, alpha]

def stack_csi(idents, sizes):
    """Layout 1018: the layer list from the bottom layer up; idents are the layers' name identifiers and sizes their (width, height) in pixels, in that order. The bottom layer gives the size of the stack."""
    n, (w, h) = len(idents), sizes[0]
    ent = b"".join(struct.pack("<2I4iI5I", 0, 0, *frame(w, h, *s), 0, 0x3F800000, 16, 0x55 << 16 | 1, PART_IMAGE << 16 | 2, i << 16 | 17) for i, s in zip(idents, sizes))
    t = (W.tlv(1012, struct.pack("<I", n) + ent + bytes(4)) + W.tlv(1020, struct.pack("<I", n) + (bytes(12) + b"\1") * n + bytes(4))
         + W.tlv(1021, struct.pack("<I", n) + bytes(20 * n) + bytes(4)) + W.stack_tail(n) + W.tlv(1004, struct.pack("<If", 0, 1.0))
         + W.tlv(1005, struct.pack("<II", 20, 0) + b"public.layeredimage\0") + W.tlv(1006, struct.pack("<I", 1)))
    c = bytearray(W.csi(1018, "Contents.json", 0, *frame(w, h, w, h)[2:], 100, b"ATAD", t, b"DWAR" + bytes(8)))
    c[28:32] = bytes(4)  # colour space 0: data, not pixels
    return bytes(c)

def layer_image(stack, layer):
    """-> (image set name, file name, w, h, RGBA)"""
    ln = layer + ".solidimagestacklayer"
    if not W.safe_isdir(stack, ln): raise CarError(stack, f"layer '{layer}' not found ({ln})")
    folder = W.safe_path(stack, ln)
    sets = sorted(n for n in os.listdir(folder) if n.endswith(".imageset"))
    if len(sets) != 1: raise CarError(folder, f"layer needs exactly one .imageset, found {len(sets)}")
    sub = os.path.join(folder, sets[0]); imgs = [e for e in W.slotted(W.load(os.path.join(sub, "Contents.json")).get("images", [])) if e.get("filename")]
    if len(imgs) != 1 or imgs[0].get("idiom") != "vision" or imgs[0].get("scale") != "2x" or set(imgs[0]) - {"filename", "idiom", "scale"}:
        raise CarError(sub, "unsupported layer image: one entry with idiom vision at scale 2x was measured against actool")
    w, h, rgba = W.read_png(sub, imgs[0], sub)
    return os.path.splitext(sets[0])[0], imgs[0]["filename"], w, h, rgba

def load_stack(path, name):
    """The layers from the bottom up as (layer name, image set name, file name, w, h, RGBA)."""
    c = W.load(os.path.join(path, "Contents.json")); names = []
    if set(c) - {"info", "layers"}: raise CarError(path, "unsupported keys in the image stack Contents.json")
    for e in c.get("layers", []):
        fn = e.get("filename", "")
        if set(e) - {"filename"} or not fn.endswith(".solidimagestacklayer"): raise CarError(path, f"unsupported layer entry {e}")
        names.append(fn[:-len(".solidimagestacklayer")])
    if len(names) < 1: raise CarError(path, f"The visionOS App Icon “{name}” must have at least 1 layer.")  # single-layer stacks compile on Linux
    if len(set(names)) != len(names): raise CarError(path, "two layers share a name")
    return [(n, *layer_image(path, n)) for n in reversed(names)]  # Contents.json lists the front layer first

def faults(path, name):
    """[(what actool says about a stack that is no app icon of the right size, does it say so in the pass for visionOS too)]. It compiles a stack of two or more layers all the same (mo-u65lcr: vs-size, vs-cut, vs-wrong, vs-one)."""
    names = [os.path.splitext(e["filename"])[0] for e in W.load(os.path.join(path, "Contents.json")).get("layers", []) if isinstance(e, dict) and e.get("filename")]
    if len(names) < 1: return [(f"The visionOS App Icon \u201c{name}\u201d must have at least 1 layer.", False)]
    out = []; n, (folder, e, (w, h)) = next(((n, g) for n in reversed(names) if (g := layer_file(path, n))), (None, (None, None, (SIZE_PX, SIZE_PX)))); last = f"The last visionOS App Icon Layer with content, \u201c{n}\u201d, must "
    if (w, h) != (SIZE_PX, SIZE_PX): out.append(f"{last}exactly fill the image stack. Its current frame is {{{{0, 0}}, {{{w / 2:g}, {h / 2:g}}}}} while the visionOS App Icon's size is {{{SIZE_PT}, {SIZE_PT}}}.")
    if e:
        alpha = W.read_png(folder, e, folder)[2][3::4]; low = min(alpha)
        if low < 255: y, x = divmod(alpha.index(low), w); out.append(f"{last}be a fully opaque bitmap. The pixel at position ({x}, {y}) has an alpha value of {low}.")
    if len(names) > MAX_LAYERS: out.append(f"The visionOS App Icon \u201c{name}\u201d may not have more than {MAX_LAYERS} layers.")
    return [(o, True) for o in out]

def layer_file(path, name):
    """(image set folder, entry, (width, height)) of the first image of a layer, or None."""
    ln = name + ".solidimagestacklayer"
    if not W.safe_isdir(path, ln): return None
    for folder, _, files in os.walk(W.safe_path(path, ln)):
        if folder.endswith(".imageset") and "Contents.json" in files:
            for e in W.slotted(W.load(os.path.join(folder, "Contents.json")).get("images", [])):
                if size := W.png_size(folder, e): return folder, e, size
    return None

def colour_csi(name, comps):
    """Layout 1009 colour (sRGB: red, green, blue, alpha, rounded to float32 and stored as doubles as actool does); equal to actool's rendition byte for byte."""
    return W.csi(1009, name, 0, 0, 0, 0, b"", W.tlv(1004, struct.pack("<II", 0, 0)) + W.tlv(1006, struct.pack("<I", 1)), b"RLOC" + struct.pack("<III4d", 1, 1, 4, *struct.unpack("<4f", struct.pack("<4f", *comps))))

def load_image(path, name):
    c = W.load(os.path.join(path, "Contents.json")); imgs = [e for e in c.get("images", []) if e.get("filename")]
    if set(c) - {"images", "info"} or len(imgs) != 1 or len(c["images"]) != 1 or imgs[0].get("idiom") != "vision" or imgs[0].get("scale") != "2x" or set(imgs[0]) - {"filename", "idiom", "scale"}:
        raise CarError(path, "unsupported image set: one entry with idiom vision at scale 2x was measured against actool")
    w, h, rgba = W.read_png(path, imgs[0], path)
    return name, imgs[0]["filename"], w, h, rgba

def load_colour(path, name):
    c = W.load(os.path.join(path, "Contents.json")); cols = c.get("colors", [])
    bad = lambda why: CarError(path, f"unsupported colour set: {why}; one sRGB entry with idiom vision was measured against actool")
    if set(c) - {"colors", "info"} or len(cols) != 1 or set(cols[0]) - {"color", "idiom"} or cols[0].get("idiom") != "vision": raise bad("entry or attributes")
    col = cols[0]["color"]
    if col.get("color-space") != "srgb" or set(col) - {"color-space", "components"}: raise bad("colour space")
    try: comps = [float(col["components"][k]) for k in ("red", "green", "blue", "alpha")]
    except (KeyError, TypeError, ValueError): raise bad("components (red, green, blue, alpha as decimals)")
    if not all(0 <= x <= 1 for x in comps): raise bad("component outside 0 to 1")
    return name, comps

def _grey(rgba):
    g = W.Rgba(rgba); g.gray = W.is_gray(rgba); return g

def write_car(name, layers, mdt, images=(), colours=(), textures=True):
    """name and layers describe the app icon (name None: no icon); images are (set name, file, w, h, RGBA), colours (set name, [r, g, b, a])."""
    fac, rend, bmk, bits, icon = {}, [], {}, [], name is not None
    def facet(fname, element, idiom, marker, im, part=PART_IMAGE, mask=1):
        ident = W.name_hash(fname)
        if ident in {f[2] for f in fac.values()}: raise CarError(fname, "two assets share the CoreUI name identifier")
        fac[fname] = (element, part, ident, idiom); bmk[ident] = (marker, im, mask); return ident
    key = lambda scale, idiom, ident, part, element=ELEMENT_ICON, dim=0: (0, 0, scale, idiom, 0, dim, ident, element, part)  # KEYFORMAT order; packed below, once the atlases decide whether dimension1 is in the key format
    above = set()  # layers above the Back layer: their MLEC version word never says opaque (7.INIX-445)
    if icon:
        sid = facet(name, ELEMENT_ICON, None, 6, 0x101)
        ids = [facet(f"{name}/{n}/{img}", ELEMENT_LAYER, IDIOM_VISION, 4, 0x100, mask=7) for n, img, *_ in layers]  # mask 7: dimension1 0, 1 and 2 (the layer and its two textures)
        rend.append((key(1, 0, sid, PART_IMAGE), stack_csi(ids, [l[3:5] for l in layers])))
        for i, (ident, (n, img, fn, w, h, rgba)) in enumerate(zip(ids, layers)):
            bits.append((ident, fn, w, h, rgba))
            if i: above.add(ident)
            if textures:
                for dim, pix in layer_textures(rgba, w):
                    tkey = lambda part: key(2, IDIOM_VISION, ident, part, ELEMENT_LAYER, dim)
                    rend.append((tkey(0), texture_meta_csi(f"{name}/{n}/{img}", ident, dim, rgba[3::4].count(255) == w * h, w))); rend.append((tkey(PART_IMAGE), texture_csi(fn, dim, pix, w)))
        rend.append((key(2, IDIOM_VISION, sid, PART_FLATTENED), flattened_csi([(w, h, rgba) for *_, w, h, rgba in layers])))
    for n, fn, w, h, rgba in images: bits.append((facet(n, ELEMENT_ASSET, None, MARKER_IMAGE, IM_VISION), fn, w, h, rgba))
    for n, comps in colours: rend.append((key(1, IDIOM_VISION, facet(n, ELEMENT_ASSET, None, MARKER_COLOR, IM_VISION, PART_COLOR), PART_COLOR), colour_csi(n, comps)))
    # 7.INIX-311: bitmaps that fit are packed into ZZZZPackedAsset atlases as for watchOS (4.INIX-184, 4.INIX-233); a sheet beyond the first number puts dimension1 in the key format
    # 7.INIX-238, 4.INIX-415: grey bitmaps (equal red, green and blue) are GA8 as in actool, in the sheets of both grey classes (2.0.1 and 2.1.1), see watchcar.mlec_ga8
    bits = [(ident, fn, w, h, _grey(rgba)) for ident, fn, w, h, rgba in bits]
    for ident, fn, w, h, rgba in bits: rgba.layer = ident in above  # 5.INIX-599: a layer above the Back layer packs as translucent (as in tvOS stacks, 7.INIX-240), even when all its pixels are opaque
    extra = []  # 5.INIX-599: below the sheet area the flattened image also takes room on the sheet of its class (it keeps its own rendition); [(ident, name, w, h, RGBA)]
    if icon and layers[0][3] * layers[0][4] < W.ATLAS_AREA * 2:
        fl = flattened_rgba([(w, h, rgba) for *_, w, h, rgba in layers])
        extra.append((sid, FLATTENED, layers[0][3], layers[0][4], fl))
    packed = bits + extra
    placed, sheets = W.pack_bitmaps([((ident,), fn, 16, w, h, 2, rgba, None) for ident, fn, w, h, rgba in packed])
    for i, (ident, fn, w, h, rgba) in enumerate(bits):
        if i in placed:
            d1, x, y = placed[i]; csi = W.member_csi(fn, 16, w, h, 200, x, y, {7: 0, 13: 0, 1: 9, 2: PART_IMAGE, 8: d1, 12: 2, 15: IDIOM_VISION, 16: 0}, W.GA8 if rgba.gray else b"BGRA", turn=getattr(rgba, "turn", 1))
        else: csi = W.bitmap_csi(fn, 16, w, h, 200, rgba, rgba.gray, False if ident in above else None)
        rend.append((key(2, IDIOM_VISION, ident, PART_IMAGE), csi))
    for d1, an, aw, ah, scale, pix, stride, pal in sheets:
        mem = [(x, y, packed[i][2], packed[i][3], packed[i][4]) for i, (d, x, y) in placed.items() if d == d1]; g = an.endswith(".1-gamut0")  # ZZZZPackedAsset-S.O.G-gamut0: opaque (O), grey (G)
        if g: pix = W.atlas_pixels_ga8(aw, ah, mem, an.endswith(".1.1-gamut0"))
        rend.append((key(scale, IDIOM_VISION, 0, PART_IMAGE, 9, d1), W.atlas_csi(an, aw, ah, scale * 100, pix, stride, pal, g)))
    icon = icon or len(sheets) > 1  # dimension1 is in the key format
    kf = list(KEYFORMAT) if icon else [t for t in KEYFORMAT if t != 8]
    rend = sorted(((struct.pack(f"<{len(kf)}H", *[v for t, v in zip(KEYFORMAT, k) if t in kf]), d) for k, d in rend), key=lambda t: t[0])
    hdr = bytearray(436); hdr[0:4] = b"RATC"; struct.pack_into("<IIII", hdr, 4, COREUI, STORAGE, 0, len(rend))
    meta = bytearray(1028); meta[0:4] = b"META"
    W.stamp(hdr, meta, COREUI, f"@(#)PROGRAM:CoreUI  PROJECT:CoreUI-{COREUI}", W.X26_AUTHOR, W.X26_THEME_TV_VISION)
    struct.pack_into("<III", hdr, 424, 1, 1, 4)
    for off, s in ((260, mdt), (516, "vision")): meta[off:off + len(s)] = s.encode()
    facets = sorted(((W.file_spelling(n), f) for n, f in fac.items()), key=lambda t: t[0].encode())
    def fval(f):
        attrs = [(1, f[0]), (2, f[1]), (17, f[2])] + ([(15, f[3])] if f[3] else [])
        return struct.pack("<HHH", 0, 0, len(attrs)) + b"".join(struct.pack("<HH", a, v) for a, v in attrs)
    appear = [(b"UIAppearanceAny", struct.pack("<H", 0))]
    B = [("CARHEADER", bytes(hdr)), ("RENDITIONS", None), (None, None), ("FACETKEYS", None), (None, None), ("APPEARANCEKEYS", None), (None, None)]
    nxt = len(B) + 1
    def pairs(items):
        nonlocal nxt
        out = []
        for k, v in items: out.append((nxt + 1, nxt)); B.append((None, k)); B.append((None, v)); nxt += 2
        return out
    ap_e = pairs(appear); fc_e = pairs([(n.encode(), fval(f)) for n, f in facets])
    B.append(("KEYFORMAT", b"tmfk" + struct.pack("<II", 0, len(kf)) + b"".join(struct.pack("<I", t) for t in kf))); nxt += 1
    rn_e = W.rendition_pairs(pairs, rend); B.append(("EXTENDED_METADATA", bytes(meta)))
    def put(i, vname, entries, keys):
        fixed = len({len(k) for k in keys}) == 1
        B[i] = (vname, W.tree(i + 2, 4096, len(entries), 0, len(keys[0]) if fixed else 0xFFFFFFFF)); B[i + 1] = (None, W.leaf(entries, 4096, keys if fixed else None))
    put(1, "RENDITIONS", rn_e, [k for k, _ in rend]); put(3, "FACETKEYS", fc_e, [n.encode() for n, _ in facets]); put(5, "APPEARANCEKEYS", ap_e, [k for k, _ in appear])
    n = len(kf); hi = len(B) + 1; B.append(("BITMAPKEYS", None)); B.append((None, None)); ents = []
    for ident in W.bitmap_order(rend, kf, bmk):
        marker, im, mask = bmk[ident]
        B.append((None, struct.pack("<13I" if icon else "<12I", 1, 0, 4 * n + 4, n, 0xFFFFFFFF, 1, marker, im, *(1, mask) if icon else (1,), 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF))); ents.append((len(B), ident))
    ents.sort(key=lambda e: e[1])
    B[hi - 1] = ("BITMAPKEYS", W.tree(hi + 1, 1024, len(bmk), 1, 0)); B[hi] = (None, W.leaf(ents, 1024))
    return W.bom(B)

def compile_catalogues(docs, mdt="1.0", app_icon=None, platform="xros", textures=True):
    """Return (Assets.car bytes or None when nothing is selected, partial Info.plist dict). Raises CarError. textures=False leaves the layer texture renditions out (the self-test of the rest is quicker)."""
    if platform not in PLATFORMS: raise CarError(docs[0] if docs else ".", f"unsupported platform '{platform}' (xros, xrsimulator)")
    found, imgs, cols = [], {}, {}
    for doc in docs:
        if not os.path.isdir(doc): raise CarError(doc, "asset catalogue not found")
        for n in sorted(os.listdir(doc)):
            p = os.path.join(doc, n); stem, ext = os.path.splitext(n)
            if not os.path.isdir(p): continue
            if ext == ".imageset": imgs.setdefault(stem, p)
            elif ext == ".colorset": cols.setdefault(stem, p)
            elif ext == ".solidimagestack": found.append((stem, p))
            else: raise CarError(p, f"unsupported asset type '{ext or 'folder'}' ({n}); this visionOS writer compiles .solidimagestack app icons, .imageset and .colorset only (7.INIX-149, 7.INIX-289)")
    if app_icon and not any(s == app_icon for s, _ in found): raise CarError(docs[0], f"app icon '{app_icon}' not found in the catalogue")
    todo = [p for s, p in found if s == app_icon]
    if len(todo) > 1: raise CarError(docs[0], f"app icon '{app_icon}' appears in more than one catalogue")
    images, colours = [load_image(p, n) for n, p in sorted(imgs.items())], [load_colour(p, n) for n, p in sorted(cols.items())]
    if not todo and not images and not colours: return None, {}
    layers = load_stack(todo[0], app_icon) if todo else []
    for l in layers:
        if l[3] != l[4] or l[3] not in MEASURED_SIZES: raise CarError(todo[0], f"layer image is {l[3]}x{l[4]} px: this writer has only square layers of {', '.join(map(str, MEASURED_SIZES))} px (unicar.py has every size)")
    if len({l[3] for l in layers}) > 1: raise CarError(todo[0], "the layers of one stack differ in size: only equal layers were measured against actool")
    if len(layers) > MAX_LAYERS: raise CarError(todo[0], f"{len(layers)} layers: only two or three were measured against actool")
    return write_car(app_icon if todo else None, layers, mdt, images, colours, textures), ({"CFBundleIcons": {"CFBundlePrimaryIcon": app_icon}} if todo else {})

def main(argv):
    docs, o, i = [], {}, 0
    valued = {"--compile", "--minimum-deployment-target", "--app-icon", "--platform", "--output-partial-info-plist", "--fixture"}
    while i < len(argv):
        a = argv[i]
        if a in valued and i + 1 < len(argv): o[a] = argv[i + 1]; i += 2
        elif a == "--xcode" and i + 1 < len(argv): W.set_xcode(argv[i + 1]); i += 2
        elif a == "--self-test": i += 1
        elif a.startswith("--"): sys.exit(f"visioncar: unknown option {a}")
        else: docs.append(a); i += 1
    if "--fixture" in o: fixtures(o["--fixture"]); return 0
    if "--self-test" in argv: self_test(); return 0
    if not docs or "--compile" not in o: sys.exit(__doc__)
    try: car, partial = compile_catalogues(docs, o.get("--minimum-deployment-target", "1.0"), o.get("--app-icon"), o.get("--platform", "xros"))
    except CarError as e: print(e, file=sys.stderr); return 1
    os.makedirs(o["--compile"], exist_ok=True)
    if car: open(os.path.join(o["--compile"], "Assets.car"), "wb").write(car)
    if "--output-partial-info-plist" in o: plistlib.dump(partial, open(o["--output-partial-info-plist"], "wb"), fmt=plistlib.FMT_XML)
    return 0

# ---- self-test: fixtures and the writer against the oracle cars committed in examples/asset-oracle/v149-* ----
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
FIXTURES = {"examples/visionos-lab/Assets.xcassets": "Assets.xcassets", "examples/asset-fixtures-vision/two.xcassets": "two.xcassets", "examples/asset-fixtures-vision/one.xcassets": "one.xcassets"}

_lzfse_unpack = W.lzfse.decode  # stored, LZVN and FSE blocks (4.INIX-234)

def _decode(csi):
    """Pixels of a layout 12 or 0 rendition written with LZFSE or deepmap2 (the inverse of W.mlec and mlec_chunks)."""
    tl, = struct.unpack("<I", csi[168:172]); d = csi[184 + tl:]; ver, typ, cnt = struct.unpack("<III", d[4:16])
    if typ == 0: return d[16:16 + cnt]
    if typ == 11: w, h, rows = W.csi_pixels(csi); return b"".join(r + bytes((w * 4 + 31) // 32 * 32 - len(r)) for r in rows)  # 4.INIX-234: layers are deepmap2 when they have at most 256 colours
    if ver == 2: return _lzfse_unpack(d[16:16 + cnt])
    q, out = 20, b""
    for _ in range(cnt):
        _, _, rows, ln = struct.unpack("<IIII", d[q:q + 16]); out += _lzfse_unpack(d[q + 16:q + 16 + ln]); q += 16 + ln + 4
    return out

def _renditions(data):
    import car
    b = car.Bom(data); return b, {b.block(k): b.block(v) for k, v in b.tree("RENDITIONS")}

def self_test():
    import car, hashlib, shutil, tempfile
    rd = lambda *p: open(os.path.join(ROOT, *p), "rb").read()
    ro = lambda *p: open(W.oracle_path(ROOT, *p), "rb").read()  # 4.INIX-498: the oracle of the selected Xcode mode
    # 1. the committed fixtures are what --fixture writes (PNGs compared by pixels: zlib output differs between builds)
    with tempfile.TemporaryDirectory() as t:
        fixtures(t)
        for rel, name in FIXTURES.items():
            for r, _, fs in os.walk(os.path.join(t, name)):
                for f in fs:
                    mine, committed = os.path.join(r, f), os.path.join(ROOT, rel, os.path.relpath(r, os.path.join(t, name)), f)
                    if f.endswith(".png"): assert W.png_decode(open(mine, "rb").read()) == W.png_decode(open(committed, "rb").read()), committed
                    else: assert open(mine, "rb").read() == open(committed, "rb").read(), committed
    # 2. the two- and three-layer icons against actool
    for cat, ora, layers in (("examples/asset-fixtures-vision/two.xcassets", "v149-two", 2), ("examples/visionos-lab/Assets.xcassets", "v149-lab", 3)):
        folder = os.path.join(ROOT, cat); data, partial = compile_catalogues([folder], "1.0", "AppIcon")
        ref = ro(ora, "car", "Assets.car"); mine, ref_ = car.parse(data), car.parse(ref)
        for k in ("header", "keyformat", "appearances", "facets"): assert mine[k] == ref_[k], (ora, k)
        assert partial == plistlib.loads(ro(ora, "partial.plist")), ora
        bm, bc = _renditions(data); rm, rc = _renditions(ref)
        for n in ("FACETKEYS", "APPEARANCEKEYS", "KEYFORMAT"): assert bm.block(bm.vars[n]) == rm.block(rm.vars[n]), (ora, n)
        assert bm.block(bm.vars["EXTENDED_METADATA"])[260:772] == rm.block(rm.vars["EXTENDED_METADATA"])[260:772], ora  # deployment target and platform
        assert len(bc) == layers + 2 + 4 * layers and set(bc) == set(rc), ora  # the four texture renditions per layer are written now (7.INIX-237)
        for n in ("BITMAPKEYS",): assert bm.block(bm.vars[n]) == rm.block(rm.vars[n]), (ora, n)  # dimension1 mask 7 for the layers
        for k, c in bc.items():  # header and TLVs equal to actool's, except the data length and the grey layer, which actool stores as Gray
            tl, = struct.unpack("<I", c[168:172]); o = rc[k]
            if o[24:28] == b" 8AG": assert o[24:28] == c[24:28] and W.ga8_bytes(c) == W.ga8_bytes(o), (ora, "GA8", k.hex())  # 7.INIX-238: the grey layer decodes to actool's bytes
            assert c[:180] == o[:180] and c[184:184 + tl] == o[184:184 + tl], (ora, k.hex())
            lay = struct.unpack("<H", c[36:38])[0]
            if lay in (1018, 1007): assert c == o, (ora, lay)  # the stack and the texture metadata byte for byte
            if lay == 1008:  # decoded textures: the distance field and the normals bit for bit (7.INIX-237, 4.INIX-389)
                dim = struct.unpack("<H", k[10:12])[0]; mp, rp = _decode(c), _decode(o); assert len(mp) == len(rp) == 1024 * 1024 * (4 if dim == 1 else 2), (ora, dim)
                assert mp == rp, (ora, "distance field" if dim == 1 else "normals", k.hex())
        flat = [c for c in bc.values() if struct.unpack("<H", c[36:38])[0] == 0][0]
        assert hashlib.sha256(_decode(flat)).hexdigest() == ro(ora, "flattened.sha256").split()[0].decode(), ora  # pixel-exact
        src = [(W.pixels_bgra(rgba, w, h), w, h) for *_, w, h, rgba in load_stack(os.path.join(folder, "AppIcon.solidimagestack"), "AppIcon") if not W.is_gray(rgba)]
        lay12 = {k: c for k, c in bc.items() if struct.unpack("<H", c[36:38])[0] == 12 and c[24:28] != b" 8AG"}
        cs = {k: CD.streams(c) for k, c in lay12.items()}
        for k, ss in cs.items(): assert ss is None or ss == CD.streams(rc[k]), (ora, "colour deepmap2", k.hex())  # 7.INIX-440: the decoded band streams equal actool's
        ws = [None if W.deepmap2([px[y * stride:y * stride + 4 * w] for y in range(h)], w, h) else CD.pixel_streams(px, h, w, stride) for (px, stride), w, h in src]  # the palette form comes first
        assert sorted(_decode(c) for k, c in lay12.items() if cs[k] is None) == sorted(px for ((px, _), w, h), s in zip(src, ws) if s is None), ora  # layers decode to their PNG pixels
        assert sorted(s for s in cs.values() if s is not None) == sorted(s for s in ws if s is not None), ora  # the lossy colour layers decode to the streams of their PNG pixels
        r = car.compare(mine, ref_, True); assert r["identical"], (ora, r)  # the grey layer is GA8 now, as in actool
        assert data == ref, (ora, "the whole car is byte-equal to actool's (4.INIX-504)")
    # 2b. the texture renditions are not written with textures=False; the rest of the car is the same
    nt, _ = compile_catalogues([os.path.join(ROOT, "examples/asset-fixtures-vision/two.xcassets")], "1.0", "AppIcon", textures=False); assert len(_renditions(nt)[1]) == 4
    # 3. refusals
    def refuse(cat, want, icon="AppIcon", **kw):
        try: compile_catalogues([cat], "1.0", icon, **kw)
        except CarError as e: assert want in str(e), (cat, str(e)); return
        raise AssertionError("accepted: " + cat)
    fx = os.path.join(ROOT, "examples/asset-fixtures-vision")
    assert compile_catalogues([os.path.join(fx, "one.xcassets")], "AppIcon", "xrsimulator")[0]
    refuse(os.path.join(fx, "two.xcassets"), "not found in the catalogue", icon="Other")
    refuse(os.path.join(fx, "two.xcassets"), "unsupported platform", platform="macosx")
    refuse(os.path.join(fx, "missing.xcassets"), "asset catalogue not found")
    with tempfile.TemporaryDirectory() as t:
        os.makedirs(os.path.join(t, "Icon.appiconset")); refuse(t, "unsupported asset type")
    with tempfile.TemporaryDirectory() as t:
        fixtures(t); stack = os.path.join(t, "two.xcassets", "AppIcon.solidimagestack")
        open(os.path.join(stack, "Back.solidimagestacklayer", "Content.imageset", "layer.png"), "wb").write(png(16, 16, bytes(16 * 16 * 4)))
        refuse(os.path.join(t, "two.xcassets"), "layer image is 16x16 px: this writer has only square layers of 32, 1024 px")
        c = json.load(open(os.path.join(stack, "Contents.json"))); c["layers"] = [{"filename": f"L{i}.solidimagestacklayer"} for i in range(4)]; json.dump(c, open(os.path.join(stack, "Contents.json"), "w"))
        for i in range(4): shutil.copytree(os.path.join(stack, "Front.solidimagestacklayer"), os.path.join(stack, f"L{i}.solidimagestacklayer"))
        refuse(os.path.join(t, "two.xcassets"), "only two or three were measured")
    # 3b. image sets and colour sets (7.INIX-289) against the visionOS whole-catalogue oracle: the colour rendition, facets and rendition keys equal; the image rendition equals
    # except the layout (actool packs it into an atlas, layout 1003; the writer stores layout 12)
    fixt = os.path.join(ROOT, "examples/asset-fixtures/visionos.xcassets"); ora = ro("visionos-whole", "car", "Assets.car")
    with tempfile.TemporaryDirectory() as t:
        cat = os.path.join(t, "A.xcassets"); os.makedirs(cat)
        for n in ("Colour-Vision.colorset", "Image-Vision.imageset"): shutil.copytree(os.path.join(fixt, n), os.path.join(cat, n))
        data, p0 = compile_catalogues([cat], "1.0"); assert p0 == {}
        mine, ref_ = car.parse(data), car.parse(ora); bm, bc = _renditions(data); rm, rc = _renditions(ora)
        assert mine["keyformat"] == [k for k in ref_["keyformat"] if k != "dimension1"] and mine["appearances"] == ref_["appearances"]
        for n in ("Colour-Vision", "Image-Vision"): assert mine["facets"][n] == ref_["facets"][n], n
        assert set(mine["facets"]) == {"Colour-Vision", "Image-Vision"} and len(bc) == 2
        by = lambda c, f: [r for r in c["renditions"] if r["facet"] == f and r["layout"] in (12, 1003, 1009)][0]
        for n in ("Colour-Vision", "Image-Vision"):
            a_, b_ = by(mine, n), by(ref_, n); drop = lambda r: {k: v for k, v in r["key"].items() if k != "dimension1"}
            assert drop(a_) == drop(b_) and a_["name"] == b_["name"] and a_["pixel_format"] == b_["pixel_format"] and a_["scale_pct"] == b_["scale_pct"] and a_["flags"] == b_["flags"], n
        assert by(mine, "Colour-Vision")["layout"] == by(ref_, "Colour-Vision")["layout"] == 1009 and by(mine, "Image-Vision")["layout"] == 12
        colour = [c for c in bc.values() if struct.unpack("<H", c[36:38])[0] == 1009][0]; assert colour in rc.values()  # byte for byte
        image = [c for c in bc.values() if struct.unpack("<H", c[36:38])[0] == 12][0]
        assert _decode(image) == W.pixels_bgra(W.png_decode(open(os.path.join(fixt, "Image-Vision.imageset", "v.png"), "rb").read())[2], 32, 32)[0]
        for rel, edit, want in (("Colour-Vision.colorset", lambda c: c["colors"][0]["color"].update({"color-space": "display-p3"}), "colour space"),
                                ("Colour-Vision.colorset", lambda c: c["colors"][0].update({"idiom": "universal"}), "entry or attributes"),
                                ("Colour-Vision.colorset", lambda c: c["colors"][0]["color"]["components"].update({"red": "2"}), "outside 0 to 1"),
                                ("Image-Vision.imageset", lambda c: c["images"][0].update({"scale": "1x"}), "scale 2x"),
                                ("Image-Vision.imageset", lambda c: c["images"].append(dict(c["images"][0])), "scale 2x")):
            f = os.path.join(cat, rel, "Contents.json"); orig = open(f).read(); c = json.loads(orig); edit(c); json.dump(c, open(f, "w")); refuse(cat, want, icon=None); open(f, "w").write(orig)
        # the same catalogue with an icon holds all three kinds; the stack wins the key format
        two = os.path.join(t, "B.xcassets"); shutil.copytree(os.path.join(fx, "two.xcassets"), two)
        for n in ("Colour-Vision.colorset", "Image-Vision.imageset"): shutil.copytree(os.path.join(fixt, n), os.path.join(two, n))
        d3, p3 = compile_catalogues([two], "1.0", "AppIcon", textures=False); assert len(_renditions(d3)[1]) == 4 + 2 and car.parse(d3)["keyformat"] == ref_["keyformat"] and p3 == {'CFBundleIcons': {'CFBundlePrimaryIcon': 'AppIcon'}}
        assert main([cat, "--compile", os.path.join(t, "o"), "--platform", "xrsimulator"]) == 0 and os.path.exists(os.path.join(t, "o", "Assets.car"))
    # 3b2. 7.INIX-310: whole cars of image-only, colour-only and mixed catalogues (no app icon) against actool 24127 (examples/asset-oracle/v289-*, workflow scope vision310): the key format has no dimension1
    # (so the by-analogy format of 7.INIX-289 holds), and every BOM tree and rendition equals but the provenance strings (header 20..276, metadata 772..); since 7.INIX-445 the image's deepmap2 payload equals too (the LZVN encoder is Apple's)
    for n, sets in (("image", ("Image-Vision.imageset",)), ("colour", ("Colour-Vision.colorset",)), ("mixed", ("Image-Vision.imageset", "Colour-Vision.colorset"))):
        with tempfile.TemporaryDirectory() as t:
            cat = os.path.join(t, "A.xcassets"); os.makedirs(cat)
            for d_ in sets: shutil.copytree(os.path.join(fixt, d_), os.path.join(cat, d_))
            mine = compile_catalogues([cat], "1.0")[0]
        ref = ro("v289-" + n, "car", "Assets.car"); bm, br = car.Bom(mine), car.Bom(ref); assert len(mine) == len(ref) or n != "colour", n
        assert car.parse(mine)["keyformat"] == car.parse(ref)["keyformat"] and "dimension1" not in car.parse(ref)["keyformat"], n
        assert bm.vars.keys() == br.vars.keys(), n
        for v in bm.vars:
            a_, b_ = bm.block(bm.vars[v]), br.block(br.vars[v])
            if v == "CARHEADER": a_, b_ = (a_[:20] + a_[276:], b_[:20] + b_[276:]) if W.oracle_is_27(ROOT, "v289-" + n) or W.XCODE == 26 else (a_[:4] + a_[8:20] + a_[276:], b_[:4] + b_[8:20] + b_[276:])  # a mode 27 run against a probe car of Xcode 26 ignores the CoreUI version word
            if v == "EXTENDED_METADATA": a_, b_ = a_[:772], b_[:772]
            if v in ("RENDITIONS", "FACETKEYS", "APPEARANCEKEYS", "BITMAPKEYS"):
                ta, tb = bm.tree(v), br.tree(v); assert len(ta) == len(tb), (n, v)
                for (ka, va), (kb, vb) in zip(ta, tb):
                    x_, y_ = bm.block(va), br.block(vb)
                    if v == "RENDITIONS" and struct.unpack("<H", x_[36:38])[0] == 12: assert x_ == y_ and _decode(x_) == _decode(y_), n  # image: byte for byte
                    else: assert (ka == kb if v == "BITMAPKEYS" else bm.block(ka) == br.block(kb)) and x_ == y_, (n, v)  # BITMAPKEYS keys are the name identifiers themselves
            else: assert a_ == b_, (n, v)
    # 3c. atlas packing (7.INIX-311) against actool 24127 probe cars (examples/asset-oracle/v311-*, workflow scope vision311): the atlas members (layout 1003) and sheets (1004) equal except the payload,
    # key format, facets and BITMAPKEYS equal. Not equal, as for watchOS: a-four-classes (actool stores the grey members as GA8, the writer as ARGB; sheets and rectangles are compared instead).
    # a-many (95 equal 20 px members: actool cuts after 91) is compared too since 4.INIX-383
    import make_oracle_311, parity141, selftest_atlas
    with tempfile.TemporaryDirectory() as t:
        for n, members in make_oracle_311.probes().items():
            make_oracle_311.write(t, n, members); o = W.oracle_path(ROOT, "v311-" + n, "car", "Assets.car")
            if not os.path.exists(o): continue
            data, _ = compile_catalogues([os.path.join(t, n + ".xcassets")], "1.0", "AppIcon" if n[0] == "i" else None, textures=False); ref = open(o, "rb").read()
            m_, r_ = car.parse(data), car.parse(ref); bm_, br_ = car.Bom(data), car.Bom(ref)
            assert m_["keyformat"] == r_["keyformat"] and m_["facets"] == r_["facets"], n
            assert [bm_.block(v) for _, v in bm_.tree("BITMAPKEYS")] == [br_.block(v) for _, v in br_.tree("BITMAPKEYS")], n
            if n == "a-four-classes":
                open(os.path.join(t, "m.car"), "wb").write(data); assert selftest_atlas.oracle_atlases(os.path.join(t, "m.car")) == selftest_atlas.oracle_atlases(o), n
                # 7.INIX-238, 4.INIX-415: both grey sheets (2.0.1 first form, 2.1.1 second form) equal actool's: pixel format, header, tlvs, the deepmap2 header bytes and the decoded GA8 bytes; the four grey members are GA8
                for cls, form in ((b"2.0.1", 3), (b"2.1.1", 2)):
                    sheet = lambda b_: [b_.block(v) for _, v in b_.tree("RENDITIONS") if b_.block(v)[40:61] == b"ZZZZPackedAsset-" + cls]
                    (cm,), (co,) = sheet(bm_), sheet(br_); tl_, = struct.unpack("<I", cm[168:172])
                    assert cm[24:28] == co[24:28] == b" 8AG" and cm[:180] == co[:180] and cm[184:184 + tl_] == co[184:184 + tl_] and W.ga8_bytes(cm) == W.ga8_bytes(co), (n, cls)
                    assert cm[184 + tl_ + 36] == co[184 + tl_ + 36] == form and cm[184 + tl_:][4:12] == co[184 + tl_:][4:12], (n, cls)
                assert sum(bm_.block(v)[24:28] == b" 8AG" and bm_.block(v)[36:38] == b"\xeb\x03" for _, v in bm_.tree("RENDITIONS")) == 4, n
            else: assert parity141.atlas_parts(data) == parity141.atlas_parts(ref), n
    # 4. the command line writes the car (with its deployment target) and the plist, and fails like actool on a one-layer icon
    with tempfile.TemporaryDirectory() as t:
        assert main([os.path.join(fx, "two.xcassets"), "--compile", t, "--app-icon", "AppIcon", "--minimum-deployment-target", "2.0", "--platform", "xrsimulator", "--output-partial-info-plist", os.path.join(t, "p.plist")]) == 0
        b1 = car.Bom(open(os.path.join(t, "Assets.car"), "rb").read()); assert b1.block(b1.vars["EXTENDED_METADATA"])[260:263] == b"2.0"
        assert plistlib.load(open(os.path.join(t, "p.plist"), "rb")) == partial
        assert main([os.path.join(fx, "one.xcassets"), "--compile", os.path.join(t, "x"), "--app-icon", "AppIcon"]) == 1 and not os.path.exists(os.path.join(t, "x"))
    print("ok")

if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
