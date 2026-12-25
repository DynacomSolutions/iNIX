#!/usr/bin/env python3
"""4.INIX-378: write watchOS catalogues whose app icon holds the marketing icon and the appLauncher slot of one or two of 41mm, 45mm, 49mm.
python3 scripts/assets/make_slots_378.py OUTDIR  ->  OUTDIR/s378-<subsets>.xcassets (actool compiles each; the BITMAPKEYS subtype mask is read from the car)."""
import json, os, shutil, sys
HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "..", "..", "examples", "asset-fixtures", "watchos-icons.xcassets")
SETS = ["41", "45", "49", "41-45", "41-49", "45-49"]
PX = {"41": ("46x46", 92), "45": ("51x51", 102), "49": ("54x54", 108)}
# 4.INIX-403 marker probes (written as s403-<set>): appLauncher 38mm (subtype 0) and 40mm (340) alone, and the new 41mm slot with each of them or the 2x companionSettings icon
PROBES = ["38", "40", "41-40", "41-38", "41-c"]
OLD = {"38": ("40x40", 80, "38mm"), "40": ("44x44", 88, "40mm")}

def write(out):
    write_sets(out, SETS, "s378"); write_sets(out, PROBES, "s403")

def write_sets(out, sets, prefix):
    src = os.path.join(SRC, "AppIcon-Legacy-Full.appiconset")
    for s in sets:
        d = os.path.join(out, f"{prefix}-{s}.xcassets"); a = os.path.join(d, "AppIcon.appiconset"); os.makedirs(a)
        shutil.copy(os.path.join(SRC, "Contents.json"), d); shutil.copy(os.path.join(src, "marketing.png"), a)
        imgs = [{"filename": "marketing.png", "idiom": "watch-marketing", "scale": "1x", "size": "1024x1024"}]
        for m in s.split("-"):
            if m == "c":
                f = "companionSettings-any-58.png"; shutil.copy(os.path.join(src, f), a)
                imgs.append({"filename": f, "idiom": "watch", "role": "companionSettings", "scale": "2x", "size": "29x29"}); continue
            if m in OLD:
                sz, px, sub = OLD[m]; f = f"appLauncher-{m}mm-{px}.png"; shutil.copy(os.path.join(src, f), a)
                imgs.append({"filename": f, "idiom": "watch", "role": "appLauncher", "scale": "2x", "size": sz, "subtype": sub}); continue
            f = f"appLauncher-{m}mm-{PX[m][1]}.png"; shutil.copy(os.path.join(src, f), a)
            imgs.append({"filename": f, "idiom": "watch", "role": "appLauncher", "scale": "2x", "size": PX[m][0], "subtype": f"{m}mm"})
        json.dump({"images": imgs, "info": {"author": "xcode", "version": 1}}, open(os.path.join(a, "Contents.json"), "w"), indent=2)

if __name__ == "__main__":
    if len(sys.argv) != 2 or os.path.exists(sys.argv[1]): sys.exit("usage: make_slots_378.py NEW_OUTDIR")
    write(sys.argv[1])
