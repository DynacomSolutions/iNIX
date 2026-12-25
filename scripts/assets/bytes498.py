#!/usr/bin/env python3
"""4.INIX-498: how many renditions and cars the Linux writers reproduce byte for byte, in either output mode.
Usage: bytes498.py [--xcode 26|27] [--out FILE.json]   (writes JSON, prints one line per case)
Each case compiles a committed fixture with watchcar.py, tvcar.py or visioncar.py and compares the car with the oracle run of the same mode (examples/asset-oracle, examples/asset-oracle-xcode27):
the whole car, every BOM variable block, and every rendition (CSI blob) by rendition key. Payload bytes of renditions differ where the stand-in's compressor differs from Apple's."""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import car, watchcar as W, tvcar, visioncar

ROOT = os.path.join(HERE, "..", ".."); FX = os.path.join(ROOT, "examples", "asset-fixtures")
CASES = [  # id: (module, oracle run, compile arguments)
    ("watch-complication-circular", "w", "w141-comp-circular", ("watchos-icons.xcassets", dict(comp="Complication-Circular"))),
    ("watch-eight-families", "w", "w141-whole-watchos", ("watchos.xcassets", dict(app_icon="AppIcon", comp="Complication"))),
    ("watch-single-size-icon", "w", "watchos-whole", ("watchos.xcassets", dict(app_icon="AppIcon"))),
    ("watch-legacy-partial", "w", "w141-icon-partial", ("watchos-icons.xcassets", dict(app_icon="AppIcon-Legacy-Partial"))),
    ("watch-legacy-full", "w", "w141-icon-full", ("watchos-icons.xcassets", dict(app_icon="AppIcon-Legacy-Full"))),
    ("watch-icon-and-complication", "w", "w141-whole-full", ("watchos-icons.xcassets", dict(app_icon="AppIcon-Legacy-Full", comp="Complication-Circular"))),
    ("tvos-whole", "t", "tvos-whole", None),
    ("visionos-two-layer-icon", "v", "v149-two", ("examples/asset-fixtures-vision/two.xcassets", "AppIcon")),
    ("visionos-three-layer-icon", "v", "v149-lab", ("examples/visionos-lab/Assets.xcassets", "AppIcon")),
]

def blobs(data):
    b = car.Bom(data); return b, {b.block(k): b.block(v) for k, v in b.tree("RENDITIONS")}

def compile_case(kind, arg):
    if kind == "w": return W.compile_catalogues([os.path.join(FX, arg[0])], **arg[1])[0]
    if kind == "t": return tvcar.compile_catalogues([os.path.join(FX, "tvos.xcassets")], "17.0", "App Icon & Top Shelf Image")[0]
    return visioncar.compile_catalogues([os.path.join(ROOT, arg[0])], "1.0", arg[1])[0]

def run():
    out = {}; root = W.oracle_root(ROOT)
    for cid, kind, orc, arg in CASES:
        ref = open(os.path.join(root, orc, "car", "Assets.car"), "rb").read(); mine = compile_case(kind, arg)
        bm, rm = blobs(mine); br, rr = blobs(ref)
        same = [k for k in rm if k in rr and rm[k] == rr[k]]; diff = sorted((rr[k][40:56].split(b"\0")[0].decode("latin1"), int.from_bytes(rr[k][36:38], "little"), len(rm.get(k, b"")), len(rr[k])) for k in rr if k not in same)
        var = {v: bm.block(bm.vars[v]) == br.block(br.vars[v]) for v in br.vars if v in bm.vars and v != "RENDITIONS"}
        out[cid] = {"oracle": orc, "car_byte_equal": mine == ref, "bytes": [len(mine), len(ref)], "renditions": len(rr), "renditions_byte_equal": len(same), "renditions_differing": [{"name": n, "layout": l, "ours": a, "apple": b} for n, l, a, b in diff],
                    "variables_byte_equal": sorted(v for v, e in var.items() if e), "variables_differing": sorted(v for v, e in var.items() if not e), "key_sets_equal": set(rm) == set(rr)}
    return out

if __name__ == "__main__":
    a = sys.argv[1:]
    if "--xcode" in a: W.set_xcode(a[a.index("--xcode") + 1])
    res = run(); tot = lambda f: sum(f(v) for v in res.values())
    for k, v in res.items(): print(f"{k}: car {'EQUAL' if v['car_byte_equal'] else 'differs'} ({v['bytes'][0]} vs {v['bytes'][1]}), renditions {v['renditions_byte_equal']}/{v['renditions']}, variables differing {v['variables_differing']}")
    print(f"mode {W.XCODE}: cars byte-equal {tot(lambda v: v['car_byte_equal'])}/{len(res)}, renditions byte-equal {tot(lambda v: v['renditions_byte_equal'])}/{tot(lambda v: v['renditions'])}")
    if "--out" in a: json.dump({"xcode": W.XCODE, "cases": res}, open(a[a.index("--out") + 1], "w"), indent=1, sort_keys=True); open(a[a.index("--out") + 1], "a").write("\n")
