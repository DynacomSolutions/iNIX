#!/usr/bin/env python3
"""Small Assets.car files written by the Linux writers for the Apple-side payload check (4.INIX-234): python3 -I scripts/assets/make_payload_cars_234.py OUTDIR
Each car covers payload kinds that 4.INIX-234 added or changed: deepmap2 sheets with an FSE or an LZVN index plane, FSE icon data, LZVN small bitmaps, tvOS and visionOS cars.
The workflow actool-oracle.yml (scope payload234) runs assetutil and CoreUI over them on the Mac; scripts/assets/compare_coreui_234.py compares the decoded pixels with this repository's reader."""
import os, random, shutil, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import make_fixtures, tvcar, visioncar, watchcar
ROOT = os.path.join(HERE, "..", "..")
FX = os.path.join(ROOT, "examples", "asset-fixtures")

def write_set(cat, name, w, h, rgba):
    """An imageset with idiom watch at 2x holding one PNG."""
    d = os.path.join(cat, name + ".imageset"); os.makedirs(d)
    open(os.path.join(d, "p.png"), "wb").write(visioncar.png(w, h, rgba))
    open(os.path.join(d, "Contents.json"), "w").write('{"images":[{"filename":"p.png","idiom":"watch","scale":"2x"}],"info":{"author":"xcode","version":1}}')

def small_watch(t):
    """Flat 16x16 and 20x20 opaque bitmaps pack into one deepmap2 sheet whose index plane is below 4096 bytes (raw LZVN); a noisy translucent 20x20 bitmap stays alone and is LZFSE with one LZVN block."""
    cat = os.path.join(t, "S.xcassets"); os.makedirs(cat); open(os.path.join(cat, "Contents.json"), "w").write('{"info":{"author":"xcode","version":1}}')
    write_set(cat, "FlatA", 16, 16, bytes((200, 60, 30, 255)) * 256); write_set(cat, "FlatB", 20, 20, bytes((10, 90, 160, 255)) * 400)
    r = random.Random(234); write_set(cat, "Noise", 20, 20, b"".join(bytes((r.randrange(256), r.randrange(256), r.randrange(256), 128)) for _ in range(400)))
    return watchcar.compile_catalogues([cat])[0]

def translucent_chunked(t):
    """A lone translucent 80x80 noise bitmap: LZFSE in chunks (above 16384 bytes) with the version word of a bitmap that has alpha."""
    cat = os.path.join(t, "T.xcassets"); os.makedirs(cat); open(os.path.join(cat, "Contents.json"), "w").write('{"info":{"author":"xcode","version":1}}')
    r = random.Random(235); write_set(cat, "NoiseBig", 80, 80, b"".join(bytes((r.randrange(256), r.randrange(256), r.randrange(256), 100 + r.randrange(100))) for _ in range(6400)))
    return watchcar.compile_catalogues([cat])[0]

def build(out):
    os.makedirs(out, exist_ok=True); cars = {}
    f = lambda cat: os.path.join(FX, cat)
    cars["watch-icon-1024-fse"] = watchcar.compile_catalogues([f("watchos.xcassets")], app_icon="AppIcon")[0]
    cars["watch-complications-deepmap2-fse"] = watchcar.compile_catalogues([f("watchos.xcassets")], app_icon="AppIcon", comp="Complication")[0]
    cars["watch-legacy-icons-lzfse-sheets"] = watchcar.compile_catalogues([f("watchos-icons.xcassets")], app_icon="AppIcon-Legacy-Full")[0]
    with tempfile.TemporaryDirectory() as t: cars["watch-small-lzvn"] = small_watch(t)
    with tempfile.TemporaryDirectory() as t: cars["watch-translucent-chunked"] = translucent_chunked(t)
    with tempfile.TemporaryDirectory() as t:
        tvcar.demo_catalogue(t); cars["tvos-brand-assets"] = tvcar.compile_catalogues([t], "17.0", "App Icon & Top Shelf Image")[0]
    cars["tvos-image-colour"] = tvcar.compile_catalogues([f("tvos.xcassets")], "17.0")[0]
    cars["visionos-icon-layers-fse"] = visioncar.compile_catalogues([os.path.join(ROOT, "examples", "asset-fixtures-vision", "two.xcassets")], "1.0", "AppIcon")[0]
    cars["visionos-image-deepmap2"] = visioncar.compile_catalogues([f("visionos.xcassets")], "1.0")[0]
    with tempfile.TemporaryDirectory() as t:  # the iOS mode the Capacitor build uses (3.INIX-351): a single-size 1024 icon (FSE) and universal image sets (deepmap2)
        cat = os.path.join(t, "I.xcassets"); os.makedirs(cat)
        for n in ("AppIcon-Single.appiconset", "Image-Scales.imageset"): shutil.copytree(os.path.join(FX, "ios.xcassets", n), os.path.join(cat, n))
        cars["ios-single-icon-images"] = watchcar.compile_catalogues([cat], app_icon="AppIcon-Single", platform="iphoneos")[0]
    for n, data in cars.items(): open(os.path.join(out, n + ".car"), "wb").write(data)
    return {n: len(d) for n, d in cars.items()}

if __name__ == "__main__":
    if len(sys.argv) != 2: sys.exit(__doc__)
    for n, s in build(sys.argv[1]).items(): print(f"{n}.car {s}")
