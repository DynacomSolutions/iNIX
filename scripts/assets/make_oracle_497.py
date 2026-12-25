#!/usr/bin/env python3
"""Icon Composer probe catalogues for 4.INIX-497 (tag 1022 and the Icon Composer car under Xcode 27): python3 scripts/assets/make_oracle_497.py DIR [NAME...]
Writes DIR/<name>/AppIcon.icon (icon.json plus Assets/*.png) and DIR/<name>/Assets.xcassets (empty). The workflow actool-oracle.yml (scope icon497) compiles each with
`actool --platform iphoneos --app-icon AppIcon` on Xcode 26 and 27 and prints scripts/assets/icon497_dump.py of the car. Python 3.9 standard library only."""
import json, os, struct, sys, zlib
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from make_oracle_460 import rgba_png

def glyph(n, w=96):  # an opaque disc-like square of a colour that depends on n
    c = (40 + 50 * n % 200, 90 + 30 * n % 160, 200 - 20 * n % 150, 255)
    return rgba_png(w, w, [v for y in range(w) for x in range(w) for v in (c if (x - w / 2) ** 2 + (y - w / 2) ** 2 < (w / 2.2) ** 2 else (0, 0, 0, 0))])

def layer(i, **kw): d = {"image-name": f"g{i}.png", "name": f"layer{i}"}; d.update(kw); return d
def group(layers, **kw): d = {"layers": layers}; d.update(kw); return d
SHADOW = {"kind": "neutral", "opacity": 0.5}; TRANS = {"enabled": True, "value": 0.5}
BLUE = {"solid": "srgb:0.11765,0.35294,0.62745,1.00000"}

def catalogues():
    c = {}
    def add(name, groups, fill=BLUE, **top): c[name] = dict({"fill": fill, "groups": groups, "supported-platforms": {"circles": ["watchOS"], "squares": "shared"}}, **top)
    add("g1l1", [group([layer(1, glass=True)], shadow=SHADOW, translucency=TRANS)])
    add("g1l2", [group([layer(1, glass=True), layer(2, glass=True)], shadow=SHADOW, translucency=TRANS)])
    add("g1l3", [group([layer(1, glass=True), layer(2, glass=True), layer(3, glass=True)], shadow=SHADOW, translucency=TRANS)])
    add("g2l1", [group([layer(1, glass=True)], shadow=SHADOW, translucency=TRANS), group([layer(2, glass=True)], shadow=SHADOW, translucency=TRANS)])
    add("g3l1", [group([layer(i, glass=True)], shadow=SHADOW, translucency=TRANS) for i in (1, 2, 3)])
    add("noglass", [group([layer(1)])])
    add("opacity", [group([layer(1, glass=True, opacity=0.5)], shadow=SHADOW, translucency=TRANS)])
    add("position", [group([layer(1, glass=True, position={"scale": 0.6, "translation-in-points": [20, -30]})], shadow=SHADOW, translucency=TRANS)])
    add("blend", [group([layer(1, glass=True, **{"blend-mode": "multiply"})], shadow=SHADOW, translucency=TRANS)])
    add("hidden", [group([layer(1, glass=True, hidden=True), layer(2, glass=True)], shadow=SHADOW, translucency=TRANS)])
    add("grpopacity", [group([layer(1, glass=True)], opacity=0.7, shadow=SHADOW, translucency=TRANS)])
    add("grpspec", [group([layer(1, glass=True)], specular=False, lighting="individual", shadow={"kind": "layer-color", "opacity": 0.3}, translucency={"enabled": False, "value": 0.2})])
    add("grpblur", [group([layer(1, glass=True)], **{"blur-material": 0.4}, shadow=SHADOW, translucency=TRANS)])
    add("fillauto", [group([layer(1, glass=True)], shadow=SHADOW, translucency=TRANS)], fill="automatic")
    add("fillgrad", [group([layer(1, glass=True)], shadow=SHADOW, translucency=TRANS)], fill={"automatic-gradient": "srgb:0.9,0.3,0.2,1.0"})
    add("fillsysdark", [group([layer(1, glass=True)], shadow=SHADOW, translucency=TRANS)], fill="system-dark")
    add("fillspec", [group([layer(1, glass=True)], shadow=SHADOW, translucency=TRANS)], **{"fill-specializations": [{"value": BLUE}, {"appearance": "dark", "value": {"solid": "srgb:0.1,0.1,0.1,1.0"}}, {"appearance": "tinted", "value": {"solid": "srgb:0.5,0.5,0.5,1.0"}}]})
    add("imgspec", [group([dict(layer(1, glass=True), **{"image-name-specializations": [{"value": "g1.png"}, {"appearance": "dark", "value": "g2.png"}]})], shadow=SHADOW, translucency=TRANS)])
    return c

def write(root, only=()):
    done = []
    for name, js in catalogues().items():
        if only and name not in only: continue
        d = os.path.join(root, name); a = os.path.join(d, "AppIcon.icon", "Assets"); os.makedirs(a, exist_ok=True); os.makedirs(os.path.join(d, "Assets.xcassets"), exist_ok=True)
        json.dump({"info": {"version": 1, "author": "xcode"}}, open(os.path.join(d, "Assets.xcassets", "Contents.json"), "w"))
        for i in (1, 2, 3): open(os.path.join(a, f"g{i}.png"), "wb").write(glyph(i))
        json.dump(js, open(os.path.join(d, "AppIcon.icon", "icon.json"), "w"), indent=2, sort_keys=True); done.append(name)
    return done

if __name__ == "__main__":
    if len(sys.argv) < 2: sys.exit(__doc__)
    print("\n".join(write(sys.argv[1], sys.argv[2:])))
