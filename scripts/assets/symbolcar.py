#!/usr/bin/env python3
"""Symbol image sets (.symbolset): the glyphs of an SF Symbols template and the bitmaps actool draws from them (mo-u65lcr). Python 3 standard library only. unicar.py calls symbolset().

A template holds one drawing for each weight and size ("Regular-M") with guide lines around it. actool writes every drawing as an SVG document of its own (layout 1017, tlv 1018 with its metrics, tlv 1019 with its rendering
modes) and draws the regular weight for old systems: the M glyph at three point sizes, on macOS the L glyph too. A template with only the S glyphs of Ultralight, Regular and Black is a variable one: its M and L glyphs are
interpolated from them. The rules were read from the cars that Apple's actool 25098 wrote for 149 probe templates."""
import argparse, math, os, re, struct, sys
import xml.etree.ElementTree as ET
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I does not put the script directory on the path
import svgdraw as S, unicar as U, vectorcar as V, watchcar as W
CarError = W.CarError

WEIGHTS = ("Ultralight", "Thin", "Light", "Regular", "Medium", "Semibold", "Bold", "Heavy", "Black"); SIZES = "SML"; REGULAR = 4
# platform -> (points of the M size, points to the template unit, point sizes of the bitmaps, glyph sizes that get bitmaps)
DRAWN = {"ios": (17, .17, (15, 17, 20), (2,)), "tv": (17, .17, (15, 17, 20), (2,)), "vision": (17, .17, (15, 17, 20), (2,)), "watch": (17, .1608778, (17,), (2,)), "mac": (13, .13, (11, 13, 17), (2, 3))}
DERIVED = {2: (1.276, .8179055), 3: (1.647, .63021)}  # size -> (its scale over the S glyph, the way from the Ultralight to the Regular S glyph) of a variable template
DERIVED_MAX = 3000  # units: larger interpolated glyphs show the rounding of DERIVED (equal up to 3000 units, s5-ios; other pixels at 20000, s8-ios); a real template has about 150
INTENTS = {None: 0, "automatic": 0, "template": 1, "multicolor": 2, "hierarchical": 3, "palette": 4}
WIREFRAME = "SFSymbolsPreviewWireframe"  # the class of the outline SF Symbols shows: its rule is applied, its name is not kept
SHAPES = ("path", "rect", "circle", "ellipse", "line", "polyline", "polygon")
NUMERIC = {"x", "y", "width", "height", "cx", "cy", "r", "rx", "ry", "x1", "y1", "x2", "y2"}
COLOUR_PROPS = ("clip-rule", "color", "display", "fill", "fill-opacity", "fill-rule", "opacity", "stroke", "stroke-dasharray", "stroke-dashoffset", "stroke-linecap", "stroke-linejoin", "stroke-miterlimit", "stroke-opacity", "stroke-width", "visibility")

LINES = {"stroke-dasharray", "stroke-dashoffset", "stroke-linecap", "stroke-linejoin", "stroke-miterlimit"}  # sorted without "stroke-"
WRITTEN = {"class", "clip-rule", "d", "fill", "fill-opacity", "fill-rule", "id", "opacity", "points", "stroke", "stroke-opacity", "stroke-width", "style", "transform"} | LINES | NUMERIC  # actool writes any other attribute after these

def g6(v): return "%g" % v
def name(e): return e.tag.replace(S.SVG, "") if isinstance(e.tag, str) else "#"

def rules(where, root):
    """{(kind, name): {property: value}} of the style sheets; class names may hold a colon ("multicolor-0:tintColor")."""
    out = {}
    for e in root.iter():
        if name(e) != "style": continue
        text = re.sub(r"/\*.*?\*/", "", "".join(e.itertext()), flags=re.S)
        for sels, body in re.findall(r"([^{}]+)\{([^}]*)\}", text):
            for sel in sels.split(","):
                m = re.fullmatch(r"\s*([.#]?)([\w:.-]+)\s*", sel)
                if not m: S.bad(where, f"style rule '{sel.strip()}'")
                out.setdefault((m[1], m[2]), {}).update(S.declarations(body))
        if re.sub(r"[^{}]+\{[^}]*\}", "", text).strip(): S.bad(where, "style sheet")
    return out

def path_text(where, d):
    """Path data as actool writes it: the commands as they are, numbers with six digits, a separator only where one is needed."""
    out, cmd, k, need, i = [], None, 0, False, 0; num = re.compile(S.NUM); sep = re.compile(r"[\s,]*")
    while True:
        i = sep.match(d, i).end()
        if i >= len(d): break
        if d[i].isalpha(): cmd = d[i]; out.append(cmd); k, need = 0, False; i += 1; continue
        flag = cmd in ("A", "a") and k % 7 in (3, 4); m = re.compile("[01]").match(d, i) if flag else num.match(d, i)
        if not m or cmd is None: S.bad(where, f"path data at '{d[i:i + 20]}'")
        t = m[0] if flag else g6(float(m[0])); out.append((" " if need and t[0] != "-" else "") + t); need = True; k += 1; i = m.end()
    return "".join(out)

def union(boxes):
    """The box around the boxes. An empty box gives way to the next one, so that an empty group pulls the box to the origin only after a shape."""
    out = None
    for b in boxes:
        if b: out = b if out is None or out[:2] == out[2:] else (min(out[0], b[0]), min(out[1], b[1]), max(out[2], b[2]), max(out[3], b[3]))
    return out

def turned(b, m):
    """The box around a transformed box: actool transforms the box of a shape or a group, not its points."""
    p = [(m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]) for x in b[::2] for y in b[1::2]]; return min(q[0] for q in p), min(q[1] for q in p), max(q[0] for q in p), max(q[1] for q in p)

class Glyph:
    """One drawing of a template. origin: the place of its group; box: x0, y0, x1, y1 of its control points, stroke included, in its own units; margins: x of its guide lines or None."""
    def __init__(s, where, weight, size, group, sheet, factor):
        s.where, s.weight, s.size, s.sheet, s.factor = where, weight, size, sheet, factor; m = S.matrix(where, group.get("transform"))
        if m[:4] != (1, 0, 0, 1): S.bad(where, f"transform of the group '{WEIGHTS[weight - 1]}-{SIZES[size - 1]}'")
        s.origin, s.group, s.classes, s.margins = m[4:], group, [], None; parts = [s.element(e, dict(S.DEFAULT), []) for e in group]; s.body = "".join(t for t, _ in parts); s.box = union([b for _, b in parts])
        if not s.box: S.bad(where, f"empty glyph '{WEIGHTS[weight - 1]}-{SIZES[size - 1]}'")

    def element(s, e, style, classes):
        """(the text of an element, its box in the space of its parent); its classes are noted. style: the inherited properties, classes: those of the groups around it."""
        tag = name(e)
        if tag in ("#", "title", "desc", "metadata"): return "", None
        if tag != "g" and tag not in SHAPES: S.bad(s.where, f"element '{tag}' in a symbol")
        own = classes + [c for c in (e.get("class") or "").split() if c not in classes]; at = {k: v for k, v in e.attrib.items() if not k.startswith("{") and k not in ("class", "style")}; props = {}
        for key in [("", tag)] + [(".", c) for c in own] + [("#", e.get("id"))]: props.update(s.sheet.get(key, {}))
        props.update(S.declarations(e.get("style"))); at.update({k: v for k, v in props.items() if k in COLOUR_PROPS}); st = {**style, **{k: v for k, v in at.items() if k in S.INHERIT}}
        for k in S.UNDRAWN:
            if props.get(k, at.get(k)) not in (None, "none", "normal"): S.bad(s.where, f"{k} in a symbol")
        kept = [c for c in own if c != WIREFRAME]; s.classes += [c for c in kept if c not in s.classes]
        if tag == "g": parts = [s.element(c, st, own) for c in e]; boxes = [b for _, b in parts if b] or [(0.0, 0.0, 0.0, 0.0)]
        else: boxes = [s.extent(e, tag, st)]
        if e.get("transform"): m = S.matrix(s.where, e.get("transform")); boxes = [b and turned(b, m) for b in boxes]
        box = union(boxes)
        out = {}
        for k, v in at.items():
            if k == "d": v = path_text(s.where, v)
            elif k == "points": v = " ".join(g6(float(x)) for x in re.findall(S.NUM, v))
            elif k in NUMERIC: v = g6(S.number(s.where, v, k))
            elif k == "stroke-width": v = g6(S.number(s.where, v, k) * s.factor)
            out[k] = v
        if kept: out["class"] = " ".join(kept)
        if e.get("style"): out["style"] = e.get("style")
        text = "".join(f' {k}="{escape(out[k])}"' for k in sorted(out, key=lambda k: (k not in WRITTEN, k.replace("stroke-", "") if k in LINES else k))); inner = "".join(t for t, _ in parts) if tag == "g" else ""
        return f"<{tag}{text}>{inner}</{tag}>" if inner else f"<{tag}{text}/>", box

    def extent(s, e, tag, st):
        """The box of a shape's control points, moved out by half its stroke. actool starts the maximum of a polygon at 0, so that one above the baseline reaches down to it."""
        plain = ET.Element(S.SVG + tag, {k: v for k, v in e.attrib.items() if k not in ("class", "style", "transform", "stroke", "fill", "display", "visibility", "opacity")}); got = S.Group()
        if tag == "line": plain.set("stroke", "black")
        if tag == "path": got.append(S.Shape(S.path_data(s.where, e.get("d") or "", True), None, False, None))
        else: S.walk(s.where, plain, (1, 0, 0, 1, 0, 0), {**S.DEFAULT}, got, {}, [], 1)
        half = S.number(s.where, st["stroke-width"], "stroke-width") / 2 if S.colour(s.where, st["stroke"], st["color"]) else 0
        p = [q for shape in got for sub, _ in shape.path for r in [(sub[0],)] + sub[1:] for q in r]; low = [0.0] if tag in ("polygon", "polyline") else []
        return (min(q[0] for q in p) - half, min(q[1] for q in p) - half, max([q[0] for q in p] + low) + half, max([q[1] for q in p] + low) + half) if p else None

    def points_size(s):
        """Width and height in points; the box is measured in the coordinates of the template, which decides the last printed digit."""
        (x, y), (x0, y0, x1, y1) = s.origin, s.box; return ((x + x1) - (x + x0)) * s.factor, ((y + y1) - (y + y0)) * s.factor

    def offset(s):
        """The printed translation that moves the box to the origin (135 of 135 glyphs with this order of operations)."""
        f = s.factor; text = [g6(o * f - (o + u) * f) for o, u in zip(s.origin, s.box)]; return ["0" if t == "-0" else t for t in text]

    def document(s):
        """The SVG document actool keeps for the glyph."""
        f = s.factor; w, h = s.points_size(); x, y = s.offset(); lines = []
        for c in sorted({c for c in s.classes if (".", c) in s.sheet} | ({"defaults"} if (".", "defaults") in s.sheet else set())): lines.append(f".{c}{{" + "".join(f"{k}:{v};" for k, v in sorted(s.sheet[".", c].items())) + "}")
        style = f"<defs><style>{''.join(lines)}</style></defs>" if lines else ""
        return (f'<?xml version="1.0" encoding="UTF-8"?>\n<svg version="1.1" viewBox="0 0 {g6(w)} {g6(h)}">{style}<g id="s" transform="matrix({g6(f)} 0 0 {g6(f)} {x} {y})">{s.body}</g></svg>\n').encode()

    def shapes(s):
        """The drawing as svgdraw shapes in glyph units, strokes as the kept document has them."""
        doc = S.document(re.sub(rb'viewBox="[^"]*"', b'width="1" height="1"', re.sub(rb"<defs>.*?</defs>", b"", s.document(), flags=re.S)).replace(b"<svg ", b'<svg xmlns="http://www.w3.org/2000/svg" ', 1), s.where)
        return doc.items, (s.factor, 0, 0, s.factor, *map(float, s.offset()))

def guide(where, e):
    """(left edge, width) of a margin guide, None when there is none. A line counts as half a unit wide; any other shape has the width of its box, stroke included."""
    if e is None: return None
    if name(e) == "line": return min(S.number(where, e.get(k, "0"), k) for k in ("x1", "x2") if k == "x1" or k in e.attrib), .5
    got = Glyph.extent(argparse.Namespace(where=where), e, name(e), {**S.DEFAULT, **{k: v for k, v in {**e.attrib, **S.declarations(e.get("style"))}.items() if k in S.INHERIT}}); return got and (got[0], got[2] - got[0])

def escape(v): return v.replace("&", "&amp;").replace("<", "&lt;").replace('"', "&quot;")

class Template:
    """The glyphs and guide lines of a symbol template."""
    def __init__(s, data, where, factor):
        try: root = ET.fromstring(data)
        except (ET.ParseError, ValueError) as e: raise CarError(where, f"not an SVG document: {e}")
        ids = {}
        for e in root.iter():
            if e.get("id"): ids.setdefault(e.get("id"), e)
        if "Symbols" not in ids: raise CarError(where, "the SVG file is no symbol template: it has no group 'Symbols'")
        sheet = rules(where, root); s.where, s.glyphs = where, {}; m = re.search(r"v\.?\s*(\d+(?:\.\d+)?)", "".join(ids["template-version"].itertext())) if "template-version" in ids else None; s.version = float(m[1]) if m else 0.0
        num = lambda i, k: S.number(where, ids[i].get(k), k) if i in ids else None
        for w, weight in enumerate(WEIGHTS, 1):
            for z, size in enumerate(SIZES, 1):
                n = f"{weight}-{size}"
                if n in ids: s.glyphs[w, z] = Glyph(where, w, z, ids[n], sheet, factor)
        if (REGULAR, 2) not in s.glyphs and not s.variable: raise CarError(where, "Symbol image file must have a glyph for Regular weight Medium size")
        s.base, s.cap = {}, {}
        for z in (1, 2, 3):  # every template needs all six lines, whatever glyphs it has (zy-guide-ios)
            for kind, to in (("Baseline", s.base), ("Capline", s.cap)):
                to[z] = num(f"{kind}-{SIZES[z - 1]}", "y1")
                if to[z] is None: raise CarError(where, f"Symbol image file is missing a {'baseline' if to is s.base else 'capline'} guide for {kind}-{SIZES[z - 1]}")
        own = lambda n: tuple(guide(where, ids.get(f"{k}-margin-{n}") if n != "Regular-M" or f"{k}-margin-{n}" in ids else ids.get(f"{k}-margin")) for k in ("left", "right"))  # a template of version 2 has one pair of guides, for Regular-M
        for (w, z), g in s.glyphs.items(): g.margins = own(f"{WEIGHTS[w - 1]}-{SIZES[z - 1]}")
        if s.version >= 2:
            s.fixed = next((g for g in (s.glyphs.get((REGULAR, 2)), s.glyphs.get((REGULAR, 1))) if g and None not in g.margins), None)
            if not s.fixed: raise CarError(where, "Symbol image file is missing margin guides: interpolatable margins on Ultralight-S, Regular-S, and Black-S, or fixed margins on Regular-M or Regular-S are required")
    @property
    def variable(s): return all((w, 1) in s.glyphs for w in (1, REGULAR, 9))

    def metrics(s, g, unit, sizes):
        """TLV 1018: the kind of template, the point size, the depth under the baseline, the cap height, the template's version, the margins and the point sizes of the bitmaps drawn from the glyph."""
        f = g.factor; x, y = g.origin; default = f * 100 * 70 / 1024
        if s.version < 2: left, right = (m[1] * f if m and m[1] else default for m in g.margins)  # the first templates give a margin as the width of its guide
        else: b = g if None not in g.margins else s.fixed; left, right = (b.origin[0] + b.box[0] - b.margins[0][0]) * f, (b.margins[1][0] - b.origin[0] - b.box[2]) * f  # a glyph without guides has the bearings of the fixed one
        return struct.pack("<II7fI", 7 if s.variable else 3, unit, (y + g.box[3] - s.base[g.size]) * f, (s.base[g.size] - s.cap[g.size]) * f, s.version, left, default, right, default, len(sizes)) + b"".join(struct.pack("<II", i, p) for i, p in enumerate(sizes))

    def derive(s, z):
        """(shapes, matrix, box) of the glyph of size z that a variable template does not have."""
        k, t = DERIVED[z]; low, reg = s.glyphs[1, 1], s.glyphs[REGULAR, 1]; (a, ma), (b, mb) = low.shapes(), reg.shapes(); mix = lambda p, q: p + (q - p) * t
        def path(p, q):
            if [(len(u), [len(v) for v in u[1:]], c) for u, c in p] != [(len(u), [len(v) for v in u[1:]], c) for u, c in q]: raise CarError(s.where, "the Ultralight-S and Regular-S glyphs do not have the same points")
            pt = lambda u, v: (mix(u[0], v[0]), mix(u[1], v[1])); return [([pt(u[0], v[0])] + [tuple(pt(x, y) for x, y in zip(m, n)) for m, n in zip(u[1:], v[1:])], c) for (u, c), (v, _) in zip(p, q)]
        def group(p, q):
            if len(p) != len(q) or any(isinstance(x, S.Group) != isinstance(y, S.Group) for x, y in zip(p, q)): raise CarError(s.where, "the Ultralight-S and Regular-S glyphs do not have the same layers")
            out = S.Group(); out.opacity, out.layer = q.opacity, q.layer
            for x, y in zip(p, q):
                if isinstance(x, S.Group): out.append(group(x, y)); continue
                if x.path is None: continue
                inner = lambda sh, g, m: S.mul((1 / m[0], 0, 0, 1 / m[3], -m[4] / m[0], -m[5] / m[3]), sh.m); n = tuple(mix(u, v) for u, v in zip(inner(x, low, ma), inner(y, reg, mb)))
                out.append(S.Shape(path(x.path, y.path), n, y.evenodd, (0, 0, 0, 1.0)))  # the outlines are filled with black whatever the styles say
            return out
        return group(a, b), k, tuple(mix(u, v) for u, v in zip(low.box, reg.box))

def symbolset(car, folder, name_):
    """One symbol set: the vector glyphs go to the car, the bitmaps to car.bitmaps."""
    c = U.contents(folder); props = c.get("properties") or {}; plat = car.plat
    if set(c) - {"symbols", "info", "properties"} or set(props) - {"symbol-rendering-intent", "localizable", "on-demand-resource-tags"}: U.refuse(folder, f"symbol set property {sorted(props)}")
    if props.get("symbol-rendering-intent") not in INTENTS: U.refuse(folder, f"rendering intent {props['symbol-rendering-intent']!r}")
    plain = lambda e: all(a.get("appearance") == "luminosity" and a.get("value") in ("light", "dark") for a in e.get("appearances") or [])  # symbol sets have slots for idioms, light, dark and the language direction only; a scale says nothing
    done = U.assign(car, folder, [{k: v for k, v in e.items() if k != "scale"} for e in U.filed(folder, c.get("symbols"), ".symbolset") if plain(e)], "symbol set", frozenset({"language-direction"}))
    if not done or car.again(".symbolset", name_): return
    ident = car.facet(name_, after=((U.TARGET, 5),))
    for k, e in done: one_file(car, folder, e["filename"], {**{a: v for a, v in k.items() if v}, U.TARGET: 5, U.IDENT: ident, U.ELEM: 85}, props)

def one_file(car, folder, fn, base, props):
    """The glyphs of one template. base: the key attributes they share."""
    plat = car.plat; path = os.path.join(folder, fn); unit, factor, points, sizes = DRAWN[plat.name]; t = Template(U.read(folder, fn), path, factor); use = {}  # bitmap size -> the glyph it is drawn from
    for z in sizes:
        if (REGULAR, z) in t.glyphs: use[z] = t.glyphs[REGULAR, z]
        elif t.variable: use[z] = t.glyphs[REGULAR, 1]
    for (w, z), g in sorted(t.glyphs.items()):
        data = g.document(); packed = W.lzfse_pack(data); small = len(packed) < len(data); body = packed if small else data; bits = sum(b for b, k in ((1, "multicolor-"), (2, "hierarchical-")) if any(c.startswith(k) for c in g.classes))
        tl = W.tlv(1004, struct.pack("<If", 0, 1.0)) + W.tlv(1006, struct.pack("<I", 1)) + W.tlv(1018, t.metrics(g, unit, points if g in use.values() else ())) + W.tlv(1019, struct.pack("<III", 1, INTENTS[props.get("symbol-rendering-intent")], bits))
        key = {**base, U.PART: U.GLYPH, U.SCALE: 1, U.GLYPH_W: w, U.GLYPH_S: z}; car.add(key, U.csi(1017, fn, 4, 0, 0, 100, b" GVS", tl, b"DWAR" + struct.pack("<II", int(small), len(body)) + body)); car.note(key)
    for z, g in use.items():
        if g.size == z: items, m = g.shapes(); box, k = g.box, 1.0
        else: items, k, box = t.derive(z); m = (factor * k, 0, 0, factor * k, -box[0] * factor * k, -box[1] * factor * k); items = placed(items, m); car.inexact |= {path} if max(abs(v) for q in (1, REGULAR) for v in t.glyphs[q, 1].box) > DERIVED_MAX else set()
        if t.variable: items = joined(items)
        width, height = (box[2] - box[0]) * (factor * k), (box[3] - box[1]) * (factor * k); times = max(1, len({c for c in g.classes if re.fullmatch(r"monochrome-\d+(:.*)?", c)})) if g.size == z else 1
        if min(width, height) < 1: times = 0  # a glyph under one point wide or high has empty bitmaps
        for s in plat.vector_scales:
            for i, p in enumerate(points):
                per = p / unit * s; w, h = math.ceil(width * per), math.ceil(height * per); page = V.Page(w, h, None if t.variable else (width * per, height * per))  # the glyphs of a variable template are drawn as shapes, the others as documents, which are cut to their box
                for _ in range(times): V.draw(items, page, (per, 0, 0, -per, 0, height * per), per)  # the whole glyph once for each monochrome layer, a derived glyph once
                if not page.exact: car.inexact.add(path)
                rows, fmt = V.stored(page); key = {**base, U.PART: U.IMAGE, U.SCALE: s, U.GLYPH_W: REGULAR, U.GLYPH_S: z, **({U.DIM2: i} if i else {})}; car.note(key); car.bitmaps.append(U.Bmp(key, fn, 4, w, h, rows, fmt, layout=0))

def joined(items):
    """The filled shapes of a variable template's glyph as one path, as actool fills them: two upright rectangles then follow the rule for areas and not the one for a single rectangle (u-symbols-*)."""
    flat = [x for it in items for x in (joined(it) if isinstance(it, S.Group) and it.opacity == 1 and not it.layer else [it])]
    if len(flat) < 2 or any(isinstance(x, S.Group) or x.stroke or x.clip or x.evenodd or x.colour != flat[0].colour for x in flat): return items
    same = all(x.m == flat[0].m for x in flat); out = S.Group(); path = [q if same else [V.V.transform([q[0]], x.m)[0], q[1]] for x in flat for q in x.path]; out.append(S.Shape(path, flat[0].m if same else (1, 0, 0, 1, 0, 0), False, flat[0].colour)); return out

def placed(items, m):
    """The shapes with one more matrix on top."""
    out = S.Group(); out.opacity, out.layer = items.opacity, items.layer
    for it in items: out.append(placed(it, m) if isinstance(it, S.Group) else S.Shape(it.path, S.mul(m, it.m), it.evenodd, it.colour, it.stroke, it.clip))
    return out

def self_test():
    assert path_text("t", "M 5,0 40,0 40,-60 5,-60 z M50 -10 l40 0 -20 -40 z") == "M5 0 40 0 40-60 5-60zM50-10l40 0-20-40z" and path_text("t", "M5 0L40.50 0.0L+40.5-6e1a1 1 0 01-2.5.5") == "M5 0L40.5 0L40.5-60a1 1 0 0 1-2.5 0.5"
    guides = "".join(f'<line id="{k}-{z}" x1="0" x2="9" y1="{y}" y2="{y}"/>' for z, b in (("S", 696), ("M", 1126), ("L", 1556)) for k, y in (("Baseline", b), ("Capline", b - 70.459)))
    def template(glyphs, style=""):
        g = "".join(f'<line id="left-margin-{n}" x1="{100 * i}"/><line id="right-margin-{n}" x1="{100 * i + 90}"/>' for i, n in enumerate(glyphs)); y = {"S": 696, "M": 1126, "L": 1556}
        return f'<svg xmlns="http://www.w3.org/2000/svg" width="3300" height="2200"><style>{style}</style><g><text id="template-version">Template v.5.0</text></g><g>{guides}{g}</g><g id="Symbols">{"".join(f"""<g id="{n}" transform="matrix(1 0 0 1 {100 * i} {y[n[-1]]})">{b}</g>""" for i, (n, b) in enumerate(glyphs.items()))}</g></svg>'.encode()
    t = Template(template({"Regular-M": '<path class="cls-1 SFSymbolsPreviewWireframe" d="M5 0L40.0 0L40-60L5-60Z"/>'}, ".cls-1:x{a:b}.cls-1{b-prop:2;a-prop:1;fill:red}.SFSymbolsPreviewWireframe{stroke:black;stroke-width:0.5}"), "t", .17); g = t.glyphs[4, 2]
    assert g.document() == b'<?xml version="1.0" encoding="UTF-8"?>\n<svg version="1.1" viewBox="0 0 6.035 10.285"><defs><style>.cls-1{a-prop:1;b-prop:2;fill:red;}</style></defs><g id="s" transform="matrix(0.17 0 0 0.17 -0.8075 10.2425)"><path class="cls-1" d="M5 0L40 0L40-60L5-60Z" fill="red" stroke="black" stroke-width="0.085"/></g></svg>\n', g.document()
    assert struct.unpack("<II7fI", t.metrics(g, 17, ()))[:2] == (3, 17)
    shape = lambda b: Template(template({"Regular-M": b}), "t", .17).glyphs[4, 2]; two = '<path d="M10-40L40-20L10-20Z"/><path d="M50-10L60-12L58-30Z"/>'
    for b, want in ((f'<g transform="translate(9 -7) rotate(20)"><g/>{two}</g>', b'"0 0 8.56882 7.6996"><g id="s" transform="matrix(0.17 0 0 0.17 -4.29035 6.99848)">'), (f'<g transform="rotate(20)"><g transform="rotate(10)">{two}</g></g>', b'"0 0 10.3661 9.07059"'), ('<path d="M5 0L40 0L40-60L5-60Z"/><g/>', b'"0 0 6.8 10.2"')): assert want in shape(b).document(), shape(b).document()
    assert b'<path clip-rule="evenodd" d="M5 0L9 9" stroke-linecap="round" opacity="1" stroke="none" color="red" visibility="visible"/>' in shape('<path visibility="visible" stroke="none" stroke-linecap="round" opacity="1" d="M5 0L9 9" color="red" clip-rule="evenodd"/>').document()
    box = lambda x: f'<path d="M0 0L{x} 0L{x}-100L0-100Z"/>'; v = Template(template({"Ultralight-S": box(100), "Regular-S": box(200), "Black-S": box(300)}), "t", .17); _, k, b = v.derive(2); assert v.variable and abs(b[2] - 181.79055) < 1e-9 and k == 1.276
    for bad in ({"Bold-M": box(5)}, {"Regular-S": box(5)}):
        try: Template(template(bad), "t", .17); raise AssertionError("a template without Regular-M")
        except CarError: pass
    print("symbolcar ok")

if __name__ == "__main__": self_test()
