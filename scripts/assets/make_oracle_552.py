#!/usr/bin/env python3
"""4.INIX-552: catalogues with the structure of the corpus catalogues that need the missing actool options, and the Swift Build command lines for them.

make_oracle_552.py WORK [CASE...] writes WORK/CASE/in/*.xcassets for each case (all when none are named) and WORK/run.sh, which runs actool the way
Swift Build 6.4.1 does for an app target (examples/xcodeproj-corpus, Kingfisher-Demo.xcodeproj):
  S  the GenerateAssetSymbols task: the compile options plus --bundle-identifier and the three --generate-* outputs;
  C  the CompileAssetCatalogVariant thinned task: the compile options only.
Each run writes into WORK/out/CASE/<run>/ (exit.txt, stdout.txt, the car, the partial Info.plist, the dependency file and the symbol files).

The k_* cases copy the corpus structure: their Contents.json files name no image files, as in Kingfisher's catalogues.
The i_* cases add images made here (flat colour PNGs), so the image-bearing forms of the same options are measured too.
Nothing is read from the corpus checkouts.
"""
import json, os, struct, sys, zlib

INFO = {"info": {"version": 1, "author": "xcode"}}


def png(w, h, rgba):
    raw = b"".join(b"\0" + bytes(rgba) * w for _ in range(h))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def put(path, obj):
    os.makedirs(path, exist_ok=True)
    json.dump(dict(obj, **INFO), open(os.path.join(path, "Contents.json"), "w"), indent=2)


def image(path, name, w, h, rgba):
    open(os.path.join(path, name), "wb").write(png(w, h, rgba))
    return name


MAC_SLOTS = [(16, "1x"), (16, "2x"), (32, "1x"), (32, "2x"), (128, "1x"), (128, "2x"), (256, "1x"), (256, "2x"), (512, "1x"), (512, "2x")]
IOS_SLOTS = [("iphone", "20x20", "2x"), ("iphone", "20x20", "3x"), ("iphone", "29x29", "2x"), ("iphone", "29x29", "3x"), ("iphone", "40x40", "2x"),
             ("iphone", "40x40", "3x"), ("iphone", "60x60", "2x"), ("iphone", "60x60", "3x"), ("ipad", "20x20", "1x"), ("ipad", "20x20", "2x"),
             ("ipad", "29x29", "1x"), ("ipad", "29x29", "2x"), ("ipad", "40x40", "1x"), ("ipad", "40x40", "2x"), ("ipad", "76x76", "1x"),
             ("ipad", "76x76", "2x"), ("ipad", "83.5x83.5", "2x"), ("ios-marketing", "1024x1024", "1x")]


def mac_icon(cat, files):
    p = os.path.join(cat, "AppIcon.appiconset"); os.makedirs(p, exist_ok=True); imgs = []
    for size, scale in MAC_SLOTS:
        e = {"idiom": "mac", "size": f"{size}x{size}", "scale": scale}
        if files:
            px = size * int(scale[0])
            e["filename"] = image(p, f"icon_{size}x{size}{'@2x' if scale == '2x' else ''}.png", px, px, (40, 90, 200, 255))
        imgs.append(e)
    put(p, {"images": imgs})


def ios_icon(cat):
    put(os.path.join(cat, "AppIcon.appiconset"), {"images": [{"idiom": i, "size": s, "scale": sc} for i, s, sc in IOS_SLOTS]})


def tv_brand(cat, files):
    b = os.path.join(cat, "App Icon & Top Shelf Image.brandassets")
    put(b, {"assets": [{"size": "1280x768", "idiom": "tv", "filename": "App Icon - Large.imagestack", "role": "primary-app-icon"},
                       {"size": "400x240", "idiom": "tv", "filename": "App Icon - Small.imagestack", "role": "primary-app-icon"},
                       {"size": "1920x720", "idiom": "tv", "filename": "Top Shelf Image.imageset", "role": "top-shelf-image"}]})
    colours = {"Front": (250, 250, 250, 255), "Middle": (200, 60, 60, 255), "Back": (30, 30, 120, 255)}
    for stack, (w, h) in (("App Icon - Large", (1280, 768)), ("App Icon - Small", (400, 240))):
        s = os.path.join(b, stack + ".imagestack")
        put(s, {"layers": [{"filename": f"{n}.imagestacklayer"} for n in ("Front", "Middle", "Back")]})
        for n in ("Front", "Middle", "Back"):
            layer = os.path.join(s, f"{n}.imagestacklayer"); put(layer, {})
            ci = os.path.join(layer, "Content.imageset"); os.makedirs(ci, exist_ok=True); e = {"idiom": "tv", "scale": "1x"}
            if files: e["filename"] = image(ci, f"{n.lower()}.png", w, h, colours[n])
            put(ci, {"images": [e]})
    ts = os.path.join(b, "Top Shelf Image.imageset"); os.makedirs(ts, exist_ok=True); e = {"idiom": "tv", "scale": "1x"}
    if files: e["filename"] = image(ts, "shelf.png", 1920, 720, (90, 140, 60, 255))
    put(ts, {"images": [e]})


def tv_launch(cat, files):
    p = os.path.join(cat, "LaunchImage.launchimage"); os.makedirs(p, exist_ok=True)
    e = {"orientation": "landscape", "idiom": "tv", "extent": "full-screen", "minimum-system-version": "9.0", "scale": "1x"}
    if files: e["filename"] = image(p, "launch.png", 1920, 1080, (0, 0, 0, 255))
    put(p, {"images": [e]})


def ios_launch(cat):
    # SwiftyJSON's LaunchImage: one retina4 file among five empty slots (the image is made here, 640 x 1136)
    p = os.path.join(cat, "LaunchImage.launchimage"); os.makedirs(p, exist_ok=True)
    e = lambda o, i, s, **k: dict({"orientation": o, "idiom": i, "extent": "full-screen", "minimum-system-version": "7.0", "scale": s}, **k)
    put(p, {"images": [e("portrait", "iphone", "2x"), e("portrait", "iphone", "2x", subtype="retina4", filename=image(p, "Default@2x.png", 640, 1136, (255, 255, 255, 255))),
                       e("portrait", "ipad", "1x"), e("landscape", "ipad", "1x"), e("portrait", "ipad", "2x"), e("landscape", "ipad", "2x")]})


def assets_ios(cat):
    """An image set and a colour set beside the app icon, for the symbol files."""
    p = os.path.join(cat, "Logo.imageset"); os.makedirs(p, exist_ok=True)
    put(p, {"images": [{"idiom": "universal", "scale": s, "filename": image(p, f"logo{'' if s == '1x' else '@' + s}.png", 10 * int(s[0]), 10 * int(s[0]), (10, 120, 220, 255))}
                       for s in ("1x", "2x", "3x")]})
    put(os.path.join(cat, "BrandTint.colorset"), {"colors": [{"idiom": "universal", "color": {"color-space": "srgb", "components": {"red": "0.200", "green": "0.400", "blue": "0.800", "alpha": "1.000"}}}]})


IOS = ["--app-icon", "AppIcon", "--enable-on-demand-resources", "NO", "--development-region", "en", "--target-device", "iphone", "--target-device", "ipad",
       "--minimum-deployment-target", "15.0", "--platform", "iphonesimulator"]
TV = ["--app-icon", "App Icon & Top Shelf Image", "--launch-image", "LaunchImage", "--enable-on-demand-resources", "NO", "--development-region", "en",
      "--leaderboard-identifier-prefix", "dev.inix.c552.tv.game-center.leaderboard.", "--leaderboard-set-identifier-prefix", "dev.inix.c552.tv.game-center.leaderboard-set.",
      "--target-device", "tv", "--minimum-deployment-target", "15.0", "--platform", "appletvsimulator"]
MAC = ["--app-icon", "AppIcon", "--enable-on-demand-resources", "NO", "--development-region", "en", "--target-device", "mac", "--minimum-deployment-target", "12.0", "--platform", "macosx"]
WATCH = ["--target-device", "watch", "--enable-on-demand-resources", "NO", "--development-region", "en", "--minimum-deployment-target", "9.0", "--platform", "watchsimulator"]
IOS_LAUNCH = ["--app-icon", "AppIcon", "--launch-image", "LaunchImage", "--enable-on-demand-resources", "NO", "--development-region", "en", "--target-device", "iphone",
              "--minimum-deployment-target", "15.0", "--platform", "iphonesimulator"]

# case: (catalogue name, builder, compile options, bundle id, extra S options)
CASES = {
    "k_ios": ("Images.xcassets", ios_icon, IOS, "dev.inix.c552.ios", []),
    "k_tvos": ("Assets.xcassets", lambda c: (tv_brand(c, False), tv_launch(c, False)), TV, "dev.inix.c552.tv", []),
    "k_macos": ("Assets.xcassets", lambda c: mac_icon(c, False), MAC, "dev.inix.c552.mac", []),
    "k_watch": ("Assets.xcassets", None, WATCH, "dev.inix.c552.watch.watchkitapp.watchkitextension", []),
    "i_macos": ("Assets.xcassets", lambda c: mac_icon(c, True), MAC, "dev.inix.c552.mac", []),
    "i_tvos": ("Assets.xcassets", lambda c: (tv_brand(c, True), tv_launch(c, True)), TV, "dev.inix.c552.tv", []),
    "i_ios_launch": ("Images.xcassets", lambda c: (ios_icon(c), ios_launch(c)), IOS_LAUNCH, "dev.inix.c552.ios", []),
    "i_ios_ext": ("Images.xcassets", lambda c: (ios_icon(c), assets_ios(c)), IOS, "dev.inix.c552.ios", []),
    "i_ios_ext_yes": ("Images.xcassets", lambda c: (ios_icon(c), assets_ios(c)), IOS, "dev.inix.c552.ios", ["--generate-swift-asset-symbol-extensions", "YES"]),
    "i_ios_ext_no": ("Images.xcassets", lambda c: (ios_icon(c), assets_ios(c)), IOS, "dev.inix.c552.ios", ["--generate-swift-asset-symbol-extensions", "NO"]),
    "i_macos_ext": ("Assets.xcassets", lambda c: (mac_icon(c, True), assets_ios(c)), MAC, "dev.inix.c552.mac", []),
    "i_tvos_ext": ("Assets.xcassets", lambda c: (tv_brand(c, True), tv_launch(c, True), assets_ios(c)), TV, "dev.inix.c552.tv", []),
}


def q(a): return "'" + a.replace("'", "'\\''") + "'"


def main(work, names):
    lines = ["#!/bin/sh", "# written by scripts/assets/make_oracle_552.py", "set -u", 'W="$(cd "$(dirname "$0")" && pwd)"']
    for n in names or CASES:
        catname, build, opts, bid, extra = CASES[n]
        cat = os.path.join(work, n, "in", catname); os.makedirs(cat, exist_ok=True)
        if build is None:  # Kingfisher's watchOS extension catalogue: a folder that holds only a placeholder file, no Contents.json
            open(os.path.join(cat, "README__ignoredByTemplate__"), "w").write("Did you know that git does not support storing empty directories?\n")
        else:
            json.dump(INFO, open(os.path.join(cat, "Contents.json"), "w"), indent=2); build(cat)
        c = f'"$W/{n}/in/{catname}"'
        for run, more in (("S", ["--bundle-identifier", bid]), ("C", [])):
            o = f'"$W/out/{n}/{run}"'
            args = [c, "--compile", f'{o}/products' if run == "S" else f'{o}/thinned', "--output-format", "human-readable-text", "--notices", "--warnings",
                    "--export-dependency-info", f"{o}/assetcatalog_dependencies", "--output-partial-info-plist", f"{o}/assetcatalog_generated_info.plist"]
            args += [q(a) for a in opts + more]
            if run == "S":
                args += ["--generate-swift-asset-symbols", f"{o}/GeneratedAssetSymbols.swift", "--generate-objc-asset-symbols", f"{o}/GeneratedAssetSymbols.h",
                         "--generate-asset-symbol-index", f"{o}/GeneratedAssetSymbols-Index.plist"] + [q(a) for a in extra]
            lines += [f'mkdir -p {o}/products {o}/thinned', f'rc=0; xcrun actool {" ".join(args)} > {o}/stdout.txt 2>&1 || rc=$?', f'echo "$rc" > {o}/exit.txt']
    open(os.path.join(work, "run.sh"), "w").write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:])
