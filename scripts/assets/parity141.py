#!/usr/bin/env python3
"""Compare the Linux watchOS Assets.car writer with actool 24127 (Xcode 26.0) output (4.INIX-141).

  parity141.py --fixtures examples/asset-fixtures --oracle examples/asset-oracle --work DIR --out parity.json
For each case it compiles the fixture with watchcar.py (the command line the INIX-078 stand-in uses), reads both cars with car.py and records:
rendition keys equal, keys + layout + pixel format equal, the layouts that differ, the partial Info.plist equal, byte identity, and sizes.
Atlas packing (4.INIX-184): atlas_equal compares every atlas member (layout 1003) and every ZZZZPackedAsset sheet (layout 1004) byte for byte except the pixel payload and its length,
that is the key, the sheet size, the member rectangles and the atlas keys they carry. The payloads differ only in the compressor's choices (same deepmap2 and FSE formats since 4.INIX-234); the decoded sheets
are compared with actool's by selftest_atlas.py (docs/research/inix-234-deepmap2-fse.md)."""
import argparse, json, os, plistlib, re, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import car

# case id: (catalogue, oracle directory, watchcar options). The oracle cars come from the actool-oracle.yml runs 39031122519 (018) and 39044309732 (141).
CASES = {
    "legacy-partial": ("watchos-icons.xcassets", "w141-icon-partial", ["--app-icon", "AppIcon-Legacy-Partial"]),
    "legacy-full": ("watchos-icons.xcassets", "w141-icon-full", ["--app-icon", "AppIcon-Legacy-Full"]),
    "single-size-with-image": ("watchos.xcassets", "watchos-whole", ["--app-icon", "AppIcon"]),
    "complication-circular": ("watchos-icons.xcassets", "w141-comp-circular", ["--complication", "Complication-Circular"]),
    "complication-eight-families": ("watchos.xcassets", "w141-whole-watchos", ["--app-icon", "AppIcon", "--complication", "Complication"]),
    "icon-and-complication": ("watchos-icons.xcassets", "w141-whole-full", ["--app-icon", "AppIcon-Legacy-Full", "--complication", "Complication-Circular"]),
}

def atlas_parts(data):
    """{rendition key: CSI without its payload length and payload} for the atlas members (layout 1003) and the sheets (layout 1004)."""
    b, out = car.Bom(data), {}
    for k, v in b.tree("RENDITIONS"):
        c = b.block(v)
        if int.from_bytes(c[36:38], "little") in (1003, 1004): out[b.block(k)] = c[:180] + c[184:184 + int.from_bytes(c[168:172], "little")]
    return out

def main():
    ap = argparse.ArgumentParser()
    for n in ("fixtures", "oracle", "work", "out"): ap.add_argument("--" + n, required=True)
    a = ap.parse_args(); out = {}
    for n in ("work", "out"):  # INIX-654: the manifest argv run by hand kept "{tmp}" literally and wrote {tmp}/parity141* into the checkout
        if re.search(r"\{\w+\}", getattr(a, n)):
            ap.error(f"--{n} {getattr(a, n)} holds an unexpanded runner placeholder; run the cell with scripts/runner/run.py run --only ID, or give a real path")
    for cid, (cat, orc, opts) in CASES.items():
        w = os.path.join(a.work, cid); os.makedirs(w, exist_ok=True)
        subprocess.run([sys.executable, "-I", os.path.join(HERE, "watchcar.py"), os.path.join(a.fixtures, cat), "--compile", w, "--platform", "watchos", "--minimum-deployment-target", "10.0",
                        "--output-partial-info-plist", w + ".plist", *opts], check=True)
        mine_b = open(os.path.join(w, "Assets.car"), "rb").read(); ref_b = open(os.path.join(a.oracle, orc, "car", "Assets.car"), "rb").read()
        mine, ref = car.parse(mine_b), car.parse(ref_b)
        plist = os.path.join(a.oracle, orc, "partial.plist")
        keys, deep = car.compare(mine, ref, False), car.compare(mine, ref, True)
        am, ar = atlas_parts(mine_b), atlas_parts(ref_b)
        out[cid] = {"oracle": orc, "atlas_renditions": len(ar), "atlas_equal": am == ar, "keyformat_equal": mine["keyformat"] == ref["keyformat"], "oracle_renditions": len(ref["renditions"]), "renditions": len(mine["renditions"]), "facets_equal": mine["facets"] == ref["facets"],
                    "appearances_equal": mine["appearances"] == ref["appearances"], "keys_equal": keys["identical"], "keys_layout_pixel_equal": deep["identical"],
                    "layout_differences": sorted({f"{json.loads(x)[2]} (ours) vs {json.loads(y)[2]} (actool)" for x, y in zip(deep["only_a"], deep["only_b"])}) if not deep["identical"] else [],
                    "partial_plist_equal": plistlib.load(open(w + ".plist", "rb")) == plistlib.load(open(plist, "rb")) if os.path.exists(plist) else None,
                    "byte_identical": mine_b == ref_b, "bytes": len(mine_b), "oracle_bytes": len(ref_b)}
    json.dump(out, open(a.out, "w"), indent=1, sort_keys=True); open(a.out, "a").write("\n")
    bad = [k for k, v in out.items() if not (v["keys_equal"] and v["keyformat_equal"] and v["facets_equal"] and v["appearances_equal"] and v["atlas_equal"] and v["partial_plist_equal"] is not False)]
    print(json.dumps({k: {x: v[x] for x in ("keys_equal", "keys_layout_pixel_equal", "atlas_equal", "atlas_renditions", "byte_identical")} for k, v in out.items()}, indent=1)); sys.exit(1 if bad else 0)

if __name__ == "__main__": main()
