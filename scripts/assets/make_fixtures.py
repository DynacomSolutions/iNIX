#!/usr/bin/env python3
"""Generate the 4.INIX-018 asset catalogue fixtures (no third-party assets): python3 -I scripts/assets/make_fixtures.py OUTDIR | --self-test | --lab OUTDIR (the watchos-lab catalogue, INIX-141)
Every case of the TASKS.md row is one named asset; docs/research/inix-018-assets.md section 3 lists them."""
import json, os, struct, sys, tempfile, zlib

def png(w, h, rgba):
    raw = b"".join(b"\0" + bytes(rgba) * w for _ in range(h))
    ch = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) + ch(b"IDAT", zlib.compress(raw, 9)) + ch(b"IEND", b"")

def jpg():  # 1x1 baseline JPEG, fixed bytes
    return bytes.fromhex("ffd8ffe000104a46494600010100000100010000ffdb004300080606070605080707070909080a0c140d0c0b0b0c1912130f141d1a1f1e1d1a1c1c20242e2720222c231c1c2837292c30313434341f27393d38323c2e333432ffc0000b080001000101011100ffc4001f0000010501010101010100000000000000000102030405060708090a0bffc400b5100002010303020403050504040000017d01020300041105122131410613516107227114328191a1082342b1c11552d1f02433627282090a161718191a25262728292a3435363738393a434445464748494a535455565758595a636465666768696a737475767778797a838485868788898a92939495969798999aa2a3a4a5a6a7a8a9aab2b3b4b5b6b7b8b9bac2c3c4c5c6c7c8c9cad2d3d4d5d6d7d8d9dae1e2e3e4e5e6e7e8e9eaf1f2f3f4f5f6f7f8f9faffda0008010100003f00fbfcffd9")

def pdf():  # one page, one filled rectangle
    objs = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 32 32]/Contents 4 0 R/Resources<<>>>>"]
    body = b"0.2 0.4 0.8 rg 4 4 24 24 re f"
    objs.append(b"<</Length %d>>\nstream\n" % len(body) + body + b"\nendstream")
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out)); out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    x = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offs)
    return out + b"trailer\n<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, x)

SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 32 32"><rect x="4" y="4" width="24" height="24" fill="#3366cc"/></svg>\n'
def _symbol():  # SF Symbols 5 template shape: guide lines for S, M and L, margins, and Regular-S/M/L drawings
    g = "".join(f'<line id="{n}-{z}" x1="0" x2="3300" y1="{y}" y2="{y}"/>' for z, b, t in (("S", 696, 625.541), ("M", 1126, 1055.54), ("L", 1556, 1485.54)) for n, y in (("Baseline", b), ("Capline", t)))
    m = "".join(f'<rect id="{s}-margin-Regular-{z}" x="{x}" y="0" width="1" height="1"/>' for z, x in (("S", 1), ("M", 2), ("L", 3)) for s in ("left", "right"))
    d = "".join(f'<g id="Regular-{z}" transform="matrix(1 0 0 1 {x} {y})"><path d="M0 0 L100 0 L100 100 Z"/></g>' for z, x, y in (("S", 1, 696), ("M", 2, 1126), ("L", 3, 1556)))
    return f'<?xml version="1.0" encoding="UTF-8"?><svg xmlns="http://www.w3.org/2000/svg" version="1.1" width="3300" height="2200"><g id="Notes"><rect id="artboard" width="3300" height="2200"/>{g}{m}</g><g id="Symbols">{d}</g></svg>\n'.encode()
SYMBOL = _symbol()
INFO = {"author": "xcode", "version": 1}
DARK = [{"appearance": "luminosity", "value": "dark"}]
HC = [{"appearance": "contrast", "value": "high"}]
TINT = [{"appearance": "luminosity", "value": "tinted"}]

class Cat:
    def __init__(self, root): self.root = root; self.add("Contents.json", {"info": INFO})
    def add(self, rel, data):
        p = os.path.join(self.root, rel); os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "wb").write((json.dumps(data, indent=2, sort_keys=True) + "\n").encode() if isinstance(data, (dict, list)) else data)
    def folder(self, rel): self.add(rel + "/Contents.json", {"info": INFO, "properties": {"provides-namespace": True}})
    def imageset(self, rel, images, files, props=None):
        d = {"images": images, "info": INFO}
        if props: d["properties"] = props
        self.add(rel + "/Contents.json", d)
        for n, b in files.items(): self.add(f"{rel}/{n}", b)

def colour(r, g, b, a="1.000", space="srgb"): return {"color-space": space, "components": {"alpha": a, "blue": b, "green": g, "red": r}}
def gray(w, a="1.000"): return {"color-space": "gray-gamma-22", "components": {"alpha": a, "white": w}}

def ios(c):
    p = lambda n, rgba=(200, 60, 40, 255), s=1: png(16 * s, 16 * s, rgba)
    c.folder("Namespaced")
    # images: scales, idioms, appearances
    c.imageset("Image-Scales.imageset", [{"idiom": "universal", "scale": f"{s}x", "filename": f"s{s}.png"} for s in (1, 2, 3)], {f"s{s}.png": p(0, s=s) for s in (1, 2, 3)})
    c.imageset("Image-Idioms.imageset", [{"idiom": i, "scale": "2x", "filename": f"{i}.png"} for i in ("iphone", "ipad")] + [{"idiom": "universal", "scale": "2x", "filename": "u.png"}], {"iphone.png": p(0, s=2), "ipad.png": p(0, (0, 99, 0, 255), 2), "u.png": p(0, (0, 0, 99, 255), 2)})
    c.imageset("Image-Appearances.imageset", [{"idiom": "universal", "scale": "2x", "filename": "any.png"}, {"idiom": "universal", "scale": "2x", "appearances": DARK, "filename": "dark.png"},
        {"idiom": "universal", "scale": "2x", "appearances": HC, "filename": "hc.png"}, {"idiom": "universal", "scale": "2x", "appearances": DARK + HC, "filename": "darkhc.png"}],
        {"any.png": p(0, s=2), "dark.png": p(0, (20, 20, 20, 255), 2), "hc.png": p(0, (255, 0, 0, 255), 2), "darkhc.png": p(0, (255, 255, 0, 255), 2)})
    c.imageset("Image-Template.imageset", [{"idiom": "universal", "scale": "1x", "filename": "t.png"}], {"t.png": p(0)}, {"template-rendering-intent": "template"})
    c.imageset("Image-JPEG.imageset", [{"idiom": "universal", "scale": "1x", "filename": "j.jpg"}], {"j.jpg": jpg()})
    c.imageset("Image-Slicing.imageset", [{"idiom": "universal", "scale": "1x", "filename": "s.png", "resizing": {"mode": "3-part-horizontal", "center": {"mode": "stretch", "width": 4}, "cap-insets": {"bottom": 0, "left": 6, "right": 6, "top": 0}}}], {"s.png": p(0)})
    # vectors
    c.imageset("Vector-PDF.imageset", [{"idiom": "universal", "filename": "v.pdf"}], {"v.pdf": pdf()})
    c.imageset("Vector-PDF-Preserve.imageset", [{"idiom": "universal", "filename": "v.pdf"}], {"v.pdf": pdf()}, {"preserves-vector-representation": True})
    c.imageset("Vector-SVG.imageset", [{"idiom": "universal", "filename": "v.svg"}], {"v.svg": SVG}, {"preserves-vector-representation": True})
    c.imageset("Vector-SVG-Dark.imageset", [{"idiom": "universal", "filename": "v.svg"}, {"idiom": "universal", "appearances": DARK, "filename": "vd.svg"}], {"v.svg": SVG, "vd.svg": SVG.replace(b"3366cc", b"99bbff")})
    # variants
    c.imageset("Variant-Gamut.imageset", [{"idiom": "universal", "scale": "2x", "filename": "srgb.png", "display-gamut": "sRGB"}, {"idiom": "universal", "scale": "2x", "filename": "p3.png", "display-gamut": "display-P3"}], {"srgb.png": p(0, s=2), "p3.png": p(0, (0, 200, 0, 255), 2)})
    c.imageset("Variant-SizeClass.imageset", [{"idiom": "universal", "scale": "1x", "width-class": w, "height-class": h, "filename": f"{w}{h}.png"} for w in ("compact", "regular") for h in ("compact", "regular")], {f"{w}{h}.png": p(0) for w in ("compact", "regular") for h in ("compact", "regular")})
    c.imageset("Variant-Direction.imageset", [{"idiom": "universal", "scale": "1x", "language-direction": d, "filename": f"{d}.png"} for d in ("left-to-right", "right-to-left")], {"left-to-right.png": p(0), "right-to-left.png": p(0, (0, 0, 0, 255))})
    c.imageset("Variant-MemoryGraphics.imageset", [{"idiom": "universal", "scale": "2x", "memory": "2GB", "graphics-feature-set": "metal1v2", "filename": "m.png"}, {"idiom": "universal", "scale": "2x", "filename": "n.png"}], {"m.png": p(0, s=2), "n.png": p(0, s=2)})
    c.imageset("Variant-Platforms.imageset", [{"idiom": i, "scale": "1x", "filename": f"{i}.png"} for i in ("universal", "mac", "tv", "watch", "car", "vision")], {f"{i}.png": p(0) for i in ("universal", "mac", "tv", "watch", "car", "vision")})
    # colours
    cs = lambda rel, cols: c.add(rel + "/Contents.json", {"colors": cols, "info": INFO})
    cs("Colour-SRGB.colorset", [{"idiom": "universal", "color": colour("0.800", "0.400", "0.200")}])
    cs("Colour-P3.colorset", [{"idiom": "universal", "color": colour("0.800", "0.400", "0.200", space="display-p3")}])
    cs("Colour-Extended.colorset", [{"idiom": "universal", "color": colour("1.200", "-0.100", "0.500", space="extended-srgb")}])
    cs("Colour-Gray.colorset", [{"idiom": "universal", "color": gray("0.500", "0.800")}])
    cs("Colour-Hex.colorset", [{"idiom": "universal", "color": colour("0xCC", "0x66", "0x33")}])
    cs("Colour-Dark.colorset", [{"idiom": "universal", "color": colour("1.000", "1.000", "1.000")}, {"idiom": "universal", "appearances": DARK, "color": colour("0.000", "0.000", "0.000")}])
    cs("Colour-HighContrast.colorset", [{"idiom": "universal", "color": colour("0.500", "0.500", "0.500")}, {"idiom": "universal", "appearances": DARK, "color": colour("0.600", "0.600", "0.600")},
        {"idiom": "universal", "appearances": HC, "color": colour("0.100", "0.100", "0.100")}, {"idiom": "universal", "appearances": DARK + HC, "color": colour("0.900", "0.900", "0.900")}])
    cs("Colour-Idiom.colorset", [{"idiom": "universal", "color": colour("0.1", "0.2", "0.3")}, {"idiom": "iphone", "color": colour("0.3", "0.2", "0.1")}, {"idiom": "ipad", "color": colour("0.2", "0.3", "0.1")}])
    cs("Colour-System.colorset", [{"idiom": "universal", "color": {"platform": "ios", "reference": "systemBlueColor"}}])
    # app icons
    names = {f"{s}x{s}@{k}.png": png(round(s * k), round(s * k), (30, 90, 160, 255)) for s in (20, 29, 40, 60, 76) for k in (2, 3)}
    leg = [{"idiom": "iphone", "scale": f"{k}x", "size": f"{s}x{s}", "filename": f"{s}x{s}@{k}.png"} for s in (20, 29, 40, 60) for k in (2, 3)]
    leg += [{"idiom": "ipad", "scale": f"{k}x", "size": f"{s}x{s}", "filename": f"{s}x{s}@{k}.png"} for s in (20, 29, 40, 76) for k in (2,)] + [{"idiom": "ios-marketing", "scale": "1x", "size": "1024x1024", "filename": "market.png"}]
    names["market.png"] = png(1024, 1024, (30, 90, 160, 255))
    c.add("AppIcon-Legacy.appiconset/Contents.json", {"images": leg, "info": INFO})
    for n, b in names.items(): c.add("AppIcon-Legacy.appiconset/" + n, b)
    one = lambda extra, f: {"idiom": "universal", "platform": "ios", "size": "1024x1024", "filename": f, **extra}
    c.add("AppIcon-Single.appiconset/Contents.json", {"images": [one({}, "i.png")], "info": INFO}); c.add("AppIcon-Single.appiconset/i.png", png(1024, 1024, (30, 90, 160, 255)))
    c.add("AppIcon-DarkTinted.appiconset/Contents.json", {"images": [one({}, "any.png"), one({"appearances": DARK}, "dark.png"), one({"appearances": TINT}, "tint.png")], "info": INFO})
    for n, v in (("any", (30, 90, 160)), ("dark", (10, 20, 40)), ("tint", (128, 128, 128))): c.add(f"AppIcon-DarkTinted.appiconset/{n}.png", png(1024, 1024, v + (255,)))
    # data and symbols
    c.add("Data-JSON.dataset/Contents.json", {"data": [{"idiom": "universal", "filename": "d.json", "universal-type-identifier": "public.json"}, {"idiom": "universal", "appearances": DARK, "filename": "dd.json", "universal-type-identifier": "public.json"}], "info": INFO})
    c.add("Data-JSON.dataset/d.json", b'{"a":1}\n'); c.add("Data-JSON.dataset/dd.json", b'{"a":2}\n')
    c.add("Symbol-Custom.symbolset/Contents.json", {"info": INFO, "symbols": [{"filename": "s.svg", "idiom": "universal"}]}); c.add("Symbol-Custom.symbolset/s.svg", SYMBOL)

def stickers(c):  # iMessage sticker pack: a separate .xcstickers catalogue, listed as an unsupported case
    c.add("Sticker Pack.stickerpack/Contents.json", {"info": INFO, "properties": {"grid-size": "regular"}, "stickers": [{"filename": "a.sticker"}]})
    c.add("Sticker Pack.stickerpack/a.sticker/Contents.json", {"info": INFO, "properties": {"filename": "a.png"}}); c.add("Sticker Pack.stickerpack/a.sticker/a.png", png(16, 16, (9, 9, 9, 255)))

def macos(c):
    p = lambda s, rgb=(200, 60, 40): png(s, s, rgb + (255,))
    c.imageset("Image-Mac.imageset", [{"idiom": "mac", "scale": f"{k}x", "filename": f"m{k}.png"} for k in (1, 2)], {"m1.png": p(16), "m2.png": p(32)})
    c.imageset("Image-Mac-Template.imageset", [{"idiom": "universal", "filename": "v.pdf"}], {"v.pdf": pdf()}, {"template-rendering-intent": "template", "preserves-vector-representation": True})
    c.add("Colour-Mac.colorset/Contents.json", {"info": INFO, "colors": [{"idiom": "universal", "color": colour("0.2", "0.4", "0.6")}, {"idiom": "universal", "appearances": DARK, "color": colour("0.6", "0.4", "0.2")}]})
    ims = [{"idiom": "mac", "scale": f"{k}x", "size": f"{s}x{s}", "filename": f"{s}@{k}.png"} for s in (16, 32, 128, 256, 512) for k in (1, 2)]
    c.add("AppIcon.appiconset/Contents.json", {"images": ims, "info": INFO})
    for s in (16, 32, 128, 256, 512):
        for k in (1, 2): c.add(f"AppIcon.appiconset/{s}@{k}.png", p(s * k, (30, 90, 160)))
    c.add("AccentColor.colorset/Contents.json", {"info": INFO, "colors": [{"idiom": "universal", "color": colour("0.9", "0.3", "0.1")}]})

def tvos(c):
    p = lambda w, h, rgb: png(w, h, rgb + (255,))
    def stack(rel, sz, layers):
        c.add(rel + "/Contents.json", {"info": INFO, "layers": [{"filename": f"{n}.imagestacklayer"} for n in layers]})
        for n, rgb in layers.items():
            c.add(f"{rel}/{n}.imagestacklayer/Contents.json", {"info": INFO})
            c.imageset(f"{rel}/{n}.imagestacklayer/Content.imageset", [{"idiom": "tv", "scale": "1x", "filename": "l.png"}, {"idiom": "tv", "scale": "2x", "filename": "l2.png"}], {"l.png": p(sz[0] // 20, sz[1] // 20, rgb), "l2.png": p(sz[0] // 10, sz[1] // 10, rgb)})
    b = "App Icon & Top Shelf Image.brandassets"
    c.add(b + "/Contents.json", {"info": INFO, "assets": [
        {"filename": "App Icon - Large.imagestack", "idiom": "tv", "role": "primary-app-icon", "size": "1280x768"},
        {"filename": "App Icon - Small.imagestack", "idiom": "tv", "role": "primary-app-icon", "size": "400x240"},
        {"filename": "Top Shelf Image.imageset", "idiom": "tv", "role": "top-shelf-image", "size": "1920x720"},
        {"filename": "Top Shelf Image Wide.imageset", "idiom": "tv", "role": "top-shelf-image-wide", "size": "2320x720"}]})
    stack(b + "/App Icon - Large.imagestack", (1280, 768), {"Front": (200, 60, 40), "Middle": (60, 200, 40), "Back": (40, 60, 200)})
    stack(b + "/App Icon - Small.imagestack", (400, 240), {"Front": (200, 60, 40), "Back": (40, 60, 200)})
    c.imageset(b + "/Top Shelf Image.imageset", [{"idiom": "tv", "scale": "1x", "filename": "t.png"}], {"t.png": p(96, 36, (9, 9, 9))})
    c.imageset(b + "/Top Shelf Image Wide.imageset", [{"idiom": "tv", "scale": "1x", "filename": "t.png"}], {"t.png": p(116, 36, (9, 9, 9))})
    c.imageset("Image-TV.imageset", [{"idiom": "tv", "scale": "1x", "filename": "a.png"}, {"idiom": "tv", "scale": "2x", "filename": "b.png"}], {"a.png": p(16, 16, (1, 2, 3)), "b.png": p(32, 32, (1, 2, 3))})
    c.add("Colour-TV.colorset/Contents.json", {"info": INFO, "colors": [{"idiom": "tv", "color": colour("0.2", "0.4", "0.6")}]})

def watchos(c):
    p = lambda s: png(s, s, (200, 60, 40, 255))
    roles = {"Circular": ("circular", 36, 36), "Extra Large": ("extra-large", 203, 203), "Graphic Bezel": ("graphic-bezel", 84, 84), "Graphic Circular": ("graphic-circular", 84, 84), "Graphic Corner": ("graphic-corner", 40, 40),
             "Graphic Large Rectangular": ("graphic-large-rectangular", 300, 94), "Modular": ("modular", 58, 58), "Utilitarian": ("utilitarian", 44, 44)}  # 2x pixel sizes reported by actool
    c.add("Complication.complicationset/Contents.json", {"info": INFO, "assets": [{"filename": f"{n}.imageset", "idiom": "watch", "role": r} for n, (r, _, _) in roles.items()]})
    for n, (_, w, h) in roles.items(): c.imageset(f"Complication.complicationset/{n}.imageset", [{"idiom": "watch", "scale": "2x", "filename": "2.png"}], {"2.png": png(w, h, (200, 60, 40, 255))})
    c.add("AppIcon.appiconset/Contents.json", {"info": INFO, "images": [{"idiom": "universal", "platform": "watchos", "size": "1024x1024", "filename": "i.png"}]}); c.add("AppIcon.appiconset/i.png", png(1024, 1024, (30, 90, 160, 255)))
    legacy = [{"idiom": "watch", "role": "notificationCenter", "scale": "2x", "size": "24x24", "subtype": "38mm", "filename": "n.png"}, {"idiom": "watch-marketing", "scale": "1x", "size": "1024x1024", "filename": "m.png"}]
    c.add("AppIcon-Legacy.appiconset/Contents.json", {"info": INFO, "images": legacy}); c.add("AppIcon-Legacy.appiconset/n.png", p(48)); c.add("AppIcon-Legacy.appiconset/m.png", p(1024))
    c.imageset("Image-Watch.imageset", [{"idiom": "watch", "scale": "2x", "filename": "w.png"}], {"w.png": p(32)})

def watchos_icons(c):  # 4.INIX-141: full legacy per-size watch icon set, two incomplete sets and a one-family complication set
    # (role, subtype, points, scale): the classic Xcode watch icon template; pixels = points * scale
    slots = [("notificationCenter", "38mm", 24, 2), ("notificationCenter", "42mm", 27.5, 2), ("companionSettings", None, 29, 2), ("companionSettings", None, 29, 3),
             ("appLauncher", "38mm", 40, 2), ("appLauncher", "40mm", 44, 2), ("appLauncher", "44mm", 50, 2), ("quickLook", "38mm", 86, 2), ("quickLook", "42mm", 98, 2), ("quickLook", "44mm", 108, 2),
             ("notificationCenter", "45mm", 33, 2), ("appLauncher", "41mm", 46, 2), ("appLauncher", "45mm", 51, 2), ("appLauncher", "49mm", 54, 2), ("quickLook", "45mm", 117, 2), ("quickLook", "49mm", 129, 2)]  # 4.INIX-185: sizes measured with actool 24127
    def icon(name, use, marketing):
        imgs, files = [], {}
        for role, sub, pt, k in use:
            px = round(pt * k); fn = f"{role}-{sub or 'any'}-{px}.png"; files[fn] = png(px, px, (30, 90, 160, 255))
            imgs.append({"idiom": "watch", "role": role, "scale": f"{k}x", "size": f"{pt:g}x{pt:g}", **({"subtype": sub} if sub else {}), "filename": fn})
        if marketing: imgs.append({"idiom": "watch-marketing", "scale": "1x", "size": "1024x1024", "filename": "marketing.png"}); files["marketing.png"] = png(1024, 1024, (30, 90, 160, 255))
        c.add(f"{name}.appiconset/Contents.json", {"images": imgs, "info": INFO})
        for fn, b in files.items(): c.add(f"{name}.appiconset/{fn}", b)
    icon("AppIcon-Legacy-Full", slots, True)
    icon("AppIcon-Legacy-NoMarketing", slots, False)
    icon("AppIcon-Legacy-Partial", slots[2:4], True)
    c.add("Complication-Circular.complicationset/Contents.json", {"info": INFO, "assets": [{"filename": "Circular.imageset", "idiom": "watch", "role": "circular"}]})
    c.imageset("Complication-Circular.complicationset/Circular.imageset", [{"idiom": "watch", "scale": "2x", "filename": "2.png"}], {"2.png": png(36, 36, (200, 60, 40, 255))})

def visionos(c):
    p = lambda rgb: png(32, 32, rgb + (255,))
    c.add("AppIcon.solidimagestack/Contents.json", {"info": INFO, "layers": [{"filename": "Front.solidimagestacklayer"}, {"filename": "Back.solidimagestacklayer"}]})
    for n, rgb in (("Front", (200, 60, 40)), ("Back", (40, 60, 200))):
        c.add(f"AppIcon.solidimagestack/{n}.solidimagestacklayer/Contents.json", {"info": INFO})
        c.imageset(f"AppIcon.solidimagestack/{n}.solidimagestacklayer/Content.imageset", [{"idiom": "vision", "scale": "2x", "filename": "l.png"}], {"l.png": p(rgb)})
    c.imageset("Image-Vision.imageset", [{"idiom": "vision", "scale": "2x", "filename": "v.png"}], {"v.png": p((1, 2, 3))})
    c.add("Colour-Vision.colorset/Contents.json", {"info": INFO, "colors": [{"idiom": "vision", "color": colour("0.2", "0.4", "0.6")}]})

def icon(root):  # Icon Composer (Xcode 26+) .icon bundle; layout from Apple's documentation, unverified
    c = Cat.__new__(Cat); c.root = root
    c.add("AppIcon.icon/Assets/glyph.png", png(32, 32, (255, 255, 255, 255)))
    c.add("AppIcon.icon/icon.json", {"fill": {"solid": "srgb:0.11765,0.35294,0.62745,1.00000"}, "groups": [{"layers": [{"image-name": "glyph.png", "name": "glyph", "glass": True}], "shadow": {"kind": "neutral", "opacity": 0.5}, "translucency": {"enabled": True, "value": 0.5}}], "supported-platforms": {"circles": ["watchOS"], "squares": "shared"}})

def lab(root):  # 4.INIX-141: the catalogue of examples/watchos-lab: single-size icon and the circular, modular, utilitarian and graphic complication families
    c = Cat(root); fam = {"Circular": ("circular", 36), "Modular": ("modular", 58), "Utilitarian": ("utilitarian", 44), "Graphic Circular": ("graphic-circular", 84)}
    c.add("AppIcon.appiconset/Contents.json", {"info": INFO, "images": [{"idiom": "universal", "platform": "watchos", "size": "1024x1024", "filename": "icon.png"}]}); c.add("AppIcon.appiconset/icon.png", png(1024, 1024, (30, 90, 160, 255)))
    c.add("Complication.complicationset/Contents.json", {"info": INFO, "assets": [{"filename": f"{n}.imageset", "idiom": "watch", "role": r} for n, (r, _) in fam.items()]})
    for n, (_, px) in fam.items(): c.imageset(f"Complication.complicationset/{n}.imageset", [{"idiom": "watch", "scale": "2x", "filename": "2.png"}], {"2.png": png(px, px, (200, 60, 40, 255))})

PLATFORMS = {"ios": ios, "macos": macos, "tvos": tvos, "watchos": watchos, "watchos-icons": watchos_icons, "visionos": visionos, "stickers": stickers}

def generate(out):
    for name, fn in PLATFORMS.items(): fn(Cat(os.path.join(out, name + (".xcstickers" if name == "stickers" else ".xcassets"))))
    icon(os.path.join(out, "icon"))

def snapshot(d):
    return {os.path.relpath(os.path.join(r, f), d): open(os.path.join(r, f), "rb").read() for r, _, fs in os.walk(d) for f in fs}

if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            generate(a); generate(b); s = snapshot(a)
            assert s == snapshot(b) and len(s) > 150, "generation must be deterministic"
            for k, v in s.items():
                if k.endswith("Contents.json"): json.loads(v)
            cmt = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "examples", "asset-fixtures")
            assert {k: v for k, v in snapshot(cmt).items() if not k.startswith("tvos-valid.xcassets")} == s, "examples/asset-fixtures is stale: rerun make_fixtures.py"
            lab(os.path.join(a, "lab", "Assets.xcassets")); labfiles = snapshot(os.path.join(a, "lab", "Assets.xcassets"))
            assert snapshot(os.path.join(cmt, "..", "watchos-lab", "Assets.xcassets")) == labfiles, "examples/watchos-lab/Assets.xcassets is stale: rerun make_fixtures.py --lab examples/watchos-lab"
        print("ok", len(s), "files")
    elif len(sys.argv) == 3 and sys.argv[1] == "--lab": lab(os.path.join(sys.argv[2], "Assets.xcassets"))
    elif len(sys.argv) == 2: generate(sys.argv[1])
    else: sys.exit(__doc__)
