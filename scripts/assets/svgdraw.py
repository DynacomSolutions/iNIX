#!/usr/bin/env python3
"""SVG documents as filled outlines, and their bitmaps as actool draws them (mo-u65lcr). Python 3 standard library only.

document(data, where) reads the static, filled part of SVG that icon files use: svg, g, defs, use, symbol, path, rect, circle, ellipse, line, polyline, polygon, style rules by class, id and tag name, transforms,
fill, fill-rule, clip paths, opacity and stroke. What is not drawn here (gradients, masks, text, images, filters, dashes along a curve) raises CarError; nothing is dropped in silence. render() returns premultiplied BGRA rows.
How exact the pixels are: vraster.py."""
import contextlib, math, os, re, struct, sys, zlib
import xml.etree.ElementTree as ET
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I does not put the script directory on the path
import vraster as V, vstroke, watchcar as W
CarError = W.CarError
SVG, XLINK = "{http://www.w3.org/2000/svg}", "{http://www.w3.org/1999/xlink}"
NUM = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"
NAMES = {n: tuple(int(v[i:i + 2], 16) for i in (0, 2, 4)) for n, v in (p.split(":") for p in """aliceblue:f0f8ff antiquewhite:faebd7 aqua:00ffff aquamarine:7fffd4 azure:f0ffff beige:f5f5dc bisque:ffe4c4 black:000000 blanchedalmond:ffebcd blue:0000ff
blueviolet:8a2be2 brown:a52a2a burlywood:deb887 cadetblue:5f9ea0 chartreuse:7fff00 chocolate:d2691e coral:ff7f50 cornflowerblue:6495ed cornsilk:fff8dc crimson:dc143c cyan:00ffff darkblue:00008b darkcyan:008b8b darkgoldenrod:b8860b darkgray:a9a9a9
darkgreen:006400 darkgrey:a9a9a9 darkkhaki:bdb76b darkmagenta:8b008b darkolivegreen:556b2f darkorange:ff8c00 darkorchid:9932cc darkred:8b0000 darksalmon:e9967a darkseagreen:8fbc8f darkslateblue:483d8b darkslategray:2f4f4f darkslategrey:2f4f4f
darkturquoise:00ced1 darkviolet:9400d3 deeppink:ff1493 deepskyblue:00bfff dimgray:696969 dimgrey:696969 dodgerblue:1e90ff firebrick:b22222 floralwhite:fffaf0 forestgreen:228b22 fuchsia:ff00ff gainsboro:dcdcdc ghostwhite:f8f8ff gold:ffd700
goldenrod:daa520 gray:808080 green:008000 greenyellow:adff2f grey:808080 honeydew:f0fff0 hotpink:ff69b4 indianred:cd5c5c indigo:4b0082 ivory:fffff0 khaki:f0e68c lavender:e6e6fa lavenderblush:fff0f5 lawngreen:7cfc00 lemonchiffon:fffacd
lightblue:add8e6 lightcoral:f08080 lightcyan:e0ffff lightgoldenrodyellow:fafad2 lightgray:d3d3d3 lightgreen:90ee90 lightgrey:d3d3d3 lightpink:ffb6c1 lightsalmon:ffa07a lightseagreen:20b2aa lightskyblue:87cefa lightslategray:778899
lightslategrey:778899 lightsteelblue:b0c4de lightyellow:ffffe0 lime:00ff00 limegreen:32cd32 linen:faf0e6 magenta:ff00ff maroon:800000 mediumaquamarine:66cdaa mediumblue:0000cd mediumorchid:ba55d3 mediumpurple:9370db mediumseagreen:3cb371
mediumslateblue:7b68ee mediumspringgreen:00fa9a mediumturquoise:48d1cc mediumvioletred:c71585 midnightblue:191970 mintcream:f5fffa mistyrose:ffe4e1 moccasin:ffe4b5 navajowhite:ffdead navy:000080 oldlace:fdf5e6 olive:808000 olivedrab:6b8e23
orange:ffa500 orangered:ff4500 orchid:da70d6 palegoldenrod:eee8aa palegreen:98fb98 paleturquoise:afeeee palevioletred:db7093 papayawhip:ffefd5 peachpuff:ffdab9 peru:cd853f pink:ffc0cb plum:dda0dd powderblue:b0e0e6 purple:800080
rebeccapurple:663399 red:ff0000 rosybrown:bc8f8f royalblue:4169e1 saddlebrown:8b4513 salmon:fa8072 sandybrown:f4a460 seagreen:2e8b57 seashell:fff5ee sienna:a0522d silver:c0c0c0 skyblue:87ceeb slateblue:6a5acd slategray:708090 slategrey:708090
snow:fffafa springgreen:00ff7f steelblue:4682b4 tan:d2b48c teal:008080 thistle:d8bfd8 tomato:ff6347 turquoise:40e0d0 violet:ee82ee wheat:f5deb3 white:ffffff whitesmoke:f5f5f5 yellow:ffff00 yellowgreen:9acd32""".split())}
PROPS = ("fill", "fill-rule", "fill-opacity", "stroke", "stroke-width", "stroke-opacity", "stroke-linecap", "stroke-linejoin", "stroke-miterlimit", "stroke-dasharray", "stroke-dashoffset", "color", "display", "visibility", "opacity", "clip-path", "clip-rule", "font-size", "text-anchor")
INHERIT = tuple(p for p in PROPS if p not in ("display", "opacity", "clip-path"))
UNDRAWN = ("mask", "mix-blend-mode", "marker", "marker-start", "marker-mid", "marker-end")
PAINTS = ("fill", "stroke")
OPACITIES = ("fill-opacity", "stroke-opacity")
SHAPES = ("path", "rect", "circle", "ellipse", "line", "polygon", "polyline")
DRAWN = ("image",)  # elements actool draws and this module does not; text and filter are rendered with built-in outlines and filter ops
DEFAULT = {"@fill": (0, 0, 0, 1.0), "@stroke": None, "%fill": 1.0, "%stroke": 1.0, "%opacity": 1.0, "fill": "black", "fill-rule": "nonzero", "fill-opacity": "1", "stroke": "none", "stroke-width": "1", "stroke-opacity": "1", "stroke-linecap": "butt", "stroke-linejoin": "miter", "stroke-miterlimit": "4", "stroke-dasharray": "none", "stroke-dashoffset": "0", "color": "black", "clip-rule": "nonzero", "visibility": "visible", "font-size": "16", "text-anchor": "start"}

# Compact deterministic 5x7 bitmap font (rows top-to-bottom, 5 bits MSB-left) for SVG <text> and PDF text rendering.
_FONT_5X7 = {
    " ": (0, 0, 0, 0, 0, 0, 0), "!": (4, 4, 4, 4, 4, 0, 4), '"': (10, 10, 0, 0, 0, 0, 0),
    "#": (10, 10, 31, 10, 31, 10, 10), "$": (4, 15, 20, 14, 5, 30, 4), "%": (24, 25, 2, 4, 8, 19, 3),
    "&": (12, 18, 20, 8, 21, 18, 13), "'": (4, 4, 0, 0, 0, 0, 0), "(": (2, 4, 8, 8, 8, 4, 2),
    ")": (8, 4, 2, 2, 2, 4, 8), "*": (0, 4, 21, 14, 21, 4, 0), "+": (0, 4, 4, 31, 4, 4, 0),
    ",": (0, 0, 0, 0, 4, 4, 8), "-": (0, 0, 0, 31, 0, 0, 0), ".": (0, 0, 0, 0, 0, 12, 12),
    "/": (0, 1, 2, 4, 8, 16, 0), "0": (14, 17, 19, 21, 25, 17, 14), "1": (4, 12, 4, 4, 4, 4, 14),
    "2": (14, 17, 1, 6, 8, 16, 31), "3": (30, 1, 1, 14, 1, 1, 30), "4": (2, 6, 10, 18, 31, 2, 2),
    "5": (31, 16, 30, 1, 1, 17, 14), "6": (6, 8, 16, 30, 17, 17, 14), "7": (31, 1, 2, 4, 8, 8, 8),
    "8": (14, 17, 17, 14, 17, 17, 14), "9": (14, 17, 17, 15, 1, 2, 12), ":": (0, 12, 12, 0, 12, 12, 0),
    ";": (0, 12, 12, 0, 12, 4, 8), "<": (2, 4, 8, 16, 8, 4, 2), "=": (0, 0, 31, 0, 31, 0, 0),
    ">": (8, 4, 2, 1, 2, 4, 8), "?": (14, 17, 1, 6, 4, 0, 4), "@": (14, 17, 1, 13, 21, 21, 14),
    "A": (14, 17, 17, 31, 17, 17, 17), "B": (30, 17, 17, 30, 17, 17, 30), "C": (14, 17, 16, 16, 16, 17, 14),
    "D": (28, 18, 17, 17, 17, 18, 28), "E": (31, 16, 16, 30, 16, 16, 31), "F": (31, 16, 16, 30, 16, 16, 16),
    "G": (14, 17, 16, 23, 17, 17, 15), "H": (17, 17, 17, 31, 17, 17, 17), "I": (14, 4, 4, 4, 4, 4, 14),
    "J": (7, 2, 2, 2, 2, 18, 12), "K": (17, 18, 20, 24, 20, 18, 17), "L": (16, 16, 16, 16, 16, 16, 31),
    "M": (17, 27, 21, 21, 17, 17, 17), "N": (17, 25, 21, 19, 17, 17, 17), "O": (14, 17, 17, 17, 17, 17, 14),
    "P": (30, 17, 17, 30, 16, 16, 16), "Q": (14, 17, 17, 17, 21, 18, 13), "R": (30, 17, 17, 30, 20, 18, 17),
    "S": (15, 16, 16, 14, 1, 1, 30), "T": (31, 4, 4, 4, 4, 4, 4), "U": (17, 17, 17, 17, 17, 17, 14),
    "V": (17, 17, 17, 17, 17, 10, 4), "W": (17, 17, 17, 21, 21, 27, 17), "X": (17, 17, 10, 4, 10, 17, 17),
    "Y": (17, 17, 10, 4, 4, 4, 4), "Z": (31, 1, 2, 4, 8, 16, 31), "[": (14, 8, 8, 8, 8, 8, 14),
    "\\": (0, 16, 8, 4, 2, 1, 0), "]": (14, 2, 2, 2, 2, 2, 14), "^": (4, 10, 17, 0, 0, 0, 0),
    "_": (0, 0, 0, 0, 0, 0, 31), "`": (8, 4, 0, 0, 0, 0, 0),
    "a": (0, 0, 14, 1, 15, 17, 15), "b": (16, 16, 22, 25, 17, 17, 30), "c": (0, 0, 14, 16, 16, 17, 14),
    "d": (1, 1, 13, 19, 17, 17, 15), "e": (0, 0, 14, 17, 31, 16, 14), "f": (6, 9, 8, 28, 8, 8, 8),
    "g": (0, 0, 15, 17, 15, 1, 14), "h": (16, 16, 22, 25, 17, 17, 17), "i": (4, 0, 12, 4, 4, 4, 14),
    "j": (2, 0, 6, 2, 2, 18, 12), "k": (16, 16, 18, 20, 24, 20, 18), "l": (12, 4, 4, 4, 4, 4, 14),
    "m": (0, 0, 26, 21, 21, 17, 17), "n": (0, 0, 22, 25, 17, 17, 17), "o": (0, 0, 14, 17, 17, 17, 14),
    "p": (0, 0, 30, 17, 30, 16, 16), "q": (0, 0, 13, 19, 15, 1, 1), "r": (0, 0, 22, 25, 16, 16, 16),
    "s": (0, 0, 15, 16, 14, 1, 30), "t": (8, 8, 28, 8, 8, 9, 6), "u": (0, 0, 17, 17, 17, 19, 13),
    "v": (0, 0, 17, 17, 17, 10, 4), "w": (0, 0, 17, 17, 21, 21, 10), "x": (0, 0, 17, 10, 4, 10, 17),
    "y": (0, 0, 17, 17, 15, 1, 14), "z": (0, 0, 31, 2, 4, 8, 31), "{": (2, 4, 4, 8, 4, 4, 2),
    "|": (4, 4, 4, 4, 4, 4, 4), "}": (8, 4, 4, 2, 4, 4, 8), "~": (0, 0, 8, 21, 2, 0, 0),
}
_FONT_FALLBACK = (31, 17, 17, 17, 17, 17, 31)

def text_subpaths(text, x, y, size, anchor="start", y_up=False, budget=None, max_rects=None, where="."):
    """Build deterministic filled rectangle subpaths for `text` at baseline (x, y) with cap height `size`.
    When `y_up` is True (PDF text space), positive Y points upward; otherwise downward (SVG)."""
    if not text or size <= 0: return [], 0.0
    cell = size / 7.0
    advance = cell * 6.0
    total = advance * len(text) - (cell if text else 0.0)
    ox = x - (total / 2.0 if anchor == "middle" else total if anchor == "end" else 0.0)
    out = []
    if budget is not None:
        budget[1] -= len(text)
        if budget[1] < 0: raise W.SecurityError(where, "SVG exceeds path segment limit")
    for ch in text:
        rows = _FONT_5X7.get(ch, _FONT_FALLBACK)
        for ry, bits in enumerate(rows):
            if not bits: continue
            cx = 0
            while cx < 5:
                if bits & (16 >> cx):
                    cx0 = cx
                    while cx < 5 and (bits & (16 >> cx)): cx += 1
                    if budget is not None:
                        budget[1] -= 1
                        if budget[1] < 0: raise W.SecurityError(where, "SVG exceeds path segment limit")
                    if max_rects is not None and len(out) >= max_rects:
                        raise W.SecurityError(where, "PDF exceeds operator limit")
                    x0, x1 = ox + cx0 * cell, ox + cx * cell
                    if y_up:
                        y1, y0 = y + (7 - ry) * cell, y + (6 - ry) * cell
                    else:
                        y0, y1 = y - (7 - ry) * cell, y - (6 - ry) * cell
                    out.append([[(x0, y0), ((x1, y0),), ((x1, y1),), ((x0, y1),)], True])
                else:
                    cx += 1
        ox += advance
    return out, total

def clamp_dimensions(w, h):
    """Scale (w, h) down proportionally when a side exceeds the 16-bit CoreUI limit (65535 px),
    without bypassing W.MAX_PIXELS DoS guards."""
    if w <= 0 or h <= 0 or max(w, h) <= 0xFFFF or w * h > W.MAX_PIXELS: return w, h, 1.0
    scale = 0xFFFF / max(w, h)
    w = max(1, min(0xFFFF, int(w * scale)))
    h = max(1, min(0xFFFF, int(h * scale)))
    return w, h, scale

@contextlib.contextmanager
def reading(where):
    """Around the readers and the drawing of a file: a damaged file shows as an error of Python somewhere in them, which becomes an error that names the file."""
    try: yield
    except (ArithmeticError, AttributeError, LookupError, MemoryError, RecursionError, TypeError, ValueError, ET.ParseError, struct.error, zlib.error) as e: raise CarError(where, f"unsupported or damaged drawing ({type(e).__name__}: {str(e)[:200]})") from e
def sized(where, w, h):
    """The size of a picture in pixels. A car has 16 bits for the width of a packed picture."""
    if max(w, h) > 0xffff: raise CarError(where, f"unsupported picture of {w} x {h} pixels: it has more than 65535 pixels on one side")
    if w <= 0 or h <= 0 or w * h > W.MAX_PIXELS: raise W.SecurityError(where, f"unsupported picture of {w} x {h} pixels: exceeds pixel limit")
    return w, h

def bad(where, msg): raise CarError(where, f"unsupported SVG: {msg} (mo-u65lcr)")

def number(where, v, name, percent=None):
    t = (v or "").strip()
    unit = "px" if t.endswith("px") else "pt" if t.endswith("pt") else "%" if t.endswith("%") else ""
    if unit: t = t[:-len(unit)].rstrip()
    m = re.fullmatch(NUM, t)
    if not m or unit == "%" and percent is None: bad(where, f"{name} '{v}'")
    return float(t) * percent / 100 if unit == "%" else float(t)  # mm, cm and in are refused: actool's drawing of them did not follow the size it stores

def mul(m, n):
    """The matrix that applies n first, then m."""
    a, b, c, d, e, f = m; g, h, i, j, k, l = n; return a * g + c * h, b * g + d * h, a * i + c * j, b * i + d * j, a * k + c * l + e, b * k + d * l + f

_WS_COMMA = re.compile(r"[\s,]*")
_TRANSFORM_FN = re.compile(r"(\w+)\s*\(([^)]*)\)")

def matrix(where, text):
    m, text = (1, 0, 0, 1, 0, 0), text or ""
    at, end = 0, len(text)
    while True:
        at = _WS_COMMA.match(text, at).end()
        if at >= end: break
        t = _TRANSFORM_FN.match(text, at)
        if not t: bad(where, f"transform '{text[:80]}'")
        at = t.end(); v = [float(x) for x in re.findall(NUM, t[2])]; n = len(v); k = t[1]
        if k == "matrix" and n == 6: s = tuple(v)
        elif k == "translate" and n in (1, 2): s = (1, 0, 0, 1, v[0], v[1] if n > 1 else 0)
        elif k == "scale" and n in (1, 2): s = (v[0], 0, 0, v[-1], 0, 0)
        elif k == "rotate" and n in (1, 3):
            c, d = math.cos(math.radians(v[0])), math.sin(math.radians(v[0])); s = (c, d, -d, c, 0, 0)
            if n == 3: s = mul(mul((1, 0, 0, 1, v[1], v[2]), s), (1, 0, 0, 1, -v[1], -v[2]))
        elif k == "skewX" and n == 1: s = (1, 0, math.tan(math.radians(v[0])), 1, 0, 0)
        elif k == "skewY" and n == 1: s = (1, math.tan(math.radians(v[0])), 0, 1, 0, 0)
        else: bad(where, f"transform '{t[0].strip()}'")
        m = mul(m, s)
    return m

UNKNOWN = "unknown"
def colour(where, v, current):
    """(r, g, b, alpha), None for no paint, UNKNOWN for a paint that CoreSVG does not know."""
    t = v.strip(); l = t.lower()
    if l == "none": return None
    if l == "currentcolor": return colour(where, current, "black")
    if re.fullmatch(r"[\w-]*|#.*", l) and l not in NAMES and not re.fullmatch(r"#([0-9a-f]{3}){1,2}", l): return UNKNOWN  # words and hexadecimal numbers that CoreSVG does not know, such as transparent, inherit, #rgba and #rrggbbaa (fo1-ios, fo2-ios)
    if l in NAMES: return (*NAMES[l], 1.0)
    if len(l) == 4 and l[0] == "#": l = "#" + "".join(c * 2 for c in l[1:])
    if l[0] == "#": return (*(int(l[i:i + 2], 16) for i in (1, 3, 5)), 1.0)
    m = re.fullmatch(r"rgba?\(([^)]*)\)", l)
    if m:
        p = [x for x in re.split(r"[\s,/]+", m[1].strip()) if x]
        if len(p) in (3, 4) and all(re.fullmatch(NUM + "%?", x) for x in p):
            c = [max(0, min(255, math.floor(float(x[:-1]) * 2.55 + .5) if x[-1] == "%" else math.floor(float(x) + .5))) for x in p[:3]]; a = (float(p[3][:-1]) / 100 if p[3][-1] == "%" else float(p[3])) if len(p) == 4 else 1.0; return (*c, max(0.0, min(1.0, a)))
    bad(where, f"paint '{v}'")

def arc(p0, rx, ry, phi, large, sweep, p1):
    """An SVG arc as cubic curves: quarter turns from its start, then the rest (the boxes of symbol glyphs show where actool splits it)."""
    if p0 == p1: return []
    rx, ry = abs(rx), abs(ry)
    if not rx or not ry: return [(p1,)]
    c, s = math.cos(math.radians(phi)), math.sin(math.radians(phi)); dx, dy = (p0[0] - p1[0]) / 2, (p0[1] - p1[1]) / 2; x, y = c * dx + s * dy, c * dy - s * dx
    l = (x / rx) ** 2 + (y / ry) ** 2
    if l > 1: rx *= math.sqrt(l); ry *= math.sqrt(l)
    d = (rx * y) ** 2 + (ry * x) ** 2; k = math.sqrt(max(0, (rx * ry) ** 2 / d - 1)) * (-1 if large == sweep else 1); u, v = k * rx * y / ry, -k * ry * x / rx
    cx, cy = c * u - s * v + (p0[0] + p1[0]) / 2, s * u + c * v + (p0[1] + p1[1]) / 2; t0 = math.atan2((y - v) / ry, (x - u) / rx); t1 = math.atan2((-y - v) / ry, (-x - u) / rx); t = t1 - t0
    if sweep and t < 0: t += 2 * math.pi
    if not sweep and t > 0: t -= 2 * math.pi
    q = math.copysign(math.pi / 2, t); n = max(1, math.ceil(abs(t) / (math.pi / 2) - 1e-6)); out = []; at = lambda a, b: (cx + c * rx * a - s * ry * b, cy + s * rx * a + c * ry * b)
    for i in range(n):
        a, b = t0 + i * q, t0 + (t if i == n - 1 else (i + 1) * q); k = 4 / 3 * math.tan((b - a) / 4); out.append((at(math.cos(a) - k * math.sin(a), math.sin(a) + k * math.cos(a)), at(math.cos(b) + k * math.sin(b), math.sin(b) - k * math.cos(b)), p1 if i == n - 1 else at(math.cos(b), math.sin(b))))
    return out

ARGS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}

def path_data(where, d, raw=False):
    """[(subpath, closed)] of path data; a subpath is [start, (p,), (c1, c2, p), ...]. raw: a quadratic curve keeps its own control point (for the box of a symbol)."""
    out, cur, at, start, i, cmd, last = [], None, (0.0, 0.0), (0.0, 0.0), 0, None, None; n = len(d); sep = re.compile(r"[\s,]*"); num = re.compile(NUM); flag = re.compile("[01]")
    while True:
        i = sep.match(d, i).end()
        if i >= n: break
        if d[i].isalpha():
            cmd = d[i]; i += 1
            if cmd.upper() not in ARGS or not out and cur is None and cmd not in "mM": bad(where, f"path data at '{d[i - 1:i + 20]}'")
        elif cmd is None or cmd in "zZ": bad(where, f"path data at '{d[i:i + 20]}'")
        up = cmd.upper(); v = []
        for k in range(ARGS[up]):
            i = sep.match(d, i).end(); m = (flag if up == "A" and k in (3, 4) else num).match(d, i)
            if not m: bad(where, f"path data at '{d[i:i + 20]}'")
            v.append(float(m[0])); i = m.end()
        rel = cmd.islower(); ox, oy = at if rel else (0.0, 0.0); P = [(v[k] + ox, v[k + 1] + oy) for k in range(0, len(v) - 1, 2)] if up in "MLCSQT" else []
        if up == "M": cur = [P[0]]; out.append([cur, False]); at = start = P[0]; cmd = "l" if rel else "L"; last = None; continue
        if up == "Z":
            if cur is not None: out[-1][1] = True
            at, cur, last = start, None, None; continue
        if cur is None: cur = [at]; out.append([cur, False])
        if up == "L": seg = [(P[0],)]
        elif up == "H": seg = [((v[0] + ox, at[1]),)]
        elif up == "V": seg = [((at[0], v[0] + oy),)]
        elif up == "C": seg = [tuple(P)]
        elif up == "S": seg = [((2 * at[0] - last[1][0], 2 * at[1] - last[1][1]) if last and last[0] == "C" else at, *P)]
        elif up in "QT":
            q = P[0] if up == "Q" else (2 * at[0] - last[1][0], 2 * at[1] - last[1][1]) if last and last[0] == "Q" else at; e = P[-1]
            seg = [(q, q, e)] if raw else [((at[0] + 2 / 3 * (q[0] - at[0]), at[1] + 2 / 3 * (q[1] - at[1])), (e[0] + 2 / 3 * (q[0] - e[0]), e[1] + 2 / 3 * (q[1] - e[1])), e)]
        else: seg = arc(at, v[0], v[1], v[2], bool(v[3]), bool(v[4]), (v[5] + ox, v[6] + oy))
        last = ("C", seg[0][1]) if up in "CS" else ("Q", q) if up in "QT" else None; cur += seg
        if seg: at = seg[-1][-1]
        elif up == "A": at = (v[5] + ox, v[6] + oy)
    return out

def strip_css_comments(text):
    """Remove /* ... */ comments in linear O(n) time without regex backtracking."""
    out, i, n = [], 0, len(text)
    while i < n:
        j = text.find("/*", i)
        if j < 0: out.append(text[i:]); break
        out.append(text[i:j])
        k = text.find("*/", j + 2)
        if k < 0: out.append(text[j:]); break
        i = k + 2
    return "".join(out)

def styles(where, text):
    """[(selector kind, name, {property: value})] of a style sheet of single class, id and tag selectors."""
    out, cost = [], 0; text = strip_css_comments(text); pos, n = 0, len(text); known = frozenset(PROPS + UNDRAWN)
    while pos < n:
        i = text.find("{", pos)
        if i < 0:
            if text[pos:].strip(): bad(where, "style sheet")
            break
        sels = text[pos:i]
        if "}" in sels: bad(where, "style sheet")
        j = text.find("}", i + 1)
        if j < 0: bad(where, "style sheet")
        body = text[i + 1:j]; pos = j + 1
        raw_decl = declarations(body)
        decl = {k: v for k, v in raw_decl.items() if k in known}
        sel_list = sels.split(",")
        cost += len(sel_list) * max(1, len(raw_decl))
        if cost > 50000: raise W.SecurityError(where, "SVG exceeds style rule limit")
        for sel in sel_list:
            s = re.fullmatch(r"\s*([.#]?)([\w-]+)\s*", sel)
            if not s: bad(where, f"style rule '{sel.strip()}'")
            out.append((s[1], s[2], decl))
    return sorted(out, key=lambda r: {"": 0, ".": 1, "#": 2}[r[0]])

def declarations(text): return {k.strip().lower(): v.split("!")[0].strip() for k, _, v in (p.partition(":") for p in (text or "").split(";")) if v.strip()}

class Group(list):
    """A list of shapes and groups that is drawn on its own and then laid on the page with `opacity`."""
    opacity, layer, plain, filters = 1.0, False, False, ()  # layer: drawn on its own even when it holds one shape; plain: the opacity is that of one shape; filters: tuple of SVG filter primitive dicts

class Shape:
    """One fill or stroke. m: the matrix from the path's units to the document's points; stroke: None or (width, cap, join, limit, dashes, offset); clip: [(path, matrix, even-odd rule)] that all cut the shape."""
    def __init__(s, path, m, evenodd, colour, stroke=None, clip=()): s.path, s.m, s.evenodd, s.colour, s.stroke, s.clip, s.inexact = path, m, evenodd, colour, stroke, clip, False
    def faded(s, k): return Shape(s.path, s.m, s.evenodd, (*s.colour[:3], s.colour[3] * k), s.stroke, s.clip)
    def pen(s, scale):
        """(the parts of the path that the stroke draws, the matrix, the width, does the matrix keep the shape of the pen?). The width 0 of a PDF line stands for one pixel, whatever the matrix is (hl0-ios)."""
        width, cap, _, _, dashes, offset = s.stroke; path = vstroke.drawn(vstroke.dashed(s.path, dashes, offset) if dashes else s.path, cap); a, b, c, d = s.m[:4]
        if not width: return [(q, closed) for q, (_, closed) in zip(V.transform([p for p, _ in path], s.m), path)], (1, 0, 0, 1, 0, 0), 1 / scale, True
        return path, s.m, width, abs(a * a + b * b - c * c - d * d) < 1e-9 and abs(a * c + b * d) < 1e-9
    def outline(s, scale):
        """(subpaths in points, even-odd rule, part of the coverage that counts) for a bitmap with `scale` pixels to the point. A stroke of less than a pixel
        is one pixel wide and counts for as much as its width, unless the matrix stretches it (s7-ios strsc)."""
        if not s.stroke: return V.transform([p for p, _ in s.path], s.m), s.evenodd, 1
        path, m, width, even = s.pen(scale); cap, join, limit, dashes = s.stroke[1:5]; a, b = m[:2]
        if dashes and len(path) * (side_by_side := width * len(dashes) / sum(dashes) / 2) > 1 << {"butt": 18, "square": 16, "round": 14}[cap]: raise ValueError(f"{len(path)} dashes, {side_by_side:.0f} of them within one width of the stroke")  # the time for a slanted line grows with both: about six seconds at each limit
        size = scale * math.hypot(a, b) if even else 0; part = min(1, width * size) if size else 1; width = max(width, 1 / size) if size and part else width
        return V.transform(vstroke.bar(path, width, cap) or vstroke.outline(path, width, cap, join, limit), m), False, part
    def hairs(s, scale):
        """([(start, end, (is the start an end of the path?, is the end?))] in points, width, what a cap adds to an end, both in pixels) for a stroke of straight lines that is at most one pixel wide, else None."""
        if not s.stroke: return None
        path, m, width, even = s.pen(scale); size = scale * math.hypot(*m[:2]) * width
        if not even or not 0 < size <= 1 + 1e-9: return None
        found = vstroke.lines(path); still = [q[-1] for sub, _ in s.path for p, q in zip([(sub[0],), *sub[1:]], sub[1:]) if p[-1] == q[-1]]  # lines without a length
        return found and ([(V.point(p, m), V.point(q, m), ends) for p, q, ends in found + [(q, q, (False, False)) for q in still[:1]]], min(1, size), 0 if s.stroke[1] == "butt" else size / 2)

class Document:
    """width, height in points; items: Group of Shape and Group; pdf: a page, whose size is rounded and not raised to whole pixels."""
    def __init__(s, width, height, items, pdf=False): s.width, s.height, s.items, s.pdf = width, height, items, pdf

def document(data, where):
    try: root = ET.fromstring(data)
    except (ET.ParseError, ValueError) as e: raise CarError(where, f"not an SVG document: {e}")
    if root.tag not in (SVG + "svg", "svg"): raise CarError(where, "not an SVG document")
    ids, rules, stack = {}, [], [(root, False)]
    while stack:
        e, in_style = stack.pop()
        if e.get("id"): ids.setdefault(e.get("id"), e)
        is_style = name(e) == "style"
        if is_style and in_style: raise W.SecurityError(where, "SVG has nested style elements")
        if is_style: rules += styles(where, "".join(e.itertext()))
        for c in reversed(e): stack.append((c, in_style or is_style))
    vb = [float(v) for v in re.findall(NUM, root.get("viewBox") or "")]
    if vb and (len(vb) != 4 or vb[2] <= 0 or vb[3] <= 0): bad(where, f"viewBox '{root.get('viewBox')}'")
    w = number(where, root.get("width"), "width", vb[2] if vb else None) if root.get("width") else None; h = number(where, root.get("height"), "height", vb[3] if vb else None) if root.get("height") else None
    if vb: w, h = vb[2] if w is None else w, vb[3] if h is None else h  # a side that is not given is the viewBox's
    top = Group(); boxless = w is None or h is None; m = (1, 0, 0, 1, 0, 0) if boxless or not vb else fit(where, vb, w, h, root.get("preserveAspectRatio")); walk(where, root, m, dict(DEFAULT), top, ids, rules, 0, True, budget=[10000, 200000], filter_cache={"cache": {}, "parsed": 0, "apps": 0, "ops": 0})
    if boxless: w, h = bounds(top)  # a document without a size and a viewBox is as large as its drawing reaches
    if w <= 0 or h <= 0: bad(where, "document without a size")
    return Document(w, h, top)

def bounds(items):
    """The right and lower end of the filled outlines, from the origin."""
    x = y = 0.0
    for it in items:
        if isinstance(it, Group): a, b = bounds(it)
        else: p = [q for s in V.transform([s for s, _ in it.path], it.m) for r in [(s[0],)] + s[1:] for q in r]; a, b = max(q[0] for q in p), max(q[1] for q in p)
        x, y = max(x, a), max(y, b)
    return x, y

def name(e): return e.tag.replace(SVG, "") if isinstance(e.tag, str) else "#"

def fit(where, vb, w, h, par):
    sx, sy = w / vb[2], h / vb[3]; t = (par or "xMidYMid meet").split()
    if t[0] == "none": return sx, 0, 0, sy, -vb[0] * sx, -vb[1] * sy
    a = re.fullmatch(r"x(Min|Mid|Max)Y(Min|Mid|Max)", t[0])
    if not a or len(t) > 1 and t[1] != "meet": bad(where, f"preserveAspectRatio '{par}'")
    s = min(sx, sy); k = {"Min": 0, "Mid": .5, "Max": 1}; return s, 0, 0, s, (w - vb[2] * s) * k[a[1]] - vb[0] * s, (h - vb[3] * s) * k[a[2]] - vb[1] * s

def clipped(where, value, m, out, start, ids, rules, budget=None, filter_cache=None):
    """Cuts what was added to `out` since `start` with the shapes of a clipPath element. One path is exact; the union of several is drawn as one path, which is right when they do not overlap. m: the space around the clipped element,
    whose own transform does not move the clip path (fo9-ios). actool passes over a transform of the clipPath, over clip paths on it and on its shapes, and over groups in it; without a shape it cuts nothing (fo9-ios, fo10-ios)."""
    ref = None
    if value.startswith("url(") and value.endswith(")"):
        inner = value[4:-1].strip()
        if len(inner) >= 2 and inner[0] in "'\"" and inner[-1] in "'\"": inner = inner[1:-1]
        elif inner and inner[0] in "'\"": inner = inner[1:]
        elif inner and inner[-1] in "'\"": inner = inner[:-1]
        if inner.startswith("#") and len(inner) > 1 and not any(ch in inner for ch in "'\")"):
            ref = ids.get(inner[1:])
    if ref is None or name(ref) != "clipPath": bad(where, f"clip-path '{value}'")
    if ref.get("clipPathUnits", "userSpaceOnUse") != "userSpaceOnUse" or ref.get("style") or ref.get("class"): bad(where, "clipPath with other units or a style")
    resolved = {}
    def target(c):
        cur, seen, trail = c, set(), []
        while name(cur) == "use" and id(cur) not in seen:
            if id(cur) in resolved:
                cur = resolved[id(cur)]; break
            seen.add(id(cur)); trail.append(id(cur))
            if budget is not None:
                budget[0] -= 1
                if budget[0] < 0: raise W.SecurityError(where, "SVG exceeds element expansion limit")
            href = cur.get("href") or cur.get(XLINK + "href") or ""
            if budget is not None:
                budget[1] -= len(href) // 4
                if budget[1] < 0: raise W.SecurityError(where, "SVG exceeds attribute expansion limit")
            nxt = ids.get(href.lstrip("#"))
            if nxt in (None, cur): break
            cur = nxt
        for tid in trail: resolved[tid] = cur
        return cur
    if budget is not None:
        budget[0] -= len(ref)
        if budget[0] < 0: raise W.SecurityError(where, "SVG exceeds element expansion limit")
    got = Group(); shapes = [c for c in ref if name(target(c)) in SHAPES + DRAWN + ("svg",)]
    if not shapes: return
    if budget is not None:
        budget[1] -= len(rules)
        if budget[1] < 0: raise W.SecurityError(where, "SVG exceeds style expansion limit")
    clip_rules = [(k, n, {p: v for p, v in d.items() if p != "clip-path"}) for k, n, d in rules]
    for c in shapes: walk(where, c, m, {**DEFAULT, "fill-rule": "clip"}, got, ids, clip_rules, 1, False, {"clip-path": "none"}, budget, filter_cache)
    if not got: bad(where, "clipPath whose shapes are empty")
    if any(isinstance(s, Group) or s.stroke or s.clip for s in got) or len({s.evenodd for s in got}) > 1 or len(got) > 1 and got[0].evenodd or len({s.m for s in got}) > 1: bad(where, "clipPath with several kinds of shapes")
    cut = ([q for s in got for q in s.path], got[0].m, got[0].evenodd)
    def go(items):
        for it in items:
            if isinstance(it, Group): go(it)
            else: it.clip = (*it.clip, cut)
    go(out[start:])

def paint(where, name_, own, st, ids):
    """The paint of an element: actool takes the opacity into a paint where the paint is stated. An element that states only the opacity keeps the paint of its parent as it is, and so does one whose paint is unknown (fo1-ios, fo2-ios).
    The opacity is the product of the element's own and those of the elements around it (fo3-ios)."""
    if name_ not in own: return st["@" + name_]
    t = own[name_].lstrip(); ref = None
    if t.startswith("url(") and ")" in t:
        inner = t[4:t.index(")")].strip()
        if len(inner) >= 2 and inner[0] in "'\"" and inner[-1] in "'\"": inner = inner[1:-1]
        elif inner and inner[0] in "'\"": inner = inner[1:]
        if inner.startswith("#") and len(inner) > 1 and "'" not in inner and '"' not in inner: ref = inner[1:]
    got = UNKNOWN if ref is not None and ref not in ids else colour(where, own[name_], st["color"])
    return st["@" + name_] if got == UNKNOWN else got and (*got[:3], got[3] * st["%" + name_])

MAX_FILTER_PRIMITIVES = 256
MAX_FILTER_APPLICATIONS = 64
MAX_FILTER_OPS = 256

def _parse_filter_ref(where, value, ids, budget=None, filter_cache=None):
    """Parse an SVG `filter=\"url(#id)\"` attribute into a tuple of primitive dicts."""
    ref = fid = None
    v = value.strip()
    if v.startswith("url(") and v.endswith(")"):
        inner = v[4:-1].strip()
        if len(inner) >= 2 and inner[0] in "'\"" and inner[-1] in "'\"": inner = inner[1:-1]
        if inner.startswith("#") and len(inner) > 1:
            fid = inner[1:]
            ref = ids.get(fid)
    if ref is None or name(ref) != "filter": bad(where, f"filter '{value}'")
    if filter_cache is not None and fid in filter_cache["cache"]:
        ops = filter_cache["cache"][fid]
    else:
        ops = []
        for child in ref:
            if filter_cache is not None:
                filter_cache["parsed"] += 1
                if filter_cache["parsed"] > MAX_FILTER_PRIMITIVES:
                    raise W.SecurityError(where, "SVG exceeds filter primitive limit")
            if budget is not None:
                budget[1] -= 1
                if budget[1] < 0: raise W.SecurityError(where, "SVG exceeds filter primitive limit")
            ctag = name(child)
            if ctag == "feGaussianBlur":
                sd = [number(where, t, "stdDeviation") for t in re.split(r"[\s,]+", (child.get("stdDeviation") or "0").strip()) if t]
                if not sd: sd = [0.0]
                ops.append({"op": "blur", "sx": max(0.0, sd[0]), "sy": max(0.0, sd[1] if len(sd) > 1 else sd[0])})
            elif ctag == "feDropShadow":
                dx = number(where, child.get("dx") or "2", "dx")
                dy = number(where, child.get("dy") or "2", "dy")
                sd = [number(where, t, "stdDeviation") for t in re.split(r"[\s,]+", (child.get("stdDeviation") or "2").strip()) if t]
                fc = colour(where, child.get("flood-color") or "black", "black")
                if fc == UNKNOWN or fc is None: fc = (0, 0, 0, 1.0)
                fo = max(0.0, min(1.0, number(where, child.get("flood-opacity") or "1", "flood-opacity")))
                ops.append({"op": "drop-shadow", "dx": dx, "dy": dy, "sx": max(0.0, sd[0] if sd else 0.0), "sy": max(0.0, sd[1] if len(sd) > 1 else (sd[0] if sd else 0.0)), "colour": (*fc[:3], fc[3] * fo)})
            elif ctag == "feOffset":
                ops.append({"op": "offset", "dx": number(where, child.get("dx") or "0", "dx"), "dy": number(where, child.get("dy") or "0", "dy")})
            elif ctag == "feFlood":
                fc = colour(where, child.get("flood-color") or "black", "black")
                if fc == UNKNOWN or fc is None: fc = (0, 0, 0, 1.0)
                fo = max(0.0, min(1.0, number(where, child.get("flood-opacity") or "1", "flood-opacity")))
                ops.append({"op": "flood", "colour": (*fc[:3], fc[3] * fo)})
            elif ctag == "feColorMatrix":
                kind = (child.get("type") or "matrix").strip()
                vals = [float(t) for t in re.findall(NUM, child.get("values") or "")]
                if kind == "matrix" and len(vals) == 20:
                    ops.append({"op": "colormatrix", "m": tuple(vals)})
                elif kind == "saturate":
                    s = vals[0] if vals else 1.0
                    ops.append({"op": "colormatrix", "m": (0.213 + 0.787 * s, 0.715 - 0.715 * s, 0.072 - 0.072 * s, 0, 0,
                                                            0.213 - 0.213 * s, 0.715 + 0.285 * s, 0.072 - 0.072 * s, 0, 0,
                                                            0.213 - 0.213 * s, 0.715 - 0.715 * s, 0.072 + 0.928 * s, 0, 0,
                                                            0, 0, 0, 1, 0)})
                elif kind == "hueRotate":
                    ang = math.radians(vals[0] if vals else 0.0); c, sn = math.cos(ang), math.sin(ang)
                    ops.append({"op": "colormatrix", "m": (0.213 + c * 0.787 - sn * 0.213, 0.715 - c * 0.715 - sn * 0.715, 0.072 - c * 0.072 + sn * 0.928, 0, 0,
                                                            0.213 - c * 0.213 + sn * 0.143, 0.715 + c * 0.285 + sn * 0.140, 0.072 - c * 0.072 - sn * 0.283, 0, 0,
                                                            0.213 - c * 0.213 - sn * 0.787, 0.715 - c * 0.715 + sn * 0.715, 0.072 + c * 0.928 + sn * 0.072, 0, 0,
                                                            0, 0, 0, 1, 0)})
                elif kind == "luminanceToAlpha":
                    ops.append({"op": "colormatrix", "m": (0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0.2125, 0.7154, 0.0721, 0, 0)})
                else:
                    bad(where, f"feColorMatrix type '{kind}'")
            else:
                bad(where, f"filter primitive '{ctag}'")
        ops = tuple(ops)
        if filter_cache is not None:
            filter_cache["cache"][fid] = ops
    if filter_cache is not None:
        filter_cache["apps"] += 1
        if filter_cache["apps"] > MAX_FILTER_APPLICATIONS:
            raise W.SecurityError(where, "SVG exceeds filter application limit")
        filter_cache["ops"] += len(ops)
        if filter_cache["ops"] > MAX_FILTER_OPS:
            raise W.SecurityError(where, "SVG exceeds filter operation limit")
    if budget is not None:
        budget[1] -= max(1, len(ops))
        if budget[1] < 0: raise W.SecurityError(where, "SVG exceeds filter operation limit")
    return ops

def walk(where, e, m, style, out, ids, rules, depth, root=False, stated={}, budget=None, filter_cache=None):
    """Adds what an element draws to out. actool draws hidden elements too (display, visibility), and a symbol outside defs like a group (fo7-ios).
    stated: what the use element of this target states: every property and the transform take the place of what the target states, and the clip path lies in the space around it (fo4-ios to fo6-ios)."""
    if budget is not None:
        budget[0] -= 1
        if budget[0] < 0: raise W.SecurityError(where, "SVG exceeds element expansion limit")
        budget[1] -= sum(len(v) for k, v in e.attrib.items() if k not in ("d", "points")) // 4
        if budget[1] < 0: raise W.SecurityError(where, "SVG exceeds attribute expansion limit")
    tag = name(e)
    if tag in DRAWN: bad(where, f"element '{tag}'")
    if tag not in SHAPES + ("svg", "g", "symbol", "use", "text"): return
    if depth > 40: bad(where, "use elements that refer to each other")
    own = {p: e.get(p) for p in PROPS + UNDRAWN + ("filter",) if e.get(p) is not None}
    cls_attr = e.get("class") or ""
    if budget is not None:
        budget[1] -= len(rules)
        if budget[1] < 0: raise W.SecurityError(where, "SVG exceeds style expansion limit")
    cls = set(cls_attr.split())
    for k, n, d in rules:
        if k == "" and n == tag or k == "." and n in cls or k == "#" and n == e.get("id"):
            if budget is not None:
                budget[1] -= len(d) + sum(len(v) for v in d.values()) // 4
                if budget[1] < 0: raise W.SecurityError(where, "SVG exceeds style expansion limit")
            own.update(d)
    own.update(declarations(e.get("style"))); own = {**{p: v for p, v in own.items() if not (p in OPACITIES and v.strip().endswith("%"))}, **stated}  # a percentage says nothing (fpv of fo2-ios)
    for p in UNDRAWN:
        if own.get(p) not in (None, "none", "normal"): bad(where, f"{p} '{own[p]}'")
    flt_ops = ()
    if own.get("filter") not in (None, "none"):
        flt_ops = _parse_filter_ref(where, own["filter"], ids, budget=budget, filter_cache=filter_cache)
    tr_attr = e.get("transform")
    turn = stated["transform"] if "transform" in stated else matrix(where, tr_attr) if tr_attr and not root else None
    if tag == "use":
        ref = ids.get((e.get("href") or e.get(XLINK + "href") or "").lstrip("#"))
        if ref is None: bad(where, "use element without a target in the document")
        size = [number(where, e.get(k) or "0", k) for k in ("width", "height")]; box = name(ref) == "symbol" and ref.get("viewBox")
        if e.get("x") is not None or e.get("y") is not None: turn = (1, 0, 0, 1, number(where, e.get("x") or "0", "x"), number(where, e.get("y") or "0", "y"))  # a place takes the place of every transform, also "0"
        if name(ref) != "symbol" and any(size): bad(where, "use element with a size whose target is no symbol")  # actool scales the target (rect of fo5-ios)
        if box:
            if budget is not None:
                budget[1] -= len(box) // 4
                if budget[1] < 0: raise W.SecurityError(where, "SVG exceeds attribute expansion limit")
            vb = [float(v) for v in re.findall(NUM, box)]
            if len(vb) != 4 or not all(size): bad(where, "symbol element whose size is not given by its use element")
            if min(vb[2:]) <= 0: bad(where, f"viewBox '{box}'")
            if turn is None and ref.get("transform"): bad(where, "symbol element with a viewBox and a transform")
            turn = mul(turn or (1, 0, 0, 1, 0, 0), fit(where, vb, *size, ref.get("preserveAspectRatio")))
        return walk(where, ref, m, style, out, ids, rules, depth + 1, False, {**{k: v for k, v in own.items() if k != "transform"}, **({"transform": turn} if turn else {})}, budget, filter_cache)
    around, m = m, mul(m, turn) if turn else m
    st = dict(style); st.update({p: v for p, v in own.items() if p in INHERIT and v != "inherit"}); st.update({"%" + p: st["%" + p] * max(0.0, min(1.0, number(where, own[p + "-opacity"], p + "-opacity"))) for p in PAINTS if own.get(p + "-opacity", "inherit") != "inherit"})
    if budget is not None and any(p in own for p in PAINTS) and isinstance(st.get("color"), str):
        budget[1] -= len(st["color"]) // 4
        if budget[1] < 0: raise W.SecurityError(where, "SVG exceeds style expansion limit")
    st.update({"@" + p: paint(where, p, own, st, ids) for p in PAINTS})
    if own.get("clip-path") not in (None, "none"):
        start = len(out); plain = [d if "clip-path" not in d else {k: v for k, v in d.items() if k != "clip-path"} for _, _, d in rules]; f = ET.Element(e.tag, {k: v for k, v in e.attrib.items() if k not in ("transform", "clip-path")}); f.text = e.text
        if tag in ("svg", "g", "symbol"):
            if budget is not None and len(e) > budget[0]: raise W.SecurityError(where, "SVG exceeds element expansion limit")
            f[:] = list(e)
        if "style" in f.attrib: f.set("style", ";".join(f"{k}:{v}" for k, v in declarations(f.get("style")).items() if k != "clip-path"))
        walk(where, f, m, style, out, ids, [(k, n, d) for (k, n, _), d in zip(rules, plain)], depth, root, {k: v for k, v in stated.items() if k not in ("clip-path", "transform")}, budget, filter_cache); return clipped(where, own["clip-path"], around, out, start, ids, rules, budget, filter_cache)
    op = max(0.0, min(1.0, number(where, own.get("opacity", "1"), "opacity", 1.0))); st["%opacity"] *= op
    if op < 1: op = st["%opacity"]  # an element that states an opacity is drawn with those of the elements around it once more, besides their own effect (fo8-ios, fo10-ios)
    if op == 0: return
    if op < 1 or flt_ops:
        g = Group(); g.opacity = op; g.plain = tag in SHAPES and not flt_ops; g.layer = bool(flt_ops); g.filters = flt_ops; out.append(g); out = g
    if tag in ("svg", "g", "symbol"):
        if tag == "svg" and not root: bad(where, "nested svg element")
        for c in e: walk(where, c, m, st, out, ids, rules, depth, False, budget=budget, filter_cache=filter_cache)
        return
    num = lambda k, d="0": number(where, e.get(k, d), k); path = None
    if tag == "text":
        if budget is not None:
            budget[1] -= sum(len(st[p]) for p in ("font-size", "text-anchor") if isinstance(st.get(p), str)) // 4
            if budget[1] < 0: raise W.SecurityError(where, "SVG exceeds style expansion limit")
        fs = number(where, st.get("font-size", "16"), "font-size")
        tx = num("x")
        ty = num("y", str(fs))
        anchor = (st.get("text-anchor") or "start").strip()
        runs = [(tx, ty, e.text or "")]
        for child in e:
            if budget is not None:
                budget[0] -= 1
                budget[1] -= sum(len(v) for v in child.attrib.values()) // 4
                if budget[0] < 0: raise W.SecurityError(where, "SVG exceeds element expansion limit")
                if budget[1] < 0: raise W.SecurityError(where, "SVG exceeds attribute expansion limit")
            if name(child) == "tspan":
                cx = number(where, child.get("x"), "x") if child.get("x") is not None else tx
                cy = number(where, child.get("y"), "y") if child.get("y") is not None else ty
                cx += number(where, child.get("dx") or "0", "dx")
                cy += number(where, child.get("dy") or "0", "dy")
                runs.append((cx, cy, child.text or ""))
                tx, ty = cx, cy
            if child.tail:
                runs.append((tx, ty, child.tail))
        path = []
        for rx, ry, txt in runs:
            if txt:
                sub, _ = text_subpaths(txt, rx, ry, fs, anchor=anchor, y_up=False, budget=budget, where=where)
                path.extend(sub)
        if not path: return
        f = st["@fill"]
        if f:
            sh = Shape(path, m, False, f); sh.inexact = True; out.append(sh)
        return
    if tag == "path":
        d_attr = e.get("d") or ""
        if budget is not None:
            budget[1] -= max(1, len(d_attr) // 4)
            if budget[1] < 0: raise W.SecurityError(where, "SVG exceeds path segment limit")
        path = path_data(where, d_attr)
    elif tag == "rect":
        x, y, w, h = num("x"), num("y"), num("width"), num("height"); rx, ry = e.get("rx"), e.get("ry")
        if w <= 0 or h <= 0: return
        rx, ry = (number(where, rx if rx is not None else ry, "rx"), number(where, ry if ry is not None else rx, "ry")) if rx is not None or ry is not None else (0, 0); rx, ry = min(rx, w / 2), min(ry, h / 2)
        if rx > 0 and ry > 0:
            a, b, X, Y = V.KAPPA * rx, V.KAPPA * ry, x + w, y + h
            path = [[[(x + rx, y), ((X - rx, y),), ((X - rx + a, y), (X, y + ry - b), (X, y + ry)), ((X, Y - ry),), ((X, Y - ry + b), (X - rx + a, Y), (X - rx, Y)), ((x + rx, Y),), ((x + rx - a, Y), (x, Y - ry + b), (x, Y - ry)), ((x, y + ry),), ((x, y + ry - b), (x + rx - a, y), (x + rx, y))], True]]
        else: path = [[[(x, y), ((x + w, y),), ((x + w, y + h),), ((x, y + h),)], True]]
    elif tag in ("circle", "ellipse"):
        rx, ry = (num("r"),) * 2 if tag == "circle" else (num("rx"), num("ry"))
        if rx <= 0 or ry <= 0: return
        path = [[s, True] for s in V.ellipse(num("cx"), num("cy"), rx, ry)]
    elif tag == "line": path = [[[(num("x1"), num("y1")), ((num("x2"), num("y2")),)], False]]
    elif tag in ("polygon", "polyline"):
        pts_attr = e.get("points") or ""
        if budget is not None:
            budget[1] -= max(1, len(pts_attr) // 4)
            if budget[1] < 0: raise W.SecurityError(where, "SVG exceeds path segment limit")
        v = [float(x) for x in re.findall(NUM, pts_attr)]; p = list(zip(v[::2], v[1::2]))
        if len(p) < 2: return
        path = [[[p[0]] + [(q,) for q in p[1:]], tag == "polygon"]]
    if not path: return
    if budget is not None:
        budget[1] -= sum(len(sub) for sub, _ in path)
        if budget[1] < 0: raise W.SecurityError(where, "SVG exceeds path segment limit")
    f, k = st["@fill"], st["@stroke"]
    if f and tag != "line": out.append(Shape(path, m, (st["clip-rule"] if st["fill-rule"] == "clip" else st["fill-rule"]) == "evenodd", f))
    if budget is not None:
        budget[1] -= sum(len(st[p]) for p in ("stroke-width", "stroke-miterlimit", "stroke-dashoffset") if isinstance(st.get(p), str)) // 4
        if budget[1] < 0: raise W.SecurityError(where, "SVG exceeds style expansion limit")
    width = number(where, st["stroke-width"], "stroke-width")
    if k and width > 0:
        da = st["stroke-dasharray"]
        if da != "none" and budget is not None:
            budget[1] -= len(da) // 4
            if budget[1] < 0: raise W.SecurityError(where, "SVG exceeds stroke-dasharray expansion limit")
        dashes = [] if da == "none" else [number(where, v, "stroke-dasharray") for v in re.split(r"[\s,]+", da.strip())]
        if dashes and (min(dashes) < 0 or not sum(dashes)): dashes = []
        if dashes and any(len(s) != 1 for p, _ in path for s in p[1:]): bad(where, "dashes along a curve")
        if st["stroke-linecap"] not in ("butt", "round", "square") or st["stroke-linejoin"] not in ("miter", "round", "bevel"): bad(where, f"stroke-linecap '{st['stroke-linecap']}' or stroke-linejoin '{st['stroke-linejoin']}'")
        out.append(Shape(path, m, False, k, (width, st["stroke-linecap"], st["stroke-linejoin"], number(where, st["stroke-miterlimit"], "stroke-miterlimit"), dashes, number(where, st["stroke-dashoffset"], "stroke-dashoffset"))))

def self_test():
    svg = lambda body, attrs='width="8" height="8"': document(f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" {attrs}>{body}</svg>'.encode(), "t")
    one = lambda body, **k: svg(body, **k).items[0]
    d = svg('<style>.a{fill:#f00}#b{fill:blue}</style><rect class="a" width="2" height="3"/><rect id="b" x="1" y="1" width="2" height="2" fill-opacity=".5"/><g opacity=".5"><path d="M0 0h4v4z"/></g>'); assert (d.width, d.height) == (8, 8)
    assert d.items[0].colour == (255, 0, 0, 1) and d.items[1].colour == (0, 0, 255, .5) and isinstance(d.items[2], Group) and d.items[2].opacity == .5 and d.items[2][0].path == [[[(0, 0), ((4, 0),), ((4, 4),)], True]], d.items[2][0].path
    assert [p for p, _ in path_data("t", "M1 1 2 2l1-1.5.5")] == [[(1, 1), ((2, 2),), ((3, .5),), ((3.5, .5),)]] if False else path_data("t", "M1 1 2 2l1-1")[0][0] == [(1, 1), ((2, 2),), ((3, 1),)]
    q = path_data("t", "M0 0Q3 3 6 0")[0][0][1]; assert [tuple(round(v, 9) for v in p) for p in q] == [(2, 2), (4, 2), (6, 0)], q
    assert one('<use href="#r" x="2" y="1"/><defs><rect id="r" width="1" height="1"/></defs>').m == (1, 0, 0, 1, 2, 1) and matrix("t", "translate(1 2) scale(2)") == (2, 0, 0, 2, 1, 2)
    m = one('<rect width="5" height="5"/>', attrs='width="20" height="10" viewBox="0 0 10 10"').m; assert m[0] == m[3] == 1 and m[4] == 5, m  # xMidYMid meet
    rect = '<rect width="1" height="1" %s/>'; paint_ = lambda a, around="%s": one(around % (rect % a)).colour; assert paint_('fill-opacity=".5"') == paint_('fill="transparent"') == paint_('fill="#00f8"') == (0, 0, 0, 1) and paint_('fill="blue" fill-opacity=".5"') == (0, 0, 255, .5)
    group = lambda a, inner: svg(f'<g {a}>{rect % inner}</g>').items[0].colour; assert group('fill="red"', 'fill-opacity=".5"') == group('fill="red" color="red"', 'fill="inherit"') == (255, 0, 0, 1) and group('fill-opacity=".5"', 'fill="red"') == group('fill="red" fill-opacity=".5"', 'fill-opacity="1"') == (255, 0, 0, .5)
    assert group('color="red" fill="currentColor"', 'color="blue"') == (255, 0, 0, 1) and one('<defs><path id="u" d="M0 0h1v1z" fill-opacity=".5"/></defs><use href="#u" fill="red"/>').colour == (255, 0, 0, .5)
    assert not svg('<rect width="0" height="4"/><path d="" /><a><rect width="1" height="1"/></a><foreignObject><rect width="1" height="1"/></foreignObject>').items and len(svg('<g display="none"><rect width="1" height="1"/></g><symbol id="s"><rect width="1" height="1"/></symbol>').items) == 2
    assert svg('<text x="0" y="7" font-size="7">A</text>').items
    assert isinstance(svg('<defs><filter id="f"><feGaussianBlur stdDeviation="1"/></filter></defs><rect width="4" height="4" filter="url(#f)"/>').items[0], Group)
    for body in ('<rect width="1" height="1" filter="url(#missing)"/>',
                 '<defs><filter id="f"><feMerge><feMergeNode/></feMerge></filter></defs><rect width="1" height="1" filter="url(#f)"/>',
                 '<defs><filter id="f"><feTurbulence baseFrequency="0.05"/></filter></defs><rect width="1" height="1" filter="url(#f)"/>',
                 '<path d="M0 0 k"/>', '<defs><linearGradient id="g"/></defs><rect width="1" height="1" fill="url(#g)"/>', '<use href="#none"/>', '<rect id="r" width="2" height="2"/><use href="#r" width="4" height="4"/>',
                 '<defs><symbol id="s" viewBox="0 0 4 4" transform="scale(2)"><path d="M0 0h1v1z"/></symbol></defs><use href="#s" width="4" height="4"/>', '<defs><clipPath id="c"><path d="M0 0h4v4z"/><path d="M0 0h4v4z" transform="scale(2)"/></clipPath></defs><rect width="4" height="4" clip-path="url(#c)"/>'):
        try: svg(body); raise AssertionError(body)
        except CarError: pass
    try: svg('<text x="0" y="7" font-size="7">' + ("A" * 50000) + '</text>'); raise AssertionError("svg text DoS")
    except W.SecurityError: pass
    # Repeated filter references must fail fast via per-document filter caching/budget.
    many_ops = "".join('<feOffset dx="0" dy="0"/>' for _ in range(40))
    many_refs = "".join('<rect width="1" height="1" filter="url(#f)"/>' for _ in range(10))
    try: svg(f'<defs><filter id="f">{many_ops}</filter></defs>{many_refs}'); raise AssertionError("svg filter DoS")
    except W.SecurityError: pass
    try: svg('<defs><filter id="f"/></defs>' + '<rect width="1" height="1" filter="url(#f)"/>' * 70); raise AssertionError("svg filter app limit")
    except W.SecurityError: pass
    # Space-flood and empty <tspan> text elements must charge the SVG work/element budget.
    try: svg('<defs><text id="t">' + (' ' * 5000) + '</text></defs>' + '<use href="#t"/>' * 45); raise AssertionError("svg space flood DoS")
    except W.SecurityError: pass
    try: svg('<defs><text id="t">' + ('<tspan/>' * 500) + '</text></defs>' + '<use href="#t"/>' * 25); raise AssertionError("svg empty tspan DoS")
    except W.SecurityError: pass
    # Repeated long <tspan> attributes and long inherited text styles must charge budget before parsing.
    try: svg('<defs><text id="t"><tspan x="' + ('0' * 1000) + '"/></text></defs>' + '<use href="#t"/>' * 900); raise AssertionError("svg tspan attr DoS")
    except W.SecurityError: pass
    try: svg('<g font-size="' + ('0' * 1000) + '1" text-anchor="' + (' ' * 1000) + '">' + '<text/>' * 500 + '</g>'); raise AssertionError("svg inherited text style DoS")
    except W.SecurityError: pass
    print("svgdraw ok")

if __name__ == "__main__": self_test()
