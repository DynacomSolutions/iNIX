#!/usr/bin/env python3 -I
"""4.INIX-608: catalogues shaped like the corpus catalogues that the actool stand-in refused (our own images, nothing is read from the corpus).

  make_fixtures_608.py OUTDIR      writes OUTDIR/<case>.xcassets (examples/asset-fixtures-608 is this output, committed)
  make_fixtures_608.py --list      case names and the actool command line kind (mac or ios)
  make_fixtures_608.py --inject-icc SRC.xcassets DST.xcassets PROFILE.icc
Cases (vm_608.sh compiles each with Swift Build's actool options for its platform on Xcode 26 and 27):
  m01-maccy       Maccy's Assets.xcassets: a 10-size mac app icon (1x and 2x of 16, 32, 128, 256, 512 pt; the 32 px and 512 px images of two slots are the same pixels, as Maccy's
                  "-1" copies), mac image sets of 1x and 2x with a luminosity dark variant, three with template-rendering-intent template (one with the light and dark files swapped, as StatusBarMenuImage)
  m02-icon        the icon alone, one flat colour per slot (the icns writer's simplest case)
  m03-images      the image sets of m01 alone (no icon: no dimension2)
  m04-universal   universal idiom image sets with dark variants, a grey template image, and an sRGB colour set with a dark variant
  i01-nnw         NetNewsWire-iOS's shape: a single-size 1024 universal ios icon with luminosity dark and tinted variants (dark and tinted 16-bit RGB, as NetNewsWire's), an image set with one 1x
                  16-bit RGB PNG and empty 2x and 3x slots (nnwFeedIcon), PNG image sets with dark variants (NetNewsWire's are PDFs), sRGB colour sets with dark variants (its component forms)
  i02-darktinted  the single-size icon with dark and tinted variants, all 8-bit RGBA
  i03-dark        any and dark only
  i04-tinted      any and tinted only
  i05-nuke        NukeDemo's shape: a single-size opaque RGB icon and an image set with one palette PNG of 840 x 510 and no scale key
  i07-trns        a palette PNG with tRNS alpha (NukeDemo's logo has one) beside the single-size icon
  i08-nnw8        i01 with 8-bit icons and no 16-bit image: dark image sets with `original` intent and the colour sets
  m06-alpha0      a mac icon whose transparent pixels keep a colour (alpha 0, red 200)
  i09-accent      i03 with AccentColor holding a colour, compiled with --accent-color
  m07-accent      m03 with AccentColor holding a colour, compiled with --accent-color
  m08-chunks      m01 with the sRGB, pHYs, tEXt and dimensions-only eXIf chunks of Maccy's PNGs (own values, no profile)
  (m05-icc)       made on the Mac only by --inject-icc: m01 with an sRGB iCCP (the system's own sRGB Profile.icc), gAMA, cHRM and pHYs chunks in every PNG, as eight of Maccy's images
  i06-pdf         NetNewsWire-iOS's vector image sets: single-page PDFs, with a dark variant, preserves-vector-representation, and template or original intent, beside the single-size icon
"""
import json, math, os, struct, sys, zlib

INFO = {"author": "xcode", "version": 1}
DARK = [{"appearance": "luminosity", "value": "dark"}]
TINT = [{"appearance": "luminosity", "value": "tinted"}]


def png(w, h, px, ctype=6, depth=8):
    """px(x, y) -> channel values (0..255, or 0..65535 for depth 16); ctype 6 RGBA, 2 RGB, 4 grey+alpha, 0 grey. Rows use the Sub filter (smaller files for gradients)."""
    n = {6: 4, 2: 3, 4: 2, 0: 1}[ctype]; bpp = n * depth // 8; rows = []
    for y in range(h):
        r = bytearray()
        for x in range(w):
            c = px(x, y)[:n] if ctype in (6, 2) else ((px(x, y)[0], px(x, y)[3]) if ctype == 4 else px(x, y)[:1])
            r += struct.pack(f">{n}H", *c) if depth == 16 else bytes(c)
        f = bytearray(len(r))
        for i in range(len(r)): f[i] = (r[i] - (r[i - bpp] if i >= bpp else 0)) & 255
        rows.append(b"\1" + bytes(f))
    ch = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, h, depth, ctype, 0, 0, 0)) + ch(b"IDAT", zlib.compress(b"".join(rows), 9)) + ch(b"IEND", b"")


def cover(d):
    """Pixel coverage of an edge at signed distance d (pixels, negative inside): a 1 px linear ramp."""
    return min(1.0, max(0.0, 0.5 - d))


def icon_art(s, hue):
    """An app-icon-like picture of s x s pixels: a rounded square with a two-axis gradient and a disc, anti-aliased edges, transparent corners."""
    m, r = s * 0.1, s * 0.18; c0 = s / 2; rd = s * 0.22
    def px(x, y):
        cx, cy = x + 0.5, y + 0.5
        qx, qy = max(abs(cx - c0) - (c0 - m - r), 0), max(abs(cy - c0) - (c0 - m - r), 0)
        a = cover(math.hypot(qx, qy) - r)
        if a == 0: return (0, 0, 0, 0)
        t, u = (x * 255) // max(s - 1, 1), (y * 255) // max(s - 1, 1)
        col = ((hue + t // 2) % 256, (60 + u // 2) % 256, (200 - t // 3) % 256)
        k = cover(math.hypot(cx - c0, cy - c0) - rd)
        col = tuple(round(p * (1 - k) + q * k) for p, q in zip(col, (250, 245, 230)))
        return col + (round(a * 255),)
    return px


def glyph(s, light, ring=True):
    """A 16 or 32 px template-style glyph: a ring (or a bar) in one colour, the shape in alpha."""
    c = (s / 2, s / 2); ro, ri = s * 0.42, s * 0.26
    def px(x, y):
        d = math.hypot(x + 0.5 - c[0], y + 0.5 - c[1])
        a = min(cover(d - ro), 1 - cover(d - ri)) if ring else cover(abs(y + 0.5 - c[1]) - s * 0.15) * cover(abs(x + 0.5 - c[0]) - s * 0.4)
        return light + (round(a * 255),)
    return px


def put(path, obj):
    os.makedirs(path, exist_ok=True)
    open(os.path.join(path, "Contents.json"), "w").write(json.dumps(dict(obj, info=INFO), indent=2, sort_keys=True) + "\n")


def file(path, name, data):
    open(os.path.join(path, name), "wb").write(data); return name


MAC_SLOTS = [(16, 1), (16, 2), (32, 1), (32, 2), (128, 1), (128, 2), (256, 1), (256, 2), (512, 1), (512, 2)]


def mac_icon(cat, flat=False):
    p = os.path.join(cat, "AppIcon.appiconset"); os.makedirs(p, exist_ok=True); imgs, made = [], {}
    for i, (pt, sc) in enumerate(MAC_SLOTS):
        px = pt * sc
        if flat: data = png(px, px, lambda x, y, i=i: ((30 * i + 20) % 256, (90 + 17 * i) % 256, (200 - 13 * i) % 256, 255))
        elif (pt, sc) in ((32, 1), (512, 1)): data = made[px]  # 16@2x and 32@1x, 256@2x and 512@1x share the pixels (Maccy's "-1" files are copies)
        else: data = made[px] = png(px, px, icon_art(px, (40 * i) % 256))
        imgs.append({"filename": file(p, f"icon-{pt}w@{sc}x.png", data), "idiom": "mac", "scale": f"{sc}x", "size": f"{pt}x{pt}"})
    put(p, {"images": imgs})


def mac_imageset(cat, name, light, dark, template, swap=False, idiom="mac", ring=True):
    p = os.path.join(cat, name + ".imageset"); os.makedirs(p, exist_ok=True); imgs = []
    for sc in (1, 2):
        s = 16 * sc
        for ap, col in ((None, light), (DARK, dark)):
            fn = file(p, f"{name}.{'dark' if ap else 'light'}_{s}.png", png(s, s, glyph(s, col, ring)))
            e = {"filename": fn, "idiom": idiom, "scale": f"{sc}x"}
            if (ap is not None) != swap: e["appearances"] = DARK
            imgs.append(e)
    put(p, dict({"images": imgs}, **({"properties": {"template-rendering-intent": "template"}} if template else {})))


def colour(r, g, b, a="1.000"): return {"color-space": "srgb", "components": {"alpha": a, "blue": b, "green": g, "red": r}}


def colourset(cat, name, any_c, dark_c=None):
    cols = [{"color": any_c, "idiom": "universal"}] + ([{"appearances": DARK, "color": dark_c, "idiom": "universal"}] if dark_c else [])
    put(os.path.join(cat, name + ".colorset"), {"colors": cols})


def ios_icon(cat, any_png, dark_png=None, tint_png=None):
    p = os.path.join(cat, "AppIcon.appiconset"); os.makedirs(p, exist_ok=True)
    imgs = [{"filename": file(p, "Icon_1024x1024.png", any_png), "idiom": "universal", "platform": "ios", "size": "1024x1024"}]
    if dark_png: imgs.append({"appearances": DARK, "filename": file(p, "Dark Icon.png", dark_png), "idiom": "universal", "platform": "ios", "size": "1024x1024"})
    if tint_png: imgs.append({"appearances": TINT, "filename": file(p, "Tint Icon.png", tint_png), "idiom": "universal", "platform": "ios", "size": "1024x1024"})
    put(p, {"images": imgs})


def dark16(x, y):  # a 16-bit RGB picture (NetNewsWire's dark icon is 16-bit RGB): a dark gradient whose low bytes are not zero
    return ((x * 40 + y * 3) % 65536, (y * 37 + 1000) % 65536, (20000 + x * 11 + y * 13) % 65536)


def tint16(x, y):  # grey 16-bit RGB content, as a tinted icon
    v = (x * 29 + y * 31) % 65536; return (v, v, v)


def i01(cat, dark=None, tint=None, feed=True):
    ios_icon(cat, png(1024, 1024, icon_art(1024, 100)), dark or png(1024, 1024, dark16, 2, 16), tint or png(1024, 1024, tint16, 2, 16))
    if feed:
        p = os.path.join(cat, "nnwFeedIcon.imageset"); os.makedirs(p, exist_ok=True)
        put(p, {"images": [{"filename": file(p, "Dark Icon.png", png(1024, 1024, dark16, 2, 16)), "idiom": "universal", "scale": "1x"}, {"idiom": "universal", "scale": "2x"}, {"idiom": "universal", "scale": "3x"}]})
    for name, light, dark in (("accountCloudKit", (20, 90, 200), (120, 180, 255)), ("accountFeedly", (40, 160, 60), (90, 220, 120))):
        p = os.path.join(cat, name + ".imageset"); os.makedirs(p, exist_ok=True); imgs = []
        for sc in (1, 2, 3):
            s = 20 * sc
            imgs.append({"filename": file(p, f"{name}-any@{sc}x.png", png(s, s, glyph(s, light))), "idiom": "universal", "scale": f"{sc}x"})
            imgs.append({"appearances": DARK, "filename": file(p, f"{name}-dark@{sc}x.png", png(s, s, glyph(s, dark))), "idiom": "universal", "scale": f"{sc}x"})
        put(p, {"images": imgs, "properties": {"template-rendering-intent": "original"}})
    colourset(cat, "controlBackgroundColor", colour("0", "0", "0", "0.250"), colour("255", "255", "255", "0.250"))
    colourset(cat, "primaryAccentColor", colour("0x08", "0x6A", "0xEE"), colour("0x2D", "0x80", "0xF1"))
    colourset(cat, "iconBackgroundColor", colour("235", "235", "237"), colour("56", "56", "56"))
    colourset(cat, "starColor", colour("249", "198", "52"))
    colourset(cat, "vibrantTextColor", colour("1.000", "1.000", "1.000"), colour("0.200", "0.300", "0.400"))


def palette_png(w, h, idx, pal):
    """An 8-bit colour type 3 PNG: idx(x, y) -> palette index, pal a list of (r, g, b)."""
    raw = b"".join(b"\0" + bytes(idx(x, y) for x in range(w)) for y in range(h))
    ch = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 3, 0, 0, 0)) + ch(b"PLTE", b"".join(bytes(c) for c in pal)) + ch(b"IDAT", zlib.compress(raw, 9)) + ch(b"IEND", b"")


def pdf(rgb):
    """A one-page 32 pt PDF with one filled rectangle of the colour rgb (0 to 1 strings)."""
    body = f"{rgb[0]} {rgb[1]} {rgb[2]} rg 4 4 24 24 re f".encode()
    objs = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>", b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 32 32]/Contents 4 0 R/Resources<<>>>>", b"<</Length %d>>\nstream\n" % len(body) + body + b"\nendstream"]
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1): offs.append(len(out)); out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    x = len(out)
    return out + b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offs) + b"trailer\n<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, x)


def i05(cat):
    ios_icon(cat, png(1024, 1024, lambda x, y: (x // 4, y // 4, 120, 255), 2))
    p = os.path.join(cat, "NukeLogo.imageset"); os.makedirs(p, exist_ok=True)
    pal = [(i, 255 - i, (i * 3) % 256) for i in range(0, 256, 8)]
    put(p, {"images": [{"filename": file(p, "NukeLogo.png", palette_png(840, 510, lambda x, y: ((x // 30) + (y // 30)) % len(pal), pal)), "idiom": "universal"}]})


def i06(cat):
    ios_icon(cat, png(1024, 1024, icon_art(1024, 30)))
    for name, props, dark in (("accountA", {"preserves-vector-representation": True, "template-rendering-intent": "original"}, True), ("accountB", {"template-rendering-intent": "original"}, True),
                              ("accountC", {"preserves-vector-representation": True, "template-rendering-intent": "original"}, False), ("disclosure", {"template-rendering-intent": "template"}, False), ("favicon", None, False)):
        p = os.path.join(cat, name + ".imageset"); os.makedirs(p, exist_ok=True)
        imgs = [{"filename": file(p, f"{name}-any.pdf", pdf(("0.2", "0.4", "0.8"))), "idiom": "universal"}]
        if dark: imgs.append({"appearances": DARK, "filename": file(p, f"{name}-dark.pdf", pdf(("0.8", "0.7", "0.3"))), "idiom": "universal"})
        put(p, dict({"images": imgs}, **({"properties": props} if props else {})))


def i07(cat):
    ios_icon(cat, png(1024, 1024, lambda x, y: (x // 4, y // 4, 120, 255), 2))
    p = os.path.join(cat, "Logo.imageset"); os.makedirs(p, exist_ok=True); pal = [(i * 8, 255 - i * 8, 90) for i in range(16)]
    d = palette_png(200, 120, lambda x, y: ((x // 10) + (y // 10)) % 16, pal)
    trns = bytes((0, 64, 128, 200) + (255,) * 4); ch = struct.pack(">I", len(trns)) + b"tRNS" + trns + struct.pack(">I", zlib.crc32(b"tRNS" + trns)); i = d.index(b"IDAT") - 4
    put(p, {"images": [{"filename": file(p, "Logo.png", d[:i] + ch + d[i:]), "idiom": "universal"}]})


def i08(cat):
    i01(cat, png(1024, 1024, icon_art(1024, 180)), png(1024, 1024, lambda x, y: ((x // 4,) * 3 + (255,))), False)


def m06(cat):
    p = os.path.join(cat, "AppIcon.appiconset"); os.makedirs(p, exist_ok=True); imgs = []
    for pt, sc in MAC_SLOTS:
        px = pt * sc
        imgs.append({"filename": file(p, f"icon-{pt}w@{sc}x.png", png(px, px, lambda x, y, s=px: (200, 40, 90, 0) if x < s // 4 else (200, 40, 90, 120) if x < s // 2 else (200, 40, 90, 255))), "idiom": "mac", "scale": f"{sc}x", "size": f"{pt}x{pt}"})
    put(p, {"images": imgs})


def accent_colour(cat):
    p = os.path.join(cat, "AccentColor.colorset"); os.makedirs(p, exist_ok=True)
    put(p, {"colors": [{"color": {"color-space": "srgb", "components": {"alpha": "1.000", "blue": "0.300", "green": "0.500", "red": "0.900"}}, "idiom": "universal"}]}, )


def i09(cat):
    CASES["i03-dark"][1](cat); accent_colour(cat)


def m07(cat):
    CASES["m03-images"][1](cat); accent_colour(cat)


def m08(cat):
    CASES["m01-maccy"][1](cat)
    ch = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    for r, _, fs in os.walk(cat):
        for f in fs:
            if f.endswith(".png"):
                p = os.path.join(r, f); d = open(p, "rb").read(); w, h = struct.unpack(">II", d[16:24])
                exif = b"MM\0*" + struct.pack(">IH", 8, 1) + struct.pack(">HHII", 0x8769, 4, 1, 26) + struct.pack(">I", 0) + struct.pack(">H", 3) + struct.pack(">HHHHI", 0xA001, 3, 0, 1, 0x10000) + struct.pack(">HHII", 0xA002, 4, 1, w) + struct.pack(">HHII", 0xA003, 4, 1, h) + struct.pack(">I", 0)
                open(p, "wb").write(d[:33] + ch(b"sRGB", b"\0") + ch(b"pHYs", struct.pack(">IIB", 2835, 2835, 1)) + ch(b"eXIf", exif) + ch(b"tEXt", b"Software\0make_fixtures_608") + d[33:])


def inject_icc(src, dst, profile):
    """Copies a catalogue with colour chunks in every PNG: iCCP from PROFILE, the gAMA, cHRM and pHYs of an sRGB export. Mac only: no profile is committed."""
    import shutil
    shutil.copytree(src, dst); prof = open(profile, "rb").read()
    ch = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    extra = (ch(b"gAMA", struct.pack(">I", 45455)) + ch(b"cHRM", struct.pack(">8I", 31270, 32900, 64000, 33000, 30000, 60000, 15000, 6000)) + ch(b"iCCP", b"sRGB IEC61966-2.1\0\0" + zlib.compress(prof)) + ch(b"pHYs", struct.pack(">IIB", 2835, 2835, 1)))
    for r, _, fs in os.walk(dst):
        for f in fs:
            if f.endswith(".png"):
                p = os.path.join(r, f); d = open(p, "rb").read(); open(p, "wb").write(d[:33] + extra + d[33:])


CASES = {
    "m01-maccy": ("mac", lambda c: (mac_icon(c), mac_imageset(c, "clipboard.fill", (0, 0, 0), (255, 255, 255), True), mac_imageset(c, "scissors", (40, 40, 40), (230, 230, 230), True),
                                   mac_imageset(c, "paperclip", (200, 60, 30), (250, 140, 90), False), mac_imageset(c, "StatusBarMenuImage", (10, 10, 10), (245, 245, 245), True, swap=True, ring=False))),
    "m02-icon": ("mac", lambda c: mac_icon(c, flat=True)),
    "m03-images": ("mac", lambda c: (mac_imageset(c, "clipboard.fill", (0, 0, 0), (255, 255, 255), True), mac_imageset(c, "scissors", (40, 40, 40), (230, 230, 230), True),
                                    mac_imageset(c, "paperclip", (200, 60, 30), (250, 140, 90), False), mac_imageset(c, "StatusBarMenuImage", (10, 10, 10), (245, 245, 245), True, swap=True, ring=False))),
    "m04-universal": ("mac", lambda c: (mac_imageset(c, "uni", (30, 120, 220), (200, 220, 250), False, idiom="universal"), mac_imageset(c, "unitpl", (0, 0, 0), (255, 255, 255), True, idiom="universal"),
                                       mac_imageset(c, "grey", (128, 128, 128), (60, 60, 60), True, ring=False), colourset(c, "Tint", colour("0.200", "0.400", "0.600"), colour("0.600", "0.400", "0.200")))),
    "i01-nnw": ("ios", i01),
    "i02-darktinted": ("ios", lambda c: ios_icon(c, png(1024, 1024, icon_art(1024, 10)), png(1024, 1024, icon_art(1024, 200)), png(1024, 1024, lambda x, y: (x // 4, x // 4, x // 4, 255)))),
    "i03-dark": ("ios", lambda c: ios_icon(c, png(1024, 1024, icon_art(1024, 60)), png(1024, 1024, icon_art(1024, 160)))),
    "i04-tinted": ("ios", lambda c: ios_icon(c, png(1024, 1024, icon_art(1024, 60)), None, png(1024, 1024, lambda x, y: (y // 4, y // 4, y // 4, 255)))),
    "i05-nuke": ("ios", i05),
    "i06-pdf": ("ios", i06),
    "i07-trns": ("ios", i07),
    "i08-nnw8": ("ios", i08),
    "m06-alpha0": ("mac", m06),
    "i09-accent": ("ios", i09),
    "m07-accent": ("mac", m07),
    "m08-chunks": ("mac", m08),
}


def main(a):
    if a[:1] == ["--list"]:
        for k, (kind, _) in CASES.items(): print(k, kind)
        return
    if a[:1] == ["--inject-icc"]: return inject_icc(*a[1:4])
    if len(a) != 1: sys.exit(__doc__)
    for k, (_, f) in CASES.items():
        cat = os.path.join(a[0], k + ".xcassets"); os.makedirs(cat, exist_ok=True)
        open(os.path.join(cat, "Contents.json"), "w").write(json.dumps({"info": INFO}, indent=2) + "\n"); f(cat)


if __name__ == "__main__": main(sys.argv[1:])
