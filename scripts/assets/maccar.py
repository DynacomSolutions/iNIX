#!/usr/bin/env python3 -I
"""Native macOS Assets.car writer (4.INIX-608): what `actool --platform macosx --target-device mac` writes for a Maccy-shaped catalogue, or a refusal.

  maccar.py CATALOGUE.xcassets --compile DIR [--minimum-deployment-target 14.0] [--app-icon AppIcon] [--xcode 26|27] [--output-partial-info-plist FILE]

Measured with examples/asset-fixtures-608 (scripts/assets/make_fixtures_608.py, m* cases; vm_608.sh on Xcode 26.0 and 27.0, docs/research/artifacts/inix-608-actool-*):
  * the macOS key format: appearance, localization, element, part, size, identifier, [dimension2 with an app icon], layer, scale; no idiom (a `mac` or `universal` entry has none);
  * image sets of `mac` or `universal` PNGs at 1x and 2x, each with an optional luminosity dark variant (appearance 1, NSAppearanceNameDarkAqua) and template-rendering-intent template;
  * a 10-size mac app icon set (16, 32, 128, 256 and 512 pt at 1x and 2x): one layout 1010 multi-size rendition and one bitmap per slot at dimension2 1 to 5;
  * colour sets as catalystcar.py (sRGB, display-P3, grey; dark variant);
  * 16-bit RGBA app icon PNGs (11.INIX-668): actool's 127 x 127 ordered dither, then the 8-bit premultiplication (_png16, dither668.bin, docs/research/inix-668-deep-dither.md);
  * PNG chunks: actool ignores all of them but a colour profile and a gAMA that is not that of sRGB, which are refused (watchcar.colour_check; m05-icc, m08-chunks).
It reuses the writers of watchcar.py (BOM, deepmap2 and LZFSE payloads, the atlas packer, the allocation order) and the colour reading of catalystcar.py.
Refused: anything the oracle did not cover (other icon sizes or idioms, high contrast, vectors, other image formats, texture sets, symbol sets, data sets, namespaces).
"""
import json, os, struct, sys, zlib
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import watchcar as W
from watchcar import CarError

APPEARANCES = (("NSAppearanceNameDarkAqua", 1), ("NSAppearanceNameSystem", 0))
MAC_SLOTS = W.MAC_SLOTS
DARK = [{"appearance": "luminosity", "value": "dark"}]
# the tuple of watchcar.Cat.finish: (appearance, localization, scale, idiom, subtype, dimension2, dimension1, identifier, element, part)
POS = {7: 0, 13: 1, 12: 2, 15: 3, 16: 4, 9: 5, 8: 6, 17: 7, 1: 8, 2: 9}


def _png(folder, e, want=None):
    w, h, rgba = W.read_png(folder, e, folder, want); rgba = W.Rgba(rgba); rgba.gray = W.is_gray(rgba)
    return w, h, rgba


def _icon_png(folder, e, want):
    """An app icon PNG: as _png, but an 8-bit RGBA PNG with only gAMA 1.0 (linear) gets its colour channels mapped by icnsmac.GAMA_LINEAR, as for the icns
    (11.INIX-667: c569 m_gama and m_gama14, the same pixels and bytes as actool's car on Xcode 26.0 and 27.0). Other gAMA forms stay refused by watchcar.colour_check."""
    import icnsmac
    fn = e.get("filename")
    try: data = W.read_file(folder, fn)
    except CarError as x:
        if "is missing" in x.msg: raise CarError(folder, f"image '{fn}' is missing")
        raise
    p, ch, hdr = 8, {}, None
    while p + 8 <= len(data):
        n, t = struct.unpack(">I4s", data[p:p + 8]); ch.setdefault(t, data[p + 8:p + 8 + n]); p += 12 + n
    if ch.get(b"gAMA") != struct.pack(">I", 100000) or {b"sRGB", b"iCCP", b"cHRM"} & set(ch) or b"IHDR" not in ch or ch[b"IHDR"][8:10] != bytes((8, 6)):
        return _png(folder, e, want)
    rest = data[:8] + b"".join(struct.pack(">I", len(v)) + t + v + struct.pack(">I", zlib.crc32(t + v)) for t, v in ch.items() if t not in (b"gAMA", b"IDAT", b"IEND"))
    W.colour_check(rest, os.path.join(folder, fn))  # the other chunks as for any car PNG
    try: w, h, rows = icnsmac.decode_mac_png(data)
    except (ValueError, icnsmac.IcnsError) as x: raise CarError(os.path.join(folder, fn), str(x))
    if (w, h) != want: raise CarError(folder, f"image '{fn}' is {w}x{h} pixels, the entry needs {want[0]}x{want[1]}")
    rgba = W.Rgba(b"".join(rows)); rgba.gray = W.is_gray(rgba)
    return w, h, rgba


def _imageset(cat, folder, name):
    c = W.load(os.path.join(folder, "Contents.json")); imgs = [e for e in c.get("images", []) if e.get("filename")]
    props = c.get("properties", {})
    if set(c) - {"images", "info", "properties"} or set(props) - {"template-rendering-intent"} or props.get("template-rendering-intent", "template") != "template":
        raise CarError(folder, f"unsupported image set properties {sorted(props)}: only template-rendering-intent was compared with the macOS actool")
    if not imgs: return  # 10.INIX-746: slots with no file (the converter's LargeIcon: three entries, no image) leave no rendition; the Mac build of that project succeeds with the set in the catalogue
    seen, idioms = set(), {e.get("idiom", "universal") for e in imgs}
    if len(idioms) > 1: raise CarError(folder, f"unsupported image set with idioms {sorted(idioms)}: one of mac or universal was compared")
    for e in imgs:
        sc, ap = e.get("scale", "1x"), e.get("appearances")
        if set(e) - {"filename", "idiom", "scale", "appearances"} or e.get("idiom", "universal") not in ("mac", "universal") or sc not in ("1x", "2x") or (ap and ap != DARK):
            raise CarError(folder, f"unsupported image set entry {e}: mac or universal PNG images at 1x or 2x with an optional luminosity dark variant were compared with the macOS actool")
        if not e["filename"].lower().endswith(".png"): raise CarError(folder, f"image format of '{e['filename']}' (only PNG was compared)")
        if (sc, bool(ap)) in seen: raise CarError(folder, f"two images for scale {sc}{' dark' if ap else ''}")
        seen.add((sc, bool(ap)))
    if any(d and (s, False) not in seen for s, d in seen): raise CarError(folder, "a dark image needs the any image of its scale beside it")
    flags = TEMPLATE_FLAGS if props.get("template-rendering-intent") == "template" else 16
    ident = cat.facet(name, 181, sum(1 << int(s[0]) for s in {s for s, _ in seen}), 1, 1, 1)
    for e in imgs:
        sc = int(e.get("scale", "1x")[0]); ap = 1 if e.get("appearances") else 0; w, h, rgba = _png(folder, e)
        cat.bitmap((ap, 0, sc, 0, 0, 0, ident, 85, 181), e["filename"], flags, w, h, sc * 100, rgba)
        cat.dark = cat.dark or bool(ap)


TEMPLATE_FLAGS = 8  # the rendition flags of a template image (m01-maccy), 16 for the default intent

_DITHER = []  # 11.INIX-668: the 127 x 127 ordered-dither tile of actool's 16-bit to 8-bit reduction, n[(y % 127) * 127 + x % 127] (dither668.bin, docs/research/inix-668-deep-dither.md)


def _png16(folder, e, want, slot):
    """A 16-bit RGBA mac icon PNG as actool stores it (11.INIX-668, fitted from black-box oracle probes on Xcode 26.0 and 27.0):
    each channel v becomes (v + n(x, y)) // 257 with the dither tile n, then the 8-bit premultiplication of watchcar.premul_rows. None for an 8-bit PNG.
    Refused: other 16-bit forms, the 512 pt @2x slot and near-grey images (actool stores those as GA8 + GA16 renditions, not measured further)."""
    fn = e.get("filename")
    try: path = W.safe_path(folder, fn); data = W.read_file(folder, fn)
    except CarError as x:
        if "is missing" in x.msg: raise CarError(folder, f"image '{fn}' is missing")
        raise
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR" or data[24] != 16: return None
    import zlib
    w, h, depth, ctype, _, _, inter = struct.unpack(">IIBBBBB", data[16:29])
    if ctype != 6 or inter: raise CarError(path, f"unsupported PNG (bit depth 16, colour type {ctype}, interlace {inter}): only 16-bit RGBA, not interlaced, was compared with actool (INIX-668)")
    W.colour_check(data, path)
    p, idat = 8, b""
    while p + 8 <= len(data):
        n, t = struct.unpack(">I4s", data[p:p + 8])
        if t == b"IDAT": idat += data[p + 8:p + 8 + n]
        elif t == b"tRNS": raise CarError(path, "tRNS in a 16-bit PNG is not compared with actool (INIX-668)")
        p += 12 + n
    if w <= 0 or h <= 0 or w * h > W.MAX_PIXELS: raise CarError(path, f"PNG dimensions {w}x{h} exceed pixel limit")
    if want and (w, h) != want: raise CarError(folder, f"image '{fn}' is {w}x{h} pixels, the entry needs {want[0]}x{want[1]}")
    if slot == (512, 2): raise CarError(path, "a 16-bit PNG in the 512 pt @2x slot: actool adds a 16-bit rendition there, not compared (INIX-668)")
    need = h * (w * 8 + 1)
    raw = W.zlib_decompress(idat, need, path)
    if len(raw) != need: raise CarError(path, "PNG data has the wrong length")
    import icnsmac
    px = icnsmac.unfilter(raw, h, w * 8, 8)
    v = struct.unpack(f">{w * h * 4}H", px)
    if not any(max(c) - min(c) >= 2 for c in zip(*[iter((x + 128) // 257 for i, x in enumerate(v) if i % 4 != 3)] * 3)):
        raise CarError(path, "a near-grey 16-bit PNG: actool stores it as GA8 and GA16 renditions, not compared (INIX-668)")
    if not _DITHER: _DITHER.append(zlib.decompress(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "dither668.bin"), "rb").read()))
    tile = _DITHER[0]; out = bytearray(w * h * 4)
    for y in range(h):
        trow = tile[(y % 127) * 127:(y % 127) * 127 + 127]; b = y * w * 4
        for x in range(w):
            n = trow[x % 127]; i = b + 4 * x
            out[i], out[i + 1], out[i + 2], out[i + 3] = (v[i] + n) // 257, (v[i + 1] + n) // 257, (v[i + 2] + n) // 257, (v[i + 3] + n) // 257
    rgba = W.Rgba(out); rgba.gray = False; rgba.alpha = True
    return w, h, rgba


def _appicon(cat, folder, name):
    imgs, rows = W.icon_entries(folder, "mac"), {}
    for e in imgs:
        if set(e) - {"filename", "idiom", "scale", "size"} or e.get("idiom") != "mac": raise CarError(folder, f"unsupported app icon entry {e}: only the mac idiom per-size set was compared with the macOS actool")
        pt, k = int(W.pts(e.get("size", "0x0"))[0]), int(e.get("scale", "1x")[0])
        if (pt, k) not in MAC_SLOTS or (pt, k) in rows: raise CarError(folder, f"unsupported mac icon slot {e.get('size')} at {e.get('scale')}")
        if e.get("filename"): rows[(pt, k)] = e
    if not imgs and not getattr(cat, "deep", False): raise CarError(folder, "an app icon set without an entry for the Mac: only the mac idiom per-size set was compared with the macOS actool")
    # 4.INIX-669: icon_entries() leaves out an image of the wrong size, as actool does, which warns and scales another one into the icns
    if set(rows) != MAC_SLOTS and not getattr(cat, "deep", False):  # 4.INIX-669: the car holds the present images only, when the icns entries actool scales are reproduced (icnsmac.plan)
        import icnsmac
        try: icnsmac.plan(folder)
        except icnsmac.IcnsError as e: raise CarError(folder, f"unsupported mac app icon with {len(rows)} of the 10 sizes: {e.msg}")
    if not rows and getattr(cat, "deep", False): return False  # nw-one, nw-all: only warnings
    if not rows: raise CarError(folder, "a mac app icon set with no image of the right size")
    sizes = sorted({pt for pt, _ in rows}); idx = {s: i + 1 for i, s in enumerate(sizes)}
    ident = cat.facet(name, 220, 6, 1, 1, (1 << (len(sizes) + 1)) - 1)
    for (pt, k), e in sorted(rows.items()):
        w, h, rgba = (None if getattr(cat, "deep", False) else _png16(folder, e, (pt * k, pt * k), (pt, k))) or _icon_png(folder, e, (pt * k, pt * k))  # deep: unicar.py writes every 16-bit form (mo-u65lcr)
        cat.bitmap((0, 0, k, 0, 0, idx[pt], ident, 85, 220), e["filename"], 0, w, h, k * 100, rgba)
    cat.add((0, 0, 1, 0, 0, 0, ident, 85, 218), W.multisize_csi(name, [(s, s, idx[s]) for s in sizes]))
    cat.dim2 = True


def _colorset(cat, folder, name):
    import catalystcar
    # 10.INIX-746: Xcode's template AccentColor (the converter's too) has entries with no colour at all; as for the iOS gate of actool.py (3.INIX-537), the set adds nothing
    c = W.load(os.path.join(folder, "Contents.json")).get("colors")
    if c and all(set(e) <= {"idiom", "appearances", "color"} and not e.get("color") for e in c): return False
    catalystcar._colorset(cat, folder, name)
    return True


def compile_catalogues(docs, mdt="14.0", app_icon=None):
    """Return (Assets.car bytes or None, partial Info.plist dict). Raises CarError."""
    W.COLOUR_CHECK[0] = W.MAC_ICON_GA8[0] = True
    try: return _compile(docs, mdt, app_icon)
    finally: W.COLOUR_CHECK[0] = W.MAC_ICON_GA8[0] = False


def _compile(docs, mdt, app_icon):
    cat, partial, icons, first, kinds = W.Cat(False), {}, [], None, set()
    cat.pending, cat.dark = [], False
    for doc in docs:
        if not os.path.isdir(doc): raise CarError(doc, "asset catalogue not found")
        for n in sorted(os.listdir(doc)):
            p = os.path.join(doc, n); stem, ext = os.path.splitext(n)
            if not os.path.isdir(p): continue
            if first is None and ext in (".imageset", ".colorset", ".appiconset"):
                es = W.load(os.path.join(p, "Contents.json")); es = es.get("colors") or [e for e in es.get("images", []) if e.get("filename")]
                if es: first = bool(es[0].get("appearances"))
            if ext == ".imageset": _imageset(cat, p, stem); kinds.add("image")
            elif ext == ".colorset":
                if _colorset(cat, p, stem): kinds.add("colour")
            elif ext == ".appiconset": icons.append((stem, p))
            else: raise CarError(p, f"unsupported asset type '{ext or 'folder'}' ({n}); this macOS writer compiles .imageset, .colorset and .appiconset only (INIX-608)")
    for s, p in icons:
        if s == app_icon: _appicon(cat, p, s); kinds.add("icon"); partial.update({"CFBundleIconFile": app_icon, "CFBundleIconName": app_icon})
    for name, ap, space, comps in cat.pending:
        import catalystcar
        cat.add((ap, 0, 1, 0, 0, 0, cat.facets[name][2], 85, 217), catalystcar._colour_csi(name, space, comps))
    if not cat.rend and not cat.bitmaps: return None, partial
    cat.first_dark = first  # a fit: the appearance blocks follow the first asset's first entry in most oracle cars; actool's BOM block order varies between runs (4.INIX-503), so this only makes more cars byte-equal
    # INIX-636: where 5.INIX-560 measured the allocation order for this Xcode mode and these kinds of asset (watchcar.IOS_APPEARANCE_ALLOC, e.g. macos-mix560 and macos--Colour-Mac), it wins over the fit
    order = W.IOS_APPEARANCE_ALLOC.get((W.XCODE, "mac", tuple(sorted(kinds)), (0, 1))) if cat.dark else None
    if order: cat.first_dark = order == (0, 1)  # (0, 1): NSAppearanceNameSystem allocated first
    W.CHUNK_WAYS = 3  # the macOS actool cuts LZFSE bitmaps in thirds as the Catalyst one (examples/asset-oracle/macos-whole: 1024 rows, 341 + 341 + 341 + 1)
    W.SMALL_CHUNK = True  # 4.INIX-669: a lone 64 px icon bitmap (16384 bytes, m_no16 icon_32x32@2x.png) is cut in halves, as on iOS
    try: return write_car(cat, mdt), partial
    finally: W.CHUNK_WAYS, W.SMALL_CHUNK = 2, False


def write_car(cat, mdt):
    all_rend = cat.finish()
    kf = [7, 13, 1, 2, 3, 17] + ([8] if cat.dim1 else []) + ([9] if cat.dim2 else []) + [11, 12]
    pack = lambda k: struct.pack(f"<{len(kf)}H", *[k[POS[t]] if t in POS else 0 for t in kf])
    rend = sorted(((pack(k), d) for k, d in all_rend), key=lambda t: t[0])
    if len(rend) > 500: raise CarError(".", "too many renditions for one B-tree page")
    hdr = bytearray(436); hdr[0:4] = b"RATC"; struct.pack_into("<IIII", hdr, 4, W.CAT_COREUI, W.STORAGE, 0, len(rend))
    meta = bytearray(1028); meta[0:4] = b"META"
    W.stamp(hdr, meta, W.CAT_COREUI, W.CAT_CAR, W.CAT_AUTHOR, W.CAT_THEME, False)
    struct.pack_into("<III", hdr, 424, 2, 1, 1)
    for off, s in ((260, mdt), (516, "macosx")): meta[off:off + len(s)] = s.encode()
    facets = sorted(((W.file_spelling(n), f) for n, f in cat.facets.items()), key=lambda t: t[0].encode())
    fval = lambda f: struct.pack("<HHH", 0, 0, 3) + struct.pack("<HHHHHH", 1, f[0], 2, f[1], 17, f[2])
    appear = [(n.encode(), struct.pack("<H", v)) for n, v in APPEARANCES] if cat.dark else []  # a macOS car without a dark rendition has no appearance table (m02-icon, as texturecar.py)
    B = [("CARHEADER", bytes(hdr)), ("RENDITIONS", None), (None, None), ("FACETKEYS", None), (None, None)] + ([("APPEARANCEKEYS", None), (None, None)] if appear else [])
    nxt = len(B) + 1
    def pairs(items):
        nonlocal nxt
        out = []
        for k, v in items: out.append((nxt + 1, nxt)); B.append((None, k)); B.append((None, v)); nxt += 2
        return out
    ap_e = pairs(appear[::-1])[::-1] if cat.first_dark else pairs(appear)
    fc_e = pairs([(n.encode(), fval(f)) for n, f in facets])
    B.append(("KEYFORMAT", b"tmfk" + struct.pack("<II", 0, len(kf)) + b"".join(struct.pack("<I", t) for t in kf))); nxt += 1
    rn_e = W.rendition_pairs(pairs, rend)
    B.append(("EXTENDED_METADATA", bytes(meta))); nxt += 1
    def put(i, name, entries, keys, bs, flag=0):
        same = len(keys) > 0 and len({len(k) for k in keys}) == 1
        B[i] = (name, W.tree(i + 2, bs, len(entries), flag, len(keys[0]) if same else 0xFFFFFFFF))
        B[i + 1] = (None, W.leaf(entries, bs, keys if same else None))
    put(1, "RENDITIONS", rn_e, [k for k, _ in rend], 4096); put(3, "FACETKEYS", fc_e, [n.encode() for n, _ in facets], 4096)
    if appear: put(5, "APPEARANCEKEYS", ap_e, [k for k, _ in appear], 4096)
    bm = []
    for ident in W.bitmap_order(rend, kf, cat.bmk):
        marker, _, _, dm = cat.bmk[ident]
        vals = {7: 0xFFFFFFFF, 13: 1, 1: 0xFFFFFFFF, 2: 0xFFFFFFFF, 3: 1, 17: 0xFFFFFFFF, 9: dm, 8: 1, 11: 1, 12: marker}
        bm.append((ident, struct.pack(f"<{4 + len(kf)}I", 1, 0, 4 * len(kf) + 4, len(kf), *[vals[t] for t in kf])))
    hi = len(B) + 1; B.append(("BITMAPKEYS", None)); B.append((None, None))
    ents = []
    for ident, v in bm: B.append((None, v)); ents.append((len(B), ident))
    ents.sort(key=lambda e: e[1])
    B[hi - 1] = ("BITMAPKEYS", W.tree(hi + 1, 1024, len(bm), 1, 0)); B[hi] = (None, W.leaf(ents, 1024))
    return W.bom(B)


def main(argv):
    import plistlib
    docs, o, i = [], {}, 0
    valued = {"--compile", "--minimum-deployment-target", "--app-icon", "--output-partial-info-plist", "--xcode"}
    while i < len(argv):
        a = argv[i]
        if a in valued: o[a] = argv[i + 1]; i += 2
        elif a.startswith("--"): i += 1
        else: docs.append(a); i += 1
    if "--xcode" in o: W.set_xcode(o["--xcode"])
    try: car, partial = compile_catalogues(docs, o.get("--minimum-deployment-target", "14.0"), o.get("--app-icon"))
    except CarError as e: print(e, file=sys.stderr); return 1
    if car:
        os.makedirs(o["--compile"], exist_ok=True); open(os.path.join(o["--compile"], "Assets.car"), "wb").write(car)
    if "--output-partial-info-plist" in o: plistlib.dump(partial, open(o["--output-partial-info-plist"], "wb"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
