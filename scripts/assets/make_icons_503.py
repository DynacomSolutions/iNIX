#!/usr/bin/env python3
"""4.INIX-503: Icon Composer `.icon` probe bundles for the actool oracle (workflow actool-oracle.yml, scope icon503).
python3 make_icons_503.py write OUTDIR  ->  OUTDIR/<probe>/AppIcon.icon (icon.json and Assets/*.png|svg), one bundle per probe, each compiled alone.
python3 make_icons_503.py list          ->  probe names, one per line.
python3 make_icons_503.py dump CAR      ->  one JSON line per rendition: key, CSI header, TLVs, payload length and SHA-256 (payload hex when short); stdlib only, runs on the Mac.
Images are generated here, deterministically, so the probes need no binary files in the repository."""
import hashlib, json, os, struct, sys, zlib

def png(w, h, px, ctype=6):
    """px(x, y) -> tuple of the channels of the colour type (0 grey, 2 RGB, 4 grey+alpha, 6 RGBA)."""
    ch = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    raw = b"".join(b"\0" + b"".join(bytes(px(x, y)) for x in range(w)) for y in range(h))
    return b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, ctype, 0, 0, 0)) + ch(b"IDAT", zlib.compress(raw)) + ch(b"IEND", b"")

def disc(w, c):  # a coloured disc with a soft rim on a transparent ground
    def f(x, y):
        d = ((x - w / 2 + .5) ** 2 + (y - w / 2 + .5) ** 2) ** .5 / (w / 2)
        return (*c, 255 if d < .8 else max(0, int(255 * (1 - d) / .2)) if d < 1 else 0)
    return f

IMAGES = {
    "glyph.png": lambda: png(32, 32, lambda x, y: (255, 255, 255, 255) if 4 < x < 27 and 4 < y < 27 else (255, 255, 255, 0)),   # grey (white) square, RGBA type
    "disc.png": lambda: png(512, 512, disc(512, (230, 90, 40))),                                       # coloured, translucent
    "grey.png": lambda: png(256, 256, lambda x, y: (x * 255 // 255, 255 if (x // 32 + y // 32) % 2 else 90), 4),  # grey + alpha
    "rgb.png": lambda: png(300, 300, lambda x, y: (x * 255 // 299, y * 255 // 299, 128), 2),          # opaque RGB
    "full.png": lambda: png(1024, 1024, lambda x, y: (x * 255 // 1023, y * 255 // 1023, 200, 255)),   # opaque, canvas size
    "sq.png": lambda: png(512, 512, lambda x, y: (255, 255, 255, 255)),                                 # 4.INIX-509: an opaque white square, the layer of the render probes
    "sqred.png": lambda: png(512, 512, lambda x, y: (200, 30, 30, 255)),
    "ring.png": lambda: png(600, 600, lambda x, y: (255, 255, 255, 255 if 180 < ((x - 300) ** 2 + (y - 300) ** 2) ** .5 < 250 else 0)),
}
SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="400" height="400" viewBox="0 0 400 400"><circle cx="200" cy="200" r="150" fill="#e06030"/><rect x="150" y="150" width="100" height="100" fill="#ffffff"/></svg>'
BLUE, RED, GREEN = "srgb:0.11765,0.35294,0.62745,1.00000", "srgb:0.80000,0.10000,0.10000,1.00000", "display-p3:0.10000,0.70000,0.30000,1.00000"
def layer(img="glyph.png", name="glyph", **kw): return {"glass": True, "image-name": img, "name": name, **kw}
def group(*layers, **kw): return {"layers": list(layers) or [layer()], "shadow": {"kind": "neutral", "opacity": 0.5}, "translucency": {"enabled": True, "value": 0.5}, **kw}
def icon(fill=None, groups=None, **kw):
    d = {"groups": groups if groups is not None else [group()], "supported-platforms": {"circles": ["watchOS"], "squares": "shared"}, **kw}
    if fill is not None: d["fill"] = fill
    return d
solid = lambda c: {"solid": c}
def spec(appearance, value): return {"appearance": appearance, "value": value}

PROBES = {  # name: (icon.json, extra assets)
    "base": icon(solid(BLUE)),
    "fillonly-blue": icon(solid(BLUE), []), "fillonly-white": icon(solid("srgb:1.00000,1.00000,1.00000,1.00000"), []), "fillonly-black": icon(solid("srgb:0.00000,0.00000,0.00000,1.00000"), []),
    "fillonly-red": icon(solid(RED), []), "fillonly-p3": icon(solid(GREEN), []),
    "nofill": icon(), "fill-automatic": icon("automatic"), "fill-system-light": icon("system-light"), "fill-system-dark": icon("system-dark"),
    "fill-autograd": icon({"automatic-gradient": BLUE}), "fill-lingrad": icon({"linear-gradient": [BLUE, RED]}),
    "fill-lingrad-orient": icon({"linear-gradient": [BLUE, RED], "orientation": {"start": {"x": 0, "y": 0}, "stop": {"x": 1, "y": 1}}}),
    "fill-spec-dark": icon(solid(BLUE), fill_specializations=None), "fill-spec-tinted": icon(solid(BLUE)), "fill-spec-both": icon(solid(BLUE)), "fill-spec-dark-grad": icon(solid(BLUE)),
    "glass-off": icon(solid(BLUE), [group(layer(glass=False))]),
    "shadow-none": icon(solid(BLUE), [group(shadow={"kind": "none", "opacity": 0.5})]), "shadow-layercolor": icon(solid(BLUE), [group(shadow={"kind": "layer-color", "opacity": 0.8})]),
    "shadow-missing": icon(solid(BLUE), [{"layers": [layer()]}]),
    "transl-off": icon(solid(BLUE), [group(translucency={"enabled": False, "value": 0.5})]), "transl-90": icon(solid(BLUE), [group(translucency={"enabled": True, "value": 0.9})]),
    "lighting-individual": icon(solid(BLUE), [group(lighting="individual")]), "lighting-combined": icon(solid(BLUE), [group(lighting="combined")]),
    "specular-off": icon(solid(BLUE), [group(specular=False)]), "blur": icon(solid(BLUE), [group(**{"blur-material": 0.5})]),
    "two-layers": icon(solid(BLUE), [group(layer(), layer("disc.png", "disc"))]), "two-groups": icon(solid(BLUE), [group(layer()), group(layer("disc.png", "disc"))]),
    "three-groups": icon(solid(BLUE), [group(layer()), group(layer("disc.png", "disc")), group(layer("ring.png", "ring"))]),
    "same-image-twice": icon(solid(BLUE), [group(layer(), layer(name="glyph2"))]),
    "layer-opacity": icon(solid(BLUE), [group(layer(opacity=0.5))]), "group-opacity": icon(solid(BLUE), [group(opacity=0.5)]),
    "layer-hidden": icon(solid(BLUE), [group(layer(hidden=True), layer("disc.png", "disc"))]), "group-hidden": icon(solid(BLUE), [group(hidden=True), group(layer("disc.png", "disc"))]),
    "layer-blend": icon(solid(BLUE), [group(layer("disc.png", "disc", **{"blend-mode": "multiply"}))]), "group-blend": icon(solid(BLUE), [group(**{"blend-mode": "multiply"})]),
    "layer-scale2": icon(solid(BLUE), [group(layer(position={"scale": 2, "translation-in-points": [0, 0]}))]),
    "layer-translate": icon(solid(BLUE), [group(layer(position={"scale": 1, "translation-in-points": [50, -30]}))]),
    "group-translate": icon(solid(BLUE), [group(position={"scale": 1, "translation-in-points": [50, -30]})]),
    "layer-fill": icon(solid(BLUE), [group(layer(fill=solid(RED)))]), "layer-fill-spec": icon(solid(BLUE), [group(layer(fill=solid(RED)))]),
    "img-disc": icon(solid(BLUE), [group(layer("disc.png", "disc"))]), "img-grey": icon(solid(BLUE), [group(layer("grey.png", "grey"))]), "img-rgb": icon(solid(BLUE), [group(layer("rgb.png", "rgb"))]),
    "img-full": icon(solid(BLUE), [group(layer("full.png", "full"))]), "img-ring": icon(solid(BLUE), [group(layer("ring.png", "ring"))]),
    "img-spec-dark": icon(solid(BLUE), [group(layer())]), "svg": icon(solid(BLUE), [group(layer("shape.svg", "shape"))]),
    "platform-squares-ios": icon(solid(BLUE), supported_platforms=None), "platform-circles-only": icon(solid(BLUE)),
    "layers-only-first-hidden-fill": icon(None, [group(layer("disc.png", "disc"))]),
}
BLENDS = ("normal", "multiply", "screen", "overlay", "darken", "lighten", "color-dodge", "color-burn", "soft-light", "hard-light", "difference", "exclusion", "plus-darker", "plus-lighter", "hue", "saturation", "color", "luminosity")
def build():  # note: `fill` is optional for the spec_icon probes above
    """Fills in the probes whose JSON needs a key with a dash that the helper keywords cannot spell."""
    P = {k: json.loads(json.dumps(v)) for k, v in PROBES.items()}
    P["fill-spec-dark"]["fill-specializations"] = [spec("dark", solid(RED))]
    P["fill-spec-tinted"]["fill-specializations"] = [spec("tinted", solid(RED))]
    P["fill-spec-both"]["fill-specializations"] = [spec("dark", solid(RED)), spec("tinted", solid(GREEN))]
    P["fill-spec-dark-grad"]["fill-specializations"] = [spec("dark", {"linear-gradient": [RED, BLUE]})]
    P["layer-fill-spec"]["groups"][0]["layers"][0]["fill-specializations"] = [spec("dark", solid(GREEN))]
    P["img-spec-dark"]["groups"][0]["layers"][0]["image-name-specializations"] = [spec("dark", "disc.png")]
    for k in ("fill-spec-dark", "fill-spec-tinted", "fill-spec-both", "fill-spec-dark-grad"): P[k].pop("fill_specializations", None)
    P["platform-squares-ios"]["supported-platforms"] = {"squares": ["iOS"]}; P["platform-squares-ios"].pop("supported_platforms", None)
    P["platform-circles-only"]["supported-platforms"] = {"circles": ["watchOS"]}
    for b in BLENDS: P[f"blend-{b}"] = icon(solid(BLUE), [group(layer("disc.png", "disc", **{"blend-mode": b}))])
    P["gblend-screen"] = icon(solid(BLUE), [group(**{"blend-mode": "screen"})])
    P["group-scale2"] = icon(solid(BLUE), [group(position={"scale": 2, "translation-in-points": [0, 0]})])
    P["group-and-layer-translate"] = icon(solid(BLUE), [group(layer(position={"scale": 1, "translation-in-points": [20, 10]}), position={"scale": 1, "translation-in-points": [50, -30]})])
    P["layer-scale-half-translate"] = icon(solid(BLUE), [group(layer("disc.png", "disc", position={"scale": 0.5, "translation-in-points": [-100, 40]}))])
    P["transl-missing"] = icon(solid(BLUE), [{"layers": [layer()], "shadow": {"kind": "neutral", "opacity": 0.5}}])
    P["groups-empty-layers"] = icon(solid(BLUE), [{"layers": []}])
    P["layer-opacity-hidden-group"] = icon(solid(BLUE), [group(layer(opacity=0.25), hidden=True)])
    P["layer-glass-spec"] = icon(solid(BLUE), [group(layer())]); P["layer-glass-spec"]["groups"][0]["layers"][0]["glass-specializations"] = [spec("dark", False)]
    P["layer-opacity-spec"] = icon(solid(BLUE), [group(layer())]); P["layer-opacity-spec"]["groups"][0]["layers"][0]["opacity-specializations"] = [spec("dark", 0.3)]
    P["fill-spec-b"] = icon(solid(BLUE)); P["fill-spec-b"]["fill-specializations"] = [{"appearance": "dark", "idiom": "square", "value": solid(RED)}]
    P["fill-spec-c"] = icon(solid(BLUE)); P["fill-spec-c"]["fill-specializations"] = [{"value": solid(RED)}, {"appearance": "dark", "value": solid(GREEN)}]
    P["fill-spec-d"] = icon(solid(BLUE)); P["fill-spec-d"]["fill-specializations"] = [{"appearance": "dark", "value": "srgb:0.80000,0.10000,0.10000,1.00000"}]
    P["fill-spec-e"] = icon(solid(BLUE)); P["fill-spec-e"]["fill-specializations"] = [{"appearance": "tinted", "value": "automatic"}, {"appearance": "dark", "value": "system-light"}]
    P["fill-gray"] = icon(solid("gray:0.50000,1.00000")); P["fill-extgray"] = icon(solid("extended-gray:0.50000,1.00000")); P["fill-extsrgb"] = icon(solid("extended-srgb:0.20000,0.40000,0.60000,1.00000"))
    P["fill-alpha"] = icon(solid("srgb:0.11765,0.35294,0.62745,0.50000")); P["fill-cmyk-like"] = icon(solid("srgb:1.00000,0.00000,0.00000,1.00000"))
    P["fill-lingrad-3"] = icon({"linear-gradient": [BLUE, RED, GREEN]}); P["fill-lingrad-1"] = icon({"linear-gradient": [BLUE]})
    P["fill-lingrad-same"] = icon({"linear-gradient": [BLUE, BLUE]}); P["fill-lingrad-sys"] = icon({"linear-gradient": ["srgb:0.19200,0.19200,0.19200,1.00000", "srgb:0.07800,0.07800,0.07800,1.00000"]})
    for k, v in (("base", {}), ("glassoff", {"glass": False}), ("shadownone", {"shadow": {"kind": "none", "opacity": 0.5}}), ("shadowlayer", {"shadow": {"kind": "layer-color", "opacity": 0.5}}), ("transloff", {"translucency": {"enabled": False, "value": 0.5}}),
                 ("transl1", {"translucency": {"enabled": True, "value": 1.0}}), ("speculoff", {"specular": False}), ("opacity5", {"opacity": 0.5}), ("combined", {"lighting": "combined"})):
        gk = {a: b for a, b in v.items() if a not in ("glass", "opacity")}; lk = {a: b for a, b in v.items() if a in ("glass", "opacity")}
        P["sq-" + k] = icon(solid(BLUE), [group(layer("sq.png", "sq", **lk), **gk)])  # 4.INIX-509: one effect at a time on a white square
    P["sq-red"] = icon(solid(BLUE), [group(layer("sqred.png", "sqred"))]); P["sq-whitefill"] = icon(solid("srgb:1.00000,1.00000,1.00000,1.00000"), [group(layer("sq.png", "sq"))]); P["sq-blackfill"] = icon(solid("srgb:0.00000,0.00000,0.00000,1.00000"), [group(layer("sq.png", "sq"))])
    for g in (32, 64, 96, 128, 160, 192, 224): P[f"fillonly-g{g:03d}"] = icon(solid("srgb:%.5f,%.5f,%.5f,1.00000" % ((g / 255,) * 3)), [])  # 4.INIX-509: grey levels of the layerless light render (the rim is a per-pixel tone curve of the fill)
    # 4.INIX-509: specialisation schema variants; the real Icon Composer files hold the default inside the list (an element without `appearance`), not next to it
    def spec_icon(**kw):
        d = icon(None, [group(layer())]); d.pop("fill", None); d.update(kw); return d
    L0 = lambda j: j["groups"][0]["layers"][0]
    P["sp-fill-nobase"] = spec_icon(**{"fill-specializations": [{"value": solid(BLUE)}, {"appearance": "dark", "value": solid(RED)}]})
    P["sp-fill-ios"] = spec_icon(**{"fill-specializations": [{"value": solid(BLUE)}, {"appearance": "dark", "idiom": "iOS", "value": solid(RED)}]})
    P["sp-fill-tinted"] = spec_icon(**{"fill-specializations": [{"value": solid(BLUE)}, {"appearance": "tinted", "value": solid(RED)}, {"appearance": "dark", "value": solid(GREEN)}]})
    P["sp-fill-light"] = spec_icon(**{"fill-specializations": [{"value": solid(BLUE)}, {"appearance": "light", "value": solid(RED)}]})
    P["sp-fill-square"] = spec_icon(**{"fill-specializations": [{"value": solid(BLUE)}, {"idiom": "square", "value": solid(RED)}]})
    P["sp-fill-sys"] = spec_icon(**{"fill-specializations": [{"value": "automatic"}, {"appearance": "dark", "value": solid(RED)}]})
    for k, key, vals in (("image", "image-name-specializations", ("glyph.png", "disc.png")), ("opacity", "opacity-specializations", (1.0, 0.3)), ("hidden", "hidden-specializations", (False, True)),
                         ("glass", "glass-specializations", (True, False)), ("blend", "blend-mode-specializations", ("normal", "multiply"))):
        d = spec_icon(fill=solid(BLUE)); l = L0(d); l.pop({"image": "image-name", "opacity": "opacity", "hidden": "hidden", "glass": "glass", "blend": "blend-mode"}[k], None)
        l[key] = [{"value": vals[0]}, {"appearance": "dark", "value": vals[1]}]; P["sp-layer-" + k] = d
    for k, key, vals in (("specular", "specular-specializations", (True, False)), ("shadow", "shadow-specializations", ({"kind": "neutral", "opacity": 0.5}, {"kind": "none", "opacity": 0.5})),
                         ("translucency", "translucency-specializations", ({"enabled": True, "value": 0.5}, {"enabled": False, "value": 0.5})), ("lighting", "lighting-specializations", ("individual", "combined"))):
        d = spec_icon(fill=solid(BLUE)); g = d["groups"][0]; g.pop(k, None); g[key] = [{"value": vals[0]}, {"appearance": "dark", "value": vals[1]}]; P["sp-group-" + k] = d
    d = spec_icon(fill=solid(BLUE)); l = L0(d); l.pop("opacity", None); l["opacity-specializations"] = [{"value": 0.9}, {"appearance": "light", "value": 0.2}, {"appearance": "dark", "value": 0.3}, {"appearance": "tinted", "value": 0.4}]; P["sp-layer-opacity-all"] = d
    d = spec_icon(fill=solid(BLUE)); g = d["groups"][0]; g["translucency-specializations"] = [{"value": {"enabled": True, "value": 0.9}}, {"appearance": "light", "value": {"enabled": True, "value": 0.2}}, {"appearance": "dark", "value": {"enabled": True, "value": 0.3}}, {"appearance": "tinted", "value": {"enabled": True, "value": 0.4}}]; P["sp-group-translucency-all"] = d
    d = spec_icon(fill=solid(BLUE)); g = d["groups"][0]; g["shadow"] = {"kind": "neutral", "opacity": 0.5}; g["shadow-specializations"] = [{"value": {"kind": "neutral", "opacity": 0.5}}, {"idiom": "square", "value": {"kind": "none", "opacity": 0.5}}, {"appearance": "dark", "idiom": "iOS", "value": {"kind": "layer-color", "opacity": 0.7}}]; P["sp-group-shadow-idiom"] = d
    P["layer-glass-missing"] = icon(solid(BLUE), [group({"image-name": "glyph.png", "name": "glyph"})])
    P["group-names"] = icon(solid(BLUE), [group(layer(), name="First"), group(layer("disc.png", "disc"), name="Second")])
    P["layer-no-name"] = icon(solid(BLUE), [group({"glass": True, "image-name": "glyph.png"})])
    P["image-in-subdir-name"] = icon(solid(BLUE), [group(layer("disc.png", "disc layer"))])
    return P

def write(out):
    fx = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "examples", "asset-fixtures", "icon", "AppIcon.icon")  # 4.INIX-509: the 4.INIX-018 fixture bundle as probe `fixture`
    if os.path.isdir(fx):
        import shutil; shutil.copytree(fx, os.path.join(out, "fixture", "AppIcon.icon"))
    for name, j in build().items():
        d = os.path.join(out, name, "AppIcon.icon"); os.makedirs(os.path.join(d, "Assets"))
        json.dump(j, open(os.path.join(d, "icon.json"), "w"), indent=2, sort_keys=True)
        used = {l["image-name"] for g in j["groups"] for l in g["layers"] if "image-name" in l} | {s["value"] for g in j["groups"] for l in g["layers"] for s in l.get("image-name-specializations", [])}
        for n in used:
            open(os.path.join(d, "Assets", n), "wb").write(SVG.encode() if n.endswith(".svg") else IMAGES[n]())

def dump(path):
    import car
    data = open(path, "rb").read(); b = car.Bom(data); kf = b.block(b.vars["KEYFORMAT"]); n, = struct.unpack("<I", kf[8:12])
    hdr = b.block(b.vars["CARHEADER"]); print(json.dumps({"carheader": hdr.hex(), "keyformat": kf.hex(), "size": len(data)}))
    for k, v in b.tree("FACETKEYS"): print(json.dumps({"facet": b.block(k).decode("latin1"), "value": b.block(v).hex()}))
    for k, v in b.tree("RENDITIONS"):
        key, c = b.block(k), b.block(v); tl, = struct.unpack("<I", c[168:172]); d = c[184 + tl:]
        print(json.dumps({"key": key.hex(), "csi": c[:184].hex(), "tlv": c[184:184 + tl].hex(), "len": len(d), "sha256": hashlib.sha256(d).hexdigest(), "data": d.hex() if len(d) <= 2048 or (c[40:49] == b"image.png" and len(d) <= 300000) else None}))  # 4.INIX-509: the layer images are kept for the colour deepmap2 form

if __name__ == "__main__":
    if sys.argv[1:2] == ["write"] and len(sys.argv) == 3 and not os.path.exists(sys.argv[2]): write(sys.argv[2])
    elif sys.argv[1:2] == ["list"]: print("\n".join(build()))
    elif sys.argv[1:2] == ["dump"] and len(sys.argv) == 3: sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); dump(sys.argv[2])
    else: sys.exit(__doc__)
