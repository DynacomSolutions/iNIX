#!/usr/bin/env python3
"""Self-test of the actool stand-in on every asset kind of the five Apple platforms and Mac Catalyst (mo-u65lcr). Offline, Python 3 standard library only.

  python3 -I scripts/assets/selftest_unified.py [KIND-PLATFORM...]     every case, or the named ones
  python3 -I scripts/assets/selftest_unified.py --write DIR            the catalogues, to run Apple's actool on them

The catalogues are made here, by CATALOGUES. EXPECTED has, for each of them and each platform, the SHA-256 of what Apple's actool 25098 (Xcode 27.1) wrote for it: Assets.car, and the exit code, the partial Info.plist and
the listing on stdout, with the icon files next to the car or the symbol files if there are any; make_unified_digests.py makes them. No output of Apple's tool is committed. A case passes with exactly those bytes. Two things in Apple's cars were made equal before hashing (normal()): the author string has the version of Xcode 27.0,
as the stand-in writes it, and the renderer tag is that of a Mac with a GPU. actool writes the value blocks of the appearance table in a random order: EXPECTED names the order of each car.
REFUSED are inputs that must give an error and no car. NOTED are drawings that are not byte-equal in each pixel: the stand-in must say so, and must refuse them when INIX_ACTOOL_STRICT=1. The self-tests of the modules that draw
run first."""
import ast, base64, concurrent.futures, contextlib, hashlib, io, json, os, plistlib, re, struct, sys, tempfile, zlib
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [HERE, os.path.join(HERE, "..", "swiftbuild", "standins")]
sys.dont_write_bytecode = True; os.environ.update(INIX_ACTOOL_XCODE="27", INIX_VIRAPTOR_ACTOOL="")  # before the first import of watchcar.py, which reads it
MODULES = ("jpegfile", "heicfile", "stickercar", "vraster", "vstroke", "svgdraw", "pdfdraw", "vectorcar", "symbolcar", "syscolours")
PLATFORMS = {"ios": ("iphoneos", "18.0", ("iphone", "ipad")), "mac": ("macosx", "14.0", ("mac",)), "tv": ("appletvos", "18.0", ("tv",)), "watch": ("watchos", "11.0", ("watch",)), "vision": ("xros", "2.0", ("vision",)), "catalyst": ("macosx", "18.0", ("ipad",))}
INFO = {"author": "xcode", "version": 1}
sha = lambda d: hashlib.sha256(d).hexdigest()

# ---- the catalogues ----
PHOTO = ("/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDABsSFBcUERsXFhceHBsgKEIrKCUlKFE6PTBCYFVlZF9VXVtqeJmBanGQc1tdhbWGkJ6jq62rZ4C8ybqmx5moq6T/2wBDARweHigjKE4rK06kbl1upKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSk"
         "pKSkpKSkpKT/wAARCAAQABgDAREAAhEBAxEB/8QAFgABAQEAAAAAAAAAAAAAAAAABAMF/8QAGxAAAQUBAQAAAAAAAAAAAAAAAAECAwRhESH/xAAYAQADAQEAAAAAAAAAAAAAAAAAAwQCBv/EABsRAAMBAAMBAAAAAAAAAAAAAAACAxEBEjEh/9oADAMBAAIRAxEAPwDG"
         "ZXwV20ylBDK2B6VpQQyrgdNK0qWjr4IVtOaWgqOthSv0qWghsCN851QpdZ857yVzfT//2Q==")
def png(w, h, pixel, grey=False, depth=8):
    """A PNG file of 8 or 16 bits; pixel(x, y): (grey,), (grey, a), (r, g, b) or (r, g, b, a); or one pixel for the whole image. grey: two channels, not four."""
    line = lambda v: b"\0" + (bytes(v) if depth == 8 else struct.pack(f">{len(v)}H", *v)); n = 4 if isinstance(pixel, tuple) else len(pixel(0, 0))
    raw = line(pixel * w) * h if isinstance(pixel, tuple) else b"".join(line([v for x in range(w) for v in pixel(x, y)]) for y in range(h)); chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, depth, {1: 0, 2: 4, 3: 2, 4: 4 if grey else 6}[n], 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")

def bands(n, seed, alpha=False):
    """A square picture in RGB of 16 bands, each of two colours, for the large sizes of an icon; alpha: with clear corners."""
    row = lambda i: b"".join(bytes(((i * 37 + seed * a) % 256, (i * 91 + seed * 5) % 256, (i * 13 + seed * 11 * a) % 256) + ((0 if i in (0, 15) and a == 3 else 255,) if alpha else ())) * (n // 2 + (n % 2 if a == 3 else 0)) for a in (3, 7))
    lines = [b"\0" + row(i) for i in range(16)]; chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", n, n, 8, 6 if alpha else 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(b"".join(lines[y * 16 // n] for y in range(n)))) + chunk(b"IEND", b"")
def photo(turn=0):
    """A JPEG file of 24 x 16 pixels; turn: with this orientation in its EXIF data."""
    d = base64.b64decode(PHOTO); exif = b"Exif\0\0MM\0*\0\0\0\x08\0\x01" + struct.pack(">HHIHHI", 0x0112, 3, 1, turn, 0, 0); return d[:2] + b"\xff\xe1" + struct.pack(">H", len(exif) + 2) + exif + d[2:] if turn else d
def ramp(w, h, seed=0): return png(w, h, lambda x, y: ((x * 9 + seed) % 256, (y * 7 + seed * 3) % 256, (x * y + seed) % 256, 255))
def disc(w, h, rgb): return png(w, h, lambda x, y: (*rgb, 255) if (2 * x + 1 - w) ** 2 * h * h + (2 * y + 1 - h) ** 2 * w * w < (w * h) ** 2 else (0, 0, 0, 0))
def flat(w, h, rgb): return png(w, h, (*rgb, 255))
def js(v): return json.dumps(v, indent=1).encode()
def imageset(images, **props): return {"images": images, "info": INFO, **({"properties": {k.replace("_", "-"): v for k, v in props.items()}} if props else {})}
def dark(e): return {**e, "appearances": [{"appearance": "luminosity", "value": "dark"}]}
def image(fn, scale=None, idiom="universal", **more): return {"filename": fn, "idiom": idiom, **({"scale": scale} if scale else {}), **{k.replace("_", "-"): v for k, v in more.items()}}

def images():
    f = {"Scales.imageset/Contents.json": js(imageset([image(f"scales{s}.png", f"{s}x") for s in (1, 2, 3)])), "Grey.imageset/Contents.json": js(imageset([image("grey.png", "2x")], template_rendering_intent="template")),
         "Dark.imageset/Contents.json": js(imageset([image("day.png", "2x"), dark(image("night.png", "2x"))])), "Sliced.imageset/Contents.json": js(imageset([{**image("sliced.png", "2x"), "resizing": {"mode": "9-part", "center": {"mode": "stretch", "width": 2, "height": 2}, "cap-insets": {"top": 5, "bottom": 5, "left": 7, "right": 7}}}])),
         "Idioms.imageset/Contents.json": js(imageset([image(f"{n}.png", "2x", n) for n in ("iphone", "ipad", "mac", "tv", "watch", "vision", "car")])), "Lossless.imageset/Contents.json": js(imageset([image("lossless.png")], compression_type="lossless")),
         "Watch.imageset/Contents.json": js(imageset([image("w0.png", "2x", "watch"), *(image(f"w{i}.png", "2x", "watch", screen_width=w) for i, w in enumerate(("<=145", ">145", ">161", ">183"), 1)), image("w5.png", "2x")])),
         "Space.imageset/Contents.json": js(imageset([image("wide.png", "2x", display_gamut="display-P3"), image("small.png", "2x", display_gamut="sRGB")]))}
    for s in (1, 2, 3): f[f"Scales.imageset/scales{s}.png"] = disc(11 * s, 9 * s, (200, 60 * s, 30))
    f.update({"Grey.imageset/grey.png": png(18, 14, lambda x, y: (0, x * 14), True), "Dark.imageset/day.png": ramp(24, 20), "Dark.imageset/night.png": ramp(24, 20, 90), "Sliced.imageset/sliced.png": disc(32, 28, (10, 90, 220)), "Lossless.imageset/lossless.png": ramp(33, 17, 40),
              "Space.imageset/wide.png": flat(12, 12, (250, 20, 40)), "Space.imageset/small.png": flat(12, 12, (230, 40, 50))})
    for i, n in enumerate(("iphone", "ipad", "mac", "tv", "watch", "vision", "car")): f[f"Idioms.imageset/{n}.png"] = flat(10 + i, 10, (30 * i, 255 - 20 * i, 77))
    for i in range(6): f[f"Watch.imageset/w{i}.png"] = disc(20 + 2 * i, 20, (40 * i, 80, 200))
    return f

SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="{}" height="{}" viewBox="0 0 {}">{}</svg>'
def vector():
    shapes = '<rect x="2" y="3" width="8" height="5" fill="#336699"/><g opacity="0.5"><rect x="5" y="5" width="10" height="9" fill="rgb(250,120,0)"/><rect x="8" y="2" width="4" height="14" fill="teal"/></g><path d="M14 12h4v4h-4z" fill="none" stroke="#c03" stroke-width="2"/>'
    f = {"Plain.imageset/Contents.json": js(imageset([image("plain.svg")])), "Plain.imageset/plain.svg": SVG.format(20, 18, "20 18", shapes).encode(),
         "Kept.imageset/Contents.json": js(imageset([image("kept.svg")], preserves_vector_representation=True, template_rendering_intent="template")), "Kept.imageset/kept.svg": SVG.format(12.5, 9.25, "0 0 25 18.5".replace("0 0 ", ""), '<rect x="1" y="1" width="23" height="16.5"/>').encode(),
         "Night.imageset/Contents.json": js(imageset([image("light.svg"), dark(image("dark.svg"))])), "Night.imageset/light.svg": SVG.format(16, 16, "16 16", '<rect width="16" height="16" fill="#eee"/><rect x="4" y="4" width="8" height="8" fill="navy"/>').encode(),
         "Night.imageset/dark.svg": SVG.format(16, 16, "16 16", '<rect width="16" height="16" fill="#111"/><rect x="4" y="4" width="8" height="8" fill="gold"/>').encode(),
         "One.imageset/Contents.json": js(imageset([image("one.svg", "2x")])), "One.imageset/one.svg": SVG.format(9, 9, "9 9", '<path d="M0 0h9v3h-9zM0 6h9v3h-9z" fill="#808080"/>').encode()}
    return f

def paints():
    """An opacity counts where the paint is stated: that of an element without a paint of its own changes nothing. A paint that is unknown is that of the parent."""
    r = lambda x, more="", y=0: f'<rect x="{x}" y="{y}" width="4" height="4" {more}/>'; g = lambda at, *inner: f"<g {at}>{''.join(inner)}</g>"; l = lambda x, more="": f'<path d="M{x} 10h4" {more}/>'
    fills = r(0, 'fill-opacity=".5"') + r(4, 'fill="blue" fill-opacity=".5"') + g('fill="red"', r(8, 'fill-opacity=".5"'), r(12, 'fill="inherit"'), r(16, 'fill="transparent"'), r(20, 'fill="#00f8"'), r(24, 'fill="lime" fill-opacity="50%"'))
    mixed = g('fill="red" fill-opacity=".5"', r(0, "", 5), r(4, 'fill-opacity="1"', 5), r(8, 'fill="green"', 5), r(12, 'fill="navy" fill-opacity="1"', 5)) + g('color="red" fill="currentColor"', r(16, 'color="blue"', 5), r(20, 'color="blue" fill="currentColor"', 5)) + f'<defs>{r(24, """id="u" fill-opacity=".5" """, 5)}</defs><use href="#u" fill="red"/>'
    lines = g('stroke-width="2"', l(0, 'stroke="red" stroke-opacity=".5"'), g('stroke="red"', l(4, 'stroke-opacity=".5"'), l(8, 'stroke="none"')), g('stroke="blue" stroke-opacity=".25"', l(12), l(16, 'stroke-opacity="1"'), l(20, 'stroke="green"'), l(24, 'style="stroke:purple;stroke-opacity:1"')))
    return {"Paints.imageset/Contents.json": js(imageset([image("paints.svg")])), "Paints.imageset/paints.svg": SVG.format(28, 12, "28 12", fills + mixed + lines).encode(),
            "Parts.imageset/Contents.json": js(imageset([image("parts.svg")])), "Parts.imageset/parts.svg": SVG.format(32, 24, "32 24", parts()).encode()}
def parts():
    """The structure of a drawing: actool draws what is hidden, and a symbol where it stands. A use element takes the place of the properties and the transform of its target. Opacities of groups count again for an element that states one.
    A clip path lies in the space around its element."""
    r = lambda x, y, more="", w=4, h=4: f'<rect x="{x}" y="{y}" width="{w}" height="{h}" {more}/>'; g = lambda at, *inner: f"<g {at}>{''.join(inner)}</g>"; use = lambda more: f'<use {more}/>'
    hidden = r(0, 0, 'display="none"') + r(4, 0, 'style="visibility:hidden" fill="red"') + g('display="none"', r(8, 0, 'fill="blue"')) + f'<symbol id="s">{r(12, 0, """fill="green" """)}</symbol>' + use('href="#s" y="4"')
    faint = g('opacity=".5"', r(16, 0), r(20, 0, 'opacity=".5"'), g("", r(24, 0, 'opacity=".25"', 8))) + g('opacity=".8"', g('opacity=".5"', r(16, 4, 'opacity=".5" fill="red"'))) + g('fill-opacity=".5"', r(20, 4, 'fill="blue" fill-opacity=".5"'), r(24, 4, 'fill="blue"'))
    target = '<defs>' + r(0, 0, 'id="t" fill="red" transform="translate(9 9)" opacity=".5"') + g('id="u"', r(0, 0, 'fill="navy"')) + '</defs>'
    uses = use('href="#t" x="0" y="8"') + use('href="#t" x="4" y="8" style="fill:blue;opacity:1"') + use('href="#t" transform="translate(8 8)"') + use('href="#u" x="12" y="8" opacity=".5"')
    clips = '<defs><clipPath id="c" transform="translate(50 0)">' + r(16, 9, 'transform="translate(0 -1)"', 6, 3) + '</clipPath><clipPath id="e"/></defs>' + r(0, 0, 'transform="translate(16 8)" clip-path="url(#c)"', 8) + r(24, 8, 'clip-path="url(#e)" fill="red"')
    unknown = f"<a>{r(0, 16)}</a><switch>{r(4, 16)}</switch><foreignObject>{r(8, 16)}</foreignObject><tspan/>" + r(12, 16) + f'<x:made xmlns:x="urn:x">{r(16, 16)}</x:made>'
    return hidden + faint + target + uses + clips + unknown

def curves():
    """A circle and a slanted stroke. Of the 23,075 pixels of the iOS bitmaps of such a page, 7 differ from actool's, each by one level."""
    return one("tick.svg", SVG.format(24, 24, "24 24", '<circle cx="12" cy="12" r="9" fill="#0a84ff"/><path d="M7 12 L11 16 L18 8" fill="none" stroke="white" stroke-width="2"/>').encode())()

def pdf(body, w, h, res="", extra=()):
    """A PDF 1.4 file of one page with plain streams."""
    objs = ["<</Type/Catalog/Pages 2 0 R>>", "<</Type/Pages/Kids[3 0 R]/Count 1>>", f"<</Type/Page/Parent 2 0 R/MediaBox[0 0 {w} {h}]/Resources<<{res}>>/Contents 4 0 R>>", f"<</Length {len(body)}>>\nstream\n{body}\nendstream", *extra]; out, at = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1): at.append(len(out)); out += f"{i} 0 obj\n{o}\nendobj\n".encode()
    return out + f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode() + b"".join(b"%010d 00000 n \n" % a for a in at) + f"trailer\n<</Size {len(objs) + 1}/Root 1 0 R>>\nstartxref\n{len(out)}\n%%EOF\n".encode()

def pdfs():
    form = "0.1 0.6 0.3 rg 0 0 6 6 re f"
    return {"Page.imageset/Contents.json": js(imageset([image("page.pdf")])), "Page.imageset/page.pdf": pdf("q 0.2 0.4 0.8 rg 2 2 12 8 re f Q 1 0 0 RG 2 w 5 5 10 7 re S 0 0.5 0 rg 1 14 m 19 14 l 19 17 l 1 17 l h f", 20, 18),
            "Kept.imageset/Contents.json": js(imageset([image("kept.pdf")], preserves_vector_representation=True)), "Kept.imageset/kept.pdf": pdf("q 1 0 0 1 3 2 cm /F Do Q q 4 4 9 9 re W n 0.9 0.2 0.1 rg 0 0 10 10 re f Q", 16, 16, "/XObject<</F 5 0 R>>", [f"<</Type/XObject/Subtype/Form/BBox[0 0 6 6]/Length {len(form)}>>\nstream\n{form}\nendstream"])}

def template(glyphs, version="3.0", style="", more=""):
    """An SF Symbols template with the glyphs {name: SVG elements}, a style sheet and further groups."""
    base = {"S": 696, "M": 1126, "L": 1556}; g = "".join(f'<line id="{k}-{z}" x1="263" x2="3036" y1="{y}" y2="{y}"/>' for z, b in base.items() for k, y in (("Baseline", b), ("Capline", b - 70.459)))
    m = "".join(f'<line id="left-margin-{n}" x1="{300 + 200 * i}" x2="{300 + 200 * i}" y1="0" y2="9"/><line id="right-margin-{n}" x1="{400 + 200 * i}" x2="{400 + 200 * i}" y1="0" y2="9"/>' for i, n in enumerate(glyphs))
    s = "".join(f'<g id="{n}" transform="matrix(1 0 0 1 {305 + 200 * i} {base[n[-1]]})">{b}</g>' for i, (n, b) in enumerate(glyphs.items()))
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<svg version="1.1" xmlns="http://www.w3.org/2000/svg" width="3300" height="2200">{f"<style>{style}</style>" if style else ""}<g id="Notes"><text id="template-version">Template v.{version}</text></g><g id="Guides">{g}{m}</g><g id="Symbols">{s}</g>{more}</svg>'.encode()

def symbols():
    bar = lambda t: f'<path d="M0 0L90 0L90 -{t}L0 -{t}Z"/><path d="M0 -40L90 -40L90 -{40 + t}L0 -{40 + t}Z"/>'
    return {"bars.symbolset/Contents.json": js({"info": INFO, "symbols": [{"filename": "bars.svg", "idiom": "universal"}]}), "bars.symbolset/bars.svg": template({"Regular-M": bar(12)}),
            "bars.variable.symbolset/Contents.json": js({"info": INFO, "symbols": [{"filename": "bars.variable.svg", "idiom": "universal"}]}), "bars.variable.symbolset/bars.variable.svg": template({"Ultralight-S": bar(4), "Regular-S": bar(12), "Black-S": bar(24)})}

def symbolset(name, data): return {f"{name}.symbolset/{name}.svg": data, f"{name}.symbolset/Contents.json": js({"info": INFO, "symbols": [{"filename": f"{name}.svg", "idiom": "universal"}]})}
def symbollayers():
    """Symbol templates as the SF Symbols app writes them: a variable one with layers from the classes of its shapes, one with a layer tree and draw data, one whose tree has no numbers, a variable one with a matrix on its glyphs, shapes that hide or have a stroke,
    one that is drawn once for each layer, one under one point high, one of polygons, which is not variable, and one of the first version."""
    box = lambda x0, x1, h, more="", y=0: f'<path d="M{x0} {-y}L{x0} {-h}L{x1} {-h}L{x1} {-y}Z"{more}/>'; c = lambda *names: f' class="{" ".join(names)}"'; three = lambda make: {f"{w}-S": make(i) for i, w in enumerate(("Ultralight", "Regular", "Black"))}
    layers = three(lambda i: box(0, 90 + i, 70, c("monochrome-0", "multicolor-0:tintColor", "hierarchical-0:secondary", "SFSymbolsPreview007AFF")) + box(10, 50, 50 + 2 * i, c("monochrome-1", "multicolor-1:white"), 10) + box(20, 80, 30 + i, c("Monochrome-2", "monochrome-2", "hierarchical-1:primary"), 20)
                   + f'<g{c("multicolor-0:tintColor")}>{box(84, 88, 60, c("monochrome-0"), 4)}{box(84, 88, 66, "", 62)}</g>')
    sheet = ".monochrome-0 {-sfsymbols-motion-group:0}\n.monochrome-1 {-sfsymbols-clear-behind:true;opacity:0.0}\n.monochrome-2 {opacity:0.5;-sfsymbols-motion-group:1}\n.multicolor-0:tintColor {fill:#007AFF}\n.SFSymbolsPreview007AFF {fill:#007AFF;opacity:1.0}"
    tree = f'<g id="LayerTree"><g{c("monochrome-1", "hierarchical-1:primary")}><g{c("shapeGroupLayer-0")}/><g{c("shapeGroupLayer-1")}/></g><g{c("monochrome-0", "hierarchical-0:secondary")}/></g><g id="Data"><g id="Regular-M-draw-attachment-data" data-d="0 0.25 0.5 330 1100"/></g>'
    numbers = ".monochrome-0{-sfsymbols-indices:0;opacity:.5}.monochrome-1{-sfsymbols-clear-behind:true}.shapeGroupLayer-0{-sfsymbols-fill-action:draw;-sfsymbols-indices:1 7}.shapeGroupLayer-1{-sfsymbols-fill-action:erase;-sfsymbols-indices:2}"
    turned = template(three(lambda i: f'<g transform="translate(4 -6)">{box(0, 60 + 2 * i, 40, """ stroke="black" stroke-width="4" """)}</g>')).replace(b"matrix(1 0 0 1 ", b"matrix(1.25 0 0 1.25 ")
    first = template({"Regular-M": f'<g{c("a", "b")}>{box(4, 80, 60)}</g>' + box(0, 90, 70, c(""), 66), "Black-L": box(0, 70, 50)}, "1.0", ".a{fill:red}.b{fill:blue}").replace(b'<line id="left-margin-Regular-M" x1="300" x2="300" y1="0" y2="9"/>', b'<rect id="left-margin" x="290" y="1060" width="12" height="80"/>').replace(b'<line id="right-margin-Regular-M" x1="400" x2="400" y1="0" y2="9"/>', b'<rect id="right-margin" x="400" y="1060" width="9.5" height="80"/>')
    f = {"Layers": template(layers, "5.0", sheet), "Tree": template({"Regular-M": box(0, 90, 70) + box(10, 80, 60, "", 10) + box(30, 60, 40, "", 20)}, "7.0", numbers, tree),
         "Plain": template({"Regular-M": box(0, 60, 60) + box(40, 100, 50, ' opacity="0.5"')}, "6.0", ".monochrome-1{opacity:0}", f'<g id="LayerTree"><g{c("monochrome-0")}/><g{c("monochrome-1")}/></g>'), "Turned": turned, "First": first,
         "Twice": template({"Regular-M": box(0, 90, 70, c("monochrome-0") + ' opacity="0.5"', 40) + box(0, 60, 30, c("monochrome-1") + ' fill-opacity="0.5"') + box(70, 90, 30, ' opacity="0"') + box(62, 68, 30, ' display="none"')}, "6.0"),
         "Flat": template({"Regular-M": box(0, 90, .8)}), "Corners": template(three(lambda i: f'<polygon points="0,0 {60 + i},0 {60 + i},-50 0,-50"/>'))}
    return {k: v for n, d in f.items() for k, v in symbolset(n, d).items()}

def symbolsizes():
    """Symbol templates whose size is not 100 points: 99 points with paths for guides and their stroke on the group around them, as many public ones have them; 120 points with sloped lines; 85 points for the medium size alone, with
    guides that take their stroke from a style sheet."""
    def sheet(cap, base, line, edge, glyphs, group="", style=""):
        g = "".join(line(f"{k}-{z}", y) for z, b in base.items() for k, y in (("Baseline", b), ("Capline", b - cap[z]))) + "".join(edge(f"{k}-margin-{n}", x, base[n[-1]]) for i, n in enumerate(glyphs) for k, x in (("left", 221 + 200 * i), ("right", 309 + 200 * i)))
        s = "".join(f'<g id="{n}" transform="matrix(1 0 0 1 {221 + 200 * i} {base[n[-1]]})">{d}</g>' for i, (n, d) in enumerate(glyphs.items()))
        return f'<?xml version="1.0" encoding="UTF-8"?>\n<svg xmlns="http://www.w3.org/2000/svg" width="900" height="900"><style>{style}</style><g id="Notes"><text id="template-version">Template v.3.0</text></g><g id="Guides"{group}>{g}</g><g id="Symbols">{s}</g></svg>\n'.encode()
    box = lambda w, h: f'<path d="M8 -{h + 10} h{w} v{h} h-{w} z"/>'; three = {f"{w}-S": box(70 + i, 50 + 2 * i) for i, w in enumerate(("Ultralight", "Regular", "Black"))}; low = {"S": 146, "M": 346, "L": 546}; path = lambda i, x, b: f'<path id="{i}" d="M{x},{b - 90} l0,110"/>'
    f = {"Paths": sheet(dict.fromkeys("SML", 70), low, lambda i, y: f'<path id="{i}" d="M18,{y} l800,0"/>', path, three, ' stroke="rgb(39, 170, 225)" stroke-width="0.5"'),
         "Sloped": sheet(dict.fromkeys("SML", 84.5), low, lambda i, y: f'<line id="{i}" x2="818" y1="{y + 3}" y2="{y - 3}"/>', lambda i, x, b: f'<line id="{i}" x1="{x}" x2="{x}" y1="{b - 90}" y2="{b + 20}"/>', {"Regular-M": box(60, 44)}),
         "Medium": sheet({"S": 70.459, "M": 60, "L": 70.459}, low, lambda i, y: f'<rect id="{i}" x="18" y="{y - 1}" width="800" height="2"/>', lambda i, x, b: path(i, x, b).replace("<path", '<path class="edge"'), three, "", ".edge{stroke:#00aeef;stroke-width:3}")}
    return {k: v for n, d in f.items() for k, v in symbolset(n, d).items()}

def data():
    text = js({"rows": [{"id": i, "name": f"row {i}"} for i in range(80)]})
    return {"Rows.dataset/Contents.json": js({"info": INFO, "data": [{"filename": "rows.json", "idiom": "universal", "universal-type-identifier": "public.json"}]}), "Rows.dataset/rows.json": text,
            "Tiny.dataset/Contents.json": js({"info": INFO, "data": [{"filename": "tiny.txt", "idiom": "universal", "universal-type-identifier": "public.plain-text"}]}), "Tiny.dataset/tiny.txt": b"hello\n",
            "Bytes.dataset/Contents.json": js({"info": INFO, "data": [{"filename": "bytes.bin", "idiom": "universal", "universal-type-identifier": "com.example.bytes"}]}), "Bytes.dataset/bytes.bin": bytes(i * i * 7 >> 3 & 255 for i in range(5000))}

def colours():
    c = lambda r, g, b, a="1.000", space="srgb": {"color-space": space, "components": {"red": r, "green": g, "blue": b, "alpha": a}}; u = lambda v, **k: {"idiom": "universal", "color": v, **k}; s = lambda *v: js({"info": INFO, "colors": list(v)}); hc = {"appearances": [{"appearance": "contrast", "value": "high"}]}
    return {"Accent.colorset/Contents.json": s(u(c("0.100", "0x80", "255")), dark(u(c("0.300", "0.600", "0.900", "0.500")))), "Wide.colorset/Contents.json": s(u(c("1.000", "0.250", "0.125", space="display-p3"))),
            "Grey.colorset/Contents.json": s(u({"color-space": "gray-gamma-22", "components": {"white": "0.700", "alpha": "1.000"}}), u({"color-space": "extended-gray", "components": {"white": "0.100", "alpha": "0.800"}}, **hc)),
            "Linear.colorset/Contents.json": s(u(c("0.500", "0.250", "1.500", space="extended-linear-srgb"))), "Empty.colorset/Contents.json": s({"idiom": "universal"}),
            "Devices.colorset/Contents.json": s(*({"idiom": n, "color": c(f"0.{i}00", "0.500", "0.500")} for i, n in enumerate(("iphone", "ipad", "mac", "tv", "watch", "vision"), 1)))}

def numbers():
    """Colour components as JSON numbers, which are the values themselves, beside the same as texts, where "1" is 1 of 255."""
    c = lambda space="srgb", **v: js({"info": INFO, "colors": [{"idiom": "universal", "color": {"color-space": space, "components": v}}]})
    return {"Red.colorset/Contents.json": c(red=1, green=0, blue=0, alpha=1), "Mixed.colorset/Contents.json": c(red=0.1, green="1", blue=1.0, alpha=0.75), "Grey.colorset/Contents.json": c("gray-gamma-22", white=0.3, alpha=1),
            "Loud.colorset/Contents.json": c("extended-srgb", red=-0.25, green=2, blue="0x80", alpha=1)}

def syscolours():
    """References to system colours: of this platform, of another one, without a platform, and names that a platform does not know."""
    r = lambda word, name, **k: {"idiom": "universal", "color": {"platform": word, "reference": name}, **k}; s = lambda *v: js({"info": INFO, "colors": list(v)}); high = {"appearances": [{"appearance": "luminosity", "value": "dark"}, {"appearance": "contrast", "value": "high"}]}
    return {"Phone.colorset/Contents.json": s(r("ios", "systemRedColor"), dark(r("ios", "systemBlueColor"))), "Mac.colorset/Contents.json": s(r("osx", "controlAccentColor"), r("osx", "systemRedColor", **high)),
            "Every.colorset/Contents.json": s(r("universal", "labelColor"), r("universal", "systemGray2Color", **high)), "Bed.colorset/Contents.json": s(r("tvos", "systemTealColor")), "Wrist.colorset/Contents.json": s(r("watchos", "systemPinkColor"))}

def atlas():
    f = {"Hero.spriteatlas/Contents.json": js({"info": INFO})}
    for i, (w, h) in enumerate(((20, 12), (9, 30), (16, 16))):
        f[f"Hero.spriteatlas/pose{i}.imageset/Contents.json"] = js(imageset([image(f"pose{i}.png", "2x")])); f[f"Hero.spriteatlas/pose{i}.imageset/pose{i}.png"] = disc(w, h, (70 * i, 200, 90))
    return f

def variants():
    """A sprite atlas with a namespace whose members have variants, grey pixels, a drawing and a folder, and one that is not compressed with loss."""
    f = {"Cast.spriteatlas/Contents.json": js({"info": INFO, "properties": {"provides-namespace": True}}), "Cast.spriteatlas/Folder/Contents.json": js({"info": INFO}), "Whole.spriteatlas/Contents.json": js({"info": INFO, "properties": {"compression-type": "lossless"}})}
    def add(name, entries, files, atlas="Cast"): f[f"{atlas}.spriteatlas/{name}.imageset/Contents.json"] = js(imageset(entries)); f.update({f"{atlas}.spriteatlas/{name}.imageset/{n}": d for n, d in files.items()})
    add("night", [image("day.png", "2x"), dark(image("night.png", "2x"))], {"day.png": ramp(24, 20), "night.png": ramp(24, 20, 90)}); add("scales", [image(f"s{i}.png", f"{i}x") for i in (1, 2, 3)], {f"s{i}.png": disc(9 * i, 7 * i, (90, 30 * i, 200)) for i in (1, 2, 3)})
    add("device", [image("all.png", "2x"), *(image(f"{n}.png", "2x", n) for n in ("iphone", "ipad", "mac", "tv", "watch", "vision"))], {f"{n}.png": flat(13 + i, 9, (40 * i, 90, 140)) for i, n in enumerate(("all", "iphone", "ipad", "mac", "tv", "watch", "vision"))})
    add("arrow", [image("right.png", "2x", language_direction="left-to-right"), image("left.png", "2x", language_direction="right-to-left")], {"right.png": ramp(19, 11, 5), "left.png": ramp(19, 11, 66)})
    add("space", [image("plain.png", "2x", display_gamut="sRGB"), image("wide.png", "2x", display_gamut="display-P3")], {"plain.png": flat(12, 14, (200, 40, 50)), "wide.png": flat(12, 14, (220, 20, 40))})
    add("grey", [image("grey.png", "2x")], {"grey.png": png(18, 14, lambda x, y: (x * 14, 255 - y * 9), True)}); add("drawn", [image("drawn.svg")], {"drawn.svg": SVG.format(12, 10, "12 10", '<rect x="1" y="2" width="9" height="6" fill="#2a7"/>').encode()})
    add("Folder/hidden", [image("hidden.png", "2x")], {"hidden.png": flat(8, 8, (1, 2, 3))}); add("whole", [image("whole.png", "2x")], {"whole.png": ramp(30, 26, 12)}, "Whole"); return f

def deep():
    """PNG files of 16 bits and of every colour type, and grey pixels in the slot of display P3: on sheets and alone (more pixels than a sheet takes)."""
    f = {}; g = lambda x, y: (x * 1021 + y * 377 + 91) % 65536; a = lambda x, y: 65535 - (x * 499 + y * 811) % 40000
    kinds = {"grey": (lambda x, y: (g(x, y),), 16), "greyalpha": (lambda x, y: (g(x, y), a(x, y)), 16), "rgb": (lambda x, y: (g(x, y), g(y, x), g(x + 7, y + 3)), 16), "rgba": (lambda x, y: (g(x, y), g(y, x), g(x + 7, y + 3), a(x, y)), 16),
             "even": (lambda x, y: (g(x, y),) * 3, 16), "low": (lambda x, y: (g(x, y) >> 8,), 8), "lowalpha": (lambda x, y: (g(x, y) >> 8, a(x, y) >> 8), 8), "loweven": (lambda x, y: (g(x, y) >> 8,) * 3, 8)}
    for i, (n, (pixel, depth)) in enumerate(kinds.items()):
        for size, (w, h) in {"small": (17 + i, 15), "large": (211, 190 + i)}.items():
            f[f"{n}-{size}.imageset/Contents.json"] = js(imageset([image("plain.png", "2x")])); f[f"{n}-{size}.imageset/plain.png"] = png(w, h, pixel, depth=depth)
        f[f"{n}-wide.imageset/Contents.json"] = js(imageset([image("one.png", "2x", display_gamut="sRGB"), image("two.png", "2x", display_gamut="display-P3")])); f[f"{n}-wide.imageset/one.png"] = png(21 + i, 13, pixel, depth=depth); f[f"{n}-wide.imageset/two.png"] = png(21 + i, 12, pixel, depth=depth)
    return f

def tiny():
    """Pictures of 1 to 1320 pixels, flat and with noise, grey and in colour, opaque and not. Each has a variant of its own, so that none of them goes to a sheet."""
    f = {}; sizes = ((1, 1), (2, 1), (1, 3), (3, 3), (5, 4), (7, 7), (12, 12), (40, 33)); keys = [(m, g) for g in (None, "metal1v2", "metal2v2", "metal3v1", "metal3v2") for m in (None, "1GB", "2GB", "3GB", "4GB", "6GB", "8GB")]
    for i, (memory, gpu) in enumerate(keys[:32]):
        (w, h), alpha, noise = sizes[i % 8], i // 8 % 2, i // 16; key = {k: v for k, v in (("memory", memory), ("graphics_feature_set", gpu)) if v}
        for name, n in ((f"Grey {i}", 1 + alpha), (f"Colour {i}", 3 + alpha)):
            f[f"{name}.imageset/Contents.json"] = js(imageset([image("a.png", "2x", **key)])); f[f"{name}.imageset/a.png"] = png(w, h, lambda x, y: tuple(zlib.crc32(bytes((i, x * noise, y * noise, c))) % 256 for c in range(n)))
    return f

def names():
    """Names that are not ASCII, composed and decomposed; and one set with an extension in capitals, a file that is missing and a file without an entry."""
    f = {}
    for i, n in enumerate(("caf\u00e9", "cafe\u0301 2", "\u6771\u4eac", "\U0001f600", "\u212b")):
        f[f"{n}.imageset/Contents.json"] = js(imageset([image(f"{n}.png", "2x")])); f[f"{n}.imageset/{n}.png"] = ramp(20 + i, 14, i)
        f[f"C {n}.colorset/Contents.json"] = js({"info": INFO, "colors": [{"idiom": "universal", "color": {"color-space": "srgb", "components": {"red": f"0.{i + 1}", "green": "0.500", "blue": "0.250", "alpha": "1.000"}}}]})
        f[f"D {n}.dataset/Contents.json"] = js({"info": INFO, "data": [{"idiom": "universal", "filename": f"{n}.json", "universal-type-identifier": "public.json"}]}); f[f"D {n}.dataset/{n}.json"] = b"[%d]" % i
    f["Upper.imageset/Contents.json"] = js(imageset([image("A.PNG", "1x"), image("gone.png", "2x")])); f["Upper.imageset/A.PNG"] = ramp(9, 9); f["Upper.imageset/stray.png"] = ramp(5, 5); return f

def assetnames():
    """Names for the three symbol files: words in capitals, the words image and color at the end, numbers, other scripts, marks, quotes, names that clash or give no symbol, sets of one device, and folders with a namespace.
    No two sets of a kind have the same last name: actool leaves the order of such sets to chance."""
    images = ("Plain", "QR Code", "ABC Def", "A Photo", "HTTPServer", "HD-TV", "HD-TV 4k", "Fooimage", "My barimage", "TopImage 2", "Color Image", "image color", "MAPIMAGE", "iPhone 15 Pro", "1.5 x", "3D Model", "CO\u2082", "\u56fe\u6807 2", "\u56fe\u6807A",
              "\u0418\u043a\u043e\u043d\u043a\u0430 \u0444\u043e\u043d\u0430", "\u30a2\u30a4\u30b3\u30f3", "E\u0301A b", "\u24b6b", "\u2b50", "+", 'say "hi"', "say hi", "back\\slash", "it's", "infinity", "class", "Self", "Brand/Logo", "Brand/all", "\u767b\u5f55/x", "US/a b", "\u2b50\u2b50/y", 'the "Set"/z', "Self/w", "Barcolor/v")
    colours = ("Accent", "\u80cc\u666f\u8272", "\u2116 1", "red", '"red"', "all color", "Brand/blue", "Tint"); f = {f"{n.split('/')[0]}/Contents.json": js({"info": INFO, "properties": {"provides-namespace": True}}) for n in images if "/" in n}
    for n in images: f[f"{n}.imageset/Contents.json"] = js(imageset([image("a.png")])); f[f"{n}.imageset/a.png"] = flat(2, 2, (9, 8, 7))
    for n in colours: f[f"{n}.colorset/Contents.json"] = js({"info": INFO, "colors": [{"idiom": "universal", "color": {"color-space": "srgb", "components": {"red": "0.1", "green": "0.2", "blue": "0.3", "alpha": "1.0"}}}]})
    for n, idiom in (("Phone", "iphone"), ("Pad", "ipad"), ("Desk", "mac")): f[f"{n}.imageset/Contents.json"] = js(imageset([image("a.png", "2x", idiom)])); f[f"{n}.imageset/a.png"] = flat(2, 2, (7, 8, 9)); f[f"{n} Tone.colorset/Contents.json"] = js({"info": INFO, "colors": [{"idiom": idiom, "color": {"color-space": "srgb", "components": {"red": "0.1", "green": "0.2", "blue": "0.3", "alpha": "1.0"}}}]})
    for n in ("my.symbol", "plain-image", "Bold2x"): f.update({f"{n}.symbolset/" + k.split("/")[1]: v for k, v in symbols().items() if k.startswith("bars.symbolset/")})
    f["Lost.imageset/Contents.json"] = js(imageset([image("gone.png")])); f["Empty.colorset/Contents.json"] = js({"info": INFO, "colors": [{"idiom": "universal"}]}); return f

def photos():
    """JPEG files: plain, turned by EXIF, sliced, with alignment insets and with a dark variant."""
    cut = {"mode": "9-part", "center": {"mode": "tile", "width": 4, "height": 4}, "cap-insets": {"top": 3, "bottom": 3, "left": 5, "right": 5}}; f = {}
    for n, e in {"Plain": [image("a.jpg", "2x")], "Turned": [image("a.jpg", "2x")], "Sliced": [image("a.jpg", "2x", resizing=cut)], "Inset": [image("a.jpg", "2x", alignment_insets={"top": 1, "bottom": 2, "left": 3, "right": 4})], "Dark": [image("a.jpg", "2x"), dark(image("b.jpeg", "2x"))]}.items():
        f[f"{n}.imageset/Contents.json"] = js(imageset(e)); f.update({f"{n}.imageset/{x['filename']}": photo(6 if n == "Turned" else 0) for x in e})
    return f

def iconset(name, entries, gone=(), alpha=False):
    """An app icon set of (file name, size, scale, more keys)."""
    f = {f"{name}.appiconset/Contents.json": js({"info": INFO, "images": [{"filename": n, "size": f"{pt}x{pt}", **({"scale": f"{s}x"} if s else {}), **more} for n, pt, s, more in entries]})}
    f.update({f"{name}.appiconset/{n}": bands(round(float(pt) * (s or 1)), i + 1, alpha) for i, (n, pt, s, _) in enumerate(entries) if n not in gone}); return f

def look(v=None, platform="ios"): return {"idiom": "universal", "platform": platform, **({"appearances": [{"appearance": "luminosity", "value": v}]} if v else {})}

def mixicon():
    """One icon set for all platforms, as Xcode's template for a multiplatform app has it."""
    return iconset("AppIcon", [("any.png", 1024, 0, look()), ("dark.png", 1024, 0, look("dark")), ("tinted.png", 1024, 0, look("tinted")), ("watch.png", 1024, 0, look(platform="watchos"))] + [(f"{pt}@{s}.png", pt, s, {"idiom": "mac"}) for pt in (16, 32, 128, 256, 512) for s in (1, 2)])

def sameicon():
    """Icon sets of one name in three folders: the first has no image, like Xcode's empty template, and is passed over; the second is the icon, and actool warns about it and the third."""
    blank = {"AppIcon.appiconset/Contents.json": js({"info": INFO, "images": [{**look(), "size": "1024x1024"}, {"idiom": "mac", "size": "16x16", "scale": "1x"}]})}; every = ("any.png", 1024, 0, look()), ("watch.png", 1024, 0, look(platform="watchos")); mac = [(f"{pt}@{s}.png", pt, s, {"idiom": "mac"}) for pt in (16, 32, 128, 256, 512) for s in (1, 2)]
    return {f"{folder}/{n}": d for folder, files in (("A", blank), ("B", iconset("AppIcon", [*mac, *every])), ("C", iconset("AppIcon", [*every, *mac[:2]]))) for n, d in {"Contents.json": js({"info": INFO}), **files}.items()}

def spareicon():
    """Icon sets of one name in two folders, one for iPhone and one for iPad: the icon of the run, an alternate icon and one that the run leaves out. The lines about sizes speak of the set in "Icons 2", which is before the one in "Icons"."""
    sets = ("Icons", "phone.png", 60, "iphone"), ("Icons 2", "pad.png", 76, "ipad")
    return {f"{at}/{f}": d for at, fn, pt, idiom in sets for n in ("AppIcon", "Alt", "Spare") for f, d in {"Contents.json": js({"info": INFO}), **iconset(n, [(fn, pt, 2, {"idiom": idiom})])}.items()}

def phoneicon():
    """An icon with one image for all sizes and its dark and tinted variants, and an alternate icon, for the iPhone alone."""
    return {**iconset("AppIcon", [("any.png", 1024, 0, look()), ("dark.png", 1024, 0, look("dark")), ("tinted.png", 1024, 0, look("tinted"))]), **iconset("Alt", [("alt.png", 1024, 0, look())])}

def sizedicon():
    """An icon with an image for each size, sizes before iOS 7 among them; one file is missing."""
    sizes = [("iphone", 29, 1), ("iphone", 57, 1), ("iphone", 57, 2), ("iphone", 60, 2), ("iphone", 60, 3), ("ipad", 50, 1), ("ipad", 72, 2), ("ipad", 76, 1), ("ipad", 76, 2), ("ipad", 83.5, 2), ("ios-marketing", 1024, 1)]
    return iconset("AppIcon", [(f"{d}{pt}@{s}.png", pt, s, {"idiom": d}) for d, pt, s in sizes], gone=("ipad83.5@2.png",))

def watchicon():
    """An icon with an image for each size of the watch, without the one for the App Store; one file is missing."""
    slots = [("notificationCenter", 24, 2, "38mm"), ("notificationCenter", 27.5, 2, "42mm"), ("companionSettings", 29, 2, None), ("companionSettings", 29, 3, None), ("appLauncher", 40, 2, "38mm"), ("quickLook", 86, 2, "38mm"), ("quickLook", 98, 2, "42mm")]
    return iconset("AppIcon", [(f"{r}{pt}@{s}.png", pt, s, {"idiom": "watch", "role": r, **({"subtype": sub} if sub else {})}) for r, pt, s, sub in slots], gone=("appLauncher40@2.png",))

def macicon(): return iconset("AppIcon", [(f"{pt}@{s}.png", pt, s, {"idiom": "mac"}) for pt in (16, 32, 128, 256, 512) for s in (1, 2)], alpha=True)

def complications():
    """A complication set with every family: an image for each width of the watch and one without a width. One image has a wrong size, and four families have an image for a watch that does not show them."""
    import unicar
    f, families = {}, []
    for i, (role, sizes) in enumerate(unicar.COMPLICATIONS.items()):
        folder = role.title().replace("-", " ") + ".imageset"; families.append({"filename": folder, "idiom": "watch", "role": role}); widths = [(None, sizes[1]), ("<=145", sizes[0] or (20, 20)), (">161", sizes[1]), (">183", sizes[2] if i else (60, 60))]
        f[f"Comp.complicationset/{folder}/Contents.json"] = js(imageset([image(f"{j}.png", "2x", "watch", **({"screen_width": w} if w else {})) for j, (w, _) in enumerate(widths)])); f.update({f"Comp.complicationset/{folder}/{j}.png": ramp(*size, i * 5 + j) for j, (_, size) in enumerate(widths)})
    return {**f, "Comp.complicationset/Contents.json": js({"info": INFO, "assets": families})}

def doublesets():
    """A complication set and a brand asset in each of two folders, with one name: the run compiles the first. The images of a complication go by the name of their role, not by that of their folder, and one is not in the list. The names of three
    colour sets have the identifiers of others, the first and the second one."""
    f = {f"{n}.colorset/Contents.json": js({"info": INFO, "colors": [{"idiom": "universal", "color": {"color-space": "srgb", "components": {"red": f"0.{i + 1:02}0", "green": "0.500", "blue": "0.250", "alpha": "1.000"}}}]})
         for i, n in enumerate("afzzhhd dxdmhrc zbshcpj anmpsth dlwxbsl evvktrj zvmmsmq abcmdpl ztbwhyc".split())}
    for i, (at, shelf) in enumerate((("A", "AntShelf"), ("B", "BeeShelf"))):
        roles = [{"filename": f"S{j}.imageset", "idiom": "watch", "role": r} for j, r in enumerate(("modular", "graphic-large-rectangular"))]; put = lambda n, fn, d, scale, idiom: f.update({f"{at}/{n}.imageset/Contents.json": js(imageset([image(fn, scale, idiom)])), f"{at}/{n}.imageset/{fn}": d})
        f.update({f"{at}/{n}": d for n, d in tvicon().items() if n.startswith("AppIcon.brandassets/")}); brand = json.loads(f[f"{at}/AppIcon.brandassets/Contents.json"]); brand["assets"].append({"filename": f"{shelf}.imageset", "idiom": "tv", "role": "top-shelf-image", "size": "1920x720"})
        f.update({f"{at}/Contents.json": js({"info": INFO}), f"{at}/AppIcon.brandassets/Contents.json": js(brand), f"{at}/Comp.complicationset/Contents.json": js({"info": INFO, "assets": roles[i:]})}); put(f"AppIcon.brandassets/{shelf}", "a.png", flat(1920, 720, (90 * i, 60, 70)), "1x", "tv")
        for j, n in enumerate(("S0", "S1", "Zebra")[i:]): put(f"Comp.complicationset/{n}", "b.png", ramp(20 + j, 20, 3 * i + j), "2x", "watch")
    return f

def edge():
    """The rules that the other catalogues do not reach: icons of less than 4096 bytes without a second one of their kind, one of them noise; Mac icons of the wrong size; a data file of an unknown type; an entry for CarPlay in a
    data set; a value that actool does not know."""
    grey, clear = (lambda n: png(n, n, lambda x, y: (x // 8 * 60,))), (lambda n: png(n, n, lambda x, y: (y // 5 * 20, 255 if x > 3 else 0), True)); noise = lambda n: png(n, n, lambda x, y: tuple(zlib.crc32(bytes((x, y, c))) % 256 for c in range(3)))
    icons = [("mac", 16, 1, grey(16)), ("mac", 16, 2, clear(32)), ("mac", 32, 1, noise(32)), ("mac", 32, 2, bands(64, 1)), ("mac", 128, 1, bands(128, 2, True)), ("mac", 128, 2, bands(256, 3, True)), ("mac", 256, 1, bands(250, 4)), ("mac", 256, 2, bands(512, 5, True)),
             ("mac", 512, 1, bands(500, 6)), ("mac", 512, 2, bands(1024, 7, True)), ("ipad", 20, 1, bands(20, 8)), ("ipad", 29, 1, grey(29)), ("ipad", 40, 1, bands(40, 9, True)), ("ipad", 29, 2, clear(58)), ("ipad", 76, 2, bands(152, 10)), ("iphone", 60, 2, bands(120, 11, True))]
    f = {"AppIcon.appiconset/Contents.json": js({"info": INFO, "images": [{"filename": f"{d}{pt}@{s}.png", "idiom": d, "size": f"{pt}x{pt}", "scale": f"{s}x"} for d, pt, s, _ in icons]}), **{f"AppIcon.appiconset/{d}{pt}@{s}.png": b for d, pt, s, b in icons}}
    entry = lambda fn, idiom, **more: {"filename": fn, "idiom": idiom, **more}; f["Unknown.dataset/Contents.json"] = js({"info": INFO, "data": [entry("a.inix", "universal")]}); f["Unknown.dataset/a.inix"] = b"inix\n"
    f["Drive.dataset/Contents.json"] = js({"info": INFO, "data": [entry(f"{d}.json", d, **{"universal-type-identifier": "public.json"}) for d in ("universal", "car")]}); f.update({f"Drive.dataset/{d}.json": js(d) for d in ("universal", "car")})
    return {**f, "Future.imageset/Contents.json": js(imageset([image("a.png", "2x"), image("b.png", "2x", graphics_feature_set="metal9v9")])), "Future.imageset/a.png": flat(9, 9, (1, 2, 3)), "Future.imageset/b.png": flat(9, 9, (3, 2, 1))}

def launch():
    tv = lambda fn, sc, v: {"extent": "full-screen", "filename": fn, "idiom": "tv", "minimum-system-version": v, "orientation": "landscape", "scale": sc}
    return {"LaunchImage.launchimage/Contents.json": js({"info": INFO, "images": [tv("tv1.png", "1x", "9.0"), tv("tv2.png", "2x", "11.0")]}), "LaunchImage.launchimage/tv1.png": flat(1920, 1080, (20, 30, 60)), "LaunchImage.launchimage/tv2.png": flat(3840, 2160, (20, 30, 60))}

def stack(size=32, names=("Front", "Middle", "Back"), idiom="vision", scale="2x"):
    f = {"AppIcon.solidimagestack/Contents.json": js({"info": INFO, "layers": [{"filename": f"{n}.solidimagestacklayer"} for n in names]})}
    for i, n in enumerate(names):
        w = size[i] if isinstance(size, tuple) else size; r = (w * (12 + 6 * i) // 64) ** 2; d = f"AppIcon.solidimagestack/{n}.solidimagestacklayer/"; f[d + "Contents.json"] = js({"info": INFO}); f[d + "Content.imageset/Contents.json"] = js(imageset([image(f"{n}.png", scale, idiom)]))
        f[d + f"Content.imageset/{n}.png"] = flat(w, w, (30, 60, 160)) if i == len(names) - 1 else png(w, w, lambda x, y, r=r, w=w, i=i: (255, 200 - 40 * i, 40, 255) if (2 * x + 1 - w) ** 2 + (2 * y + 1 - w) ** 2 < 4 * r else (0, 0, 0, 0))
    return f

def stacks():
    """Stacks whose layers differ in size: a translucent front layer, one that is larger than the stack, odd sizes, four layers, a bottom layer that is translucent in two pixels."""
    f = {}; soft = lambda w, h, c: png(w, h, lambda x, y: (*c, min(255, 8 * (1 + min(x, y, w - 1 - x, h - 1 - y)))))
    def add(name, *layers):
        f[f"{name}.solidimagestack/Contents.json"] = js({"info": INFO, "layers": [{"filename": f"L{i}.solidimagestacklayer"} for i in range(len(layers))]})
        for i, d in enumerate(layers): at = f"{name}.solidimagestack/L{i}.solidimagestacklayer/"; f.update({at + "Contents.json": js({"info": INFO}), at + "Content.imageset/Contents.json": js(imageset([image("a.png", "2x", "vision")])), at + "Content.imageset/a.png": d})
    add("AppIcon", soft(40, 28, (255, 80, 40)), soft(77, 51, (90, 200, 60)), flat(96, 64, (30, 60, 160))); add("Large", soft(100, 90, (240, 160, 20)), flat(63, 61, (20, 90, 120)))
    add("Four", *(soft(20 + 12 * i, 30 + 9 * i, (60 * i, 200 - 50 * i, 90)) for i in range(3)), png(64, 64, lambda x, y: (120, 40, 90, {(3, 60): 11, (60, 3): 22}.get((x, y), 255)))); return f

ALL = tuple(PLATFORMS)
def tvicon():
    """A brand asset set with its tvOS stack alone, a second one, and two image stacks at the top: Night has the size of an app icon and is an alternate icon, Small is none."""
    f = {}
    for at, w, h, colours in (("AppIcon.brandassets/Icon.imagestack", 400, 240, ((30, 180, 60), (20, 60, 20))), ("Night.imagestack", 400, 240, ((40, 60, 220), (9, 9, 60))), ("Small.imagestack", 40, 24, ((200, 40, 30), (60, 9, 9)))):
        f[f"{at}/Contents.json"] = js({"info": INFO, "layers": [{"filename": "Front.imagestacklayer"}, {"filename": "Back.imagestacklayer"}]})
        for n, c, k in zip(("Front", "Back"), colours, (2, 1)): d = f"{at}/{n}.imagestacklayer/"; f.update({d + "Contents.json": js({"info": INFO}), d + "Content.imageset/Contents.json": js(imageset([image("a.png", "1x", "tv")])), d + "Content.imageset/a.png": flat(w // k, h // k, c)})
    for n, assets in (("AppIcon", [{"filename": "Icon.imagestack", "idiom": "tv", "role": "primary-app-icon", "size": "400x240"}]), ("Other", [])): f[f"{n}.brandassets/Contents.json"] = js({"info": INFO, "assets": assets})
    return f

def templateicon():
    """The brand asset of Xcode's template for tvOS with its pictures: the layers for the App Store have no scale, one layer states its frame, the Top Shelf images have slots for the App Store and the wrong size, one is not
    opaque. Beside it, a folder that gives its sets a prefix, with a stack of its own size."""
    store = {"provides-namespace": True}; f = {"Extra/Contents.json": js({"info": INFO, "properties": store}), "AppIcon.brandassets/Contents.json": js({"info": INFO, "assets": [{"filename": n, "idiom": "tv", "role": r, "size": s} for n, r, s in (
        ("App Icon - App Store.imagestack", "primary-app-icon", "1280x768"), ("App Icon.imagestack", "primary-app-icon", "400x240"), ("Top Shelf Image Wide.imageset", "top-shelf-image-wide", "2320x720"), ("Top Shelf Image.imageset", "top-shelf-image", "1920x720"))]})}
    for at, w, h, scales, more in (("AppIcon.brandassets/App Icon - App Store.imagestack", 1280, 768, (None,), {}), ("AppIcon.brandassets/App Icon.imagestack", 400, 240, ("1x", "2x"), {}), ("Extra/Poster.imagestack", 60, 40, ("1x", "2x"), {"properties": {"canvasSize": {"width": 60, "height": 40}}})):
        f[f"{at}/Contents.json"] = js({"info": INFO, "layers": [{"filename": f"{n}.imagestacklayer"} for n in ("Front", "Middle", "Back")], **more})
        for i, n in enumerate(("Front", "Middle", "Back")):
            d = f"{at}/{n}.imagestacklayer/"; a, b = (w, h) if n == "Back" else (w // 4, h // 4 - i); f[d + "Contents.json"] = js({"info": INFO, **({"properties": {"frame-size": {"width": a, "height": b}, "frame-center": {"x": w // 3, "y": h // 2}}} if more and n == "Middle" else {})})
            f[d + "Content.imageset/Contents.json"] = js(imageset([image(f"{s or 1}.png", s, "tv") for s in scales])); f.update({d + f"Content.imageset/{s or 1}.png": flat(a * int((s or "1")[0]), b * int((s or "1")[0]), (200 - 90 * i, 40 + 60 * i, 30)) for s in scales})
    for n, idioms, px in (("AppIcon.brandassets/Top Shelf Image Wide", ("tv", "tv-marketing"), None), ("AppIcon.brandassets/Top Shelf Image", ("tv",), lambda x, y: (9, 90, 180, 255 - (x + y) % 3)), ("Extra/Logo", ("tv-marketing", "universal"), None)):
        f[n + ".imageset/Contents.json"] = js(imageset([image(f"{i}{s}.png", s, i) for i in idioms for s in ("1x", "2x")])); f.update({f"{n}.imageset/{i}{s}.png": png(23 * int(s[0]), 7 * int(s[0]), px or (30, 60 * (j + 1), 90, 255)) for j, i in enumerate(idioms) for s in ("1x", "2x")})
    return f

def everyicon():
    """An icon set with images of single sizes for iOS and watchOS, as Xcode's "All Sizes" makes it, beside an entry for the iPhone; one entry has no slot and one no platform."""
    sizes = [("ios", 20, 2), ("ios", 29, 3), ("ios", 60, 3), ("ios", 83.5, 2), ("watchos", 22, 2), ("watchos", 40, 3), ("watchos", 129, 2), ("watchos", 1024, 0)]
    return iconset("AppIcon", [(f"{p}{pt}@{s}.png", pt, s, look(platform=p)) for p, pt, s in sizes] + [("any.png", 1024, 0, look()), ("dark.png", 1024, 0, look("dark")), ("dark20.png", 20, 2, look("dark")), ("phone.png", 60, 2, {"idiom": "iphone"}), ("none.png", 50, 2, {"idiom": "universal"})])

def forms():
    """Descriptions and folders in other forms: a byte order mark, UTF-16, commas behind the last entries, a key that actool does not know, sets without a description, a type in capitals, a folder with a dot in its name, and sets
    with one name: two image sets, and an image set beside a colour set."""
    f = {"Bare.imageset/a.png": ramp(5, 5), "None.colorset/note.txt": b"x", "Icons.v2/Contents.json": js({"info": INFO, "properties": {"provides-namespace": True}}), "Tone.colorset/Contents.json": js({"info": INFO, "colors": [{"idiom": "universal", "color": {
        "color-space": "srgb", "components": {"red": "0.1", "green": "0.2", "blue": "0.3", "alpha": "1.0"}}}]})}; plain = js(imageset([image("a.png", "2x")]))
    for i, (n, text) in enumerate((("Mark.imageset", b"\xef\xbb\xbf" + plain), ("Wide.imageset", b"\xff\xfe" + plain.decode().encode("utf-16-le")), ("Comma.imageset", plain.replace(b"}\n ]", b"},\n ]").rstrip()[:-1].rstrip() + b",\n}"), ("Key.imageset", js({**json.loads(plain), "comment": "a, ]"})),
                                   ("Caps.ImageSet", plain), ("Icons.v2/Dot.imageset", plain), ("One/Twin.imageset", plain), ("Two/Twin.imageset", plain), ("Tone.imageset", plain))): f[n + "/Contents.json"] = text; f[n + "/a.png"] = ramp(12 + i, 9, i)
    return f

def textures():
    """Texture sets: data on both sides of the sizes from which actool cuts it in two and in three parts (16384 and 20480 bytes), levels it makes and a level of the catalogue, colour and data."""
    f = {}; pixel = lambda x, y: ((x * 3 + y) & 255, (y * 5 ^ x) & 255, x * y // 9 & 255, 255 - (x * y & 63))
    for name, w, h, given, props in (("One", 64, 63, 0, {}), ("Two", 72, 71, 0, {}), ("Three", 74, 70, 0, {"interpretation": "data"}), ("Given", 40, 30, 1, {"origin": "bottom-left"})):
        d = f"{name}.textureset/Universal.mipmapset/"; f[d + "base.png"] = png(w, h, pixel); levels = [{"filename": "base.png", "mipmap-level": "base"}]
        if given: f[d + "half.png"] = png(w // 2, h // 2, pixel); levels.append({"filename": "half.png", "mipmap-level": "mipmap-level-1"})
        f.update({d + "Contents.json": js({"info": INFO, "levels": levels}), f"{name}.textureset/Contents.json": js({"info": INFO, "properties": props, "textures": [{"idiom": "universal", "filename": "Universal.mipmapset"}]})})
    return f

def gameicon():
    """Texture sets beside the other kinds, as in Xcode's templates for games: an app icon, an accent colour, images, a symbol and a data set."""
    return {n: d for make, sets in ((textures, ("Given", "One")), (mixicon, ("AppIcon",)), (images, ("Scales", "Dark")), (symbols, ("bars.symbolset",)), (data, ("Tiny",)), (colours, ("Accent",))) for n, d in make().items() if n.startswith(sets)}

def texslots():
    """Which mipmap set of a texture set and which file of a mipmap set actool takes, and its warnings about the others."""
    f, base, half, lost, count = {}, ("base.png", "base"), ("half.png", "mipmap-level-1"), ("gone.png", "mipmap-level-1"), iter(range(1, 99))
    def put(name, *sets, extra=None):
        """sets: (folder, the keys of its entry or None when it has no entry, its (file, level) pairs or None when there is no folder)"""
        for folder, _, levels in sets:
            if levels is None: continue
            at, k = f"{name}.textureset/{folder}.mipmapset/", next(count); f[at + "Contents.json"] = js({"info": INFO, "levels": [{"filename": fn, "mipmap-level": lv} for fn, lv in levels]})
            for i, (fn, _) in enumerate(levels):
                if fn != "gone.png": f[at + fn] = flat(4 >> bool(i), 4 >> bool(i), (k * 9, i * 60, 90))
            if extra: f[at + extra] = flat(2, 2, (9, 9, 9))
        f[f"{name}.textureset/Contents.json"] = js({"info": INFO, "textures": [{**keys, "filename": folder + ".mipmapset"} for folder, keys, _ in sets if keys is not None]})
    any_, mac = {"idiom": "universal"}, {"idiom": "mac"}
    put("Two", ("b", any_, [base]), ("a", any_, [base])); put("Own", ("a", any_, [base]), ("b", mac, [base])); put("OwnGone", ("a", any_, [base]), ("b", mac, None)); put("OwnBare", ("a", any_, [base]), ("b", mac, [lost])); put("Same", ("a", any_, [base]), ("a", mac, [base]))
    put("Night", ("a", dark(any_), [base])); put("Phone", ("a", {"idiom": "iphone"}, [base])); put("Bare", ("a", {}, [base])); put("Free", ("a", {**any_, "unassigned": True}, [base]), ("b", any_, [base])); put("Stray", ("a", any_, [base]), ("b", None, [base])); put("Linear", ("a", {**any_, "pixel-format": "rgba8Unorm"}, [base]))
    put("Files", ("a", any_, [("c.png", "base"), ("a.png", "base"), ("b.png", "base")])); put("Odd", ("a", any_, [base, ("one.png", "1"), ("zero.png", "mipmap-level-0")])); put("Text", ("a", any_, [base, ("half.txt", half[1])])); put("Upper", ("a", any_, [("BASE.PNG", "base")])); put("Lost", ("a", any_, [base, lost]), ("b", mac, [base, half, ("gone.png", "mipmap-level-2")]))
    put("Extra", ("a", any_, [base, half]), extra="other.png"); return f

def macidiom():
    """Entries for the Mac beside those for the iPad and for every device, for Mac Catalyst with both target devices (Optimize for Mac)."""
    bar = symbols()["bars.symbolset/bars.svg"]; f = {"Cast.spriteatlas/Contents.json": js({"info": INFO})}
    for i, (n, idioms) in enumerate({"Each": ("universal", "ipad", "mac"), "AnyPad": ("universal", "ipad"), "AnyMac": ("universal", "mac"), "Two": ("ipad", "mac"), "Desk": ("mac",), "Pad": ("ipad",), "PhoneDesk": ("iphone", "mac"), "Phone": ("iphone",)}.items()):
        f[f"{n}.imageset/Contents.json"] = js(imageset([e for d in idioms for e in (*(image(f"{d}{s}.png", f"{s}x", d) for s in (1, 2, 3)), dark(image(f"{d}4.png", "2x", d)))])); f[f"{n} art.imageset/Contents.json"] = js(imageset([image(f"{d}.svg", None, d) for d in idioms]))
        f[f"{n} tone.colorset/Contents.json"] = js({"info": INFO, "colors": [{"idiom": d, "color": {"color-space": "srgb", "components": {"red": f"0.{j + 1}", "green": "0.500", "blue": "0.250", "alpha": "1.000"}}} for j, d in enumerate(idioms)]})
        f[f"{n} data.dataset/Contents.json"] = js({"info": INFO, "data": [{"idiom": d, "filename": f"{d}.txt", "universal-type-identifier": "public.plain-text"} for d in idioms]}); f[f"{n}.sign.symbolset/Contents.json"] = js({"info": INFO, "symbols": [{"idiom": d, "filename": f"{d}.svg"} for d in idioms]})
        f[f"Cast.spriteatlas/{n} unit.imageset/Contents.json"] = js(imageset([image(f"{d}.png", "2x", d) for d in idioms]))
        for j, d in enumerate(idioms):
            f[f"{n} data.dataset/{d}.txt"] = f"{n} {d}\n".encode(); f[f"{n}.sign.symbolset/{d}.svg"] = bar; f[f"{n} art.imageset/{d}.svg"] = SVG.format(9 + i, 7 + j, f"{9 + i} {7 + j}", f'<rect x="1" y="1" width="{3 + j}" height="4" fill="#3366{40 + 30 * j:02x}"/>').encode()
            f[f"Cast.spriteatlas/{n} unit.imageset/{d}.png"] = flat(8 + i, 9 + j, (90 * j, 25 * i, 10)); f.update({f"{n}.imageset/{d}{s}.png": flat(7 * s + i, 5 * s + j, (25 * i, 60 * s, 60 * j)) for s in (1, 2, 3, 4)})
    return f

CATALOGUES = {"images": (images, ALL), "svg": (vector, ALL), "pdf": (pdfs, ALL), "symbols": (symbols, ALL), "symbolsizes": (symbolsizes, ("ios", "mac", "watch")), "symbollayers": (symbollayers, ("ios", "mac")), "paints": (paints, ("ios", "mac")), "data": (data, ALL), "colours": (colours, ALL), "numbers": (numbers, ("ios",)), "syscolours": (syscolours, ALL), "atlas": (atlas, ALL), "variants": (variants, ALL), "deep": (deep, ALL), "launch": (launch, ("tv",)), "stack": (stack, ("vision",)), "stacks": (stacks, ("vision",)), "tvicon": (tvicon, ("tv",)), "templateicon": (templateicon, ("tv",)), "everyicon": (everyicon, ("ios", "watch")),
              "tiny": (tiny, ALL), "names": (names, ALL), "assetnames": (assetnames, ALL), "resources": (assetnames, ("ios",)), "frameworks": (assetnames, ("ios", "mac")), "forms": (forms, ("ios",)), "photos": (photos, ALL), "phoneicon": (phoneicon, ("ios",)), "mixicon": (mixicon, ("ios", "mac", "watch", "catalyst")), "sameicon": (sameicon, ("ios", "mac", "watch", "catalyst")), "spareicon": (spareicon, ("ios",)), "doublesets": (doublesets, ("ios", "tv", "watch")), "doublenames": (doublesets, ("watch",)), "sizedicon": (sizedicon, ("ios",)), "watchicon": (watchicon, ("watch",)), "macicon": (macicon, ("mac",)), "complications": (complications, ("ios", "watch")), "macidiom": (macidiom, ("catalyst",)), "families": (macidiom, ("ios", "tv", "catalyst")), "edge": (edge, ALL), "textures": (textures, ("mac",)), "gameicon": (gameicon, ("mac", "catalyst")), "texslots": (texslots, ("mac",))}

def write(folder, files):
    for n, d in {"Contents.json": js({"info": INFO}), **files}.items():
        p = os.path.join(folder, n); os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f: f.write(d)
    return folder

def symbolfiles(kind, folder):
    """The options that make a run write its symbol files there; such a run writes no car and no partial Info.plist. Without the extensions the Swift file has the resources alone, for one framework it has that one."""
    if kind not in ("assetnames", "resources", "families", "frameworks", "doublenames"): return []
    a = ["--generate-swift-asset-symbols", "a.swift", "--generate-objc-asset-symbols", "a.h", "--generate-asset-symbol-index", "a.plist"]; a[1::2] = [os.path.join(folder, n) for n in a[1::2]]
    return a + ["--bundle-identifier", "com.example.app"] + (["--generate-swift-asset-symbol-extensions", "NO"] if kind == "resources" else ["--generate-asset-symbol-framework-support", "UIKit"] if kind == "frameworks" else [])

def arguments(kind, plat):
    """The options of actool for a case, besides the catalogue and the output files."""
    name, mdt, devices = PLATFORMS[plat]; devices = {"phoneicon": ("iphone",), "macidiom": ("ipad", "mac"), "resources": (), "families": ("iphone", "ipad", "tv", "watch", "mac", "vision"), "device-mac": ("iphone", "mac"), "device-odd": ("tv", "foo")}.get(kind, devices); a = ["--platform", name, "--minimum-deployment-target", mdt] + [x for d in devices for x in ("--target-device", d)]
    return a + (["--ui-framework-family", "uikit"] if plat == "catalyst" else []) + (["--launch-image", "LaunchImage"] if kind.startswith("launch") else []) + (["--app-icon", "AppIcon"] if kind in ("stack", "stacks") or kind.endswith("icon") or kind == "edge" and plat in ("ios", "mac") or (kind, plat) == ("doublesets", "tv") else []) + (["--include-all-app-icons"] if kind == "phoneicon" else []) + ([x for n in ("Night", "Small", "Other") for x in ("--alternate-app-icon", n)] if kind == "tvicon" else []) + (["--alternate-app-icon", "Alt"] if kind == "spareicon" else []) + (["--complication", "Comp"] if kind in ("complications", "doublesets", "doublenames") and plat == "watch" else [])

# ---- what Apple's actool wrote ----
EXPECTED = {
    "images-ios": ("472361c0cd5b0ed3", "9fe96ffac4228a87", (1, 0)),
    "images-mac": ("c8d93dbf346f803a", "08d60f47dd7e9857", (0, 1)),
    "images-tv": ("4a9ba517144261c1", "08d60f47dd7e9857", (0, 1)),
    "images-watch": ("05cadfdea79d2ed6", "08d60f47dd7e9857", (0,)),
    "images-vision": ("2f1fa9e79962b67a", "8481e51b0e30979d", (1, 0)),
    "images-catalyst": ("af1279f5aa307286", "08d60f47dd7e9857", (1, 0)),
    "svg-ios": ("5443403086b2f871", "b2b61c266f3cd838", (0, 1)),
    "svg-mac": ("08ffa0b94c6b8b15", "b2b61c266f3cd838", (1, 0)),
    "svg-tv": ("8f09335879f83f86", "b2b61c266f3cd838", (1, 0)),
    "svg-watch": ("dbe959e4d945ffff", "b2b61c266f3cd838", (0,)),
    "svg-vision": ("5528348f74421bb2", "b2b61c266f3cd838", (1, 0)),
    "svg-catalyst": ("5a6cd278792e4990", "b2b61c266f3cd838", (0, 1)),
    "pdf-ios": ("d4cbde72a4ed89d7", "b2b61c266f3cd838", (0,)),
    "pdf-mac": ("d46561a597a9c0db", "b2b61c266f3cd838", None),
    "pdf-tv": ("fdab9d60348064e6", "b2b61c266f3cd838", (0,)),
    "pdf-watch": ("93a0af6ef91c28a9", "b2b61c266f3cd838", (0,)),
    "pdf-vision": ("a0bf77bd25a4c090", "b2b61c266f3cd838", (0,)),
    "pdf-catalyst": ("3062e98ef399ead7", "b2b61c266f3cd838", (0,)),
    "symbols-ios": ("25aa6de6cf5823c6", "b2b61c266f3cd838", (0,)),
    "symbols-mac": ("3ae32259b948871f", "b2b61c266f3cd838", None),
    "symbols-tv": ("01ce90399cd8adba", "b2b61c266f3cd838", (0,)),
    "symbols-watch": ("6def70c0dec741a4", "b2b61c266f3cd838", (0,)),
    "symbols-vision": ("073205f4420eeb4b", "b2b61c266f3cd838", (0,)),
    "symbols-catalyst": ("aeb8303c96618999", "b2b61c266f3cd838", (0,)),
    "data-ios": ("7114036744d6725e", "b2b61c266f3cd838", None),
    "data-mac": ("0ea57197cfc50ea6", "b2b61c266f3cd838", None),
    "data-tv": ("aa1f11051da0a0ff", "b2b61c266f3cd838", None),
    "data-watch": ("0260791751ca3f24", "b2b61c266f3cd838", None),
    "data-vision": ("a2ec37bf4adfcbfa", "b2b61c266f3cd838", None),
    "data-catalyst": ("ad14ce776e58f4d9", "b2b61c266f3cd838", None),
    "colours-ios": ("7c7a9f532c2a2cd5", "3f3092b33293df95", (1, 0, 2)),
    "colours-mac": ("fc42d81f68041cab", "3f3092b33293df95", (1, 3, 0)),
    "colours-tv": ("0e0d0487d43c852f", "3f3092b33293df95", (2, 0, 1)),
    "colours-watch": ("3703bdbf18b73bf7", "3f3092b33293df95", (0,)),
    "colours-vision": ("ed363823f86a5432", "b2b61c266f3cd838", (2, 1, 0)),
    "colours-catalyst": ("405a661e91fe88bd", "3f3092b33293df95", (2, 0, 1)),
    "numbers-ios": ('37178277aa3e5c5a', 'b2b61c266f3cd838', (0,)),
    "syscolours-ios": ("6a17266ef87e169c", "7d1ee2ed8cf05aa2", (3, 1, 0)),
    "syscolours-mac": ("27bb7aaedb6c881b", "a83a56ea75614ec9", (6, 1, 0)),
    "syscolours-tv": ("81e6e6f99a4b2875", "ae8ecd614f59500e", (3, 1, 0)),
    "syscolours-watch": ("807b6a70147cfdbc", "2288c1c5b561c190", (0,)),
    "syscolours-vision": ("7a997353cf3122ca", "f43b8aa363ed0ab7", (0, 1, 3)),
    "syscolours-catalyst": ("5e1786a454a3617e", "7d1ee2ed8cf05aa2", (1, 3, 0)),
    "atlas-ios": ("bffabccc86d2bc46", "b2b61c266f3cd838", (0,)),
    "atlas-mac": ("80fd76ec913ede42", "b2b61c266f3cd838", None),
    "atlas-tv": ("f6964eb0d0af5ba1", "b2b61c266f3cd838", (0,)),
    "atlas-watch": ("b294a60ecd01a09c", "b2b61c266f3cd838", (0,)),
    "atlas-vision": ("fb2a171d2ea66879", "b2b61c266f3cd838", (0,)),
    "atlas-catalyst": ("b8137e7c8019f739", "b2b61c266f3cd838", (0,)),
    "variants-ios": ("206d2d864d4aaaeb", "531cc997ed0337e3", (0, 1)),
    "variants-mac": ("f6b59ab36fc78042", "531cc997ed0337e3", (0, 1)),
    "variants-tv": ("5cf8acef139ff8bf", "531cc997ed0337e3", (1, 0)),
    "variants-watch": ("f6d6f6f38b48fb30", "531cc997ed0337e3", (0,)),
    "variants-vision": ("534538ea7dd46dd4", "b2b61c266f3cd838", (0, 1)),
    "variants-catalyst": ("56fd20b6bc013a35", "531cc997ed0337e3", (1, 0)),
    "deep-ios": ("c61064e91b7f8092", "b2b61c266f3cd838", (0,)),
    "deep-mac": ("22c77f3c99c920c9", "b2b61c266f3cd838", None),
    "deep-tv": ("fddd3ce4e7f0ea69", "b2b61c266f3cd838", (0,)),
    "deep-watch": ("cf4f71e0771212e5", "b2b61c266f3cd838", (0,)),
    "deep-vision": ("7909de81496f9fd9", "b2b61c266f3cd838", (0,)),
    "deep-catalyst": ("ac74a938f7ba800c", "b2b61c266f3cd838", (0,)),
    "launch-tv": ("5a0bc96ec2168a59", "f28fac93b263257a", None),
    "stack-vision": ("d175b3312329e38f", "9525e7a9b02a4312", (0,)),
    "stacks-vision": ("7f83e938290ef3e8", "6a6317608e4e6f93", (0,)),
    "tvicon-tv": ("2ddc93bd25fd034e", "2368108582e2a1ad", (0,)),
    "names-ios": ("b6599a7478330b68", "635ebf19e3ec4017", (0,)),
    "names-mac": ("f183c5d04e190b4e", "635ebf19e3ec4017", None),
    "names-tv": ("ed86ddec98d7e0dd", "635ebf19e3ec4017", (0,)),
    "names-watch": ("d298b2391b51d903", "635ebf19e3ec4017", (0,)),
    "names-vision": ("b87539673de91fbb", "635ebf19e3ec4017", (0,)),
    "names-catalyst": ("2be24048044c06f8", "635ebf19e3ec4017", (0,)),
    "assetnames-ios": (None, '13622bc8f1a99d4a', None),
    "assetnames-mac": (None, '941e4707b5334849', None),
    "assetnames-tv": (None, '19d2d812edbe570e', None),
    "assetnames-watch": (None, '19d2d812edbe570e', None),
    "assetnames-vision": (None, '19d2d812edbe570e', None),
    "assetnames-catalyst": (None, 'b7169540885b819b', None),
    "resources-ios": (None, '18e97d78e15042a7', None),
    "families-ios": (None, '307340a53d116e80', None),
    "families-tv": (None, '9a918c447d263e0e', None),
    "families-catalyst": (None, '307340a53d116e80', None),
    "photos-ios": ("e1888721c84ca2b0", "b2b61c266f3cd838", (0, 1)),
    "photos-mac": ("e61636f1a03a1901", "b2b61c266f3cd838", (0, 1)),
    "photos-tv": ("1d79e026d56caa52", "b2b61c266f3cd838", (0, 1)),
    "photos-watch": ("863eaa10d352d89f", "b2b61c266f3cd838", (0,)),
    "photos-vision": ("3f2b75acc590f72a", "b2b61c266f3cd838", (1, 0)),
    "photos-catalyst": ("e5c94374aa86a4fe", "b2b61c266f3cd838", (0, 1)),
    "tiny-ios": ("cfb94040c8f1a462", "b2b61c266f3cd838", (0,)),
    "tiny-mac": ("061182511d4b2e62", "b2b61c266f3cd838", None),
    "tiny-tv": ("b18ae19b54bebb64", "b2b61c266f3cd838", (0,)),
    "tiny-watch": ("6e0ef9f476b1ff13", "b2b61c266f3cd838", (0,)),
    "tiny-vision": ("270cfc85c6a6dbc7", "b2b61c266f3cd838", (0,)),
    "tiny-catalyst": ("87a225ca8b6b0fcf", "b2b61c266f3cd838", (0,)),
    "phoneicon-ios": ("1807244f9af65ed0", "e403abcaa7f2b387", (0, 10, 1)),
    "sameicon-ios": ('07936e4feea25935', '5e34aa020e1001be', (0,)),
    "sameicon-mac": ('fe4c52ed45e4b264', 'b02ab5314d5bde75', None),
    "sameicon-watch": ('f597b0984a0a7928', 'd82a1695e4b3f2fa', (0,)),
    "sameicon-catalyst": ('6ae868b672d85994', 'b02ab5314d5bde75', (0,)),
    "sizedicon-ios": ("a472c1fd4d411e8d", "54d1773ba4367687", (0,)),
    "watchicon-watch": ("9ca9db4123271be5", "50ba3b0f4cab3a78", (0,)),
    "macicon-mac": ("d968b8ae55358968", "9eeff196bb5f3e5a", None),
    "complications-ios": (None, 'b6724daa45612b32', None),
    "complications-watch": ('495413885111b504', '10461c6ac0f440e6', (0,)),
    "macidiom-catalyst": ('02f17b73240ab75a', '362e927ea7e735fc', (0, 1)),
    "mixicon-ios": ('70228972fa9381fc', 'c9adfc74717b4327', (0, 10, 1)),
    "mixicon-mac": ('b6dd98068ce65b5a', '3ea926fdfa430ed1', None),
    "mixicon-watch": ('f8ecc88e85ac5f90', '6e892fed6c328262', (0,)),
    "mixicon-catalyst": ('109d8380a433c203', '3ea926fdfa430ed1', (0,)),
    "edge-ios": ('6c0aeaa0e0bf03e2', '60bd381a5d188c7e', (0,)),
    "edge-mac": ('1a06d31f502db59a', '5d0df9eafa013513', None),
    "edge-tv": ('b1419dea10cce1c6', '1840760695798e7e', (0,)),
    "edge-watch": ('afc5d8888f887229', '1840760695798e7e', (0,)),
    "edge-vision": ('19dca67ef11ec9c3', '1840760695798e7e', (0,)),
    "edge-catalyst": ('c2098494fe28e172', '1840760695798e7e', (0,)),
    "textures-mac": ('05dd8d0c3400b65c', 'b2b61c266f3cd838', None),
    "gameicon-mac": ('24d36b9813be6172', '3ea926fdfa430ed1', (0, 1)),
    "gameicon-catalyst": ('2ba2f765928d9247', '3ea926fdfa430ed1', (1, 0)),
    "texslots-mac": ('130e2dce4af85808', '5a9ed1b7105dc080', None),
    "forms-ios": ('a52771c76d97829c', 'bff2b5f6036e0cf5', (0,)),
    "everyicon-ios": ('dac3cde63a07eb44', '87e436fb751e8293', (1, 0)),
    "everyicon-watch": ('405e6f762a75c421', '6f8c0d4ec423a8bf', (0,)),
    "frameworks-ios": (None, '940fe60f29dd6ce8', None),
    "frameworks-mac": (None, '289fca7629c68982', None),
    "templateicon-tv": ('f4dfde084387fef2', '1d9e79b8f0334cc9', (0,)),
    "symbolsizes-ios": ('aeb644f71ada9be5', 'b2b61c266f3cd838', (0,)),
    "symbolsizes-mac": ('4a0437c35efbf848', 'b2b61c266f3cd838', None),
    "symbolsizes-watch": ('7a63e8cc010ffbfc', 'b2b61c266f3cd838', (0,)),
    "symbollayers-ios": ('9704227a1d2c9fac', 'b2b61c266f3cd838', (0,)),
    "symbollayers-mac": ('3679869f6199a91d', 'b2b61c266f3cd838', None),
    "paints-ios": ('fec6b471de9fd548', 'b2b61c266f3cd838', (0,)),
    "paints-mac": ('3899a8d0891d312b', 'b2b61c266f3cd838', None),
    "spareicon-ios": ('230c5adef88ca071', '3a5c13ed76da9968', (0,)),
    "doublesets-ios": ('867dabd77bab9713', '745564808f46b6a6', (0,)),
    "doublesets-tv": ('ee9b69e8a3678255', '0d3ff97b9465cefa', (0,)),
    "doublesets-watch": ('ba75487788b90b0e', '2819df43fa40cca7', (0,)),
    "doublenames-watch": (None, '984e7d44bc286649', None)}  # case: Assets.car, the rest, the order of the appearance values

def one(fn, data): return lambda: {"One.imageset/Contents.json": js(imageset([image(fn)])), f"One.imageset/{fn}": data}
def svg(body): return SVG.format(8, 8, "8 8", body).encode()
def headless(): return {"bold.symbolset/Contents.json": js({"info": INFO, "symbols": [{"filename": "bold.svg", "idiom": "universal"}]}), "bold.symbolset/bold.svg": template({"Bold-M": '<path d="M0 0L9 0L9 -9Z"/>'})}
def directions(): return {"Arrow.imageset/Contents.json": js(imageset([image("a.png", "2x"), image("b.png", "2x", language_direction="left-to-right")])), "Arrow.imageset/a.png": flat(4, 4, (1, 2, 3)), "Arrow.imageset/b.png": flat(4, 4, (3, 2, 1))}

def glyphs(version="5.0", style="", more="", **named):
    """A catalogue of one symbol template; named: glyph -> its shapes, "_" for the hyphen in its name."""
    return lambda: symbolset("Odd", template({n.replace("_", "-"): d for n, d in named.items()}, version, style, more))
def ways(make): return {f"{w}_S": make(i) for i, w in enumerate(("Ultralight", "Regular", "Black"))}  # a variable template
def slab(w=60, h=40, more=""): return f'<path d="M0 0L0 -{h}L{w} -{h}L{w} 0Z"{more}/>'
def unguided(name, data): return lambda: {n: d.replace(f"margin-{name}".encode(), b"margin-Other") for n, d in data().items()}
FAINT = "the picture can differ from actool's in single pixels"; DAMAGED = "unsupported or damaged drawing"

REFUSED = {"svg-broken": (one("a.svg", b"<svg"), "watch", "SVG"),
           "png-broken": (one("a.png", b"\x89PNG\r\n\x1a\n"), "ios", "PNG"), "symbol-headless": (headless, "ios", "Regular weight Medium size"),
           "symbol-size": (lambda: {n: d.replace(b'y1="1055.541" y2="1055.541"', b'y1="1126" y2="1126"') for n, d in symbols().items() if n.startswith("bars.symbolset")}, "ios", "has too small a point size"),
           "symbol-guide": (lambda: {n: d.replace(b"Capline-L", b"Other-L") for n, d in symbols().items() if n.startswith("bars.symbolset")}, "mac", "missing a capline guide for Capline-L"),
           "symbol-stroke": (glyphs(**ways(lambda i: slab(60 + i, more=' class="monochrome-0" stroke-width="5.88235"'))), "ios", "stroke width 5.88235 in a layer of a variable template"),
           "symbol-flat": (glyphs(Regular_M='<path d="M0 0L60 0"/>'), "tv", "glyph without height"), "symbol-shape": (lambda: {n: re.sub(rb'<g id="(\w+-S)"([^>]*)>(<path )(.*?/>)</g>', rb'<path id="\1"\2 \4', d) for n, d in glyphs(**ways(lambda i: slab(60 + i)))().items()}, "mac", "glyph that is no group"),
           "symbol-style": (glyphs(Regular_M=slab(more=' class="a"'), style=".a{transform:scale(2)}"), "tv", "style of a symbol that moves or sizes a shape"), "symbol-new": (glyphs("8.0", Regular_M=slab()), "watch", "Template format 8.0 is newer"),
           "symbol-tree": (glyphs(**ways(lambda i: slab(60 + i)), style=".monochrome-0{opacity:1}", more='<g id="LayerTree"><g class="monochrome-0"/></g>'), "vision", "layer tree without numbers"),
           "symbol-points": (glyphs(Ultralight_S=slab() + slab(9), Regular_S=slab(61), Black_S=slab(62) + slab(9)), "mac", "do not have the same points"),
           "symbol-margins": (unguided("Regular-M", glyphs(Regular_M=slab())), "ios", "missing margin guides"),
           "svg-damaged": (one("a.svg", svg('<path d="M1 1L1e999 4L3 7Z"/>')), "ios", DAMAGED), "pdf-damaged": (one("a.pdf", pdf("9 J 1 1 m 5 5 l S", 9, 9)), "mac", DAMAGED),
           "svg-endless": (one("a.svg", SVG.format("1e999", 1, "9 9", "").encode()), "watch", DAMAGED),
           "svg-dashes": (one("a.svg", svg('<path d="M1 1L8 8" stroke="red" stroke-width="3" stroke-dasharray=".001"/>')), "ios", DAMAGED),
           "svg-dashes-round": (one("a.svg", svg('<path d="M1 1L8 8" stroke="red" stroke-width="3" stroke-linecap="round" stroke-dasharray=".02"/>')), "ios", DAMAGED),
           "symbol-damaged": (glyphs(Regular_M=slab(more=' class="a"'), style=".a{foo:b]]&gt;c}"), "ios", DAMAGED),  # the end of a CDATA section, which the text of a document cannot have
           "json-type": (lambda: {"One.imageset/Contents.json": js(imageset([{**image("a.png"), "scale": None}])), "One.imageset/a.png": flat(4, 4, (1, 2, 3))}, "mac", "'scale' in 'images' has a value of the wrong type"),
           "json-late": (lambda: {**one("a.png", flat(4, 4, (1, 2, 3)))(), "Comp.complicationset/Contents.json": js({"info": INFO, "assets": [{"idiom": "watch", "role": 5, "filename": "Circular.imageset"}]}),
                                   "Comp.complicationset/Circular.imageset/Contents.json": js(imageset([image("b.png", "2x", "watch")])), "Comp.complicationset/Circular.imageset/b.png": flat(4, 4, (3, 2, 1))}, "ios", "'role' in 'assets' has a value of the wrong type"),  # a kind that iOS leaves out, read for the warnings alone
           "json-nan": (lambda: {"One.imageset/Contents.json": b'{"images": [], "info": {"version": NaN}}'}, "tv", "NaN is not valid JSON"),
           "device-mac": (one("a.png", flat(4, 4, (1, 2, 3))), "ios", "target device 'mac' in a car for iOS"), "device-odd": (one("a.png", flat(4, 4, (1, 2, 3))), "tv", "unknown target device 'foo'"),
           "stickers-bad-grid": (lambda: {"Pack.stickerpack/Contents.json": js({"info": INFO, "properties": {"grid-size": "invalid"}})}, "ios", "grid-size")}

NOTED = {"pdf-text": (one("a.pdf", pdf("BT /F1 12 Tf (a) Tj ET", 9, 9)), "ios", "PDF text rendered with built-in glyph outlines on Linux"),
         "pdf-cmyk": (one("a.pdf", pdf("1 0 0 0 k 0 0 5 5 re f", 9, 9)), "mac", "CMYK colour converted to sRGB on Linux"),
         "pdf-image": (one("a.pdf", pdf("BI /W 1 /H 1 /CS /RGB /BPC 8 ID rgb EI", 9, 9)), "tv", "PDF inline image converted to vector runs on Linux"),
         "svg-filter": (one("a.svg", svg('<defs><filter id="f"><feGaussianBlur stdDeviation="1"/></filter></defs><rect width="4" height="4" filter="url(#f)"/>')), "ios", FAINT),
         "svg-text": (one("a.svg", svg('<text x="0" y="7" font-size="7">a</text>')), "vision", FAINT),
         "svg-wide": (one("a.svg", SVG.format(70000, 1, "70000 1", "").encode()), "tv", FAINT),
         "curves": (curves, "ios", FAINT), "group-edge": (one("a.svg", SVG.format(9.4, 9, "9.4 9", '<g opacity=".5"><path d="M0 0h20v20h-20z"/></g>').encode()), "ios", FAINT), "shape-edge": (one("a.svg", SVG.format(10.5, 10.5, "10.5 10.5", '<rect x="2" y="2" width="20" height="6" fill="red" stroke="blue" stroke-width=".25" stroke-dasharray="16 4 2 4 16 4 2 4" stroke-dashoffset="-2" opacity=".5"/>').encode()), "ios", FAINT), "symbol-arc": (glyphs(Regular_M=slab(), Bold_M='<path d="M0 0L40 0A20 20 0 0 1 0 -20Z"/>'), "ios", FAINT), "symbol-guess": (unguided("Bold-L", glyphs(**ways(lambda i: slab(60 + i)), Bold_L=slab(80))), "ios", FAINT),
         "symbol-round": (glyphs(**ways(lambda i: f'<rect x="1" y="-41" width="{60 + i}" height="40" rx="0"/>')), "ios", FAINT), "symbol-far": (glyphs(**ways(lambda i: slab(3100 + i))), "ios", FAINT), "pdf-grey": (one("a.pdf", pdf("0.25 g 1 1 6 6 re f", 9, 9)), "ios", "the copy of this PDF file in the car can differ from actool's: it has a plain grey profile"), "dynamic-type": (lambda: {"Log.dataset/Contents.json": js({"info": INFO, "data": [{"filename": "a.csv", "idiom": "universal"}]}), "Log.dataset/a.csv": b"a,b\n1,2\n"}, "mac", "inferred from the file extension"),
         "small-icon": (lambda: iconset("AppIcon", [("a.png", 16, 1, {"idiom": "mac"}), ("b.png", 32, 1, {"idiom": "mac"})]), "mac", "actool enlarges this icon"), "directions": (directions, "ios", "another one from run to run"),
         "lossy": (lambda: {"One.imageset/Contents.json": js(imageset([image("a.png")], **{"compression-type": "lossy"})), "One.imageset/a.png": flat(8, 8, (200, 40, 30))}, "watch", "compresses the pictures of this set with loss"), "astc": (textures, "ios", "come from another encoder")}

ALLOWED_NOTES = {
    "launch-two": (lambda: {f"{at}/{n}": d for at in "AB" for n, d in {"Contents.json": js({"info": INFO}), **launch()}.items()}, "tv", "additional launch image set"),
    "nestedicon": (lambda: {**iconset("AppIcon", [("a.png", 60, 2, {"idiom": "iphone"})]), "I/Contents.json": js({"info": INFO, "properties": {"provides-namespace": True}}), **{f"I/{n}": d for n, d in iconset("AppIcon", [("b.png", 76, 2, {"idiom": "ipad"})]).items()}}, "ios", "is nested inside a namespace folder"),
    "vision-one-layer": (lambda: {
        "AppIcon.solidimagestack/Contents.json": js({"info": INFO, "layers": [{"filename": "Front.solidimagestacklayer"}]}),
        "AppIcon.solidimagestack/Front.solidimagestacklayer/Contents.json": js({"info": INFO}),
        "AppIcon.solidimagestack/Front.solidimagestacklayer/Content.imageset/Contents.json": js({"info": INFO, "images": [{"filename": "a.png", "idiom": "vision", "scale": "2x"}]}),
        "AppIcon.solidimagestack/Front.solidimagestacklayer/Content.imageset/a.png": flat(1024, 1024, (40, 80, 160)),
    }, "vision", "single-layer visionOS app icon"),
}

# ---- the checks ----
def normal(car):
    """A car with the version of Xcode 27.0 in the author string and the renderer tag of a Mac with a GPU: Apple's cars were made with Xcode 27.1 on Linux."""
    author = b"Xcode 27.0 (27A266a) via AssetCatalogAgent-AssetRuntime"; m = re.search(rb"Xcode 27\.\d \([0-9A-Za-z]+\) via AssetCatalogAgent-AssetRuntime", car)
    if m: n = max(len(author), len(m[0])); car = car[:m.start()] + author.ljust(n, b"\0") + car[m.start() + n:]
    return car.replace(b"[IR-120(sw)]", b"[IR-120(hw)]")

def rest(code, partial, stdout, *folders, loose={}):
    """What the second digest covers: the exit code, the partial Info.plist, the listing without the folder names and the icon files next to the car. The lines of a section are sorted: actool takes the entries of a set in a
    random order."""
    for f in folders: stdout = stdout.replace(f, "@"); loose = {n: d.replace(f.encode(), b"@") for n, d in loose.items()}  # the index of the symbols names its catalogue
    stdout = "".join("".join(sorted(p.splitlines(True), key=lambda l: (l == "\n", l))) for p in re.split(r"(?m)^(/\* .* \*/\n)", stdout))
    return repr((code, json.dumps(plistlib.loads(partial), sort_keys=True) if partial else None, stdout) + ((sorted((n, sha(d)) for n, d in loose.items()),) if loose else ())).encode()

def compile_case(kind, plat, strict=False):
    """(first 16 hex digits of the SHA-256 of the car, the same of the rest, the notes) as the stand-in writes them; for REFUSED and NOTED (exit code, has it written no car, what it said)."""
    os.environ["INIX_ACTOOL_STRICT"] = "1" if strict else "0"; out, err = io.StringIO(), io.StringIO()
    import actool, unicar
    want = EXPECTED.get(f"{kind}-{plat}"); unicar.APPEARANCE_ORDER[0] = want[2] if want and len(want) > 2 else None
    with tempfile.TemporaryDirectory(prefix="unified-") as tmp:
        tmp = os.path.realpath(tmp); cat = write(os.path.join(tmp, "in", kind + ".xcassets"), (CATALOGUES.get(kind) or REFUSED.get(kind) or NOTED.get(kind) or ALLOWED_NOTES[kind])[0]()); d = os.path.join(tmp, "out"); plist = os.path.join(tmp, "partial.plist")
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try: code = actool.main([cat, "--compile", d, *arguments(kind, plat), *symbolfiles(kind, d), "--output-partial-info-plist", plist])
            except SystemExit as e: code = e.code
        files = {n: open(os.path.join(d, n), "rb").read() for n in os.listdir(d)} if os.path.isdir(d) else {}; car = files.pop("Assets.car", None)
        if kind not in CATALOGUES: return (code, car is None, err.getvalue() + (out.getvalue() if kind in ALLOWED_NOTES else ""))
        return (sha(car)[:16] if car else None, sha(rest(code, open(plist, "rb").read() if os.path.exists(plist) else None, out.getvalue(), cat, os.path.join(d, ""), plist, loose=files))[:16], err.getvalue().strip()[-300:])

GLASS = "the pictures of the icon do not have the glass"
BUNDLE = {"ios": ({"Assets.car", "My Icon60x60@2x.png", "My Icon76x76@2x~ipad.png"}, GLASS), "mac": ({"Assets.car", "My Icon.icns"}, GLASS), "catalyst": ({"Assets.car", "My Icon.icns"}, GLASS),
          "tv": (set(), "this Icon Composer icon is not in the car"), "vision": (set(), ""), "watch": ({"Assets.car"}, GLASS), "watch+set": ({"Assets.car"}, "this Icon Composer icon is not in the car")}  # the files that belong to an Icon Composer bundle, None for an error, and what the stand-in says; +set: beside an app icon set of the same name

def bundle_case(target, strict):
    """What is wrong with the run for an Icon Composer bundle; a picture of one colour takes the place of the slow one. Where the result is not that of actool, the stand-in has to say so, and to refuse the bundle in strict mode."""
    os.environ["INIX_ACTOOL_STRICT"] = "1" if strict else "0"; err = io.StringIO(); plat = target.removesuffix("+set")
    import actool, iconcar
    real, iconcar.render = iconcar.render, lambda *a, **k: bytes((51, 102, 153, 255)) * (1 << 20)
    try:
        with tempfile.TemporaryDirectory(prefix="unified-") as tmp:
            icon, d, plist = (os.path.join(tmp, n) for n in ("My Icon.icon", "out", "partial.plist")); os.makedirs(os.path.join(icon, "Assets")); open(os.path.join(icon, "icon.json"), "w").write('{"fill": {"solid": "srgb:0.2,0.4,0.6,1.0"}, "groups": []}')
            docs = [icon] if plat == target else [write(os.path.join(tmp, "in.xcassets"), iconset("My Icon", [("a.png", 1024, None, {"idiom": "universal", "platform": "watchos"})])), icon]
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err): code = actool.main([*docs, "--compile", d, "--app-icon", "My Icon", *arguments("bundle", plat), "--output-partial-info-plist", plist])
            files = {n: os.path.getsize(os.path.join(d, n)) for n in os.listdir(d)} if os.path.isdir(d) else {}; keys = str(plistlib.load(open(plist, "rb"))) if os.path.exists(plist) else ""
    finally: iconcar.render = real
    has, says = BUNDLE[target]; want = (1, set(), False) if has is None or strict and says else (0, has, bool(has))
    return "" if (code, set(files), "'CFBundleIconName': 'My Icon'" in keys) == want and all(files.values()) and says in err.getvalue() else f"exit {code}, {files}, {keys}: {err.getvalue()[-300:]}"

def module(name):
    import heicfile, jpegfile, pdfdraw, stickercar, svgdraw, symbolcar, syscolours, vectorcar, vraster, vstroke  # by name: scripts/runner/run.py reads the imports to find the files that this cell needs
    locals()[name].self_test(); return "ok"

def namesakes():
    """What is wrong with the symbol files for an image set and a symbol set of one name: actool writes one member into the Swift file and does not warn there, but the header has both and a warning (dm-every-s)."""
    import actool
    with tempfile.TemporaryDirectory(prefix="unified-") as tmp:
        cat = write(os.path.join(tmp, "in.xcassets"), {**one("a.png", flat(4, 4, (1, 2, 3)))(), **symbolset("One", template({"Regular-M": slab()}))}); err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err): code = actool.main([cat, "--compile", tmp, *arguments("assetnames", "ios"), *symbolfiles("assetnames", tmp)])
        got = [open(os.path.join(tmp, f)).read().count(s) if os.path.exists(os.path.join(tmp, f)) else None for f, s in (("a.swift", '(name: "One"'), ("a.swift", "#warning"), ("a.h", "#warning"))]
    return "" if (code, got) == (0, [1, 0, 1]) else f"exit {code}, members and warnings {got}: {err.getvalue()[-300:]}"

def places():
    """What is wrong with the choice between two sets of one name, in two folders or in two catalogues. The first by its path inside the catalogue is in the car, then the one of the first catalogue by name. The order on the command line does not
    count, nor do the folders of the catalogues, unless these have one name (qq-*, qr-*). The index of the symbols names the set that is in the car (qs-*), and the images of the brand asset that is in the car (tb-dirs)."""
    import actool, unicar
    def indexed(options, out):
        with contextlib.redirect_stdout(io.StringIO()): code = actool.main([*options, "--compile", out, "--generate-asset-symbol-index", os.path.join(out, "i.plist")])
        return None if code else [os.path.join(e["catalogPath"], e["relativePath"][2:]) for e in plistlib.load(open(os.path.join(out, "i.plist"), "rb"))["images"]]
    bad = []; TEXT = {"filename": "d.txt", "idiom": "universal", "universal-type-identifier": "public.plain-text"}
    for case in ((("In", "Icons 2/"), ("In", "Icons/")), (("B", "R/"), ("A", "")), (("B", "Icons/"), ("A", "Icons/z/")), (("y/Art", ""), ("x/Zed", "")), (("x/Same", ""), ("y/Same", ""))):  # (catalogue, folder), the set that wins first
        with tempfile.TemporaryDirectory(prefix="unified-") as tmp:
            cats = {}
            for i, (cat, at) in enumerate(case):
                cats.setdefault(cat, {}).update({f"{at}a.imageset/Contents.json": js(imageset([image(f"place{i}.png", "2x")])), f"{at}a.imageset/place{i}.png": flat(4, 4, (90 * i, 2, 3)), f"{at}d.dataset/Contents.json": js({"info": INFO, "data": [TEXT]}), f"{at}d.dataset/d.txt": b"text %d" % i})
            docs = [write(os.path.join(tmp, cat + ".xcassets"), files) for cat, files in cats.items()]
            for way in (docs, docs[::-1]):
                out = tempfile.mkdtemp(dir=tmp)
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err: code = actool.main([*way, "--compile", out, *arguments("images", "ios")])
                car = b"" if code else open(os.path.join(out, "Assets.car"), "rb").read(); got = [[i for i in (0, 1) if t % i in car] for t in (b"place%d.png", b"text %d")]
                if got != [[0], [0]]: bad.append(f"{case}: exit {code}, image and data of the places {got} {err.getvalue()[-200:]}")
                got = indexed([*way, *arguments("images", "ios")], tempfile.mkdtemp(dir=tmp)); want = [os.path.join(tmp, case[0][0] + ".xcassets", case[0][1] + "a.imageset")]
                if got != want: bad.append(f"{case}: the index of the symbols has {got}")
    with tempfile.TemporaryDirectory(prefix="unified-") as tmp:
        got = indexed([cat := write(os.path.join(tmp, "In.xcassets"), doublesets()), *arguments("doublesets", "tv")], tmp)
        if not got or not all(p.startswith(os.path.join(cat, "A", "AppIcon.brandassets", "")) for p in got): bad.append(f"two brand assets: the index of the symbols has {got}")
        got = indexed([write(os.path.join(tmp, "Watch.xcassets"), {**complications(), "Comp.brandassets/Contents.json": js({"info": INFO, "assets": []})}), *arguments("complications", "watch")], tmp)
        if not got: bad.append("a brand asset with the name of the complication set hides the symbols of its images")
    car = unicar.Car(unicar.PLATS["ios"], "17.0"); car.facets = {str(i): {unicar.IDENT: i} for i in range(1, 1 << 16)}
    try: bad.append(f"no identifier is free, but the car has {car.facet('One')}")
    except unicar.CarError as e:
        if "identifiers" not in e.msg: bad.append(f"no identifier is free: {e.msg}")
    return "; ".join(bad)

def iconfolder():
    """What is wrong with the icon of an app for the Mac whose set is in a folder of the catalogue: the icon file has to be that of a set at the top, and in a plain folder the names too. In a folder with a namespace the same holds for macOS (ns-mac);
    Mac Catalyst has the error of iOS."""
    import actool
    old_strict = os.environ.get("INIX_ACTOOL_STRICT")
    os.environ["INIX_ACTOOL_STRICT"] = "0"
    try:
        made = iconset("AppIcon", [(f"{pt}@{s}.png", pt, s, {"idiom": "mac"}) for pt in (16, 32, 128, 256, 512) for s in (1, 2)]); bad = []
        for plat in "mac", "catalyst":
            got = []
            for folder, props in ("", {}), ("Icons/", {}), ("Icons/", {"properties": {"provides-namespace": True}}):
                with tempfile.TemporaryDirectory(prefix="unified-") as tmp, contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
                    cat = write(os.path.join(tmp, "in.xcassets"), {**{folder + n: d for n, d in made.items()}, folder + "Contents.json": js({"info": INFO, **props})}); out = os.path.join(tmp, "out"); os.mkdir(out)
                    code = actool.main([cat, "--compile", out, *arguments("mixicon", plat), "--output-partial-info-plist", os.path.join(tmp, "p.plist")]); files = {n: hashlib.sha256(open(os.path.join(tmp, n), "rb").read()).hexdigest()[:16] for n in ["p.plist", *("out/" + f for f in sorted(os.listdir(out)) if f != "Assets.car")] if os.path.exists(os.path.join(tmp, n))}
                got.append((code, err.getvalue().replace(tmp, ""), files))
            (_, _, top), _, (code, says, named) = got; icon = "out/AppIcon.icns"
            if got[0] != got[1] or icon not in top or named.get(icon) != top[icon]: bad.append(f"{plat}: at the top {got[0]}, in a folder {got[1]}, in a folder with a namespace {got[2]}")
        return "; ".join(bad)
    finally:
        if old_strict is None: os.environ.pop("INIX_ACTOOL_STRICT", None)
        else: os.environ["INIX_ACTOOL_STRICT"] = old_strict

def padnames():
    """What is wrong with the names of the icon files in the partial Info.plist: actool lists names for the iPad only when there is a file for the iPad, and the names of the other files come first (l-phone, sl-look3-ios)."""
    import actool
    got = []; want = [[["60x60"], []], [["60x60", "1024x1024"], ["60x60", "1024x1024", "76x76"]]]
    for entries, more in (([("a.png", 60, 2, {"idiom": "iphone"}), ("b.png", 1024, 1, {"idiom": "ios-marketing"})], []), ([(f"{n}{pt}.png", pt, s, look(v)) for n, v in (("a", None), ("b", "dark")) for pt, s in ((60, 2), (1024, None))], ["--standalone-icon-behavior", "all"])):
        with tempfile.TemporaryDirectory(prefix="unified-") as tmp, contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            plist = os.path.join(tmp, "p.plist"); actool.main([write(os.path.join(tmp, "in.xcassets"), iconset("AppIcon", entries)), "--compile", tmp, *arguments("mixicon", "ios"), *more, "--output-partial-info-plist", plist])
            with open(plist, "rb") as f: p = plistlib.load(f)
        got.append([[n.removeprefix("AppIcon") for n in p[k]["CFBundlePrimaryIcon"].get("CFBundleIconFiles", ())] for k in ("CFBundleIcons", "CFBundleIcons~ipad")])
    return "" if got == want else f"{got}, not {want}"

def security():
    """Regression tests for catalogue path containment, regular-file checks, parser DoS/ReDoS bounds, pixel/decompression caps, CR escaping and symlink loops (mo-u65lcr)."""
    import actool, symbols, time, zlib
    bad = []
    def run_cat(files, plat="iphoneos", extra=(), setup=None):
        with tempfile.TemporaryDirectory(prefix="sec-") as tmp, contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
            cat = write(os.path.join(tmp, "A.xcassets"), {"Contents.json": js({"info": INFO}), **files})
            if setup: setup(tmp, cat)
            out = os.path.join(tmp, "out"); os.mkdir(out)
            t0 = time.monotonic()
            try: code = actool.main([cat, "--compile", out, "--platform", plat, "--minimum-deployment-target", "15.0", *extra])
            except SystemExit as e: code = e.code if isinstance(e.code, int) else 1
            dt = time.monotonic() - t0
            car = open(os.path.join(out, "Assets.car"), "rb").read() if os.path.exists(os.path.join(out, "Assets.car")) else None
            return code, car, err.getvalue(), dt
    def pdf_doc(content, extra=b"", res=b"", box=b"0 0 8 8", flt=b""):
        return b"%%PDF-1.4\n1 0 obj\n<</Type/Catalog/Pages 2 0 R>>\nendobj\n2 0 obj\n<</Type/Pages/Kids[3 0 R]/Count 1>>\nendobj\n3 0 obj\n<</Type/Page/Parent 2 0 R/MediaBox[%s]/Resources<<%s>>/Contents 4 0 R>>\nendobj\n4 0 obj\n<<%s/Length %d>>\nstream\n%s\nendstream\nendobj\n%strailer\n<</Root 1 0 R>>\n" % (box, res, flt, len(content), content, extra)
    ch = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    raw_png = lambda h, d: b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", h) + ch(b"IDAT", d) + ch(b"IEND", b"")
    svg_doc = lambda b, a='width="8" height="8"': f'<svg xmlns="http://www.w3.org/2000/svg" {a}>{b}</svg>'.encode()
    # F1 & F4: path traversal, symlink escape, and device-file reads
    for tag, fn in (("abs", "/etc/hosts"), ("rel", "../../../outside.txt"), ("devzero", "/dev/zero")):
        code, car, _, _ = run_cat({"D.dataset/Contents.json": js({"data": [{"idiom": "universal", "filename": fn}], "info": INFO})},
                                  setup=lambda tmp, cat: open(os.path.join(tmp, "outside.txt"), "w").write("SECRET-OUTSIDE"))
        if code == 0 or car is not None: bad.append(f"dataset {tag} accepted (rc={code})")
    code, car, _, _ = run_cat({"D.dataset/Contents.json": js({"data": [{"idiom": "universal", "filename": "x.txt"}], "info": INFO})},
                              setup=lambda tmp, cat: (open(os.path.join(tmp, "outside.txt"), "w").write("SECRET-OUTSIDE"), os.symlink(os.path.join(tmp, "outside.txt"), os.path.join(cat, "D.dataset", "x.txt"))))
    if code == 0 or car is not None: bad.append(f"dataset symlink escape accepted (rc={code})")
    with tempfile.TemporaryDirectory(prefix="sec-icon-") as tmp, contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        open(os.path.join(tmp, "outside.svg"), "wb").write(svg_doc('<rect width="1" height="1"/>'))
        icon = os.path.join(tmp, "My.icon"); os.makedirs(os.path.join(icon, "Assets")); out = os.path.join(tmp, "out"); os.mkdir(out)
        open(os.path.join(icon, "icon.json"), "wb").write(js({"fill": {"solid": "srgb:0.2,0.4,0.6,1.0"}, "groups": [{"layers": [{"image-name": "../../outside.svg"}]}]}))
        if actool.main([icon, "--compile", out, "--platform", "iphoneos", "--minimum-deployment-target", "17.0", "--app-icon", "My"]) == 0: bad.append("icon traversal accepted")
        open(os.path.join(icon, "Assets", "a.svg"), "wb").write(svg_doc('<rect width="1024" height="1024"/>', 'width="1024" height="1024"'))
        open(os.path.join(icon, "icon.json"), "wb").write(js({"fill": {"solid": "srgb:0.2,0.4,0.6,1.0"}, "groups": [{"layers": [{"image-name": "a.svg", "position": {"scale": 5000, "translation-in-points": [0, 0]}}]}]}))
        if actool.main([icon, "--compile", out, "--platform", "iphoneos", "--minimum-deployment-target", "17.0", "--app-icon", "My"]) == 0: bad.append("icon scale 5000 accepted")
    # F2: ReDoS / exponential expansion / quadratic loops
    img_cat = lambda fn, blob: {"I.imageset/Contents.json": js({"images": [{"idiom": "universal", "filename": fn}], "info": INFO}), f"I.imageset/{fn}": blob}
    for tag, files, must_fail in (
        ("svg-transform-spaces", img_cat("a.svg", svg_doc(f'<rect width="1" height="1" transform="{" " * 6000}"/>')), False),
        ("svg-style-spaces", img_cat("a.svg", svg_doc(f'<style>{" " * 6000}</style><rect width="1" height="1"/>')), False),
        ("svg-use-bomb", img_cat("a.svg", svg_doc('<defs><g id="a0"><path d="M0 0h1v1z"/></g>' + "".join(f'<g id="a{i}"><use href="#a{i - 1}"/><use href="#a{i - 1}"/></g>' for i in range(1, 39)) + '</defs><use href="#a38"/>')), True),
        ("pdf-form-bomb", img_cat("a.pdf", pdf_doc(b"/F Do", b"".join(b"%d 0 obj\n<</Subtype/Form/BBox[0 0 8 8]/Resources<</XObject<</F %d 0 R>>>>/Length %d>>\nstream\n%s\nendstream\nendobj\n" % (5 + i, 6 + i, len(c), c) for i in range(19) for c in [b"/F Do " * 8 if i < 18 else b"0 g 1 1 2 2 re f"]), b"/XObject<</F 5 0 R>>")), True),
        ("pdf-xref-huge", img_cat("a.pdf", (lambda b: b + b"xref\n0 99999999999\ntrailer\n<</Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % len(b))(pdf_doc(b"0 g 1 1 2 2 re f"))), False),
        ("pdf-xrefstm-zero-w", img_cat("a.pdf", (lambda b: b + b"5 0 obj\n<</Type/XRef/W[0 0 0]/Index[0 99999999999]/Size 99999999999/Root 1 0 R/Length 0>>\nstream\n\nendstream\nendobj\nstartxref\n%d\n%%%%EOF" % len(b))(pdf_doc(b"0 g 1 1 2 2 re f"))), False),
        ("jpeg-exif-repeat", img_cat("a.jpg", (lambda seg: b"\xff\xd8" + seg(0xe1, b"Exif\0\0II*\0" + struct.pack("<IH", 8, 5000) + b"".join(struct.pack("<HHII", 0x8769, 4, 1, 8) for _ in range(5000)) + bytes(4)) + seg(0xc0, struct.pack(">BHHB", 8, 8, 8, 3) + bytes(9)) + b"\xff\xda\0\2scan")(lambda m, b: bytes((0xff, m)) + struct.pack(">H", len(b) + 2) + b)), False),
        ("json-redos", {"I.imageset/Contents.json": ('{"images":[],}"' + '\\"' * 50000).encode()}, True),
    ):
        code, _, _, dt = run_cat(files)
        if dt > 5.0: bad.append(f"{tag} took {dt:.2f}s")
        if must_fail and code == 0: bad.append(f"{tag} accepted")
    # F3 & F6: oversized allocations & decompression bombs
    z_bomb = (lambda c: b"".join(c.compress(bytes(1 << 20)) for _ in range(64)) + c.flush())(zlib.compressobj(9))
    for tag, files, plat in (
        ("svg-huge", img_cat("a.svg", svg_doc('<rect width="1" height="1"/>', 'width="21000" height="21000"')), "iphoneos"),
        ("pdf-box-huge", img_cat("a.pdf", pdf_doc(b"0 g 1 1 2 2 re f", box=b"0 0 21000 21000")), "iphoneos"),
        ("pdf-flate-bomb", img_cat("a.pdf", pdf_doc(zlib.compress(z_bomb, 9), flt=b"/Filter[/FlateDecode/FlateDecode]")), "iphoneos"),
        ("png-1bit-huge", img_cat("a.png", raw_png(struct.pack(">IIBBBBB", 60000, 60000, 1, 0, 0, 0, 0), zlib.compress(b"\0"))), "iphoneos"),
        ("png-zlib-bomb", img_cat("a.png", raw_png(struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0), z_bomb)), "iphoneos"),
        ("tv-canvas-huge", {"S.imagestack/Contents.json": js({"info": INFO, "layers": [{"filename": "F.imagestacklayer"}, {"filename": "B.imagestacklayer"}], "properties": {"canvasSize": {"width": 40000, "height": 40000}}}),
                            "S.imagestack/F.imagestacklayer/Contents.json": js({"info": INFO}), "S.imagestack/B.imagestacklayer/Contents.json": js({"info": INFO})}, "appletvos"),
    ):
        code, car, _, _ = run_cat(files, plat=plat)
        if code == 0 or car is not None: bad.append(f"{tag} accepted (rc={code})")
    # F5: CR escaping in symbols._lit
    if "\r" in symbols._lit("a\rb") or symbols._lit("a\rb") != "a\\rb": bad.append("symbols._lit did not escape CR")
    # F7: symlink loop in catalogue
    code, car, _, dt = run_cat({}, setup=lambda tmp, cat: (os.makedirs(os.path.join(cat, "G")), os.symlink(".", os.path.join(cat, "G", "a"))))
    if code == 0 or car is not None or dt > 5.0: bad.append(f"symlink loop rc={code} dt={dt:.2f}s")
    # F1/F6 in launchimage and icnsmac
    code, _, _, _ = run_cat({"Launch.launchimage/Contents.json": js({"images": [{"idiom": "iphone", "orientation": "portrait", "extent": "full-screen", "scale": "2x", "minimum-system-version": "7.0", "filename": "../../../outside.png"}], "info": INFO}),
                             "Launch.launchimage/x.png": b""},
                            extra=["--launch-image", "Launch", "--target-device", "iphone"],
                            setup=lambda tmp, cat: open(os.path.join(tmp, "outside.png"), "wb").write(raw_png(struct.pack(">IIBBBBB", 640, 960, 8, 6, 0, 0, 0), zlib.compress(b"\0"))))
    if code == 0: bad.append("launchimage traversal accepted")
    code, _, _, _ = run_cat({"AppIcon.appiconset/Contents.json": js({"images": [{"idiom": "mac", "size": "16x16", "scale": "1x", "filename": "a.png"}], "info": INFO}),
                             "AppIcon.appiconset/a.png": raw_png(struct.pack(">IIBBBBB", 16, 16, 16, 6, 0, 0, 0), z_bomb)},
                            plat="macosx", extra=["--app-icon", "AppIcon"])
    if code == 0: bad.append("mac appicon 16-bit zlib bomb accepted")
    # B1: confinement refusal must NOT fall back to INIX_VIRAPTOR_ACTOOL
    with tempfile.TemporaryDirectory(prefix="sec-vir-") as tmp, contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        fake = os.path.join(tmp, "fake_viraptor.sh")
        marker = os.path.join(tmp, "invoked")
        open(fake, "w").write(f"#!/bin/sh\ntouch {marker!r}\nexit 0\n")
        os.chmod(fake, 0o755)
        open(os.path.join(tmp, "outside.png"), "wb").write(raw_png(struct.pack(">IIBBBBB", 8, 8, 8, 6, 0, 0, 0), zlib.compress(b"\0")))
        cat = write(os.path.join(tmp, "A.xcassets"), {"Contents.json": js({"info": INFO}),
                                                       "I.imageset/Contents.json": js({"images": [{"idiom": "universal", "filename": "../../outside.png"}], "info": INFO})})
        out = os.path.join(tmp, "out"); os.mkdir(out)
        old_v = os.environ.get("INIX_VIRAPTOR_ACTOOL"); old_s = os.environ.get("INIX_ACTOOL_STRICT")
        try:
            os.environ["INIX_VIRAPTOR_ACTOOL"] = fake; os.environ.pop("INIX_ACTOOL_STRICT", None)
            rc = actool.main([cat, "--compile", out, "--platform", "iphoneos", "--minimum-deployment-target", "15.0"])
        finally:
            if old_v is None: os.environ.pop("INIX_VIRAPTOR_ACTOOL", None)
            else: os.environ["INIX_VIRAPTOR_ACTOOL"] = old_v
            if old_s is not None: os.environ["INIX_ACTOOL_STRICT"] = old_s
        if rc == 0 or os.path.exists(marker): bad.append(f"viraptor fallback triggered on confinement refusal (rc={rc})")
    # B2/S1/S2/S3: PDF W[1 0 0] xref, repeated /Contents, CSS unclosed /*, SVG number ReDoS, SVG <use> path-segment bomb
    for tag, files, must_fail in (
        ("pdf-xrefstm-w1", img_cat("a.pdf", (lambda b: b + b"5 0 obj\n<</Type/XRef/W[1 0 0]/Index[0 2000000]/Size 2000000/Root 1 0 R/Filter/FlateDecode/Length %d>>\nstream\n%s\nendstream\nendobj\nstartxref\n%d\n%%%%EOF" % (len(zlib.compress(b"\0" * 2000000)), zlib.compress(b"\0" * 2000000), len(b)))(pdf_doc(b"0 g 1 1 2 2 re f"))), True),
        ("svg-css-comment-redos", img_cat("a.svg", svg_doc(f'<style>{"/* " * 8000}</style><rect width="1" height="1"/>')), False),
        ("svg-num-redos", img_cat("a.svg", svg_doc(f'<rect width="1{" " * 20000}x" height="1"/>')), False),
        ("svg-use-seg-bomb", img_cat("a.svg", svg_doc('<defs><path id="p" d="M0 0' + 'L1 1' * 2000 + '"/></defs>' + '<use href="#p"/>' * 200)), True),
    ):
        code, _, _, dt = run_cat(files)
        if dt > 5.0: bad.append(f"{tag} took {dt:.2f}s")
        if must_fail and code == 0: bad.append(f"{tag} accepted")
    # R1: passing the same catalogue twice with a plain folder must NOT report symlink loop,
    # while a symlink DAG fan-out inside one catalogue MUST be refused immediately
    with tempfile.TemporaryDirectory(prefix="sec-dup-") as tmp, contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
        cat = write(os.path.join(tmp, "A.xcassets"), {"Contents.json": js({"info": INFO}), "G/Contents.json": js({"info": INFO}),
                                                       "G/C.colorset/Contents.json": js({"colors": [{"idiom": "universal", "color": {"color-space": "srgb", "components": {"red": "1", "green": "0", "blue": "0", "alpha": "1"}}}], "info": INFO})})
        out = os.path.join(tmp, "out"); os.mkdir(out)
        rc = actool.main([cat, cat, "--compile", out, "--platform", "iphoneos", "--minimum-deployment-target", "15.0"])
        if rc != 0 or "symlink loop" in err.getvalue(): bad.append(f"duplicate catalogue with folder failed (rc={rc})")
    def mk_dag(tmp, cat):
        for i in range(12):
            g = os.path.join(cat, f"L{i}"); os.makedirs(g, exist_ok=True); open(os.path.join(g, "Contents.json"), "wb").write(js({"info": INFO}))
            if i + 1 < 12:
                for k in ("a", "b"): os.symlink(f"../L{i + 1}", os.path.join(g, k))
    code, _, _, dt = run_cat({}, setup=mk_dag)
    if code == 0 or dt > 2.0: bad.append(f"symlink DAG fan-out rc={code} dt={dt:.2f}s")
    # S3: polygon <use> segment bomb, empty-draw polygon whitespace bomb, dasharray/transform/class-rules bombs & paint url() ReDoS
    for tag, files, must_fail in (
        ("svg-poly-use-bomb", img_cat("a.svg", svg_doc('<defs><polygon id="p" points="' + '0 0 1 1 ' * 5000 + '"/></defs>' + '<use href="#p"/>' * 50)), True),
        ("svg-poly-space-bomb", img_cat("a.svg", svg_doc('<defs><polygon id="p" points="' + ' ' * 200000 + '1"/></defs>' + '<use href="#p"/>' * 20)), True),
        ("svg-dash-use-bomb", img_cat("a.svg", svg_doc('<defs><rect id="r" width="1" height="1" stroke="#000" stroke-dasharray="' + '1 ' * 40000 + '"/></defs>' + '<use href="#r"/>' * 20)), True),
        ("svg-transform-use-bomb", img_cat("a.svg", svg_doc('<defs><rect id="r" width="1" height="1" transform="' + 'translate(0 0) ' * 5000 + '"/></defs>' + '<use href="#r"/>' * 20)), True),
        ("svg-style-selbody-bomb", img_cat("a.svg", svg_doc('<style>' + ','.join(f'.c{i}' for i in range(400)) + '{' + ';'.join(f'k{j}:1' for j in range(200)) + '}</style><rect width="1" height="1"/>')), True),
        ("svg-skipped-use-bomb", img_cat("a.svg", svg_doc('<defs><g id="g0">' + '<a/>' * 20 + '</g>' + ''.join(f'<g id="g{i}">' + f'<use href="#g{i-1}"/>' * 4 + '</g>' for i in range(1, 9)) + '</defs><use href="#g8"/>')), True),
        ("svg-attr-use-bomb", img_cat("a.svg", svg_doc('<defs><rect id="r" width="1" height="1" fill="#' + '0' * 100000 + '"/></defs>' + '<use href="#r"/>' * 40)), True),
        ("svg-clippath-kids-bomb", img_cat("a.svg", svg_doc('<defs><clipPath id="c">' + '<a/>' * 500 + '<rect width="1" height="1"/></clipPath><rect id="r" width="1" height="1" clip-path="url(#c)"/></defs>' + '<use href="#r"/>' * 50)), True),
        ("svg-css-long-val-bomb", img_cat("a.svg", svg_doc('<style>rect{stroke:red;stroke-width:' + '0' * 100000 + '1}</style>' + '<rect width="1" height="1"/>' * 40)), True),
        ("svg-inherit-long-val-bomb", img_cat("a.svg", svg_doc('<g stroke="red" stroke-width="' + '0' * 100000 + '1">' + '<rect width="1" height="1"/>' * 40 + '</g>')), True),
        ("svg-clippath-use-chain-bomb", img_cat("a.svg", svg_doc('<defs><rect id="u0" width="1" height="1"/>' + ''.join(f'<use id="u{i}" href="#u{i-1}"/>' for i in range(1, 200)) + '<clipPath id="c">' + '<use href="#u199"/>' * 400 + '</clipPath></defs><rect width="1" height="1" clip-path="url(#c)"/>')), True),
        ("svg-clippath-url-redos", img_cat("a.svg", svg_doc(f'<rect width="1" height="1" clip-path="url(#{" " * 32000}x"/>')), True),
        ("svg-nested-style-bomb", img_cat("a.svg", svg_doc('<style>' * 200 + ' ' * 4000 + '</style>' * 200 + '<rect width="1" height="1"/>')), True),
        ("svg-clippath-href-bomb", img_cat("a.svg", svg_doc('<defs><clipPath id="c"><use href="' + '#' * 100000 + 'x"/></clipPath><rect id="r" width="1" height="1" clip-path="url(#c)"/></defs>' + '<use href="#r"/>' * 20)), True),
        ("svg-clippath-shape-children", img_cat("a.svg", svg_doc('<defs><clipPath id="c"/><rect id="r" width="1" height="1" clip-path="url(#c)">' + '<a/>' * 2000 + '</rect></defs>' + '<use href="#r"/>' * 50)), False),
        ("svg-clippath-render-reuse", img_cat("a.svg", svg_doc('<defs><clipPath id="c"><path d="M0 0' + 'L8 8 0 8' * 500 + '"/></clipPath></defs><g clip-path="url(#c)">' + '<rect width="1" height="1"/>' * 500 + '</g>')), False),
        ("svg-clippath-layers-reuse", img_cat("a.svg", svg_doc('<defs><clipPath id="c"><path d="M0 0' + 'L8 8 0 8' * 2000 + '"/></clipPath></defs><g clip-path="url(#c)">' + '<g opacity=".5"><rect width="1" height="1"/><rect width="1" height="1"/></g>' * 200 + '</g>')), False),
        ("pdf-clippath-render-reuse", img_cat("a.pdf", pdf_doc(zlib.compress(b"0 0 m " + b"8 8 l 0 8 l " * 3000 + b"h W n " + b"0 0 1 1 re f " * 1000, 9), flt=b"/Filter/FlateDecode")), False),
        ("pdf-clippath-sync-bomb", img_cat("a.pdf", pdf_doc(zlib.compress(b"0 0 m " + b"8 8 l 0 8 l " * 3000 + b"h W n " + b"".join(f"q 0 0 {i % 7 + 1} 8 re W n 0 0 1 1 re f Q ".encode() for i in range(100)), 9), flt=b"/Filter/FlateDecode")), True),
        ("pdf-clippath-accum", img_cat("a.pdf", pdf_doc(zlib.compress(b"0 0 m 8 8 l 0 8 l h W n 0 0 1 1 re f " * 300, 9), flt=b"/Filter/FlateDecode")), False),
        ("svg-paint-url-redos", img_cat("a.svg", svg_doc(f'<rect width="1" height="1" fill="url(#{" " * 16000}x"/>')), True),
        ("pdf-nested-array-bomb", img_cat("a.pdf", pdf_doc(zlib.compress(b"[" + b"1 " * 600000 + b"]", 9), flt=b"/Filter/FlateDecode")), True),
        ("pdf-a85-z-bomb", img_cat("a.pdf", pdf_doc(zlib.compress(b"z" * (9 << 20), 9), flt=b"/Filter[/FlateDecode/ASCII85Decode]")), True),
    ):
        code, _, _, dt = run_cat(files)
        if dt > 2.0: bad.append(f"{tag} took {dt:.2f}s")
        if must_fail and code == 0: bad.append(f"{tag} accepted")
    # Transparency group under a non-rectangular PDF clip must preserve the outer clip in rendered pixels
    import pdfdraw, vectorcar
    grp_pdf = b"%PDF-1.4\n1 0 obj\n<</Type/Catalog/Pages 2 0 R>>\nendobj\n2 0 obj\n<</Type/Pages/Kids[3 0 R]/Count 1>>\nendobj\n3 0 obj\n<</Type/Page/Parent 2 0 R/MediaBox[0 0 8 8]/Resources<</XObject<</F 5 0 R>>>>/Contents 4 0 R>>\nendobj\n4 0 obj\n<</Length 32>>\nstream\n0 0 m 8 0 l 0 8 l h W n /F Do\nendstream\nendobj\n5 0 obj\n<</Subtype/Form/BBox[0 0 8 8]/Group<</S/Transparency/CS/DeviceRGB>>/Length 20>>\nstream\n1 0 0 rg 0 0 8 8 re f\nendstream\nendobj\ntrailer\n<</Root 1 0 R>>\n"
    grp_doc, _ = pdfdraw.document(grp_pdf, "t")
    grp_page = vectorcar.render(grp_doc, 1, 8, 8)
    opaque = sum(1 for row in grp_page.rows for a in row[3::4] if a == 255)
    if opaque != 28: bad.append(f"pdf-group-clip opaque={opaque}, expected 28")
    # mo-5p7xe5: Page.masks total cached bytes must stay bounded by MAX_MASK_BYTES and evict LRU
    old_cap = vectorcar.MAX_MASK_BYTES
    try:
        vectorcar.MAX_MASK_BYTES = 2000  # fits 2 entries (~880 bytes each), forces eviction on 3rd
        mp = vectorcar.Page(16, 16)
        clips = [((((0, i), ((16, i),), ((16, i + 4),), ((0, i + 4),)),), False) for i in range(0, 12, 2)]
        k0, k1, k2 = (clips[0],), (clips[1],), (clips[2],)
        if not mp.mask(k0) or not mp.mask(k1): bad.append("mask-cap returned empty mask")
        if len(mp.masks) != 2: bad.append(f"mask-cap expected 2 cached entries, got {len(mp.masks)}")
        mp.mask(k0)  # hit k0 so k1 becomes LRU
        mp.mask(k2)  # must evict k1, keeping k0 and k2
        if k1 in mp.masks: bad.append("mask-cap did not evict LRU entry")
        if k0 not in mp.masks or k2 not in mp.masks: bad.append("mask-cap evicted recently used or newest entry")
        for c in clips:
            m = mp.mask((c,))
            if not m: bad.append("mask-cap returned empty mask")
            if mp.mask_bytes[0] > vectorcar.MAX_MASK_BYTES: bad.append(f"mask-cap exceeded: {mp.mask_bytes[0]}")
            actual = sum(vectorcar._mask_cost(mm) for mm in mp.masks.values())
            if actual != mp.mask_bytes[0]: bad.append(f"mask-cap accounting mismatch: {actual} != {mp.mask_bytes[0]}")
        if len(mp.masks) >= len(clips): bad.append("mask-cap did not evict older masks")
        vectorcar.MAX_MASK_BYTES = 16
        mp2 = vectorcar.Page(16, 16)
        big_m = mp2.mask((clips[0],))
        if not big_m: bad.append("mask-cap dropped oversized mask result")
        if mp2.masks or mp2.mask_bytes[0] != 0: bad.append("mask-cap cached oversized mask")
    finally:
        vectorcar.MAX_MASK_BYTES = old_cap
    # mo-c8kw1s: icnsmac must compile a full 10-size mac icon set without numpy, and report 'needs numpy' when sizes are missing
    import icnsmac
    saved_np = sys.modules.get("numpy", ...); sys.modules["numpy"] = None
    try:
        with tempfile.TemporaryDirectory(prefix="sec-icns-") as tmp:
            cat = write(os.path.join(tmp, "M.xcassets"), CATALOGUES["macicon"][0]())
            icon_dir = os.path.join(cat, "AppIcon.appiconset")
            if not icnsmac.compile_set(icon_dir).startswith(b"icns"): bad.append("macicon failed without numpy")
            partial = os.path.join(tmp, "P.appiconset"); os.makedirs(partial)
            data = json.load(open(os.path.join(icon_dir, "Contents.json")))
            data["images"] = [e for e in data["images"] if e.get("size") == "16x16" and e.get("scale") == "1x"]
            open(os.path.join(partial, "Contents.json"), "w").write(json.dumps(data))
            fn = data["images"][0]["filename"]
            open(os.path.join(partial, fn), "wb").write(open(os.path.join(icon_dir, fn), "rb").read())
            try:
                icnsmac.compile_set(partial, doubts=[])
                bad.append("partial macicon unexpectedly compiled without numpy")
            except icnsmac.IcnsError as e:
                if "needs numpy" not in str(e): bad.append(f"partial macicon error missing 'needs numpy': {e}")
    finally:
        if saved_np is ...: sys.modules.pop("numpy", None)
        else: sys.modules["numpy"] = saved_np
    return "; ".join(bad)

def installed():
    """The files that the installed stand-in needs and that STANDIN_FILES of make_developer_dir.py leaves out (selftest_vendor_action.py keeps the list for consumers equal to it). A needed file is a module that a needed file
    imports outside its self-tests, or a data file whose name stands in it."""
    top = os.path.join(HERE, ".."); text = lambda f: open(os.path.join(top, f)).read(); have = set(eval(re.search(r"^STANDIN_FILES = (\[.*?\])$", text("swiftbuild/make_developer_dir.py"), re.S | re.M)[1]))
    def code(node):
        for n in ast.iter_child_nodes(node):
            if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and re.search("test|main|oracle", n.name.lower()): continue
            yield n; yield from code(n)
    todo, need = ["swiftbuild/standins/actool.py"], set()
    while todo:
        f = todo.pop(); need.add(f)
        for n in code(ast.parse(text(f))) if f.endswith(".py") else ():
            names = [a.name + ".py" for a in n.names] if isinstance(n, ast.Import) else [n.module + ".py"] if isinstance(n, ast.ImportFrom) and n.module else [n.value] if isinstance(n, ast.Constant) and isinstance(n.value, str) and re.fullmatch(r"[\w-]+\.(bin|json|gz)", n.value) else []
            todo += [g for m in names for g in (os.path.dirname(f) + "/" + m, "assets/" + m) if g not in need and not m.startswith("make_") and os.path.isfile(os.path.join(top, g))]
    return sorted(need - have)

def main(argv):
    if argv[:1] == ["--write"]:
        for k, (make, _) in CATALOGUES.items(): print(write(os.path.join(argv[1], k + ".xcassets"), make()))
        return 0
    import texturecar
    left = {"textures", "gameicon", "texslots", "astc"} if texturecar.np is None and not (os.environ.get("CI") or os.environ.get("GITHUB_ACTIONS")) else set()  # CI must not lose the texture sets silently
    if left: print("skipped: texture sets: python3 numpy is not installed")
    cases = [(k, p) for k, (_, plats) in CATALOGUES.items() for p in plats if (not argv or f"{k}-{p}" in argv) and k not in left]; fails = 0
    with concurrent.futures.ProcessPoolExecutor(min(4, os.cpu_count() or 1)) as ex:
        mods = {n: ex.submit(module, n) for n in (MODULES if not argv else ())}; runs = {c: ex.submit(compile_case, *c) for c in cases}; no = {(k, s): ex.submit(compile_case, k, p, s) for t, ss in ((REFUSED, (False,)), (NOTED, (False, True)), (ALLOWED_NOTES, (False, True))) for k, (_, p, _) in t.items() if k not in left for s in ss} if not argv else {}
        icons = {(p, t): ex.submit(bundle_case, p, t) for p in BUNDLE for t in (False, True)} if not argv or "bundle" in argv else {}
        for n, f in mods.items():
            try: r = f.result()
            except Exception as e: r = f"FAIL {e!r}"; fails += 1
            print(f"module {n}: {r}")
        for (k, p), f in runs.items():
            name = f"{k}-{p}"; want = EXPECTED.get(name)
            try: car, other, err = f.result()
            except Exception as e: car, other, err = None, None, repr(e)
            bad = ["no digest of Apple's car"] if want is None else [t for t, a, b in (("Assets.car", car, want[0]), ("exit code, Info.plist or stdout", other, want[1])) if a != b]; fails += bool(bad); print(f"{name}: " + ("equal to actool" if not bad else f"FAIL {', '.join(bad)} differs from actool: {car} {other} {err}"))
        lacks = installed() if not argv else []; fails += len(lacks); print("\n".join("installed stand-in: FAIL STANDIN_FILES lacks " + l for l in lacks) or "installed stand-in: every file is on the list")
        for text, check in (("one name for an image set and a symbol set", namesakes), ("one name in two places", places), ("an icon set in a folder", iconfolder), ("the names of the icon files", padnames), ("security regressions", security)) if not argv else ():
            bad = ex.submit(check).result(); fails += bool(bad); print(f"{text}: " + (f"FAIL {bad}" if bad else "ok"))
        for (k, strict), f in no.items():
            code, none, err = f.result(); must = k in REFUSED or ((k in NOTED or k in ALLOWED_NOTES) and strict); ok = bool(code) == none == must and (REFUSED.get(k) or NOTED.get(k) or ALLOWED_NOTES[k])[2] in err; fails += not ok
            print(f"{'refused' if must else 'noted'} {k}{' (strict)' if strict else ''}: " + ("ok" if ok else f"FAIL exit {code}, no car {none}: {err[-300:]}"))
        for (p, strict), f in icons.items():
            try: bad = f.result()
            except BaseException as e: bad = repr(e)
            fails += bool(bad); print(f"Icon Composer bundle, {p}{' (strict)' if strict else ''}: " + (f"FAIL {bad}" if bad else "ok"))
    print(f"selftest_unified: {len(runs)} cars, {len(mods)} modules, {len(no) + len(icons)} refusals and notes, {fails} failed"); return 1 if fails else 0

if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
