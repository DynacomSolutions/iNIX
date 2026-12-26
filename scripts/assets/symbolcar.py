#!/usr/bin/env python3
"""Symbol image sets (.symbolset): the glyphs of an SF Symbols template and the bitmaps actool draws from them (mo-u65lcr). Python 3 standard library only. unicar.py calls symbolset().

A template holds one drawing for each weight and size ("Regular-M") with guide lines around it. actool writes every drawing as an SVG document of its own (layout 1017, tlv 1018 with its metrics, tlv 1019 with its rendering
modes) and draws the regular weight for old systems: the M glyph at three point sizes, on macOS the L glyph too. A template with only the S glyphs of Ultralight, Regular and Black is a variable one: its M and L glyphs are
interpolated from them. The rules were read from the cars that Apple's actool 25098 wrote for 149 probe templates."""
import collections, math, os, re, struct, sys
import xml.etree.ElementTree as ET
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I does not put the script directory on the path
import svgdraw as S, unicar as U, vectorcar as V, watchcar as W
CarError = W.CarError

WEIGHTS = ("Ultralight", "Thin", "Light", "Regular", "Medium", "Semibold", "Bold", "Heavy", "Black"); SIZES = "SML"; REGULAR = 4; VARIABLE = 1, REGULAR, 9  # a template with small glyphs of these weights is variable
# platform -> (points of the M size, points to the template unit, point sizes of the bitmaps, glyph sizes that get bitmaps)
DRAWN = {"ios": (17, 1, (15, 17, 20), (2,)), "tv": (17, 1, (15, 17, 20), (2,)), "vision": (17, 1, (15, 17, 20), (2,)), "watch": (17, .94634, (17,), (2,)), "mac": (13, 1, (11, 13, 17), (2, 3))}
CAP_HEIGHT = .70459  # of the system font at 1 point
DERIVED = {2: (1.276, .8179054856300354), 3: (1.647, .6302099823951721)}  # size -> (its scale over the S glyph, the way from the Ultralight to the Regular S glyph, in single precision) of a variable template
# The bearings of the glyphs without guides, when a variable template has guides for its three small glyphs (gs12-ios). With u, r, b for the bearings of these: size -> (scale, p, t, b1, c), so that the glyphs of that size have
# u - p(r - u) as Ultralight, u + t(r - u) as Regular and r + b1(b - r) + c(r - u) as Black, and weight -> the way of a glyph between Ultralight and Regular or between Regular and Black. actool takes the c of Black-L itself negative.
SPREAD = {1: (1, 0, 1, 1, 0), 2: (1.276, .0680144, .8179054856300354, .9164054, .0048851), 3: (1.647, .1353466, .6302099823951721, .72627, .0159964)}
WAY = {1: 0, 2: 7 / 31, 3: 2 / 3, 4: 1, 5: .18, 6: .318, 7: .5, 8: .7639789, 9: 1}
DERIVED_MAX = 3000  # units of a template of 100 points: larger interpolated glyphs show the rounding of DERIVED (equal up to 3000 units, s5-ios; other pixels at 20000, s8-ios); a real template has about 150
INTENTS = {None: 0, "automatic": 0, "template": 1, "multicolor": 2, "hierarchical": 3, "palette": 4}
LAYERS = 4  # the version of a template from which on the monochrome classes of its shapes are layers of a variable template
GROUPS = 5  # the version of a template from which on the classes of its groups and its layer tree count
NEWEST = 7  # the newest version that actool 25098 takes, and the only one whose draw data it reads
DRAW_DATA = re.compile("0(?:" + f" {S.NUM}" * 4 + ",?)+ ?")
PREVIEW_STROKE = .5  # the width of the stroke that SF Symbols gives the shapes of a template for its preview
PREVIEW = "SFSymbolsPreview"  # classes that SF Symbols makes for its own display: their rules are applied, their names are not kept
OPEN = "\0"  # stands for the matrix of a glyph in its text
SHAPES = ("path", "rect", "circle", "ellipse", "line", "polyline", "polygon")
NUMERIC = {"x", "y", "width", "height", "cx", "cy", "r", "rx", "ry", "x1", "y1", "x2", "y2"}
KNOWN = """class clip-path clip-rule cx cy d stroke-dasharray stroke-dashoffset fill fill-opacity fill-rule font font-family font-size font-weight fx fy gradientUnits height id stroke-linecap stroke-linejoin stroke-miterlimit offset opacity points
preserveAspectRatio r rx ry stop-color stroke stroke-opacity stroke-width style transform version viewBox width x x1 x2 y y1 y2 mask maskUnits gradientTransform patternTransform stop-opacity filter flood-color flood-opacity dx dy zoomAndPan
spreadMethod type text-anchor color""".split()  # the order in which actool writes the attributes that it knows; the others follow, sorted (gs8-ios)
STYLED = {"clip-path", "clip-rule", "stroke-dasharray", "stroke-dashoffset", "fill", "fill-opacity", "fill-rule", "font", "font-family", "font-size", "font-weight", "stroke-linecap", "stroke-linejoin", "stroke-miterlimit", "opacity", "stop-color", "stroke",
          "stroke-opacity", "stroke-width", "mask", "stop-opacity", "filter", "flood-color", "flood-opacity", "text-anchor", "color", "letter-spacing"}  # the properties of a style that it writes as attributes too (gs8-ios), but for those of the geometry
GEOMETRY = {"cx", "cy", "height", "r", "rx", "ry", "transform", "width", "x", "y"}
RANK = {k: i for i, k in enumerate(KNOWN)}
def ordered(names): return sorted(names, key=lambda k: (RANK.get(k, len(RANK)), k))

def g6(v): return "%g" % v
def plain(v): t = g6(v); return "0" if t == "-0" else t
def name(e): return e.tag.replace(S.SVG, "") if isinstance(e.tag, str) else "#"

def rules(where, root):
    """{(kind, name): {property: value}} of the style sheets; class names may hold a colon ("multicolor-0:tintColor") and are in small letters here, because their letter case does not count (gs8-ios)."""
    out = {}
    for e in root.iter():
        if name(e) != "style": continue
        text = re.sub(r"/\*.*?\*/", "", "".join(e.itertext()), flags=re.S); pos, n = 0, len(text)
        while pos < n:
            i = text.find("{", pos)
            if i < 0:
                if text[pos:].strip(): S.bad(where, "style sheet")
                break
            sels = text[pos:i]
            if "}" in sels: S.bad(where, "style sheet")
            j = text.find("}", i + 1)
            if j < 0: S.bad(where, "style sheet")
            body = text[i + 1:j]; pos = j + 1
            for sel in sels.split(","):
                m = re.fullmatch(r"\s*([.#]?)([\w:.-]+)\s*", sel)
                if not m: S.bad(where, f"style rule '{sel.strip()}'")
                out.setdefault((m[1], m[2].lower() if m[1] == "." else m[2]), {}).update(S.declarations(body))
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

def shown(classes):
    """The text of a class attribute without the classes of the preview."""
    return " ".join(c for c in classes.split(" ") if not c.startswith(PREVIEW))

def drawn(where, tag, attrib):
    """The shapes of an element without its style: a list of svgdraw shapes, whose path is [([start, (points of a segment), ...], closed), ...]."""
    plain = ET.Element(S.SVG + tag, {k: v for k, v in attrib.items() if k not in ("class", "style", "transform", "stroke", "fill", "display", "visibility", "opacity")}); got = S.Group()
    if tag == "line": plain.set("stroke", "black"); plain.set("stroke-width", "1")
    if tag == "path": got.append(S.Shape(S.path_data(where, attrib.get("d") or "", True), None, False, None))
    else: S.walk(where, plain, (1, 0, 0, 1, 0, 0), {**S.DEFAULT}, got, {}, [], 1)
    return got

def stroked(where, st): return S.colour(where, st["stroke"], st["color"]) not in (None, S.UNKNOWN)

def extent(where, tag, attrib, st):
    """The box of a shape's control points, moved out by half its stroke. actool starts the maximum of a polygon at 0, so that one above the baseline reaches down to it."""
    half = S.number(where, st["stroke-width"], "stroke-width") / 2 if stroked(where, st) and S.number(where, attrib.get("opacity", "1"), "opacity", 1.0) else 0  # that of a hidden shape does not count (zf of gs20-ios)
    p = [q for shape in drawn(where, tag, attrib) for sub, _ in shape.path for r in [(sub[0],)] + sub[1:] for q in r]; low = [0.0] if tag in ("polygon", "polyline") else []
    return (min(q[0] for q in p) - half, min(q[1] for q in p) - half, max([q[0] for q in p] + low) + half, max([q[1] for q in p] + low) + half) if p else None

def union(boxes):
    """The box around the boxes. An empty box gives way to the next one, so that an empty group pulls the box to the origin only after a shape."""
    out = None
    for b in boxes:
        if b: out = b if out is None or out[:2] == out[2:] else (min(out[0], b[0]), min(out[1], b[1]), max(out[2], b[2]), max(out[3], b[3]))
    return out

def turned(b, m):
    """The box around a transformed box: actool transforms the box of a shape or a group, not its points."""
    p = [(m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]) for x in b[::2] for y in b[1::2]]; return min(q[0] for q in p), min(q[1] for q in p), max(q[0] for q in p), max(q[1] for q in p)

def monochrome(classes):
    """The numbers of the monochrome layers in a class attribute."""
    return sorted({int(m[1]) for c in (classes or "").split() if (m := re.fullmatch(r"monochrome-(\d+)(:.*)?", c))})

# A shape of a glyph that is filled without its paint. path: [(subpath, closed), ...] in its own units; hull: the same with the control points that count for its box; m: its matrix in the glyph; stroke: the width by which its stroke
# counts for the box; own: does the shape itself state the width?; wide: the stated width, whatever the paint is; layers: its monochrome layers; nested: does it stand in a group of the glyph?; round: is it a shape with arcs?
Outline = collections.namedtuple("Outline", "tag path hull m stroke own wide layers nested round")

class Glyph:
    """One drawing of a template. m: the matrix of its group; origin: the place of the group; box: x0, y0, x1, y1 of its control points, stroke included, in units of the template from the origin; outline: (tag, points of its segments)
    for each shape; margins: (edge, width) of its guide lines or None; kept: the classes whose rules go into its document; more: what stands behind the glyph there."""
    def __init__(s, where, weight, size, group, sheet, factor, kept, around, style, version):
        s.where, s.weight, s.size, s.sheet, s.factor, s.kept, s.more, s.version = where, weight, size, sheet, factor, kept, "", version; s.m = S.mul(around, S.matrix(where, group.get("transform")))
        s.origin, s.classes, s.outline, s.margins, s.arcs = s.m[4:], set(), [], None, False; s.body, box = s.element(group, style, None, True)
        if not box: S.bad(where, f"empty glyph '{WEIGHTS[weight - 1]}-{SIZES[size - 1]}'")
        s.box = turned(box, (*s.m[:4], 0, 0))

    def element(s, e, style, around, top=False):
        """(the text of an element, its box in the space of its parent); its classes are noted. style: the inherited properties; around: the classes of the group around it, which an element without a class attribute gets by name only
        (gs3-ios, gs7-ios); top: this is the glyph's own group, whose matrix is left open in the text."""
        tag = name(e)
        if tag in ("#", "title", "desc", "metadata"): return "", None
        if tag != "g" and tag not in SHAPES: S.bad(s.where, f"element '{tag}' in a symbol")
        at = {k.rsplit("}", 1)[-1]: v for k, v in e.attrib.items()}; own, css = at.pop("class", None), at.pop("style", None); props = {}  # an attribute loses its name space; the last one of a name counts
        for key in [("", tag)] + [(".", c.lower()) for c in (own or "").split()] + [("#", at.get("id"))]: props.update(s.sheet.get(key, {}))
        props.update(S.declarations(css))
        for k in S.UNDRAWN:
            if props.get(k, at.get(k)) not in (None, "none", "normal"): S.bad(s.where, f"{k} in a symbol")
        if any(props.get(k, "none") != "none" for k in GEOMETRY) or "transform" in props: S.bad(s.where, "style of a symbol that moves or sizes a shape")
        at.update({k: v for k, v in props.items() if k in STYLED}); st = {**style, **{k: v for k, v in at.items() if k in S.INHERIT}}; text = around if own is None else shown(own); s.classes |= set() if top else set((text or "").split())
        if tag == "g": parts = [s.element(c, st, text) for c in e]; boxes = [b for _, b in parts if b] or ([] if top else [(0.0, 0.0, 0.0, 0.0)])
        else: boxes = [extent(s.where, tag, at, st)]; s.outline.append((tag, [([len(p) for p in sub[1:]], closed) for shape in drawn(s.where, tag, at) for sub, closed in shape.path]))
        if top: at.update(id="s", transform=OPEN)
        elif at.get("transform"): m = S.matrix(s.where, at["transform"]); boxes = [b and turned(b, m) for b in boxes]
        out = {}
        for k, v in at.items():
            if k == "d": v = path_text(s.where, v); s.arcs |= bool({"A", "a"} & set(v))
            elif k == "points" and tag in ("polygon", "polyline"): v = " ".join(g6(float(x)) for x in re.findall(S.NUM, v))
            elif k in NUMERIC: v = g6(S.number(s.where, v, k))
            elif k == "stroke-width": v = g6(S.number(s.where, v, k) * (s.factor if tag != "g" else 1))  # the stroke width of a group stays as it is
            out[k] = v
        if tag == "g" and s.version < GROUPS: text = own  # the first templates have no classes on groups that count: their text stays as it is, and it does not pass to other groups (v4 of gs10-ios)
        if text is not None: out["class"] = text
        if css: out["style"] = css
        body = "".join(f' {k}="{escape(out[k])}"' for k in ordered(out)); inner = "".join(t for t, _ in parts) if tag == "g" else ""
        return f"<{tag}{body}>{inner}</{tag}>" if inner else f"<{tag}{body}/>", union(boxes)

    def points_size(s, box=None):
        """Width and height in points; the box is measured in the coordinates of the template, which decides the last printed digit."""
        (x, y), (x0, y0, x1, y1) = s.origin, box or s.box; return ((x + x1) - (x + x0)) * s.factor, ((y + y1) - (y + y0)) * s.factor

    def bearings(s):
        """The distances in points from the margin guides of the glyph to its box."""
        return (s.origin[0] + s.box[0] - s.margins[0][0]) * s.factor, (s.margins[1][0] - s.origin[0] - s.box[2]) * s.factor

    def offset(s):
        """The printed translation that moves the box to the origin (135 of 135 glyphs with this order of operations)."""
        return [plain(o * s.factor - (o + u) * s.factor) for o, u in zip(s.origin, s.box)]

    def document(s):
        """The SVG document actool keeps for the glyph."""
        f = s.factor; w, h = s.points_size(); x, y = s.offset(); lines = []
        for c in s.kept: rule = s.sheet[".", c.lower()]; lines.append(f".{c}{{" + "".join(f"{k}:{rule[k]};" for k in ordered(rule)).replace("&", "&amp;").replace("<", "&lt;") + "}")
        style = f"<defs><style>{''.join(lines)}</style></defs>" if lines else ""; m = " ".join(plain(v * f) for v in s.m[:4])
        return (f'<?xml version="1.0" encoding="UTF-8"?>\n<svg version="1.1" viewBox="0 0 {g6(w)} {g6(h)}">{style}{s.body.replace(OPEN, f"matrix({m} {x} {y})", 1)}{s.more}</svg>\n').encode()

    def drawing(s):
        """The document as a svgdraw Group, with its matrix from the units of the template to points. display and visibility do not hide a shape of a symbol (gs13-ios)."""
        doc = ET.fromstring(s.document())
        for e in doc.iter():
            for k in ("display", "visibility"): e.attrib.pop(k, None)
            if "style" in e.attrib: e.set("style", ";".join(f"{k}:{v}" for k, v in S.declarations(e.get("style")).items() if k not in ("display", "visibility")))
        for e in doc.findall("defs"): doc.remove(e)
        doc.attrib = {"width": "1", "height": "1"}; return S.document(ET.tostring(doc), s.where).items

    def outlines(s):
        """([Outline], the matrix from the space of the glyph to points): the shapes in the document of the glyph as a variable template and a layer tree have them, whatever paint, opacity and fill rule they state (gs13-ios to gs20-ios). The
        matrix of the glyph's group and the styles above it are no part of them (s000 and s140 of pubsym-ios)."""
        out = []; own = next(e for e in ET.fromstring(s.document()) if e.tag != "defs")
        if own.tag != "g": S.bad(s.where, "glyph that is no group, in a template with layers")
        def go(group, m, st, nested):
            for e in group:
                tag, at = e.tag, e.attrib; n = S.mul(m, S.matrix(s.where, at.get("transform"))); mine = {**st, **{k: v for k, v in at.items() if k in S.INHERIT}}
                if at.get("clip-path", "none") != "none": S.bad(s.where, "clip path in a symbol")
                if tag == "g": go(e, n, mine, True); continue
                hull = [(sub, closed) for shape in drawn(s.where, tag, at) for sub, closed in shape.path]; path = [(sub, closed) for sub, closed in S.path_data(s.where, at.get("d") or "") if len(sub) > 1] if tag == "path" else hull
                width = S.number(s.where, mine.get("stroke-width", "1"), "stroke-width") / (s.factor if "stroke-width" in at else 1); seen = stroked(s.where, mine) and S.number(s.where, at.get("opacity", "1"), "opacity", 1.0)
                out.append(Outline(tag, path, hull, n, width if seen else 0, "stroke-width" in at, width if "stroke-width" in mine else 0, monochrome(at.get("class")), nested, tag in ("circle", "ellipse") or tag == "rect" and bool({"rx", "ry"} & set(at))))
        go(own, (1, 0, 0, 1, 0, 0), {**{k: v for k, v in S.DEFAULT.items() if k != "stroke-width"}, **{k: v for k, v in own.attrib.items() if k in S.INHERIT}}, False); return out, S.matrix(s.where, own.get("transform"))

def guide(where, e, style, m, empty=None):
    """(left edge, width) of a margin guide, None when there is none; empty: what one without any extent gives. A line counts as half a unit wide; any other shape has the width of its box, stroke included, which can come from the group around it (pub1 of gl-paths-ios)."""
    if e is None: return None
    if name(e) == "line": return min(S.number(where, e.get(k, "0"), k) for k in ("x1", "x2") if k == "x1" or k in e.attrib) + m[4], .5
    got = extent(where, name(e), e.attrib, style(e)); got = got and turned(got, m); return (got[0], got[2] - got[0]) if got else empty

def level(where, e, m):
    """The height of a baseline or a capline: the middle of its box, whatever shape it has and without the stroke (gl-paths-ios); 0 when it has no points (gl-text-ios, gl-nod-ios, gl-noy1-ios), None when there is no such guide."""
    if e is None: return None
    if name(e) == "g": raise CarError(where, f"Symbol image file has guide object {e.get('id')} of the wrong type, it must be a shape")
    box = extent(where, name(e), e.attrib, S.DEFAULT) if name(e) in SHAPES and (name(e) != "line" or {"y1", "y2"} <= set(e.attrib)) else None; box = box and turned(box, m); return (box[1] + box[3]) / 2 if box else 0.0

def escape(v): return v.replace("&", "&amp;").replace("<", "&lt;").replace('"', "&quot;")

class Template:
    """The glyphs and guide lines of a symbol template. points, scale: the point size of the symbols of the platform and how large it draws them. The size of the template itself is the whole number of points at which the system font comes
    closest to its cap height, which is read from the guides of the medium size, whatever glyphs there are (gl-caps-*). Most templates have 100 points, but those of version 3 have 99."""
    def __init__(s, data, where, points, scale=1):
        try: root = ET.fromstring(data)
        except (ET.ParseError, ValueError) as e: raise CarError(where, f"not an SVG document: {e}")
        ids = {}
        for e in root.iter():
            if e.get("id"): ids.setdefault(e.get("id"), e)
        if "Symbols" not in ids: raise CarError(where, "the SVG file is no symbol template: it has no group 'Symbols'")
        sheet = s.sheet = rules(where, root); s.where, s.glyphs = where, {}; m = re.search(r"v\.?\s*(\d+(?:\.\d+)?)", "".join(ids["template-version"].itertext())) if "template-version" in ids else None; s.version = float(m[1]) if m else 0.0
        if s.version > NEWEST: raise CarError(where, f"Template format {m[1]} is newer than the version that this software supports ({NEWEST}.0)")
        if "Regular-M" not in ids and (s.version < 3 or not all(f"{WEIGHTS[w - 1]}-S" in ids for w in VARIABLE)): raise CarError(where, "Symbol image file must have a glyph for Regular weight Medium size")
        above = {c: p for p in root.iter() for c in p}; tree = ids.get("LayerTree") if s.version >= GROUPS else None; mixed = tree is not None and any(name(e) != "g" for e in tree.iter())
        s.tree = tree if tree is not None and len(tree) and not mixed else None; s.blind = len({n for e in tree for n in monochrome(e.get("class"))}) if mixed else 0  # a tree that holds more than groups has layers, but no numbers of subpaths (za and zb of gs24-ios)
        def space(e):
            """The matrix from the space around an element to that of the document, from the groups above it."""
            m = 1, 0, 0, 1, 0, 0
            while (e := above.get(e)) is not None: m = S.mul(S.matrix(where, e.get("transform")), m)
            return m
        s.base, s.cap = {}, {}
        for z in (1, 2, 3):  # every template needs all six lines, whatever glyphs it has (zy-guide-ios)
            for kind, to in (("Baseline", s.base), ("Capline", s.cap)):
                e = ids.get(f"{kind}-{SIZES[z - 1]}"); to[z] = level(where, e, space(e))
                if to[z] is None: raise CarError(where, f"Symbol image file is missing a {'baseline' if to is s.base else 'capline'} guide for {kind}-{SIZES[z - 1]}")
        s.drawn, s.size = points * scale, math.floor((s.base[2] - s.cap[2]) / CAP_HEIGHT + .5)
        if s.size < 1: raise CarError(where, "Symbol image file has too small a point size")
        s.factor = points / s.size * scale
        def worn(e):
            """The classes of an element: its own or, without a class attribute, those of the nearest group that has one."""
            while e is not None and e.get("class") is None: e = above.get(e)
            return shown(e.get("class")).split() if e is not None else []
        used = {c for e in root.iter() if name(e) != "g" or s.version >= GROUPS for c in worn(e)} | {"defaults"}
        kept = sorted({c.lower(): c for c in sorted(used) if (".", c.lower()) in sheet}.values())  # the document of a glyph keeps the rules of all classes that the template uses, whether on glyphs, guides or notes (gl-classes-ios), one for two spellings
        def style(e):
            """The inherited properties of an element: from the groups around it, the style sheet and its own attributes."""
            rule = {k: v for key in [("", name(e)), *((".", c.lower()) for c in (e.get("class") or "").split()), ("#", e.get("id"))] for k, v in sheet.get(key, {}).items()}
            return {**(style(above[e]) if e in above else S.DEFAULT), **{k: v for k, v in {**e.attrib, **rule, **S.declarations(e.get("style"))}.items() if k in S.INHERIT}}
        for w, weight in enumerate(WEIGHTS, 1):
            for z, size in enumerate(SIZES, 1):
                if (e := ids.get(f"{weight}-{size}")) is not None: s.glyphs[w, z] = g = Glyph(where, w, z, e, sheet, s.factor, kept, space(e), style(above[e]), s.version); g.worn = set(g.classes); g.more = s.attachment(g, ids.get(f"{weight}-{size}-draw-attachment-data")) + s.layers(g, ids.get("LayerTree"))
        edge = lambda e: guide(where, e, style, space(e), (0.0, 0.0) if s.version < 2 else None); own = lambda n: tuple(edge(ids.get(f"{k}-margin-{n}") if n != "Regular-M" or f"{k}-margin-{n}" in ids else ids.get(f"{k}-margin")) for k in ("left", "right"))  # a template of version 2 has one pair of guides, for Regular-M
        for (w, z), g in s.glyphs.items(): g.margins = own(n if s.version >= 2 or {f"left-margin-{n}", f"right-margin-{n}"} <= set(ids) else "Regular-M") if (n := f"{WEIGHTS[w - 1]}-{SIZES[z - 1]}") else None  # the first templates have one pair of guides for all glyphs that have none of their own (gs4-ios)
        small = [s.glyphs[w, 1] for w in VARIABLE if (w, 1) in s.glyphs]; three = [g.outline for g in small]  # glyphs with one number of shapes have to have the same points; others are not compared (gs1-ios)
        s.variable = s.version >= 3 and len(three) == 3 and (len(set(map(len, three))) > 1 or three[0] == three[1] == three[2]) and not any(tag in ("polygon", "polyline") for o in three for tag, _ in o)  # polygons have no points to mix (zm of gs20-ios)
        if s.version >= 2:
            s.fixed = next((g for z in ((1, 2) if s.variable else (2, 1)) if (g := s.glyphs.get((REGULAR, z))) and None not in g.margins), None)  # a variable template takes the small glyph first (fe of gs12-ios)
            if not s.fixed: raise CarError(where, "Symbol image file is missing margin guides: interpolatable margins on Ultralight-S, Regular-S, and Black-S, or fixed margins on Regular-M or Regular-S are required")
        s.spread = small if s.variable and all(None not in g.margins for g in small) else None
        s.guessed = bool(s.spread) and any(None in g.margins for g in s.glyphs.values())
    def attachment(s, g, e):
        """The places where the drawing of a glyph starts, for templates of version 7: "0" and four numbers for each place, the last two its x and y, which the document has in points. actool leaves out data in any other form (gs9-ios, gs11-ios)."""
        data = (e.get("data-d") or "") if e is not None and s.version == NEWEST else ""
        if not DRAW_DATA.fullmatch(data): return ""
        n = [float(v) for v in re.findall(S.NUM, data)[1:]]; x, y = (o + u for o, u in zip(g.origin, g.box)); return '<g id="da" data-d="0' + "".join(f" {a:f} {b:f} {(u - x) * s.factor:f} {(v - y) * s.factor:f}" for a, b, u, v in zip(*[iter(n)] * 4)) + '"/>'
    def layers(s, g, tree):
        """The layer tree of the template behind a glyph; its classes count for the glyph. actool leaves out an empty one and one that holds anything but groups (gs2-ios, gs7-ios)."""
        if tree is None or s.version < GROUPS: return ""
        groups = all(name(e) == "g" for e in tree.iter()); text = g.element(tree, S.DEFAULT, None)[0] if groups else g.classes.update(c for e in tree.iter() for c in shown(e.get("class") or "").split()); return text if groups and len(tree) else ""

    def metrics(s, g, unit, sizes):
        """TLV 1018: the kind of template, the point size, the depth under the baseline, the cap height, the template's version, the margins and the point sizes of the bitmaps drawn from the glyph."""
        f = g.factor; x, y = g.origin; default = s.drawn * 70 / 1024
        if s.version < 2: left, right = (m[1] * f if None not in g.margins and m[1] else default for m in g.margins)  # the first templates give a margin as the width of its guide
        elif None not in g.margins: left, right = g.bearings()
        elif not s.spread: left, right = s.fixed.bearings()  # a glyph without guides has the bearings of the fixed one
        else:
            k, p, t, b1, c = SPREAD[g.size]; left, right = ((lo + (mid - lo) * WAY[g.weight] if g.weight <= REGULAR else mid + (hi - mid) * WAY[g.weight]) * k for u, r, b in zip(*(q.bearings() for q in s.spread))
                                                            for lo, mid, hi in [(u - p * (r - u), u + t * (r - u), r + b1 * (b - r) + (-c if (g.weight, g.size) == (9, 3) else c) * (r - u))]); default *= k
        return struct.pack("<II7fI", 7 if s.variable else 3, unit, (y + g.box[3] - s.base[g.size]) * f, (s.base[g.size] - s.cap[g.size]) * f, s.version, left, default, right, default, len(sizes)) + b"".join(struct.pack("<II", i, p) for i, p in enumerate(sizes))

    def derive(s, z):
        """([Outline], their matrix to points, (width, height) in points) of the glyph of size z that a variable template does not have: every point lies at the same place between the one of Ultralight-S and the one of Regular-S. Points and stroke
        widths of the shapes get the scale of the size, but not the matrices inside the glyph and the stroke widths of its groups (gs20-ios). The group of the glyph has the matrix of that of Regular-S. The box is that of the new points and not a mix of two boxes (s049 of pubsym-ios). It
        is worked out in units of the template at the place of the glyph, which decides about the last pixel row when a side comes to whole pixels (gl-nox1-ios, gl-caps-ios, gl-pt12-ios)."""
        k, t = DERIVED[z]; f = s.factor; mix = lambda p, q: p + (q - p) * t; out, boxes = [], []; (low, _), (reg, _) = (s.glyphs[w, 1].outlines() for w in (1, REGULAR)); form = lambda path: [([len(v) for v in sub[1:]], closed) for sub, closed in path]
        def between(p, q, u=1): return [([tuple(mix(a * u, b * u) for a, b in zip(m[0], n[0]))] + [tuple(tuple(mix(a * u, b * u) for a, b in zip(x, y)) for x, y in zip(v, w)) for v, w in zip(m[1:], n[1:])], closed) for (m, closed), (n, _) in zip(p, q)]
        if len(low) != len(reg) or any(form(p.path) != form(q.path) or form(p.hull) != form(q.hull) for p, q in zip(low, reg)): raise CarError(s.where, "the Ultralight-S and Regular-S glyphs do not have the same points")
        for p, q in zip(low, reg):
            m = tuple(mix(a, b) * (k * f if i < 4 else f) for i, (a, b) in enumerate(zip(p.m, q.m))); half = mix(p.stroke, q.stroke) / 2 * (k if q.own else 1)
            pts = [v for sub, _ in between(p.hull, q.hull, k) for seg in [(sub[0],)] + sub[1:] for v in seg]; low0 = [0.0] if q.tag in ("polygon", "polyline") else []; out.append(q._replace(path=between(p.path, q.path), m=m))
            if pts: boxes.append(turned((min(v[0] for v in pts) - half, min(v[1] for v in pts) - half, max([v[0] for v in pts] + low0) + half, max([v[1] for v in pts] + low0) + half), tuple(mix(a, b) for a, b in zip(p.m, q.m))))
        g = s.glyphs[REGULAR, 1]; x0, y0, x1, y1 = box = turned(union(boxes), (*g.m[:4], 0, 0)); return out, (*g.m[:4], -x0 * f, -y0 * f), g.points_size(box)

    def coats(s, g, shapes):
        """The layers in which a glyph is drawn, the back one first. (does it clear what is behind it?, opacity, [(does this part erase?, [(shape, subpath), ...]), ...]): it fills these subpaths with black. None: it draws the document,
        whatever opacity it has. A layer tree decides for every template: its layers with numbers of subpaths fill these, the others draw the document (gs15-ios, gs19-ios, gs24-ios). Without a tree, the document is drawn once for each
        monochrome class of the shapes; only in a variable template do these classes make layers of shapes, and there a shape in a group is in none (gs14-ios, gs18-ios)."""
        if s.blind and s.variable: S.bad(s.where, "layer tree with other elements than groups in a variable template")
        document = [None] * max(1, s.blind or len({n for c in g.worn for n in monochrome(c)} if s.version >= LAYERS else ()))
        if not s.variable and s.tree is None: return document
        every = [(i, j) for i, h in enumerate(shapes) for j in range(len(h.path))]; rule = lambda c: s.sheet.get((".", c.lower()), {}); found = {}
        def numbered(e, kind):
            """[(does the part erase?, its subpaths)] from the classes of an element whose rules have numbers; a number that no subpath has says nothing."""
            return [(rule(c).get("-sfsymbols-fill-action") == "erase", [every[int(n[0])] for v in rule(c)["-sfsymbols-indices"].split() if (n := re.match(r"\d+", v)) and int(n[0]) < len(every)]) for c in (e.get("class") or "").split() if c.startswith(kind) and "-sfsymbols-indices" in rule(c)]
        if s.tree is not None:
            for e in s.tree:
                for n in monochrome(e.get("class")): found.setdefault(n, []).extend([p for k in e for p in numbered(k, "shapeGroupLayer-")] or [(False, p) for _, p in numbered(e, "monochrome-")])
            if not found and not any(numbered(e, "") for e in s.tree): return document
        elif not (s.version >= LAYERS and any(map(monochrome, g.worn))): return [(False, 1.0, [(False, every)])]
        else:
            for i, h in enumerate(shapes):
                if h.wide > PREVIEW_STROKE and h.layers and not h.nested: S.bad(s.where, f"stroke width {g6(h.wide)} in a layer of a variable template")  # actool then draws the stroke of the whole layer (ua to um of gs23-ios)
                for n in () if h.nested else h.layers: found.setdefault(n, [(False, [])])[0][1].extend(p for p in every if p[0] == i)
        return [(rule(f"monochrome-{n}").get("-sfsymbols-clear-behind") == "true", max(0.0, min(1.0, S.number(s.where, rule(f"monochrome-{n}").get("opacity", "1"), "opacity", 1.0))), parts) if parts else None for n, parts in sorted(found.items())]

def fill(page, coat, shapes, m, per, height):
    """Fills one layer from Template.coats() on a page. m: the matrix of the glyph to points, per: pixels to the point, height: that of the glyph in points."""
    keep, (clears, opacity, parts) = V.MUL, coat; a = keep[V.up(255 * opacity)]
    def pixels(picks):
        """Some subpaths in pixels."""
        subs = []
        for i, h_ in enumerate(shapes):
            path = [h_.path[j] for k, j in picks if k == i]
            if path: subs += V.V.transform(V.V.transform([sub for sub, _ in path], S.mul(m, h_.m)), (per, 0, 0, -per, 0, height * per))
        return subs
    made = [(erases, subs) for erases, picks in parts if (subs := pixels(picks))]; layer, exact = V.V.coverage(None, page.w, page.h, parts=made) if made else ({}, True); page.exact &= exact  # the parts make one path (xk of gs14-ios)
    for y, line in layer.items():
        for c in range(4):
            row = page.rows[y][c::4]
            if c < 3 and not any(row): continue
            for x, k in enumerate(line):
                if k: row[x] = min(255, a[k] * (c == 3) + keep[255 - (k if clears else a[k])][row[x]])  # a layer that clears takes the place of what is behind it, also when it is translucent (yb of gs18-ios)
            page.rows[y][c::4] = row

def symbolset(car, folder, name_):
    """One symbol set: the vector glyphs go to the car, the bitmaps to car.bitmaps."""
    c = U.contents(folder); props = c.get("properties") or {}; plat = car.plat
    if set(props) - {"symbol-rendering-intent", "localizable", "on-demand-resource-tags"}: U.refuse(folder, f"symbol set property {sorted(props)}")
    if props.get("symbol-rendering-intent") not in list(INTENTS): U.refuse(folder, f"rendering intent {props['symbol-rendering-intent']!r}")
    plain = lambda e: all(a.get("appearance") == "luminosity" and a.get("value") in ("light", "dark") for a in e.get("appearances") or [])  # symbol sets have slots for idioms, light, dark and the language direction only; a scale says nothing
    done = U.assign(car, folder, [{k: v for k, v in e.items() if k != "scale"} for e in U.filed(folder, c.get("symbols"), ".symbolset") if plain(e)], "symbol set", frozenset({"language-direction"}))
    if not done or car.again(".symbolset", name_): return
    ident = car.facet(name_, U.GLYPH, after=((U.TARGET, 5),)); before = len(car.bitmaps)
    for k, e in done:
        with S.reading(os.path.join(folder, e["filename"])): one_file(car, folder, e["filename"], {**{a: v for a, v in k.items() if v}, U.TARGET: 5, U.IDENT: ident, U.ELEM: 85}, props)
    if len(car.bitmaps) > before: car.facets[name_][U.PART] = U.IMAGE  # a set without bitmaps is found by its glyphs (Corners of u-symbollayers-ios)

def one_file(car, folder, fn, base, props):
    """The glyphs of one template. base: the key attributes they share."""
    plat = car.plat; path = os.path.join(folder, fn); unit, scale, points, sizes = DRAWN[plat.name]; t = Template(U.read(folder, fn), path, unit, scale); use = {}  # bitmap size -> the glyph it is drawn from
    for z in sizes:
        if (REGULAR, z) in t.glyphs: use[z] = t.glyphs[REGULAR, z]
        elif t.variable: use[z] = t.glyphs[REGULAR, 1]
    if t.guessed or any(g.arcs for g in t.glyphs.values()): car.inexact.add(path)  # the last digit of a stored measure can differ (s004 of pubsym-ios, b4 and b6 of s9-ios)
    for (w, z), g in sorted(t.glyphs.items()):
        data = g.document(); packed = W.lzfse_pack(data); small = len(packed) < len(data); body = packed if small else data; bits = sum(b for b, k in ((1, "multicolor-"), (2, "hierarchical-")) if any(c.startswith(k) for c in g.classes))
        tl = W.tlv(1004, struct.pack("<If", 0, 1.0)) + W.tlv(1006, struct.pack("<I", 1)) + W.tlv(1018, t.metrics(g, unit, points if g in use.values() else ())) + W.tlv(1019, struct.pack("<III", 1, INTENTS[props.get("symbol-rendering-intent")], bits))
        key = {**base, U.PART: U.GLYPH, U.SCALE: 1, U.GLYPH_W: w, U.GLYPH_S: z}; car.add(key, U.csi(1017, fn, 4, 0, 0, 100, b" GVS", tl, b"DWAR" + struct.pack("<II", int(small), len(body)) + body)); car.note(key)
    for z, g in use.items():
        made, shapes, place, items = g.size != z, [], None, None
        if made: shapes, place, size = t.derive(z)
        elif t.variable or t.tree is not None: shapes, place = g.outlines()
        coats = t.coats(g, shapes)
        if made and None in coats: S.bad(path, "layer tree without numbers in a variable template that has no glyph for Regular weight Medium size")
        if made and any(h.round for h in shapes): car.inexact.add(path)  # its height can differ by a pixel (vs of gs22-ios)
        if made and max(abs(v) for q in (1, REGULAR) for v in t.glyphs[q, 1].box) * 100 / t.size > DERIVED_MAX: car.inexact.add(path)
        width, height = size if made else g.points_size()
        if not width or not height: S.bad(path, f"glyph {'without width' if height else 'without height'}")
        if min(width, height) < 100 / t.size: coats = []  # a glyph that is under one point wide or high in a template of 100 points has empty bitmaps (m1000 of gl-caps-ios)
        for s in plat.vector_scales:
            for i, p in enumerate(points):
                per = p / unit * s; w, h = S.sized(path, math.ceil(width * per), math.ceil(height * per))
                page = V.Page(w, h, (width * per, height * per))  # the document is cut to its box, the subpaths of a layer are not
                for coat in coats:
                    if coat: fill(page, coat, shapes, place, per, height)
                    else: items = items or g.drawing(); V.draw(items, page, (per, 0, 0, -per, 0, height * per), per)
                rows, fmt = V.stored(page)
                if not page.exact: car.inexact.add(path)
                key = {**base, U.PART: U.IMAGE, U.SCALE: s, U.GLYPH_W: REGULAR, U.GLYPH_S: z, **({U.DIM2: i} if i else {})}; car.note(key); car.bitmaps.append(U.Bmp(key, fn, 4, w, h, rows, fmt, layout=0))

def self_test():
    assert path_text("t", "M 5,0 40,0 40,-60 5,-60 z M50 -10 l40 0 -20 -40 z") == "M5 0 40 0 40-60 5-60zM50-10l40 0-20-40z" and path_text("t", "M5 0L40.50 0.0L+40.5-6e1a1 1 0 01-2.5.5") == "M5 0L40.5 0L40.5-60a1 1 0 0 1-2.5 0.5"
    guides = "".join(f'<line id="{k}-{z}" x1="0" x2="9" y1="{y}" y2="{y}"/>' for z, b in (("S", 696), ("M", 1126), ("L", 1556)) for k, y in (("Baseline", b), ("Capline", b - 70.459)))
    def template(glyphs, style=""):
        g = "".join(f'<line id="left-margin-{n}" x1="{100 * i}"/><line id="right-margin-{n}" x1="{100 * i + 90}"/>' for i, n in enumerate(glyphs)); y = {"S": 696, "M": 1126, "L": 1556}
        return f'<svg xmlns="http://www.w3.org/2000/svg" width="3300" height="2200"><style>{style}</style><g><text id="template-version">Template v.5.0</text></g><g>{guides}{g}</g><g id="Symbols">{"".join(f"""<g id="{n}" transform="matrix(1 0 0 1 {100 * i} {y[n[-1]]})">{b}</g>""" for i, (n, b) in enumerate(glyphs.items()))}</g></svg>'.encode()
    t = Template(template({"Regular-M": '<path class="cls-1 SFSymbolsPreviewWireframe" d="M5 0L40.0 0L40-60L5-60Z"/>'}, ".cls-1:x{a:b}.cls-1{b-prop:2;a-prop:1;fill:red}.SFSymbolsPreviewWireframe{stroke:black;stroke-width:0.5}"), "t", 17); g = t.glyphs[4, 2]
    assert g.document() == b'<?xml version="1.0" encoding="UTF-8"?>\n<svg version="1.1" viewBox="0 0 6.035 10.285"><defs><style>.cls-1{fill:red;a-prop:1;b-prop:2;}</style></defs><g id="s" transform="matrix(0.17 0 0 0.17 -0.8075 10.2425)"><path class="cls-1" d="M5 0L40 0L40-60L5-60Z" fill="red" stroke="black" stroke-width="0.085"/></g></svg>\n', g.document()
    assert struct.unpack("<II7fI", t.metrics(g, 17, ()))[:2] == (3, 17)
    shape = lambda b: Template(template({"Regular-M": b}), "t", 17).glyphs[4, 2]; two = '<path d="M10-40L40-20L10-20Z"/><path d="M50-10L60-12L58-30Z"/>'
    for b, want in ((f'<g transform="translate(9 -7) rotate(20)"><g/>{two}</g>', b'"0 0 8.56882 7.6996"><g id="s" transform="matrix(0.17 0 0 0.17 -4.29035 6.99848)">'), (f'<g transform="rotate(20)"><g transform="rotate(10)">{two}</g></g>', b'"0 0 10.3661 9.07059"'), ('<path d="M5 0L40 0L40-60L5-60Z"/><g/>', b'"0 0 6.8 10.2"')): assert want in shape(b).document(), shape(b).document()
    assert b'<path clip-rule="evenodd" d="M5 0L9 9" stroke-linecap="round" opacity="1" stroke="none" color="red" visibility="visible"/>' in shape('<path visibility="visible" stroke="none" stroke-linecap="round" opacity="1" d="M5 0L9 9" color="red" clip-rule="evenodd"/>').document()
    box = lambda x: f'<path d="M0 0L{x} 0L{x}-100L0-100Z"/>'; v = Template(template({"Ultralight-S": box(100), "Regular-S": box(200), "Black-S": box(300)}), "t", 17); _, _, b = v.derive(2); assert v.variable and abs(b[0] / (.17 * 1.276) - 181.7905486) < 1e-7
    tie = template({n: f'<path d="M8 {-60 - i}h{70 + i}v50h{-70 - i}z"/>' for i, n in enumerate(("Ultralight-S", "Regular-S", "Black-S"))})  # its M glyph has a height of whole pixels, and the place of the glyph decides about one more (gl-caps-ios, gl-nox1-ios, gl-pt12-ios)
    for cap, y, per, want in ((1056, 696, 3, 30), (1056, 146, 3, 29), (1117.5449, 696, 4, 320)): got = math.ceil(Template(tie.replace(b"1055.541", str(cap).encode()).replace(b" 696)", f" {y})".encode()), "t", 15).derive(2)[2][1] * per); assert got == want, (cap, y, got)
    assert not DRAW_DATA.fullmatch("0" + " 100" * 40 + " x") and DRAW_DATA.fullmatch("0 100 1 2.5 -3")
    assert b".a{font-family:'A &amp; B';}" in Template(template({"Regular-M": '<path class="a" d="M5 0L9 9"/>'}, ".a{font-family:'A &amp; B'}"), "t", 17).glyphs[4, 2].document()
    e = ET.fromstring('<line x1="0" x2="9" y1="7" y2="7" stroke-width="0"/>'); assert level("t", e, (1, 0, 0, 1, 0, 0)) == 7
    for bad in ({"Bold-M": box(5)}, {"Regular-S": box(5)}):
        try: Template(template(bad), "t", 17); raise AssertionError("a template without Regular-M")
        except CarError: pass
    print("symbolcar ok")

if __name__ == "__main__": self_test()
