#!/usr/bin/env python3
"""4.INIX-503: Icon Composer `.icon` bundles in the iOS Assets.car writer (watchcar.py). Python 3 standard library only.
Read docs/research/inix-503-icon-composer.md first. What is written, per probe run of actool 24127 (Xcode 26.0) and 25098 (Xcode 27.0), examples/asset-oracle*/ios-whole-iconcomposer and the
52 + 44 probe bundles of scripts/assets/make_icons_503.py:
  * colours (layout 1009) and linear gradients (1021) for the fill, numbered AppIcon_Assets/Color-N and Gradient-N in creation order (Xcode 27 names the system dark gradient `system-dark`);
  * per layer image one layout 12 rendition `image.png` (AppIcon_Assets/<image stem>, GA8 for grey images), per group and appearance (dark 1, light 4, tinted 10) an IconGroup (1020),
    per appearance an IconImageStack `AppIcon.iconstack` (1019); the multi-size rendition (1010) and per idiom (phone, pad) and appearance the flattened 1024 px icon image (layout 12).
What is NOT Apple's: the pixels of the flattened icon images. actool renders them with IconServices (specular rim, glass, shadow, translucency, tint); render() here only composites the fill and the
layers, so those three renditions have the right key, layout, pixel format and encoder but other pixels (and sizes). The random file names (UUID, process id, counter) are made up from a hash of the bundle."""
import hashlib, json, lzma, os, re, struct, sys, zlib
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I does not put the script directory on the path
import watchcar as W
try: import rbcpu
except ImportError: rbcpu = None  # numpy missing: the measured tables are used

CarError = W.CarError
APP = {"dark": 1, "light": 4, "tinted": 10}  # actool's appearance ids of the icon appearances (APPEARANCEKEYS: UIAppearanceDark 1, UIAppearanceLight 4, ISAppearanceTintable 10)
SPACE = {"srgb": (1, 4), "gray": (2, 2), "display-p3": (3, 4), "extended-srgb": (4, 4), "extended-gray": (6, 2)}  # prefix -> (CoreUI colour space id, components); all measured
BLEND = {"normal": 0, "multiply": 1, "overlay": 3, "soft-light": 8, "hard-light": 9, "plus-darker": 26, "plus-lighter": 27, "screen": 0, "darken": 0, "lighten": 0}  # CGBlendMode ids as actool 24127 wrote them (screen, darken and lighten came out as 0)
BLEND_27 = {"screen": 2, "darken": 4, "lighten": 5}  # actool 25098 writes ids for these three as well
KNOWN = {"top": {"fill", "groups", "supported-platforms", "fill-specializations"}, "group": {"layers", "shadow", "translucency", "lighting", "specular", "blur-material", "hidden", "opacity", "blend-mode", "position", "name"},
         "layer": {"glass", "image-name", "name", "opacity", "hidden", "blend-mode", "position", "fill"}}
for _k in ("group", "layer"): KNOWN[_k] |= {k + "-specializations" for k in KNOWN[_k] if k not in ("layers", "name")}  # 4.INIX-509: every property can carry a list of {appearance?, idiom?, value}
SYSTEM = {"system-light": ((1.0, 1.0), (0.925, 1.0)), "automatic": ((1.0, 1.0), (0.925, 1.0)), "system-dark": ((0.192, 1.0), (0.078, 1.0))}  # gray gamma 22 stops, top to bottom
SYSTEM_NAME = {"system-light": "system-light", "automatic": "system-light", "system-dark": "system-dark"}  # Xcode 27 names these gradients by role, once per car

MAC_APP = {"dark": 1, "light": 8, "tinted": 10}  # macOS: NSAppearanceNameDarkAqua 1, NSAppearanceNameAqua 8, ISAppearanceTintable 10
MAC_SIZES = ((16, 2, 1), (32, 2, 2), (64, 2, 3), (128, 2, 4), (256, 2, 5), (512, 2, 6), (1024, 1, 7))  # the flattened pictures of a macOS car: points, scale, dimension2 (mo-u65lcr)
MAC_SHAPE = {32: (2, .228, 1.0, .25, .66), 64: (6, .228, 1.75, .75, .36), 128: (12, .228, 3.5, 2, .25), 256: (24, .228, 5, 3, .245), 512: (50, .2251, 8, 4, .25), 1024: (100, .2251, 16, 8, .25)}  # pixels -> margin of the rounded square, corner radius over its width, blur, offset and opacity of its shadow
IDIOMS = [("iOS", "square")]  # the idioms of `...-specializations` that the platform being compiled reads

def f32(v): return struct.unpack("<f", struct.pack("<f", v))[0]

def parse_colour(s, where):
    p, _, v = s.partition(":")
    if p not in SPACE: raise CarError(where, f"unsupported colour space '{p}' in '{s}': srgb, gray, display-p3 and extended-gray were measured")
    sp, n = SPACE[p]
    try: c = tuple(float(x) for x in v.split(","))
    except ValueError: raise CarError(where, f"cannot read the colour '{s}'")
    if len(c) != n: raise CarError(where, f"the colour '{s}' needs {n} components")
    return sp, tuple(round(x, 3) for x in c)  # actool keeps three decimals

def load_icon(folder):
    try: j = json.loads(W.read_file(folder, "icon.json", root=folder))
    except (OSError, ValueError) as e: raise CarError(folder, f"cannot read icon.json: {e}")
    def chk(d, kind, w):
        if bad := set(d) - KNOWN[kind]: raise CarError(w, f"unsupported {kind} key {sorted(bad)} in icon.json: only the keys that the oracle probes covered are compiled (docs/research/inix-503-icon-composer.md)")
    chk(j, "top", folder)
    for g in j.get("groups", []):
        chk(g, "group", folder)
        for l in g.get("layers", []): chk(l, "layer", folder)
    return j

def resolve(obj, key, ap, where):
    """The value of a property for an appearance (light, dark, tinted), 4.INIX-509. Icon Composer writes either `key` or `key-specializations`, and actool takes the plain key when both are there (probes fill-spec-*,
    layer-fill-spec: a list next to the plain key changes nothing). The list holds {appearance?, idiom?, value}: an element without appearance is the default for all; an element for `light`, `dark` or `tinted`
    applies to that appearance (probe sp-layer-opacity-all: 0.9 default, 0.2 light, 0.3 dark, 0.4 tinted, all three in the car); a later element wins. The idioms `iOS` and `square` apply on iOS, other idioms
    (circles, watchOS) do not (probes sp-fill-square: the red `square` element is the light and tinted fill; sp-fill-ios). The fill is the exception: the tinted stack takes the light fill and a `tinted` element
    of the fill is ignored (sp-fill-tinted: the car holds the light blue for the tinted stack). Returns (found, value)."""
    if key in obj: return True, obj[key]
    found, val = False, None
    for e in obj.get(key + "-specializations", []):
        if e.get("idiom") not in (None, *IDIOMS[0]): continue
        a = e.get("appearance")
        if a not in (None, "light", "dark", "tinted"): raise CarError(where, f"unknown appearance '{a}' in {key}-specializations")
        if (a is None and not (key == "fill" and ap == "dark")) or a == ("light" if key == "fill" and ap == "tinted" else ap): found, val = True, e["value"]  # the default element is the fill of light and tinted, not of dark
    return found, val

def dark_fill(j, where):
    """The fill of the dark picture when the file gives one: only a `dark` element of `fill-specializations` (a plain `fill` does not reach the dark picture, which is the system dark gradient), else None."""
    if "fill" in j: return None
    for e in reversed(j.get("fill-specializations", [])):
        if e.get("appearance") == "dark" and e.get("idiom") in (None, *IDIOMS[0]): return e["value"]
    return None

def fill_spec(f, where):
    """('none',) | ('solid', colour) | ('gradient', [colours], (sx, sy, ex, ey))."""
    if f is None: return ("none",)
    if isinstance(f, str):
        if f in SYSTEM: return ("gradient", [(2, c) for c in SYSTEM[f]], (0.5, 0.0, 0.5, 1.0), SYSTEM_NAME[f])
        raise CarError(where, f"unsupported fill '{f}'")
    if set(f) == {"solid"}: return ("solid", parse_colour(f["solid"], where))
    if set(f) == {"automatic-gradient"}: return ("gradient", [parse_colour(f["automatic-gradient"], where)], (0.5, 0.0, 0.5, 1.0))
    if set(f) <= {"linear-gradient", "orientation"} and "linear-gradient" in f:
        cs = [parse_colour(c, where) for c in f["linear-gradient"]]; o = f.get("orientation")
        if len(cs) != 2: raise CarError(where, "Linear gradients require exactly 2 colors (actool: Icon export exited with status 255)")
        if o is not None: (a, b) = (o["start"], o["stop"]); return ("gradient", cs, (a["x"], a["y"], b["x"], b["y"]))
        return ("gradient", cs, (0.5, 0.0, 0.5, 1.0))
    raise CarError(where, f"unsupported fill {f}")

class Assets:
    """Colour and gradient numbering of one car: colours are shared by value, gradients are not."""
    def __init__(self): self.colours, self.gradients = [], {}  # (space, comps) | name -> (colour names, geometry)
    def colour(self, c):
        if c not in self.colours: self.colours.append(c)
        return "AppIcon_Assets/Color-%d" % (self.colours.index(c) + 1)
    def gradient(self, g, sysname=None):
        stops, geo = g; names = [self.colour(s) for s in stops]
        n = "AppIcon_Assets/" + sysname if W.XCODE == 27 and sysname else "AppIcon_Assets/Gradient-%d" % (sum(1 for k in self.gradients if "/Gradient-" in k) + 1)  # Xcode 27 names the system gradients by role and writes each once
        self.gradients[n] = (names, geo); return n
    def fill(self, spec):
        """Name and part of the fill layer of a stack."""
        if spec[0] == "none": return "AppIcon_Assets/Color-1", 217
        if spec[0] == "solid": return self.colour(spec[1]), 217
        return self.gradient(spec[1:3], spec[3] if len(spec) > 3 else None), 247

def colour_csi(name, sp, comps):
    return W.csi(1009, name, 0, 0, 0, 0, b"", W.tlv(1004, struct.pack("<II", 0, 0)) + W.tlv(1006, struct.pack("<I", 1)), b"RLOC" + struct.pack("<III", 1, sp, len(comps)) + b"".join(struct.pack("<d", f32(c)) for c in comps))

def gradient_csi(name, names, geo):
    d = b"ARGG" + struct.pack("<III4f", len(names), 1 if len(names) == 2 else 0, 0, *geo) + b"".join(struct.pack("<fI", float(i), len(n) + 1) + n.encode() + b"\0" for i, n in enumerate(names))
    return W.csi(1021, name, 0, 0, 0, 0, b"", W.tlv(1004, struct.pack("<II", 0, 0)) + W.tlv(1006, struct.pack("<I", 1)), d)

def svg_csi(raw):
    """Layout 9 vector rendition `image.svg`: the document in one LZVN block of an LZFSE stream behind `DWAR`, 1 and the stream length (the flag word is 4, the pixel format ' GVS')."""
    z = W.lzvn_encode(raw); m = b"bvxn" + struct.pack("<II", len(raw), len(z)) + z + b"bvx$"; small = len(m) < len(raw); m = m if small else raw  # a document that does not get smaller is kept as it is (mo-u65lcr)
    c = bytearray(W.csi(9, "image.svg", 4, 0, 0, 0, b" GVS", W.tlv(1004, struct.pack("<If", 0, 1.0)) + W.tlv(1006, struct.pack("<I", 1)), b"DWAR" + struct.pack("<II", int(small), len(m)) + m)); c[28:32] = bytes(4)
    c[24:28] = b" GVS"; return bytes(c)

def entry(x, y, w, h, blend, op, ident, part):
    return struct.pack("<IiiIIIfI", 0, x, y, w, h, blend, op, 16) + struct.pack("<8H", 1, 85, 2, part, 17, ident, 0, 0)

def icon_data(n, items, tail=b""):
    return struct.pack("<II", n, 0) + b"".join(items) + tail

def group_csi(entries, strs):
    n = len(entries)
    t = (W.tlv(1012, icon_data(n, entries)) + W.tlv(1020, icon_data(n, [struct.pack("<IIi", g, 0, len(s) + 1 if s else 1) + (s.encode() + b"\0" if s else b"\0") for g, s in strs]))
         + W.tlv(1021, icon_data(n, [bytes(20)] * n)) + W.stack_tail(n) + W.tlv(1004, struct.pack("<If", 0, 1.0)) + W.tlv(1006, struct.pack("<I", 1)))
    c = bytearray(W.csi(1020, "IconGroup", 0, 0, 0, 100, b"ATAD", t, b"DWAR" + bytes(8))); c[28:32] = bytes(4)  # a DATA rendition has no colour space
    return bytes(c)

def stack_csi(entries, lights, props):
    """entries: fill and group entries; lights: (lighting, blur) per entry; props: (specular, translucency, shadow kind, shadow opacity) per group entry, None for the fill."""
    n = len(entries)
    s1020 = [struct.pack("<IfI", lt, bl, 1) + b"\0" for lt, bl in lights]
    s1021 = [bytes(20) if p is None else struct.pack("<IfIfI", p[0], p[1], p[2], p[3], 0) for p in props]
    t = (W.tlv(1012, icon_data(n, entries)) + W.tlv(1020, icon_data(n, s1020)) + W.tlv(1021, icon_data(n, s1021)) + W.stack_tail(n) + W.tlv(1004, struct.pack("<If", 0, 1.0))
         + W.tlv(1005, struct.pack("<II", 20, 0) + b"public.layeredimage\0") + W.tlv(1006, struct.pack("<I", 1)))
    c = bytearray(W.csi(1019, "AppIcon.iconstack", 0, 1024, 1024, 100, b"ATAD", t, b"DWAR" + bytes(8))); c[28:32] = bytes(4)
    return bytes(c)

# ---- the flattened icon image (not Apple's render, see the module docstring) ----
def lerp(a, b, t): return a + (b - a) * t

def rgb8(c):
    """(r, g, b) in 0..255 of a parsed colour (space, components); grey colours have two components, display-p3 colours are converted (mo-u65lcr). shortcut: extended values are taken as sRGB numbers."""
    v = c[1][:3] if len(c[1]) == 4 else (c[1][0],) * 3
    if c[0] == 3: import pdfdraw as D; q = [D.srgb_linear(x) for x in v]; v = [D.srgb_encoded(sum(a * b for a, b in zip(r, q))) for r in ((1.2249401, -.2249404, 0), (-.0420569, 1.0420571, 0), (-.0196376, -.0786361, 1.0982735))]
    return tuple(min(255, max(0, round(x * 255))) for x in v)

def fill_rgb(spec, dark):
    """Background colour function y -> (r, g, b) in 0..255 of the fill (the dark flattened image uses the system dark gradient whatever the fill is)."""
    if dark: spec = fill_spec("system-dark", "")
    if spec[0] == "none": return lambda y: (255, 255, 255)
    if spec[0] == "solid": c = rgb8(spec[1]); return lambda y: c
    cs = [rgb8(c) for c in spec[1]]
    if len(cs) == 1: return lambda y: cs[0]
    return lambda y: tuple(round(lerp(a, b, y / 1023)) for a, b in zip(*cs))

_TABLES = {}
LEVELS = (0, 32, 64, 96, 128, 160, 192, 224, 255)

def tables(v):
    """The measured base images of mode v (icon_tables_509.bin, make_icon_tables_509.py): (band pixel indices, light table rows, dark picture, tinted picture)."""
    if v not in _TABLES:
        d = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon_tables_509.bin"), "rb").read(); assert d[:4] == b"ICT5"; p = 4
        while p < len(d):
            ver, n = struct.unpack("<II", d[p:p + 8]); p += 8; secs = []
            for _ in range(n): ln, zl = struct.unpack("<II", d[p:p + 8]); secs.append(zlib.decompress(d[p + 8:p + 8 + zl])); p += 8 + zl
            band = [i for i in range(1024 * 1024) if secs[0][i >> 3] >> (i & 7) & 1]
            _TABLES[ver] = (band, secs[1], secs[2], secs[3])
    return _TABLES[v]

_LEVELS = {}

def levels(v):
    """The 256-level table of mode v (icon_levels_527.bin, make_icon_tables_527.py): (pixel count, bytes) or None when the mode has none; per band pixel 256 level differences."""
    if v not in _LEVELS:
        _LEVELS[v] = None; p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon_levels_527.bin")
        if os.path.exists(p):
            d = open(p, "rb").read(); q = 4
            while q < len(d):
                ver, n, ln = struct.unpack("<III", d[q:q + 12]); q += 12
                if ver == v: _LEVELS[v] = (n, lzma.decompress(d[q:q + ln]))
                q += ln
    return _LEVELS[v]

def render(j, folder, appearance, wide=False, inset=False):
    """RGBA 1024 x 1024 of the flattened picture. The layerless picture comes from the measured tables (the lit rim of actool's render, tables()); the layers are composited plainly on top (no glass,
    specular, shadow or translucency, which is where this differs from actool). Light: the fill, with the rim as a per-pixel tone curve of the fill (grey levels interpolated, each channel alone);
    dark: the system dark gradient with its rim; tinted: black with its rim, the layers in grey scale."""
    band, lut, dark, tint = tables(27 if W.XCODE == 27 else 26)
    px = bytearray(1024 * 1024 * 4); dv = dark_fill(j, folder); explicit = dv is not None  # a dark element for the fill: the dark picture is the light kind of picture with that fill
    if appearance == "tinted" or (appearance == "dark" and not explicit):
        g = dark if appearance == "dark" else tint; n = 1024 * 1024
        px[0::4], px[1::4], px[2::4], px[3::4] = g[:n], g[n:2 * n], g[2 * n:], b"\xff" * n
    else:
        bg = fill_rgb(fill_spec(dv if appearance == "dark" else resolve(j, "fill", "light", folder)[1], folder), False)
        if inset: flat_bg = bg; bg = lambda y: flat_bg(min(1023, max(0, (y - 102) * 1023 / 819)))  # the gradient of the Mac picture runs from 10 to 90 percent of the square
        for y in range(1024): r, g, b = bg(y); px[y * 4096:(y + 1) * 4096] = bytes((r, g, b, 255)) * 1024
        n = len(band); col = [bg(y) for y in range(1024)]; lv = levels(27 if W.XCODE == 27 else 26)
        if rbcpu is not None and W.XCODE != 27:  # 4.INIX-542: Xcode 26 computes the rim with the CPU port of RenderBox's passes (rbcpu.py). Xcode 27 keeps the tables: its model (rbcpu GENERATIONS[27]) has the dither missing, which the table carries (4.INIX-558)
            import numpy as np
            gen = 26
            a = np.empty((1024, 1024, 4), np.uint8); a[..., 3] = 255; a[..., :3] = rbcpu.rim_light(np.array(col, np.float32)[:, None, :], gen); px = bytearray(a.tobytes()); del a
            hi = {y for y in range(1024) if min(col[y]) >= 252}  # Xcode 26: white fills darken at the rim (255 gives 235), not modelled: those rows keep the table
            band = [(k, i) for k, i in enumerate(band) if i >> 10 in hi]
        else: band = list(enumerate(band))
        for k, i in band:
            c = col[i >> 10]
            for ch in range(3):
                v = c[ch]
                if lv: px[i * 4 + ch] = sum(lv[1][k * 256:k * 256 + v + 1]) & 255  # exact for grey fills; the channels of a colour do not interact in this table (82 of 100 pixels of 500 colours equal in Xcode 26)
                else: q = min(v // 32, 7) if v < 255 else 7; t = (v - LEVELS[q]) / (LEVELS[q + 1] - LEVELS[q]); px[i * 4 + ch] = round(lut[q * n + k] * (1 - t) + lut[(q + 1) * n + k] * t)
    model = rbcpu is not None and rbcpu.LAYERS and appearance == "light"  # 4.INIX-563: the light picture's layers come from rbcpu.compose_layers (translucency, shadow); dark and tinted composite plainly
    specs = []
    for g in reversed(j.get("groups", [])):
        if g.get("hidden"): continue
        tr = g.get("translucency", {"enabled": True, "value": 0.3 if W.XCODE == 27 else 0.5}); sh = g.get("shadow", {"kind": "neutral", "opacity": 0.5})
        spec = {"t": tr.get("value", 0.5) if tr.get("enabled", True) else 0.0, "shadow": sh.get("opacity", 0.5) if sh.get("kind", "neutral") == "neutral" else None, "layers": [], "specular": bool(g.get("specular", True))}
        for l in reversed(g.get("layers", [])):
            if l.get("hidden"): continue
            p = placed(g, l, folder)
            if p["png"][2] is None: p["png"] = svg_picture(p, os.path.join(folder, "Assets", p["name"]))
            w, h, rgba = p["png"]; x0, y0, sw, sh = p["x"], p["y"], p["w"], p["h"]; op = l.get("opacity", 1.0) * g.get("opacity", 1.0)
            if model:
                import numpy as np
                src = np.frombuffer(rgba, np.uint8).reshape(h, w, 4); yy = np.arange(sh) * h // sh; xx = np.arange(sw) * w // sw; tile = src[yy][:, xx].astype(np.float64)
                A = np.zeros((1024, 1024)); C = np.zeros((1024, 1024, 3)); ya, yb, xa, xb = max(0, y0), min(1024, y0 + sh), max(0, x0), min(1024, x0 + sw)
                if ya < yb and xa < xb: A[ya:yb, xa:xb] = tile[ya - y0:yb - y0, xa - x0:xb - x0, 3] / 255 * op; C[ya:yb, xa:xb] = tile[ya - y0:yb - y0, xa - x0:xb - x0, :3]
                spec["layers"].append({"A": A, "C": C, "glass": bool(l.get("glass", True)), "y0": y0, "h": sh}); continue
            for y in range(max(0, y0), min(1024, y0 + sh)):
                sy = (y - y0) * h // sh
                for x in range(max(0, x0), min(1024, x0 + sw)):
                    sx = (x - x0) * w // sw; i = (sy * w + sx) * 4; a = rgba[i + 3] * op / 255
                    if not a: continue
                    c = (rgba[i], rgba[i + 1], rgba[i + 2]) if appearance != "tinted" else (round(0.299 * rgba[i] + 0.587 * rgba[i + 1] + 0.114 * rgba[i + 2]),) * 3
                    o = (y * 1024 + x) * 4
                    for k in range(3): px[o + k] = round(lerp(px[o + k], c[k], a))
        specs.append(spec)
    if model and any(sp["layers"] for sp in specs):
        import numpy as np
        light = np.frombuffer(bytes(px), np.uint8).reshape(1024, 1024, 4)[..., :3]; out = rbcpu.compose_layers(light, specs, 27 if W.XCODE == 27 else 26)
        a4 = np.empty((1024, 1024, 4), np.uint8); a4[..., :3] = out; a4[..., 3] = 255; px = bytearray(a4.tobytes())
    return bytes(px)

def svg_picture(p, path):
    """(width, height, straight RGBA) of an SVG layer at the size it has in the picture (vectorcar.py draws it, mo-u65lcr)."""
    import svgdraw, vectorcar
    w, h = svgdraw.sized(path, max(1, p["w"]), max(1, p["h"])); out = bytearray()
    with svgdraw.reading(path): doc = svgdraw.document(p["svg"], path); page = vectorcar.render(doc, w / doc.width, w, h)
    for r in page.rows:
        for i in range(0, 4 * w, 4): a = r[i + 3]; out += bytes((min(255, (r[i + 2] * 255 + a // 2) // a), min(255, (r[i + 1] * 255 + a // 2) // a), min(255, (r[i] * 255 + a // 2) // a), a)) if a else b"\0\0\0\0"
    return w, h, W.Rgba(bytes(out))

def shrink(np, v, m):
    """v with the n samples of its first axis averaged to m."""
    n = len(v); lo = np.arange(m)[:, None] * n / m; at = np.arange(n)[None]; weights = np.clip(np.minimum(at + 1, lo + n / m) - np.maximum(at, lo), 0, 1).astype(np.float32) * (m / n)
    first = (weights > 0).argmax(1); out = np.zeros((m, *v.shape[1:]), np.float32)
    for k in range((weights > 0).sum(1).max()):  # only the samples that have a weight
        i = first + k; w = np.where(i < n, weights[np.arange(m), np.minimum(i, n - 1)], 0).astype(np.float32); out += w.reshape(-1, *(1,) * (v.ndim - 1)) * v[np.minimum(i, n - 1)]
    return out

def mac_picture(j, folder, sizes):
    """{pixels: RGBA} of the picture that macOS and Mac Catalyst cars hold (mo-u65lcr): the light picture on a rounded square with a margin and a shadow; the pictures up to 256 px have their own whole-pixel margins.
    Measured from two live bundles: the shape and the shadow come within a level on average at 1024 px; what render() leaves out (glass, specular light) is missing here too."""
    import icnscat
    try: np = icnscat._np()
    except icnscat.IcnsError: raise CarError(folder, "the pictures of an Icon Composer icon for macOS need numpy (INIX_PYDEPS, scripts/ci/numpy-requirements.txt)")
    full = np.frombuffer(render(j, folder, "light", inset=True), np.uint8).reshape(1024, 1024, 4)[..., :3].astype(np.float32); out = {}
    curve = (((1.52866483, 0), (1.08849296, 0), (.86840694, 0), (.63149379, .07491139)), ((.63149379, .07491139), (.37282383, .16905956), (.16905956, .37282383), (.07491139, .63149379)), ((.07491139, .63149379), (0, .86840694), (0, 1.08849296), (0, 1.52866483)))  # the public continuous corner, in radii
    k = np.linspace(0, 1, 200)[:, None]; pts = np.concatenate([(1 - k) ** 3 * a + 3 * k * (1 - k) ** 2 * b + 3 * k * k * (1 - k) * c + k ** 3 * d for a, b, c, d in (map(np.array, q) for q in curve)])
    for px in sizes:
        m, r, sigma, dy, o = MAC_SHAPE[px]; w = px - 2 * m; ys = (np.arange(8 * w) + .5) / 8; left = np.interp(np.minimum(ys, w - ys), pts[:, 1] * r * w, pts[:, 0] * r * w, right=0); x = np.arange(px)[None]; rows = np.clip(np.minimum(x + 1, px - m - left[:, None]) - np.maximum(x, m + left[:, None]), 0, 1)
        shape = np.zeros((px, px), np.float32); shape[m:px - m] = rows.reshape(w, 8, px).mean(1); n = int(4 * sigma) + 2; g = np.exp(-.5 * (np.arange(-n, n + 1) / sigma) ** 2); g /= g.sum()
        soft = lambda v: np.stack([np.convolve(q, g, "same") for q in v]); s = soft(soft(np.pad(shape, n)).T).T; at = np.arange(px) + n - dy; i = np.floor(at).astype(int); f = (at - i)[:, None]; s = (s[i] * (1 - f) + s[i + 1] * f)[:, n:-n] * o
        A = shape + s * (1 - shape); pic = np.zeros((px, px, 3), np.float32); pic[m:px - m, m:px - m] = shrink(np, shrink(np, full.swapaxes(0, 1), w).swapaxes(0, 1), w)
        c = np.where(A[..., None] > 0, pic * shape[..., None] / np.maximum(A[..., None], 1e-6), 0); out[px] = np.floor(np.concatenate([c, A[..., None] * 255], 2) + .5).clip(0, 255).astype(np.uint8).tobytes()
    return out

def mac_icns(rgba):
    """The .icns file beside the car: the 1024 px picture at 256, 32, 16 and 128 px. shortcut: averaged; actool's scaler is another one."""
    import icnscat
    np = icnscat._np(); q = np.frombuffer(rgba, np.uint8).reshape(1024, 1024, 4).astype(np.float32); q = np.concatenate([q[..., :3] * q[..., 3:] / 255, q[..., 3:]], 2); out = []
    for kind, _, _, px in icnscat.SLOTS:
        v = q.reshape(px, 1024 // px, px, 1024 // px, 4).mean((1, 3)); v = np.concatenate([np.where(v[..., 3:] > 0, v[..., :3] * 255 / np.maximum(v[..., 3:], 1e-6), 0), v[..., 3:]], 2); rows = [r.tobytes() for r in np.floor(v + .5).clip(0, 255).astype(np.uint8)]
        out.append(icnscat.entry(kind, icnscat.argb16(rows)[:4 + 1024] if kind == "ic04" else icnscat.png_libpng(px, px, rows)))
    return icnscat.icns_file(out)

def svg_size(data, where):
    """Width and height in points of an SVG document: the width and height attributes of the root element, else the viewBox."""
    m = re.search(rb"<svg\b[^>]*>", data)
    if not m: raise CarError(where, "not an SVG document")
    tag = m.group(0).decode("latin1"); v = lambda k: re.search(r'\b%s\s*=\s*"([0-9.]+)(?:px)?"' % k, tag)
    if v("width") and v("height"): return round(float(v("width").group(1))), round(float(v("height").group(1)))
    if vb := re.search(r'viewBox\s*=\s*"\s*[-0-9.]+[ ,]+[-0-9.]+[ ,]+([0-9.]+)[ ,]+([0-9.]+)', tag): return round(float(vb.group(1))), round(float(vb.group(2)))
    raise CarError(where, "SVG without width, height or viewBox")

def placed(g, l, folder):
    name = l.get("image-name")
    if not name: raise CarError(folder, f"layer image '{name}' is missing")
    assets = os.path.join(folder, "Assets"); path = W.safe_path(assets, name, root=folder)
    try: blob = W.read_file(assets, name, root=folder)
    except CarError as e:
        if "is missing" in e.msg: raise CarError(folder, f"layer image '{name}' is missing")
        raise
    if name.lower().endswith(".svg"): raw = blob; w, h = svg_size(raw, path); rgba = None
    elif name.lower().endswith(".png"): w, h, rgba = W.png_decode(blob, path); raw = None
    else: raise CarError(folder, f"layer image '{name}': only PNG and SVG were measured")
    s = 1.0; tx = ty = 0.0
    for pos in (g.get("position"), l.get("position")):  # group and layer translations add; scales: only the layer scale was measured
        if pos: tx += pos["translation-in-points"][0]; ty += pos["translation-in-points"][1]
    gs = (g.get("position") or {}).get("scale", 1)
    if gs != 1 and (tx or ty): raise CarError(folder, "a group scale together with a translation was not measured")
    s = gs * (l.get("position") or {}).get("scale", 1)  # the group scale multiplies the layer sizes (probe group-scale2: 32 px layer at 2x gives 64 px)
    sw, sh = round(w * s), round(h * s)
    if sw <= 0 or sh <= 0 or sw > 0xffff or sh > 0xffff or sw * sh > W.MAX_PIXELS: raise CarError(folder, f"layer image '{name}' scaled size {sw}x{sh} exceeds pixel limit")
    return {"png": (w, h, rgba), "svg": raw, "name": name, "stem": os.path.splitext(name)[0], "w": sw, "h": sh, "x": round((1024 - sw) / 2 + tx), "y": round((1024 - sh) / 2 + ty)}

def blend_id(mode, folder):
    m = {**BLEND, **(BLEND_27 if W.XCODE == 27 else {})}.get(mode or "normal")
    if m is None: raise CarError(folder, f"A BlendMode must be one of “normal”, “plus-lighter”, “plus-darker”, “overlay”, “multiply”, “soft-light”, “hard-light”, “darken”, “lighten” or “screen”. (actool: Icon export exited with status 255)")
    return m

def random_name(seed, appearance, pt=1024, label=None):
    """Stand-in of actool's `AppIcon1024x1024_<appearance>_<UUID>-<pid>-<counter>.png`: a version-4 UUID shaped hash of the bundle, a pid and a counter."""
    h = hashlib.sha256(seed + appearance.encode() + (str(pt).encode() if label else b"")).digest()
    u = bytearray(h[:16]); u[6] = u[6] & 15 | 64; u[8] = u[8] & 63 | 128; x = u.hex().upper()
    return f"AppIcon{pt}x{pt}_{ label or {'light': 'UIAppearanceAny', 'dark': 'UIAppearanceDark', 'tinted': 'ISAppearanceTintable'}[appearance] }_{x[:8]}-{x[8:12]}-{x[12:16]}-{x[16:20]}-{x[20:]}-{1000 + h[16] * 3 + h[17] % 3}-{h[18:26].hex().upper()}.png"

def flat_csi(name, rgba, space=1, n=1024, pct=100):
    """Layout 12 flattened icon image: ARGB (BGRA premultiplied) with the chunked LZFSE form in thirds, or GA8 for grey pictures in the Xcode 26 mode (Xcode 27 stores ARGB for all three)."""
    pix, stride = W.pixels_bgra(rgba, n, n)
    t = (W.tlv(1001, struct.pack("<5I", 1, 0, 0, n, n)) + W.tlv(1003, struct.pack("<7I", 1, 0, 0, 0, 0, n, n)) + W.tlv(1004, struct.pack("<If", 0, 1.0)) + W.tlv(1006, struct.pack("<I", 1)))
    if W.XCODE != 27 and W.is_gray(rgba):
        t += W.tlv(1007, struct.pack("<I", 2048)); return W.csi(12, name, 0, 1024, 1024, 100, W.GA8, t, W.mlec(W.ga8_rows(rgba, 1024, 1024), 1024, 1024, 2048, True, False, ways=3))
    t += W.tlv(1007, struct.pack("<I", stride)); c = bytearray(W.csi(12, name, 0, n, n, pct, b"BGRA", t, W.mlec(pix, n, n, stride, None, False, ways=3))); c[28:32] = struct.pack("<I", space); return bytes(c)

def png_encode(w, h, rgba):
    """8-bit RGBA PNG with the chunks actool's loose icons have (IHDR, sRGB intent 0, eXIf with the pixel dimensions, IDAT, IEND); the deflate stream is zlib's, not ImageIO's."""
    ch = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    exif = b"MM\0*\0\0\0\x08\0\x01\x87i\0\x04\0\0\0\x01\0\0\0\x1a\0\0\0\0\0\x03\xa0\x01\0\x03\0\0\0\x01\0\x01\0\0\xa0\x02\0\x04\0\0\0\x01" + struct.pack(">I", w) + b"\xa0\x03\0\x04\0\0\0\x01" + struct.pack(">I", h) + b"\0\0\0\0"
    raw = b"".join(b"\0" + rgba[y * w * 4:(y + 1) * w * 4] for y in range(h))
    return b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) + ch(b"sRGB", b"\0") + ch(b"eXIf", exif) + ch(b"IDAT", zlib.compress(raw, 9)) + ch(b"IEND", b"")

def box_down(rgba, n, size):
    """The 1024 px picture reduced to size x size by area averaging of the premultiplied channels. shortcut: actool renders these icons at their size, not by reducing, so the pixels differ (4.INIX-509 gaps)."""
    out = bytearray(size * size * 4); f = n / size
    for y in range(size):
        y0, y1 = round(y * f), max(round((y + 1) * f), round(y * f) + 1)
        for x in range(size):
            x0, x1 = round(x * f), max(round((x + 1) * f), round(x * f) + 1); acc = [0, 0, 0, 0]; c = 0
            for yy in range(y0, y1):
                r = rgba[(yy * n + x0) * 4:(yy * n + x1) * 4]
                for i in range(0, len(r), 4): acc[0] += r[i]; acc[1] += r[i + 1]; acc[2] += r[i + 2]; acc[3] += r[i + 3]; c += 1
            out[(y * size + x) * 4:(y * size + x) * 4 + 4] = bytes(v // c for v in acc)
    return bytes(out)

LOOSE_SIZES = ((120, "60x60@2x"), (152, "76x76@2x~ipad"))  # the iPhone and iPad icon files actool writes next to the car (CFBundleIconFiles)

def loose_pngs(name, rgba):
    if len(rgba) != 1024 * 1024 * 4: return {}  # tests pass placeholder pixels
    return {f"{name}{suffix}.png": png_encode(px, px, box_down(rgba, 1024, px)) for px, suffix in LOOSE_SIZES}

def compile_icon(cat, folder, name, flats=None, names=None, flat=True, form="ios"):
    """Adds the renditions of the `.icon` bundle FOLDER as app icon NAME to cat (a watchcar.Cat). flats / names: tests give the pixels and file names of an oracle car; flat=False leaves the
    flattened icon images out (tests of the other renditions). form: "ios", "mac" or "catalyst" (mo-u65lcr: live cars of actool 25098; Mac Catalyst has the iOS stacks and one Mac-shaped picture without an idiom)."""
    IDIOMS[0] = ("macOS" if form == "mac" else "iOS", "square"); text = json.dumps(load_icon(folder))
    if form == "catalyst" and re.search(r'"idiom": "(iOS|macOS)"', text): raise CarError(folder, "a property specialised for iOS or macOS was not compared for Mac Catalyst")
    try: _compile_icon(cat, folder, name, flats, names, flat, form)
    finally: IDIOMS[0] = ("iOS", "square")

def _compile_icon(cat, folder, name, flats, names, flat, form):
    apps = MAC_APP if form == "mac" else APP; j = load_icon(folder); seed = hashlib.sha256(W.read_file(folder, "icon.json", root=folder)).digest()
    A = Assets(); A.colours.append((6, (1.0, 1.0)))  # Color-1: extended grey white, the fill of an icon without one
    fl, fv = resolve(j, "fill", "light", folder); dv = dark_fill(j, folder)
    light = A.fill(fill_spec(fv, folder)); dark = A.fill(fill_spec(dv if dv is not None else "system-dark", folder))  # a dark element makes the dark fill; else the system dark gradient
    fills = {"light": light, "tinted": light, "dark": dark}
    # per appearance the groups with every specialised property resolved (layers listed last to first like the groups of the stack); Xcode 27 drops hidden layers and groups before it numbers the groups
    # and writes the images (probes layer-hidden, group-hidden), Xcode 26 keeps them with opacity 0
    def specialise(ap):
        out = []
        for g in j.get("groups", []):
            r = {k: resolve(g, k, ap, folder) for k in ("shadow", "translucency", "lighting", "specular", "blur-material", "hidden", "opacity", "blend-mode", "position")}
            gg = {**{k: v for k, (f, v) in r.items() if f}, "layers": [], "name": g.get("name")}
            for l in g.get("layers", []):
                r = {k: resolve(l, k, ap, folder) for k in ("glass", "image-name", "opacity", "hidden", "blend-mode", "position", "fill")}
                gg["layers"].append({**{k: v for k, (f, v) in r.items() if f}, "name": l.get("name")})
            out.append(gg)
        if W.XCODE == 27:  # only a plain `hidden: true` drops the layer or group; a hidden specialised for one appearance keeps it with opacity 0 and no glass in that appearance (probe sp-layer-hidden, Xcode 27)
            kept = []
            for g, src in zip(out, j.get("groups", [])):
                if src.get("hidden") is True: continue
                kept.append({**g, "layers": [l for l, ls in zip(g["layers"], src.get("layers", [])) if ls.get("hidden") is not True]})
            out = kept
        return [g for g in out if g["layers"]]  # a group without layers leaves no trace in the car
    per = {ap: specialise(ap) for ap in APP}; groups = per["light"]
    images, gnames, gl = {}, [], {ap: [] for ap in APP}
    for g in groups: n = sum(1 for q in gnames if re.fullmatch(r"AppIcon/Group( \d+)?", q)) + 1; gnames.append("AppIcon/" + (g["name"] if g.get("name") else "Group" if n == 1 else f"Group {n}"))  # the groups without a name have numbers of their own (mo-u65lcr: ic2-mac)
    for ap in APP:
        if len(per[ap]) != len(groups): raise CarError(folder, "a property specialised to hide a group or layer for one appearance only was not measured")
        for g in per[ap]:
            L = []
            for l in g["layers"]:
                p = placed(g, l, folder); images.setdefault(p["stem"], p)
                if l.get("fill") and set(l["fill"]) != {"solid"}: raise CarError(folder, "only a solid layer fill was measured")
                L.append((p, l, A.colour(parse_colour(l["fill"]["solid"], folder)) if l.get("fill") else None))
            gl[ap].append((g, L))
    ident = lambda n: cat.facets[n][2]
    cat.facet(name, 245, 2, 7, 1, 3)  # part 245 (the stack); actool sometimes writes 220 here, run to run (4.INIX-503 probes)
    for i, c in enumerate(A.colours):
        n = "AppIcon_Assets/Color-%d" % (i + 1); cat.facet(n, 217, 2, 1, 1, 1); cat.add((0, 0, 1, 0, 0, 0, ident(n), 85, 217), colour_csi(n, *c))
    for n, (ns, geo) in A.gradients.items(): cat.facet(n, 247, 2, 1, 1, 1); cat.add((0, 0, 1, 0, 0, 0, ident(n), 85, 247), gradient_csi(n, ns, geo))
    for stem, p in images.items():
        n = "AppIcon_Assets/" + stem; cat.facet(n, 181, 2, 1, 1, 1); w, h, rgba = p["png"]
        cat.add((0, 0, 1, 0, 0, 0, ident(n), 85, 181), svg_csi(p["svg"]) if p["svg"] else W.bitmap_csi("image.png", 16, w, h, 100, rgba, ga8=W.is_gray(rgba), opaque=None if W.is_gray(rgba) else not rgba.alpha))  # 4.INIX-509: grey images: the bit follows the pixels; colour images: it is set only when the PNG has no alpha channel (probes img-rgb 300 px RGB: set, img-full 1024 px RGBA all 255: clear)
    for gn in gnames: cat.facet(gn, 246, 2, 1, 1, 1)
    for idiom in (W.IDIOM_PHONE, W.IDIOM_PAD) if form == "ios" else (0,): cat.add((0, 0, 1, idiom, 0, 0, ident(name), 85, 218), W.multisize_csi(name, [(pt, pt, i) for pt, _, i in MAC_SIZES] if form == "mac" else [(1024, 1024, 1)]))
    for ap, aid in apps.items():
        ents, lts, props = [], [], []
        ents.append(entry(0, 0, 0, 0, 0, 1.0, ident(fills[ap][0]), fills[ap][1])); lts.append((0, 0.0)); props.append(None)
        for gi in range(len(groups) - 1, -1, -1):
            g, L = gl[ap][gi]; lt = {"individual": 2, "combined": 0}.get(g.get("lighting", "individual"))
            sh = g.get("shadow", {"kind": "neutral", "opacity": 0.5}); kind = {"none": 0, "layer-color": 2, "neutral": 3}.get(sh.get("kind"))
            tr = g.get("translucency", {"enabled": True, "value": 0.3 if W.XCODE == 27 else 0.5})  # the default when the key is missing: 0.5 in Xcode 26, 0.3 in Xcode 27
            if lt is None: raise CarError(folder, f"unsupported lighting '{g.get('lighting')}'")
            if kind is None: raise CarError(folder, f"unsupported shadow kind '{sh.get('kind')}'")
            ents.append(entry(0, 0, 0, 0, blend_id(g.get("blend-mode"), folder), 0.0 if g.get("hidden") else float(g.get("opacity", 1.0)), ident(gnames[gi]), 246)); lts.append((lt, float(g.get("blur-material", 0.0))))
            props.append((1 if g.get("specular", True) else 0, float(tr["value"]) if tr.get("enabled", True) else 0.0, kind, float(sh.get("opacity", 0.5))))
            gents = [entry(p["x"], p["y"], p["w"], p["h"], blend_id(l.get("blend-mode"), folder), 0.0 if l.get("hidden") else float(l.get("opacity", 1.0)), ident("AppIcon_Assets/" + p["stem"]), 181) for p, l, _ in reversed(L)]
            cat.add((aid, 0, 1, 0, 0, 0, ident(gnames[gi]), 85, 246), group_csi(gents, [(0 if l.get("hidden") or g.get("hidden") or not l.get("glass", True) else 1, lf) for p, l, lf in reversed(L)]))
        cat.add((aid, 0, 1, 0, 0, 0, ident(name), 85, 245), stack_csi(ents, lts, props))
    pics = {}; dv = dark_fill(j, folder); explicit = dv is not None
    if form != "ios":
        cat.dim2 = cat.appearances = True; cat.loose = {}
        if not flat: return
        made = flats or mac_picture(j, folder, sorted({pt * s for pt, s, _ in MAC_SIZES}) if form == "mac" else [1024]); cat.loose = {name + ".icns": mac_icns(made[1024])}
        for pt, s, i in MAC_SIZES if form == "mac" else ((1024, 1, 1),):
            px = pt * s; nm = (names or {}).get(i) or random_name(seed, "light", pt, "NSAppearanceNameSystem" if form == "mac" else "UIAppearanceAny")
            if px > 128: cat.add((0, 0, s, 0, 0, i, ident(name), 85, 220), flat_csi(nm, made[px], 1, px, 100 * s))
            else: cat.bitmap((0, 0, s, 0, 0, i, ident(name), 85, 220), nm, 0, px, px, 100 * s, made[px])
        return
    if flat:
        for ap in ("light", "dark", "tinted"):
            px = (flats or {}).get(ap) or render(j, folder, ap); pics[ap] = px
            nm = (names or {}).get(ap) or random_name(seed, ap); c = flat_csi(nm, px)
            for idiom in (W.IDIOM_PHONE, W.IDIOM_PAD): cat.add(({"dark": 1, "light": 0, "tinted": 10}[ap], 0, 1, idiom, 0, 1, ident(name), 85, 220), c)
            fs = fill_spec(dv if ap == "dark" else resolve(j, "fill", "light", folder)[1], folder) if ap == "light" or (ap == "dark" and explicit) else ("none",)
            if W.XCODE != 27 and fs[0] == "solid" and fs[1][0] == 3:  # Xcode 26: a display-p3 fill adds the wide gamut image of its picture (display gamut 1, colour space 4); Xcode 27 does not
                p3 = flat_csi(nm, (flats or {}).get("light-p3") or render(j, folder, ap, True), 4); cat.gamut = True
                for idiom in (W.IDIOM_PHONE, W.IDIOM_PAD): cat.add(({"dark": 1, "light": 0, "tinted": 10}[ap], 0, 1, idiom, 0, 1, ident(name), 85, 220, 1), p3)
    cat.dim2 = True; cat.appearances = True
    cat.loose = loose_pngs(name, pics["light"]) if flat else {}  # written by watchcar.main next to the car
