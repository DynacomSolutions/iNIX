#!/usr/bin/env python3
"""Prototype parity check for 4.INIX-018: compile images + colours + the legacy app icon of the iOS fixtures with the Linux compiler
(viraptor/actool, pinned) and compare the CoreUI rendition keys with the actool oracle.
Usage: parity.py --fixtures DIR --oracle DIR --viraptor BIN --work DIR [--out parity.json]"""
import argparse, json, os, shutil, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import car

SUBSET = ["Image-Scales.imageset", "Image-Idioms.imageset", "Image-JPEG.imageset", "Image-Template.imageset", "Colour-SRGB.colorset", "Colour-P3.colorset",
          "Colour-Dark.colorset", "Colour-Gray.colorset", "Colour-Extended.colorset", "Colour-Hex.colorset", "AppIcon-Legacy.appiconset"]

def expected(oracle):  # actool packs images into atlases when a catalogue is large enough (layout 1003 instead of 12), so take the whole-catalogue oracle run
    names = {a.rsplit(".", 1)[0] for a in SUBSET}
    c = car.parse(open(f"{oracle}/ios-whole-legacy/car/Assets.car", "rb").read())
    return {"renditions": [r for r in c["renditions"] if (r["facet"] or r["name"]).split("/")[0] in names]}

def main():
    ap = argparse.ArgumentParser(); [ap.add_argument("--" + n, required=True) for n in ("fixtures", "oracle", "viraptor", "work")]; ap.add_argument("--out"); a = ap.parse_args()
    cat = f"{a.work}/subset.xcassets"; shutil.rmtree(a.work, ignore_errors=True); os.makedirs(cat)
    shutil.copy(f"{a.fixtures}/ios.xcassets/Contents.json", cat)
    for s in SUBSET: shutil.copytree(f"{a.fixtures}/ios.xcassets/{s}", f"{cat}/{s}")
    out = f"{a.work}/out"; os.makedirs(out)
    subprocess.run([a.viraptor, "--compile", out, "--platform", "iphoneos", "--minimum-deployment-target", "18.0", "--target-device", "iphone", "--target-device", "ipad", "--app-icon", "AppIcon-Legacy", "--output-partial-info-plist", f"{out}/p.plist", cat], check=True, capture_output=True)
    mine = car.parse(open(f"{out}/Assets.car", "rb").read())
    exp = expected(a.oracle); c1, c2 = car.compare(exp, mine), car.compare(exp, mine, True)
    res = {"assets": SUBSET, "oracle_renditions": len(exp["renditions"]), "tool_renditions": len(mine["renditions"]), "keys_equal": c1["identical"], "keys_layout_pixel_equal": c2["identical"], "common": c1["common"], "only_oracle": c1["only_a"], "only_tool": c1["only_b"], "deep_only_oracle": c2["only_a"][:6], "deep_only_tool": c2["only_b"][:6]}
    print(json.dumps({k: (v if not isinstance(v, list) else v[:3]) for k, v in res.items() if k != "assets"}, indent=1))
    if a.out: json.dump(res, open(a.out, "w"), indent=1)
    sys.exit(0 if res["keys_equal"] and res["keys_layout_pixel_equal"] else 1)

if __name__ == "__main__": main()
