#!/usr/bin/env python3 -I
"""Self-test of the macOS and iOS catalogue routes of the Linux actool stand-in against the Xcode 26.0 and 27.0 oracle of the 4.INIX-608 fixtures. Offline, stdlib only.

  python3 -I scripts/assets/selftest_608.py                 (INIX_ACTOOL_XCODE=26 by default, 27 for Xcode 27.0)
  python3 -I scripts/assets/selftest_608.py --record DIR26 DIR27 [RUNIDS]   rewrites the evidence from two directories that scripts/catalyst-lab/fetch_oracle.py filled

The oracle cars are not committed: docs/research/artifacts/inix-608-actool-oracle.json holds a digest of every output of examples/asset-fixtures-608 (scripts/assets/vm_608.sh on the Mac): the sha256 of the car, of
AppIcon.icns, of the partial Info.plist and of the symbol files, and of each CSI, facet, appearance and bitmap key. A case passes with the bytes of the car, or with every table and every rendition equal and
at most the differences CHUNK_TIES lists (and BLOCK_ORDER: actool allocates BOM blocks in a varying order, 4.INIX-503). The iOS single-size icon's two loose PNGs (AppIcon60x60@2x.png and
AppIcon76x76@2x~ipad.png, scaled from the 1024 image by iconscale.py, 4.INIX-635) must be byte-equal ("loose" in the evidence) and the partial Info.plist equal with its CFBundleIconFiles ("icon_files").
Since mo-u65lcr (unicar.py) every fixture is compiled: NetNewsWire's PDF image sets (i06) and its 16-bit RGB images (i01) were refused before. The refusals that are left are in refusals().
"""
import hashlib, json, os, plistlib, re, shutil, struct, subprocess, sys, tempfile, zlib
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path[:0] = [HERE, os.path.join(REPO, "scripts", "swiftbuild", "standins")]
import car, symbols
from make_fixtures_608 import CASES, png
FIX = os.path.join(REPO, "examples", "asset-fixtures-608"); EVID = os.path.join(REPO, "docs", "research", "artifacts", "inix-608-actool-oracle.json")
ACTOOL = os.path.join(REPO, "scripts", "swiftbuild", "standins", "actool.py")
sha = lambda d: hashlib.sha256(d).hexdigest()
# Encoder choices actool's output and ours differ in, with the same pixels: (case, rendition name): the lossy deepmap2 row-mode tie (colourdm2.py); m04-universal's LZVN match is equal since the hash key fix (11.INIX-667).
CHUNK_TIES = {("m01-maccy", "ZZZZPackedAsset-1.0.0-gamut0"), ("m08-chunks", "ZZZZPackedAsset-1.0.0-gamut0"), ("i08-nnw8", "ZZZZPackedAsset-1.0.0-gamut0"), ("i08-nnw8", "ZZZZPackedAsset-2.0.0-gamut0")}  # i08: the palette and pixels equal, the LZVN index stream differs
# (case, target): cases where a full run is too slow for the self-test stay in the oracle digest and are compared by --all only.
SUBSET = {"i01-nnw-iphoneos-18.0", "i06-pdf-iphoneos-18.0", "m01-maccy-macosx-14.0", "m02-icon-macosx-26.0", "m03-images-macosx-14.0", "m04-universal-macosx-14.0", "i02-darktinted-iphoneos-18.0", "i03-dark-iphoneos-18.0", "i04-tinted-iphoneos-18.0", "i05-nuke-iphoneos-17.0", "i07-trns-iphonesimulator-17.0", "m06-alpha0-macosx-14.0", "m07-accent-macosx-14.0", "i09-accent-iphoneos-18.0", "m08-chunks-macosx-14.0"}
fails, count = [], [0]


def expect(cond, msg):
    count[0] += 1; print(("ok   " if cond else "FAIL ") + msg)
    if not cond: fails.append(msg)


def digest_car(data):
    b = car.Bom(data); p = car.parse(data); d = {"sha": sha(data), "size": len(data), "keyformat": p["keyformat"], "appearances": p["appearances"], "facets": p["facets"], "header": p["header"]}
    d["rend"] = {b.block(k).hex(): [b.block(v)[40:168].split(b"\0")[0].decode("latin1"), sha(b.block(v))] for k, v in b.tree("RENDITIONS")}
    d["bitmaps"] = {str(k): sha(b.block(v)) for k, v in b.tree("BITMAPKEYS")} if "BITMAPKEYS" in b.vars else {}
    return d


def split(target):
    m = re.match(r"(.+)-(macosx|iphoneos|iphonesimulator)-([0-9.]+)$", target); return m.groups()


def icon_files(data):
    d = plistlib.loads(data); return {k: d[k]["CFBundlePrimaryIcon"].get("CFBundleIconFiles") for k in ("CFBundleIcons", "CFBundleIcons~ipad") if k in d}


def partial_of(data, ios):
    d = plistlib.loads(data)
    for k in ("CFBundleIcons", "CFBundleIcons~ipad") if ios else ():
        if k in d: d[k]["CFBundlePrimaryIcon"].pop("CFBundleIconFiles", None)
    return json.dumps(d, sort_keys=True)


def record(d26, d27, runs):
    ev = {"runs": runs, "xcode": {}}
    for x, d in (("26", d26), ("27", d27)):
        o = ev["xcode"][x] = {}
        for f in sorted(os.listdir(d)):
            m = re.match(r"(.+)-([CS])--(.+)$", f)
            if not m: continue
            t, run, name = m.groups(); e = o.setdefault(t, {}); data = open(os.path.join(d, f), "rb").read()
            if name == "res_Assets.car": e["car"] = digest_car(data)
            elif name == "res_AppIcon.icns": e["icns"] = sha(data)
            elif name.startswith("res_") and name.endswith(".png"): e.setdefault("loose", {})[name[4:]] = sha(data)  # 4.INIX-635
            elif name == "assetcatalog_generated_info.plist" and run == "C":
                e["partial"] = partial_of(data, "macosx" not in t)
                if "macosx" not in t: e["icon_files"] = icon_files(data)
            elif name == "GeneratedAssetSymbols.swift": e["swift"] = sha(data)
            elif name == "GeneratedAssetSymbols.h": e["objc"] = sha(data)
    json.dump(ev, open(EVID, "w"), indent=0, sort_keys=True); print("wrote", EVID, os.path.getsize(EVID))


def actool(*a, x="26", env=None):
    return subprocess.run([sys.executable, "-I", ACTOOL, *a], capture_output=True, text=True, env={**os.environ, "INIX_ACTOOL_XCODE": x, "INIX_VIRAPTOR_ACTOOL": "/nonexistent", **(env or {})})


def check(x, target, e, work):
    n, pl, mdt = split(target); o = os.path.join(work, target); os.makedirs(o); pp = os.path.join(o, "partial.plist")
    dev = ["--target-device", "mac"] if pl == "macosx" else ["--target-device", "iphone", "--target-device", "ipad"]; acc = ["--accent-color", "AccentColor"] if n.startswith(("i01", "i09", "m07")) else []
    r = actool(os.path.join(FIX, n + ".xcassets"), "--compile", o, "--output-partial-info-plist", pp, "--app-icon", "AppIcon", *acc, "--enable-on-demand-resources", "NO", "--development-region", "en", *dev, "--minimum-deployment-target", mdt, "--platform", pl, x=x)
    if r.returncode: return expect(False, f"{x} {target}: refused: {r.stderr[-200:]}")
    p = os.path.join(o, "Assets.car"); d = digest_car(open(p, "rb").read())
    if d["sha"] == e["car"]["sha"]: print(f"     {x} {target}: Assets.car byte-equal, {d['size']} bytes")
    else:
        for k in ("keyformat", "appearances", "facets", "header", "bitmaps"): expect(d[k] == e["car"][k], f"{x} {target}: {k} equal")
        expect(set(d["rend"]) == set(e["car"]["rend"]), f"{x} {target}: rendition keys equal")
        off = {(n, v[0]) for k, v in d["rend"].items() if k in e["car"]["rend"] and e["car"]["rend"][k][1] != v[1]}
        expect(off <= CHUNK_TIES, f"{x} {target}: renditions equal except the listed encoder ties ({sorted(off)})")
    if "icns" in e: expect(sha(open(os.path.join(o, "AppIcon.icns"), "rb").read()) == e["icns"], f"{x} {target}: AppIcon.icns byte-equal")
    if pl != "macosx":  # 4.INIX-635: the scaled icon files, byte for byte, and no other file beside the car
        mine = {f: sha(open(os.path.join(o, f), "rb").read()) for f in os.listdir(o) if f.endswith(".png")}
        expect(mine == e.get("loose", {}), f"{x} {target}: {len(mine)} loose icon PNGs byte-equal ({sorted(mine)})")
        expect(icon_files(open(pp, "rb").read()) == e["icon_files"], f"{x} {target}: CFBundleIconFiles equal")
    expect(partial_of(open(pp, "rb").read(), pl != "macosx") == e["partial"], f"{x} {target}: partial Info.plist equal")


def symbols_check(x, ev):
    """The Swift file of the symbol runs of the Maccy and NukeDemo shapes (the objc header and index go through viraptor: selftest.py with the binary)."""
    import actool as A
    for t, ext in (("m01-maccy-macosx-14.0", True), ("m01-maccy-macosx-26.0", True), ("i05-nuke-iphoneos-17.0", False), ("i05-nuke-iphonesimulator-16.0", False)):
        n, pl, mdt = split(t); g = A.Gate(pl); g.walk(os.path.join(FIX, n + ".xcassets"))
        text = (symbols.asset_symbols_swift_ext if ext else symbols.asset_symbols_swift)(g.assets, pl, mdt)
        expect(sha(text.encode()) == ev[t]["swift"], f"{x} {t}: GeneratedAssetSymbols.swift byte-equal")


def refusals(work, x):
    def cat(name, fn):
        d = os.path.join(work, name + ".xcassets"); os.makedirs(d); fn(d); return d
    def setfile(d, kind, name, body, **files):
        p = os.path.join(d, f"{name}.{kind}"); os.makedirs(p); json.dump(body, open(os.path.join(p, "Contents.json"), "w"))
        for f, data in files.items(): open(os.path.join(p, f + ".png"), "wb").write(data)
    px = png(8, 8, lambda x, y: (x * 30, y * 30, 9, 255)); im = lambda f, **k: {"filename": f + ".png", "idiom": "universal", **k}
    mac = ("--target-device", "mac", "--platform", "macosx", "--minimum-deployment-target", "14.0")
    ios = ("--target-device", "iphone", "--platform", "iphoneos", "--minimum-deployment-target", "18.0", "--app-icon", "AppIcon")
    def run(name, fn, plat, want, *extra):
        o = os.path.join(work, name + "-o"); r = actool(cat(name, fn), "--compile", o, *plat, *extra, x=x)
        expect(r.returncode != 0 and want in r.stderr and not os.path.exists(os.path.join(o, "Assets.car")), f"{x} refused {name}: {want}")
    def compiled(name, fn, *extra):
        """What was refused until unicar.py wrote it (mo-u65lcr)."""
        o = os.path.join(work, name + "-o"); r = actool(cat(name, fn), "--compile", o, *mac, *extra, x=x); expect(r.returncode == 0 and os.path.exists(os.path.join(o, "Assets.car")), f"{x} compiled {name}: {r.stderr[-200:]}")
    # actool warns about a file that is not there and writes no car for a catalogue without anything else; an iOS run that names an icon no catalogue has is an error (mo-u65lcr)
    r = actool(cat("pdf", lambda d: setfile(d, "imageset", "v", {"images": [{"filename": "a.pdf", "idiom": "universal"}]})), "--compile", os.path.join(work, "pdf-o"), *ios, x=x)
    expect(r.returncode == 1 and 'The file "a.pdf" for the image set "v" does not exist.' in r.stdout and 'app icon set, or icon stack named  "AppIcon"' in r.stdout and not os.path.exists(os.path.join(work, "pdf-o", "Assets.car")), f"{x} a PDF that is not there and an icon that no catalogue has")
    compiled("hc", lambda d: setfile(d, "imageset", "v", {"images": [im("a", appearances=[{"appearance": "contrast", "value": "high"}])]}, a=px))
    # the 8x8 image is the wrong size for 16x16@1x (4.INIX-669): actool warns twice and compiles nothing (mo-u65lcr)
    r = actool(cat("nine", lambda d: setfile(d, "appiconset", "AppIcon", {"images": [{"filename": "a.png", "idiom": "mac", "size": "16x16", "scale": "1x"}]}, a=px)), "--compile", os.path.join(work, "nine-o"), *mac, "--app-icon", "AppIcon", x=x)
    expect(r.returncode == 0 and r.stdout.count("AppIcon.appiconset/a.png is 8x8 but should be 16x16.") == 2 and not os.listdir(os.path.join(work, "nine-o")), f"{x} a Mac icon of the wrong size: {r.stderr[-200:]}")
    run("sys", lambda d: setfile(d, "colorset", "v", {"colors": [{"color": {"reference": "labelColor"}, "idiom": "universal"}]}), ios, "unsupported system colour")  # labelColor without its platform
    PAIR = {"images": [im("a"), im("a", appearances=[{"appearance": "luminosity", "value": "dark"}])]}  # a dark pair sends the set to maccar.py
    def chunk(t, body):
        ch = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
        return px[:33] + ch(t, body) + px[33:]
    run("icc", lambda d: setfile(d, "imageset", "v", PAIR, a=chunk(b"iCCP", b"Other\0\0" + zlib.compress(b"not sRGB"))), mac, "an ICC profile other than sRGB")
    run("gama", lambda d: setfile(d, "imageset", "v", PAIR, a=chunk(b"gAMA", struct.pack(">I", 100000))), mac, "a gAMA chunk")
    compiled("orient", lambda d: setfile(d, "imageset", "v", PAIR, a=chunk(b"eXIf", b"MM\0*\0\0\0\x08\0\x01\x01\x12\0\x03\0\0\0\x01\0\x06\0\0\0\0\0\0")))  # actool ignores an orientation (mo-u65lcr)
    compiled("deep", lambda d: setfile(d, "imageset", "v", PAIR, a=png(8, 8, lambda x, y: (x * 9000, y * 9000, 40, 65535), 6, 16)))
    # 10.INIX-746: a colour set whose entries have no colour (the template AccentColor) and an image set with no file (the Safari extension converter's LargeIcon) add nothing
    # to the car of a macOS catalogue that maccar.py writes, and do not refuse it
    o = os.path.join(work, "empties-o")
    def empties(d):
        setfile(d, "imageset", "v", PAIR, a=px); setfile(d, "colorset", "AccentColor", {"colors": [{"idiom": "universal"}], "info": {"author": "xcode", "version": 1}})
        setfile(d, "imageset", "LargeIcon", {"images": [{"idiom": "universal", "scale": "1x"}, {"idiom": "universal", "scale": "2x"}]})
    r = actool(cat("empties", empties), "--compile", o, *mac, x=x)
    expect(r.returncode == 0 and os.path.exists(os.path.join(o, "Assets.car")), f"{x} macOS catalogue with a colour-less AccentColor and a file-less image set: {r.stderr[-200:]}")
    compiled("alt", lambda d: setfile(d, "imageset", "v", {"images": [im("a", appearances=[{"appearance": "luminosity", "value": "dark"}])]}, a=px), "--alternate-app-icon", "B")


def main(a):
    if a[:1] == ["--record"]: return record(a[1], a[2], a[3:])
    x = os.environ.get("INIX_ACTOOL_XCODE") or "26"; ev = json.load(open(EVID))["xcode"][x]; work = tempfile.mkdtemp(prefix="inix608-")
    try:
        for t in sorted(ev):
            if "car" in ev[t] and os.path.isdir(os.path.join(FIX, split(t)[0] + ".xcassets")) and ("--all" in a or t in SUBSET): check(x, t, ev[t], work)
        for m in ("14.0", "26.0"):  # m05-icc is made on the Mac (the system's sRGB profile is not committed): the oracle itself shows actool ignores the chunks
            a5, a1 = ev[f"m05-icc-macosx-{m}"], ev[f"m01-maccy-macosx-{m}"]
            expect({k: v[1] for k, v in a5["car"]["rend"].items()} == {k: v[1] for k, v in a1["car"]["rend"].items()} and a5["icns"] == a1["icns"], f"{x} oracle: the sRGB profile, gAMA, cHRM and pHYs change no rendition and no icns entry (deployment {m})")
        symbols_check(x, ev); refusals(work, x)
    finally: shutil.rmtree(work, ignore_errors=True)
    print(f"{count[0]} checks, {len(fails)} failed")
    return 1 if fails else 0


if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
