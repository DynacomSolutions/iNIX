#!/usr/bin/env python3
"""Read the Apple-side run of 7.INIX-237 (workflow actool-oracle.yml, scope payload234, steps `assetutil` and `CoreUI textures`) and compare it with the cars (7.INIX-237):
  python3 -I scripts/assets/compare_coreui_237.py RUN.log [--out result.json]
For the car written on Linux (docs/research/artifacts/inix-237/visionos-lab-textures.car) and the actool car it was measured against (examples/asset-oracle/v149-lab) it checks
  * assetutil --info lists the same six `Texture Rendition` items (dimensions, pixel format, interpretation, mip levels, row bytes) as for the actool car, apart from digests and sizes;
  * CoreUI's rendition for every layer and dimension1 (scripts/assets/coreui_texture.m) is a `_CUIThemeTextureImageRendition` of type 1008 and its `srcData` is the very rendition
    bytes of the car (length and SHA-256), so CoreUI read what the car holds.
Exit status 1 when any of that fails. The log is the text of the workflow run (`gh run view ID --log` lines are fine)."""
import gzip, hashlib, json, os, re, struct, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import car
ROOT = os.path.join(HERE, "..", "..")
CARS = ("docs/research/artifacts/inix-237/visionos-lab-textures.car", "examples/asset-oracle/v149-lab/car/Assets.car")

def sections(log, kind):
    out, cur = {}, None
    for line in log.splitlines():
        line = re.sub(r"^[^\t]*\t[^\t]*\t\S+ ", "", line).rstrip()
        m = re.search(rf"=====BEGIN {kind} (.+?)=====", line)
        if m: cur = out.setdefault(m.group(1), []) if "%" not in m.group(1) else None; continue
        if f"=====END {kind}" in line: cur = None; continue
        if cur is not None: cur.append(line)
    return out

def texture_items(items):
    keep = lambda o: {k: (keep(v) if isinstance(v, (dict, list)) else v) for k, v in o.items() if k not in ("SHA1Digest", "SizeOnDisk")} if isinstance(o, dict) else [keep(v) if isinstance(v, (dict, list)) else v for v in o]
    return sorted(json.dumps(keep(x), sort_keys=True) for x in items if x.get("AssetType") == "Texture Rendition")

def renditions_1008(path):
    """{(identifier, dimension1): rendition bytes}"""
    b = car.Bom(open(os.path.join(ROOT, path), "rb").read()); out = {}
    for k, v in b.tree("RENDITIONS"):
        key = b.block(k); c = b.block(v)
        if struct.unpack("<H", c[36:38])[0] == 1008: out[struct.unpack("<H", key[12:14])[0], struct.unpack("<H", key[10:12])[0]] = c
    return out

def main():
    log = (gzip.open(sys.argv[1], "rt", errors="replace") if sys.argv[1].endswith(".gz") else open(sys.argv[1], errors="replace")).read(); res = {}; bad = 0
    util = sections(log, "assetutil"); tex = sections(log, "texture")
    ours = json.loads("\n".join(util[CARS[0]])); ref = json.load(open(os.path.join(ROOT, "examples/asset-oracle/v149-lab/assetutil.json")))
    same = texture_items(ours) == texture_items(ref)
    res["assetutil"] = {"items": len(ours), "texture_items": len(texture_items(ours)), "texture_items_equal_to_actool_car": same, "actool_car_items": len(ref)}
    bad += not same or len(texture_items(ours)) != 6
    for path in CARS:
        want = renditions_1008(path); seen = {}
        for l in tex.get(path, []):
            m = re.match(r"R (\d+)/(\d+) (\S+)", l)
            if m: seen[int(m.group(1)), int(m.group(2))] = {"class": m.group(3)}
            m = re.match(r"V (\d+)/(\d+) (type|pixelFormat) = (\d+)$", l)
            if m and (int(m.group(1)), int(m.group(2))) in seen: seen[int(m.group(1)), int(m.group(2))][m.group(3)] = int(m.group(4))
            m = re.match(r"V (\d+)/(\d+) srcData = NSData (\d+) ([0-9a-f]{64})$", l)
            if m and (int(m.group(1)), int(m.group(2))) in seen: seen[int(m.group(1)), int(m.group(2))]["srcData"] = (int(m.group(3)), m.group(4))
        rows = []
        for key, c in sorted(want.items()):
            s = seen.get(key, {}); ok = s.get("class") == "_CUIThemeTextureImageRendition" and s.get("type") == 1008 and s.get("srcData") == (len(c), hashlib.sha256(c).hexdigest())
            rows.append({"identifier": key[0], "dimension1": key[1], "coreui_class": s.get("class"), "type": s.get("type"), "pixel_format_word": s.get("pixelFormat"), "srcData_is_the_rendition": ok}); bad += not ok
        errs = [l for l in tex.get(path, []) if l.startswith("E ")]; bad += len(errs)
        res[path] = {"renditions": rows, "coreui_errors": errs}
        print(f"{path}: {sum(r['srcData_is_the_rendition'] for r in rows)} of {len(rows)} texture renditions read by CoreUI, {len(errs)} errors")
    print("assetutil texture items equal to the actool car:", same)
    if "--out" in sys.argv: json.dump(res, open(sys.argv[sys.argv.index("--out") + 1], "w"), indent=1, sort_keys=True)
    return 1 if bad else 0

if __name__ == "__main__": sys.exit(main())
