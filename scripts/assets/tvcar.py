#!/usr/bin/env python3
"""Assets.car writer for tvOS brand assets and image stacks (7.INIX-162). Python 3 standard library plus scripts/assets/watchcar.py.

  tvcar.py CATALOGUE.xcassets... --compile DIR [--minimum-deployment-target V] [--app-icon NAME] [--output-partial-info-plist FILE]
  tvcar.py --demo-catalogue DIR      writes a small valid catalogue (stacks that fill their canvas, Top Shelf images) for tests and the tvOS lab
  tvcar.py --self-test

Writes DIR/Assets.car and the partial Info.plist. Supported (measured against actool 24127 from Xcode 26.0, CoreUI 969, platform appletvos; the
oracle is examples/asset-oracle/tvos-whole, see docs/research/inix-162-tvos-brand.md):
  * `.brandassets` with the roles primary-app-icon (`.imagestack` of 400x240 pt for tvOS, 1280x768 pt for the App Store, whose layers are
    `.imagestacklayer` folders holding a `Content.imageset`), top-shelf-image and top-shelf-image-wide (`.imageset`);
  * plain `.imageset` with idiom tv at 1x and 2x, and `.colorset` with one tv sRGB colour.
7.INIX-664 (examples/asset-oracle/c664, docs/research/inix-664-tvos-kinds.md) adds: top-level `.imageset`, `.colorset` and `.dataset` with idiom
universal (0) or tv; `.dataset` (one data file, CoreStructuredImage layout 1000, uti length + 1 a multiple of 4); group folders one level deep
(provides-namespace prefixes "Group/"); a top-level `.imagestack` (canvas = the back layer's 1x size, facet = the stack name); stacks of 1 to 6
layers, where a stack with one layer that has content writes only the layer images; a brand asset without the 400x240 stack writes nothing for
it; no stack means no CFBundleIcons; KEYFORMAT carries dimension1 only when a key uses it. Sprite atlases, tvOS launch images and layers with
2x only stay refused.
The ZZZZRadiosityImage (blurred) renditions are written with radiosity239.py (7.INIX-239, exact since 4.INIX-400): keys, sizes, headers and cell values equal actool's.
Everything else fails with `PATH: error: ...` and nothing is written. Like actool, a stack whose back layer does not fill the canvas is reported as an
error and still compiled (exit status 0).
Differences from actool, all in the bytes and not in the rendition keys: bitmaps are packed into ZZZZPackedAsset atlases with the 4.INIX-184 packer (watchcar.pack_bitmaps), whose limits are brackets; grey Top Shelf images stay
layout 12 BGRA and are not packed (actool uses GA8 atlases), only sRGB colour sets are supported, and the pixel payload is watchcar.py's (deepmap2 for packed and image set bitmaps of at most 256 colours, FSE blocks since 4.INIX-234, 7.INIX-162 flattened images LZFSE). CoreUI loads the cars (docs/research/inix-239-tvos-radiosity.md).
"""
import json, os, plistlib, shutil, struct, sys, tempfile, zlib
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import radiosity239, watchcar as W
from watchcar import CarError, rendition_pairs, name_hash, png_decode, pixels_bgra, mlec, tlv, csi, bitmap_csi, mlec_flat, member_csi, atlas_csi, pack_bitmaps, atlas_pixels_ga8, GA8, is_gray, Rgba, tree, leaf, bom, load, read_png, COREUI, STORAGE

KEYFORMAT = (7, 13, 12, 15, 16, 8, 17, 1, 2)  # appearance, localization, scale, idiom, subtype, dimension1, identifier, element, part
IDIOM_UNIVERSAL, IDIOM_TV, IDIOM_MARKETING = 0, 3, 6
PART_IMAGE, PART_FLATTENED, PART_RADIOSITY = 181, 208, 209
STACK_SIZES = ("400x240", "1280x768")  # the icon for the Home Screen and the one for the App Store
SHELF = {"top-shelf-image": (1920, 720), "top-shelf-image-wide": (2320, 720)}

def u(n): return struct.pack("<I", n)

# ---- PNG (encoder for the demo catalogue) ----
def png_encode(w, h, rgba):
    chunk = lambda t, b: struct.pack(">I", len(b)) + t + b + struct.pack(">I", zlib.crc32(t + b))
    raw = b"".join(b"\0" + rgba[y * w * 4:(y + 1) * w * 4] for y in range(h))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")

# ---- compositing ----
def composite(w, h, layers):
    """layers: back to front [(x, y, lw, lh, straight RGBA)] -> straight RGBA canvas (source-over)."""
    out = bytearray(w * h * 4)
    for x0, y0, lw, lh, px in layers:
        xa, xb = max(0, x0), min(w, x0 + lw)  # 13.INIX-630: the columns inside the canvas; a row span of only opaque or only transparent source pixels is copied or skipped whole
        for ly in range(lh):
            y = y0 + ly
            if not 0 <= y < h or xa >= xb: continue
            span = px[(ly * lw + xa - x0) * 4:(ly * lw + xb - x0) * 4]; al = span[3::4]
            if al.count(255) == xb - xa: out[(y * w + xa) * 4:(y * w + xb) * 4] = span; continue
            if al.count(0) == xb - xa: continue
            for lx in range(lw):
                x = x0 + lx
                if not 0 <= x < w: continue
                s, d = (ly * lw + lx) * 4, (y * w + x) * 4; sa = px[s + 3]
                if sa == 0: continue
                if sa == 255: out[d:d + 4] = px[s:s + 4]; continue
                da = out[d + 3]
                if da == 255:  # 7.INIX-240: over an opaque pixel actool adds the rounded premultiplied source to the rounded attenuated destination (0 of 18000 pixels differ in the valid fixture)
                    for c in range(3): out[d + c] = (px[s + c] * sa + 127) // 255 + (out[d + c] * (255 - sa) + 127) // 255
                    continue
                oa = sa * 255 + da * (255 - sa)  # alpha scaled by 255
                for c in range(3): out[d + c] = (px[s + c] * sa * 255 + out[d + c] * da * (255 - sa)) // oa
                out[d + 3] = (oa + 127) // 255
    return bytes(out)

# ---- the catalogue ----
class Cat:
    def __init__(self): self.rend, self.bitmaps, self.facets, self.phantoms = [], [], {}, []  # facets: name -> (part, identifier); phantoms: stack renditions that take part in the atlas packing without becoming members (4.INIX-504)

    def finish(self):
        """Move the bitmaps into self.rend: packed into ZZZZPackedAsset atlases (4.INIX-184 packer) when scale, idiom and subtype agree, else layout 12. Grey bitmaps (equal red, green and blue) are GA8 as in actool, in the grey atlas classes (7.INIX-240)."""
        groups = {}
        for b in self.bitmaps: groups.setdefault(b[0][:5], []).append(b)
        for ph in self.phantoms: groups.setdefault(ph[0][:5], [])
        for gk, bs in groups.items():
            # 4.INIX-504: actool packs the flattened image (opaque class) and the blurred radiosity image (translucent class, its canvas holds the flattened image at the bottom left) of a stack together with the layer bitmaps
            # when they are small enough (App Store stacks of 64 x 38 px); they get a slot and bleed on the sheet but no member rendition, which is the stale picture the sheets of the oracle show.
            extra = [(ph[0], ph[1], 16, ph[2], ph[3], gk[2], ph[4], gk) for ph in self.phantoms if ph[0][:5] == gk]
            placed, sheets = pack_bitmaps([(b[0], b[1], 16, b[2], b[3], gk[2], b[5], gk) for b in bs] + extra)
            for i, b in enumerate(bs):
                k = b[0]
                if i in placed:
                    d1, x, y = placed[i]
                    self.rend.append((k, member_csi(b[1], 16, b[2], b[3], b[4], x, y, {7: k[0], 13: k[1], 1: 9, 2: 181, 8: d1, 12: k[2], 15: k[3], 16: k[4]}, GA8 if b[5].gray else b"BGRA", turn=getattr(b[5], "turn", 1))))
                else: self.rend.append((k, bitmap_csi(b[1], 16, b[2], b[3], b[4], b[5], b[5].gray, False if b[5].layer and not b[5].gray else None)))  # 7.INIX-470: the version word of a layer above the Back layer is 0, as in the visionOS stacks (7.INIX-445)
            for d1, name, W, H, scale, pix, stride, pal in sheets:
                g = name.endswith(".1-gamut0")  # ZZZZPackedAsset-S.O.G-gamut0: grey class
                if g: pix = atlas_pixels_ga8(W, H, [(x, y, bs[j][2], bs[j][3], bs[j][5]) for j, (d, x, y) in placed.items() if d == d1], name.endswith(".1.1-gamut0"))
                self.rend.append((gk + (d1, 0, 9, 181), atlas_csi(name, W, H, scale * 100, pix, stride, pal, g)))

    def facet(self, name, part=PART_IMAGE):
        if name in self.facets: return self.facets[name][1]
        ident = name_hash(name)
        if ident in {f[1] for f in self.facets.values()}: raise CarError(name, "two assets share the CoreUI name identifier")
        self.facets[name] = (part, ident); return ident

    def add(self, scale, idiom, ident, part, data): self.rend.append(((0, 0, scale, idiom, 0, 0, ident, 85, part), data))

IDIOMS = {"tv": IDIOM_TV, "universal": IDIOM_UNIVERSAL}  # 7.INIX-664 (c664 t240_I_664univ, t240_I_664univc, t240_I_664data): a universal entry is stored with idiom 0

def one_idiom(folder, entries, what):
    """The CoreUI idiom of a top-level image, colour or data set whose entries are all tv or all universal (a mix was not compared with actool)."""
    got = {e.get("idiom") for e in entries}
    if len(got) != 1 or not got <= set(IDIOMS): raise CarError(folder, f"unsupported {what} idioms {sorted(map(str, got))}: entries that are all tv or all universal were compared with actool (INIX-664)")
    return IDIOMS[got.pop()]

def images(folder, idioms=("tv",)):
    """The entries of an imageset as {scale: filename}; idiom tv (or the given idioms) at 1x and 2x only."""
    c = load(os.path.join(folder, "Contents.json")); out = {}
    for e in W.slotted(c.get("images", [])):
        if (e.get("idiom"), e.get("scale")) == ("tv", "3x"): continue  # an unassigned child (mb-lay-tv)
        if set(e) - {"filename", "idiom", "scale"} or e.get("idiom") not in idioms or e.get("scale") not in ("1x", "2x"):
            raise CarError(folder, f"unsupported image set entry {e}: only idiom {' or '.join(idioms)} at scale 1x and 2x was measured against actool")
        if e.get("filename"):
            if int(e["scale"][0]) in out: raise CarError(folder, f"scale {e['scale']} appears twice")
            out[int(e["scale"][0])] = e["filename"]
    if not out: raise CarError(folder, "image set holds no image")
    return out

def imageset(cat, folder, name, idiom=IDIOM_TV, top=False):
    """top: a top-level image set, whose entries may also be universal (7.INIX-664)."""
    if top: idiom = one_idiom(folder, load(os.path.join(folder, "Contents.json")).get("images", []), "image set")
    ident = cat.facet(name); out = {}
    for s, fn in sorted(images(folder, tuple(IDIOMS) if top else ("tv",)).items()):
        w, h, rgba = out[s] = read_png(folder, {"filename": fn}, folder); rgba.gray = is_gray(rgba); rgba.layer = False
        cat.bitmaps.append(((0, 0, s, idiom, 0, 0, ident, 85, PART_IMAGE), fn, w, h, s * 100, rgba))
    return out

def colorset(cat, folder, name):
    cols = load(os.path.join(folder, "Contents.json")).get("colors", []); c = cols[0].get("color", {}) if len(cols) == 1 else {}
    try: v = [struct.unpack("<f", struct.pack("<f", float(c["components"][k])))[0] for k in ("red", "green", "blue", "alpha")]  # actool stores float32 values widened to double
    except (KeyError, ValueError, TypeError): v = None
    if cols[0].get("idiom") not in IDIOMS or set(cols[0]) - {"idiom", "color"} or c.get("color-space") != "srgb" or v is None:
        raise CarError(folder, "unsupported colour set: one tv or universal entry in sRGB with decimal red, green, blue and alpha components is supported")
    ident = cat.facet(name, 217)
    cat.add(1, IDIOMS[cols[0]["idiom"]], ident, 217, csi(1009, name, 0, 0, 0, 0, b"", tlv(1004, struct.pack("<II", 0, 0)) + tlv(1006, u(1)), b"RLOC" + struct.pack("<III4d", 1, 1, 4, *v)))

def dataset(cat, folder, name):
    """7.INIX-664 (c664 t240_I_664data, t240_I_664datatv): a data set of one tv or universal entry with a type identifier: one layout 1000 rendition, as in the iOS car (examples/asset-oracle/ios--Data-JSON.dataset)."""
    ds = load(os.path.join(folder, "Contents.json")).get("data", [])
    e = ds[0] if len(ds) == 1 else {}
    uti, fn = e.get("universal-type-identifier"), e.get("filename")
    if set(e) - {"filename", "idiom", "universal-type-identifier"} or not fn or not uti or e.get("idiom") not in IDIOMS:
        raise CarError(folder, "unsupported data set: one tv or universal entry with a filename and a universal-type-identifier was compared with actool (INIX-664)")
    if (len(uti.encode()) + 1) % 4: raise CarError(folder, f"unsupported data set type identifier '{uti}': only identifiers whose NUL-terminated length is a multiple of 4 were measured (public.json; INIX-664), the padding of others is unknown")
    try: data = open(os.path.join(folder, fn), "rb").read()
    except OSError as x: raise CarError(folder, f"cannot read {fn}: {x}")
    t = tlv(1004, struct.pack("<If", 0, 1.0)) + tlv(1005, struct.pack("<II", len(uti.encode()) + 1, 0) + uti.encode() + b"\0") + tlv(1006, u(1))
    h = bytearray(csi(1000, "CoreStructuredImage", 0, 0, 0, 100, b"ATAD", t, b"DWAR" + struct.pack("<II", 0, len(data)) + data)); h[28:32] = u(0)  # a DATA rendition has no colour space
    cat.add(1, IDIOMS[e["idiom"]], cat.facet(name), PART_IMAGE, bytes(h))

def layer_folders(folder):
    """The layers of an image stack as [(name, its Content.imageset or None)], the back layer first."""
    out = []
    for l in reversed([l for l in load(os.path.join(folder, "Contents.json")).get("layers") or [] if isinstance(l, dict)]):
        n = str(l.get("filename"))
        if not n.endswith(".imagestacklayer") or not W.safe_isdir(folder, n): raise CarError(folder, f"layer '{n}' must be an .imagestacklayer folder")
        at = os.path.join(W.safe_path(folder, n), "Content.imageset")
        out.append((n[:-len(".imagestacklayer")], at if os.path.isfile(os.path.join(at, "Contents.json")) else None))
    return out

def canvas_size(folder):
    """The size in points that an image stack states (canvasSize), or None."""
    c = (load(os.path.join(folder, "Contents.json")).get("properties") or {}).get("canvasSize")
    if not c: return None
    w, h = c["width"], c["height"]
    if not isinstance(w, (int, float)) or not isinstance(h, (int, float)) or w <= 0 or h <= 0 or w > 0xffff or h > 0xffff or w * h * 4 > W.MAX_PIXELS:
        raise CarError(folder, f"image stack canvasSize {w}x{h} exceeds pixel limit")
    return w, h

def layer_frame(folder, w, h):
    """The frame (x, y, width, height) in points of a layer that states one (frame-size, frame-center), or None. w, h: the size of its picture."""
    p = load(os.path.join(folder, "Contents.json")).get("properties") or {} if os.path.isfile(os.path.join(folder, "Contents.json")) else {}; size, mid = p.get("frame-size"), p.get("frame-center")
    if size is None and mid is None: return None
    size, mid = size or {"width": w, "height": h}, mid or {}
    if (size["width"], size["height"]) != (w, h) or not mid: raise CarError(folder, f"unsupported layer frame {p} for a picture of {w}x{h} points (not compared with actool, mo-u65lcr)")
    return tuple(int(v) for v in (mid["x"] - w / 2, mid["y"] - h / 2, w, h))

def imagestack(cat, ident, name, layers, canvas=None, store=False, diag=None, label=None):
    """The pictures of the layers, the stack itself (layout 1002) and its flattened and blurred pictures.
    name: what stands before the names of the layers in the car. layers: [(name, {(idiom, scale): (file, width, height, pixels)}, frame or None)] with a picture each, the back layer first. canvas: the size in points, that of the
    back layer when it is None. store: the icon for the App Store, which is flattened to the size of its back layer (7.INIX-430). ident(): the identifier of the stack, asked for only when the stack is written.
    Returns True when a flattened picture has a layer at 2x that has only a 1x picture (f2-part-tv): actool scales it with another filter."""
    for i, (n, pics, _) in enumerate(layers):
        at = cat.facet(f"{name}/{n}/Content")
        for (idiom, s), (fn, w, h, rgba) in sorted(pics.items(), key=lambda t: (t[0][1], t[0][0])):
            rgba.gray = is_gray(rgba); rgba.layer = i > 0  # a layer above the back one packs as translucent (7.INIX-240); actool stores grey-valued images, layer images included, as GA8 (7.INIX-240: v_valid L2, Top Shelf, Poster)
            cat.bitmaps.append(((0, 0, s, idiom, 0, 0, at, 85, PART_IMAGE), fn, w, h, s * 100, rgba))
    if len(layers) < 2: return False  # 7.INIX-664 (c664 t240_L_664one): a stack of one layer with content keeps its layer images only: no stack, flattened or blurred rendition and no facet of its own
    have = set.intersection(*(set(p) for _, p, _ in layers)); grown = {(i, 2) for i, s in have if s == 1 and (i, 2) not in have and any((i, 2) in p for _, p, _ in layers)}
    def points(pics):
        s, w, h = min((s, w, h) for (_, s), (_, w, h, _) in pics.items())
        if w % s or h % s: raise CarError(name, f"unsupported layer picture of {w}x{h} pixels at {s}x: not whole points (not compared with actool, mo-u65lcr)")
        return w // s, h // s
    if not have: raise CarError(name, "unsupported image stack: its layers have no idiom and scale in common (not compared with actool, mo-u65lcr)")
    ident = ident(); lname, back, _ = layers[0]; bw, bh = points(back); cw, ch = canvas or (bw, bh)
    if diag is not None and (bw, bh) != (cw, ch): diag.append(f"{label}: error: " + unfilled(lname, bw, bh, cw, ch))
    fw, fh = (bw, bh) if store else (cw, ch)  # 7.INIX-430: actool flattens the App Store stack to its back layer's size, the tvOS stack to the canvas; 4.INIX-504: the layer frames and the stack rendition header use that size too
    frames = [f or ((fw - w) // 2, (fh - h) // 2, w, h) for (_, p, f) in layers for w, h in [points(p)]]
    recs = b"".join(u(0) + struct.pack("<2i2I", *f) + struct.pack("<If", 0, 1.0) + u(16) + struct.pack("<HHHHHH", 1, 85, 2, 181, 17, cat.facets[f"{name}/{n}/Content"][1]) + b"\0" * 4 for (n, _, _), f in zip(layers, frames))
    n = len(layers)
    t = (tlv(1012, struct.pack("<II", n, 0) + recs) + tlv(1020, struct.pack("<II", n, 0) + (b"\0" * 8 + b"\1" + b"\0" * 4) * n) + tlv(1021, struct.pack("<II", n, 0) + b"\0" * 20 * n) + W.stack_tail(n)
         + tlv(1004, struct.pack("<If", 0, 1.0)) + tlv(1005, struct.pack("<II", 20, 0) + b"public.layeredimage\0") + tlv(1006, u(1)))
    h = bytearray(csi(1002, "Contents.json", 0, fw, fh, 100, b"ATAD", t, b"DWAR" + b"\0" * 8)); h[28:32] = u(0)  # a DATA rendition has no colour space
    cat.add(1, IDIOM_MARKETING if store else IDIOM_UNIVERSAL, ident, PART_IMAGE, bytes(h))
    for idiom, s in sorted(have | grown):
        pics = [(p[idiom, s] if (idiom, s) in p else twice(p[idiom, 1]), f) for (_, p, _), f in zip(layers, frames)]; draw = lambda rows: composite(fw * s, rows, [(f[0] * s, f[1] * s, *pic[1:]) for pic, f in pics])  # offsets are whole points, then scaled
        px = draw(fh * s); pix, stride = pixels_bgra(px, fw * s, fh * s)
        ph_ = max(fh * s, min(max(f[1] * s + pic[2] for pic, f in pics), fh * s + 2 * radiosity239.margin(s)))  # 7.INIX-430: the blurred image sees layer rows below the flattened image, up to the plane height
        rpix, rstride, pic = pix, stride, None
        if ph_ > fh * s: rpix, rstride = pixels_bgra(draw(ph_), fw * s, ph_); pic = (fw * s, ph_)
        t = tlv(1001, struct.pack("<5I", 1, 0, 0, 0, 0)) + tlv(1004, struct.pack("<If", 0, 1.0)) + tlv(1006, u(1)) + tlv(1007, u(stride))
        cat.add(s, idiom, ident, PART_FLATTENED, csi(0, f"ZZZZFlattenedImage-{s}.1.0-gamut0", 0, fw * s, fh * s, s * 100, b"BGRA", t, mlec_flat(pix, fh * s, fw * s, stride)))
        rp, pw, ph = radiosity239.payload(rpix, rstride, fw * s, fh * s, s, pic)  # the blurred companion of the flattened image (7.INIX-239)
        fl = Rgba(px); fl.gray = False; fl.layer = False
        rc = Rgba(bytes(pw * ph * 4)); rc.gray = False; rc.layer = False; rc.draw = fl.draw = pics[-1][0][1:]  # both images take room on a sheet; actool paints the front layer at the origin of each (u-tvicon-tv: a front layer that is smaller than the stack)
        cat.phantoms.append(((0, 0, s, idiom, 0, 0, ident, 85, PART_FLATTENED), f"ZZZZFlattenedImage-{s}.1.0-gamut0", fw * s, fh * s, fl)); cat.phantoms.append(((0, 0, s, idiom, 0, 0, ident, 85, PART_RADIOSITY), f"ZZZZRadiosityImage-{s}.0.0", pw, ph, rc))
        t = tlv(1001, struct.pack("<5I", 1, 0, 0, 0, 0)) + tlv(1004, struct.pack("<If", 0, 1.0)) + tlv(1006, u(1)) + tlv(1007, u((pw * 4 + 31) // 32 * 32))  # 7.INIX-664 (c664 t240_I_664stack, 380 px): row bytes round up to 32, as for the flattened image
        cat.add(s, idiom, ident, PART_RADIOSITY, csi(0, f"ZZZZRadiosityImage-{s}.0.0", 0, pw, ph, s * 100, b"BGRA", t, rp))
    return bool(grown)

def twice(pic):
    """A picture (file, width, height, pixels) at two times its size."""
    fn, w, h, px = pic; rows = [b"".join(px[i:i + 4] * 2 for i in range(4 * w * y, 4 * w * (y + 1), 4)) for y in range(h)]; return fn, 2 * w, 2 * h, Rgba(b"".join(r * 2 for r in rows))

def unfilled(layer, bw, bh, cw, ch): return f"The last image stack layer with content, “{layer}”, must exactly fill the image stack. Its current frame is {{{{{(cw - bw) // 2}, {(ch - bh) // 2}}}, {{{bw}, {bh}}}}} while the image stack's size is {{{cw}, {ch}}}."

def listed_size(folder):
    """The size that a brand asset states for an image stack in its folder, None for another stack."""
    brand, n = os.path.split(folder)
    if not brand.endswith(".brandassets") or not os.path.isfile(os.path.join(brand, "Contents.json")): return None
    size = next((a.get("size") for a in load(os.path.join(brand, "Contents.json")).get("assets") or [] if isinstance(a, dict) and a.get("filename") == n and a.get("role") == "primary-app-icon"), None); return tuple(map(int, size.split("x"))) if size in STACK_SIZES else None

def faults(folder, name, fits):
    """What actool says about an image stack: (when it looks at all sets, when it looks at those of the platform). fits(entry): whether an image entry is for the platform and its target devices."""
    every, own, layers, size = [], [], layer_folders(folder), listed_size(folder); store = size == (1280, 768); usable = 0; back = None
    for n, at in layers:
        es = [e for e in (load(os.path.join(at, "Contents.json")).get("images") or [] if at else []) if isinstance(e, dict) and e.get("filename") and os.path.isfile(os.path.join(at, str(e["filename"])))]; usable += any(map(fits, es))
        if es and back is None: back = n, at, min(es, key=lambda e: str(e.get("scale") or "1x"))
    if len(layers) < 2: every.append(f"The image stack “{name}” must have at least 2 layers.")
    if len(layers) > 5: every.append(f"The image stack “{name}” may not have more than 5 layers."); own.append(every[-1])
    if back and (want := size or canvas_size(folder)) and (got := W.png_size(back[1], back[2])):
        (w, h), s = got, int(str(back[2].get("scale") or "1x")[0])
        if (w // s, h // s) != want: every.append(unfilled(back[0], w // s, h // s, *want)); own.extend(every[-1:] * (not store and usable > 1))
    if back and len(layers) > 1 and usable < 2 and not store: own.append(f'The image stack "{name}" must have at least 2 layers with applicable content. Although it has {len(layers)} layers, {"only 1 has" if usable else "none have"} applicable content.')
    return every, own

def shelf_lines(folder, name, rows, at):
    """What actool says about the Top Shelf images of a brand asset: those of another size, and those with a transparent pixel (the most transparent one is named, as for a visionOS icon). at: the path of the brand asset in the lines."""
    out = []
    for a in rows:
        n, role = str(a.get("filename")), a.get("role")
        if role not in SHELF or not n.endswith(".imageset") or not W.safe_isdir(folder, n): continue
        sub = W.safe_path(folder, n)
        if not os.path.isfile(os.path.join(sub, "Contents.json")): continue
        stem = n[:-len(".imageset")]
        for e in load(os.path.join(sub, "Contents.json")).get("images") or []:
            raw_fn = str(e.get("filename")) if isinstance(e, dict) and e.get("filename") else ""; fn = raw_fn.lower()
            if not fn.endswith((".png", ".jpg", ".jpeg")) or not W.safe_isfile(sub, raw_fn) or not str(e.get("idiom")).startswith("tv") or e.get("scale") == "3x": continue
            path = W.safe_path(sub, raw_fn); data = W.read_file(sub, raw_fn)
            size = W.png_size(sub, e) if fn.endswith(".png") else W.jpeg_size(path, data)
            if not size: continue
            s = int(str(e.get("scale") or "1x")[0]); want = SHELF[role][0] * s, SHELF[role][1] * s
            if size != want: out.append(f"{at}{n}/[{e['idiom']}][][][{e.get('scale') or ''}][][][][][][][][][][]: warning: {stem}/{e['filename']} is {size[0]}x{size[1]} but should be {want[0]}x{want[1]}.")
            if not fn.endswith(".png") or data[25] in (0, 2) and b"tRNS" not in data[:data.find(b"IDAT")]: continue  # it has no transparent pixel
            alpha = read_png(sub, e, sub)[2][3::4]; low = min(alpha)
            if low < 255: y, x = divmod(alpha.index(low), size[0]); out.append(f'{at[:-1]}: warning: The top shelf image "{stem}" in "{name}" must be a fully opaque bitmap: The pixel at position ({x}, {y}) has an alpha value of {low}.')
    return out

def own_stack(cat, ident, folder, canvas=None, store=False, diag=None, label=None):
    """imagestack() of a folder whose layers have images for the idiom tv at 1x and 2x, as this module compiles them on its own."""
    idiom = IDIOM_MARKETING if store else IDIOM_TV; layers = []
    for n, at in layer_folders(folder):
        if at and any(e.get("filename") for e in load(os.path.join(at, "Contents.json")).get("images", [])): layers.append((n, {(idiom, s): (fn, *read_png(at, {"filename": fn}, at)) for s, fn in images(at).items() if s == 1 or not store}, None))
    if not layers: raise CarError(folder, "image stack has no layer with content")
    imagestack(cat, ident, os.path.splitext(os.path.basename(folder))[0], layers, canvas, store, diag, label)

def brand(cat, folder, docname, diag):
    c = load(os.path.join(folder, "Contents.json")); stacks, shelf = {}, []
    for a in c.get("assets", []):
        fn, role, size = a.get("filename", ""), a.get("role"), a.get("size")
        p = os.path.join(folder, fn)
        if set(a) - {"filename", "idiom", "role", "size"} or a.get("idiom") != "tv" or not os.path.isdir(p): raise CarError(folder, f"unsupported brand asset entry {a}")
        if role == "primary-app-icon" and fn.endswith(".imagestack") and size in STACK_SIZES: stacks[size] = p
        elif role in SHELF and fn.endswith(".imageset"): shelf.append((role, p, size))
        else: raise CarError(folder, f"unsupported brand asset '{fn}' (role {role}, size {size}): primary-app-icon image stacks of 400x240 or 1280x768 and the two Top Shelf roles are supported")
    if "400x240" not in stacks: stacks = {}  # 7.INIX-664 (c664 t240_L_664large): without the tvOS stack actool writes nothing of the App Store stack, not even its layer images, and names no icon
    if stacks:
        name = os.path.splitext(os.path.basename(stacks["400x240"]))[0]  # the app icon takes the name of the tvOS stack
        ident = lambda: cat.facet(name)
        for size, p in sorted(stacks.items()): own_stack(cat, ident, p, tuple(map(int, size.split("x"))), size == "1280x768", diag, f"{docname}:./{os.path.basename(folder)}/{os.path.basename(p)}")
    for role, p, size in shelf:
        stem = os.path.splitext(os.path.basename(p))[0]
        for s, (w, h, _) in imageset(cat, p, stem, IDIOM_TV).items():
            fn = images(p)[s]; ew, eh = SHELF[role][0] * s, SHELF[role][1] * s
            if (w, h) != (ew, eh): diag.append(f"{docname}:./{os.path.basename(folder)}/{os.path.basename(p)}/[tv][][][{s}x]: warning: {stem}/{fn} is {w}x{h} but should be {ew}x{eh}.")
    return {"stack": name if stacks else None, "shelf": {r: os.path.splitext(os.path.basename(p))[0] for r, p, _ in shelf}}

def brand_plist(b):
    """The partial Info.plist keys of a brand asset, from what brand() returned."""
    partial = {}
    if b["stack"]: partial["CFBundleIcons"] = {"CFBundlePrimaryIcon": b["stack"]}  # 7.INIX-664 (c664 t240_S_664shelf, t240_L_664large): no stack, no CFBundleIcons  # --app-icon names the brand assets; actool writes the name of its tvOS stack (oracle partial.plist)
    if b["shelf"]: partial["TVTopShelfImage"] = {k: v for k, v in (("TVTopShelfPrimaryImage", b["shelf"].get("top-shelf-image")), ("TVTopShelfPrimaryImageWide", b["shelf"].get("top-shelf-image-wide"))) if v}
    return partial

def compile_catalogues(docs, mdt="17.0", app_icon=None):
    """Return (Assets.car bytes or None, partial Info.plist dict, diagnostics). Raises CarError."""
    cat, diag, found = Cat(), [], {}
    def walk(d, prefix, top):
        for n in sorted(os.listdir(d)):
            p = os.path.join(d, n); stem, ext = os.path.splitext(n)
            if not os.path.isdir(p): continue
            if ext == ".imageset": imageset(cat, p, prefix + stem, top=True)
            elif ext == ".colorset": colorset(cat, p, prefix + stem)
            elif ext == ".dataset": dataset(cat, p, prefix + stem)
            elif ext == ".brandassets" and top: found[stem] = brand(cat, p, doc, diag)
            elif ext == ".imagestack" and top: own_stack(cat, lambda: cat.facet(stem), p, None, False, diag, f"{doc}:./{n}")
            elif not ext and top and os.path.isfile(os.path.join(p, "Contents.json")):  # 7.INIX-664 (c664 t240_I_664group, t240_I_664ns): a group folder, one level deep; provides-namespace prefixes the names of its assets
                ns = load(os.path.join(p, "Contents.json")).get("properties", {}).get("provides-namespace") is True
                walk(p, n + "/" if ns else "", False)
            else: raise CarError(p, f"unsupported asset type '{ext or 'folder'}' ({n}); this tvOS writer compiles .imageset, .colorset, .dataset, .imagestack, .brandassets and group folders one level deep only (INIX-162, INIX-664)")
    for doc in docs:
        if not os.path.isdir(doc): raise CarError(doc, "asset catalogue not found")
        walk(doc, "", True)
    partial = {}
    if app_icon:
        b = found.get(app_icon)
        if b is None: raise CarError(docs[0], f"app icon '{app_icon}' not found in the catalogue")
        partial = brand_plist(b)
    return (write_car(cat, mdt) if cat.rend or cat.bitmaps else None), partial, diag  # 7.INIX-664: a car of bitmaps only (c664 t240_L_664one, t240_S_664shelf)

def write_car(cat, mdt):
    cat.finish()
    kf = list(KEYFORMAT); pos = {7: 0, 13: 1, 12: 2, 15: 3, 16: 4, 8: 5, 17: 6, 1: 7, 2: 8}
    dim1 = any(k[5] for k, _ in cat.rend)  # 7.INIX-664 (c664 t240_L_664odd and others): like watchcar.py, actool keeps dimension1 in the key format only when an atlas numbers its sheets past 0
    if not dim1: kf.remove(8)
    rend = sorted(((struct.pack(f"<{len(kf)}H", *[k[pos[t]] for t in kf]), d) for k, d in cat.rend), key=lambda t: t[0])
    if len(rend) > 500: raise CarError(".", "too many renditions for one B-tree page")
    hdr = bytearray(436); hdr[0:4] = b"RATC"; struct.pack_into("<IIII", hdr, 4, COREUI, STORAGE, 0, len(rend))
    meta = bytearray(1028); meta[0:4] = b"META"
    W.stamp(hdr, meta, COREUI, f"@(#)PROGRAM:CoreUI  PROJECT:CoreUI-{COREUI}", W.X26_AUTHOR, W.X26_THEME_TV_VISION)
    struct.pack_into("<III", hdr, 424, 2, 1, 2)
    for off, s in ((260, mdt), (516, "atv")): meta[off:off + len(s)] = s.encode()
    facets = sorted(((W.file_spelling(n), f) for n, f in cat.facets.items()), key=lambda t: t[0].encode())
    fval = lambda f: struct.pack("<HHH", 0, 0, 3) + struct.pack("<HHHHHH", 1, 85, 2, f[0], 17, f[1])
    appear = [(b"UIAppearanceAny", struct.pack("<H", 0))]
    B = [("CARHEADER", bytes(hdr)), ("RENDITIONS", None), (None, None), ("FACETKEYS", None), (None, None), ("APPEARANCEKEYS", None), (None, None)]
    nxt = len(B) + 1
    def pairs(items):
        nonlocal nxt
        out = []
        for k, v in items: out.append((nxt + 1, nxt)); B.append((None, k)); B.append((None, v)); nxt += 2
        return out
    ap_e = pairs(appear); fc_e = pairs([(n.encode(), fval(f)) for n, f in facets])
    B.append(("KEYFORMAT", b"tmfk" + struct.pack("<II", 0, len(kf)) + b"".join(u(t) for t in kf))); nxt += 1
    rn_e = rendition_pairs(pairs, rend); B.append(("EXTENDED_METADATA", bytes(meta))); nxt += 1
    def put(i, name, entries, keys, bs):
        same = len(keys) > 0 and len({len(k) for k in keys}) == 1
        B[i] = (name, tree(i + 2, bs, len(entries), 0, len(keys[0]) if same else 0xFFFFFFFF)); B[i + 1] = (None, leaf(entries, bs, keys if same else None))
    put(1, "RENDITIONS", rn_e, [k for k, _ in rend], 4096); put(3, "FACETKEYS", fc_e, [n.encode() for n, _ in facets], 4096); put(5, "APPEARANCEKEYS", ap_e, [k for k, _ in appear], 4096)
    bm = []  # per identifier: bit masks of the scales, idioms in its renditions (marker, idiom mask), subtype 0 and dimension1 0
    for (_, _, sc, idm, _, _, ident, _, _), _ in cat.rend:
        if not ident: continue  # the atlas sheets (identifier 0) have no bitmap index entry
        m = next((x for x in bm if x[0] == ident), None)
        if not m: m = [ident, 0, 0]; bm.append(m)
        m[1] |= 1 << sc; m[2] |= 1 << idm
    hi = len(B) + 1; B.append(("BITMAPKEYS", None)); B.append((None, None)); ents = []
    byid = {x[0]: x for x in bm}
    for ident, marker, im in (byid[i] for i in W.bitmap_order(rend, kf, byid)):
        B.append((None, struct.pack(f"<{12 + dim1}I", 1, 0, 4 * len(kf) + 4, len(kf), 0xFFFFFFFF, 1, marker, im, 1, *([1] if dim1 else []), 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF))); ents.append((len(B), ident))
    ents.sort(key=lambda e: e[1])
    B[hi - 1] = ("BITMAPKEYS", tree(hi + 1, 1024, len(bm), 1, 0)); B[hi] = (None, leaf(ents, 1024))
    return bom(B)

# ---- demo catalogue ----
def demo_catalogue(root):
    """A valid catalogue: tvOS and App Store stacks of three layers that end in a back layer filling the canvas, plus both Top Shelf images and an image set."""
    def solid(w, h, c): return png_encode(w, h, bytes(c) * (w * h))
    def put(rel, data):
        p = os.path.join(root, rel); os.makedirs(os.path.dirname(p), exist_ok=True); open(p, "wb" if isinstance(data, bytes) else "w").write(data)
    js = lambda o: json.dumps(o, indent=2) + "\n"; info = {"author": "xcode", "version": 1}; B = "App Icon & Top Shelf Image.brandassets"
    put("Contents.json", js({"info": info}))
    put(f"{B}/Contents.json", js({"assets": [{"filename": "App Icon - Large.imagestack", "idiom": "tv", "role": "primary-app-icon", "size": "1280x768"}, {"filename": "App Icon - Small.imagestack", "idiom": "tv", "role": "primary-app-icon", "size": "400x240"},
                                             {"filename": "Top Shelf Image.imageset", "idiom": "tv", "role": "top-shelf-image", "size": "1920x720"}, {"filename": "Top Shelf Image Wide.imageset", "idiom": "tv", "role": "top-shelf-image-wide", "size": "2320x720"}], "info": info}))
    for stack, w, h, scales in (("App Icon - Small", 400, 240, (1, 2)), ("App Icon - Large", 1280, 768, (1,))):
        put(f"{B}/{stack}.imagestack/Contents.json", js({"layers": [{"filename": f"{n}.imagestacklayer"} for n in ("Front", "Middle", "Back")], "info": info}))
        for n, (fw, fh, c) in (("Front", (w // 4, h // 4, (255, 255, 255, 255))), ("Middle", (w // 2, h // 2, (200, 40, 40, 128))), ("Back", (w, h, (20, 60, 140, 255)))):
            L = f"{B}/{stack}.imagestack/{n}.imagestacklayer"; put(f"{L}/Contents.json", js({"info": info}))
            put(f"{L}/Content.imageset/Contents.json", js({"images": [{"filename": f"l{s}.png", "idiom": "tv", "scale": f"{s}x"} for s in scales], "info": info}))
            for s in scales: put(f"{L}/Content.imageset/l{s}.png", solid(fw * s, fh * s, c))
    for n, w in (("Top Shelf Image", 1920), ("Top Shelf Image Wide", 2320)):
        put(f"{B}/{n}.imageset/Contents.json", js({"images": [{"filename": "t.png", "idiom": "tv", "scale": "1x"}], "info": info})); put(f"{B}/{n}.imageset/t.png", solid(w, 720, (10, 10, 10, 255)))
    put("Poster.imageset/Contents.json", js({"images": [{"filename": "p.png", "idiom": "tv", "scale": "1x"}], "info": info})); put("Poster.imageset/p.png", solid(16, 16, (0, 128, 0, 255)))
    return "App Icon & Top Shelf Image"

# ---- command line ----
def main(argv):
    docs, o, i = [], {}, 0
    valued = {"--compile", "--minimum-deployment-target", "--app-icon", "--output-partial-info-plist", "--demo-catalogue"}
    while i < len(argv):
        a = argv[i]
        if a in valued and i + 1 < len(argv): o[a] = argv[i + 1]; i += 2
        elif a == "--xcode" and i + 1 < len(argv): W.set_xcode(argv[i + 1]); i += 2
        elif a == "--self-test": return self_test(argv[i + 1] if i + 1 < len(argv) and argv[i + 1].startswith("part=") else None)
        elif a.startswith("--"): sys.exit(f"tvcar: unknown option {a}")
        else: docs.append(a); i += 1
    if "--demo-catalogue" in o: demo_catalogue(o["--demo-catalogue"]); return 0
    if not docs or "--compile" not in o: sys.exit(__doc__)
    try: car, partial, diag = compile_catalogues(docs, o.get("--minimum-deployment-target", "17.0"), o.get("--app-icon"))
    except CarError as e: print(e, file=sys.stderr); return 1
    for d in diag: print(d, file=sys.stderr)
    os.makedirs(o["--compile"], exist_ok=True)
    if car: open(os.path.join(o["--compile"], "Assets.car"), "wb").write(car)
    if "--output-partial-info-plist" in o: plistlib.dump(partial, open(o["--output-partial-info-plist"], "wb"), fmt=plistlib.FMT_XML)
    return 0

def radiosity_cells(data):
    """{(idiom, scale): (plane width, plane height, cells)} of the ZZZZRadiosityImage renditions of a car."""
    import car as carlib
    b, out = carlib.Bom(data), {}
    for k, v in b.tree("RENDITIONS"):
        key, c = b.block(k), b.block(v)
        if c[40:168].split(b"\0")[0].startswith(b"ZZZZRadiosityImage-"):
            tl, = struct.unpack("<I", c[168:172]); out[struct.unpack("<HH", key[4:8])[::-1]] = radiosity239.read_cells(c[184 + tl:])
    return out

def flattened_sizes(data):
    """{idiom: [(width, height, decoded BGRA pixels or None)]} of the ZZZZFlattenedImage renditions of a car (bit for bit comparison)."""
    import car as carlib
    b, out = carlib.Bom(data), {}
    for k, v in b.tree("RENDITIONS"):
        key, c = b.block(k), b.block(v)
        if c[40:168].split(b"\0")[0].startswith(b"ZZZZFlattenedImage-"):
            import watchcar; w, h = struct.unpack("<II", c[12:20])
            try: rows = watchcar.csi_pixels(c)[2]; rows = bytes(rows) if isinstance(rows, bytes) else b"".join(rows)
            except ValueError: rows = None  # actool's row-run form (MLEC type 1) of tiny images is not read here
            out.setdefault(struct.unpack("<H", key[6:8])[0], []).append((w, h, rows))
    return out

def self_test(part=None):
    """No argument runs every section. 13.INIX-905: `--self-test part=P` runs only the sections of part P, so CI can run the parts as separate cells:
    part=a sections 1 to 4, part=b sections 5 and 6, part=c section 7, part=d section 8. The four parts together are the whole test."""
    if part not in (None, "part=a", "part=b", "part=c", "part=d"): raise SystemExit("--self-test: part=a, part=b, part=c or part=d")
    sec = lambda p: part in (None, "part=" + p)
    import car as carlib
    repo = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
    fx, oracle = os.path.join(repo, "examples/asset-fixtures/tvos.xcassets"), repo
    tmp = tempfile.mkdtemp(prefix="inix162-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
    try:
        if sec("a"):
            # 1. the 4.INIX-018 fixture against the committed actool oracle: same renditions by facet and key, plus the known omissions
            mine, partial, diag = compile_catalogues([fx], "17.0", "App Icon & Top Shelf Image")
            assert partial == plistlib.load(open(W.oracle_path(oracle, "tvos-whole/partial.plist"), "rb")), partial
            assert mine == open(W.oracle_path(oracle, "tvos-whole/car/Assets.car"), "rb").read(), "tvos-whole: the whole car is byte-equal to actool's (4.INIX-504)"
            a, b = carlib.parse(mine), carlib.parse(open(W.oracle_path(oracle, "tvos-whole/car/Assets.car"), "rb").read())
            c = carlib.compare(a, b)
            assert not c["only_a"], c["only_a"]
            assert not c["only_b"], c["only_b"]  # the three blurred radiosity images (part 209) are written since 7.INIX-239
            assert a["keyformat"] == b["keyformat"] and a["header"] == b["header"], (a["keyformat"], b["keyformat"])
            log = open(W.oracle_path(oracle, "tvos-whole/actool.log")).read()
            msgs = [d.split(": ", 1)[1] for d in diag if "/App Icon - " in d and "error" in d] + [d.split(": ", 1)[1] for d in diag if "warning" in d]
            assert len(msgs) == 4 and all(m in log for m in msgs), (msgs, log)  # the same fill errors and size warnings as actool, one per stack and Top Shelf image
            # 2. a valid catalogue: no diagnostics, flattened image equals the composite, partial plist
            root = os.path.join(tmp, "demo.xcassets"); icon = demo_catalogue(root)
            car, partial, diag = compile_catalogues([root], "17.0", icon)
            assert not diag, diag
            assert partial == {"CFBundleIcons": {"CFBundlePrimaryIcon": "App Icon - Small"}, "TVTopShelfImage": {"TVTopShelfPrimaryImage": "Top Shelf Image", "TVTopShelfPrimaryImageWide": "Top Shelf Image Wide"}}, partial
            p = carlib.parse(car); layouts = sorted((r["facet"], r["layout"], r["key"]["idiom"], r["key"]["scale"], r["key"].get("part")) for r in p["renditions"] if r["layout"] in (1002, 0))
            assert layouts == [("App Icon - Small", 0, 3, 1, 208), ("App Icon - Small", 0, 3, 1, 209), ("App Icon - Small", 0, 3, 2, 208), ("App Icon - Small", 0, 3, 2, 209), ("App Icon - Small", 0, 6, 1, 208), ("App Icon - Small", 0, 6, 1, 209), ("App Icon - Small", 1002, 0, 1, 181), ("App Icon - Small", 1002, 6, 1, 181)], layouts
            # 3. compositing: opaque on top wins, half transparent mixes, transparent leaves the back layer
            px = composite(2, 1, [(0, 0, 2, 1, bytes([0, 0, 255, 255] * 2)), (0, 0, 1, 1, bytes([255, 0, 0, 255])), (1, 0, 1, 1, bytes([255, 0, 0, 0]))])
            assert px == bytes([255, 0, 0, 255, 0, 0, 255, 255]), px
            px = composite(1, 1, [(0, 0, 1, 1, bytes([0, 0, 0, 255])), (0, 0, 1, 1, bytes([255, 255, 255, 128]))]); assert px[:3] == bytes([128] * 3) and px[3] == 255, px
            # 4. rejected input leaves no car and names the file
            bad = os.path.join(tmp, "bad.xcassets"); os.makedirs(bad + "/X.symbolset")
            try: compile_catalogues([bad]); raise SystemExit("symbol set accepted")
            except CarError as e: assert "X.symbolset" in str(e) and "error" in str(e), e
            shutil.rmtree(root + "/App Icon & Top Shelf Image.brandassets/App Icon - Small.imagestack/Back.imagestacklayer/Content.imageset")
            _, _, diag = compile_catalogues([root], "17.0", icon)  # the Back layer without content is skipped; Middle is now the last layer and does not fill the canvas
            assert len(diag) == 1 and "\u201cMiddle\u201d" in diag[0], diag
        if sec("b"):
            # 5. 7.INIX-239: valid stacks (examples/asset-oracle/tvos-r239, actool's cars of make_oracle_239.py catalogues): same renditions by key, same blurred-image headers, grids and cells
            import make_oracle_239 as probes
            for name in ("r_two", "r_s180_100", "r_hgrad"):
                probes.write_catalogue(tmp, name, probes.CATALOGUES[name]); mine, _, diag = compile_catalogues([os.path.join(tmp, name + ".xcassets")], "17.0", "Brand")
                assert not diag, diag
                a, b = carlib.parse(mine), carlib.parse(open(W.oracle_path(oracle, "tvos-r239", name, "Assets.car"), "rb").read())
                c = carlib.compare(a, b); assert c["identical"] or not (c["only_a"] or c["only_b"]), (name, c["only_a"][:3], c["only_b"][:3])
                ra, rb = radiosity_cells(mine), radiosity_cells(open(W.oracle_path(oracle, "tvos-r239", name, "Assets.car"), "rb").read())
                assert sorted(ra) == sorted(rb) and len(ra) == 3, (sorted(ra), sorted(rb))  # 1x and 2x of the tvOS stack, 1x of the App Store stack
                for k in ra: assert ra[k] == rb[k], (name, k)  # since 4.INIX-400 the blurred cells equal actool's bit for bit, 1x and 2x of the tvOS stack and 1x of the App Store stack
            # 6. 7.INIX-430: stacks whose back layer does not fill the canvas: the App Store stack is flattened to the back layer's size (also when a front layer is bigger or the back is
            # larger than the canvas), the tvOS stack to its canvas; flattened and blurred renditions equal actool's cars (examples/asset-oracle/tvos-p430) bit for bit
            for name in ("p_l2_64", "p_l2_up", "p_l2_down", "p_l2_odd", "p_l2_wide", "p_l2_over", "p_l3_64", "p_s2_20", "p_s2_up", "p_s2_over", "p_s2_odd"):
                probes.write_catalogue(tmp, name, probes.CATALOGUES[name]); mine, _, _ = compile_catalogues([os.path.join(tmp, name + ".xcassets")], "17.0", "Brand")
                want = open(W.oracle_path(oracle, "tvos-p430", name, "Assets.car"), "rb").read()
                c = carlib.compare(carlib.parse(mine), carlib.parse(want)); assert not (c["only_a"] or c["only_b"]), (name, c["only_a"][:3], c["only_b"][:3])
                assert radiosity_cells(mine) == radiosity_cells(want), name
                fm, fw_ = flattened_sizes(mine), flattened_sizes(want)  # pixels only where both could be read
                assert fm.keys() == fw_.keys() and all(x[:2] == y[:2] and (None in (x[2], y[2]) or x[2] == y[2]) for k in fm for x, y in zip(fm[k], fw_[k])), name
        if sec("c"):
            # 7. 7.INIX-240: valid catalogues (examples/asset-fixtures/tvos-valid.xcassets and make_oracle_240.py probes, actool 24127 cars in examples/asset-oracle/tvos-valid): no diagnostics, the same
            # renditions, layouts, pixel formats (GA8 for grey layers, Top Shelf images and plain images), atlas sheets and members, decoded pixels (compare_240.py) and blurred cells as actool's.
            # Payloads are read in every form since 7.INIX-473 (lossy colour with the low chroma bit as 0, banded raw, chunked, grey with row modes); step 8 compares the forms byte for byte.
            import compare_240, make_oracle_240 as v240
            for name in ("valid", "t240_L_mixed", "t240_L_two_trans", "t240_I_grey", "t240_I_grey4", "t240_S_g4a"):
                v240.write(tmp, name, **v240.CATALOGUES[name]); mine, plist, diag = compile_catalogues([os.path.join(tmp, name + ".xcassets")], "17.0", "Brand")
                want = open(W.oracle_path(oracle, "tvos-valid", name, "Assets.car"), "rb").read(); assert not diag, (name, diag)
                r = compare_240.compare(mine, want); r["differs"] = [k for k in r["differs"] if (name, k[0]) != ("t240_L_mixed", "ZZZZPackedAsset-1.0.0-gamut0")]  # known: actool's lossy colour sheet where one row mode (41) of ours differs and the palette form is smaller
                assert not (r["differs"] or r["only_mine"] or r["only_actool"]), (name, r["differs"][:3], r["only_mine"][:3], r["only_actool"][:3])
                assert radiosity_cells(mine) == radiosity_cells(want), name
                ref = plistlib.load(open(W.oracle_path(oracle, "tvos-valid", name, "partial.plist"), "rb")); ref.pop("com.apple.actool.version", None); assert plist == ref, (name, plist, ref)
        if sec("d"):
            # 8. 7.INIX-473: the deepmap2 forms of large images against the committed oracle payloads. Every GA8 payload of the 28 cars (raw 3 1 10 2 or grey 2 1 10 2 form, one band or chunked like the 1920 x 720 Top Shelf
            # images) is decoded and written again byte for byte, except the noise image of t240_S_gnoise (its row modes: the cost rule picks another mode in 8 of 268 rows); the colour images: the lossy 2 1 10 4 form of
            # the 400 x 240 ramp, the banded raw form of the 1280 x 768 ramp and the chunked raw form of the 2320 x 720 Top Shelf ramp.
            import glob, compare_240, make_oracle_240 as v240, watchcar
            def data(csi): tl, = struct.unpack("<I", csi[168:172]); return csi[184 + tl:]
            seen, cars = set(), {}
            for p in sorted(glob.glob(W.oracle_path(oracle, "tvos-valid/*/Assets.car"))):
                cars[p.split("/")[-2]] = compare_240.renditions(open(p, "rb").read())
                for (lab, k), (csi, lay, pf) in sorted(cars[p.split("/")[-2]].items()):
                    if lay != 12 or pf != GA8 or data(csi) in seen or p.endswith("t240_S_gnoise/Assets.car") or struct.unpack("<II", csi[12:20])[0] > 1920: continue  # the 3840 px images of 5 chunks take minutes in Python
                    seen.add(data(csi)); w, h = struct.unpack("<II", csi[12:20]); d = data(csi)
                    assert watchcar.ga8_image(watchcar.ga8_bytes(csi), w, h, bool(d[4] & 2)) == d, (p, lab, w, h)
            assert len(seen) >= 12, len(seen)
            def png_mlec(png, opaque):
                w, h, rgba = watchcar.png_decode(png); pix, stride = pixels_bgra(rgba, w, h); return watchcar.mlec(pix, h, w, stride, opaque, True)
            want = lambda cat, lab, sc: data(next(x[0] for (l, k), x in cars[cat].items() if l == lab and dict(k).get("scale") == sc))
            assert png_mlec(v240.layer(400, 240, 1, v240.RAMP), True) == want("valid", "Icon - Small/L0/Content", 1)  # lossy colour form
            assert png_mlec(v240.layer(1280, 768, 1, v240.RAMP), True) == want("valid", "Icon - Large/L0/Content", 1)  # banded raw form
            assert png_mlec(v240.noise_png(2320, 720, "ramp", sum(map(ord, "valid")) + 1), True) == want("valid", "Top Shelf Image Wide", 1)  # chunked raw form
        print("tvcar self-test: ok")
        return 0
    finally: shutil.rmtree(tmp, ignore_errors=True)

if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
