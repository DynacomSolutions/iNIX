#!/usr/bin/env python3
"""4.INIX-549, 5.INIX-560: does the Linux actool stand-in (scripts/swiftbuild/standins/actool.py) write the iOS and macOS Assets.car byte for byte like Xcode's actool, or refuse?
Usage: bytes549.py [--xcode 26|27] [--platforms ios,macos|tvos,visionos] [--out FILE.json]
Every committed oracle run ios--*, macos--* (one asset of examples/asset-fixtures per run) and ios-whole-*, macos-whole (the whole catalogue) of examples/asset-oracle[-xcode27] that holds an
Assets.car is rebuilt with the arguments of actool-oracle.yml, with INIX_ACTOOL_STRICT=1 (no fall-back to the viraptor path, whose cars are not byte-equal). Each run is
equal (the car is identical), refused (the stand-in exits non-zero with its reason) or DIFFERS. With ios among the platforms the scaled icon entries are counted as well (scaled635.py, 4.INIX-635).
The gate passes (exit 0) when no run and no entry differs. Prints one line per run and entry and the totals."""
import json, os, shutil, struct, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..")); FX = os.path.join(ROOT, "examples", "asset-fixtures")
STANDIN = os.path.join(ROOT, "scripts", "swiftbuild", "standins", "actool.py")
PLAT = {"ios": ("iphoneos", "iphone ipad", "18.0", "ios.xcassets"), "macos": ("macosx", "mac", "14.0", "macos.xcassets"),
        "tvos": ("appletvos", "tv", "17.0", "tvos.xcassets"), "visionos": ("xros", "vision", "1.0", "visionos.xcassets")}  # tvos and visionos: 5.INIX-566
KINDS = ("ios", "macos")  # --platforms tvos,visionos selects the other pair (runner cells assets-bytes566-*)
MIX = {  # runs of actool-oracle.yml that compile several supported assets together (atlas membership and the order of the appearance names depend on the catalogue): run -> (kind, app icon, assets)
       "ios-mix560": ("ios", "AppIcon-Legacy", "Image-Scales.imageset Image-Idioms.imageset Image-JPEG.imageset Image-Template.imageset Image-Slicing.imageset Image-Appearances.imageset Colour-SRGB.colorset Colour-P3.colorset Colour-Extended.colorset Colour-Gray.colorset Colour-Hex.colorset Colour-Dark.colorset Colour-Idiom.colorset AppIcon-Legacy.appiconset"),
       "ios-mix560b": ("ios", "AppIcon-DarkTinted", "Image-Scales.imageset Image-Idioms.imageset Image-Template.imageset Colour-SRGB.colorset Colour-Dark.colorset AppIcon-DarkTinted.appiconset"),
       "macos-mix560": ("macos", "AppIcon", "Image-Mac.imageset Colour-Mac.colorset AccentColor.colorset AppIcon.appiconset")}
WHOLE = {"ios-whole-legacy": "AppIcon-Legacy", "ios-whole-single": "AppIcon-Single", "ios-whole-darktinted": "AppIcon-DarkTinted", "macos-whole": "AppIcon",
         "tvos-whole": "App Icon & Top Shelf Image", "visionos-whole": "AppIcon"}  # run -> --app-icon

def build(run, out, tmp):
    if run in MIX:
        kind, icon, assets = MIX[run]; inputs = os.path.join(tmp, "mix.xcassets"); os.mkdir(inputs); shutil.copy(os.path.join(FX, PLAT[kind][3], "Contents.json"), inputs)
        for a in assets.split(): shutil.copytree(os.path.join(FX, PLAT[kind][3], a), os.path.join(inputs, a))
    elif run in WHOLE: kind, icon, inputs = run.split("-")[0], WHOLE[run], None
    else:
        kind, asset = run.split("--", 1); icon = asset.rsplit(".", 1)[0] if asset.endswith((".appiconset", ".brandassets", ".solidimagestack")) else ""
        inputs = os.path.join(tmp, "one.xcassets"); os.mkdir(inputs); cat = PLAT[kind][3]
        shutil.copy(os.path.join(FX, cat, "Contents.json"), inputs); shutil.copytree(os.path.join(FX, cat, asset), os.path.join(inputs, asset))
    plat, dev, mdt, cat = PLAT[kind]
    args = [sys.executable, "-I", STANDIN, "--compile", out, "--platform", plat, "--minimum-deployment-target", mdt, "--output-partial-info-plist", out + ".plist"]
    for d in dev.split(): args += ["--target-device", d]
    if icon: args += ["--app-icon", icon]
    r = subprocess.run(args + [inputs or os.path.join(FX, cat)], capture_output=True, text=True, env=dict(os.environ, INIX_ACTOOL_STRICT="1"))
    p = os.path.join(out, "Assets.car")
    if kind == "macos" and run in MIX: WRITERS[run] = writers(inputs or os.path.join(FX, cat), mdt, icon)
    if r.returncode or not os.path.exists(p): return None, next((l.split("error: ", 1)[-1] for l in (r.stderr + r.stdout).splitlines() if "error" in l), "no output")[:150]
    return open(p, "rb").read(), ""

def order_only(mine, ref):
    """4.INIX-635: True when two cars differ only in the order actool allocates the APPEARANCEKEYS name and value blocks (not fixed from run to run: the 4.INIX-608 oracle i01 has
    other orders on other targets, AppIcon-DarkTinted has Any, Tintable, Dark on Xcode 26.0 and Any, Dark, Tintable on 27.0). Same length and parse; every other block at the same
    place with the same bytes; the APPEARANCEKEYS blocks equal as a multiset; every byte outside those blocks and their block table entries equal."""
    sys.path.insert(0, HERE); import car
    if len(mine) != len(ref) or mine == ref: return False
    try:
        if car.parse(mine) != car.parse(ref): return False
        bs = [car.Bom(d) for d in (mine, ref)]
        def ak(b):
            if "APPEARANCEKEYS" not in b.vars: return set()
            t = b.block(b.vars["APPEARANCEKEYS"]); node = struct.unpack(">I", t[8:12])[0]; out = {node}; pg_ = {node}
            while True:
                pg = b.block(node); leaf, cnt, fwd, _ = struct.unpack(">HHII", pg[:12])
                if leaf: break
                node = struct.unpack(">I", pg[12:16])[0]; out.add(node); pg_.add(node)
            while True:
                out.add(node); pg_.add(node)
                for i in range(cnt): out.update(struct.unpack(">II", pg[12 + 8 * i:20 + 8 * i]))
                if not fwd: break
                node = fwd; pg = b.block(node); leaf, cnt, fwd, _ = struct.unpack(">HHII", pg[:12])
            pages.append(pg_); return out
        pages = []; sa, sb = ak(bs[0]), ak(bs[1])
        if not sa or sa != sb or len(bs[0].idx) != len(bs[1].idx): return False
        if any(bs[0].idx[i] != bs[1].idx[i] or bs[0].block(i) != bs[1].block(i) for i in range(len(bs[0].idx)) if i not in sa): return False
        if sorted(bs[0].block(i) for i in sa - pages[0]) != sorted(bs[1].block(i) for i in sa - pages[1]) or pages[0] != pages[1]: return False  # the name and value blocks as a multiset; the pages hold block numbers
        mask = bytearray(len(mine))
        for b in bs:
            for i in sa:
                a, l = b.idx[i]; mask[a:a + l] = b"\1" * l
                e = struct.unpack(">I", b.d[16:20])[0] + 4 + 8 * i; mask[e:e + 8] = b"\1" * 8  # its entry in the block table
        return all(m or x == y for m, x, y in zip(mask, mine, ref))
    except car.CarError: return False

WRITERS = {}  # INIX-636: run -> do maccar.py (4.INIX-608) and the 5.INIX-560 writer give the same car (the stand-in uses the 608 one when both take a catalogue)

def writers(doc, mdt, icon):
    """'agree', 'one refuses' or 'differ': the macOS cars of maccar.py and of watchcar.py in its 560 form for the same catalogue."""
    sys.path.insert(0, HERE); import maccar, watchcar
    watchcar.set_xcode(os.environ["INIX_ACTOOL_XCODE"]); cars = []
    for f in (lambda: maccar.compile_catalogues([doc], mdt, icon or None)[0], lambda: watchcar.compile_catalogues([doc], mdt, icon or None, None, False, "macosx")[0]):
        watchcar.FORM[0] = "560" if len(cars) else "608"
        try: cars.append(f())
        except watchcar.CarError: cars.append(None)
        finally: watchcar.FORM[0] = "608"; watchcar.LOOSE_FILES.clear()
    return "one refuses" if None in cars else "agree" if cars[0] == cars[1] else "differ"

def run(oracle):
    res = {}
    mine_kinds = lambda n: n.split("--")[0].split("-")[0] in KINDS
    for name in sorted(os.listdir(oracle)):
        ref_p = os.path.join(oracle, name, "car", "Assets.car")
        if not os.path.exists(ref_p) or not (name.startswith(tuple(k + "--" for k in KINDS)) or name in WHOLE or name in MIX) or not mine_kinds(name): continue
        t = tempfile.mkdtemp()
        try:
            mine, why = build(name, os.path.join(t, "o"), t)
            if mine is None: res[name] = {"result": "refused", "why": why}
            else:
                ref = open(ref_p, "rb").read(); res[name] = {"result": "equal" if mine == ref else "DIFFERS", "bytes": len(mine)}
                if mine != ref and order_only(mine, ref): res[name].update(result="equal-order", why="byte-equal but for the APPEARANCEKEYS block order, which actool does not keep from run to run (4.INIX-635)")
            if name in WRITERS:
                res[name]["writers"] = WRITERS[name]
                if WRITERS[name] == "differ": res[name]["result"] = "DIFFERS"  # maccar.py and the 560 writer must agree where both write (INIX-636)
        finally: shutil.rmtree(t, True)
    return res

if __name__ == "__main__":
    a = sys.argv[1:]; x = a[a.index("--xcode") + 1] if "--xcode" in a else "26"
    if "--platforms" in a: KINDS = tuple(a[a.index("--platforms") + 1].split(","))
    os.environ["INIX_ACTOOL_XCODE"] = x
    res = run(os.path.join(ROOT, "examples", "asset-oracle-xcode27" if x == "27" else "asset-oracle"))
    for k, v in res.items(): print(k, v["result"], v.get("why", ""), *(["writers " + v["writers"]] if "writers" in v else []))
    n = lambda r: sum(v["result"] == r for v in res.values())
    print(f"mode {x}: runs {len(res)}, equal {n('equal')}, refused {n('refused')}, equal-order {n('equal-order')}, DIFFERS {n('DIFFERS')}")
    scaled = {}
    if "ios" in KINDS:  # 4.INIX-635: the scaled icon entries (the loose iOS icon PNGs, the scaled Catalyst icns entries), each equal, refused with its reason or DIFFERS
        sys.path.insert(0, HERE); import scaled635
        scaled = scaled635.gate(x)
        for k, v in scaled.items(): print(k, v["result"], v.get("why", "")[:120])
        print(f"mode {x}: " + scaled635.summary(scaled))
    if "--out" in a: json.dump({"xcode": x, "runs": res, "scaled": scaled}, open(a[a.index("--out") + 1], "w"), indent=1, sort_keys=True); open(a[a.index("--out") + 1], "a").write("\n")
    sys.exit(1 if n("DIFFERS") or not res or any(v["result"] == "DIFFERS" for v in scaled.values()) else 0)
