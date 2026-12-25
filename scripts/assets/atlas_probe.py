#!/usr/bin/env python3
"""4.INIX-233 and 4.INIX-383: actool atlas probe catalogues for the macOS VM runner (`actool-oracle.yml`, scopes atlas233 and atlas383).

Usage: atlas_probe.py GROUP OUTDIR   (GROUP: area, sweep, budget, class, icon, fit2a, fit2b, fit2c; 4.INIX-383: plat, noise and the groups after them; `--list` prints the probe names only)
Each probe is a catalogue (watchOS unless the probe names a platform) of generated, pairwise different PNGs compiled with actool. The car of every
probe is printed between markers (base64), so the result is analysed offline with scripts/assets/watchcar.py. The groups of 4.INIX-383 print only the
atlas summary of each car (`summary.json`: sheets and member rectangles, from car.atlases) because their probes hold hundreds of members.
Standard library only; actool runs only when OUTDIR is given.
"""
import base64, json, os, random, shutil, struct, subprocess, sys, zlib
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "examples", "asset-fixtures", "watchos-icons.xcassets")

def png(w, h, kind, n):
    """Solid image of a colour that depends on n (so actool cannot merge two probes' images). kind: rgb (opaque), rgba (alpha 128), g (gray), ga (gray, alpha 128)."""
    c = (n * 37 % 251 + 2, n * 91 % 241 + 5, n * 53 % 239 + 7)
    if kind in ("nrgb", "nrgba"):  # 4.INIX-383: incompressible pixels (seeded noise); nrgba has alpha 128 everywhere
        rnd, rows = random.Random(n), []
        for _ in range(h):
            px = bytearray(rnd.getrandbits(8 * 3 * w).to_bytes(3 * w, "little"))
            if kind == "nrgba": px = bytearray(b"".join(bytes(px[3 * i:3 * i + 3]) + b"\x80" for i in range(w)))
            rows.append(b"\x00" + bytes(px))
        raw, ct = b"".join(rows), 2 if kind == "nrgb" else 6
    else:
        px, ct = {"rgb": (bytes(c), 2), "rgba": (bytes(c) + b"\x80", 6), "g": (bytes([c[0]]), 0), "ga": (bytes([c[0], 128]), 4)}[kind]
        raw = b"".join(b"\x00" + px * w for _ in range(h))
    def chunk(t, d): return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, ct, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")

def probes(group):
    """Yield (name, [(w, h, kind), ...]); every member is a 2x watch imageset unless it names a scale."""
    if group == "area":
        for s in range(180, 197): yield f"sq{s}", [(s, s, "rgb"), (20, 20, "rgb")]
        for w in (64, 128, 200, 256, 300, 400):
            for area in range(30000, 40001, 1000):
                h = round(area / w)
                if 0 < h <= 400: yield f"r{w}x{h}", [(w, h, "rgb"), (20, 20, "rgb")]
    elif group == "sweep":
        for s in (1, 2, 3, 5, 8, 13, 21, 34, 55, 89, 144, 233, 377, 400): yield f"s{s}", [(s, s, "rgb"), (21, 21, "rgb")]
    elif group == "budget":
        for w, h, kmax in ((100, 100, 10), (40, 40, 24), (10, 10, 70), (150, 20, 12), (1, 1, 40)):
            for k in range(1, kmax + 1): yield f"b{w}x{h}n{k}", [(w, h, "rgb")] * k
    elif group == "class":
        R, T, G, A = (30, 30, "rgb"), (30, 30, "rgba"), (30, 30, "g"), (30, 30, "ga")
        yield "opaque3-transl3", [R] * 3 + [T] * 3
        yield "gray3-opaque3", [G] * 3 + [R] * 3
        yield "ga3-opaque3", [A] * 3 + [R] * 3
        yield "all4", [R] * 2 + [T] * 2 + [G] * 2 + [A] * 2
        yield "transl2", [T] * 2
        yield "gray2", [G] * 2
        yield "ga2", [A] * 2
        yield "transl-big-small", [(100, 100, "rgba"), (20, 20, "rgba"), (60, 60, "rgb"), (20, 20, "rgb")]
    elif group == "fit2a":  # second round (one workflow step each, the log of a step is cut at about 1.4 MB): what is the cut? a large first member, then 40 px members
        for bw, bh in ((100, 100), (180, 180), (300, 94)):
            for k in range(1, 41): yield f"big{bw}x{bh}-k{k}x40", [(bw, bh, "rgb")] + [(40, 40, "rgb")] * k
    elif group == "fit2b":  # uniform members of other sizes and shapes
        for w, h, kmax in ((20, 20, 100), (30, 30, 70), (60, 60, 14), (80, 80, 9), (200, 20, 14), (20, 200, 14), (180, 180, 4), (150, 150, 6)):
            for k in range(1, kmax + 1): yield f"u{w}x{h}n{k}", [(w, h, "rgb")] * k
    elif group == "fit2c":  # the exact single-bitmap area limit, and 3x scale
        for w, h in ((189, 191), (188, 192), (190, 190), (191, 189), (141, 256), (361, 100), (360, 100)):
            yield f"lone{w}x{h}", [(w, h, "rgb")]
            yield f"pair{w}x{h}", [(w, h, "rgb"), (w, h, "rgb")]
            yield f"mate{w}x{h}", [(w, h, "rgb"), (60, 60, "rgb")]
        for k in range(1, 9): yield f"s3-100x100n{k}", [(100, 100, "rgb", 3)] * k
    elif group == "plat":  # 4.INIX-383: which platform and scale packs image sets, and where does the first sheet end? (the probe name starts with the platform and the scale)
        for plat, scale in (("watch", 2), ("watch", 1), ("watch", 3), ("tv", 1), ("tv", 2), ("ios", 1), ("ios", 2), ("ios", 3), ("vision", 2)):
            yield f"{plat}{scale}-u20n110", [(20, 20, "rgb", scale)] * 110, plat
            yield f"{plat}{scale}-u100n8", [(100, 100, "rgb", scale)] * 8, plat
    elif group == "noise":  # incompressible members: does the cut move?
        for w, h, n in ((20, 20, 110), (30, 30, 50), (40, 40, 30), (60, 60, 16), (100, 100, 8), (150, 150, 4), (200, 20, 14)):
            yield f"nz{w}x{h}n{n}", [(w, h, "nrgb")] * n
        for w, h, n in ((20, 20, 110), (100, 100, 8)):
            yield f"nza{w}x{h}n{n}", [(w, h, "nrgba")] * n
    elif group == "cut":  # the first member over the cumulative area: a big start, then 1x1 members (the cut falls on the first 1x1 whose predecessors already total the limit)
        for plat, scale, bigs, k in (("watch", 2, [(189, 191)], 350), ("ios", 1, [(150, 100), (53, 53)], 500), ("ios", 3, [(100, 100)] * 5 + [(63, 63)], 500)):
            yield f"cut-{plat}{scale}", [(w, h, "rgb", scale) for w, h in bigs] + [(1, 1, "rgb", scale)] * k, plat
    elif group == "cut3":  # 3x: the cut came at 54334 px (not 54150): a different start, and 2x2 members
        B = [(100, 100)]
        for name, bigs, small, k in (("a", B * 5 + [(65, 65)], 1, 300), ("b", B * 4 + [(119, 119)], 1, 300), ("c", B * 5 + [(63, 63)], 2, 200), ("d", B * 5, 10, 60)):
            yield f"cut3{name}", [(w, h, "rgb", 3) for w, h in bigs] + [(small, small, "rgb", 3)] * k, "ios"
    elif group == "fam":  # uniform members at 1x and 3x (iOS), enough of each to pass 18050 * scale px of area
        for scale in (1, 3):
            for w, h in ((20, 20), (30, 30), (40, 40), (50, 50), (60, 60), (70, 70), (80, 80), (100, 100), (120, 120), (140, 140), (200, 20), (20, 200)):
                yield f"fam{scale}-{w}x{h}", [(w, h, "rgb", scale)] * (18050 * scale // (w * h) + 3), "ios"
    elif group == "small":  # what does a small member cost against the area limit? Members of about 18050 * scale px (a few large ones), then a run of small ones: the cut falls after (remaining / cost) of them
        for scale, big, k in ((1, [(100, 100), (89, 89)], 129), (2, [(100, 100)] * 3 + [(75, 75)], 475), (3, [(100, 100)] * 5 + [(63, 63)], 181)):
            for w, h in ((1, 1), (2, 2), (3, 3), (4, 4), (5, 5), (6, 6), (7, 7), (8, 8), (10, 10), (12, 12), (1, 10), (3, 7), (2, 20)):
                yield f"small{scale}-{w}x{h}", [(a, b, "rgb", scale) for a, b in big] + [(w, h, "rgb", scale)] * min(k // (w * h) + 25, 400), "ios"
    elif group == "tri":  # three members at 2x: A1 = 150x120 (18000), A2 of about 18100 px in several shapes, X = 20x20. X joins iff cost(A1) + cost(A2) < the limit, so the threshold area of A2 shows its cost per shape
        for w in (100, 134, 200, 300, 40, 24):
            for area in range(17700, 18501, 100):
                h = round(area / w)
                yield f"tri{w}x{h}", [(150, 120, "rgb", 2), (w, h, "rgb", 2), (20, 20, "rgb", 2)], "ios"
    elif group == "smalln":  # a subset of small, to see which member lands on which sheet (names in summary.json)
        for scale, big, k in ((1, [(100, 100), (89, 89)], 129), (2, [(100, 100)] * 3 + [(75, 75)], 475), (3, [(100, 100)] * 5 + [(63, 63)], 181)):
            for w, h in ((5, 5), (10, 10), (2, 20)):
                yield f"smalln{scale}-{w}x{h}", [(a, b, "rgb", scale) for a, b in big] + [(w, h, "rgb", scale)] * min(k // (w * h) + 25, 400), "ios"
    elif group == "q":  # 2x: bigs of 30000 px, then n squares of s px: where does the cut fall as s grows (area rule: 6101 / s^2 + 1)? c: the squares come first in the catalogue order
        for s in range(2, 17):
            n = min(6101 // (s * s) + 30, 400)
            yield f"q1-{s}", [(150, 200, "rgb", 2)] + [(s, s, "rgb", 2)] * n, "ios"
            yield f"q3-{s}", [(100, 100, "rgb", 2)] * 3 + [(s, s, "rgb", 2)] * n, "ios"
        for s in (4, 5, 10): yield f"qc-{s}", [(s, s, "rgb", 2)] * min(6101 // (s * s) + 30, 400) + [(150, 200, "rgb", 2)], "ios"
    elif group == "shape":  # 2x: one big of 30000 px in several shapes, then squares of s px (area rule: 6101 / s^2 + 1 of them): does the shape of the big change the cut?
        for bw, bh in ((150, 200), (200, 150), (120, 250), (100, 300), (75, 400), (250, 120), (60, 500)):
            for s in (9, 11):
                yield f"shape{bw}x{bh}-{s}", [(bw, bh, "rgb", 2)] + [(s, s, "rgb", 2)] * (6101 // (s * s) + 30), "ios"
    elif group == "nvar":  # does the total member count change the cut? (q1-9 and q1-11 with other counts of squares)
        for s, ks in ((9, (78, 80, 84, 90, 100, 140, 250)), (11, (52, 56, 60, 70, 120, 250))):
            for k in ks: yield f"nvar{s}-{k}", [(150, 200, "rgb", 2)] + [(s, s, "rgb", 2)] * k, "ios"
    elif group == "rem":  # the cut against the number of members left over (r = K - k0 + 1), and against the epoch position of the area crossing (big width bw)
        for bw, bh, sz, k0 in ((150, 200, 9, 77), (150, 200, 11, 52), (120, 250, 9, 77)):
            for r in range(1, 14): yield f"rem{bw}x{bh}-{sz}-r{r}", [(bw, bh, "rgb", 2)] + [(sz, sz, "rgb", 2)] * (k0 - 1 + r), "ios"
        for bw in range(140, 160, 2): yield f"cpos{bw}", [(bw, 200, "rgb", 2)] + [(9, 9, "rgb", 2)] * 120, "ios"
    elif group == "rand":  # held-out check of the fitted cut rule: seeded random catalogues at 1x, 2x and 3x (iOS image sets), 2 to 4 sheets each
        rnd = random.Random(383)
        for i in range(36):
            scale = (1, 2, 3)[i % 3]; kind = rnd.choice(("few", "mid", "many"))
            hi, tot = {"few": (150, 2.2), "mid": (60, 1.8), "many": (36, 1.25)}[kind]
            mem, area = [], 0
            while area < tot * 18050 * scale:
                w, h = rnd.randint(2, hi), rnd.randint(2, hi)
                if w * h > 18000 * scale: continue
                mem.append((w, h, "rgb", scale)); area += w * h
            yield f"rand{i}-{scale}x-{kind}", mem, "ios"
    elif group == "over":  # members of exactly the limit area (L = 18050 * scale): pairs, triples, mixed shapes, with a small mate
        for scale, a, b in ((1, (95, 190), (190, 95)), (2, (190, 190), (361, 100)), (3, (190, 285), (150, 361))):
            A, B, S = (*a, "rgb", scale), (*b, "rgb", scale), (60, 60, "rgb", scale)
            yield f"over{scale}-lone", [A], "ios"
            yield f"over{scale}-pair", [A, A], "ios"
            yield f"over{scale}-triple", [A, A, A], "ios"
            yield f"over{scale}-quad", [A, A, A, A], "ios"
            yield f"over{scale}-pair-mate", [A, A, S], "ios"
            yield f"over{scale}-mixed", [A, B], "ios"
            yield f"over{scale}-mixed-mate", [A, B, S], "ios"
            yield f"over{scale}-mate", [A, S], "ios"
            yield f"over{scale}-mate2", [A, S, S], "ios"
            yield f"over{scale}-mate-small", [A, S, (20, 20, "rgb", scale)], "ios"
    elif group == "amax3":  # the single bitmap limit at 3x, every area with a factorisation w x h (w, h >= 100) from 54100 to 54200, beside a 20x20 mate and a second equal bitmap
        for a in range(54100, 54201):
            for w in range(100, int(a ** .5) + 1):
                if a % w == 0 and a // w <= 540: yield f"amax3-{a}", [(a // w, w, "rgb", 3), (20, 20, "rgb", 3)], "ios"; break
    elif group == "duo":  # one big of 30000 px, then A squares of s1 px and 120 squares of s2 px: is the extension after the area crossing counted in members or in area?
        for s1, s2 in ((11, 9), (13, 9), (11, 7)):
            for a in (10, 20, 30, 38, 44, 50):
                yield f"duo{s1}-{s2}-{a}", [(150, 200, "rgb", 2)] + [(s1, s1, "rgb", 2)] * a + [(s2, s2, "rgb", 2)] * 100, "ios"
    elif group == "amax2":  # the single bitmap area limit, every area with a factorisation w x h (w, h >= 60), around the thresholds found by amax
        for scale, lo, hi in ((1, 18000, 18100), (3, 54300, 54400)):
            for a in range(lo, hi + 1):
                for w in range(60, int(a ** .5) + 1):
                    if a % w == 0: yield f"amax{scale}-{a}", [(a // w, w, "rgb", scale), (20, 20, "rgb", scale)], "ios"; break
    elif group == "amax":  # the single bitmap area limit at 1x and 3x: a mate of 20x20 and a 100 px wide bitmap of growing height
        for scale, lo, hi, step in ((1, 16000, 20000, 250), (3, 50000, 58000, 500)):
            for area in range(lo, hi + 1, step): yield f"amax{scale}-{area}", [(100, area // 100, "rgb", scale), (20, 20, "rgb", scale)], "ios"
    elif group == "rand2":  # 4.INIX-405: more held-out random catalogues for the block after the first cut (seed 405, 1x, 2x and 3x, mostly many small members)
        rnd = random.Random(405)
        for i in range(90):
            scale = (1, 2, 3)[i % 3]; kind = rnd.choice(("mid", "many", "many"))
            hi, tot = {"mid": (60, 1.8), "many": (36, 1.25)}[kind]
            mem, area = [], 0
            while area < tot * 18050 * scale:
                w, h = rnd.randint(2, hi), rnd.randint(2, hi)
                mem.append((w, h, "rgb", scale)); area += w * h
            yield f"rand2-{i}-{scale}x-{kind}", mem, "ios"
    elif group == "over2":  # 4.INIX-405: bitmaps over the area limit (L = 18050 * scale): lone, pairs of other areas and shapes, triples, with mates of the same and of another class
        for scale in (1, 2, 3):
            L = 18050 * scale; side = int(L ** .5) + 10
            A, B, C, S = (side, side, "rgb", scale), (side + 40, side + 40, "rgb", scale), (L // 100 + 30, 100, "rgb", scale), (60, 60, "rgb", scale)
            T = (60, 60, "rgba", scale)
            yield f"o2x{scale}-lone", [A], "ios"
            yield f"o2x{scale}-pair", [A, A], "ios"
            yield f"o2x{scale}-pairbig", [B, B], "ios"
            yield f"o2x{scale}-pairdiff", [A, B], "ios"
            yield f"o2x{scale}-pairshape", [A, C], "ios"
            yield f"o2x{scale}-triple", [A, A, A], "ios"
            yield f"o2x{scale}-mate", [A, S], "ios"
            yield f"o2x{scale}-pair-mate2", [A, A, S, S], "ios"
            yield f"o2x{scale}-pair-other", [A, A, T], "ios"
            yield f"o2x{scale}-lone-other", [A, T, T], "ios"
    elif group != "icon": sys.exit("unknown group " + group)

PLATFORMS = {"watch": ("watchos", "10.0", "watch", "watch"), "tv": ("appletvos", "17.0", "tv", "tv"), "ios": ("iphoneos", "17.0", "iphone", "universal"), "vision": ("xros", "1.0", "vision", "vision")}  # actool platform, minimum deployment target, target device, imageset idiom

def write_set(cat, name, i, w, h, kind, n, scale=2, plat="watch"):
    d = os.path.join(cat, f"p{n:03d}.imageset"); os.makedirs(d)
    open(os.path.join(d, "a.png"), "wb").write(png(w, h, kind, n * 1000 + i))
    json.dump({"images": [{"filename": "a.png", "idiom": PLATFORMS[plat][3], "scale": f"{scale}x"}], "info": {"version": 1, "author": "xcode"}}, open(os.path.join(d, "Contents.json"), "w"))

def actool(cat, o, extra, plat="watch"):
    os.makedirs(o + "/car", exist_ok=True)
    p, mdt, dev, _ = PLATFORMS[plat]
    cmd = ["xcrun", "actool", "--compile", o + "/car", "--platform", p, "--minimum-deployment-target", mdt, "--target-device", dev,
           "--output-format", "human-readable-text", "--warnings", "--errors", "--output-partial-info-plist", o + "/partial.plist"] + extra + [cat]
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    return p.returncode, p.stdout

def show(name, rc, log, car, summary=False):
    print(f"=====BEGIN {name}/exit.txt=====\n{rc}\n=====END {name}/exit.txt=====")
    if rc or (summary and not os.path.exists(car)): print(f"=====BEGIN {name}/actool.log=====\n{log}\n=====END {name}/actool.log=====")
    if summary and os.path.exists(car):
        import car as carmod
        a = carmod.atlases(open(car, "rb").read(), True)
        print(f"=====BEGIN {name}/summary.json=====\n" + json.dumps([[list(k), list(v[0]), [list(m) for m in v[1]]] for k, v in sorted(a.items())], separators=(",", ":")) + f"\n=====END {name}/summary.json=====")
    elif os.path.exists(car):
        print(f"=====BEGIN {name}/Assets.car.b64=====")
        b = base64.b64encode(open(car, "rb").read()).decode()
        print("\n".join(b[i:i + 120] for i in range(0, len(b), 120)))
        print(f"=====END {name}/Assets.car.b64=====")

def icon_probes(out):
    """The slots of the committed legacy watch icon set at their real pixel sizes, opaque and translucent."""
    src = os.path.join(FIX, "AppIcon-Legacy-Full.appiconset")
    meta = json.load(open(os.path.join(src, "Contents.json")))
    for tag, kind in (("opaque", "rgb"), ("transl", "rgba")):
        cat = os.path.join(out, "work", f"icon-{tag}.xcassets"); d = os.path.join(cat, "AppIcon.appiconset"); os.makedirs(d)
        json.dump({"info": {"version": 1, "author": "xcode"}}, open(os.path.join(cat, "Contents.json"), "w"))
        for i, im in enumerate(meta["images"]):
            px = max(1, round(float(im["size"].split("x")[0]) * int(im["scale"][:-1])))
            open(os.path.join(d, im["filename"]), "wb").write(png(px, px, kind, i + 1))
        json.dump(meta, open(os.path.join(d, "Contents.json"), "w"))
        yield f"icon-{tag}", cat, ["--app-icon", "AppIcon"]

SUMMARY = ("plat", "noise", "cut", "amax", "cut3", "amax2", "fam", "small", "tri", "smalln", "q", "shape", "nvar", "rem", "rand", "over", "amax3", "duo", "rand2", "over2")  # groups that print summary.json instead of the car

def main():
    if sys.argv[1:2] == ["--list"]:
        for g in ("area", "sweep", "budget", "class", "fit2a", "fit2b", "fit2c", "plat", "noise", "cut", "amax", "cut3", "amax2", "fam", "small", "tri", "smalln", "q", "shape", "nvar", "rem", "rand", "over", "amax3", "duo", "rand2", "over2"):
            print(g, len(list(probes(g))))
        return
    group, out = sys.argv[1], sys.argv[2]
    todo = []
    if group == "icon": todo = list(icon_probes(out))
    else:
        for name, members, *pl in probes(group):
            cat = os.path.join(out, "work", name + ".xcassets"); shutil.rmtree(cat, ignore_errors=True); os.makedirs(cat)
            json.dump({"info": {"version": 1, "author": "xcode"}}, open(os.path.join(cat, "Contents.json"), "w"))
            for i, (w, h, kind, *sc) in enumerate(members): write_set(cat, name, i, w, h, kind, i + 1, *(sc or [2]), *(pl or ["watch"]))
            todo.append((name, cat, [], *pl))
    for name, cat, extra, *pl in todo:
        o = os.path.join(out, "res", name); rc, log = actool(cat, o, extra, *pl)
        show(group + "-" + name, rc, log, o + "/car/Assets.car", group in SUMMARY)
    print(f"probes: {len(todo)}")

if __name__ == "__main__": main()
