#!/usr/bin/env python3
"""Valid tvOS catalogues and probes (7.INIX-240): python3 scripts/assets/make_oracle_240.py DIR [NAME...] | --fixture DIR
Every catalogue is a brand asset whose 400x240 and 1280x768 app icon stacks have a back layer that fills the canvas (actool accepts it, unlike the 4.INIX-018 fixture), plus Top Shelf
images at 1x and 2x, grey (GA8) and colour, and stack layers of the opacity and grey classes. `--fixture DIR` writes the committed fixture examples/asset-fixtures/tvos-valid.xcassets
(same as the catalogue `valid`). The workflow actool-oracle.yml (scope tvos240) compiles them with actool; tvcar.py --self-test compares its cars by payload.
Python 3.9 standard library only (the Mac runner's python3)."""
import json, os, random, struct, sys, zlib

INFO = {"author": "xcode", "version": 1}
SHELF = {"top-shelf-image": ("Top Shelf Image", 1920, 720), "top-shelf-image-wide": ("Top Shelf Image Wide", 2320, 720)}
W, H = 400, 240

def png(w, h, rowfn, ctype=6):
    """rowfn(y) -> the bytes of row y in the channels of ctype (0 grey, 4 grey+alpha, 6 RGBA); equal consecutive rows are built once."""
    ch = {0: 1, 4: 2, 6: 4}[ctype]; cache = [None, None]
    def row(y):
        if cache[0] != y // 1 and cache[1] is not None and getattr(rowfn, "static", False): return cache[1]
        r = rowfn(y); cache[0], cache[1] = y, r; assert len(r) == w * ch, (len(r), w, ch); return r
    raw = b"".join(b"\0" + row(y) for y in range(h))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, ctype, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b"")

def static(f): f.static = True; return f
def solid(c, w): return static(lambda y: bytes(c) * w)
def hgrad(w, mk): return static(lambda y: b"".join(bytes(mk(x, w)) for x in range(w)))  # a horizontal ramp, equal rows
def vgrad(w, h, mk): return lambda y: bytes(mk(y, h)) * w
def noise(w, ch, seed, levels=256, alpha=None):
    r = random.Random(seed)
    def f(y):
        b = bytearray(r.randbytes(w * ch)); 
        for i in range(0, len(b), ch): b[i] = b[i] % levels * (255 // (levels - 1)) if levels > 1 else 0
        if alpha is not None:  # last channel of ctype 4: translucent from the noise, never below 40
            for i in range(ch - 1, len(b), ch): b[i] = 40 + b[i] % 216
        return bytes(b)
    return f


def layer(cw, ch, s, spec):
    """PNG of one stack layer at scale s. spec: ('fill', rgba | 'ramp' | 'grey') fills the canvas; ('rect', w, h, rgba | 'grey' | 'half') is a w x h point layer."""
    kind = spec[0]; w, h = (cw, ch) if kind == "fill" else (spec[1], spec[2]); pw, ph = w * s, h * s; c = spec[1] if kind == "fill" else spec[3]
    if c == "ramp": return png(pw, ph, hgrad(pw, lambda x, w: (x * 255 // (w - 1), 60 + x * 100 // (w - 1), 200 - x * 150 // (w - 1), 255)))
    if c == "grey": return png(pw, ph, vgrad(pw, ph, lambda y, h: (60 + y * 120 // (h - 1),) * 3 + (255,)))
    if c == "greya": return png(pw, ph, vgrad(pw, ph, lambda y, h: (200,) * 3 + (40 + y * 180 // (h - 1),)))
    if c == "half": return png(pw, ph, vgrad(pw, ph, lambda y, h: (230, 80, 60, 40 + y * 180 // (h - 1))))
    return png(pw, ph, solid(c, pw))

def noise_png(w, h, kind, seed):
    """Top Shelf image bytes by kind: col (RGB noise on a ramp, opaque), ramp (smooth colour), grey (ctype 6 with equal channels), g0 (ctype 0), g4 (ctype 4, opaque), g4a (ctype 4, translucent), gnoise (ctype 0 noise)."""
    if kind == "solid": return png(w, h, solid((9, 9, 9, 255), w))
    if kind == "solid2": return png(w, h, solid((9 + (w & 7), 9, 9, 255), w))
    if kind == "ramp": return png(w, h, hgrad(w, lambda x, w: (x * 255 // (w - 1), 30 + x * 120 // (w - 1), 220 - x * 160 // (w - 1), 255)))
    if kind == "col":
        r = random.Random(seed); return png(w, h, lambda y: b"".join(bytes((r.randrange(256) if x % 7 == 0 else 20 + x * 200 // w, 90, 160 - y * 100 // h, 255)) for x in range(w)))
    if kind == "grey": return png(w, h, hgrad(w, lambda x, w: (30 + x * 190 // (w - 1),) * 3 + (255,)))
    if kind == "g0": return png(w, h, static(lambda y: bytes(30 + x * 190 // (w - 1) for x in range(w))), 0)
    if kind == "g4": return png(w, h, static(lambda y: b"".join(bytes((30 + x * 190 // (w - 1), 255)) for x in range(w))), 4)
    if kind == "g4a": return png(w, h, lambda y: b"".join(bytes((30 + x * 190 // (w - 1), 40 + y * 215 // (h - 1))) for x in range(w)), 4)
    if kind == "gnoise": return png(w, h, noise(w, 1, seed), 0)
    if kind == "gnoisea": return png(w, h, noise(w, 2, seed, alpha=True), 4)
    raise ValueError(kind)

def js(p, o):
    os.makedirs(os.path.dirname(p), exist_ok=True); open(p, "w").write(json.dumps(o, indent=2, sort_keys=True) + "\n")

def stack_dir(sd, cw, ch, ls_, scales):
    """An .imagestack folder: layers L0 (back) to Ln (front); a spec ('empty',) writes a layer whose image set names no file."""
    names = ["L%d" % i for i in range(len(ls_))][::-1]
    js(os.path.join(sd, "Contents.json"), {"layers": [{"filename": n + ".imagestacklayer"} for n in names], "info": INFO})
    for n, spec in zip(reversed(names), ls_):
        ld = os.path.join(sd, n + ".imagestacklayer"); js(os.path.join(ld, "Contents.json"), {"info": INFO})
        if spec[0] == "empty": js(os.path.join(ld, "Content.imageset", "Contents.json"), {"images": [{"idiom": "tv", "scale": "%dx" % k} for k in (1, 2)], "info": INFO}); continue
        js(os.path.join(ld, "Content.imageset", "Contents.json"), {"images": [{"filename": "l%d.png" % k, "idiom": "tv", "scale": "%dx" % k} for k in scales], "info": INFO})
        for k in scales: open(os.path.join(ld, "Content.imageset", "l%d.png" % k), "wb").write(layer(cw, ch, k, spec))

def write(root, name, small, large, shelf=(), plain=None, colour=False, ss=(1, 2), ls=(1,), extra=None):
    """small, large: layer specs back to front (None leaves that stack out of the brand asset, 7.INIX-664). shelf: [(role, [(scale, kind)])]. plain: [(scale, kind)] of a Poster image set.
    extra: a function of (catalogue path, seed) that writes further assets (7.INIX-664). Returns the catalogue path."""
    cat = os.path.join(root, name + ".xcassets"); b = os.path.join(cat, "Brand.brandassets"); seed = sum(map(ord, name))
    js(os.path.join(cat, "Contents.json"), {"info": INFO})
    assets = [a for a, l in (({"filename": "Icon - Large.imagestack", "idiom": "tv", "role": "primary-app-icon", "size": "1280x768"}, large), ({"filename": "Icon - Small.imagestack", "idiom": "tv", "role": "primary-app-icon", "size": "400x240"}, small)) if l is not None]
    for stack, cw, ch, ls_, scales in (("Icon - Small", W, H, small, ss), ("Icon - Large", 1280, 768, large, ls)):
        if ls_ is not None: stack_dir(os.path.join(b, stack + ".imagestack"), cw, ch, ls_, scales)
    for role, imgs in shelf:
        stem, w, h = SHELF[role]; assets.append({"filename": stem + ".imageset", "idiom": "tv", "role": role, "size": f"{w}x{h}"})
        d = os.path.join(b, stem + ".imageset"); js(os.path.join(d, "Contents.json"), {"images": [{"filename": "t%d.png" % s, "idiom": "tv", "scale": "%dx" % s} for s, _ in imgs], "info": INFO})
        for s, kind in imgs:
            if kind.startswith("tiny"):  # 4.INIX-504: Top Shelf images of the committed 4.INIX-018 fixture's small sizes (96 x 36, 116 x 36: the packer takes them), tinygrey / tinycol / tinyg4 (grey with alpha)
                tw, th = (96, 36) if role == "top-shelf-image" else (116, 36); tw, th = tw * s, th * s
                open(os.path.join(d, "t%d.png" % s), "wb").write(noise_png(tw, th, {"tinygrey": "grey", "tinycol": "ramp", "tinyg4": "g4", "tinysolid": "solid", "tinysolid2": "solid2"}[kind], seed + s)); continue
            q = 8 if kind == "col" or kind.startswith("gn") else 1  # noise images are an eighth of the size (actool only warns): their cars stay small enough for the job log
            open(os.path.join(d, "t%d.png" % s), "wb").write(noise_png(w * s // q, h * s // q, kind, seed + s))
    js(os.path.join(b, "Contents.json"), {"assets": assets, "info": INFO})
    for stem, imgs in (plain or {}).items():  # plain image sets at the top: [(scale, kind)] of small images (the packer's candidates)
        d = os.path.join(cat, stem + ".imageset"); js(os.path.join(d, "Contents.json"), {"images": [{"filename": "p%d.png" % s, "idiom": "tv", "scale": "%dx" % s} for s, _ in imgs], "info": INFO})
        for s, kind in imgs: open(os.path.join(d, "p%d.png" % s), "wb").write(noise_png(48 * s, 32 * s, "gnoise" if kind == "gnoise" else kind, seed + s))
    if extra: extra(cat, seed)
    if colour: js(os.path.join(cat, "Colour-TV.colorset", "Contents.json"), {"colors": [{"color": {"color-space": "srgb", "components": {"alpha": "1.000", "blue": "0.6", "green": "0.4", "red": "0.2"}}, "idiom": "tv"}], "info": INFO})
    return cat

FILL, RAMP = ("fill", (20, 60, 140, 255)), ("fill", "ramp")
def rect(w, h, c): return ("rect", w, h, c)
SMALL3 = [RAMP, rect(200, 120, "half"), rect(100, 60, (255, 255, 255, 255))]
LARGE3 = [RAMP, rect(640, 384, "half"), rect(320, 192, (255, 255, 255, 255))]
S12 = [("top-shelf-image", [(1, "ramp"), (2, "ramp")]), ("top-shelf-image-wide", [(1, "ramp"), (2, "ramp")])]
G12 = [("top-shelf-image", [(1, "grey"), (2, "grey")]), ("top-shelf-image-wide", [(1, "col"), (2, "col")])]
def shelf(role, *imgs): return [(role, list(imgs))]
T = "top-shelf-image"
CATALOGUES = {
    # the committed fixture: three layer stacks, 1x and 2x Top Shelf images (grey and colour), a grey plain image set pair, a colour set
    "valid": dict(small=SMALL3, large=LARGE3, shelf=[(T, [(1, "grey"), (2, "grey")]), ("top-shelf-image-wide", [(1, "ramp"), (2, "ramp")])], plain={"Poster": [(1, "g0"), (2, "g0")]}, colour=True),
    # Top Shelf images: scales, colour and grey classes (one catalogue each, a valid stack beside them)
    "t240_S_col1": dict(small=SMALL3[:2], large=LARGE3[:2], shelf=shelf(T, (1, "ramp"))),
    "t240_S_col2": dict(small=SMALL3[:2], large=LARGE3[:2], shelf=shelf(T, (2, "ramp"))),
    "t240_S_col12": dict(small=SMALL3[:2], large=LARGE3[:2], shelf=shelf(T, (1, "ramp"), (2, "ramp"))),
    "t240_S_colnoise12": dict(small=SMALL3[:2], large=LARGE3[:2], shelf=shelf(T, (1, "col"), (2, "col"))),
    "t240_S_grey1": dict(small=SMALL3[:2], large=LARGE3[:2], shelf=shelf(T, (1, "grey"))),
    "t240_S_grey2": dict(small=SMALL3[:2], large=LARGE3[:2], shelf=shelf(T, (2, "grey"))),
    "t240_S_grey12": dict(small=SMALL3[:2], large=LARGE3[:2], shelf=shelf(T, (1, "grey"), (2, "grey"))),
    "t240_S_g0": dict(small=SMALL3[:2], large=LARGE3[:2], shelf=shelf(T, (1, "g0"), (2, "g0"))),
    "t240_S_g4": dict(small=SMALL3[:2], large=LARGE3[:2], shelf=shelf(T, (1, "g4"), (2, "g4"))),
    "t240_S_g4a": dict(small=SMALL3[:2], large=LARGE3[:2], shelf=shelf(T, (1, "g4a"), (2, "g4a"))),
    "t240_S_gnoise": dict(small=SMALL3[:2], large=LARGE3[:2], shelf=shelf(T, (1, "gnoise"), (2, "gnoise"))),
    "t240_S_gnoisea": dict(small=SMALL3[:2], large=LARGE3[:2], shelf=shelf(T, (1, "gnoisea"), (2, "gnoisea"))),
    "t240_S_both": dict(small=SMALL3[:2], large=LARGE3[:2], shelf=S12),
    "t240_S_gmix": dict(small=SMALL3[:2], large=LARGE3[:2], shelf=G12),
    # 4.INIX-504: small Top Shelf images (packed as atlas members) in the grey and colour classes, one or both roles; the BITMAPKEYS order of the committed tvos-whole car differs from the allocation order here
    "t240_B_tinygrey": dict(small=SMALL3[:2], large=LARGE3[:2], shelf=[(T, [(1, "tinygrey")]), ("top-shelf-image-wide", [(1, "tinygrey")])]),
    "t240_B_tinycol": dict(small=SMALL3[:2], large=LARGE3[:2], shelf=[(T, [(1, "tinycol")]), ("top-shelf-image-wide", [(1, "tinycol")])]),
    "t240_B_tinymixa": dict(small=SMALL3[:2], large=LARGE3[:2], shelf=[(T, [(1, "tinygrey")]), ("top-shelf-image-wide", [(1, "tinycol")])]),
    "t240_B_tinymixb": dict(small=SMALL3[:2], large=LARGE3[:2], shelf=[(T, [(1, "tinycol")]), ("top-shelf-image-wide", [(1, "tinygrey")])]),
    "t240_B_tinyg4": dict(small=SMALL3[:2], large=LARGE3[:2], shelf=[(T, [(1, "tinyg4")]), ("top-shelf-image-wide", [(1, "tinyg4")])]),
    "t240_B_tinyts": dict(small=SMALL3[:2], large=LARGE3[:2], shelf=[(T, [(1, "tinygrey")])]),
    "t240_B_tinygrey12": dict(small=SMALL3[:2], large=LARGE3[:2], shelf=[(T, [(1, "tinygrey"), (2, "tinygrey")]), ("top-shelf-image-wide", [(1, "tinygrey"), (2, "tinygrey")])]),
    "t240_B_tinyplain": dict(small=SMALL3[:2], large=LARGE3[:2], shelf=[(T, [(1, "tinygrey")]), ("top-shelf-image-wide", [(1, "tinygrey")])], plain={"PA": [(1, "g0"), (2, "g0")], "PB": [(1, "ramp"), (2, "ramp")]}, colour=True),
    "t240_B_tinysolid": dict(small=SMALL3[:2], large=LARGE3[:2], shelf=[(T, [(1, "tinysolid")]), ("top-shelf-image-wide", [(1, "tinysolid")])]),
    "t240_B_tinysolid2": dict(small=SMALL3[:2], large=LARGE3[:2], shelf=[(T, [(1, "tinysolid")]), ("top-shelf-image-wide", [(1, "tinysolid2")])]),
    # stack layers above the back layer: opaque, translucent, grey, and several of one class
    "t240_L_opaque": dict(small=[RAMP, rect(100, 60, (255, 255, 255, 255))], large=[RAMP, rect(320, 192, (255, 255, 255, 255))]),
    "t240_L_two_opaque": dict(small=[RAMP, rect(100, 60, (255, 255, 255, 255)), rect(60, 40, (0, 200, 0, 255))], large=[RAMP, rect(320, 192, (255, 255, 255, 255)), rect(200, 120, (0, 200, 0, 255))]),
    "t240_L_trans": dict(small=[RAMP, rect(200, 120, "half")], large=[RAMP, rect(640, 384, "half")]),
    "t240_L_two_trans": dict(small=[RAMP, rect(200, 120, "half"), rect(100, 60, "half")], large=[RAMP, rect(640, 384, "half"), rect(320, 192, "half")]),
    "t240_L_grey": dict(small=[RAMP, rect(100, 60, "grey")], large=[RAMP, rect(320, 192, "grey")]),
    "t240_L_two_grey": dict(small=[RAMP, rect(100, 60, "grey"), rect(60, 40, "grey")], large=[RAMP, rect(320, 192, "grey"), rect(200, 120, "grey")]),
    "t240_L_greya": dict(small=[RAMP, rect(100, 60, "greya"), rect(60, 40, "greya")], large=[RAMP, rect(320, 192, "greya"), rect(200, 120, "greya")]),
    "t240_L_backgrey": dict(small=[("fill", "grey"), rect(100, 60, (255, 255, 255, 255))], large=[("fill", "grey"), rect(320, 192, (255, 255, 255, 255))]),
    "t240_L_mixed": dict(small=[RAMP, rect(100, 60, (255, 255, 255, 255)), rect(100, 60, "grey"), rect(100, 60, "half"), rect(60, 40, "half")], large=[RAMP, rect(320, 192, (255, 255, 255, 255)), rect(320, 192, "grey"), rect(320, 192, "half"), rect(200, 120, "half")]),
    "t240_L_1x": dict(small=SMALL3, large=LARGE3, ss=(1,)),
    # plain image sets (4.INIX-184 classes, tvOS idiom): grey and colour pairs at 1x and 2x
    "t240_I_grey": dict(small=SMALL3[:2], large=LARGE3[:2], plain={"PA": [(1, "g0"), (2, "g0")], "PB": [(1, "g0"), (2, "g0")]}),
    "t240_I_grey4": dict(small=SMALL3[:2], large=LARGE3[:2], plain={"PA": [(1, "g4a"), (2, "g4a")], "PB": [(1, "g4a"), (2, "g4a")]}),
    "t240_I_rgba": dict(small=SMALL3[:2], large=LARGE3[:2], plain={"PA": [(1, "ramp"), (2, "ramp")], "PB": [(1, "col"), (2, "col")]}),
}

# 7.INIX-664: tvOS catalogues that tvcar.py refused before this row, other asset kinds beside a small brand asset (actool needs the app icon `Brand`) and other stack shapes.
# Their actool outputs are examples/asset-oracle{,-xcode27}/c664; scripts/assets/compare_664.py runs the Linux stand-in over them. The prefixes I, L, S, B keep them in the print steps of scope tvos240.
WHITE = (255, 255, 255, 255)
BS, BL = [FILL, rect(100, 60, WHITE)], [FILL, rect(320, 192, WHITE)]  # the small brand asset beside the probed asset

def ex_data(cat, seed, idiom="universal", folder=None, name="Config"):
    d = os.path.join(cat, *( [folder] if folder else []), name + ".dataset")
    js(os.path.join(d, "Contents.json"), {"data": [{"filename": "config.json", "idiom": idiom, "universal-type-identifier": "public.json"}], "info": INFO})
    open(os.path.join(d, "config.json"), "w").write('{"name": "fixture", "seed": %d}\n' % seed)

def ex_image(cat, seed, idiom="tv", folder=None, name="Picture", kind="ramp"):
    d = os.path.join(cat, *([folder] if folder else []), name + ".imageset")
    js(os.path.join(d, "Contents.json"), {"images": [{"filename": "p%d.png" % s, "idiom": idiom, "scale": "%dx" % s} for s in (1, 2)], "info": INFO})
    for s in (1, 2): open(os.path.join(d, "p%d.png" % s), "wb").write(noise_png(48 * s, 32 * s, kind, seed + s))

def ex_colour(cat, seed, idiom="tv", folder=None, name="Tint"):
    js(os.path.join(cat, *([folder] if folder else []), name + ".colorset", "Contents.json"), {"colors": [{"color": {"color-space": "srgb", "components": {"alpha": "1.000", "blue": "0.6", "green": "0.4", "red": "0.2"}}, "idiom": idiom}], "info": INFO})

def ex_group(cat, seed, ns=False):
    js(os.path.join(cat, "Group", "Contents.json"), {"info": INFO, **({"properties": {"provides-namespace": True}} if ns else {})})
    ex_image(cat, seed, folder="Group"); ex_colour(cat, seed, folder="Group")

def ex_stack(cat, seed, layers=None, scales=(1, 2)):
    """A top-level image stack (not in a brand asset), its back layer 300 x 180 points."""
    stack_dir(os.path.join(cat, "Focus.imagestack"), 300, 180, layers or [FILL, rect(150, 90, WHITE)], scales)

def ex_sprite(cat, seed):
    js(os.path.join(cat, "Sprites.spriteatlas", "Contents.json"), {"info": INFO})
    ex_image(cat, seed, folder="Sprites.spriteatlas", name="A", kind="ramp"); ex_image(cat, seed + 9, folder="Sprites.spriteatlas", name="B", kind="g0")

def ex_launch(cat, seed):
    d = os.path.join(cat, "Launch.launchimage")
    js(os.path.join(d, "Contents.json"), {"images": [{"extent": "full-screen", "filename": "launch.png", "idiom": "tv", "minimum-system-version": "11.0", "orientation": "landscape", "scale": "1x"}], "info": INFO})
    open(os.path.join(d, "launch.png"), "wb").write(png(1920, 1080, solid((20, 30, 40, 255), 1920)))

def kw(f, **k): return lambda cat, seed: f(cat, seed, **k)
CASES664 = {
    # other asset kinds
    "t240_I_664data": dict(extra=ex_data),
    "t240_I_664datatv": dict(extra=kw(ex_data, idiom="tv")),
    "t240_I_664group": dict(extra=ex_group),
    "t240_I_664ns": dict(extra=kw(ex_group, ns=True)),
    "t240_I_664univ": dict(extra=kw(ex_image, idiom="universal")),
    "t240_I_664univc": dict(extra=kw(ex_colour, idiom="universal")),
    "t240_I_664stack": dict(extra=ex_stack),
    "t240_I_664sprite": dict(extra=ex_sprite),
    "t240_I_664launch": dict(extra=ex_launch),
    # other stack shapes
    "t240_L_664small": dict(large=None),
    "t240_L_664large": dict(small=None),
    "t240_L_664one": dict(small=[RAMP], large=[RAMP]),
    "t240_L_664two2x": dict(ss=(2,)),
    "t240_L_664large2x": dict(ls=(1, 2)),
    "t240_L_664empty": dict(small=[FILL, ("empty",), rect(100, 60, WHITE)], large=[FILL, ("empty",), rect(320, 192, WHITE)]),
    "t240_L_664six": dict(small=[FILL] + [rect(40 + 20 * i, 24 + 12 * i, WHITE if i % 2 else (0, 120, 200, 255)) for i in range(5)], large=BL),
    "t240_L_664big": dict(small=[FILL, rect(420, 252, "half")], large=[FILL, rect(1344, 806, "half")]),
    "t240_L_664odd": dict(small=[FILL, rect(101, 61, WHITE)], large=[FILL, rect(321, 193, WHITE)]),
    "t240_S_664shelf": dict(small=None, large=None, shelf=[(T, [(1, "tinygrey")]), ("top-shelf-image-wide", [(1, "tinycol")])]),
}
CASES664 = {n: dict(dict(small=BS, large=BL), **c) for n, c in CASES664.items()}

def variant(root, name):
    """4.INIX-504: the committed tvOS fixture (examples/asset-fixtures/tvos.xcassets, stacks that do not fill the canvas: actool reports errors) with parts removed, to find what orders its BITMAPKEYS tree."""
    import shutil
    here = os.path.dirname(os.path.abspath(__file__)); dst = os.path.join(root, name + ".xcassets"); shutil.copytree(os.path.join(here, "..", "..", "examples", "asset-fixtures", "tvos.xcassets"), dst)
    b = os.path.join(dst, "App Icon & Top Shelf Image.brandassets"); drop = {"V0": [], "V1": ["Large"], "V2": ["Image-TV.imageset", "Colour-TV.colorset"], "V3": ["Wide"], "V4": ["Large", "Small"], "V5": ["Small"], "V6": ["Image-TV.imageset", "Colour-TV.colorset", "Large", "Small"], "V7": ["TSONLY"], "V8": ["GRADTS"], "V9": ["GRADTS", "Image-TV.imageset", "Colour-TV.colorset"]}[name.split("_")[2]]
    c = json.load(open(os.path.join(b, "Contents.json")))
    for d in drop:
        if d == "TSONLY": continue
        if d == "GRADTS":
            for sub, (tw, th) in (("Top Shelf Image.imageset", (96, 36)), ("Top Shelf Image Wide.imageset", (116, 36))): open(os.path.join(b, sub, "t.png"), "wb").write(noise_png(tw, th, "grey", 7))
            continue
        if d.endswith((".imageset", ".colorset")): shutil.rmtree(os.path.join(dst, d))
        else: c["assets"] = [a for a in c["assets"] if d not in a["filename"]]
        if d == "Wide": c["assets"] = [a for a in c["assets"] if a["filename"] != "Top Shelf Image Wide.imageset"]
    if "TSONLY" in drop: c["assets"] = [a for a in c["assets"] if a["filename"] != "Top Shelf Image.imageset"]
    json.dump(c, open(os.path.join(b, "Contents.json"), "w"), indent=2)
    print(name)

def build(root, names=()):
    for n in names:
        if n.startswith("t240_V_"): variant(root, n)
    if names and all(n.startswith("t240_V_") for n in names): return
    for n, spec in {**CATALOGUES, **CASES664}.items():
        if names and n not in names or not names and n in CASES664: continue  # the 7.INIX-664 cases only by name
        write(root, n, **spec); print(n)

if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--fixture":
        os.makedirs(sys.argv[2], exist_ok=True); import shutil; write(sys.argv[2], "tvos-valid", **CATALOGUES["valid"])
    # a DIR that starts with "-" is an option this script does not have (#511 committed a "--list" folder written that way)
    elif len(sys.argv) < 2 or sys.argv[1].startswith("-"): sys.exit(__doc__)
    else: build(sys.argv[1], sys.argv[2:])
