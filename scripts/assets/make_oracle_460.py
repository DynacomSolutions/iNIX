#!/usr/bin/env python3
"""Probe catalogues for actool's texture renditions (7.INIX-460): python3 scripts/assets/make_oracle_460.py DIR [NAME...]
Writes DIR/<name>.xcassets, each holding texture sets (Name.textureset/Name.mipmapset/<levels>.png). The workflow actool-oracle.yml (scope texture460) compiles every
catalogue with actool on the Mac for several platforms; scripts/assets/texturecar.py writes the same cars on Linux and make_evidence_460.py compares them.
Python 3.9 standard library only (the Mac runner's python3). Images are deterministic (xorshift32)."""
import json, os, struct, sys, zlib

class Rng:
    def __init__(self, seed): self.s = seed & 0xFFFFFFFF or 1
    def next(self):
        s = self.s; s ^= (s << 13) & 0xFFFFFFFF; s ^= s >> 17; s ^= (s << 5) & 0xFFFFFFFF; self.s = s; return s
    def byte(self): return self.next() >> 11 & 255

def chunk(t, d): return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))

def png(w, h, rows, ctype=6, depth=8, palette=None, extra=()):
    """rows: list of bytes, each already packed for the colour type; extra: [(chunk type, data)] placed before IDAT."""
    raw = b"".join(b"\0" + r for r in rows)
    out = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, depth, ctype, 0, 0, 0))
    for t, d in extra: out += chunk(t, d)
    if palette: out += chunk(b"PLTE", b"".join(bytes(c) for c in palette))
    return out + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b"")

def rgba_png(w, h, px, **kw): return png(w, h, [bytes(px[y * w * 4:(y + 1) * w * 4]) for y in range(h)], 6, 8, **kw)

# pixel generators: bytes of w*h*4 (R, G, B, A)
def noise(w, h, seed, alpha=None):
    r = Rng(seed); out = bytearray()
    for _ in range(w * h):
        out += bytes((r.byte(), r.byte(), r.byte())); a = r.byte()
        out.append(255 if alpha is None else (alpha if alpha >= 0 else (0 if a < 40 else 255 if a > 215 else a)))
    return bytes(out)
def checker(w, h, a=255):
    return bytes(v for y in range(h) for x in range(w) for v in ((255,) * 3 + (a,) if (x + y) & 1 else (0, 0, 0, a)))
def impulse(w, h, x0, y0, rgba=(255, 255, 255, 255), bg=(0, 0, 0, 255)):
    return bytes(v for y in range(h) for x in range(w) for v in (rgba if (x, y) == (x0, y0) else bg))
def gradient(w, h, noisy=0):
    r = Rng(460); out = bytearray()
    for y in range(h):
        for x in range(w):
            n = (r.byte() % (noisy + 1)) if noisy else 0
            out += bytes((min(255, x * 255 // max(w - 1, 1) + n), min(255, y * 255 // max(h - 1, 1) + n), (x * 5 + y * 3) & 255, 255))
    return bytes(out)
def flat(w, h, c=(200, 100, 50, 255)): return bytes(c) * (w * h)
def blocks(w, h):  # 2x2 blocks of black and white, so every 2x2 mip box holds a single colour, and one mixed row
    return bytes(v for y in range(h) for x in range(w) for v in ((255,) * 3 + (255,) if ((x >> 1) + (y >> 1)) & 1 else (0, 0, 0, 255)))
def halves(w, h, alpha_half=False):  # left half black, right half white (opaque)
    return bytes(v for y in range(h) for x in range(w) for v in ((255, 255, 255, 255) if x >= w // 2 else (0, 0, 0, 255)))
def asym(w, h):  # a red top-left corner pixel, a green bottom-right one, a blue stripe on row 1
    px = bytearray(flat(w, h, (30, 30, 30, 255)))
    def put(x, y, c): px[(y * w + x) * 4:(y * w + x) * 4 + 4] = bytes(c)
    put(0, 0, (255, 0, 0, 255)); put(w - 1, h - 1, (0, 255, 0, 255))
    for x in range(w): put(x, 1, (0, 0, 255, 255))
    return bytes(px)


def photo(w, h, alpha=False):
    """smooth, photograph-like content from integer triangle waves plus a little noise (no libm: the same bytes on every Python)"""
    r = Rng(w * 1000 + h); out = bytearray()
    tri = lambda v, p: abs(v % (2 * p) - p) * 255 // p
    for y in range(h):
        for x in range(w):
            n = r.byte() & 7
            out += bytes((min(255, tri(x * 3 + y, 97) // 2 + tri(y * 2, 61) // 3 + n), min(255, tri(x + y * 2, 83) // 2 + tri(x * 2, 53) // 4 + n), min(255, tri(x * 2 + y * 3, 131) * 3 // 4 + n),
                         (tri(x + y, 150) if alpha else 255)))
    return bytes(out)
def lut(shift):  # x -> R, G = x + 85, B = x + 170 (all 256 values per channel) against alpha = y: every (value, alpha) pair
    return bytes(v for y in range(256) for x in range(256) for v in (x, (x + 85) & 255, (x + 170) & 255, y))

def mips(w, h, px):
    """box-downscaled copies of px (floor halving, 2x2 mean of the raw bytes), only used to give explicit levels of the right size and a different content."""
    out = []
    while w > 1 or h > 1:
        nw, nh = max(w // 2, 1), max(h // 2, 1); n = bytearray()
        for y in range(nh):
            for x in range(nw):
                ps = [px[((min(y * 2 + dy, h - 1)) * w + min(x * 2 + dx, w - 1)) * 4:][:4] for dy in (0, 1) for dx in (0, 1)]
                n += bytes(sum(p[c] for p in ps) // 4 for c in range(4))
        out.append((nw, nh, bytes(n))); w, h, px = nw, nh, bytes(n)
    return out

I = {"author": "xcode", "version": 1}

class Cat:
    def __init__(self): self.files = {}  # relative path -> bytes
    def add(self, path, data): self.files[path] = data if isinstance(data, bytes) else json.dumps(data, indent=2).encode() + b"\n"
    def tex(self, name, levels, props=None, folder="", textures=None, ms=None):
        """levels: [(file name, png bytes, level label)]; props: texture set properties; textures: explicit entry list (default one universal entry for the mipmap set)."""
        ms = ms or name + ".mipmapset"; d = f"{folder}{name}.textureset/"
        self.add(d + "Contents.json", {"info": I, **({"properties": props} if props else {}), "textures": textures or [{"idiom": "universal", "filename": ms}]})
        self.add(d + ms + "/Contents.json", {"info": I, "levels": [{"filename": f, "mipmap-level": l} for f, _, l in levels]})
        for f, data, _ in levels: self.add(d + ms + "/" + f, data)
    def base(self, name, w, h, px, props=None, **kw): self.tex(name, [("base.png", rgba_png(w, h, px), "base")], props, **kw)

def catalogues():
    C = {}
    def cat(n): C[n] = Cat(); return C[n]
    # 1. noise: opaque and translucent, even and odd sizes, colour and data
    c = cat("noise")
    c.base("N64o", 64, 64, noise(64, 64, 1)); c.base("N64a", 64, 64, noise(64, 64, 2, -1)); c.base("N100o", 100, 75, noise(100, 75, 3)); c.base("N100a", 100, 75, noise(100, 75, 4, -1))
    c = cat("noisedata")
    c.base("D64o", 64, 64, noise(64, 64, 1), {"interpretation": "data"}); c.base("D64a", 64, 64, noise(64, 64, 2, -1), {"interpretation": "data"}); c.base("D100a", 100, 75, noise(100, 75, 4, -1), {"interpretation": "data"})
    # 2. filter probes
    c = cat("probe")
    c.base("Checker", 16, 16, checker(16, 16)); c.base("Blocks", 16, 16, blocks(16, 16)); c.base("Halves", 16, 16, halves(16, 16)); c.base("Impulse", 16, 16, impulse(16, 16, 5, 6))
    c.base("ImpulseB", 17, 13, impulse(17, 13, 8, 6)); c.base("ImpulseA", 16, 16, impulse(16, 16, 5, 6, (255, 255, 255, 255), (0, 0, 0, 0))); c.base("ImpulseH", 16, 16, impulse(16, 16, 5, 6, (200, 100, 50, 128), (0, 0, 0, 0)))
    c.base("Grad", 32, 32, gradient(32, 32)); c.base("CheckerA", 16, 16, checker(16, 16, 128)); c.base("Flat", 16, 16, flat(16, 16)); c.base("FlatA", 16, 16, flat(16, 16, (200, 100, 50, 77)))
    c = cat("probedata")
    for n, g in (("Checker", checker(16, 16)), ("Blocks", blocks(16, 16)), ("Impulse", impulse(16, 16, 5, 6)), ("ImpulseH", impulse(16, 16, 5, 6, (200, 100, 50, 128), (0, 0, 0, 0))), ("FlatA", flat(16, 16, (200, 100, 50, 77)))):
        c.base("D" + n, 16, 16, g, {"interpretation": "data"})
    # 3. sizes
    c = cat("sizes")
    for w, h in ((1, 1), (8, 1), (1, 8), (3, 5), (5, 3), (7, 7), (33, 17), (64, 16), (2, 2), (4, 4), (9, 9)): c.base(f"S{w}x{h}", w, h, noise(w, h, w * 100 + h))
    # 4. big images: compression of the large levels, chunking
    c = cat("big")
    c.base("G128", 128, 128, gradient(128, 128, 8)); c.base("Flat256", 256, 256, flat(256, 256)); c.base("N128", 128, 128, noise(128, 128, 9))
    # 5. explicit levels
    c = cat("explicit")
    n1 = noise(100, 75, 5); m = mips(100, 75, n1)
    c.tex("E1", [("base.png", rgba_png(100, 75, n1), "base"), ("l1.png", rgba_png(50, 37, noise(50, 37, 6)), "mipmap-level-1")])
    n3 = noise(32, 32, 7); m3 = mips(32, 32, n3)
    c.tex("E3", [("base.png", rgba_png(32, 32, n3), "base")] + [(f"l{i + 1}.png", rgba_png(w, h, noise(w, h, 70 + i)), f"mipmap-level-{i + 1}") for i, (w, h, _) in enumerate(m3[:3])])
    c.tex("EAll", [("base.png", rgba_png(16, 16, noise(16, 16, 8)), "base")] + [(f"l{i + 1}.png", rgba_png(w, h, noise(w, h, 80 + i)), f"mipmap-level-{i + 1}") for i, (w, h, _) in enumerate(mips(16, 16, noise(16, 16, 8)))])
    c.tex("EBox", [("base.png", rgba_png(16, 16, noise(16, 16, 8)), "base")] + [(f"l{i + 1}.png", rgba_png(w, h, p), f"mipmap-level-{i + 1}") for i, (w, h, p) in enumerate(mips(16, 16, noise(16, 16, 8))[:2])])
    c = cat("explicit-bad")  # level sizes that do not follow the chain, and a level 2 without level 1
    c.tex("EWrong", [("base.png", rgba_png(32, 32, noise(32, 32, 1)), "base"), ("l1.png", rgba_png(20, 20, noise(20, 20, 2)), "mipmap-level-1")])
    c = cat("explicit-skip")
    c.tex("ESkip", [("base.png", rgba_png(32, 32, noise(32, 32, 1)), "base"), ("l2.png", rgba_png(8, 8, noise(8, 8, 2)), "mipmap-level-2")])
    # 6. properties
    c = cat("origin")
    c.base("OTop", 8, 6, asym(8, 6), {"origin": "top-left"}); c.base("OBottom", 8, 6, asym(8, 6), {"origin": "bottom-left"}); c.base("ONone", 8, 6, asym(8, 6))
    c = cat("pixfmt")
    c.tex("PF", [("base.png", rgba_png(16, 16, noise(16, 16, 1)), "base")], textures=[{"idiom": "universal", "filename": "PF.mipmapset", "pixel-format": "rgba8Unorm"}])
    c = cat("pixfmt-props")
    c.base("PFP", 16, 16, noise(16, 16, 1), {"interpretation": "color", "origin": "top-left", "pixel-format": "rgba8Unorm_srgb"})
    # 7. PNG variants of the same picture
    c = cat("pngs")
    w = h = 16; r = Rng(11); g = [r.byte() for _ in range(w * h)]; ga = [(r.byte(), r.byte()) for _ in range(w * h)]
    c.tex("Pgray", [("base.png", png(w, h, [bytes(g[y * w:(y + 1) * w]) for y in range(h)], 0), "base")])
    c.tex("Pgraya", [("base.png", png(w, h, [bytes(v for p in ga[y * w:(y + 1) * w] for v in p) for y in range(h)], 4), "base")])
    c.tex("Prgb", [("base.png", png(w, h, [bytes(v for x in range(w) for v in noise(w, h, 12)[(y * w + x) * 4:][:3]) for y in range(h)], 2), "base")])
    pal = [(r.byte(), r.byte(), r.byte()) for _ in range(16)]
    c.tex("Ppal", [("base.png", png(w, h, [bytes((r.byte() & 15) for _ in range(w)) for y in range(h)], 3, 8, palette=pal), "base")])
    n16 = Rng(13); rows16 = [b"".join(struct.pack(">HHHH", *(n16.next() >> 8 & 0xFFFF for _ in range(4))) for x in range(w)) for y in range(h)]
    c.tex("Prgba16", [("base.png", png(w, h, rows16, 6, 16), "base")])
    c.tex("Pgama", [("base.png", rgba_png(w, h, noise(w, h, 14), extra=[(b"gAMA", struct.pack(">I", 100000))]), "base")])
    c.tex("Psrgb", [("base.png", rgba_png(w, h, noise(w, h, 14), extra=[(b"sRGB", b"\0")]), "base")])
    # 8. several sets, namespaces, entries per idiom, mixed with an image set
    c = cat("multi")
    c.base("Wall", 32, 32, noise(32, 32, 20)); c.base("Floor", 16, 16, noise(16, 16, 21)); c.base("Roof", 8, 8, noise(8, 8, 22), folder="Group/")
    c.add("Group/Contents.json", {"info": I, "properties": {"provides-namespace": True}})
    c = cat("idioms")
    c.tex("Wall", [("base.png", rgba_png(16, 16, noise(16, 16, 30)), "base")], textures=[{"idiom": "universal", "filename": "Wall.mipmapset"}, {"idiom": "ipad", "filename": "WallPad.mipmapset"}])
    c.add("Wall.textureset/WallPad.mipmapset/Contents.json", {"info": I, "levels": [{"filename": "base.png", "mipmap-level": "base"}]}); c.add("Wall.textureset/WallPad.mipmapset/base.png", rgba_png(32, 32, noise(32, 32, 31)))
    c = cat("mixed")
    c.base("Wall", 16, 16, noise(16, 16, 40))
    c.add("Pic.imageset/Contents.json", {"info": I, "images": [{"idiom": "universal", "filename": "pic.png", "scale": "1x"}]}); c.add("Pic.imageset/pic.png", rgba_png(8, 8, noise(8, 8, 41)))
    c.add("Tint.colorset/Contents.json", {"info": I, "colors": [{"idiom": "universal", "color": {"color-space": "srgb", "components": {"red": "0.5", "green": "0.25", "blue": "0.75", "alpha": "1.0"}}}]})

    # 9. second run: premultiplication table, chunking, realistic content, entry keys
    c = cat("lut")
    c.base("LutC", 256, 256, lut(0)); c.base("LutL", 256, 256, lut(0), None, textures=[{"idiom": "universal", "filename": "LutL.mipmapset", "pixel-format": "rgba8Unorm"}])
    c = cat("chunks")
    for w, h in ((64, 48), (64, 32), (128, 64), (96, 64), (80, 80), (90, 90), (128, 32), (72, 72), (99, 67), (33, 400), (1, 300), (300, 1), (200, 300), (512, 16), (31, 33), (1024, 1), (41, 25), (200, 150)):
        c.base(f"C{w}x{h}", w, h, noise(w, h, w * 7 + h))
    c = cat("photo")
    c.base("P200", 200, 150, photo(200, 150)); c.base("P200a", 200, 150, photo(200, 150, True)); c.base("P256", 256, 256, photo(256, 256)); c.base("P64", 64, 64, photo(64, 64), {"interpretation": "data"})
    c.base("P300", 300, 200, photo(300, 200)); c.base("N300", 300, 200, noise(300, 200, 77))
    c = cat("appear")
    c.tex("Dark", [("base.png", rgba_png(16, 16, noise(16, 16, 50)), "base")], textures=[{"idiom": "universal", "filename": "Dark.mipmapset", "appearances": [{"appearance": "luminosity", "value": "dark"}]}])
    c = cat("idiommac")
    c.tex("Mac", [("base.png", rgba_png(16, 16, noise(16, 16, 51)), "base")], textures=[{"idiom": "mac", "filename": "Mac.mipmapset"}])
    c = cat("idiomtv")
    c.tex("Tv", [("base.png", rgba_png(16, 16, noise(16, 16, 52)), "base")], textures=[{"idiom": "tv", "filename": "Tv.mipmapset"}])
    c = cat("idiomphone")
    c.tex("Ph", [("base.png", rgba_png(16, 16, noise(16, 16, 53)), "base")], textures=[{"idiom": "iphone", "filename": "Ph.mipmapset"}])
    # 10. 7.INIX-471 probes (the filter along one axis at a time)
    def solid(w, h, a=255): return flat(w, h, (200, 100, 50, a))
    c = cat("opx"); d = cat("opy")  # opaque 1-pixel-high and 1-pixel-wide images: the alpha of the generated levels shows the float sum of the weights
    for n in (4, 5, 8, 16, 17, 27, 32, 33, 37, 64, 75, 100, 128, 256):
        c.base(f"X{n}", n, 1, solid(n, 1)); d.base(f"Y{n}", 1, n, solid(1, n))
    c = cat("alx"); d = cat("aly")  # a single opaque white pixel on transparent black: the filtered alpha row is the weight row
    for n, ks in ((32, (0, 1, 5, 16, 31)), (33, (0, 16, 32)), (64, (0, 3, 40, 63))):
        for k in ks:
            c.base(f"A{n}k{k}", n, 1, impulse(n, 1, k, 0, (255, 255, 255, 255), (0, 0, 0, 0))); d.base(f"B{n}k{k}", 1, n, impulse(1, n, 0, k, (255, 255, 255, 255), (0, 0, 0, 0)))
    c = cat("phx"); d = cat("phy")  # noise rows and columns of every size 3 to 80: the sample phase (ties) per output pixel along one axis
    for n in range(3, 81):
        c.base(f"H{n}", n, 1, noise(n, 1, n * 3 + 1)); d.base(f"V{n}", 1, n, noise(1, n, n * 3 + 2))
    c = cat("lutdata")
    c.base("LutD", 256, 256, lut(0), {"interpretation": "data"})
    return C

# catalogue -> platforms beyond iphoneos and macosx
EXTRA = {"noise": ("watchos", "appletvos", "xros", "iphonesimulator"), "explicit": ("watchos", "appletvos", "xros"), "multi": ("watchos", "appletvos", "xros"), "sizes": ("appletvos", "xros")}

def write(root, only=()):
    written = []
    for name, c in catalogues().items():
        if only and name not in only: continue
        d = os.path.join(root, name + ".xcassets")
        c.add("Contents.json", {"info": I})
        for rel, data in c.files.items():
            p = os.path.join(d, rel); os.makedirs(os.path.dirname(p), exist_ok=True); open(p, "wb").write(data)
        written.append(name)
    return written

if __name__ == "__main__":
    # a DIR that starts with "-" is an option this script does not have (#511 committed a "--list" folder written that way)
    if len(sys.argv) < 2 or sys.argv[1].startswith("-"): sys.exit(__doc__)
    print("\n".join(write(sys.argv[1], sys.argv[2:])))
