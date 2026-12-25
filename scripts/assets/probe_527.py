#!/usr/bin/env python3
"""4.INIX-527: colour pipeline probes of actool's layerless light picture (runs on the Mac, stdlib only; the output goes to the job log).
  probe_527.py levels [LO HI]  -> for the grey fills 0..255, the rim band of the light picture (pixels of icon_tables_509.bin's band), zlib + base64, one line per level
  probe_527.py colours N -> N solid colours (a grid and a fixed pseudo-random set): the pixels (512,512), (300,300) and four rim pixels of the picture, one line per colour
Each fill is compiled alone like the icon503 probes (actool --platform iphoneos --minimum-deployment-target 26.0, the bundle as input)."""
import base64, json, os, random, subprocess, sys, tempfile, zlib
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import make_icon_tables_509 as M

def bundle(root, name, rgb):
    d = os.path.join(root, name, "AppIcon.icon"); os.makedirs(os.path.join(d, "Assets"))
    json.dump({"fill": {"solid": "srgb:%.5f,%.5f,%.5f,1.00000" % tuple(v / 255 for v in rgb)}, "groups": [], "supported-platforms": {"circles": ["watchOS"], "squares": "shared"}}, open(os.path.join(d, "icon.json"), "w"))
    return d

def compile_picture(d, out, planes):
    os.makedirs(out, exist_ok=True)
    subprocess.run(["xcrun", "actool", "--compile", out, "--platform", "iphoneos", "--minimum-deployment-target", "26.0", "--target-device", "iphone", "--target-device", "ipad", "--app-icon", "AppIcon",
                    "--output-format", "human-readable-text", "--output-partial-info-plist", os.path.join(out, "p.plist"), d], capture_output=True)
    return M.picture(os.path.join(out, "Assets.car"), 0, planes)

def band():
    import iconcar
    return iconcar.tables(int(os.environ.get("INIX_ACTOOL_XCODE", "26")))[0]

def levels(lo=0, hi=256):
    t = tempfile.mkdtemp(); idx = band(); bad = 0
    for g in range(lo, hi):
        pic = compile_picture(bundle(t, f"g{g}", (g, g, g)), os.path.join(t, f"o{g}"), False)
        bad += sum(1 for i in range(0, 1024 * 1024, 997) if pic[i] != g and i not in idx_set(idx))
        z = base64.b64encode(zlib.compress(bytes(pic[i] for i in idx), 9)).decode(); parts = [z[k:k + 3000] for k in range(0, len(z), 3000)]  # short lines: the runner log drops very long ones
        for k, c in enumerate(parts): print("LEVEL", g, k, len(parts), c, flush=True)
    print("OUTSIDE-BAND-DEVIATIONS (sampled)", bad)

_IS = {}
def idx_set(idx):
    if "s" not in _IS: _IS["s"] = set(idx)
    return _IS["s"]

def colours(n):
    rnd = random.Random(527); cols = [(r, g, b) for r in range(0, 256, 51) for g in range(0, 256, 51) for b in range(0, 256, 51)]
    cols += [(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)) for _ in range(max(0, n - len(cols)))]
    t = tempfile.mkdtemp(); pts = [(512, 512), (300, 300), (512, 0), (512, 5), (512, 12), (5, 512)]
    for k, c in enumerate(cols[:n]):
        pic = compile_picture(bundle(t, f"c{k}", c), os.path.join(t, f"o{k}"), True)
        print("COLOUR", *c, *[pic[ch * 1024 * 1024 + y * 1024 + x] for (y, x) in pts for ch in range(3)], flush=True)

if __name__ == "__main__":
    if sys.argv[1:2] == ["levels"]: levels(*map(int, sys.argv[2:4]))
    elif sys.argv[1:2] == ["colours"] and len(sys.argv) == 3: colours(int(sys.argv[2]))
    else: sys.exit(__doc__)
