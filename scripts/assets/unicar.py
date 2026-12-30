#!/usr/bin/env python3
"""Assets.car writer for the asset kinds the older writers refuse, on all five Apple platforms (mo-u65lcr). Python 3 standard library only.

  unicar.py CATALOGUE.xcassets... --compile DIR --platform PLATFORM [--minimum-deployment-target V] [--target-device D]... [--launch-image NAME]

watchcar.py, maccar.py, tvcar.py and visioncar.py each write the forms they were measured on. This module writes one car from one rendition model for every platform: image sets (PNG, JPEG, PDF, SVG;
idioms, scales, appearances, size classes, memory and graphics classes, direction, gamut, slicing, insets), colour sets (system colours too), data sets, symbol sets, sprite atlases and tvOS launch images.
Every rule here was read from cars that Apple's actool 25098 (Xcode 27.1) wrote for probe catalogues; selftest_unified.py compares with the digests of such cars. App icons, image stacks and
complications come from the older writers and share the sheets of the car, texture sets from texturecar.py (numpy). A form that was not measured raises CarError, and nothing is written.

actool chooses one thing at random: the order of the value blocks behind APPEARANCEKEYS differs between runs of one command on one catalogue. This writer uses the order of the values; APPEARANCE_ORDER lets a test
ask for the order of the car it compares with.
"""
import itertools, math, os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I does not put the script directory on the path
import colourdm2, jpegfile, watchcar as W
CarError = W.CarError

APPEARANCE_ORDER = [None]  # a tuple of appearance values, or None for ascending

# ---- the key attributes ----
AP, LOC, SCALE, IDIOM, SUB, GLYPH_W, GLYPH_S, DIM2, DIM1, TARGET, GAMUT, DIR, WCLASS, HCLASS, GFX, MEM, IDENT, ELEM, PART, SIZE, LAYER = 7, 13, 12, 15, 16, 26, 27, 9, 8, 25, 24, 4, 20, 21, 23, 22, 17, 1, 2, 3, 11
ORDER = {False: (AP, LOC, SCALE, IDIOM, SUB, GLYPH_W, GLYPH_S, DIM2, DIM1, TARGET, GAMUT, DIR, WCLASS, HCLASS, GFX, MEM, IDENT, ELEM, PART), True: (AP, LOC, ELEM, PART, SIZE, DIR, IDENT, DIM1, DIM2, LAYER, SCALE, GAMUT, TARGET, GLYPH_W, GLYPH_S)}
ALWAYS = {False: {AP, LOC, SCALE, IDIOM, SUB, IDENT, ELEM, PART}, True: {AP, LOC, ELEM, PART, SIZE, IDENT, LAYER, SCALE}}  # the others are in the key only when a rendition uses them
LINK_ORDER = (ELEM, PART, DIR, DIM1, SCALE, IDENT, IDIOM, SUB, WCLASS, HCLASS, MEM, GFX, GAMUT, TARGET, AP)  # the attributes of a sheet's key as a packed member names them
SHEET_KEYS = (AP, LOC, SCALE, IDIOM, SUB, GAMUT, WCLASS, HCLASS, MEM, GFX, TARGET)  # bitmaps that agree in these share sheets; the direction does not separate them
def subtype_bit(k): return W.SUBTYPE_BIT[k[SUB]]
IMAGE, SHEET, COLOUR, VECTOR, GLYPH, ATLAS = 181, 181, 217, 42, 59, 127  # part numbers

class Plat:
    """What differs between the platforms: the idioms with their key values, the scales, the variant attributes that are kept, and the names in the metadata."""
    def __init__(s, name, meta, words, idioms, scales, vector_scales, keeps, mac=False, dark=True, thin=False):
        """thin: Mac Catalyst, whose car is the iOS car thinned for the iPad and, when it is a target device, for the Mac (Car.thin), with a string that says how it was thinned."""
        s.name, s.meta, s.words, s.idioms, s.scales, s.vector_scales, s.keeps, s.mac, s.dark, s.thin = name, meta, words, idioms, scales, vector_scales, keeps, mac, dark, thin

PLATS = {"ios": Plat("ios", "ios", (2, 1, 2), {"iphone": 1, "ipad": 2, "car": 4}, (1, 2, 3), (1, 2, 3), {SUB, GAMUT, DIR, WCLASS, HCLASS, MEM, GFX}),
         "catalyst": Plat("ios", "macosx-ios", (2, 1, 2), {"ipad": 2, "mac": 7}, (1, 2, 3), (1, 2), {SUB, GAMUT, DIR, WCLASS, HCLASS, MEM, GFX}, thin=True),
         "mac": Plat("mac", "macosx", (2, 1, 1), {"mac": 0}, (1, 2), (1, 2), {GAMUT, DIR}, mac=True),
         "tv": Plat("tv", "atv", (2, 1, 2), {"tv": 3, "tv-marketing": 6}, (1, 2), (1, 2), {GAMUT, DIR, MEM, GFX}),
         "watch": Plat("watch", "watch", (2, 1, 2), {"watch": 5}, (1, 2), (2,), {SUB, GAMUT, DIR, MEM, GFX}, dark=False),
         "vision": Plat("vision", "vision", (1, 1, 4), {"vision": 8}, (1, 2), (2,), {GAMUT, DIR, WCLASS, HCLASS, MEM, GFX})}
PLATFORM = {"catalyst": "catalyst", "iphoneos": "ios", "iphonesimulator": "ios", "macosx": "mac", "appletvos": "tv", "appletvsimulator": "tv", "watchos": "watch", "watchsimulator": "watch", "xros": "vision", "xrsimulator": "vision"}
ICON_FORMS = {"ios": ("ios",), "catalyst": ("ios", "mac"), "mac": ("mac",), "watch": ("watch",), "tv": (), "vision": ()}  # whose entries of an app icon set each platform can use
DEVICE_IDIOMS = {"iphone": {1, 4}, "ipad": {2}, "mac": {0, 7}, "tv": {3, 6}, "watch": {5}, "vision": {8}}  # --target-device -> the idiom values it asks for; the Mac is 0 in a car for macOS and 7 in one for Mac Catalyst (cm-*, co-*)
TAKES = {7: (7, 2)}  # a target idiom takes the entry of its own idiom, else the universal one; the Mac idiom of Mac Catalyst takes that of the iPad between the two (u-macidiom-catalyst, cm-macidiom)

APPEARANCES = {False: {(): 0, ("dark",): 1, ("high",): 2, ("dark", "high"): 3, ("light",): 4}, True: {(): 0, ("dark",): 1, ("high",): 3, ("dark", "high"): 6, ("light",): 8}}
APPEARANCE_NAMES = {False: {0: "UIAppearanceAny", 1: "UIAppearanceDark", 2: "UIAppearanceHighContrastAny", 3: "UIAppearanceHighContrastDark", 4: "UIAppearanceLight", 10: "ISAppearanceTintable"},
                    True: {0: "NSAppearanceNameSystem", 1: "NSAppearanceNameDarkAqua", 3: "NSAppearanceNameAccessibilitySystem", 6: "NSAppearanceNameAccessibilityDarkAqua", 8: "NSAppearanceNameAqua", 10: "ISAppearanceTintable"}}
VARIANTS = {"memory": (MEM, {"1GB": 1, "2GB": 2, "3GB": 4, "4GB": 3, "6GB": 6, "8GB": 8}), "graphics-feature-set": (GFX, {"metal1v2": 1, "metal2v2": 2, "metal3v1": 3, "metal3v2": 4, "metal4v1": 5, "metal5v1": 6}),
            "width-class": (WCLASS, {"compact": 1, "regular": 2}), "height-class": (HCLASS, {"compact": 1, "regular": 2}), "language-direction": (DIR, {"left-to-right": 5, "right-to-left": 4}),
            "display-gamut": (GAMUT, {"sRGB": 0, "display-P3": 1}), "subtype": (SUB, {"retina4": 568}), "screen-width": (SUB, {"<=145": 320, ">145": 384, ">161": 340, ">183": 390})}
NEUTRAL = {"filename", "idiom", "scale", "appearances", "unassigned", "color", "universal-type-identifier", "resizing", "alignment-insets"}  # attributes the callers read themselves

def refuse(path, msg): raise CarError(path, f"unsupported {msg} (not compared with actool, mo-u65lcr)")

class Bmp:
    """A bitmap rendition before it is packed: its key, its premultiplied rows in the stored pixel format and the blocks that describe its slices and insets."""
    def __init__(s, key, name, flags, w, h, rows, fmt=b"BGRA", opaque=False, slices=None, rect=None, layout=12, icon=None, full=None, solid=None, phantom=False, wide=None, place=None, turn=1):
        """place: the size of a sliced vector image before it was cut: the room it takes on a sheet. wide: the rows as half floats (premultiplied red, green, blue and alpha), for a bitmap of the display-P3 slot. icon: the straight pixels of an app icon image, stored by the encoders of watchcar.py (rows is then made when it is needed). For the layers of an image stack: full (all pixels are opaque), solid (the opaque bit when it
        stands alone) and phantom (a bitmap that takes room on a sheet and has no rendition; its picture may be smaller than its place)."""
        s.key, s.name, s.flags, s.w, s.h, s.rows, s.fmt, s.opaque, s.slices, s.rect, s.layout = key, name, flags, w, h, rows, fmt, opaque, slices, rect, layout
        s.icon, s.full, s.solid, s.phantom, s.wide, s.place, s.turn = icon, opaque if full is None else full, opaque if solid is None else solid, phantom, wide, place or (w, h), getattr(icon, "turn", turn)
    def blocks(s, link=None):
        t = W.tlv(1001, s.slices or struct.pack("<5I", 1, 0, 0, s.w, s.h)) + W.tlv(1003, struct.pack("<7I", 1, *(s.rect or (0, 0, 0, 0, s.w, s.h))))
        return t + (W.tlv(1010, link) if link else b"") + W.tlv(1004, struct.pack("<If", 0, 1.0)) + W.tlv(1006, struct.pack("<I", s.turn))

WIDE = b"WBGR"  # the pixel format of display-P3 content: 16 bits for each channel, in extended sRGB
GA16 = b"61AG"  # and of grey content: 16 bits for the grey and the alpha
BYTES = {b"BGRA": 4, W.GA8: 2, WIDE: 8, GA16: 4}
DEEP = {b"BGRA": WIDE, W.GA8: GA16, WIDE: WIDE, GA16: GA16}  # the format of the data behind the renditions of the display-P3 slot

def stored_rows(rgba, w, h, grey):
    """The rows of a straight RGBA picture as the car stores them: premultiplied BGRA, or grey and alpha."""
    if not grey: return W.premul_rows(rgba, w, h)
    g = W.ga8_rows(rgba, w, h); return [g[y * w * 2:(y + 1) * w * 2] for y in range(h)]

def padded(rows, w):
    """BGRA rows with the padding to 32 bytes that actool stores."""
    stride = (w * 4 + 31) // 32 * 32; pad = bytes(stride - w * 4); return b"".join(r + pad for r in rows), stride

def payload(rows, w, h, fmt, opaque, full=None):
    """(pixel data, row stride of tlv 1007) of image set content. full: whether every pixel is opaque, when the opaque bit says something else."""
    if max(w, h) > 0xFFFF: raise CarError(".", f"a bitmap of {w}x{h} pixels: the car has 16 bits for a side")
    if fmt == b"BGRA": pix, stride = padded(rows, w); return W.mlec(pix, h, w, stride, opaque, True), stride
    if fmt == W.GA8: return W.ga8_image(b"".join(rows), w, h, opaque), (w + 31) // 32 * 32 if (opaque if full is None else full) else (w * 4 + 31) // 32 * 32
    if w * h > W.CHUNK_PIXELS: raise CarError(".", f"unsupported 16-bit or display-P3 image of {w}x{h} pixels: larger than any that was compared with actool")
    grey = fmt == GA16; n, tag = (2, 18) if grey else (4, 20); v = struct.unpack(f"<{n * w * h}e", b"".join(rows)); words = [math.floor(x * 255 + .5) if i % n == n - 1 else math.floor(x * 512 + .5) for i, x in enumerate(v)]; flat = [struct.pack(f"<{n * w}h", *words[y * n * w:(y + 1) * n * w]) for y in range(h)]
    def body(kind, rows, per):
        zs = colourdm2.compress_bands([colourdm2.band_stream(rows[y:y + per], w, grey, True) if kind == 2 else b"".join(rows[y:y + per]) for y in range(0, h, per)])
        return b"dmp2" + bytes((kind, 1, 10, tag)) + b"".join((struct.pack("<I", len(z)) if i else struct.pack("<HHI", w, min(h, per), len(z))) + z for i, z in enumerate(zs))
    a, b = body(3, rows, colourdm2.BAND_BYTES // (2 * n * w)), body(2, flat, colourdm2.band_rows(w, 3 if grey else 7))  # half floats as they are, or the residual codes of their 512ths, whatever is smaller
    return W._dm2_mlec(a if len(a) < len(b) else b, opaque, tag), (w * (2 if grey and (opaque if full is None else full) else 8) + 31) // 32 * 32

GROW = [3] + [c + 1 for c in W.CF_CAPS[1:]]  # entries at which a hash table of W.CF_SIZES[i] buckets grows before the next one goes in: one more than it is made for

def dictionary_order(keys):
    """Enumeration order of the dictionary of identifiers behind BITMAPKEYS: watchcar.cf_dictionary_order with refitted growth points, and the final copy only when the entries belong in a table of another size.
    234 of 234 distinct orders in the live cars (3 to 1300 identifiers) fit."""
    def put(t, k):
        i = k * 2654435761 % len(t)
        while t[i] is not None: i = (i + 1) % len(t)
        t[i] = k
    def copy(t, n):
        new = [None] * W.CF_SIZES[n]
        for k in t:
            if k is not None: put(new, k)
        return new
    lvl, n, tab = 0, 0, [None] * W.CF_SIZES[0]
    for k in keys:
        if n >= GROW[lvl]: lvl += 1; tab = copy(tab, lvl)
        put(tab, k); n += 1
    need = next(i for i, c in enumerate(W.CF_CAPS) if c >= n)
    return [k for k in (tab if need == lvl else copy(tab, need)) if k is not None]

class Table:
    """A sorted table of the file (BOMTree). Its leaves hold up to CAP[block size] entries: a leaf that gets one more keeps the first half, rounded up, and a new node takes the others; the first split also adds the root.
    The nodes get their block numbers at that moment (1300 colours: 4, 5 and 16 leaves with the block numbers of actool)."""
    CAP = {4096: 510, 1024: 126}
    def __init__(s, blocks, name, bs=4096, flag=0):
        s.B, s.bs, s.flag, s.root = blocks, bs, flag, 0; blocks.append((name, None)); s.at = len(blocks); s.name = name; s.nodes = [[s.block(), []]]; s.count = 0
    def block(s): s.B.append((None, None)); return len(s.B)
    def insert(s, order, value, key, inline=b""):
        """order: what the table is sorted by; value: a block number; key: the block number of the key, or the key itself in a table with flag 1; inline: the key's bytes."""
        k = 0; s.count += 1
        while k + 1 < len(s.nodes) and order > s.nodes[k][1][-1][0]: k += 1
        es = s.nodes[k][1]; i = len(es)
        while i and es[i - 1][0] > order: i -= 1
        es.insert(i, (order, value, key, inline))
        if len(es) > s.CAP[s.bs]:
            h = (len(es) + 1) // 2; s.nodes.insert(k + 1, [s.block(), es[h:]]); del es[h:]
            if not s.root: s.root = s.block()
            if len(s.nodes) > s.CAP[s.bs]: raise CarError(".", f"the catalogue has too many assets for a two-level {s.name} table")
    def finish(s):
        same = not s.flag and s.count and len({len(e[3]) for _, es in s.nodes for e in es}) == 1; size = len(s.nodes[0][1][0][3]) if same else 0
        def node(leaf, es, last, fw, bw):
            n = struct.pack(">HHII", leaf, len(es), fw, bw) + b"".join(struct.pack(">II", a, k) for a, k, _ in es) + struct.pack(">I", last) + (b"".join(e[2] for e in es) if same else b""); return n + bytes(max(0, s.bs + size * len(es) - len(n)))
        for i, (at, es) in enumerate(s.nodes): s.B[at - 1] = (None, node(1, [e[1:] for e in es], 0, s.nodes[i + 1][0] if i + 1 < len(s.nodes) else 0, s.nodes[i - 1][0] if i else 0))
        if s.root: s.B[s.root - 1] = (None, node(0, [(at, *es[-1][2:]) for at, es in s.nodes[:-1]], s.nodes[-1][0], 0, 0))
        s.B[s.at - 1] = (s.name, W.tree(s.root or s.nodes[0][0], s.bs, s.count, s.flag, 0 if s.flag else size if same else 0xFFFFFFFF))

def csi(layout, name, flags, w, h, scale_pct, fmt, tlvs, data):
    """W.csi with the colour space word 0 for renditions without pixels of their own format (data and vector files), 4 for the 16 bit colour form and 6 for the 16 bit grey form."""
    out = W.csi(layout, name, flags, w, h, scale_pct, fmt, tlvs, data)
    space = {b"ATAD": 0, b" GVS": 0, b" FDP": 0, WIDE: 4, GA16: 6}.get(fmt); return out if space is None else out[:28] + struct.pack("<I", space) + out[32:]

TARGET_INDEX = ((27, 0, 13), (26, 0, 12), (18, 0, 11), (17, 4, 10), (17, 0, 9), (16, 0, 8), (15, 0, 7), (14, 0, 6), (13, 0, 5), (12, 2, 4), (12, 0, 3))

def thinning(mdt):
    """The thinning string of a Mac Catalyst car. actool writes the deployment target as an index: TARGET_INDEX has the first release (major, minor) of each, read from the cars of 25 targets from 12.0 to 27.0."""
    v = (tuple(map(int, str(mdt).split("."))) + (0,))[:2]; n = next((i for a, b, i in TARGET_INDEX if v >= (a, b)), None); five = lambda v: ",".join([str(v)] * 5)
    if n is None: raise CarError(".", f"unsupported deployment target {mdt} for Mac Catalyst (compared with actool from 12.0)")
    return f"optimized <idiom 2,2,6,7,7> <subtype 32401,32401,32401,32401,0> <scale 2,1,1,1,2> <gamut {five(0)}> <graphics {five(-1)}> <graphicsfallback {five('()')}> <memory {five(16)}> <deployment {five(n)}> <hostedIdioms *>"

def second_hash(name):
    """The identifier of a name whose W.name_hash another asset holds already: the four 16-bit words of the 64-bit hash folded with XOR, plus 1 (48 of 48 colliding names of a 1300 colour catalogue)."""
    h = 0x189D7
    for b in W.name_units(name): h = h * 33 + b & (1 << 64) - 1
    return (h ^ h >> 16 ^ h >> 32 ^ h >> 48) + 1 & 0xFFFF

class Car:
    """The renditions, facets and tables of one car."""
    def __init__(s, plat, mdt, devices=None):
        s.plat, s.mdt, s.rend, s.bitmaps, s.facets, s.apps, s.table, s.notes, s.inferred, s.inexact, s.headers, s.launch, s.twins, s.chances = plat, str(mdt), [], [], {}, set(), False, [], [], set(), set(), [], set(), set()
        s.unfit, s.icon_set, s.mac_icon, s.stacks, s.lossy, s.redone, s.recoded, s.skipped = None, None, False, {}, set(), {}, set(), []  # the catalogue whose app icon set has nothing for the platform; the folder of the app icon set in the car; a Mac Catalyst icon from images for the Mac; {tvOS image stack: its size}; sets with lossy compression; {PDF file: why its copy in the car can differ}; texture sets with ASTC pictures; Icon Composer bundles that the car is without
        s.launch_extra, s.nested_icons, s.vision_one_layer = [], [], []
        s.named, s.nested = set(), {}; odd = [d for d in devices or () if d not in DEVICE_IDIOMS]
        if odd: raise CarError(".", f"unknown target device '{odd[0]}'")
        own = set().union(*(DEVICE_IDIOMS[d] for d in devices)) if devices else {2} if plat.thin else set() if plat.name == "tv" else set(plat.idioms.values())  # without a device, a car for tvOS has the universal images only (nv-tv)
        s.targets = own & set(plat.idioms.values()); s.abroad = {d for d in devices or () if not DEVICE_IDIOMS[d] & s.targets}  # abroad: the devices of other platforms that the run names
        if devices and not s.targets: raise CarError(".", f"unsupported target devices {sorted(devices)} for this platform")
        s.reach = {i for t in s.targets for i in TAKES.get(t, (t,))}

    def doubts(s):
        """[(file, how the car can differ from actool's because of it)]."""
        return [(p, "actool compresses the pictures of this set with loss; this car has them without loss") for p in sorted(s.lossy)] + [(p, "the ASTC pictures of this texture come from another encoder: they are close to actool's, but not the same") for p in sorted(s.recoded)] + [(p, "the pictures of the icon do not have the glass, light and shadow effects that actool gives to its layers" if p.endswith(".icon") else "the picture can differ from actool's in single pixels") for p in sorted(s.inexact)] + [(p, "the copy of this PDF file in the car can differ from actool's: " + "; ".join(t)) for p, t in sorted(s.redone.items())] + [(p, "the metadata of the picture can differ from actool's") for p in sorted(s.headers)] + [
            (p, "actool also stores this 16-bit grey layer with all its bits; this car has the 8-bit form only") for p in sorted(s.twins)] + [
            (p, "actool takes one of the entries that differ only in having a language direction or a scale, another one from run to run; this car has the one without a direction, or else the first") for p in sorted(s.chances)] + [(p, f"stored with the type {u}, inferred from the file extension") for p, u in s.inferred] + [
            (n, "a symbol set and sets of two other kinds have this name: actool describes it in one of two ways") for n in sorted({n for e, n in s.named if e == ".symbolset" and sum(m == n for _, m in s.named) > 2})] + [
            (p, f"this Icon Composer icon is not in the car: what actool makes of one for {'tvOS' if s.plat.name == 'tv' else 'watchOS'} was not measured") for p in s.skipped] + [
            (p, f"additional launch image set '{n}' was compiled with a Linux-generated facet name") for p, n in s.launch_extra] + [
            (p, f"app icon set '{nested_n}' is nested inside a namespace folder; compiled using top-level set '{top_n}'") for p, nested_n, top_n in s.nested_icons] + [
            (p, f"single-layer visionOS app icon '{n}' was compiled on Linux without Apple actool parity") for p, n in s.vision_one_layer]

    def facet(s, name, part=IMAGE, elem=85, after=()):
        ident = W.name_hash(name); taken = {f[IDENT] for f in s.facets.values()}
        if (f := s.facets.get(name)) and elem == f[ELEM] == 85 and part and f.get(PART): f.update({PART: IMAGE if IMAGE in (part, f[PART]) else part, **dict(after)}); return f[IDENT]  # sets of two kinds share a name (dm-*); for an image and a data file write() finds one key twice, as actool does
        if name in s.facets: raise CarError(name, "two assets have this name")
        if ident in taken:
            if len(taken) == 0xFFFF: raise CarError(name, "the catalogue has more assets than there are CoreUI name identifiers")
            ident = second_hash(name)
            while not ident or ident in taken: ident = ident + 1 & 0xFFFF  # the next free number (ti-ids)
        s.facets[name] = {ELEM: elem, **({PART: part} if part else {}), IDENT: ident, **dict(after)}; return ident

    def again(s, ext, name):
        """Whether the car has another set of this kind with this name: actool compiles the first one that has content for the platform and warns about both (dn-*)."""
        met = (ext, name) in s.named; s.named.add((ext, name)); return met

    def add(s, key, csi): s.rend.append((key, csi))
    def note(s, key): s.table = True; s.apps.add(key.get(AP, 0))

    # ---- sheets ----
    def link(s, x, y, w, h, key, layout):
        pairs = b"".join(struct.pack("<HH", a, key[a]) for a in LINK_ORDER if key.get(a)) + bytes(4)
        return b"KLNI" + struct.pack("<5I", 0, x, y, w, h) + struct.pack("<HHH", layout, len(pairs), 0) + pairs

    def sheet(s, members, key, name, opaque, blocks=b"", colour=False):
        """Packs the bitmaps of one sheet, writes them as layout 1003 and the sheet as layout 1004. colour: the sheet has a colour format, whatever its members are. A sheet without any rendition on it has the encoder of icons
        (vs-clear, vs-hole)."""
        W_, H, pos = W.grow_pack([b.place for b in members]); own = b"BGRA" if colour else members[0].fmt; fmt = DEEP[own] if key.get(GAMUT) else own; n = BYTES[fmt]
        for b, (x, y) in zip(members, pos):
            if not b.phantom: s.add(b.key, csi(1003, b.name, b.flags, b.w, b.h, b.key[SCALE] * 100, b.fmt, b.blocks(s.link(x, y, b.w, b.h, key, b.layout)), b""))
        icons = all(b.icon is not None for b in members)
        if icons and fmt not in (W.GA8, GA16):  # a sheet of app icons only has other encoders
            pix, stride = W.atlas_pixels(W_, H, [(x, y, b.w, b.h, b.icon) for b, (x, y) in zip(members, pos)]); s.add(key, W.atlas_csi(name, W_, H, key[SCALE] * 100, pix, stride, False)); return
        ground = {W.GA8: b"\0\xff", GA16: b"\0\0\0\x3c"}.get(fmt, bytes(n)) * W_ if opaque else bytes(n * W_); buf = [bytearray(ground) for _ in range(H)]
        for b, (x, y) in sorted(zip(members, pos), key=lambda t: s.order(t[0].key)):
            rows = [r[:n] + r + r[-n:] for r in (b.wide if key.get(GAMUT) else b.rows) or stored_rows(b.icon, b.w, b.h, fmt == W.GA8)]; top = H - (y + len(rows)) - 1; rows = [rows[0]] + rows + [rows[-1]]; at = (x - 1) * n
            for i, r in enumerate(rows[max(0, -top):], max(0, top)):  # only a hidden picture can reach over the edge of the sheet
                r = r[:n * W_ - at]; buf[i][at:at + len(r)] = laid_over(buf[i][at:at + len(r)], r) if b.phantom and opaque else r
        if icons or all(b.phantom for b in members): stride = (n * W_ + 31) // 32 * 32; data = W.mlec(b"".join(r.ljust(stride, b"\0") for r in buf), H, W_, stride, opaque, px=0 if fmt == GA16 else n)
        else: data, stride = payload([bytes(r) for r in buf], W_, H, fmt, opaque)
        t = W.tlv(1001, struct.pack("<5I", 1, 0, 0, 0, 0)) + blocks + W.tlv(1004, struct.pack("<If", 0, 1.0)) + W.tlv(1006, struct.pack("<I", 1)) + W.tlv(1007, struct.pack("<I", stride))
        s.add(key, csi(1004, name, 0, W_, H, key[SCALE] * 100, fmt, t, data))

    def order(s, key): return tuple(key.get(a, 0) for a in ORDER[s.plat.mac])

    def pack(s):
        """Packs the small bitmaps of image sets on sheets, the rules of watchcar.pack_bitmaps with any key attribute."""
        groups = {}
        for b in s.bitmaps: groups.setdefault(tuple(b.key.get(a, 0) for a in SHEET_KEYS), []).append(b)
        for gk, bs in groups.items():
            scale, base, dim1, classes = gk[2], {a: v for a, v in zip(SHEET_KEYS, gk) if v}, 0, {}
            limit = W.ATLAS_AREA * scale
            for b in bs: classes.setdefault((b.opaque, b.fmt in (W.GA8, GA16)) if b.w * b.h <= limit else None, []).append(b)
            alone = classes.pop(None, [])
            for (opaque, gray), ms in sorted(classes.items()):
                area = lambda b: b.place[0] * b.place[1]; ms.sort(key=lambda b: (-area(b), s.order(b.key))); small = [b for b in ms if area(b) < limit]
                if len(ms) < 2: alone += ms; continue
                take = small or ms; alone += [b for b in ms if small and b not in small]
                parts = W.atlas_partition([b.place for b in take], scale) if small else [range(len(take))]
                for part in (parts[i] for i in sorted(range(len(parts)), key=str)):  # the sheets of a class are numbered in the order of their numbers as text: 0, 1, 10, 11, 2 (x-rect, 14 sheets)
                    key = {**base, ELEM: 9, PART: SHEET, **({DIM1: dim1} if dim1 else {})}
                    s.sheet([take[i] for i in part], key, f"ZZZZPackedAsset-{scale}.{int(opaque)}.{int(gray)}-gamut{base.get(GAMUT, 0)}", opaque); dim1 += 1
            for b in alone: s.alone(b)

    def alone(s, b):
        if b.phantom: return
        if b.fmt == GA16 and b.icon is not None: stride = (4 * b.w + 31) // 32 * 32; data = W.mlec(b"".join(r.ljust(stride, b"\0") for r in b.wide), b.h, b.w, stride, b.opaque, px=0)
        elif b.icon is not None: s.add(b.key, W.bitmap_csi(b.name, b.flags, b.w, b.h, b.key[SCALE] * 100, b.icon, b.fmt == W.GA8)); return
        else: data, stride = payload(b.wide if b.fmt in (WIDE, GA16) else b.rows, b.w, b.h, b.fmt, b.solid, b.full)
        s.add(b.key, csi(b.layout, b.name, b.flags, b.w, b.h, b.key[SCALE] * 100, b.fmt, b.blocks() + W.tlv(1007, struct.pack("<I", stride)), data))

    def thin(s):
        """Mac Catalyst: the display-P3 and graphics variants go, of the memory variants the largest stays, a 3x image stays only when it stands alone, and a vector
        file stays only when its set preserves the vector data (it has a scale then). An asset without a rendition loses its name."""
        keys = [k for k, _ in s.rend] + [b.key for b in s.bitmaps]; rest = lambda k, *no: tuple(sorted((a, v) for a, v in k.items() if a not in no)); best = {}; low = {rest(k, SCALE) for k in keys if k.get(SCALE, 0) < 3}
        for k in keys: best[rest(k, MEM)] = max(best.get(rest(k, MEM), 0), k.get(MEM, 0))
        keep = lambda k: not k.get(GAMUT) and not k.get(GFX) and k.get(SCALE) and k.get(MEM, 0) == best[rest(k, MEM)] and (k.get(SCALE) != 3 or rest(k, SCALE) not in low)
        s.rend = [r for r in s.rend if keep(r[0])]; s.bitmaps = [b for b in s.bitmaps if keep(b.key)]; left = {k.get(IDENT) for k, _ in s.rend} | {b.key[IDENT] for b in s.bitmaps}; s.facets = {n: f for n, f in s.facets.items() if f[IDENT] in left}

    # ---- the file ----
    def write(s):
        if s.plat.thin: s.thin()
        s.pack(); s.bitmaps = []
        mac = s.plat.mac; used = set().union(*(k for k, _ in ((set(a for a, v in key.items() if v), 0) for key, _ in s.rend))); kf = [a for a in ORDER[mac] if a in ALWAYS[mac] or a in used]
        odd = used - set(kf)
        if odd: raise CarError(".", f"key attributes {sorted(odd)} have no place in this platform's key")
        pack = lambda k: struct.pack(f"<{len(kf)}H", *(k.get(a, 0) for a in kf)); rend = sorted(((pack(k), d, k) for k, d in s.rend), key=lambda t: t[0])
        for a, b in zip(rend, rend[1:]):
            if a[0] == b[0]: raise CarError(".", f"two renditions share the key {a[2]}")
        hdr = bytearray(436); hdr[0:4] = b"RATC"; core = 970 if s.plat.name == "ios" else 969; struct.pack_into("<IIII", hdr, 4, core, W.STORAGE, 0, len(rend)); meta = bytearray(1028); meta[0:4] = b"META"
        if mac: W.stamp(hdr, meta, core, "@(#)PROGRAM:CoreUI  PROJECT:CoreUI-969 [LAR]", W.X26_AUTHOR_MAC, W.X26_THEME_MAC)
        elif s.plat.thin: W.stamp(hdr, meta, W.CAT_COREUI, W.CAT_CAR, W.CAT_AUTHOR, W.CAT_THEME); t = thinning(s.mdt).encode(); meta[4:4 + len(t)] = t
        else: W.stamp(hdr, meta, core, f"@(#)PROGRAM:CoreUI  PROJECT:CoreUI-{core}" + ("" if s.plat.name in ("tv", "vision") else ".1"), W.X26_AUTHOR, {"ios": W.X26_THEME_IOS, "watch": W.X26_THEME_WATCH}.get(s.plat.name, W.X26_THEME_TV_VISION), s.plat.name == "ios")
        struct.pack_into("<III", hdr, 424, *s.plat.words)
        for off, t in ((260, s.mdt), (516, s.plat.meta)): meta[off:off + len(t)] = t.encode()
        names = APPEARANCE_NAMES[mac]; vals = sorted(s.apps | {0}) if s.table and (not mac or s.apps - {0}) else []
        if vals and APPEARANCE_ORDER[0]: vals = list(APPEARANCE_ORDER[0])
        appear = [(names[v].encode(), struct.pack("<H", v)) for v in vals]; facets = [(W.file_spelling(n).encode(), f) for n, f in sorted(s.facets.items(), key=lambda t: t[0].encode())]  # in the order of the names as they are on disk
        fval = lambda f: struct.pack("<HHH", 0, 0, len(f)) + b"".join(struct.pack("<HH", a, v) for a, v in f.items())
        B = [("CARHEADER", bytes(hdr))]; T = {n: Table(B, n) for n in ("RENDITIONS", "FACETKEYS") + (("APPEARANCEKEYS",) if appear else ())}
        def pair(table, order, key, value): B.append((None, key)); B.append((None, value)); T[table].insert(order, len(B), len(B) - 1, key)
        for n, v in appear: pair("APPEARANCEKEYS", n, n, v)
        for n, f in facets: pair("FACETKEYS", n, n, fval(f))
        B.append(("KEYFORMAT", b"tmfk" + struct.pack("<II", 0, len(kf)) + b"".join(struct.pack("<I", a) for a in kf))); seq = W.alloc_sequence([(k, d) for k, d, _ in rend])
        for i in seq: pair("RENDITIONS", i, rend[i][0], rend[i][1])
        B.append(("EXTENDED_METADATA", bytes(meta)))
        idents = {f[IDENT] for f in s.facets.values()}; masks = {i: dict.fromkeys(kf, 0) for i in idents}
        for _, _, k in rend:
            m = masks.get(k.get(IDENT, 0))
            if m is not None:
                for a in kf: m[a] |= 0xFFFFFFFF if a in (AP, IDENT, ELEM, PART) else 1 << (subtype_bit(k) if a == SUB and k.get(SUB) else k.get(a, 0))
        T["BITMAPKEYS"] = Table(B, "BITMAPKEYS", 1024, 1); seq = list(dict.fromkeys(i for i in (rend[i][2].get(IDENT, 0) for i in seq) if i in idents))
        for i in dictionary_order(seq + sorted(idents - set(seq))):
            B.append((None, struct.pack(f"<{4 + len(kf)}I", 1, 0, 4 * len(kf) + 4, len(kf), *(masks[i][a] for a in kf)))); T["BITMAPKEYS"].insert(i, len(B), i)
        for x in T.values(): x.finish()
        return W.bom(B)

# ---- PNG and JPEG files ----
def png_pixels(data, path): w, h, px = png_samples(data, path); px.turn = W.orientation(data); return w, h, px

def png_samples(data, path):
    """Any PNG (every bit depth and colour type, tRNS, Adam7) -> (width, height, straight RGBA bytes with .gray and .alpha as watchcar.png_decode). 8-bit files without tRNS outside a palette go through watchcar."""
    import zlib
    if data[:8] != b"\x89PNG\r\n\x1a\n": raise CarError(path, "not a PNG file")
    p, idat, hdr, plte, trns = 8, b"", None, b"", None
    while p + 8 <= len(data):
        n, t = struct.unpack(">I4s", data[p:p + 8]); body = data[p + 8:p + 8 + n]; p += 12 + n
        if t == b"IHDR": hdr = struct.unpack(">IIBBBBB", body)
        elif t == b"IDAT": idat += body
        elif t == b"PLTE": plte = body
        elif t == b"tRNS": trns = body
    if not hdr or not idat: raise CarError(path, "PNG has no IHDR or IDAT")
    w, h, depth, ctype, _, _, inter = hdr
    if depth in (8, 16) and not inter and (trns is None or ctype == 3): return W.png_decode(data, path)
    ch = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(ctype)
    if ch is None or depth not in (1, 2, 4, 8, 16) or ctype == 3 and not plte: raise CarError(path, f"damaged PNG header (bit depth {depth}, colour type {ctype})")
    if w <= 0 or h <= 0 or w * h > W.MAX_PIXELS: raise W.SecurityError(path, f"PNG dimensions {w}x{h} exceed pixel limit")
    passes = [(0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2)] if inter else [(0, 0, 1, 1)]
    need = sum(ph * (((pw * ch * depth + 7) // 8) + 1) for x0, y0, dx, dy in passes for pw, ph in [((w - x0 + dx - 1) // dx, (h - y0 + dy - 1) // dy)] if pw > 0 and ph > 0)
    raw = W.zlib_decompress(idat, need, path)
    if len(raw) < need: raise CarError(path, "PNG data has the wrong length")
    bpp = max(1, ch * depth // 8); pos = 0
    if depth < 16:
        top = (1 << depth) - 1; lut = bytes(v * 255 // top for v in range(top + 1))
        out = bytearray(w * h * 4); key = struct.unpack(f">{len(trns) // 2}H", trns) if trns and ctype != 3 else None
        if ctype == 3:
            plen = len(plte) // 3
            pal_rgba = [plte[3 * i:3 * i + 3] + bytes((trns[i] if trns and i < len(trns) else 255,)) for i in range(plen)]
        mask = (1 << depth) - 1; per_byte = 8 // depth
        for x0, y0, dx, dy in passes:
            pw, ph = (w - x0 + dx - 1) // dx, (h - y0 + dy - 1) // dy; stride = (pw * ch * depth + 7) // 8; prev = bytearray(stride)
            if not pw or not ph: continue
            if len(raw) < pos + ph * (stride + 1): raise CarError(path, "PNG data has the wrong length")
            for y in range(ph):
                f = raw[pos]; row = bytearray(raw[pos + 1:pos + 1 + stride]); pos += stride + 1
                for i in range(stride if f else 0):
                    a = row[i - bpp] if i >= bpp else 0; b = prev[i]; c = prev[i - bpp] if i >= bpp else 0
                    if f == 1: v = a
                    elif f == 2: v = b
                    elif f == 3: v = (a + b) // 2
                    elif f == 4: pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c); v = a if pa <= pb and pa <= pc else b if pb <= pc else c
                    else: raise CarError(path, f"PNG filter {f}")
                    row[i] = (row[i] + v) & 255
                prev = row
                vals = row if depth == 8 else [row[i // per_byte] >> (8 - depth - (i % per_byte) * depth) & mask for i in range(pw * ch)]
                row_off = (y0 + y * dy) * w
                if ctype == 3:
                    for x in range(pw):
                        idx = vals[x]
                        if idx >= plen: raise CarError(path, "palette index outside PLTE")
                        d = (row_off + x0 + x * dx) * 4; out[d:d + 4] = pal_rgba[idx]
                elif ch == 1:
                    k0 = key[0] if key is not None else -1
                    for x in range(pw):
                        v0 = vals[x]; c8 = lut[v0]; d = (row_off + x0 + x * dx) * 4
                        out[d] = c8; out[d + 1] = c8; out[d + 2] = c8; out[d + 3] = 0 if v0 == k0 else 255
                elif ch == 2:
                    for x in range(pw):
                        c8, a8 = lut[vals[2 * x]], lut[vals[2 * x + 1]]; d = (row_off + x0 + x * dx) * 4
                        out[d] = c8; out[d + 1] = c8; out[d + 2] = c8; out[d + 3] = a8
                elif ch == 3:
                    for x in range(pw):
                        r, g, b_ = vals[3 * x], vals[3 * x + 1], vals[3 * x + 2]; d = (row_off + x0 + x * dx) * 4
                        out[d] = lut[r]; out[d + 1] = lut[g]; out[d + 2] = lut[b_]; out[d + 3] = 0 if key == (r, g, b_) else 255
                else:
                    for x in range(pw):
                        d = (row_off + x0 + x * dx) * 4
                        out[d] = lut[vals[4 * x]]; out[d + 1] = lut[vals[4 * x + 1]]; out[d + 2] = lut[vals[4 * x + 2]]; out[d + 3] = lut[vals[4 * x + 3]]
        px = W.Rgba(out); px.gray = ctype in (0, 4); px.alpha = ctype in (4, 6) or trns is not None
        return w, h, px
    grid = [None] * (w * h)
    for x0, y0, dx, dy in passes:
        pw, ph = (w - x0 + dx - 1) // dx, (h - y0 + dy - 1) // dy; stride = (pw * ch * depth + 7) // 8; prev = bytearray(stride)
        if not pw or not ph: continue
        if len(raw) < pos + ph * (stride + 1): raise CarError(path, "PNG data has the wrong length")
        for y in range(ph):
            f = raw[pos]; row = bytearray(raw[pos + 1:pos + 1 + stride]); pos += stride + 1
            for i in range(stride if f else 0):
                a = row[i - bpp] if i >= bpp else 0; b = prev[i]; c = prev[i - bpp] if i >= bpp else 0
                if f == 1: v = a
                elif f == 2: v = b
                elif f == 3: v = (a + b) // 2
                elif f == 4: pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c); v = a if pa <= pb and pa <= pc else b if pb <= pc else c
                else: raise CarError(path, f"PNG filter {f}")
                row[i] = (row[i] + v) & 255
            prev = row
            vals = struct.unpack(f">{pw * ch}H", row)
            for x in range(pw): grid[(y0 + y * dy) * w + x0 + x * dx] = tuple(vals[x * ch:x * ch + ch])
    out = bytearray(); key = struct.unpack(f">{len(trns) // 2}H", trns) if trns and ctype != 3 else None
    flat = [x for v in grid for x in v]; low8 = W.reduce16(flat, w, h, ch); small = iter(zip(*[iter(low8)] * ch))
    if ch > 2 and key is None: W.deep_grey(flat, ch, low8)
    for v in grid:
        low = next(small)
        c = list(low if ch > 2 else low[:1] * 3); out += bytes(c[:3]) + bytes((low[-1] if ch in (2, 4) else 0 if key == v else 255,))
    px = W.Rgba(out); px.gray = ctype in (0, 4); px.alpha = ctype in (4, 6) or trns is not None
    px.deep = [x for v in grid for x in (v if key is None else (*v, 65535 * (v != key)))], ch + (key is not None)
    return w, h, px

def read(folder, fn):
    return W.read_file(folder, fn)

def p3_profile(data, path):
    """The Display P3 profile of a PNG file as a pdfdraw.Space, None for a file without one. Other profiles are left to watchcar.colour_check."""
    import pdfdraw, zlib
    p = 8
    while p + 8 <= len(data):
        n, t = struct.unpack(">I4s", data[p:p + 8])
        if t == b"IDAT": return None
        if t == b"iCCP":
            try: s = pdfdraw.Space(3, W.zlib_decompress(data[p + 8:p + 8 + n].split(b"\0", 1)[1][1:], 1024 * 1024, path)).read(path)
            except (CarError, zlib.error, IndexError, struct.error): return None
            want = ((1.22494, -.04206, -.01964), (-.22494, 1.04206, -.07864), (0, 0, 1.09827)); same = s.curves and all(abs(a - b) < .004 for u, v in zip(s.m, want) for a, b in zip(u, v))
            return s if same and all(abs(f(x / 16) - pdfdraw.srgb_linear(x / 16)) < .002 for f in s.curves for x in range(17)) else None
        p += 12 + n

def p3_pixels(px, space):
    """(8 bit sRGB pixels, premultiplied half floats in extended sRGB) of straight Display P3 pixels, by the formulas of the two colour spaces. actool's converter gives another level in 1 of 50 of the 8 bit values."""
    enc = lambda v: -enc(-v) if v < 0 else v * 12.92 if v <= .0031308 else 1.055 * v ** (1 / 2.4) - .055
    near, far, seen, lin = bytearray(px), [0] * len(px), {}, [[f(v / 255) for v in range(256)] for f in space.curves]
    for i in range(0, len(px), 4):
        c = bytes(px[i:i + 4]); got = seen.get(c)
        if got is None: l = [t[v] for t, v in zip(lin, c)]; v = [enc(sum(l[j] * space.m[j][k] for j in range(3))) for k in range(3)]; got = seen[c] = bytes(int(max(0, min(1, x)) * 255 + .5) for x in v) + c[3:], [x * c[3] / 255 for x in v] + [c[3] / 255]
        near[i:i + 4], far[i:i + 4] = got
    near = W.Rgba(near); near.gray = False; return near, far

Q12 = [(v * 8192 + 255) // 510 for v in range(256)]  # a byte in 4096ths
def halves(v, n):
    """Numbers as rows of n half floats, by way of float32 (65455 / 65535 lies on a tie there)."""
    raw = struct.pack(f"<{len(v)}e", *struct.unpack(f"<{len(v)}f", struct.pack(f"<{len(v)}f", *v))); return [raw[i:i + 2 * n] for i in range(0, len(raw), 2 * n)]
def deep_rows(px, w, h):
    """The rows of a grey 16-bit picture as half floats: the grey times the alpha, and the alpha. A colour PNG that counts as grey (watchcar.deep_grey) gives its luminance: 9555 of 9560 pixels, the others lie in one translucent
    picture."""
    v, ch = px.deep; alpha = v[ch - 1::ch] if ch in (2, 4) else [65535] * (w * h); lin = lambda x: x / 12.92 if x <= .04045 else ((x + .055) / 1.055) ** 2.4; enc = lambda x: x * 12.92 if x <= .0031308 else 1.055 * x ** (1 / 2.4) - .055
    grey = v[0::ch] if ch < 3 else [r if r == g == b else 65535 * enc(sum(a * lin(x / 65535) for a, x in zip(W.LUMA, (r, g, b)))) for r, g, b in zip(v[0::ch], v[1::ch], v[2::ch])]
    return halves([x for g, a in zip(grey, alpha) for x in (g * a / 65535 / 65535, a / 65535)], 2 * w)
def unsure(px):
    """Whether a 16-bit picture with an alpha channel has a value next to a tie of the half floats. There the errors of actool's float32 steps decide: of 30000 such values, 5271 differ by one step from the best order of the steps
    that was found (tie-ios); macOS 26.7.3 u_greya16 GA16 premultiplication differs up to 6.86e-4 from a half tie (< 2^-10, scoped to GA16 so RGBA16 keeps 2^-11)."""
    v, ch = px.deep; tol = 2 ** -10 if ch == 2 else 2 ** -11
    near = lambda x: abs(math.frexp(x / 65535 / 65535)[0] * 2048 % 1 - .5) < tol
    return ch in (2, 4) and any(near(c * a) for k in range(ch - 1) for c, a in set(zip(v[k::ch], v[ch - 1::ch])))
def deep_colours(px, w, h):
    """The rows of a 16-bit colour picture as half floats, times their alpha (900 of 900 opaque pixels)."""
    v, ch = px.deep; alpha = v[3::4] if ch == 4 else [65535] * (w * h); return halves([x for i, a in enumerate(alpha) for x in (*(c * a / 65535 / 65535 for c in v[i * ch:i * ch + 3]), a / 65535)], 4 * w)
def grey_rows(px, w, atlas=False):
    """The rows of an 8-bit grey picture of a display-P3 slot as half floats, for a sheet of 16-bit greys. An opaque grey PNG and a translucent colour PNG give their values in 4096ths, a translucent grey PNG and an opaque colour PNG
    go through linear light of 12 bits (4478 of 4478 pixels of the four kinds). atlas: on the colour sheet of a sprite atlas only the grey PNGs do (536 of 536 pixels)."""
    lin, enc = W.light(); solid = px[3::4].count(255) == len(px) // 4; one = Q12 if (not px.gray if atlas else solid == px.gray) else [enc[v] for v in lin]; v = [x for g, a in zip(px[0::4], px[3::4]) for x in ((one[g] * Q12[a] + 2048 >> 12) / 4096, a / 255)]
    return [struct.pack(f"<{2 * w}e", *v[i:i + 2 * w]) for i in range(0, len(v), 2 * w)]
def wide_rows(v, w): return [struct.pack(f"<{4 * w}e", *v[i:i + 4 * w]) for i in range(0, len(v), 4 * w)]
def wide_values(px): return [Q12[v] / 4096 if i % 4 == 3 else (Q12[v] * Q12[px[i | 3]] + 2048 >> 12) / 4096 for i, v in enumerate(px)]  # premultiplied half floats of straight sRGB pixels: multiplied in 4096ths (560 of 560 translucent pixels)

def carve(px, w, h, cut):
    """The columns and rows of a picture that a sliced image keeps, put together. cut: the function of slicing() or None. px: bytes or a list, four values to the pixel."""
    if not cut: return w, h, px
    xs, ys, _, _ = cut(w, h); keep = lambda px, k: [v for y0, m in ys for y in range(y0, y0 + m) for x, n in xs for v in px[(y * w + x) * k:(y * w + x + n) * k]]; out = keep(px, 4)
    if not isinstance(px, list): out = W.Rgba(bytes(out)); out.gray, out.alpha = px.gray, px.alpha; out.deep = px.deep and (keep(*px.deep), px.deep[1])
    return sum(n for _, n in xs), sum(m for _, m in ys), out

def stored(w, h, px):
    """(w, h, stored rows, pixel format, opaque) of a straight RGBA picture."""
    grey = W.is_gray(px); return w, h, stored_rows(px, w, h, grey), W.GA8 if grey else b"BGRA", px[3::4].count(255) == w * h

def pixels(car, folder, fn):
    """stored() of a PNG file in sRGB."""
    path = os.path.join(folder, fn); data = read(folder, fn); W.colour_check(data, path); got = stored(*png_pixels(data, path))
    if got[3] == W.GA8 and data[24] == 16: refuse(folder, f"16-bit grey image '{fn}' in this kind of set")
    return got

# ---- catalogue entries ----
def contents(folder): return W.load(os.path.join(folder, "Contents.json"))  # actool does not look at a top-level key that it does not know (js-extra)
TYPES = {".appiconset", ".arobject", ".arreferenceimage", ".arresourcegroup", ".brandassets", ".colorset", ".complicationset", ".cubetextureset", ".dataset", ".gcdashboardimage", ".gcleaderboard", ".gcleaderboardset", ".icon", ".iconset",
         ".imageset", ".imagestack", ".imagestacklayer", ".launchimage", ".mipmapset", ".solidimagestack", ".solidimagestacklayer", ".spriteatlas", ".sticker", ".stickerpack", ".stickersequence", ".stickersiconset", ".symbolset", ".textureset"}
def split(folder):
    """(name, type) of a folder in a catalogue. The letter case of the type does not count (js-caps); another ending belongs to the name of a plain folder (js-dot)."""
    n = os.path.basename(folder.rstrip("/")); stem, ext = os.path.splitext(n); return (stem, ext.lower()) if ext.lower() in TYPES else (n, "")
def below(folder, prefix):
    """The prefix for the names of the sets in a folder: longer by its own name when it provides a namespace."""
    own = os.path.isfile(os.path.join(folder, "Contents.json")) and (contents(folder).get("properties") or {}).get("provides-namespace"); return f"{prefix}{split(folder)[0]}/" if own else prefix
def catalogues(docs):
    """The asset catalogues of a run, without its Icon Composer bundles, in the order in which actool reads them: by name, those of one name by path. The order on the command line does not count (qq-*, qr-path, qr-same*)."""
    return sorted((d for d in docs if not d.rstrip("/").endswith(".icon")), key=lambda d: (os.path.basename(d.rstrip("/")), os.path.abspath(d)))
def each_set(roots, skip=(), _seen=None):
    """(folder, prefix for its name, catalogue, name, type) of each set and plain folder, but for those in skip. roots: [(folder, prefix, catalogue)] of one place in each catalogue that has it. actool reads the catalogues as one
    tree, sorted by the path inside them as a text, "Icons 2/a" before "Icons/a" and "R/a" before "a". Of the sets with one name the first is in the car (qr-*)."""
    if _seen is None: _seen = [{os.path.realpath(r)} for r, _, _ in roots]
    rows = []
    for i, ((root, prefix, doc), seen) in enumerate(zip(roots, _seen)):
        doc_real = os.path.realpath(doc)
        for n in os.listdir(root):
            p = os.path.join(root, n); stem, ext = split(n)
            if n in skip or not os.path.isdir(p): continue
            if os.path.islink(p):
                rp = os.path.realpath(p)
                try: inside = os.path.commonpath([doc_real, rp]) == doc_real
                except ValueError: inside = False
                if not inside or rp in seen: raise W.SecurityError(p, "symlink loop or path outside asset catalogue")
            if ext in LABELS and not os.path.isfile(os.path.join(p, "Contents.json")): continue  # it passes over a set without a description (js-none, js-nocol)
            rows.append((n if ext else n + "/", i, p, prefix, doc, stem, ext, seen))
    for n, same in itertools.groupby(sorted(rows), key=lambda t: t[0]):
        same = list(same)
        for t in same: yield t[2:7]
        if n.endswith("/"):
            next_roots, next_seen = [], []
            for t in same:
                p, prefix, doc, seen = t[2], t[3], t[4], t[7]
                rp = os.path.realpath(p)
                if rp in seen: raise W.SecurityError(p, "symlink loop in asset catalogue")
                seen.add(rp)
                next_roots.append((p, below(p, prefix), doc)); next_seen.append(seen)
            yield from each_set(next_roots, _seen=next_seen)
def full_name(doc, folder):
    """The name of a set with the prefix of the folders above it."""
    at, prefix = doc, ""
    for part in os.path.relpath(folder, doc).split(os.sep)[:-1]: at = os.path.join(at, part); prefix = below(at, prefix)
    return prefix + split(folder)[0]
def set_names(docs):
    """{kind: names} that an option of the run can give the sets of these catalogues. An app icon set, a brand asset and a launch image set go by the bare name in every folder, the others by the full one (ns-*, np-*, sb-prefix, sc-nest, nc-*)."""
    out = {}
    for d in docs:
        for root, dirs, _ in os.walk(d):
            for n in dirs:
                stem, ext = split(n)
                if ext: out.setdefault(ext, set()).add(stem if ext in BARE else full_name(d, os.path.join(root, n)))
        if d.rstrip("/").endswith(".icon"): out.setdefault(".icon", set()).add(os.path.basename(d.rstrip("/"))[:-5])
    return out
def slot_of(e, ext):
    """What tells the slot of an entry from the others of its set. A symbol set has slots for the idioms, the language directions and light and dark only, a data set none for an appearance."""
    if ext == ".symbolset": return repr((e.get("idiom"), e.get("language-direction"), [a.get("value") for a in e.get("appearances") or [] if isinstance(a, dict) and a.get("appearance") == "luminosity"]))
    return repr(sorted((k, repr(v)) for k, v in e.items() if k not in ("filename", "color", "universal-type-identifier", "resizing", "alignment-insets") and not (k == "appearances" and ext == ".dataset")))
def winners(entries, ext):
    """The positions of the entries that have their slot (W.slot_winners); of several colours for one slot that is the first."""
    return W.slot_winners(entries, lambda e: slot_of(e, ext), (lambda e: None) if ext == ".colorset" else lambda e: e.get("filename"))
def filed(folder, entries, ext, types=None):
    """The entries that have their slot and a file on the disk, for an image with one of its types. actool warns about the others and goes on: remarks() has the lines."""
    es = [e for e in entries or [] if isinstance(e, dict)]; has = winners(es, ext); return [e for i, e in enumerate(es) if i in has and on_disk(folder, e, types)]
def on_disk(folder, e, types=None):
    fn = e.get("filename")
    if not fn: return False
    fn = str(fn)
    if types is not None and os.path.splitext(fn)[1].lower() not in types: return False
    W.safe_path(folder, fn)
    return W.safe_isfile(folder, fn)
IMAGE_TYPES = (".png", ".jpg", ".jpeg", ".jpe", ".pdf", ".svg", ".heic", ".heif")  # in another case a file of these types is compiled with a warning; a file of another type is not (90 names on iOS and macOS)

def appearance(car, folder, e):
    """The appearance value of an entry, None for one this platform drops."""
    got = []
    for a in e.get("appearances") or []:
        k, v = (a.get("appearance"), a.get("value")) if isinstance(a, dict) else (None, None)
        if (k, v) in (("luminosity", "dark"), ("luminosity", "light")) or (k, v) == ("contrast", "high"): got.append(v)
        elif (k, v) == ("luminosity", "tinted"): return None
        else: refuse(folder, f"appearance {a}")
    ap = APPEARANCES[car.plat.mac].get(tuple(sorted(got)))
    if ap is None: refuse(folder, f"appearance combination {got}")
    return ap if car.plat.dark or not ap else None

def attributes(car, folder, e, allowed, kind):
    """The key attributes of an entry (idiom, scale, appearance and variants) or None when actool leaves the entry out on this platform (an unassigned child or another idiom)."""
    odd = set(e) - allowed - NEUTRAL
    if odd: refuse(folder, f"attribute {sorted(odd)[0]!r} in an entry of {os.path.basename(folder)}")
    if e.get("unassigned") or e.get("idiom") is None: return None  # an entry without an idiom has no slot
    idiom = e["idiom"]; known = {"universal", "iphone", "ipad", "mac", "tv", "watch", "car", "vision", "watch-marketing", "ios-marketing", "tv-marketing"}
    if idiom not in known: refuse(folder, f"idiom {idiom!r}")
    if idiom != "universal" and car.plat.idioms.get(idiom) not in car.reach or idiom == "car" and kind in ("data set", "texture set") or idiom == "tv-marketing" and kind != "image set" or idiom == "mac" and kind in ("symbol set", "texture set") and car.plat.thin: return None  # these have no slot for CarPlay (ut-ios, zy-tdev-ios) or for the Mac idiom of Mac Catalyst (cm-macidiom, cm-texslots)
    k = {IDIOM: car.plat.idioms.get(idiom, 0)}; ap = appearance(car, folder, e); own = idiom != "universal"
    if ap is None: return None
    if ap and own and car.plat.name == "vision": return None
    if ap: k[AP] = ap
    sc = e.get("scale")
    if sc is not None:
        if sc not in ("1x", "2x", "3x"): refuse(folder, f"scale {sc!r}")
        if int(sc[0]) not in car.plat.scales or sc != "2x" and own and car.plat.name in ("watch", "vision") or (idiom, sc) in (("car", "1x"), ("ipad", "3x"), ("mac", "3x")): return None  # the idioms of watchOS and visionOS have 2x slots only, CarPlay has 2x and 3x, the iPad and the Mac 1x and 2x
        k[SCALE] = int(sc[0])
    for n in sorted(allowed & set(e)):
        a, table = VARIANTS[n]
        if e[n] not in table:
            if n in ("graphics-feature-set", "screen-width"): return None  # remarks() has the warning
            refuse(folder, f"{n} {e[n]!r}")
        if a not in car.plat.keeps or n == "screen-width" and car.plat.name != "watch" or n == "subtype" and car.plat.name != "ios": return None
        if table[e[n]]: k[a] = table[e[n]]
    return k

def assign(car, folder, entries, kind, allowed=frozenset(VARIANTS)):
    """[(key attributes, entry, own idiom?)] of the entries actool compiles: the slots of the other platforms are left out, and an entry only counts when some target idiom takes it: its own entry in the slot, else the one that TAKES names, else the universal one."""
    out, seen = [], {}
    for e in entries:
        if not isinstance(e, dict): refuse(folder, f"entry {e!r}")
        k = attributes(car, folder, e, allowed, kind)
        if k is None: continue
        own = e.get("idiom", "universal") != "universal"; slot = tuple(sorted((a, v) for a, v in {SCALE: 1, **k}.items() if a != IDIOM and v))
        if (slot, own, k[IDIOM]) in seen: car.chances.add(folder); continue  # an entry without a scale and one with 1x: the first one stays
        seen[slot, own, k[IDIOM]] = e; out.append((k, e, own, slot))
    done = []
    for k, e, own, slot in out:
        have = {i for s, o, i in seen if s == slot and o}
        if e["idiom"] == "tv-marketing" or not own and not car.targets or (k[IDIOM] if own else None) in {next((i for i in TAKES.get(t, (t,)) if i in have), None) for t in car.targets if t != 6}: done.append((k, e))  # an image for the App Store stands beside the others (mk-tv)
    if car.plat.name == "tv" and kind == "image set": done = [(k, e) for k, e in done if e.get("display-gamut") is None or (k.get(SCALE), e["display-gamut"]) in ((1, "sRGB"), (2, "display-P3"), (None, "sRGB"), (None, "display-P3"))]  # the 1x Apple TV shows sRGB, the 2x one P3: the other slots are unassigned children
    dirs = {k.get(DIR, 0) for k, _ in done}
    if 0 in dirs and len(dirs) > 1:
        bare = lambda k: tuple(sorted((a, v) for a, v in k.items() if a != DIR and v)); plain = {bare(k) for k, _ in done if not k.get(DIR)}; done = [(k, e) for k, e in done if not k.get(DIR) or bare(k) not in plain]; car.chances.add(folder)
        if kind != "image set" or any(k.get(DIR) for k, _ in done): refuse(folder, f"{kind} {os.path.basename(folder)}: entries with and without a language direction")
    return done

RESIZE = {("3-part-horizontal", "tile"): 20, ("3-part-horizontal", "fill"): 20, ("3-part-horizontal", "stretch"): 21, ("3-part-vertical", "tile"): 23, ("3-part-vertical", "fill"): 23, ("3-part-vertical", "stretch"): 24, ("9-part", "tile"): 30, ("9-part", "fill"): 30, ("9-part", "stretch"): 31}

def slicing(folder, r, per=1):
    """`resizing` of an entry -> (layout, cut function for pixels, slice list function of the cut size). per: pixels to the unit (a vector image has them in points)."""
    mode, c, ins = r.get("mode"), r.get("center") or {}, r.get("cap-insets") or {}; lay = RESIZE.get((mode, c.get("mode")))
    if lay is None or set(r) - {"mode", "center", "cap-insets"}: refuse(folder, f"resizing {r}")
    hor, ver = mode != "3-part-vertical", mode != "3-part-horizontal"; l, rt, t, b = (ins.get(k, 0) for k in ("left", "right", "top", "bottom")); cw, ch = c.get("width", 0), c.get("height", 0)
    if any(type(v) is not int or v < 0 for v in (l, rt, t, b, cw, ch)): refuse(folder, f"resizing {r}")
    l, rt, t, b, cw, ch = (v * per for v in (l, rt, t, b, cw, ch))
    def cut(w, h):
        xs = [(0, l), (l, cw), (w - rt, rt)] if hor else [(0, w)]; ys = [(0, t), (t, ch), (h - b, b)] if ver else [(0, h)]
        if hor and (l + cw + rt > w or not cw) or ver and (t + ch + b > h or not ch): raise CarError(folder, f"the caps and centre of {r} do not fit an image of {w}x{h} pixels")
        return xs, ys, w, h
    def slices(w, h):
        xs = [(0, l), (l, cw), (l + cw, rt)] if hor else [(0, w)]; ys = [(0, t), (t, ch), (t + ch, b)] if ver else [(0, h)]
        parts = [(x, h - y - m, n, m) for y, m in ys for x, n in xs]; return struct.pack("<I", len(parts)) + b"".join(struct.pack("<4I", *p) for p in parts)
    return lay, cut, slices

def insets(folder, i, w, h, per=1):
    """(left, top, right, bottom, width, height) of the alignment rectangle in pixels."""
    l, t, r, b = (i.get(n, 0) for n in ("left", "top", "right", "bottom"))
    if set(i) - {"left", "top", "right", "bottom"} or any(type(v) is not int or v < 0 for v in (l, t, r, b)) or (l + r) * per > w or (t + b) * per > h: refuse(folder, f"alignment insets {i}")
    return l * per, t * per, r * per, b * per, w - (l + r) * per, h - (t + b) * per

INTENT = {None: 16, "automatic": 16, "template": 8, "original": 0}

def image_flags(car, folder, props, done):
    """The rendition flags of an image set: the intent, 64 for one language direction alone, 256 for a set that keeps its vectors (on its PNG files too)."""
    known = {"template-rendering-intent", "preserves-vector-representation", "localizable", "on-demand-resource-tags", "auto-scaling", "compression-type"}; odd = set(props) - known
    if odd: refuse(folder, f"image set property {sorted(odd)[0]!r}")
    if (how := props.get("compression-type", "automatic")) == "lossy": car.lossy.add(folder)
    elif how not in ("automatic", "lossless"): refuse(folder, f"compression type {how!r}")
    if props.get("template-rendering-intent") not in INTENT: refuse(folder, f"rendering intent {props['template-rendering-intent']!r}")
    dirs = {k[DIR] for k, _ in done if k.get(DIR)}; return INTENT[props.get("template-rendering-intent")] | (64 if len(dirs) == 1 else 0) | (256 if props.get("preserves-vector-representation") else 0)

def image_bitmaps(car, folder, done, base, flags, colour=False):
    """The bitmap renditions of an image set's PNG files as Bmp, JPEG files are added to the car as files. An image of the display-P3 slot serves the sRGB slot too when that has none, and a PNG file with the Display P3
    profile gives an image for both slots. colour: grey images get colour pixels, as the sheets of a sprite atlas need them."""
    out, plain = [], lambda k: tuple(sorted((a, v) for a, v in {SCALE: 1, **k}.items() if a != GAMUT and v)); slots = {(plain(k), bool(k.get(GAMUT))) for k, _ in done}
    for k, e in done:
        fn = e["filename"]; at = {SCALE: 1, **{a: v for a, v in k.items() if v and a != GAMUT}, **base}; own = bool(k.get(GAMUT)); low = fn.lower()
        if low.endswith((".jpg", ".jpeg")):
            path = os.path.join(folder, fn); data = read(folder, fn); size = W.jpeg_size(path, data); car.headers |= set() if jpegfile.kept(data)[2] else {path}; lay, cut, slices = slicing(folder, e["resizing"]) if e.get("resizing") else (12, None, None)
            if cut: xs, ys, _, _ = cut(*size); size = sum(n for _, n in xs), sum(m for _, m in ys)
            if cut and e.get("alignment-insets"): refuse(folder, f"alignment insets of a sliced image '{fn}'")
            rect = insets(folder, e["alignment-insets"], *size) if e.get("alignment-insets") else None
            for key in ([at] if not own or (plain(k), False) not in slots else []) + ([{**at, GAMUT: 1}] if own else []): car.add(key, W.jpeg_csi(fn, flags, *size, at[SCALE] * 100, data, lay, slices and slices(*size), rect)); car.note(key)
            continue
        if low.endswith((".heic", ".heif")):
            import heicfile
            path = os.path.join(folder, fn); data = read(folder, fn); lay, cut, slices = slicing(folder, e["resizing"]) if e.get("resizing") else (12, None, None); rect = None
            w0, h0, px = heicfile.decode_rgba(data, path); turn = getattr(px, "turn", 1); w, h, px = carve(px, w0, h0, cut)
            if e.get("alignment-insets"):
                if slices: refuse(folder, f"alignment insets of a sliced image '{fn}'")
                rect = insets(folder, e["alignment-insets"], w, h)
            _, _, rows, fmt, opaque = stored(w, h, px); rows = stored_rows(px, w, h, False) if colour and fmt == W.GA8 else rows; rest = slices(w, h) if slices else None, rect, lay
            if not own or (plain(k), False) not in slots: out.append(Bmp(at, fn, flags, w, h, rows, fmt, opaque, *rest, turn=turn)); car.note(at)
            if own: out.append(Bmp({**at, GAMUT: 1}, fn, flags, w, h, rows, fmt, opaque, *rest, turn=turn)); car.note(at)
            continue
        if not low.endswith(".png"): refuse(folder, f"image format of '{fn}'")
        path = os.path.join(folder, fn); data = read(folder, fn); space = p3_profile(data, path); lay, cut, slices = slicing(folder, e["resizing"]) if e.get("resizing") else (12, None, None); rect = None
        if not space: W.colour_check(data, path)
        w0, h0, px = png_pixels(data, path); turn = px.turn; w, h, px = carve(px, w0, h0, cut); far = None
        if space: px, far = p3_pixels(px, space); car.inexact.add(path)
        if e.get("alignment-insets"):
            if slices: refuse(folder, f"alignment insets of a sliced image '{fn}'")
            rect = insets(folder, e["alignment-insets"], w, h)
        _, _, rows, fmt, opaque = stored(w, h, px); rows = stored_rows(px, w, h, False) if colour and fmt == W.GA8 else rows; rest = slices(w, h) if slices else None, rect, lay
        if not own or (plain(k), False) not in slots: out.append(Bmp(at, fn, flags, w, h, rows, fmt, opaque, *rest, turn=turn)); car.note(at)
        deep = fmt == W.GA8 and px.deep  # a grey 16-bit image has a second rendition with all its bits, in the display-P3 slot
        if px.deep and (deep or own) and unsure(px): car.inexact.add(path)
        if deep and deep[1] == 4 and not opaque and any(a != b or b != c for a, b, c in zip(*(deep[0][i::4] for i in range(3)))): car.inexact.add(path)
        if own or (space or deep) and (plain(k), True) not in slots:
            if space and fmt == W.GA8: refuse(folder, f"grey image '{fn}' with a Display P3 profile")
            wide, form = (deep_rows(px, w, h), GA16) if deep else (grey_rows(px, w, colour), fmt) if fmt == W.GA8 else (deep_colours(px, w, h) if px.deep and not far else wide_rows(far or wide_values(px), w), WIDE if far and not all(0 <= v <= 1 for v in far) else fmt)
            if colour and fmt == W.GA8: wide = [b"".join(r[i:i + 2] * 3 + r[i + 2:i + 4] for i in range(0, len(r), 4)) for r in wide]
            out.append(Bmp({**at, GAMUT: 1}, fn, flags, w, h, rows, form, opaque, *rest, wide=wide, turn=turn)); car.note(at)
    return out

def imageset(car, folder, name, atlas=None):
    """One image set: its bitmaps, returned when `atlas` is set (a sprite atlas packs them itself)."""
    c = contents(folder)
    done = assign(car, folder, filed(folder, c.get("images"), ".imageset", IMAGE_TYPES), "image set")
    if not done or car.again(".imageset", name): return []
    props = c.get("properties") or {}; flags = image_flags(car, folder, props, done); ident = car.facet(name); base = {IDENT: ident, ELEM: 85, PART: IMAGE}
    if any(e["filename"].lower().endswith((".svg", ".pdf")) for _, e in done):
        import vectorcar
        out = vectorcar.bitmaps(car, folder, done, base, flags, bool(props.get("preserves-vector-representation")))
        for b in out if atlas is not None else []:
            if b.fmt == W.GA8: b.rows = [b"".join(r[i:i + 1] * 3 + r[i + 1:i + 2] for i in range(0, len(r), 2)) for r in b.rows]  # colour pixels for the sheet of the atlas
    else: out = image_bitmaps(car, folder, done, base, flags, atlas is not None)
    if atlas is None: car.bitmaps += out
    return out

# ---- colour sets ----
SPACES = {"srgb": 1, "gray-gamma-22": 2, "display-p3": 3, "extended-srgb": 4, "extended-linear-srgb": 5, "extended-gray": 6}

def component(folder, v):
    """In a text, 0x hex bytes and integers are the exact quotient by 255 ("1" is 1/255, y-noicon-tv) and decimals are rounded to float32; a JSON number is the value itself (1 is 1.0, fy-int-parts), rounded in the same way."""
    try:
        if isinstance(v, str) and v.lower().startswith("0x"): return int(v, 16) / 255.0
        if isinstance(v, str) and "." not in v: return int(v) / 255.0
        return struct.unpack("<f", struct.pack("<f", float(v)))[0]
    except (TypeError, ValueError, OverflowError): raise CarError(folder, f"unsupported colour component {v!r}")

def colorset(car, folder, name):
    c = contents(folder); props = c.get("properties") or {}
    if set(props) - {"localizable", "on-demand-resource-tags"}: refuse(folder, "colour set property")
    ident = None; es = [e for e in c.get("colors", []) if isinstance(e, dict)]; has = winners(es, ".colorset")
    for k, e in assign(car, folder, [e for i, e in enumerate(es) if i in has and e.get("color")], "colour set", frozenset({"display-gamut"})):
        col = e["color"]
        if "reference" in col:
            import syscolours
            got = syscolours.find(car.plat.name, col.get("platform"), col["reference"], k.get(AP, 0))
            if got is None: refuse(folder, f"system colour {col.get('platform')} {col['reference']!r}")
            space, comps = got; ref = col["reference"].encode(); data = b"RLOC" + struct.pack(f"<III{len(comps)}d", 1, 0x100 | space, len(comps), *comps) + b"RLOC" + struct.pack("<II", 1, len(ref)) + ref
        else:
            space = SPACES.get(col.get("color-space")); v = col.get("components") or {}; names = ("white", "alpha") if space in (2, 6) else ("red", "green", "blue", "alpha")
            if space is None or set(col) - {"color-space", "components"}: refuse(folder, f"colour {col}")
            if set(v) != set(names): raise CarError(folder, f"a {col['color-space']} colour needs the components {', '.join(names)}")
            data = b"RLOC" + struct.pack(f"<III{len(names)}d", 1, space, len(names), *(component(folder, v[n]) for n in names))
        if ident is None:
            if car.again(".colorset", name): return
            ident = car.facet(name, COLOUR)
        key = {SCALE: 1, **{a: v for a, v in k.items() if v}, IDENT: ident, ELEM: 85, PART: COLOUR}; car.note(key)
        car.add(key, W.csi(1009, name, 0, 0, 0, 0, b"", W.tlv(1004, bytes(8)) + W.tlv(1006, struct.pack("<I", 1)), data))

# ---- data sets ----
UTIS = {"json": "public.json", "txt": "public.plain-text", "text": "public.plain-text", "xml": "public.xml", "html": "public.html", "htm": "public.html", "css": "public.css", "js": "com.netscape.javascript-source", "csv": "public.comma-separated-values-text",
        "plist": "com.apple.property-list", "rtf": "public.rtf", "pdf": "com.adobe.pdf", "png": "public.png", "jpg": "public.jpeg", "jpeg": "public.jpeg", "gif": "com.compuserve.gif", "heic": "public.heic", "heif": "public.heif", "svg": "public.svg-image", "webp": "org.webmproject.webp",
        "mp3": "public.mp3", "wav": "com.microsoft.waveform-audio", "mp4": "public.mpeg-4", "mov": "com.apple.quicktime-movie", "ttf": "public.truetype-ttf-font", "otf": "public.opentype-font", "zip": "public.zip-archive", "yaml": "public.yaml", "yml": "public.yaml",
        "geojson": "public.geojson", "usdz": "com.pixar.universal-scene-description-mobile"}

def dynamic_uti(ext):
    """The dynamic identifier of a file extension that no type declares: "1=" and the extension, five bits to a character (131 of 131 data sets of a live probe, one without an extension among them)."""
    bits = "".join(f"{b:08b}" for b in b"1=" + ext.encode()); bits += "0" * (-len(bits) % 5); return "dyn.a" + "".join("abcdefghkmnpqrstuvwxyz0123456789"[int(bits[i:i + 5], 2)] for i in range(0, len(bits), 5))

def inferred_uti(car, folder, fn):
    """The type identifier of a data file whose entry names none, from its extension: UTIS, or a dynamic identifier for an extension that is not there. The identifiers in UTIS are those of Apple's public documentation: the UTType reference, and for the older types the archived list of
    system-declared identifiers, which names their extensions too. NOT compared with a car from a Mac: the root the probes ran in has no type database, so actool stored a dynamic identifier for every extension there. The file
    is listed in car.inferred, and the stand-in refuses it in strict mode."""
    ext = os.path.splitext(fn)[1][1:]; uti = UTIS.get(ext.lower()) or dynamic_uti(ext)
    car.inferred.append((os.path.join(folder, fn), uti)); return uti

def dataset(car, folder, name):
    c = contents(folder); props = c.get("properties") or {}
    if set(props) - {"localizable", "on-demand-resource-tags"}: refuse(folder, f"data set property {sorted(props)}")
    es = [{k: v for k, v in e.items() if k != "appearances"} for e in filed(folder, [{"idiom": "universal", **e} for e in c.get("data", []) if isinstance(e, dict)], ".dataset")]; ident = None  # a data set has no slot for an appearance
    for k, e in assign(car, folder, es, "data set", frozenset({"memory", "graphics-feature-set"})):
        data = read(folder, e["filename"]); uti = e.get("universal-type-identifier") or inferred_uti(car, folder, e["filename"])
        if ident is None:
            if car.again(".dataset", name): return
            ident = car.facet(name)
        t = uti.encode() + b"\0"; key = {SCALE: 1, **{a: v for a, v in k.items() if v}, IDENT: ident, ELEM: 85, PART: IMAGE}
        car.add(key, csi(1000, "CoreStructuredImage", 0, 0, 0, 100, b"ATAD", W.tlv(1004, struct.pack("<If", 0, 1.0)) + W.tlv(1005, struct.pack("<II", len(t), 0) + t) + W.tlv(1006, struct.pack("<I", 1)), b"DWAR" + struct.pack("<II", 0, len(data)) + data))

# ---- sprite atlases ----
SPRITE_AREA = 2048 * 2048 * .85  # the pixels of the images at which a sheet of a sprite atlas is full, at every scale (3564000 takes another image, 3566000 does not); an image of more pixels stands alone, but when all of them have more they share one sheet
def spriteatlas(car, folder, name, prefix):
    """A sprite atlas: its members on sheets of their own (one per scale and variant, in colour also for grey images) and a layout 1005 rendition that names them."""
    c = contents(folder); props = c.get("properties") or {}
    if set(c) - {"info", "properties"} or set(props) - {"provides-namespace", "on-demand-resource-tags", "compression-type"} or props.get("compression-type", "automatic") not in ("automatic", "lossless", "lossy"): refuse(folder, f"sprite atlas property {sorted(props)}")
    if props.get("compression-type") == "lossy": car.lossy.add(folder)
    ns = f"{prefix}{name}/" if props.get("provides-namespace") else prefix; bs, names = [], []
    for n in sorted(os.listdir(folder)):
        p = os.path.join(folder, n); stem, ext = os.path.splitext(n)
        if not os.path.isdir(p) or ext != ".imageset": continue  # actool passes over a folder and over any other set in an atlas, and says nothing
        got = imageset(car, p, ns + stem, atlas=name)
        if got: names.append(ns + stem); bs += got
    if not bs: return
    ident = car.facet(prefix + name, 0, 9); groups = {}
    for b in bs: groups.setdefault(tuple((a, b.key[a]) for a in SHEET_KEYS if b.key.get(a)), []).append(b)
    names.sort(key=lambda n: n.encode())
    car.add({SCALE: 1, IDENT: ident, ELEM: 9, PART: ATLAS}, W.csi(1005, "CoreStructuredImage", 0, 0, 0, 100, b"", W.tlv(1004, bytes(8)) + W.tlv(1006, struct.pack("<I", 1)) + W.tlv(1013, struct.pack("<II", len(names), 0) + b"".join(struct.pack("<I", len(n.encode())) + n.encode() for n in names)), b""))
    for at, all_ in groups.items():
        base = {**dict(at), IDENT: ident, ELEM: 9, PART: SHEET}; scale = base[SCALE]; all_.sort(key=lambda b: (-b.w * b.h, car.order(b.key)))
        small = [b for b in all_ if b.w * b.h < SPRITE_AREA]
        for b in all_ if small else []:
            if b.w * b.h >= SPRITE_AREA: car.alone(b)
        all_ = small or all_
        cuts = W.atlas_partition([(b.w, b.h) for b in all_], scale, SPRITE_AREA) if small else [range(len(all_))]
        for dim, cut in enumerate(sorted(range(len(cuts)), key=str)):  # numbered in the order of their numbers as text, as in Car.pack (lc-ios, 11 sheets)
            ms = [all_[i] for i in cuts[cut]]; key = {**base, **({DIM1: dim} if dim else {})}; n = len(ms); parts = b""
            for b in sorted(ms, key=lambda b: car.order(b.key)):
                link = b"".join(struct.pack("<HH", a, b.key[a]) for a in LINK_ORDER if b.key.get(a)) + bytes(4); parts += bytes(24) + struct.pack("<fI", 1.0, len(link)) + link
            blocks = W.tlv(1012, struct.pack("<II", n, 0) + parts) + W.tlv(1020, struct.pack("<II", n, 0) + (bytes(8) + b"\1" + bytes(4)) * n) + W.tlv(1021, struct.pack("<II", n, 0) + bytes(20 * n)) + (W.tlv(1022, struct.pack("<II", n, 0) + bytes(12 * n)) if W.XCODE == 27 else b"")  # Xcode 26 has no block 1022 (Mac captures c664)
            car.note(key); car.sheet(ms, key, f"ZZZZExplicitlyPackedAsset-{scale}.0.0-gamut{key.get(GAMUT, 0)}", False, blocks, True)

# ---- tvOS launch images ----
def launchimage(car, folder, name):
    """A tvOS launch image set: the 1920 x 1080 point image, 1x for tvOS 9.0 and 2x for tvOS 11.0, as bitmaps that are never packed."""
    if car.plat.name != "tv": refuse(folder, "launch image set outside tvOS")
    try: low = float(car.mdt) < 13
    except ValueError: low = True
    if low: car.notes.append(f"{folder}: note: tvOS launch image compiled for deployment target {car.mdt}")
    c = contents(folder); ident, seen = None, set()
    if set(c) - {"images", "info"}: refuse(folder, "launch image set property")
    for e in filed(folder, c.get("images"), ".launchimage", IMAGE_TYPES):
        slot = (e.get("scale"), e.get("minimum-system-version"))
        if set(e) - {"filename", "idiom", "extent", "minimum-system-version", "orientation", "scale"} or e.get("idiom") != "tv" or e.get("extent") != "full-screen" or e.get("orientation") != "landscape" or slot in seen: refuse(folder, f"launch image entry {e}")
        seen.add(slot)
        if slot not in (("1x", "9.0"), ("2x", "11.0")): continue  # an unassigned child
        s = int(slot[0][0]); w, h, rows, fmt, opaque = pixels(car, folder, e["filename"])
        if (w, h) != (1920 * s, 1080 * s): continue  # actool leaves it out; remarks() has the warning
        if ident is None:
            facet_name = name
            if car.launch:
                car.launch_extra.append((folder, name))
                n_idx = len(car.launch)
                while facet_name in car.facets:
                    facet_name = f"{name}_{n_idx}"; n_idx += 1
            ident = car.facet(facet_name)
        car.alone(Bmp({SCALE: s, IDIOM: 3, IDENT: ident, ELEM: 85, PART: IMAGE}, e["filename"], 0, w, h, rows, fmt, opaque))
        car.launch.append({"UILaunchImageMinimumOSVersion": slot[1], "UILaunchImageName": facet_name, "UILaunchImageOrientation": "Landscape", "UILaunchImageSize": "{1920, 1080}"})

# ---- app icons and image stacks, collected by the older writers ----
CAT_KEYS = (AP, LOC, SCALE, IDIOM, SUB, DIM2, IDENT, ELEM, PART, GAMUT)  # the key tuples of watchcar.Cat
TV_KEYS = (AP, LOC, SCALE, IDIOM, SUB, DIM1, IDENT, ELEM, PART)  # and of tvcar.Cat

def adopt(car, attrs, facets, rend, bitmaps):
    """Takes over what an older writer collected: its facets, its renditions and its bitmaps, which then share sheets with the other bitmaps of the car."""
    for n, f in facets.items():
        if n in car.facets: raise CarError(n, "two assets have this name")
        if f[IDENT] in {g[IDENT] for g in car.facets.values()}: raise CarError(n, "two assets share the CoreUI name identifier")
        car.facets[n] = f
    at = lambda k: {a: v for a, v in zip(attrs, k) if v}
    for k, d in rend: car.add(at(k), d); car.note(at(k))
    for k, b in bitmaps: b.key = at(k); car.bitmaps.append(b); car.note(b.key)

def icon_bitmap(k, name, flags, w, h, pct, rgba):
    """[(key, Bmp)] of an app icon image: a second one with all its bits for a 16-bit grey."""
    rgba = W.Rgba(rgba); rgba.gray = W.is_gray(rgba); full = rgba[3::4].count(255) == w * h; out = [(k, Bmp(None, name, flags, w, h, None, W.GA8 if rgba.gray else b"BGRA", full, icon=rgba))]
    return out + [((*k, 1), Bmp(None, name, flags, w, h, None, GA16, full, icon=rgba, wide=deep_rows(rgba, w, h)))] if rgba.gray and rgba.deep else out

def appicon(car, folder, name):
    """An app icon set (or an Icon Composer bundle) of iOS, watchOS or macOS. Returns the watchcar.Cat, which knows the loose files, or None for a macOS set without an image of the right size (nw-one, nw-all)."""
    cat = W.Cat(car.plat.name == "ios"); cat.plat = "ios" if cat.ios else None; cat.pending = []; cat.only, cat.thin = (2,) if car.plat.thin else tuple(sorted(car.targets & {1, 2})) if cat.ios and car.targets != set(car.plat.idioms.values()) else None, car.plat.thin  # the icon of Mac Catalyst does not depend on the devices (cm-mixicon)
    cat.every_file = car.every_file
    if car.every_file and (car.plat.mac or car.plat.thin or folder.endswith(".icon")): raise CarError(folder, "unsupported option --standalone-icon-behavior all for an icon of the Mac or of Icon Composer: actool puts ten sizes in the icns file, not four")
    if folder.endswith(".icon"):
        import iconcar
        iconcar.compile_icon(cat, folder, name, form="mac" if car.plat.mac else "catalyst" if car.plat.thin else "ios")
    elif car.plat.mac or car.plat.thin and any(e.get("filename") for e in W.icon_entries(folder, "mac")):  # Mac Catalyst takes the icons for the Mac alone when a set has one (u-mixicon-catalyst, mk-macipad-cat, mk-onemac-cat)
        import maccar
        cat.deep = car.mac_icon = True
        if maccar._appicon(cat, folder, name) is False: return None
    else: W.appicon(cat, folder, name)
    if folder.endswith(".icon"): car.inexact.add(folder)  # the flattened icons: IconServices draws glass, light and shadow, which iconcar.py only comes near to
    bitmaps = [t for b in cat.bitmaps for t in icon_bitmap(*b)]
    if any(unsure(b.icon) for _, b in bitmaps if b.fmt == GA16): car.inexact.add(folder)
    adopt(car, CAT_KEYS, {n: {ELEM: e, PART: p, IDENT: i} for n, (e, p, i) in cat.facets.items()}, cat.rend, bitmaps); return cat

def stack_layers(car, folder, store=False):
    """The layers of a tvOS image stack for tvcar.imagestack(), without those that have no picture for the run. store: the icon for the App Store: its images for the TV or for every device at 1x count as images for the App Store (pf-full, tu-brand)."""
    import tvcar
    out = []
    for n, at in tvcar.layer_folders(folder):
        if at is None: continue
        doc = contents(at); done = assign(car, at, filed(at, doc.get("images"), ".imageset", IMAGE_TYPES), "image set"); pics = {}
        if done and image_flags(car, at, doc.get("properties") or {}, done) != 16 or any(e.get("resizing") or e.get("alignment-insets") or {a for a, v in k.items() if v} - {IDIOM, SCALE} for k, e in done): refuse(at, "variant of a layer picture")
        for k, e in done:
            slot = k.get(IDIOM, 0), k.get(SCALE, 1); fn = e["filename"]
            if store and slot[0] in (0, 3): slot = 6, slot[1]
            if store and slot != (6, 1): continue
            if slot in pics: refuse(at, "layer with one picture for the TV and one for the App Store")
            if not fn.lower().endswith(".png"): refuse(at, f"image format of '{fn}' in a layer of an image stack")
            pics[slot] = (fn, *W.read_png(at, {"filename": fn}, at))
        if pics: s, w, h = min((s, w, h) for (_, s), (_, w, h, _) in pics.items()); out.append((n, pics, tvcar.layer_frame(os.path.dirname(at), w // s, h // s)))
    return out

def stack_points(layers):
    """The size in points of the back layer, which is that of a stack without a size of its own."""
    return min((s, w // s, h // s) for (_, s), (_, w, h, _) in layers[0][1].items())[1:] if layers else None

def stack_size(folder):
    """The size in points of a tvOS image stack, None for one without a picture for the TV."""
    import tvcar
    return tvcar.canvas_size(folder) or stack_points(stack_layers(Car(PLATS["tv"], "0", ("tv",)), folder))

def tv_stack(car, collect):
    """collect(cat, notes): fills a tvcar.Cat with the image stacks and Top Shelf images of a brand asset; its bitmaps and the flattened pictures that only take room go to the car."""
    import tvcar
    cat = tvcar.Cat(); out = collect(cat, car.notes); bs = []
    for k, name, w, h, pct, rgba in cat.bitmaps:
        if rgba.gray and rgba.deep: car.twins.add(name)
        full = rgba[3::4].count(255) == w * h; bs.append((k, Bmp(None, name, 16, w, h, stored_rows(rgba, w, h, rgba.gray), W.GA8 if rgba.gray else b"BGRA", full and not rgba.layer, full=full, solid=full if rgba.gray else full and not rgba.layer)))
    for k, name, w, h, rgba in cat.phantoms:
        dw, dh, px = getattr(rgba, "draw", None) or (w, h, rgba); bs.append((k, Bmp(None, name, 16, w, h, W.premul_rows(px, dw, dh), b"BGRA", rgba[3::4].count(255) == w * h, phantom=True)))
    adopt(car, TV_KEYS, {n: {ELEM: 85, PART: p, IDENT: i} for n, (p, i) in cat.facets.items()}, cat.rend, bs); return out

def brandasset(car, folder, name):
    """The tvOS brand asset that the run names; returns its keys for the partial Info.plist. The sets in its folder go into the car like sets beside it, also those that its list leaves out (sb-odd). But actool draws the
    icon for the App Store on a canvas of its own size and stores it with the icon for the Home Screen: its layers have no prefix (sb-nest), and without the other icon it is left out (sb-large)."""
    import tvcar
    rows = [a for a in contents(folder).get("assets") or [] if isinstance(a, dict)]; prefix = name[:name.rfind("/") + 1]; stacks = dict(car.stacks)
    def listed(role, ext, size=None): return next((n[:-len(ext)] for n in (str(a.get("filename")) for a in rows if a.get("role") == role and a.get("idiom") == "tv" and size in (None, a.get("size"))) if n.endswith(ext) and W.safe_isdir(folder, n)), None)
    home, store = (listed("primary-app-icon", ".imagestack", s) for s in ("400x240", "1280x768")); path = lambda n: os.path.join(folder, n + ".imagestack")
    front, shop = (n and stack_layers(car, path(n), n == store) for n in (home, store))
    if home and shop and not front: raise CarError(folder, "unsupported brand asset: the icon for the App Store has pictures, the one for the Home Screen has none (actool writes it without a name, pf-storeonly)")
    def both(cat, notes):
        ident = lambda: cat.facet(prefix + home)
        if shop: tvcar.imagestack(cat, ident, store, shop, (1280, 768), True)
        if tvcar.imagestack(cat, ident, prefix + home, front, (400, 240)): car.inexact.add(path(home))
    if front: tv_stack(car, both)
    walk(car, [(folder, prefix, folder)], {}, None, {f"{n}.imagestack" for n in (home, store) if n}); car.stacks = stacks  # its stacks are no alternate icons
    shelf = {k: prefix + n for k, role in (("TVTopShelfPrimaryImage", "top-shelf-image"), ("TVTopShelfPrimaryImageWide", "top-shelf-image-wide")) if (n := listed(role, ".imageset")) and prefix + n in car.facets}
    return {**({"CFBundleIcons": {"CFBundlePrimaryIcon": prefix + home}} if front else {}), **({"TVTopShelfImage": shelf} if shelf else {})}

def laid_over(under, row):
    """A premultiplied row over the row under it, without transparency. actool paints the front layer of a small stack on the sheet of the opaque images in this way, without a rendition that points to it: in the bottom left
    corner of a place that is as large as the stack, also over a neighbour (u-stack-vision, b-stk-*, vs-smix, vs-smbig, vs-clear, vs-hole)."""
    out = bytearray(row)
    for i in range(0, len(row), 4):
        k = 255 - row[i + 3]
        if k: out[i:i + 4] = bytes(row[i + c] + (under[i + c] * k + 127) // 255 for c in range(3)) + b"\xff"
    return out

def solid_stack(car, folder, name):
    """A visionOS app icon: the renditions of visioncar.py, whose layer images share sheets with the other images of the catalogue. Returns the size of the bottom layer, which is that of the stack."""
    import visioncar as V
    layers = V.load_stack(folder, name); sizes = [l[3:5] for l in layers]
    if len(layers) == 1: car.vision_one_layer.append((folder, name))
    def key(scale, idiom, ident, part, element=V.ELEMENT_ICON, dim=0): return {a: v for a, v in ((SCALE, scale), (IDIOM, idiom), (DIM1, dim), (IDENT, ident), (ELEM, element), (PART, part)) if v}
    def add(k, d): car.add(k, d); car.note(k)
    sid = car.facet(name, IMAGE, V.ELEMENT_ICON); ids = [car.facet(f"{name}/{n}/{img}", IMAGE, V.ELEMENT_LAYER, ((IDIOM, V.IDIOM_VISION),)) for n, img, *_ in layers]; add(key(1, 0, sid, IMAGE), V.stack_csi(ids, sizes))
    for i, (ident, (n, img, fn, w, h, rgba)) in enumerate(zip(ids, layers)):
        full, grey = rgba[3::4].count(255) == w * h, W.is_gray(rgba); k = key(2, V.IDIOM_VISION, ident, IMAGE); car.note(k)
        if grey and getattr(rgba, "deep", None): car.twins.add(os.path.join(folder, n + ".solidimagestacklayer", fn))
        car.bitmaps.append(Bmp(k, fn, 16, w, h, stored_rows(rgba, w, h, grey), W.GA8 if grey else b"BGRA", full and not i, full=full))
        for dim, pix in V.layer_textures(rgba, w): add(key(2, V.IDIOM_VISION, ident, 0, V.ELEMENT_LAYER, dim), V.texture_meta_csi(f"{name}/{n}/{img}", ident, dim, full, w)); add(key(2, V.IDIOM_VISION, ident, IMAGE, V.ELEMENT_LAYER, dim), V.texture_csi(fn, dim, pix, w, h))
    flat = [(w, h, rgba) for *_, w, h, rgba in layers]; k = key(2, V.IDIOM_VISION, sid, V.PART_FLATTENED); add(k, V.flattened_csi(flat))
    (w, h), (tw, th) = sizes[0], sizes[-1]
    if w * h < W.ATLAS_AREA * 2: car.bitmaps.append(Bmp(k, V.FLATTENED, 16, w // 2 * 2, h // 2 * 2, W.premul_rows(layers[-1][5], tw, th), b"BGRA", True, phantom=True))  # on the sheet for colours even when it is grey (j-dstk-vision, vs-clear)
    return w, h

# role -> (width, height) in pixels for the watches of up to 145, up to 183 and more than 183 points; None: no such watch shows the family (mb-comp-*)
COMPLICATIONS = {"modular": ((52, 52), (58, 58), (64, 64)), "circular": ((32, 32), (36, 36), (40, 40)), "utilitarian": ((40, 40), (44, 44), (50, 50)), "extra-large": ((182, 182), (203, 203), (224, 224)), "graphic-corner": (None, (40, 40), (44, 44)),
                 "graphic-circular": (None, (84, 84), (94, 94)), "graphic-bezel": (None, (84, 84), (94, 94)), "graphic-large-rectangular": (None, (300, 94), (342, 108)), "graphic-extra-large": ((206, 206), (240, 240), (264, 264))}

def complication_lines(folder, es, every, at, compiled, low):
    """The lines about the images of a complication that do not have its size: (without a platform, for watchOS). folder: the image set; compiled: the run names the complication set; low: a deployment target before watchOS 7.0."""
    group, name = os.path.split(folder); role = next((a.get("role") for a in contents(group).get("assets") or [] if isinstance(a, dict) and a.get("filename") == name), None); size, rep, own = [], [], []
    if role not in COMPLICATIONS: return [], []
    for e, (t, odd, _, _) in zip(es, every):
        got = None if odd or e.get("idiom") != "watch" or not W.safe_isfile(folder, e["filename"]) else png_size(W.safe_path(folder, e["filename"])); width = e.get("screen-width"); want = COMPLICATIONS[role][0 if width == "<=145" else 2 if width == ">183" else 1]
        tag, image = f"{at}{t[:t.rindex('[2d]')]}: warning: " if got else "", f'"{name[:-len(".imageset")]}/{e["filename"]}"'
        if got and COMPLICATIONS[role][0] is None and width in ("<=145", ">145"): own += [] if low else [f"{tag}The image rep {image} is not applicable to this complication and should be removed when deploying to watchOS 7.0 or later."]
        elif got and got != want:
            size.append(f"{tag}{name}/{e['filename']} is {got[0]}x{got[1]} but should be {want[0]}x{want[1]}."); own.append(size[-1])
            rep.append(f'{tag}The image rep {image} in the watch complication set "{os.path.splitext(os.path.basename(group))[0]}" should be {want[0]} x {want[1]} pixels.')
    return size + rep, own if compiled else []

def role_names(folder):
    """{image set: its name in the car} for a complication set: that of its role, whatever the folder is called, or that of the folder when the list leaves it out (tr-*, sc-odd)."""
    roles = {a.get("filename"): a.get("role") for a in contents(folder).get("assets") or [] if isinstance(a, dict)}
    return {n: roles[n].replace("-", " ").title() if roles.get(n) in COMPLICATIONS else n[:-len(".imageset")] for n in sorted(os.listdir(folder)) if n.endswith(".imageset") and os.path.isdir(os.path.join(folder, n))}
def complicationset(car, folder, name):
    """The complication set that the run names: every image set in its folder, also one that its list leaves out (sc-odd)."""
    for n, title in role_names(folder).items(): imageset(car, os.path.join(folder, n), f"{name}/{title}")

# ---- the catalogue ----
ICON_KINDS = {".appiconset": ("ios", "watch", "mac"), ".icon": ("ios", "mac"), ".brandassets": ("tv",), ".solidimagestack": ("vision",)}
BARE = (".appiconset", ".brandassets", ".launchimage")  # the kinds that a run names without the prefix of their folder
NAMED = {".appiconset": "app icon set", ".imageset": "image set", ".colorset": "color set", ".dataset": "data set", ".symbolset": "symbol image set"}  # of these kinds, the first set with a name is compiled
IGNORED = (".stickersiconset", ".iconset")
SYMBOLLESS = {*ICON_KINDS, *IGNORED, ".solidimagestack", ".imagestack", ".complicationset", ".launchimage", ".dataset", ".textureset"}  # sets that get no symbol

def iconic(car, folder):
    """Whether an app icon set has an image that this platform can use."""
    return any(e.get("filename") for k in ICON_FORMS["catalyst" if car.plat.thin else car.plat.name] for e in W.icon_entries(folder, k))

def walk(car, roots, icons, launch, skip=()):
    """Adds the assets of folders, but for those in skip (see each_set()); icons: {kind: {name: (folder, name with its prefix)}} of the sets that an option has to name."""
    for p, prefix, doc, stem, ext in each_set(roots, skip):
        if ext == ".imageset": imageset(car, p, prefix + stem)
        elif ext == ".colorset": colorset(car, p, prefix + stem)
        elif ext == ".dataset": dataset(car, p, prefix + stem)
        elif ext == ".symbolset":
            import symbolcar
            symbolcar.symbolset(car, p, prefix + stem)
        elif ext == ".textureset":
            import texturecar
            texturecar.textureset(car, p, prefix + stem)
        elif ext == ".spriteatlas": spriteatlas(car, p, stem, prefix)
        elif ext == ".launchimage":
            if stem == launch: launchimage(car, p, prefix + stem)
        elif ext in ICON_KINDS or ext == ".complicationset":
            have, name = icons.setdefault(ext, {}), stem if ext in BARE else prefix + stem
            if ext == ".appiconset" and prefix: car.nested.setdefault(stem, (p, prefix + stem))
            if name not in have or ext == ".appiconset" and not iconic(car, have[name][0]) and iconic(car, p): have[name] = p, prefix + stem  # a set without an image for the platform is passed over (de-*, df-*)
        elif ext == ".imagestack" and car.plat.name == "tv":
            import tvcar
            layers = stack_layers(car, p); car.stacks[prefix + stem] = canvas = tvcar.canvas_size(p) or stack_points(layers)
            if layers and tv_stack(car, lambda cat, notes: tvcar.imagestack(cat, lambda: cat.facet(prefix + stem), prefix + stem, layers, canvas)): car.inexact.add(p)
        elif ext == ".imagestack":  # the pictures of its layers are plain images on the other platforms (mk-ios, mk-mac)
            import tvcar
            for layer, at in tvcar.layer_folders(p):
                if at: imageset(car, at, f"{prefix}{stem}/{layer}/Content")
        elif ext == ".stickerpack":
            import stickercar
            pack_dir = os.path.basename(p.rstrip("/"))
            seen = getattr(car, "seen_sticker_packs", None)
            if seen is None:
                seen = set()
                car.seen_sticker_packs = seen
            if pack_dir in seen:
                raise CarError(p, f"duplicate sticker pack '{pack_dir}' across .xcassets catalogues")
            seen.add(pack_dir)
            info = stickercar.compile_stickerpack(
                p, doc, car.sticker_loose,
                id_prefix=car.sticker_id_prefix,
                strings_file=car.sticker_strings_file,
            )
            car.sticker_packs = getattr(car, "sticker_packs", []) + [info["CFBundleIdentifier"]]
        elif ext == ".stickersiconset" and any(f != "Contents.json" for _, _, fs in os.walk(p) for f in fs):
            import stickercar
            ip = stickercar.compile_stickersiconset(p, doc, car.sticker_loose, role=car.sticker_icon_role)
            if ip: car.sticker_partial = {**getattr(car, "sticker_partial", {}), **ip}
        elif ext == "":
            if "." in stem and os.path.isfile(os.path.join(p, "Contents.json")) and any(isinstance(v, list) and v for v in contents(p).values()): refuse(p, f"asset type of '{stem}'")  # a type that this module does not know
        elif not any(f != "Contents.json" for _, _, fs in os.walk(p) for f in fs) and ext in IGNORED: pass  # Xcode's empty templates
        else: refuse(p, f"asset type '{ext}'")

LABELS = {".imageset": ("image set", "images"), ".colorset": ("color set", "colors"), ".dataset": ("data set", "data"), ".symbolset": ("symbol image set", "symbols"), ".launchimage": ("launch image set", "images"), ".appiconset": ("app icon set", "images")}
FILE_TYPES = {".symbolset": (".svg",), ".dataset": None, ".colorset": ()}  # the file types of a kind of set, IMAGE_TYPES for the others
GFX_TEXT = {"metal1v2": "apple1", "metal2v2": "apple2", "metal3v1": "apple3v1", "metal3v2": "apple3", "metal4v1": "apple4", "metal5v1": "apple5"}

def icon_text(e, tag="2d"):
    """The text of an app icon entry in actool's warnings."""
    lum = {a.get("appearance"): a.get("value") for a in e.get("appearances") or [] if isinstance(a, dict)}
    return "".join(f"[{v or ''}]" for v in (*(e.get(n) for n in ("platform", "idiom", "size", "role", "subtype", "scale", "display-gamut")), lum.get("luminosity"), lum.get("contrast"), None, tag, e.get("filename") or "(null)"))

def png_size(path):
    """(width, height) of a PNG file, None for another file."""
    try: d = W.read_file(os.path.dirname(path), os.path.basename(path), head=24)
    except (CarError, OSError): return None
    return struct.unpack(">II", d[16:24]) if d[:8] == b"\x89PNG\r\n\x1a\n" and len(d) == 24 else None

OLD_ICONS = {("ipad", "76x76", "1x"): "76x76@1x app icons only apply to iPad apps targeting releases of iOS prior to 10.0.",
             **{(d, n, f"{s}x"): f"{n}{'@2x' if s == 2 and n != '50x50' else ''} {what} icons only apply to {k} apps targeting releases of iOS prior to 7.0" for d, k, n, what in (("iphone", "iPhone", "57x57", "app"), ("ipad", "iPad", "50x50", "iPad spotlight"), ("ipad", "iPad", "72x72", "app")) for s in (1, 2)}}

def ancestors(doc, folder):
    """The folders of a catalogue above a folder, the nearest first."""
    while (folder := os.path.dirname(folder)) and len(folder) > len(doc.rstrip("/")): yield folder

def packed_layer(folder):
    """Whether an image set is the content of a layer or of a complication, which has the name of its place."""
    return os.path.dirname(folder).endswith((".imagestacklayer", ".solidimagestacklayer", ".complicationset"))

def remarks(docs, platform, symbols=False, launch=None, icon=None, devices=None, alternates=(), mdt=None, comp=None):
    """What actool says about the sets of a run: (errors, warnings, notices), lists of lines. Most lines are warnings about the entries of a set that it leaves out ("has an unassigned child") and about files that are missing.
    actool looks at the sets two times without a platform; between them a compile run looks at them for its platform, which has no slots for the entries of visionOS and CarPlay and does not see those of tvOS and watchOS.
    A line names the first of a set's entries. An empty slot counts like one with a file. The order of the sets differs between runs of actool; here it is that of the names. launch, icon, alternates, comp: the tvOS launch image set, the app icons (True: all icons) and the
    complication set that the run names; devices, mdt: its target devices and its deployment target. Read from 200 sets on five platforms (every idiom at every scale, plain and dark, two entries for one slot, files without an entry), symbol runs included. A compile run looks at the sets of a sprite
    atlas two times for its platform, and names each image that a template set gives an atlas."""
    plat, own = PLATFORM[platform], {"universal", *PLATS[PLATFORM[platform]].idioms}; passes = [], []; flat, unknown, wrong, notices, names = [], [], ([], []), [], {}; ios = plat in ("ios", "catalyst"); car = Car(PLATS[plat], "0", devices)
    def look(e, ext, again):
        """(the text of the entry, does it fit no slot at all, its text and whether it fits no slot of this platform: None when the platform does not see it). again: an entry before it has the slot."""
        idiom, sc, lum = e.get("idiom"), e.get("scale"), {a.get("appearance"): a.get("value") for a in e.get("appearances") or [] if isinstance(a, dict)}; dark = "dark" in lum.values(); gfx, width = (e.get(n) for n in ("graphics-feature-set", "screen-width"))
        odd = not idiom or "tinted" in lum.values() or idiom in ("ios-marketing", "watch-marketing") or idiom == "tv-marketing" and ext != ".imageset" or bool(gfx and gfx not in GFX_TEXT or width and width not in VARIANTS["screen-width"][1]); fields = lambda i: [i]
        if ext == ".imageset":
            odd |= idiom in ("watch", "vision") and (dark or sc in ("1x", "3x")) or (idiom, sc) in (("car", "1x"), ("ipad", "3x"), ("mac", "3x"), ("tv", "3x"), ("tv-marketing", "3x"))
            fields = lambda i: [i, e.get("subtype"), width if width in VARIANTS["screen-width"][1] else None, sc, *(e.get(n) for n in ("width-class", "height-class", "memory")), GFX_TEXT.get(gfx), *(e.get(n) for n in ("display-gamut", "language-direction")), lum.get("luminosity"), lum.get("contrast"), None, None]
        elif ext == ".colorset": odd |= idiom in ("watch", "vision") and dark; fields = lambda i: [i, None, None, lum.get("luminosity"), lum.get("contrast"), None, None]
        elif ext == ".dataset": odd |= idiom == "car"; fields = lambda i: [i, None, None, None, None]
        elif ext == ".symbolset": odd |= idiom in ("watch", "vision") and dark; fields = lambda i: [i, e.get("language-direction"), None, lum.get("luminosity")]
        else: odd = idiom == "tv" and (sc, e.get("minimum-system-version")) not in (("1x", "9.0"), ("2x", "11.0")); fields = lambda i: [i, e.get("subtype"), sc, *(e.get(n) for n in ("orientation", "extent", "minimum-system-version"))]
        tag = "2d" if not (again or e.get("unassigned")) else "1d" if idiom else "3d"; odd |= tag != "2d"
        text = lambda i: "".join(f"[{v or ''}]" for v in [*fields(i), tag, "(null)" if ext == ".colorset" else e.get("filename") or "(null)"]); seen = not (idiom == "tv" != plat or idiom == "watch" != plat and not ios); blank = idiom == "vision" != plat or idiom == "tv-marketing" and plat != "tv" or idiom == "watch-marketing" and plat != "watch" and not ios
        return text(idiom), odd, text("" if blank else idiom), (odd or blank or idiom == "car" and plat != "ios" and ext != ".symbolset") if seen else None
    sets = {}  # {(type, name): the app icon sets, brand assets and complication sets that have it, in the order of walk()}
    for p, prefix, _, stem, ext in each_set([(d, "", d) for d in catalogues(docs)]) if not symbols else ():
        if ext in (".appiconset", ".brandassets", ".complicationset"): sets.setdefault((ext, stem if ext in BARE else prefix + stem), []).append(p)
    compiled = {k: next((p for p in ps if k[0] != ".appiconset" or len(ps) == 1 or iconic(car, p)), ps[0]) for k, ps in sets.items()}  # the one of them that walk() takes
    asked = {"tv": (".brandassets", icon), "watch": (".complicationset", comp)}.get(plat) if car.targets else None  # the set of the run that holds other sets
    for doc in docs:
        for root, dirs, files in os.walk(doc):
            dirs.sort(); name, ext = split(root); label, key = LABELS.get(ext, (None, None)); at = f"{doc}:./{os.path.relpath(root, doc).replace(os.sep, '/')}/"
            group = next((q for q in ancestors(doc, root) if q.endswith((".brandassets", ".complicationset"))), None)  # the brand asset or the complication set that this set belongs to
            built = group is None or group == compiled.get(asked)  # does the run compile it?
            if ext in (".brandassets", ".complicationset") and "Contents.json" in files:
                try: rows = [a for a in contents(root).get("assets") or [] if isinstance(a, dict)]
                except CarError: continue
                passes[0].extend(f'{at[:-1]}: warning: The {"brand asset collection" if ext == ".brandassets" else "watch complication set"} "{name}" has an unassigned item "{os.path.splitext(n)[0]}".' for n in dirs if os.path.splitext(n)[1] and n not in {a.get("filename") for a in rows})
                if ext == ".brandassets":
                    import tvcar
                    wrong[0].extend([f'{at}{n}: error: The image stack “{n[:-len(".imagestack")]}” must have at least 2 layers.' for n in (str(a.get("filename")) for a in rows) if n.endswith(".imagestack") and n not in dirs])
                    passes[0].extend(tvcar.shelf_lines(root, name, rows, at))
            if ext == ".imagestack" and "Contents.json" in files:
                import tvcar
                every_, own_ = tvcar.faults(root, name, lambda e: e.get("idiom") == "universal" or PLATS[plat].idioms.get(e.get("idiom")) in car.targets)
                wrong[0].extend(f"{at[:-1]}: error: {what}" for what in every_); wrong[1].extend(f"{at[:-1]}: error: {what}" for what in own_ if plat == "tv" and built)
            if ext in (".appiconset", ".launchimage") and "Contents.json" in files and (full := full_name(doc, root)) != name:  # it is compiled all the same (ns-*, np-*)
                line = f'{at[:-1]}: error: The {label} "{full}" must be a top level object in the asset catalog.'; wrong[0].append(line); wrong[1].extend([line] * (name == launch and plat == "tv" if ext == ".launchimage" else bool(ICON_FORMS[plat]) and (name == icon or alternates is True or name in alternates)))
            if ext == ".solidimagestack" and "Contents.json" in files:
                import visioncar
                for what, own_pass in visioncar.faults(root, name): line = f"{at[:-1]}: error: {what}"; wrong[0].append(line); wrong[1].extend([line] * (own_pass and plat == "vision"))
            if ext == ".textureset" and "Contents.json" in files:
                import texturecar
                try: said = texturecar.remarks(car, root, at[:-1])
                except CarError: continue
                for lines, more in zip((*passes, unknown), said): lines += more
            if not label: continue
            try: es = [e for e in contents(root).get(key) or [] if isinstance(e, dict)] if "Contents.json" in files else []
            except CarError: continue
            if ext == ".dataset": es = [{"idiom": "universal", **e} for e in es]
            icons = ext == ".appiconset"; has = W.slot_winners(es, W.icon_slot) if icons else winners(es, ext); every, types = [], FILE_TYPES.get(ext, IMAGE_TYPES); suffix = lambda fn: os.path.splitext(str(fn))[1]
            empty = lambda e: not e.get("color" if key == "colors" else "filename"); there = lambda e: not empty(e) and (key == "colors" or e["filename"] in files and W.safe_isfile(root, e["filename"]))
            for i, e in enumerate(es):
                if icons: lost = i not in has or bool(e.get("unassigned")); t = icon_text(e, "1d" if lost and e.get("idiom") else "2d"); odd = lost or not W.icon_slotted(e); every.append((t, odd, t, odd))
                else: every.append(look(e, ext, i not in has))
            stray = [f"(null)[2d][{f}]" for f in sorted(files) if f not in {e.get("filename") for e in es} and key != "colors" and f != "Contents.json" and ext != ".launchimage" and (types is None or suffix(f) in types)]
            above = os.path.splitext(os.path.dirname(root))[1] if ext == ".imageset" else ""; atlas = above == ".spriteatlas"; packed = atlas or above == {"vision": ".solidimagestacklayer", "tv": ".imagestacklayer"}.get(plat); usable = lambda e: there(e) and (types is None or key == "colors" or suffix(e["filename"]).lower() in types) and not (icons and W.wrong_size(root, e))
            fits = lambda e, odd: not odd and any(W.icon_fits(e, k) for k in ICON_FORMS[plat]) if icons else e.get("idiom") in own and not (e["idiom"] != "universal" and odd)
            here = built and any(i in has and fits(e, odd) and usable(e) for i, (e, (_, odd, _, _)) in enumerate(zip(es, every)))  # a set without an entry and a file for the platform is passed over
            if ext in NAMED and here and not packed_layer(root): names.setdefault((ext, full_name(doc, root)), []).append(at[:-1])
            if icons and here: here = compiled.get((ext, name)) == root  # of the sets with one name, the platform pass looks at the one that is compiled (dp-ios, dx-*, tn-*)
            taken = [e for e, (_, odd, _, _) in zip(es, every) if icons and not odd and usable(e)]
            if icons and name == icon and plat == "ios" and here:
                have = {(e.get("idiom"), e.get("size"), e.get("scale")) for e in taken}; needs = [(d, n, f"{n}@2x app icon is required for {k} apps targeting iOS {v} and later") for d, k, n, v in (("iphone", "iPhone", "60x60", "7.0"), ("ipad", "iPad", "76x76", "7.0"), ("ipad", "iPad", "83.5x83.5", "9.0")) if d in (devices or ("iphone", "ipad"))]
                if not any(map(W.store_icon, taken)):  # a set with an image for each size and none for the App Store
                    passes[1].extend(f"{at[:-1]}: warning: A {what}" for what in [t for d, n, t in needs if (d, n, "2x") not in have] + ["1024x1024 app store icon is required for iOS apps"] * (("ios-marketing", "1024x1024", "1x") not in have))
                    notices += [f"{at}{icon_text(e)[:icon_text(e).rindex('[2d]')]}: notice: {OLD_ICONS[k]}" for e in taken if (k := (e.get("idiom"), e.get("size"), e.get("scale"))) in OLD_ICONS]
            if icons and name == icon and plat == "watch" and here and not any(W.store_icon(e) or e.get("idiom") == "watch-marketing" for e in taken): passes[1].append(f"{at[:-1]}: warning: A 1024x1024 App Store icon is required for watchOS apps")
            for e, (t, odd, _, _) in zip(es, every) if icons else ():  # every platform looks at the sizes of all entries, the platform pass at those of the app icon (wz-*, nw-*)
                if got := None if odd else W.wrong_size(root, e): line = f"{at}{t[:t.rindex('[2d]')]}: warning: {name}.appiconset/{e['filename']} is {got[0][0]}x{got[0][1]} but should be {got[1][0]}x{got[1][1]}."; passes[0].append(line); passes[1].extend([line] * (here and (name == icon or alternates is True or name in alternates)))
            if icons and name == icon and here and (plat == "mac" or plat == "catalyst" and any(W.icon_fits(e, "mac") for e in taken)):  # the entry for watchOS has no slot in an icon for the Mac (u-mixicon-mac, u-mixicon-catalyst, mc-emp-mac)
                every = [(t, odd, icon_text({**e, "platform": None}, "1d" if "[1d]" in t else "2d"), True) if e.get("platform") == "watchos" else v for e, v in zip(es, every) for t, odd, *_ in (v,)]
            if ext == ".imageset" and os.path.dirname(root).endswith(".complicationset"):
                named = [(e, v) for e, v in zip(es, every) if not empty(e)]
                for lines, more in zip(passes, complication_lines(root, [e for e, _ in named], [v for _, v in named], at, built, float((mdt or "10.0").partition(".")[0]) < 7)): lines += more
            if ext == ".launchimage" and plat == "tv":
                if name == launch and float((mdt or "13.0").partition(".")[0]) >= 13: passes[1].append(f"{at[:-1]}: warning: Launch images are deprecated in tvOS 13.0. Use a launch storyboard or XIB instead.")
                for e, (t, odd, _, _) in zip(es, every):  # an image of the wrong size (t-lau4)
                    size, want = None if odd or e.get("idiom") != "tv" or not there(e) else png_size(os.path.join(root, e["filename"])), (1920 * int(e["scale"][0]), 1080 * int(e["scale"][0])) if e.get("idiom") == "tv" and not odd else None
                    if size and size != want: line = f"{at}{t[:t.rindex('[2d]')]}: warning: {name}.launchimage/{e['filename']} is {size[0]}x{size[1]} but should be {want[0]}x{want[1]}."; passes[0].append(line); passes[1].extend([line] * (name == launch))
            for e, (t, odd, _, _) in zip(es, every) if ext == ".colorset" else ():
                if not odd and e["idiom"] in own and "reference" in (e.get("color") or {}) and (PLATS[plat].dark or not e.get("appearances")):
                    import syscolours
                    syscolours.find(PLATS[plat].name, e["color"].get("platform"), e["color"]["reference"], 0, lambda what: passes[1].append(f"{at}{t[:t.rindex('[2d]')]}: warning: {name + ' ' if what.startswith('references') else ''}{what}"))
            unknown += [f':.: warning: Unknown {n} value "{e[n]}"' for e in es for n, known in (("graphics-feature-set", GFX_TEXT), ("screen-width", VARIANTS["screen-width"][1])) if ext in (".imageset", ".dataset") and n in e and e[n] not in known and not empty(e)]
            if icons: unknown += [f':.: warning: Unknown role value "{e["role"]}"' for e in es if e.get("role") not in {None, "longLook", *(r for r, _ in W.LEGACY_SLOTS)}]
            rows = [(t, odd, e) for e, (t, odd, _, _) in zip(es, every)]; seen = [(t, odd, e) for e, (_, _, t, odd) in zip(es, every) if odd is not None]
            for lines, entries in ((wrong[0], rows), (wrong[1], seen))[:1 + built]:
                if ext == ".imageset" and len({bool(e.get("scale")) for _, odd, e in entries if not odd and usable(e)}) == 2:
                    lines.append(f'{at[:-1]}: error: Image set has a child with bitmap content and the "Any" scale. The image set also has children with specific scales and content. Please remove the content with specific scales or change the content of the "Any" scale to vector content.')
            for lines, entries, times in ((passes[0], rows, 1), (passes[1], seen, here + (packed and built))):  # in an atlas and in a layer of an image stack the platform pass looks at every set, and once more at those with an image
                said = [(t, odd, f'The file "{e["filename"]}" for the image set "{name}" does not exist.') for t, odd, e in entries if not there(e) and not empty(e)] + [(t, odd, f'The {label} "{name}" references a file "{e["filename"]}", but that file does not have a valid extension.') for t, odd, e in entries if types and key != "colors" and not empty(e) and suffix(e["filename"]) not in types]
                bad = [t for t, odd, e in entries if odd and ("[2d]" not in t or there(e) or empty(e))] + stray  # an entry whose slot is taken is named although its file is missing
                for _ in range(times):
                    lines += [f"{at}{t[:t.rindex('[2d]')] if '[2d]' in t and not odd else t}: warning: {what}" for t, odd, what in said]
                    if bad: lines.append(f"{at}{min(bad)}: warning: The {label} \"{name}\" has {'an unassigned child' if len(bad) == 1 else f'{len(bad)} unassigned children'}.")
            if atlas and (contents(root).get("properties") or {}).get("template-rendering-intent") == "template": flat += [f"{at}{t[:t.rindex('[2d]')]}: warning: Template rendering is not supported in texture atlases." for t, odd, e in seen if odd is False and usable(e)]
    for p in sets.get(asked, ())[1:]:  # the first one is compiled and gets no line (tb-*, tc-*)
        kind = "brand asset collection" if plat == "tv" else "watch complication set"; doc = next(d for d in docs if p.startswith(os.path.join(d, ""))); flat.append(f'{doc}:./{os.path.relpath(p, doc)}: warning: The {kind} name "{asked[1]}" is used by multiple {kind}s.')
    flat += [f'{at}: warning: The {NAMED[ext]} name "{n}" is used by multiple {NAMED[ext]}s.' for (ext, n), all_ in names.items() if len(all_) > 1 for at in all_ * (1 if ext != ".appiconset" else 2 if n == icon else alternates is True or n in alternates)]  # icon sets: two times for the app icon, once for another icon of the run (di-*, da-ios, do-ios)
    return wrong[0] + ([] if symbols else wrong[1]) + wrong[0], passes[0] + unknown + ([] if symbols else flat + passes[1]) + passes[0], [] if symbols else notices

def symbol_sets(docs, platform, devices=None, icon=None, comp=None):
    """[(kind, name, catalogue, relative path, thinnable)] of the sets that get a symbol in the files of --generate-swift-asset-symbols and its companions; kind: "image", "color" or "symbol" (a symbol set). A set
    counts when this platform keeps one of its entries and the file of that entry is there (zw-oddsym-ios). It is thinnable when it has no universal entry and one of the target devices that the run names has none of its own (nd-*). A run can also name devices of other platforms: each of them counts for that (md-*). Only iOS and Mac Catalyst also list the sets that have entries for each other's devices alone. Icons, launch images and
    data sets have no symbols, and a set whose slots are all empty has none (mb-slotsym-ios); the images of a sprite atlas and of the layers of an image stack have. icon, comp: the brand asset of tvOS and the complication set of watchOS that the run names. Their
    images have symbols, also those that the list in the set leaves out (st-odd, sw-odd); those of other brand assets and complication sets have none (st-all, sw-none). actool takes the App Store stack from a temporary catalogue with a random name: its
    images have no prefix and count as thinnable, and without a stack for the Home Screen they have no symbols (st-nest, st-large). Here the index has the place of the stack in the project."""
    if platform not in PLATFORM: raise CarError(docs[0], f"unsupported platform '{platform}'")
    car, out, met = Car(PLATS[PLATFORM[platform]], "0", devices), [], set(); asked = car.targets - {4, 6} | car.abroad if devices else set(); kin = {"iphone", "ipad", "mac"} if car.plat.name == "ios" else set()
    TYPES = {"image": IMAGE_TYPES, "symbol": (".svg",)}
    def one(doc, p, name, kind, key, holds, allowed, store=False):
        es = contents(p).get(key, []); got, also = set(), set()
        for e in es:
            if not isinstance(e, dict): refuse(p, f"entry {e!r}")
        has = winners(es, split(p)[1])
        for i, e in enumerate(es):
            if i not in has or not (on_disk(p, e, TYPES[kind]) if holds == "filename" else e.get(holds)): continue
            k = attributes(car, p, e, allowed, kind + " set")
            if k is not None: got.add({6: 3}.get(k[IDIOM], k[IDIOM]) if e.get("idiom", "universal") != "universal" else None)  # an image for the App Store counts as one for the TV (pf-mkt-s)
            elif e.get("idiom") in car.abroad: (got if e["idiom"] in kin and (kind, e["idiom"]) != ("symbol", "mac") else also).add(e["idiom"])  # a symbol set has no slot for the Mac (u-families-ios)
            elif kind == "symbol" and e.get("idiom") == "mac": also.add(7)  # it has no slot in the car of Mac Catalyst and counts here (nd-mboth)
        if got and not car.again(split(p)[1], name): out.append((kind, name, doc, "./" + os.path.relpath(p, doc).replace(os.sep, "/"), store or None not in got and not asked <= got | also))
    def go(roots, store=False, skip=(), names={}):
        for p, prefix, doc, stem, ext in each_set(roots, skip):
            if ext in (".brandassets", ".complicationset"):
                if (name := (ext, stem if ext in BARE else prefix + stem)) in met: continue  # the run compiles the first of one name (tb-*, tc-*)
                met.add(name)
            if ext == ".imageset": one(doc, p, prefix + names.get(os.path.basename(p), stem), "image", "images", "filename", frozenset(VARIANTS), store)
            elif ext == ".symbolset": one(doc, p, prefix + stem, "symbol", "symbols", "filename", frozenset(VARIANTS))
            elif ext == ".colorset": one(doc, p, prefix + stem, "color", "colors", "color", frozenset({"display-gamut"}))
            elif ext == ".spriteatlas": go([(p, below(p, prefix), doc)], skip=[f for f in os.listdir(p) if not f.endswith(".imageset")])  # it passes over a folder in an atlas (sy-atl)
            elif ext in {"vision": (".solidimagestack", ".solidimagestacklayer"), "tv": (".imagestack", ".imagestacklayer")}.get(car.plat.name, ()): go([(p, prefix + stem + "/", doc)], store)
            elif ext == ".brandassets" and stem == icon and car.plat.name == "tv":
                stacks = {a.get("size"): str(a.get("filename")) for a in contents(p).get("assets") or [] if isinstance(a, dict) and a.get("role") == "primary-app-icon"}; big = stacks.get("1280x768"); go([(p, prefix, doc)], skip=(big,))
                if big and "400x240" in stacks: go([(os.path.join(p, big), os.path.splitext(big)[0] + "/", doc)], True)
            elif ext == ".complicationset" and prefix + stem == comp and car.plat.name == "watch": go([(p, prefix + stem + "/", doc)], names=role_names(p))
            elif ext and ext not in SYMBOLLESS: refuse(p, f"asset type '{ext}' in a symbol run")
    go([(d, "", d) for d in map(os.path.abspath, catalogues(docs))]); return out

def compile_catalogues(docs, mdt, platform, devices=None, launch=None, app_icon=None, comp=None, alternates=(), standalone="default",
                       sticker_id_prefix=None, sticker_strings_file=None, sticker_icon_role=None):
    """(Assets.car bytes or None when nothing is compiled, partial Info.plist dict, Car: its notes, doubts() and loose files). docs may hold Icon Composer bundles. alternates: names of further app icons, True for
    all of them; standalone: which icon files go next to the car (--standalone-icon-behavior none, default or all)."""
    if platform not in PLATFORM: raise CarError(docs[0] if docs else ".", f"unsupported platform '{platform}'")
    old = W.FORM[0], W.CHUNK_WAYS, W.SMALL_CHUNK, W.COLOUR_CHECK[0], W.MAC_ICON_GA8[0], W.PNG_READER[0]; car = Car(PLATS[PLATFORM[platform]], mdt, devices); name = car.plat.name; icons, partial = {}, {}; car.loose = {}; car.sticker_loose = {}; car.sticker_id_prefix = sticker_id_prefix; car.sticker_strings_file = sticker_strings_file; car.sticker_icon_role = sticker_icon_role; car.every_file = standalone == "all"
    if name == "ios" and not car.plat.thin and "mac" in car.abroad: raise CarError(docs[0], "unsupported target device 'mac' in a car for iOS (not compared with actool, mo-u65lcr)")
    try:
        W.FORM[0], W.CHUNK_WAYS, W.SMALL_CHUNK, W.COLOUR_CHECK[0], W.MAC_ICON_GA8[0], W.PNG_READER[0] = "608", 2 if W.XCODE == 26 and name == "watch" else 3, True, name in ("ios", "mac"), name == "mac", png_pixels
        for d in docs:
            if not os.path.isdir(d): raise CarError(d, "asset catalogue not found")
            stem, ext = os.path.splitext(os.path.basename(d.rstrip("/")))
            if ext == ".icon": icons.setdefault(ext, {}).setdefault(stem, (d, stem))
        walk(car, [(d, "", d) for d in catalogues(docs)], icons, launch)
        sets = {}
        for ext, on in ICON_KINDS.items():
            if name in on:
                for n, p in icons.get(ext, {}).items():
                    sets.setdefault(n, p)
        bundles = icons.get(".icon", {})
        if name == "tv":  # actool also draws the bundles for tvOS with a Mac renderer (icb-tv); it leaves them alone for visionOS (icb-vision)
            car.skipped = sorted(p for p, _ in bundles.values())
        elif name == "watch":
            # Prefer a paired .appiconset of the same name when present (matching watch+set),
            # otherwise compile the standalone .icon bundle on Linux.
            car.skipped = sorted(p for n, (p, _) in bundles.items() if n in icons.get(".appiconset", {}))
            for n, (p, full) in bundles.items():
                if n not in sets:
                    sets[n] = (p, full)
        spare = {n for n, size in car.stacks.items() if size == (400, 240)} if name == "tv" else set(sets) - {app_icon}  # the alternate icons of tvOS are image stacks of this size, which are in the car anyway (al-*-tv, n2-inc-tv)
        for n in [app_icon] * bool(app_icon) + (list(alternates) if alternates is not True else []):
            if n not in sets and n not in spare: raise CarError(docs[0], f"app icon '{n}' not found in the catalogue")
        others = [n for n in sorted(spare) if alternates is True or n in alternates]
        if name == "vision":  # every stack is compiled, named as an icon or not (y-odd-vision)
            for n in sorted(set(sets) - {app_icon, *others}): solid_stack(car, *sets[n])
        for n in [app_icon] * bool(app_icon) + (others[:] if name != "tv" else []):
            p, full = sets[n]
            if name == "ios" and n in car.nested and not p.endswith(".icon"):
                car.nested_icons.append((car.nested[n][0], car.nested[n][1], n))
            if name == "tv": partial.update(brandasset(car, p, full))
            elif name == "vision":
                size = solid_stack(car, p, n)
                if n == app_icon: partial["CFBundleIcons"] = {"CFBundlePrimaryIcon": n}
                if n == app_icon and size != (1024, 1024): car.notes.append(f"{os.path.dirname(p)}:./{os.path.basename(p)}: warning: The visionOS App Icon \"{n}\" can not be used because it does not have the required size {{512, 512}}. This will be an error in a future Xcode.")  # u-stack-vision, b-stk-100, vs-rect
            elif not p.endswith(".icon") and not iconic(car, p):  # no image of the right size for the platform: no icon and no keys
                # An error of the run when it is the app icon of iOS or watchOS, unless the set is empty (mk-other-*, wz-one-ios, wz-watch-watch; mk-bare-*, mk-gone-ios). The plist does not name an alternate icon (ma-all-ios, ma-alt-ios).
                if n != app_icon: others.remove(n)
                elif name != "mac" and not car.plat.thin and any(e.get("filename") for e in W.icon_entries(p)): car.unfit = os.path.dirname(p)
                continue
            else:
                cat = appicon(car, p, full)
                if cat is None: continue
                cat.loose = {os.path.basename(f): d for f, d in cat.loose.items()}  # the files have the bare name (ns-mac)
                if standalone == "none" or name == "watch" and p.endswith(".icon"): cat.loose, cat.icon_files, cat.appearances = {}, False, ()
                if n == app_icon and not p.endswith(".icon"): car.icon_set = p
                if n == app_icon: car.loose = {} if car.plat.thin and not p.endswith(".icon") else cat.loose; partial.update({"CFBundleIconFile": n, "CFBundleIconName": n} if name == "mac" or car.plat.thin else {"CFBundleIconName": n} if name == "watch" and p.endswith(".icon") else W.icon_plist(cat, n))
        if name != "mac" and not car.plat.thin:
            for k in ("CFBundleIcons", "CFBundleIcons~ipad"):
                if others and (k in partial if name in ("vision", "tv") else "CFBundleIconName" in partial.get(k, {}).get("CFBundlePrimaryIcon", {})): partial[k]["CFBundleAlternateIcons"] = {n: {"CFBundleIconName": n} for n in others}
        sets = icons.get(".complicationset", {})
        if comp and comp not in sets: raise CarError(docs[0], f"complication '{comp}' not found in the catalogue")
        if comp and name == "watch": complicationset(car, *sets[comp]); partial["CLKComplicationDefaultImagesAssetName"] = comp
        if car.launch: partial["UILaunchImages"] = car.launch
        if car.sticker_loose: car.loose = {**car.loose, **car.sticker_loose}
        if getattr(car, "sticker_packs", None): partial["NSStickerPacks"] = car.sticker_packs
        if getattr(car, "sticker_partial", None):
            sp = car.sticker_partial
            if app_icon and "CFBundleIcons" in partial and "CFBundleIcons" in sp:
                sp = {k: v for k, v in sp.items() if k != "CFBundleIcons"}
            partial.update(sp)
        return (car.write() if car.rend or car.bitmaps else None), partial, car
    finally: W.FORM[0], W.CHUNK_WAYS, W.SMALL_CHUNK, W.COLOUR_CHECK[0], W.MAC_ICON_GA8[0], W.PNG_READER[0] = old

def main(argv):
    import argparse, plistlib
    a = argparse.ArgumentParser(description=__doc__.split("\n")[0]); a.add_argument("docs", nargs="+"); a.add_argument("--compile", required=True); a.add_argument("--platform", required=True); a.add_argument("--minimum-deployment-target", default="17.0")
    a.add_argument("--target-device", action="append"); a.add_argument("--launch-image"); a.add_argument("--app-icon"); a.add_argument("--complication"); a.add_argument("--include-all-app-icons", action="store_true"); a.add_argument("--alternate-app-icon", action="append", default=[]); a.add_argument("--output-partial-info-plist"); a.add_argument("--xcode"); o = a.parse_args(argv)
    if o.xcode: W.set_xcode(o.xcode)
    try: data, partial, car = compile_catalogues(o.docs, o.minimum_deployment_target, o.platform, o.target_device, o.launch_image, o.app_icon, o.complication, o.include_all_app_icons or o.alternate_app_icon)
    except CarError as e: print(e, file=sys.stderr); return 1
    os.makedirs(o.compile, exist_ok=True)
    for fn, d in {**({"Assets.car": data} if data else {}), **car.loose}.items():
        with open(os.path.join(o.compile, fn), "wb") as f: f.write(d)
    for line in car.notes + [f"{p}: note: {t}" for p, t in car.doubts()]: print(line, file=sys.stderr)
    if o.output_partial_info_plist:
        with open(o.output_partial_info_plist, "wb") as f: plistlib.dump(partial, f)
    return 0

if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
