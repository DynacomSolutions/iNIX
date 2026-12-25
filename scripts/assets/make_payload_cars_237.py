#!/usr/bin/env python3
"""The visionOS icon car with texture renditions that the Apple-side check of 7.INIX-237 loads: python3 -I scripts/assets/make_payload_cars_237.py OUTDIR
Writes OUTDIR/visionos-lab-textures.car (examples/visionos-lab/Assets.xcassets, three layers, written by visioncar.py with its distance field and normal textures) and
OUTDIR/visionos-lab-textures.json (the CoreUI name identifiers of the layers and the SHA-256 of every decoded texture, written by the Linux writer and read from the actool car
examples/asset-oracle/v149-lab). The workflow actool-oracle.yml (scope payload234) runs assetutil and CoreUI over the car; scripts/assets/compare_coreui_237.py compares."""
import hashlib, json, os, struct, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import car, visioncar, watchcar
ROOT = os.path.join(HERE, "..", "..")

def textures(data):
    """{(identifier, dimension1): (layout 1008 rendition bytes, SHA-256 of the decoded texture)}"""
    b = car.Bom(data); out = {}
    for k, v in b.tree("RENDITIONS"):
        key = b.block(k); c = b.block(v)
        if struct.unpack("<H", c[36:38])[0] == 1008:
            out[struct.unpack("<H", key[12:14])[0], struct.unpack("<H", key[10:12])[0]] = hashlib.sha256(visioncar._decode(c)).hexdigest()
    return out

def build(out):
    os.makedirs(out, exist_ok=True)
    mine, _ = visioncar.compile_catalogues([os.path.join(ROOT, "examples/visionos-lab/Assets.xcassets")], "1.0", "AppIcon")
    ref = open(os.path.join(ROOT, "examples/asset-oracle/v149-lab/car/Assets.car"), "rb").read()
    open(os.path.join(out, "visionos-lab-textures.car"), "wb").write(mine)
    names = {watchcar.name_hash(f"AppIcon/{n}/Content"): n for n in ("Front", "Middle", "Back")}
    m, r = textures(mine), textures(ref); rows = []
    for (ident, dim) in sorted(m):
        rows.append({"layer": names[ident], "identifier": ident, "dimension1": dim, "linux_sha256": m[ident, dim], "actool_sha256": r[ident, dim], "equal": m[ident, dim] == r[ident, dim]})
    json.dump({"car": "visionos-lab-textures.car", "textures": rows}, open(os.path.join(out, "visionos-lab-textures.json"), "w"), indent=1)
    return rows

if __name__ == "__main__":
    if len(sys.argv) != 2: sys.exit(__doc__)
    for r in build(sys.argv[1]): print(r)
