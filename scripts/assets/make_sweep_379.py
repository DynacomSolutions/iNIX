#!/usr/bin/env python3
"""4.INIX-379: write watchOS sweep catalogues for the roles actool 24127 left unassigned (longLook, quickLook 41mm, notificationCenter 41mm and 49mm).
python3 scripts/assets/make_sweep_379.py write NEW_OUTDIR  ->  NEW_OUTDIR/<role>-<subtype>.xcassets, every size in 0.5 pt steps at 1x, 2x and 3x.
python3 scripts/assets/make_sweep_379.py sum RUNDIR  ->  one line per placed rendition of RUNDIR/car/assetutil.json (name, subtype, scale, pixels)."""
import json, os, struct, sys, zlib

SWEEPS = {  # role: (subtypes, first pt, last pt)
    "longLook": (["38mm", "42mm", "44mm", "41mm", "45mm", "49mm"], 40, 150),
    "quickLook": (["41mm"], 60, 150),
    "notificationCenter": (["41mm", "49mm"], 15, 45),
}

def png(px):
    row = b"\0" + b"\x20\x60\xc0\xff" * px
    ch = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", px, px, 8, 6, 0, 0, 0)) + ch(b"IDAT", zlib.compress(row * px)) + ch(b"IEND", b"")

def write(out):
    for role, (subs, lo, hi) in SWEEPS.items():
        for sub in subs:
            a = os.path.join(out, f"{role}-{sub}.xcassets", "AppIcon.appiconset"); os.makedirs(a)
            open(os.path.join(a, "m.png"), "wb").write(png(1024))
            imgs = [{"filename": "m.png", "idiom": "watch-marketing", "scale": "1x", "size": "1024x1024"}]
            for pt2 in range(lo * 2, hi * 2 + 1):
                pt = pt2 / 2
                for sc in (1, 2, 3):
                    px = pt * sc
                    if px != int(px): continue
                    f = f"{int(px)}.png"
                    if not os.path.exists(os.path.join(a, f)): open(os.path.join(a, f), "wb").write(png(int(px)))
                    s = f"{pt:g}x{pt:g}"
                    imgs.append({"filename": f, "idiom": "watch", "role": role, "scale": f"{sc}x", "size": s, "subtype": sub})
            json.dump({"images": imgs, "info": {"author": "xcode", "version": 1}}, open(os.path.join(a, "Contents.json"), "w"))
            json.dump({"info": {"author": "xcode", "version": 1}}, open(os.path.join(out, f"{role}-{sub}.xcassets", "Contents.json"), "w"))

def summarise(d):
    j = os.path.join(d, "car", "assetutil.json")
    if not os.path.exists(j): print("no car"); return
    for e in json.load(open(j)):
        if "RenditionName" in e: print(e["RenditionName"], e.get("Subtype"), e.get("Scale"), e.get("PixelWidth"))

if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "write" and not os.path.exists(sys.argv[2]): write(sys.argv[2])
    elif len(sys.argv) == 3 and sys.argv[1] == "sum": summarise(sys.argv[2])
    else: sys.exit(__doc__)
