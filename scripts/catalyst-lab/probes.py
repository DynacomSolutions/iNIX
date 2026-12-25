#!/usr/bin/env python3 -I
"""10.INIX-544: deterministic asset catalogues for the Mac Catalyst actool probes (no binary image is committed).

  probes.py OUTDIR           writes OUTDIR/<probe>.xcassets for every probe
  probes.py --list           names
Each probe is an iOS-style catalogue compiled with `actool --platform macosx --ui-framework-family uikit --target-device ipad`: the Linux writer (scripts/assets/catalystcar.py) must give the
same Assets.car (and the icon writer the same AppIcon.icns) as Xcode, or refuse the catalogue. Probes `c*` exercise the car, `i*` the icns.
"""
import json, os, struct, sys, zlib


def png(w, h, px, ctype=6):
    """px(x, y) -> (r, g, b, a). ctype 6 RGBA, 2 RGB (alpha dropped), 0 grey (red channel)."""
    rows = []
    for y in range(h):
        r = bytearray()
        for x in range(w):
            c = px(x, y)
            r += bytes(c) if ctype == 6 else bytes(c[:3]) if ctype == 2 else bytes(c[:1])
        rows.append(b"\0" + bytes(r))
    ch = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, ctype, 0, 0, 0)) + ch(b"IDAT", zlib.compress(b"".join(rows), 9)) + ch(b"IEND", b"")


def solid(c): return lambda x, y: c
def grad(w, h): return lambda x, y: (x * 255 // max(w - 1, 1), y * 255 // max(h - 1, 1), 128, 255)
def alpha_grad(w, h): return lambda x, y: (200, 40, 90, 255 * x // max(w - 1, 1))
def noise(seed):
    s = [seed]
    def f(x, y):
        s[0] = (s[0] * 1103515245 + 12345) & 0x7FFFFFFF
        v = s[0] >> 8
        return (v & 255, (v >> 8) & 255, (v >> 16) & 255, 255)
    return f
def checker(n): return lambda x, y: (255, 255, 255, 255) if (x // n + y // n) % 2 else (20, 20, 20, 255)
def disc(w, h): return lambda x, y: (240, 160, 20, 255) if (x - w / 2) ** 2 + (y - h / 2) ** 2 < (min(w, h) / 3) ** 2 else (0, 0, 0, 0)


def w_json(p, d):
    os.makedirs(os.path.dirname(p), exist_ok=True); json.dump(d, open(p, "w"), indent=1)


def catalogue(root, imagesets=(), colorsets=(), icon=None):
    """imagesets: [(name, [(scale, w, h, pxfn, ctype)])]; colorsets: [(name, entries)]; icon: (name, [(idiom, size, scale, px or None, fn)])."""
    w_json(f"{root}/Contents.json", {"info": {"author": "xcode", "version": 1}})
    for name, imgs in imagesets:
        d = f"{root}/{name}.imageset"; ents = []
        for sc, w, h, fn, ct in imgs:
            f = f"{name}{sc}x.png"; os.makedirs(d, exist_ok=True); open(f"{d}/{f}", "wb").write(png(w, h, fn, ct)); ents.append({"filename": f, "idiom": "universal", "scale": f"{sc}x"})
        w_json(f"{d}/Contents.json", {"images": ents, "info": {"author": "xcode", "version": 1}})
    for name, ents in colorsets:
        w_json(f"{root}/{name}.colorset/Contents.json", {"colors": ents, "info": {"author": "xcode", "version": 1}})
    if icon:
        name, rows = icon; d = f"{root}/{name}.appiconset"; ents = []
        for idiom, size, sc, px, fn in rows:
            e = {"idiom": idiom, "scale": f"{sc}x", "size": size}
            if isinstance(px, tuple):  # (width, height) of an image that differs from the size entry
                f = f"{idiom}-{size}@{sc}x.png"; os.makedirs(d, exist_ok=True); open(f"{d}/{f}", "wb").write(png(px[0], px[1], fn)); e["filename"] = f
            elif px:
                f = f"{idiom}-{size}@{sc}x.png"; os.makedirs(d, exist_ok=True); open(f"{d}/{f}", "wb").write(png(px, px, fn)); e["filename"] = f
            ents.append(e)
        w_json(f"{d}/Contents.json", {"images": ents, "info": {"author": "xcode", "version": 1}})


def srgb(r, g, b, a="1.0", idiom="universal"):
    return {"color": {"color-space": "srgb", "components": {"red": r, "green": g, "blue": b, "alpha": a}}, "idiom": idiom}


BLUE = (0x1F, 0x6F, 0xEB, 255)
IPHONE = [("20x20", 2, 40), ("20x20", 3, 60), ("29x29", 2, 58), ("29x29", 3, 87), ("40x40", 2, 80), ("40x40", 3, 120), ("60x60", 2, 120), ("60x60", 3, 180)]
IPAD_LAB = [("20x20", 2, 40), ("29x29", 2, 58), ("40x40", 2, 80), ("76x76", 2, 152)]
IPAD_FULL = [("20x20", 1, 20), ("20x20", 2, 40), ("29x29", 1, 29), ("29x29", 2, 58), ("40x40", 1, 40), ("40x40", 2, 80), ("76x76", 1, 76), ("76x76", 2, 152), ("83.5x83.5", 2, 167)]


def icon_rows(ipad, fn, market=BLUE, iphone=True, mfn=None):
    rows = [("iphone", s, sc, px, fn) for s, sc, px in IPHONE] if iphone else []
    rows += [("ipad", s, sc, px, fn) for s, sc, px in ipad]
    rows.append(("ios-marketing", "1024x1024", 1, 1024, mfn or solid(market)))
    return rows


PALETTE = [(255, 0, 0, 255), (0, 255, 0, 255), (0, 0, 255, 255), (255, 255, 0, 255), (255, 0, 255, 255), (0, 255, 255, 255), (128, 0, 0, 255), (0, 128, 0, 255), (0, 0, 128, 255), (128, 128, 0, 255),
           (128, 0, 128, 255), (0, 128, 128, 255), (255, 128, 0, 255), (255, 0, 128, 255), (128, 255, 0, 255), (0, 255, 128, 255), (128, 0, 255, 255), (0, 128, 255, 255)]


def distinct_rows(ipad, iphone=True, market=True):
    """Every icon file its own solid colour (PALETTE in file order), so that the icns shows which file feeds which entry."""
    rows, i = [], 0
    for idiom, lst in (("iphone", IPHONE if iphone else []), ("ipad", ipad)):
        for s, sc, px in lst:
            rows.append((idiom, s, sc, px, solid(PALETTE[i]))); i += 1
    if market: rows.append(("ios-marketing", "1024x1024", 1, 1024, solid((255, 255, 255, 255))))
    return rows


def level_rows(cm, ci):
    """Marketing icon colour cm, every other icon colour ci: the Catalyst template for the entries cut from the marketing icon (16, 128, 256) and for the 32 px one (an ipad icon)."""
    return icon_rows(IPAD_LAB, solid(ci), mfn=solid(cm))


def lines_img(n, period, start, val, bg, vertical=True, thick=1):
    """n by n greyscale-valued RGBA: lines of `val` (thickness `thick`) every `period` pixels from `start`, on `bg`."""
    def f(x, y):
        c = x if vertical else y
        on = c >= start and (c - start) % period < thick
        v = val if on else bg
        return (v, v, v, 255)
    return f


def marketing_rows(n, fn):
    """An icon set whose marketing image is n by n pixels (the entry still says 1024x1024), the ipad icons solid."""
    rows = [("ipad", s, sc, px, solid(BLUE)) for s, sc, px in IPAD_LAB]
    rows.append(("ios-marketing", "1024x1024", 1, "M", fn)); return rows, n


def probes():
    P = {}
    P["s1-distinct"] = lambda r: catalogue(r, [], [], ("AppIcon", distinct_rows(IPAD_LAB)))
    P["s2-distinct-ipad-full"] = lambda r: catalogue(r, [], [], ("AppIcon", distinct_rows(IPAD_FULL, iphone=False)))
    P["s3-distinct-no-market"] = lambda r: catalogue(r, [], [], ("AppIcon", distinct_rows(IPAD_FULL, iphone=False, market=False)))
    P["s4-distinct-iphone-market"] = lambda r: catalogue(r, [], [], ("AppIcon", distinct_rows([], market=True)))
    P["s5-distinct-ipad-76-only"] = lambda r: catalogue(r, [], [], ("AppIcon", distinct_rows([("76x76", 2, 152)], iphone=False)))
    P["s6-distinct-ipad-40-76"] = lambda r: catalogue(r, [], [], ("AppIcon", distinct_rows([("40x40", 2, 80), ("76x76", 2, 152)], iphone=False)))
    levels = [(255, 255, 255), (0, 0, 0), (254, 253, 252), (251, 241, 233), (223, 211, 199), (190, 181, 170), (160, 151, 143), (131, 127, 121), (101, 97, 91), (73, 67, 61), (47, 43, 37), (29, 23, 19),
              (17, 13, 11), (7, 5, 3), (2, 1, 0), (1, 2, 3), (199, 7, 241), (13, 239, 97), (181, 61, 5), (37, 157, 223), (89, 211, 131), (233, 17, 149), (149, 29, 211), (71, 251, 53), (221, 127, 41), (113, 3, 179),
              (59, 193, 239), (241, 83, 13), (167, 227, 71), (31, 111, 235), (220, 30, 30), (128, 128, 128)]
    for i, c in enumerate(levels):
        cm = c + (255,); ci = tuple(255 - v for v in c) + (255,)
        P[f"t{i:02d}-level"] = (lambda cm, ci: lambda r: catalogue(r, [], [], ("AppIcon", level_rows(cm, ci))))(cm, ci)
    P["c01-lab"] = lambda r: catalogue(r, [("Logo", [(1, 16, 16, solid(BLUE), 6), (2, 32, 32, solid(BLUE), 6), (3, 48, 48, solid(BLUE), 6)])], [("Brand", [srgb("0.2", "0.4", "0.8")])], ("AppIcon", icon_rows(IPAD_LAB, solid(BLUE))))
    P["c02-images"] = lambda r: catalogue(r, [("Grad", [(1, 40, 30, grad(40, 30), 6), (2, 80, 60, grad(80, 60), 6)]), ("Alpha", [(1, 24, 24, alpha_grad(24, 24), 6), (2, 48, 48, alpha_grad(48, 48), 6)]),
                                               ("OneX", [(1, 100, 50, noise(1), 6)]), ("TwoX", [(2, 120, 80, noise(2), 6)]), ("Three", [(3, 90, 90, noise(3), 6)]), ("Grey", [(1, 32, 32, grad(32, 32), 0), (2, 64, 64, grad(64, 64), 0)]),
                                               ("Rgb", [(2, 50, 50, grad(50, 50), 2)]), ("Big", [(2, 400, 300, noise(4), 6)]), ("Disc", [(1, 64, 64, disc(64, 64), 6), (2, 128, 128, disc(128, 128), 6)])], [], None)
    P["c03-many-small"] = lambda r: catalogue(r, [(f"S{i:02d}", [(1, 12 + i, 10 + i, noise(10 + i), 6), (2, 24 + 2 * i, 20 + 2 * i, noise(50 + i), 6)]) for i in range(10)], [], None)
    P["c04-colors"] = lambda r: catalogue(r, [], [("Red", [srgb("1.0", "0.0", "0.0")]), ("Teal", [srgb("0.1", "0.6", "0.55", "0.5")]), ("Hex", [srgb("0x33", "0x66", "0x99")]), ("Grey", [{"color": {"color-space": "gray-gamma-22", "components": {"white": "0.5", "alpha": "1.0"}}, "idiom": "universal"}]),
                                                  ("P3", [{"color": {"color-space": "display-p3", "components": {"red": "0.9", "green": "0.2", "blue": "0.3", "alpha": "1.0"}}, "idiom": "universal"}]), ("Dark", [srgb("1", "1", "1"), {"appearances": [{"appearance": "luminosity", "value": "dark"}], "color": {"color-space": "srgb", "components": {"red": "0", "green": "0", "blue": "0", "alpha": "1"}}, "idiom": "universal"}])])
    P["c05-icon-ipad-full"] = lambda r: catalogue(r, [], [], ("AppIcon", icon_rows(IPAD_FULL, noise(7), iphone=False, mfn=noise(8))))
    P["c06-icon-noise"] = lambda r: catalogue(r, [], [], ("AppIcon", icon_rows(IPAD_LAB, noise(9), mfn=noise(10))))
    P["c07-icon-no-ipad"] = lambda r: catalogue(r, [], [], ("AppIcon", icon_rows([], solid(BLUE))))
    P["c08-icon-iphone-only-market"] = lambda r: catalogue(r, [], [], ("AppIcon", [("ios-marketing", "1024x1024", 1, 1024, solid(BLUE))]))
    P["c09-icon-no-market"] = lambda r: catalogue(r, [], [], ("AppIcon", [("ipad", s, sc, px, solid(BLUE)) for s, sc, px in IPAD_LAB]))
    P["c10-only-logo-1x"] = lambda r: catalogue(r, [("Logo", [(1, 16, 16, solid(BLUE), 6)])], [], None)
    for n, fn in (("white", solid((255, 255, 255, 255))), ("black", solid((0, 0, 0, 255))), ("blue", solid(BLUE)), ("red", solid((220, 30, 30, 255))), ("grey", solid((128, 128, 128, 255))), ("half", solid((31, 111, 235, 128))),
                  ("gradient", grad(1024, 1024)), ("noise", noise(11)), ("checker", checker(64)), ("disc", disc(1024, 1024))):
        P[f"i-{n}"] = (lambda fn: lambda r: catalogue(r, [], [], ("AppIcon", icon_rows(IPAD_LAB, solid(BLUE), mfn=fn))))(fn)
    P["i-ipad-differs"] = lambda r: catalogue(r, [], [], ("AppIcon", icon_rows(IPAD_LAB, solid((220, 30, 30, 255)), mfn=solid(BLUE))))
    for lv in list(range(3, 253, 5)) + [255]:  # grey ramp: how the template maps one colour value, without cross-channel effects
        P[f"g{lv:03d}"] = (lambda lv: lambda r: catalogue(r, [], [], ("AppIcon", level_rows((lv, lv, lv, 255), (255 - lv, 255 - lv, 255 - lv, 255)))))(lv)
    for ch, name in enumerate("rgb"):  # one channel only
        for lv in range(8, 256, 24):
            P[f"p{name}{lv:03d}"] = (lambda ch, lv: lambda r: catalogue(r, [], [], ("AppIcon", level_rows(tuple(lv if k == ch else 0 for k in range(3)) + (255,), tuple(255 - lv if k == ch else 255 for k in range(3)) + (255,)))))(ch, lv)
    for j in range(86):  # the template maps each channel alone (checked on the g probes): three levels per probe cover 0..255
        lv = tuple(min(255, 3 * j + k) for k in range(3)) + (255,)
        P[f"v{j:02d}"] = (lambda lv: lambda r: catalogue(r, [], [], ("AppIcon", level_rows(lv, lv))))(lv)
    P["s7-distinct-no-market-2x"] = lambda r: catalogue(r, [], [], ("AppIcon", distinct_rows(IPAD_LAB, iphone=False, market=False)))
    # 10.INIX-547: resampler probes. A marketing image of n px (n may differ from 1024: does actool accept it, and which stages does it run?) with lines or colour blocks.
    def mk(n, fn): return lambda r: catalogue(r, [], [], ("AppIcon", [("ipad", s, sc, px, solid(BLUE)) for s, sc, px in IPAD_LAB] + [("ios-marketing", "1024x1024", 1, (n, n), fn)]))
    for n, per in ((256, 17), (1024, 68), (512, 34)):
        for i, (val, bg) in enumerate(((255, 0), (128, 0), (0, 255), (255, 128))):
            P[f"r{n}-l{i}"] = mk(n, lines_img(n, per, 8, val, bg))
        P[f"r{n}-l4"] = mk(n, lines_img(n, per, 8 + per // 2, 255, 0))      # shifted: other phases
        P[f"r{n}-h0"] = mk(n, lines_img(n, per, 8, 255, 0, vertical=False))  # horizontal lines
        P[f"r{n}-w3"] = mk(n, lines_img(n, per, 8, 255, 0, thick=3))
    P["r208-l0"] = mk(208, lines_img(208, 17, 8, 255, 0)); P["r128-l0"] = mk(128, lines_img(128, 17, 8, 255, 0)); P["r16-l0"] = mk(16, lines_img(16, 3, 1, 255, 0))
    def blocks(n, c, bgc):
        w = n // 16
        return lambda x, y: tuple(c) + (255 * (x // w) // 15,) if (y // w) % 2 == 0 else tuple(bgc) + (255 * (x // w) // 15,)
    for k, (c, bgc) in enumerate((((255, 128, 0), (0, 0, 0)), ((0, 0, 0), (255, 255, 255)), ((255, 255, 255), (0, 0, 255)), ((200, 30, 90), (30, 200, 90)))):
        P[f"a256-{k}"] = mk(256, blocks(256, c, bgc)); P[f"a1024-{k}"] = mk(1024, blocks(1024, c, bgc))
    def edge_alpha(n, a):  # left half opaque colour, right half colour with alpha a, then a clear stripe at the end
        return lambda x, y: (240, 160, 20, 255) if x < n // 2 else ((240, 160, 20, a) if x < n - n // 8 else (240, 160, 20, 0))
    for a in (0, 64, 128, 192):
        P[f"a256-e{a}"] = mk(256, edge_alpha(256, a))
    return P


if __name__ == "__main__":
    a = sys.argv[1:]
    only = a[a.index("--only") + 1].split(",") if "--only" in a else None
    if only: i = a.index("--only"); del a[i:i + 2]
    sel = {n: f for n, f in probes().items() if not only or n.startswith(tuple(only))}
    if a == ["--list"]: print("\n".join(sel))
    else:
        for n, f in sel.items(): f(os.path.join(a[0], n + ".xcassets"))
