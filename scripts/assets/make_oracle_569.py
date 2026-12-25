#!/usr/bin/env python3
"""4.INIX-569: probe catalogues for the actool forms that carry images, and the command lines to run them (actool-oracle.yml scope `actool569`).

make_oracle_569.py WORK [GROUP...] writes WORK/CASE/in/*.xcassets and WORK/run.sh. Groups (all when none are named):
  launch   iOS launch images: every slot of Xcode's launch image set (iOS 7, 8, 11, 12 and 6.1-and-earlier forms), thinned for iPhone, iPad or both,
           a set with another name, a wrong-size image and a launch image next to an image set. Runs S and C as Swift Build does (make_oracle_552.py).
  macicon  macOS app icons (AppIcon.icns next to Assets.car): noise images with partial alpha, RGB, grey, palette and 16-bit PNGs, PNGs with colour chunks,
           missing slots and a wrong-size image. Runs C only.
  nuke     NukeDemo's catalogue shape (3.INIX-537 corpus): a single-size 1024 iOS app icon (RGB PNG) and an image set with one unscaled palette PNG, run S and C
           as Swift Build does for an iOS 17.0 app; variants with RGBA images, an image set with scales, iOS 16.0 and the device platform.
  symyes   `--generate-swift-asset-symbol-extensions YES` with colour and image sets: every candidate member name of NSColor, UIColor, Color, ShapeStyle, NSImage
           and UIImage (scripts/assets/symbol_candidates_569.txt, from the Xcode 27 SDK headers and Swift interfaces) as a colour set and as an image set, at the
           modern and the backwards deployment form; image and colour sets with idioms that thinning can drop. Runs S only.
Each run writes into WORK/out/CASE/<run>/ (exit.txt, stdout.txt and every file actool wrote). Nothing is read from the corpus checkouts.
"""
import json, os, random, struct, sys, zlib

HERE = os.path.dirname(os.path.abspath(__file__))
INFO = {"info": {"version": 1, "author": "xcode"}}


def chunk(t, d): return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)


def png(w, h, pix, ctype=6, depth=8, extra=(), palette=None, trns=None):
    """pix(x, y) -> tuple of samples for the colour type (palette: index). Rows are written unfiltered."""
    bps = depth // 8
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        for x in range(w):
            for s in pix(x, y): raw += s.to_bytes(bps, "big")
    out = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, depth, ctype, 0, 0, 0))
    for t, d in extra: out += chunk(t, d)
    if palette: out += chunk(b"PLTE", b"".join(bytes(c) for c in palette))
    if trns: out += chunk(b"tRNS", bytes(trns))
    return out + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b"")


def flat(w, h, rgba): return png(w, h, lambda x, y: rgba)


def put(path, obj):
    os.makedirs(path, exist_ok=True)
    json.dump(dict(obj, **INFO), open(os.path.join(path, "Contents.json"), "w"), indent=2)


def catalogue(work, case, name="Assets.xcassets"):
    c = os.path.join(work, case, "in", name); os.makedirs(c, exist_ok=True)
    json.dump(INFO, open(os.path.join(c, "Contents.json"), "w"), indent=2)
    return c


# ---- launch images
IOS7 = [  # (orientation, idiom, subtype, minimum-system-version, scale, extent, w, h)
    ("portrait", "iphone", None, "7.0", "2x", "full-screen", 640, 960), ("portrait", "iphone", "retina4", "7.0", "2x", "full-screen", 640, 1136),
    ("portrait", "ipad", None, "7.0", "1x", "full-screen", 768, 1024), ("landscape", "ipad", None, "7.0", "1x", "full-screen", 1024, 768),
    ("portrait", "ipad", None, "7.0", "2x", "full-screen", 1536, 2048), ("landscape", "ipad", None, "7.0", "2x", "full-screen", 2048, 1536),
    ("portrait", "iphone", "736h", "8.0", "3x", "full-screen", 1242, 2208), ("landscape", "iphone", "736h", "8.0", "3x", "full-screen", 2208, 1242),
    ("portrait", "iphone", "667h", "8.0", "2x", "full-screen", 750, 1334),
    ("portrait", "iphone", "2436h", "11.0", "3x", "full-screen", 1125, 2436), ("landscape", "iphone", "2436h", "11.0", "3x", "full-screen", 2436, 1125),
    ("portrait", "iphone", "2688h", "12.0", "3x", "full-screen", 1242, 2688), ("landscape", "iphone", "2688h", "12.0", "3x", "full-screen", 2688, 1242),
    ("portrait", "iphone", "1792h", "12.0", "2x", "full-screen", 828, 1792), ("landscape", "iphone", "1792h", "12.0", "2x", "full-screen", 1792, 828)]
IOS6 = [
    ("portrait", "iphone", None, None, "1x", "full-screen", 320, 480), ("portrait", "iphone", None, None, "2x", "full-screen", 640, 960),
    ("portrait", "iphone", "retina4", None, "2x", "full-screen", 640, 1136),
    ("portrait", "ipad", None, None, "1x", "to-status-bar", 768, 1004), ("portrait", "ipad", None, None, "1x", "full-screen", 768, 1024),
    ("landscape", "ipad", None, None, "1x", "to-status-bar", 1024, 748), ("landscape", "ipad", None, None, "1x", "full-screen", 1024, 768),
    ("portrait", "ipad", None, None, "2x", "to-status-bar", 1536, 2008), ("portrait", "ipad", None, None, "2x", "full-screen", 1536, 2048),
    ("landscape", "ipad", None, None, "2x", "to-status-bar", 2048, 1496), ("landscape", "ipad", None, None, "2x", "full-screen", 2048, 1536)]


def launch_set(cat, slots, name="LaunchImage", bad=None):
    p = os.path.join(cat, name + ".launchimage"); os.makedirs(p, exist_ok=True); imgs = []
    for i, (o, idiom, sub, msv, sc, ext, w, h) in enumerate(slots):
        e = {"orientation": o, "idiom": idiom, "extent": ext, "scale": sc}
        if sub: e["subtype"] = sub
        if msv: e["minimum-system-version"] = msv
        fn = f"l{i:02d}.png"
        if bad == i: w, h = w // 2, h // 2
        open(os.path.join(p, fn), "wb").write(flat(w, h, (i * 13 % 256, 80, 200 - i * 7, 255))); e["filename"] = fn
        imgs.append(e)
    put(p, {"images": imgs})


def logo(cat):
    p = os.path.join(cat, "Logo.imageset"); os.makedirs(p, exist_ok=True)
    open(os.path.join(p, "logo.png"), "wb").write(flat(10, 10, (10, 120, 220, 255)))
    put(p, {"images": [{"idiom": "universal", "scale": "1x", "filename": "logo.png"}]})


# ---- macOS icons
MAC_SLOTS = [(16, 1), (16, 2), (32, 1), (32, 2), (128, 1), (128, 2), (256, 1), (256, 2), (512, 1), (512, 2)]


def noise(seed, alpha=True):
    r = random.Random(seed)
    def f(x, y):
        a = r.choice((0, 1, 2, 127, 128, 200, 254, 255, 255, 255)) if alpha else 255
        return (r.randrange(256), r.randrange(256), r.randrange(256), a)
    return f


def mac_icon(cat, make, slots=MAC_SLOTS, name="AppIcon", big=None):
    """make(i, px) writes the PNG of slot i; slots above 256 px take big (a flat colour by default: the icns holds 16, 32, 128 and 256 px entries only)."""
    p = os.path.join(cat, name + ".appiconset"); os.makedirs(p, exist_ok=True); imgs = []
    for i, (pt, sc) in enumerate(MAC_SLOTS):
        e = {"idiom": "mac", "size": f"{pt}x{pt}", "scale": f"{sc}x"}
        if (pt, sc) in slots:
            fn = f"icon_{pt}x{pt}{'@2x' if sc == 2 else ''}.png"; open(os.path.join(p, fn), "wb").write((make if pt * sc <= 256 else big or BLUE)(i, pt * sc)); e["filename"] = fn
        imgs.append(e)
    put(p, {"images": imgs})


GREY = lambda i, px: png(px, px, lambda x, y: ((x * 7 + y * 3 + i) % 256,), ctype=0)
GREYA = lambda i, px: png(px, px, lambda x, y: ((x * 5 + i) % 256, (y * 9) % 256), ctype=4)
RGB = lambda i, px: png(px, px, lambda x, y: ((x * 3 + i) % 256, (y * 5) % 256, (x ^ y) % 256), ctype=2)
PAL = lambda i, px: png(px, px, lambda x, y: ((x + y + i) % 4,), ctype=3, palette=[(255, 0, 0), (0, 255, 0), (0, 0, 255), (250, 250, 20)], trns=[255, 128, 0])
DEEP = lambda i, px: png(px, px, lambda x, y: ((x * 997 + i) % 65536, (y * 613) % 65536, 40000, 65535 if (x + y) % 3 else 30000), depth=16)
NOISE = lambda i, px: png(px, px, noise(1000 + i))
OPAQUE = lambda i, px: png(px, px, noise(2000 + i, alpha=False))
SRGB = lambda i, px: png(px, px, noise(3000 + i), extra=[(b"sRGB", b"\x00")])
GAMA = lambda i, px: png(px, px, noise(4000 + i), extra=[(b"gAMA", struct.pack(">I", 100000))])
BLUE = lambda i, px: flat(px, px, (40, 90, 200, 255))

# 4.INIX-668: 16-bit probe icons. pix maps a slot to f(x, y) -> 16-bit RGBA; the other slots are BLUE.
Q668_K = [round(257 * (j + 1) / 25) for j in range(24)]


def q668(cat, pix, name="AppIcon"):
    p = os.path.join(cat, name + ".appiconset"); os.makedirs(p, exist_ok=True); imgs = []
    for i, (pt, sc) in enumerate(MAC_SLOTS):
        fn = f"icon_{pt}x{pt}{'@2x' if sc == 2 else ''}.png"; f = pix.get((pt, sc))
        open(os.path.join(p, fn), "wb").write(png(pt * sc, pt * sc, f, depth=16) if f else BLUE(i, pt * sc))
        imgs.append({"idiom": "mac", "size": f"{pt}x{pt}", "scale": f"{sc}x", "filename": fn})
    put(p, {"images": imgs})


def q668_noise(seed, alpha=True):
    r = random.Random(seed)
    def f(x, y):
        a = r.choice((0, 1, 128, 257, 30000, 32768, 65280, 65534, 65535, 65535, 65535, r.randrange(65536))) if alpha else 65535
        return (r.randrange(65536), r.randrange(65536), r.randrange(65536), a)
    return f


Q668_BSLOTS = [(128, 2), (256, 1), (256, 2), (512, 1)]
_Q668 = []


def q668_bisect(j, slot):
    """Test t of the pixel splits its interval [lo, hi] of q668_r2.bin (T: the pixel rounds up when v % 257 >= T) into equal parts: v = 257 * base + k_t."""
    if not _Q668:
        b = zlib.decompress(open(os.path.join(HERE, "q668_r2.bin"), "rb").read()); n = len(b) // 4
        a = struct.unpack(f"<{2 * n}H", b); _Q668.extend((a[:n], a[n:]))
    lo, hi = _Q668; px = slot[0] * slot[1]
    def f(x, y):
        i = y * 512 + x; slots = [s for s in Q668_BSLOTS if s[0] * s[1] > max(x, y)]; m = 4 * 3 * len(slots); n = hi[i] - lo[i] + 1; out = []
        for ch, base in enumerate((40, 130, 220)):
            t = j * 3 * len(slots) + slots.index(slot) * 3 + ch
            out.append(257 * base + min(256, lo[i] + (t + 1) * n // (m + 1)))
        return tuple(out) + (65535,)
    return f


# ---- symbol extension probes
def cands():
    return open(os.path.join(HERE, "symbol_candidates_569.txt")).read().split()


def tinypng(): return flat(2, 2, (200, 30, 30, 255))


def imageset(cat, name, entries=(("universal", "1x"),)):
    p = os.path.join(cat, name + ".imageset"); os.makedirs(p, exist_ok=True); imgs = []
    for i, (idiom, sc) in enumerate(entries):
        fn = f"p{i}.png"; open(os.path.join(p, fn), "wb").write(tinypng()); imgs.append({"idiom": idiom, "scale": sc, "filename": fn})
    put(p, {"images": imgs})


def colorset(cat, name, idioms=("universal",)):
    put(os.path.join(cat, name + ".colorset"), {"colors": [{"idiom": i, "color": {"color-space": "srgb", "components": {"red": "0.2", "green": "0.4", "blue": "0.8", "alpha": "1.0"}}} for i in idioms]})


def thin(cat, marketing=True):
    imageset(cat, "UniversalPic")
    imageset(cat, "PadPic", (("ipad", "1x"), ("ipad", "2x")))
    imageset(cat, "PhonePic", (("iphone", "2x"), ("iphone", "3x")))
    imageset(cat, "MacPic", (("mac", "1x"), ("mac", "2x")))
    imageset(cat, "TvPic", (("tv", "1x"),))
    imageset(cat, "WatchPic", (("watch", "2x"),))
    imageset(cat, "VisionPic", (("vision", "2x"),))
    imageset(cat, "MixedPic", (("universal", "1x"), ("ipad", "2x")))
    if marketing: imageset(cat, "MarketingPic", (("ios-marketing", "1x"),))
    colorset(cat, "UniversalTone"); colorset(cat, "PadTone", ("ipad",)); colorset(cat, "MacTone", ("mac",)); colorset(cat, "PhoneTone", ("iphone",))
    colorset(cat, "MixedTone", ("universal", "ipad")); colorset(cat, "TvTone", ("tv",))


IOS_C = ["--enable-on-demand-resources", "NO", "--development-region", "en", "--minimum-deployment-target", "15.0", "--platform", "iphonesimulator"]
MAC_C = ["--app-icon", "AppIcon", "--enable-on-demand-resources", "NO", "--development-region", "en", "--target-device", "mac", "--minimum-deployment-target", "12.0", "--platform", "macosx"]
PHONE, PAD = ["--target-device", "iphone"], ["--target-device", "ipad"]


def cases():
    """name -> (group, builder(cat), catalogue name, [(run, kind S|C|Y, options)])"""
    c = {}
    L = lambda o: [("S", "S", o), ("C", "C", o)]
    c["l_all7"] = ("launch", lambda d: launch_set(d, IOS7), "Images.xcassets", L(["--launch-image", "LaunchImage"] + PHONE + PAD + IOS_C))
    c["l_all7_phone"] = ("launch", lambda d: launch_set(d, IOS7), "Images.xcassets", [("C", "C", ["--launch-image", "LaunchImage"] + PHONE + IOS_C)])
    c["l_all7_pad"] = ("launch", lambda d: launch_set(d, IOS7), "Images.xcassets", [("C", "C", ["--launch-image", "LaunchImage"] + PAD + IOS_C)])
    c["l_all7_dev"] = ("launch", lambda d: launch_set(d, IOS7), "Images.xcassets", [("C", "C", ["--launch-image", "LaunchImage"] + PHONE + PAD + IOS_C[:-1] + ["iphoneos"])])
    c["l_ios6"] = ("launch", lambda d: launch_set(d, IOS6), "Images.xcassets", L(["--launch-image", "LaunchImage"] + PHONE + PAD + IOS_C))
    c["l_name"] = ("launch", lambda d: launch_set(d, IOS7[:3], "Splash Screen"), "Images.xcassets", [("C", "C", ["--launch-image", "Splash Screen"] + PHONE + PAD + IOS_C)])
    c["l_wrong"] = ("launch", lambda d: launch_set(d, IOS7[:3], bad=1), "Images.xcassets", [("C", "C", ["--launch-image", "LaunchImage"] + PHONE + PAD + IOS_C)])
    c["l_unused"] = ("launch", lambda d: launch_set(d, IOS7[:3]), "Images.xcassets", [("C", "C", PHONE + PAD + IOS_C)])
    c["l_logo"] = ("launch", lambda d: (launch_set(d, IOS7[:3]), logo(d)), "Images.xcassets", L(["--launch-image", "LaunchImage"] + PHONE + PAD + IOS_C))
    # 11.INIX-569 (second pass): the variants of the forms above that actool warns about or treats otherwise
    LI = ["--launch-image", "LaunchImage"]
    c["l_wrong_pad"] = ("launch", lambda d: launch_set(d, IOS7[:3], bad=2), "Images.xcassets", [("C", "C", LI + PHONE + PAD + IOS_C)])
    c["l_wrong_two"] = ("launch", lambda d: (launch_set(d, IOS7[:3], bad=0), launch_set(d, IOS7[:3], "Other", bad=2)), "Images.xcassets", [("C", "C", LI + PHONE + PAD + IOS_C)])
    c["l_no4"] = ("launch", lambda d: launch_set(d, [IOS7[0], IOS7[2]]), "Images.xcassets", [("C", "C", LI + PHONE + PAD + IOS_C)])
    c["l_no4_pad"] = ("launch", lambda d: launch_set(d, [IOS7[0], IOS7[2]]), "Images.xcassets", [("C", "C", LI + PAD + IOS_C)])
    c["l_no4_phone"] = ("launch", lambda d: launch_set(d, [IOS7[0], IOS7[2]]), "Images.xcassets", [("C", "C", LI + PHONE + IOS_C)])
    c["l_ios6_phone"] = ("launch", lambda d: launch_set(d, IOS6), "Images.xcassets", [("C", "C", LI + PHONE + IOS_C)])
    c["l_ios6_pad"] = ("launch", lambda d: launch_set(d, IOS6), "Images.xcassets", [("C", "C", LI + PAD + IOS_C)])
    c["l_ios6_part"] = ("launch", lambda d: launch_set(d, [IOS6[1], IOS6[3], IOS6[6]]), "Images.xcassets", [("C", "C", LI + PHONE + PAD + IOS_C)])
    c["l_mix"] = ("launch", lambda d: launch_set(d, IOS6 + IOS7[:3]), "Images.xcassets", [("C", "C", LI + PHONE + PAD + IOS_C)])
    c["l_mix_all"] = ("launch", lambda d: launch_set(d, IOS6 + IOS7), "Images.xcassets", [("C", "C", LI + PHONE + PAD + IOS_C)])
    for t in ("12.0", "11.0", "8.0"):
        c["l_mdt" + t[:-2]] = ("launch", lambda d: launch_set(d, IOS7), "Images.xcassets", [("C", "C", LI + PHONE + PAD + [a if a != "15.0" else t for a in IOS_C])])
    c["l_ios6_mdt12"] = ("launch", lambda d: launch_set(d, IOS6), "Images.xcassets", [("C", "C", LI + PHONE + PAD + [a if a != "15.0" else "12.0" for a in IOS_C])])
    c["l_logo_phone"] = ("launch", lambda d: (launch_set(d, IOS7[:3]), logo(d)), "Images.xcassets", [("C", "C", LI + PHONE + IOS_C)])
    c["l_logo_ios6"] = ("launch", lambda d: (launch_set(d, IOS6), logo(d)), "Images.xcassets", [("C", "C", LI + PHONE + PAD + IOS_C)])
    for k, f in (("noise", NOISE), ("opaque", OPAQUE), ("rgb", RGB), ("grey", GREY), ("greya", GREYA), ("pal", PAL), ("deep", DEEP), ("srgb", SRGB), ("gama", GAMA)):
        c["m_" + k] = ("macicon", lambda d, f=f: mac_icon(d, f), "Assets.xcassets", [("C", "C", MAC_C)])
    for k, f in (("noise", NOISE), ("grey", GREY), ("greya", GREYA), ("deep", DEEP), ("gama", GAMA), ("srgb", SRGB), ("pal", PAL)):  # 11.INIX-569: the same at 14.0
        c["m_" + k + "14"] = ("macicon", lambda d, f=f: mac_icon(d, f), "Assets.xcassets", [("C", "C", [a if a != "12.0" else "14.0" for a in MAC_C])])
    # 4.INIX-668: probes of actool's 16-bit to 8-bit reduction (m_q668_*, group dither668; not in the default groups). Every slot image is opaque unless named.
    #   c0..c7  the 1024 px slot at R, G, B = 257 * 100 + K[3c + ch] for all pixels (other slots flat 8-bit): 24 thresholds per position
    #   ramp    every slot but 1024 px 16-bit: R = 257 * 100 + (37x + 101y) % 257, G = 257 * ((x + 3y) % 255) + 60, B = 257 * ((5x + y) % 255) + 200
    #   rand    slots up to 256 px: random 16-bit RGBA (alpha from a short list and random), rando the same opaque
    for j in range(8):
        c[f"m_q668_c{j}"] = ("dither668", lambda d, j=j: q668(d, {(512, 2): lambda x, y, j=j: tuple(25700 + Q668_K[3 * j + ch] for ch in range(3)) + (65535,)}), "Assets.xcassets", [("C", "C", MAC_C)])
    ramp = lambda x, y: (25700 + (37 * x + 101 * y) % 257, 257 * ((x + 3 * y) % 255) + 60, 257 * ((5 * x + y) % 255) + 200, 65535)
    c["m_q668_ramp"] = ("dither668", lambda d: q668(d, {s: ramp for s in MAC_SLOTS if s != (512, 2)}), "Assets.xcassets", [("C", "C", MAC_C)])
    c["m_q668_rand"] = ("dither668", lambda d: q668(d, {s: q668_noise(5000 + i) for i, s in enumerate(MAC_SLOTS) if s[0] * s[1] <= 256}), "Assets.xcassets", [("C", "C", MAC_C)])
    c["m_q668_rando"] = ("dither668", lambda d: q668(d, {s: q668_noise(6000 + i, False) for i, s in enumerate(MAC_SLOTS) if s[0] * s[1] <= 256}), "Assets.xcassets", [("C", "C", MAC_C)])
    # round 2: per-pixel bisection of the threshold intervals in q668_r2.bin (m_q668_b0..b3; slots 128@2x, 256, 256@2x and 512 px, bases 40, 130, 220)
    for j in range(4):
        c[f"m_q668_b{j}"] = ("dither668", lambda d, j=j: q668(d, {s: q668_bisect(j, s) for s in Q668_BSLOTS}), "Assets.xcassets", [("C", "C", MAC_C)])
    c["m_q668_val"] = ("dither668", lambda d: q668(d, {s: q668_noise(7000 + i) for i, s in enumerate(MAC_SLOTS) if s[0] * s[1] <= 256}), "Assets.xcassets", [("C", "C", MAC_C)])
    c["m_only1024"] = ("macicon", lambda d: mac_icon(d, NOISE, [(512, 2)], big=RGB), "Assets.xcassets", [("C", "C", MAC_C)])
    c["m_no128"] = ("macicon", lambda d: mac_icon(d, NOISE, [s for s in MAC_SLOTS if s[0] != 128]), "Assets.xcassets", [("C", "C", MAC_C)])
    c["m_no16"] = ("macicon", lambda d: mac_icon(d, NOISE, [s for s in MAC_SLOTS if s[0] != 16]), "Assets.xcassets", [("C", "C", MAC_C)])
    c["m_wrong"] = ("macicon", lambda d: mac_icon(d, lambda i, px: NOISE(i, px + 4 if i == 0 else px)), "Assets.xcassets", [("C", "C", MAC_C)])
    c["m_named"] = ("macicon", lambda d: mac_icon(d, BLUE, name="Mac Icon"), "Assets.xcassets", [("C", "C", [a if a != "AppIcon" else "Mac Icon" for a in MAC_C])])
    c["m_logo"] = ("macicon", lambda d: (mac_icon(d, BLUE), colorset(d, "BrandTint")), "Assets.xcassets", [("C", "C", MAC_C)])
    def nuke(d, icon=RGB, logo="pal", scales=False):
        p = os.path.join(d, "AppIcon.appiconset"); os.makedirs(p, exist_ok=True)
        open(os.path.join(p, "AppIcon.png"), "wb").write(png(1024, 1024, lambda x, y: ((x // 4) % 256, (y // 4) % 256, ((x + y) // 8) % 256) + (() if icon is RGB else (255,)), ctype=2 if icon is RGB else 6))
        put(p, {"images": [{"filename": "AppIcon.png", "idiom": "universal", "platform": "ios", "size": "1024x1024"}]})
        p = os.path.join(d, "NukeLogo.imageset"); os.makedirs(p, exist_ok=True)
        mk = (lambda w, h: png(w, h, lambda x, y: ((x // 7 + y // 5) % 4,), ctype=3, palette=[(255, 255, 255), (20, 20, 20), (240, 80, 40), (40, 120, 240)], trns=[0, 255, 255, 200])) if logo == "pal" \
            else (lambda w, h: png(w, h, lambda x, y: ((x * 3) % 256, (y * 5) % 256, 90, 255 if (x + y) % 5 else 128)))
        if scales:
            open(os.path.join(p, "logo.png"), "wb").write(mk(84, 51)); open(os.path.join(p, "logo@2x.png"), "wb").write(mk(168, 102))
            put(p, {"images": [{"filename": "logo.png", "idiom": "universal", "scale": "1x"}, {"filename": "logo@2x.png", "idiom": "universal", "scale": "2x"}, {"idiom": "universal", "scale": "3x"}]})
        else:
            open(os.path.join(p, "NukeLogo.png"), "wb").write(mk(840, 510)); put(p, {"images": [{"filename": "NukeLogo.png", "idiom": "universal"}]})
    NUKE = ["--app-icon", "AppIcon", "--enable-on-demand-resources", "NO", "--development-region", "en", "--target-device", "iphone", "--target-device", "ipad",
            "--minimum-deployment-target", "17.0", "--platform", "iphonesimulator"]
    c["n_nuke"] = ("nuke", nuke, "Assets.xcassets", L(NUKE))
    c["n_rgba"] = ("nuke", lambda d: nuke(d, icon=None, logo="rgba"), "Assets.xcassets", L(NUKE))
    c["n_scales"] = ("nuke", lambda d: nuke(d, scales=True), "Assets.xcassets", L(NUKE))
    c["n_ios16"] = ("nuke", nuke, "Assets.xcassets", L([a if a != "17.0" else "16.0" for a in NUKE]))
    c["n_device"] = ("nuke", nuke, "Assets.xcassets", L(NUKE[:-1] + ["iphoneos"]))
    Y = lambda plat, dev, mdt: ["--platform", plat] + sum((["--target-device", x] for x in dev.split()), []) + ["--minimum-deployment-target", mdt]
    for name, build in (("y_colours", lambda d: [colorset(d, n) for n in cands()]), ("y_images", lambda d: [imageset(d, n) for n in cands()])):
        c[name] = ("symyes", build, "Assets.xcassets", [("ios17", "Y", Y("iphoneos", "iphone ipad", "17.0")), ("ios15", "Y", Y("iphoneos", "iphone ipad", "15.0")),
                                                       ("mac14", "Y", Y("macosx", "mac", "14.0"))])
    c["y_thin"] = ("symyes", thin, "Assets.xcassets", [(r, "Y", Y(p, dv, m)) for r, p, dv, m in (
        ("ios15", "iphoneos", "iphone ipad", "15.0"), ("ios15phone", "iphoneos", "iphone", "15.0"), ("ios17phone", "iphoneos", "iphone", "17.0"),
        ("ios17", "iphoneos", "iphone ipad", "17.0"), ("mac12", "macosx", "mac", "12.0"), ("mac14", "macosx", "mac", "14.0"), ("tv15", "appletvos", "tv", "15.0"))])
    # 4.INIX-618: the same thinnable sets with --generate-swift-asset-symbol-extensions NO (y_no_*), with and without the ios-marketing set, and colours or images alone
    NO_RUNS = [(r, "N", Y(p, dv, m)) for r, p, dv, m in (
        ("ios15", "iphoneos", "iphone ipad", "15.0"), ("ios15phone", "iphoneos", "iphone", "15.0"), ("ios17phone", "iphoneos", "iphone", "17.0"), ("ios17", "iphoneos", "iphone ipad", "17.0"),
        ("mac12", "macosx", "mac", "12.0"), ("mac14", "macosx", "mac", "14.0"), ("tv15", "appletvos", "tv", "15.0"), ("tv17", "appletvos", "tv", "17.0"), ("watch9", "watchos", "watch", "9.0"), ("watch10", "watchos", "watch", "10.0"))]
    c["y_no_thin"] = ("symyes", thin, "Assets.xcassets", NO_RUNS)
    c["y_no_nomkt"] = ("symyes", lambda d: thin(d, False), "Assets.xcassets", NO_RUNS)
    c["y_no_tones"] = ("symyes", lambda d: (colorset(d, "UniversalTone"), colorset(d, "PadTone", ("ipad",)), colorset(d, "PhoneTone", ("iphone",)), colorset(d, "MacTone", ("mac",))), "Assets.xcassets", NO_RUNS)
    c["y_no_pics"] = ("symyes", lambda d: (imageset(d, "UniversalPic"), imageset(d, "PadPic", (("ipad", "1x"), ("ipad", "2x"))), imageset(d, "PhonePic", (("iphone", "2x"), ("iphone", "3x"))), imageset(d, "MacPic", (("mac", "1x"), ("mac", "2x")))), "Assets.xcassets", NO_RUNS)
    c["y_c552"] = ("symyes", lambda d: (imageset(d, "Logo", (("universal", "1x"), ("universal", "2x"), ("universal", "3x"))), colorset(d, "BrandTint")), "Images.xcassets",
                   [(r, "Y", Y(p, dv, m)) for r, p, dv, m in (("ios17", "iphoneos", "iphone ipad", "17.0"), ("mac14", "macosx", "mac", "14.0"), ("mac12", "macosx", "mac", "12.0"),
                                                                ("tv15", "appletvos", "tv", "15.0"), ("watch9", "watchos", "watch", "9.0"))])
    c["y_colour_only"] = ("symyes", lambda d: colorset(d, "BrandTint"), "Assets.xcassets", [("ios15", "Y", Y("iphoneos", "iphone ipad", "15.0")), ("mac12", "Y", Y("macosx", "mac", "12.0"))])
    c["y_image_only"] = ("symyes", lambda d: imageset(d, "Logo"), "Assets.xcassets", [("ios15", "Y", Y("iphoneos", "iphone ipad", "15.0")), ("mac12", "Y", Y("macosx", "mac", "12.0"))])
    return c


def q(a): return "'" + a.replace("'", "'\\''") + "'"


def main(work, groups):
    lines = ["#!/bin/sh", "# written by scripts/assets/make_oracle_569.py", "set -u", 'W="$(cd "$(dirname "$0")" && pwd)"']
    for n, (group, build, catname, runs) in cases().items():
        if groups and group not in groups and n not in groups: continue
        build(catalogue(work, n, catname))
        cat = f'"$W/{n}/in/{catname}"'
        for run, kind, opts in runs:
            o = f'"$W/out/{n}/{run}"'
            if kind in ("Y", "N"):
                args = [cat, "--compile", f"{o}/products", "--output-format", "human-readable-text", "--notices", "--warnings", "--bundle-identifier", "dev.inix.c569"] + [q(a) for a in opts]
                args += ["--generate-swift-asset-symbols", f"{o}/GeneratedAssetSymbols.swift", "--generate-objc-asset-symbols", f"{o}/GeneratedAssetSymbols.h",
                         "--generate-asset-symbol-index", f"{o}/GeneratedAssetSymbols-Index.plist", "--generate-swift-asset-symbol-extensions", "YES" if kind == "Y" else "NO"]
            else:
                args = [cat, "--compile", f'{o}/products' if kind == "S" else f'{o}/thinned', "--output-format", "human-readable-text", "--notices", "--warnings",
                        "--export-dependency-info", f"{o}/assetcatalog_dependencies", "--output-partial-info-plist", f"{o}/assetcatalog_generated_info.plist"] + [q(a) for a in opts]
                if kind == "S":
                    args += ["--bundle-identifier", "dev.inix.c569", "--generate-swift-asset-symbols", f"{o}/GeneratedAssetSymbols.swift", "--generate-objc-asset-symbols",
                             f"{o}/GeneratedAssetSymbols.h", "--generate-asset-symbol-index", f"{o}/GeneratedAssetSymbols-Index.plist"]
            lines += [f'mkdir -p {o}/products {o}/thinned', f'rc=0; xcrun actool {" ".join(args)} > {o}/stdout.txt 2>&1 || rc=$?', f'echo "$rc" > {o}/exit.txt']
    open(os.path.join(work, "run.sh"), "w").write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:])
