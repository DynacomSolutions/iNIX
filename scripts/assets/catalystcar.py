#!/usr/bin/env python3 -I
"""Mac Catalyst Assets.car writer (10.INIX-544): what `actool --platform macosx --ui-framework-family uikit --target-device ipad` writes for an iOS catalogue, byte for byte, or a refusal.

  catalystcar.py CATALOGUE.xcassets --compile DIR --minimum-deployment-target 26.0 --app-icon AppIcon [--xcode 26|27] [--output-partial-info-plist FILE]

Measured on Xcode 26.0 (17A324) and 27.0 (27A266a), macOS 26.5 (runs 40839325777, 40839333290; examples/asset-oracle/catalyst-*): the Catalyst car is the iOS car thinned for the iPad idiom.
  * scale 3 is dropped (thinning parameters "<scale 2,1,1,1,2>"), image sets keep their 1x and 2x images at idiom 0;
  * the app icon keeps the `ipad` entries (idiom 2, dimension2 1.. in ascending point size) and the marketing icon, which becomes idiom 6 (Mac) at dimension2 after the last size; `iphone` entries are dropped;
  * the multi-size renditions (layout 1010) exist for idiom 2 and idiom 6; the icon images of one scale pack into a ZZZZPackedAsset sheet (the INIX-184 atlas rules);
  * colour sets are layout 1009 at idiom 0; the car carries the strings of the macOS actool and the platform "macosx-ios".
It reuses the writers of watchcar.py (INIX-141, 498, 502): the BOM allocation, deepmap2 and LZFSE payloads, the atlas packer, and texturecar.py for the colour rendition.
Refused: anything the oracle did not cover (other idioms or scales in an icon set, dark or tinted icons, vector images, other colour spaces, `.icon` bundles, texture sets).
"""
import json, os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import watchcar as W
import texturecar
from watchcar import CarError

IDIOM_PAD, IDIOM_MAC = 2, 6
MARK = lambda scales: sum(1 << k for k in {1} | set(scales))  # an app icon: one bit per scale present plus 1x's (the watchOS rule of 4.INIX-403)


def _png(folder, e, want=None):
    w, h, rgba = W.read_png(folder, e, folder, want); rgba = W.Rgba(rgba); rgba.gray = W.is_gray(rgba)  # actool stores a grey-valued bitmap as GA8 (7.INIX-238)
    return w, h, rgba


def _imageset(cat, folder, name):
    c = W.load(os.path.join(folder, "Contents.json")); imgs = [e for e in c.get("images", []) if e.get("filename")]
    if not imgs: raise CarError(folder, "image set holds no image")
    seen = set()
    for e in imgs:
        sc = e.get("scale", "1x")
        if set(e) - {"filename", "idiom", "scale"} or e.get("idiom", "universal") != "universal" or sc not in ("1x", "2x", "3x") or sc in seen:
            raise CarError(folder, f"unsupported image set entry {e}: only universal PNG images, one per scale, were compared with the Catalyst actool")
        seen.add(sc)
    # thinned for the iPad: the 3x image goes when a 1x or 2x image exists (c01-lab: 1x, 2x, 3x give 1x, 2x), and stays alone (c02-images Three)
    keep = [e for e in imgs if e.get("scale", "1x") != "3x" or not seen & {"1x", "2x"}]
    ident = cat.facet(name, 181, sum(1 << int(e.get("scale", "1x")[0]) for e in keep), 1, 1, 1)  # one bit per scale present
    for e in keep:
        sc = int(e.get("scale", "1x")[0]); w, h, rgba = _png(folder, e)
        cat.bitmap((0, 0, sc, 0, 0, 0, ident, 85, 181), e["filename"], 16, w, h, sc * 100, rgba)


SPACES = {"srgb": (1, ("red", "green", "blue", "alpha")), "display-p3": (3, ("red", "green", "blue", "alpha")), "gray-gamma-22": (2, ("white", "alpha"))}


def _component(v, where):
    """actool's reading of a component (c04-colors): a decimal with a point is a float32 widened to a double ("0.2", "1.0"); an integer or 0x hex is a byte, v / 255 as a double ("1", "0x33")."""
    t = str(v).strip()
    try: x = struct.unpack("<f", struct.pack("<f", float(t)))[0] if "." in t else int(t, 0) / 255
    except ValueError: raise CarError(where, f"colour component '{v}' is not a decimal with a point, an integer or a hex number")
    if not 0 <= x <= 1: raise CarError(where, f"colour component '{v}' is outside the range")
    return x


def _colour_csi(name, space, comps):
    return W.csi(1009, name, 0, 0, 0, 0, b"", W.tlv(1004, struct.pack("<II", 0, 0)) + W.tlv(1006, struct.pack("<I", 1)), b"RLOC" + struct.pack("<III", 1, space, len(comps)) + b"".join(struct.pack("<d", v) for v in comps))


def _colorset(cat, folder, name):
    cols = W.load(os.path.join(folder, "Contents.json")).get("colors", [])
    if not cols: raise CarError(folder, "unsupported colour set: one entry, or one entry and its dark variant, was compared with the Catalyst actool")
    cols = [e for e in cols if not (isinstance(e, dict) and set(e) <= {"idiom", "appearances", "color"} and not e.get("color"))]
    if not cols: return
    if len(cols) > 2: raise CarError(folder, "unsupported colour set: one entry, or one entry and its dark variant, was compared with the Catalyst actool")
    dark = False
    for e in cols:
        ap = e.get("appearances")
        if set(e) - {"idiom", "color", "appearances"} or e.get("idiom", "universal") != "universal" or (ap and ap != [{"appearance": "luminosity", "value": "dark"}]):
            raise CarError(folder, f"unsupported colour set entry {sorted(e)}: universal entries with an optional luminosity dark appearance are supported")
        c = e.get("color", {}); sp = SPACES.get(c.get("color-space"))
        if not sp: raise CarError(folder, f"unsupported colour space '{c.get('color-space')}' (srgb, display-p3 and gray-gamma-22 were compared)")
        try: comps = [_component(c["components"][k], folder) for k in sp[1]]
        except KeyError: raise CarError(folder, f"colour components {', '.join(sp[1])} are required")
        if ap: dark = True
        cat.pending.append((name, (1 if ap else 0), sp[0], comps))
    if sum(1 for e in cols if e.get("appearances")) > 1 or (dark and len(cols) == 1): raise CarError(folder, "unsupported colour set: a dark entry needs an any entry beside it")
    cat.dark = cat.dark or dark
    cat.facet(name, 217, 2, 1, 1, 1)


def _appicon(cat, folder, name):
    imgs = W.load(os.path.join(folder, "Contents.json")).get("images", []); rows, market = [], None
    for e in imgs:
        if set(e) - {"filename", "idiom", "scale", "size"}: raise CarError(folder, f"unsupported app icon entry {e}: dark, tinted and platform-specific icons were not compared with the Catalyst actool")
        idiom = e.get("idiom")
        if idiom == "ios-marketing":
            if e.get("size") != "1024x1024" or e.get("scale") != "1x": raise CarError(folder, "the ios-marketing icon must be 1024x1024 at 1x")
            if e.get("filename"): market = e
        elif idiom == "iphone": continue  # thinned away for --target-device ipad
        elif idiom == "ipad":
            if e.get("scale") not in ("1x", "2x"): raise CarError(folder, f"unsupported ipad icon scale {e.get('scale')}: 1x and 2x were compared")
            if e.get("filename"): rows.append(e)
        else: raise CarError(folder, f"unsupported icon idiom '{idiom}' (iphone, ipad and ios-marketing only)")
    if not rows and market is None: raise CarError(folder, "app icon holds no ipad icon and no marketing icon")
    sizes = sorted({W.pts(e["size"])[0] for e in rows}); idx = {s: i + 1 for i, s in enumerate(sizes)}; mi = len(sizes) + 1
    scales = {int(e["scale"][0]) for e in rows}
    last = mi if market else len(sizes)
    ident = cat.facet(name, 220, MARK(scales), ((1 << IDIOM_PAD) if rows else 0) | ((1 << IDIOM_MAC) if market else 0), 1, (1 << (last + 1)) - 1)
    ms = []
    for e in rows:
        pt = W.pts(e["size"])[0]; k = int(e["scale"][0]); px = round(pt * k); w, h, rgba = _png(folder, e, (px, px)); i = idx[pt]
        cat.bitmap((0, 0, k, IDIOM_PAD, 0, i, ident, 85, 220), e["filename"], 0, w, h, k * 100, rgba); ms.append((pt, pt, i))
    if rows: cat.add((0, 0, 1, IDIOM_PAD, 0, 0, ident, 85, 218), W.multisize_csi(name, [(int(a), int(b), i) for a, b, i in sorted(set(ms), key=lambda t: t[2])]))
    if market:
        w, h, rgba = _png(folder, market, (1024, 1024))
        cat.bitmap((0, 0, 1, IDIOM_MAC, 0, mi if rows else 1, ident, 85, 220), market["filename"], 0, w, h, 100, rgba)
        cat.add((0, 0, 1, IDIOM_MAC, 0, 0, ident, 85, 218), W.multisize_csi(name, [(1024, 1024, mi if rows else 1)]))
    cat.dim2 = True


def compile_catalogues(docs, mdt, app_icon=None):
    """Return (Assets.car bytes or None, partial Info.plist dict). Raises CarError."""
    major = mdt.split(".")[0]
    if mdt not in ("26.0", "27.0"): raise CarError(docs[0] if docs else ".", f"deployment target {mdt}: only 26.0 and 27.0 were measured against the Catalyst actool (the thinning string names the target by number)")
    W.CHUNK_WAYS = 3  # both Xcode 26.0 and 27.0 cut the LZFSE bitmaps of the Catalyst car in thirds (1024 rows: 341 + 341 + 341 + 1)
    cat, partial, icons = W.Cat(True), {}, []
    cat.catalyst = "macosx-ios"; cat.pending, cat.dark = [], False
    d = int(major) - 14  # 12 for 26.0, 13 for 27.0
    cat.thinning = ("optimized <idiom 2,2,6,7,7> <subtype 32401,32401,32401,32401,0> <scale 2,1,1,1,2> <gamut 0,0,0,0,0> <graphics -1,-1,-1,-1,-1> <graphicsfallback (),(),(),(),()> "
                    f"<memory 16,16,16,16,16> <deployment {d},{d},{d},{d},{d}> <hostedIdioms *>")
    for doc in docs:
        if not os.path.isdir(doc): raise CarError(doc, "asset catalogue not found")
        for n in sorted(os.listdir(doc)):
            p = os.path.join(doc, n); stem, ext = os.path.splitext(n)
            if not os.path.isdir(p): continue
            if ext == ".imageset": _imageset(cat, p, stem)
            elif ext == ".colorset": _colorset(cat, p, stem)
            elif ext == ".appiconset": icons.append((stem, p))
            else: raise CarError(p, f"unsupported asset type '{ext or 'folder'}' ({n}); this Catalyst writer compiles .imageset, .colorset and .appiconset only (INIX-544)")
    for s, p in icons:
        if s == app_icon: _appicon(cat, p, s); partial.update({"CFBundleIconFile": app_icon, "CFBundleIconName": app_icon})  # a name that is not in the catalogue gives no icon and no error (c03, c10)
    for name, ap, space, comps in cat.pending:
        ident = cat.facets[name][2]
        cat.add((ap, 0, 1, 0, 0, 0, ident, 85, 217), _colour_csi(name, space, comps))
    if not cat.rend and not cat.bitmaps: return None, partial
    try: return W.write_car(cat, mdt, "macosx"), partial
    finally: W.CHUNK_WAYS = 2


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
    try: car, partial = compile_catalogues(docs, o.get("--minimum-deployment-target", "26.0"), o.get("--app-icon"))
    except CarError as e: print(e, file=sys.stderr); return 1
    if car:
        os.makedirs(o["--compile"], exist_ok=True); open(os.path.join(o["--compile"], "Assets.car"), "wb").write(car)
    if "--output-partial-info-plist" in o: plistlib.dump(partial, open(o["--output-partial-info-plist"], "wb"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
