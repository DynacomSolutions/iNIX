#!/usr/bin/env python3
"""Probe catalogues for the visionOS atlas packing (7.INIX-311): python3 scripts/assets/make_oracle_311.py DIR [NAME...]
Writes DIR/<name>.xcassets of vision 2x image sets (solid colours that differ pairwise, so actool cannot merge them). Names starting with `i` also hold the two-layer AppIcon of
examples/asset-fixtures-vision and are compiled with --app-icon AppIcon. The workflow actool-oracle.yml (scope vision311) compiles them on the Mac.
Python 3.9 standard library only (the Mac runner's python3)."""
import json, os, shutil, struct, sys, zlib

HERE = os.path.dirname(os.path.abspath(__file__))
ICON = os.path.join(HERE, "..", "..", "examples", "asset-fixtures-vision", "two.xcassets")
KINDS = {"rgb": (3, 2), "rgba": (4, 6), "g": (1, 0), "ga": (2, 4)}  # kind -> (bytes per pixel, PNG colour type); rgb opaque, rgba alpha 128, g gray, ga gray alpha 128

def png(w, h, kind, n):
    c = (n * 37 % 251 + 2, n * 91 % 241 + 5, n * 53 % 239 + 7)
    px = {"rgb": bytes(c), "rgba": bytes(c) + b"\x80", "g": bytes([c[0]]), "ga": bytes([c[0], 128])}[kind]
    raw = b"".join(b"\x00" + px * w for _ in range(h))
    ch = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, KINDS[kind][1], 0, 0, 0)) + ch(b"IDAT", zlib.compress(raw, 9)) + ch(b"IEND", b"")

R, T, G, A = "rgb", "rgba", "g", "ga"
def probes():
    """name -> [(w, h, kind)]"""
    return {
        "a-opaque3": [(30, 30, R)] * 3,
        "a-mixed": [(30, 30, R)] * 2 + [(30, 30, T)] * 2,
        "a-transl-lone": [(30, 30, R)] * 2 + [(30, 30, T)],
        "a-four-classes": [(30, 30, R)] * 2 + [(30, 30, T)] * 2 + [(30, 30, G)] * 2 + [(30, 30, A)] * 2,
        "a-sizes": [(100, 100, R), (60, 40, R), (20, 20, R), (45, 90, R), (33, 7, R)],
        "a-oversize": [(190, 190, R), (30, 30, R), (30, 30, R)],
        "a-lone": [(30, 30, R)],
        "a-cut": [(100, 100, R)] * 6,
        "a-many": [(20, 20, R)] * 95,
        "i-opaque2": [(30, 30, R)] * 2,
        "i-mixed": [(30, 30, R)] * 2 + [(30, 30, T)] * 2,
        "i-lone": [(30, 30, R)],
    }

def write(root, name, members):
    cat = os.path.join(root, name + ".xcassets"); shutil.rmtree(cat, ignore_errors=True); os.makedirs(cat)
    info = {"info": {"author": "xcode", "version": 1}}
    json.dump(info, open(os.path.join(cat, "Contents.json"), "w"))
    if name.startswith("i"): shutil.copytree(os.path.join(ICON, "AppIcon.solidimagestack"), os.path.join(cat, "AppIcon.solidimagestack"))
    for i, (w, h, kind) in enumerate(members):
        d = os.path.join(cat, f"p{i + 1:03d}.imageset"); os.makedirs(d)
        open(os.path.join(d, "a.png"), "wb").write(png(w, h, kind, (i + 1) * 7 + len(name)))
        json.dump({"images": [{"filename": "a.png", "idiom": "vision", "scale": "2x"}], **info}, open(os.path.join(d, "Contents.json"), "w"))

def payload_car(out):
    """docs/research/artifacts/inix-311/visionos-atlas.car for the CoreUI check (workflow scope payload234): sized image sets in two opacity classes, the icon and a colour set, written by visioncar.py."""
    import tempfile; sys.path.insert(0, HERE); import visioncar
    with tempfile.TemporaryDirectory() as t:
        write(t, "i-payload", [(100, 100, R), (60, 40, R), (20, 20, R), (45, 90, R), (33, 7, R), (50, 50, T), (24, 24, T)])
        shutil.copytree(os.path.join(HERE, "..", "..", "examples", "asset-fixtures", "visionos.xcassets", "Colour-Vision.colorset"), os.path.join(t, "i-payload.xcassets", "Colour-Vision.colorset"))
        os.makedirs(out, exist_ok=True); open(os.path.join(out, "visionos-atlas.car"), "wb").write(visioncar.compile_catalogues([os.path.join(t, "i-payload.xcassets")], "1.0", "AppIcon")[0])

def grey_car(out):
    """docs/research/artifacts/inix-238/visionos-grey.car for the CoreUI check (workflow scope payload234, 7.INIX-238): the catalogue a-four-classes of the actool probe (grey image sets in the four classes: the
    translucent grey pair is a GA8 sheet) and the lab icon with its grey Middle layer (GA8), written by visioncar.py. The pixels are those of the probe, so CoreUI's hashes can be compared with the actool car's."""
    import tempfile; sys.path.insert(0, HERE); import visioncar
    with tempfile.TemporaryDirectory() as t:
        write(t, "a-four-classes", probes()["a-four-classes"])
        shutil.copytree(os.path.join(HERE, "..", "..", "examples", "visionos-lab", "Assets.xcassets", "AppIcon.solidimagestack"), os.path.join(t, "a-four-classes.xcassets", "AppIcon.solidimagestack"))
        os.makedirs(out, exist_ok=True); open(os.path.join(out, "visionos-grey.car"), "wb").write(visioncar.compile_catalogues([os.path.join(t, "a-four-classes.xcassets")], "1.0", "AppIcon", textures=False)[0])

if __name__ == "__main__":
    if sys.argv[1] == "--grey-car": grey_car(sys.argv[2]); sys.exit(0)
    if sys.argv[1] == "--payload-car": payload_car(sys.argv[2]); sys.exit(0)
    root, names = sys.argv[1], sys.argv[2:]
    for n, m in probes().items():
        if not names or n in names: write(root, n, m)
