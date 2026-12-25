#!/usr/bin/env python3
"""Linux texture set writer (texturecar.py) against the Assets.car files of actool for the 60 probe catalogues of apple-tools-oracle.yml mode texture-probe (4.INIX-528; both modes 11.INIX-599).

  compare_texture_probe_528.py [--xcode 26|27] [--json FILE]    needs numpy (INIX_PYDEPS as for texturecar.py); exit 1 when a catalogue differs, is refused or is not written

Oracle: docs/research/artifacts/inix-528/oracle-xcode27/probe for Xcode 27.0 (actool 25098, the default), .../oracle/probe for Xcode 26.0 (Contents.json of every catalogue, the cars, actool/half.png as sips wrote it); the images are the fixtures of examples/texture-fixtures.
Per catalogue: 'equal' (BOM blocks except the header, rendition keys, every rendition header, framing and pixel byte equal), 'refused' (the writer says why) or 'DIFFERS'.
All 60 (texture sets and the image set controls) are equal in both modes since 11.INIX-599; anything else is a failure."""
import json, os, shutil, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
XC = sys.argv[sys.argv.index("--xcode") + 1] if "--xcode" in sys.argv else "27"
assert XC in ("26", "27"), XC
os.environ["INIX_ACTOOL_XCODE"] = XC
import texturecar as T
ROOT = os.path.join(HERE, "..", "..")
ORA = os.path.join(ROOT, "docs/research/artifacts/inix-528", "oracle-xcode27" if XC == "27" else "oracle", "probe")
FX = os.path.join(ROOT, "examples/texture-fixtures")


def main(argv):
    if T.np is None:
        print("skip: numpy missing"); return 0
    res, rows = {}, {}
    with tempfile.TemporaryDirectory() as w:
        shutil.copytree(f"{ORA}/actool/in", f"{w}/in")
        for dp, _, _ in os.walk(f"{w}/in"):
            if os.path.basename(dp).startswith("Wall."):
                for im in ("swatch.png", "odd.png"): shutil.copy(f"{FX}/{im}", dp)
                if not dp.endswith(".imageset"): shutil.copy(f"{ORA}/actool/half.png", dp)
        for d in sorted(os.listdir(f"{ORA}/actool/out")):
            car = f"{ORA}/actool/out/{d}/Assets.car"
            if not os.path.exists(car): continue
            cat, _, plat = d.rpartition("-")
            ora = open(car, "rb").read()
            try: mine, _ = T.compile_catalogues([f"{w}/in/{cat}/X.xcassets"], "17.0", plat)
            except T.CarError as e: res[d] = "refused"; rows[d] = str(e).replace(w, "")[:160]; continue
            r = T.compare_cars(mine, ora); n = r["rgba"] + r["astc"]
            ok = r["whole_equal"] or r["blocks_equal"] and r["keys_equal"] and r["hdr_equal"] == n and r["framing_equal"] == n and r["meta_equal"] == r["renditions"] - n and r["rgba_colour_differ"] == 0
            res[d] = "equal" if ok else "DIFFERS"
            if not ok: rows[d] = {k: r[k] for k in ("blocks_equal", "keys_equal", "renditions", "rgba_colour_differ")}
    counts = {k: sum(v == k for v in res.values()) for k in sorted(set(res.values()))}
    print(f"Xcode {XC}.0:", counts)
    for d, v in rows.items(): print("  ", d, res[d], v)
    if "--json" in argv: json.dump({"xcode": XC, "counts": counts, "results": res, "notes": rows}, open(argv[argv.index("--json") + 1], "w"), indent=1)
    return 1 if counts.get("equal", 0) != 60 else 0  # all 60 probe cars, both modes (11.INIX-599)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
