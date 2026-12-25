#!/usr/bin/env python3 -I
"""Summarise the actool texture set probes of apple-tools-oracle.yml (4.INIX-428). Standard library only.

  texture_actool_summary.py OUT.json DIR [DIR ...]     DIR is texture_oracle_extract.py output of a texture-probe or texture-trace run (the `actool/out/CASE-PLATFORM` or `out-PLATFORM` folders)
  texture_actool_summary.py --self-test
One entry per case and platform: whether actool wrote an Assets.car, its warnings (the unassigned-child warnings are counted), and for every texture rendition the graphics class, interpretation,
pixel format, mip count and the compression and pixel format of each mip level."""
import glob, json, os, re, sys, tempfile


def case(d):
    log = open(os.path.join(d, "actool.log"), errors="replace").read() if os.path.exists(os.path.join(d, "actool.log")) else ""
    warn = sorted({re.sub(r"^.*?X\.xcassets:?", "", l)[:200] for l in log.splitlines() if ("warning:" in l or "error:" in l) and "unassigned" not in l})
    r = {"car": os.path.exists(os.path.join(d, "Assets.car")), "unassigned_child_warnings": sum("unassigned" in l for l in log.splitlines()) // 3 or sum("unassigned" in l for l in log.splitlines()), "warnings": warn, "textures": []}
    try: info = json.load(open(os.path.join(d, "info.json")))
    except (OSError, ValueError): info = []
    for x in info:
        if x.get("AssetType") != "Texture Rendition": continue
        r["textures"].append({"graphics": x.get("Graphics"), "interpretation": x.get("Texture Interpretation"), "pixel_format": x.get("Texture Pixel Format"), "mips": x.get("MipMapCount"), "dimensions": x.get("Dimensions"),
                              "levels": [[m["Texture"]["PixelWidth"], m["Texture"]["PixelHeight"], m["Texture"]["Compression"], m["Texture"]["Texture Pixel Format"]] for m in x.get("MipLevels", [])]})
    return r


def summarise(dirs):
    out = {}
    for root in dirs:
        for d in sorted(glob.glob(os.path.join(root, "actool/out/*")) + glob.glob(os.path.join(root, "out-*"))):
            if os.path.isdir(d): out[os.path.basename(d)] = case(d)
    return out


def self_test():
    with tempfile.TemporaryDirectory() as t:
        d = os.path.join(t, "actool/out/m-x-iphoneos"); os.makedirs(d)
        open(d + "/actool.log", "w").write("/a/X.xcassets:./W.textureset: warning: bad key\n/a/X.xcassets:./W/[1]: warning: The mipmap set has an unassigned child.\n" * 3)
        open(d + "/Assets.car", "wb").close()
        json.dump([{"AssetType": "Image"}, {"AssetType": "Texture Rendition", "Graphics": "APPLE2", "MipMapCount": 1, "Texture Pixel Format": "ASTC 4x4 sRGB",
                    "MipLevels": [{"Texture": {"PixelWidth": 4, "PixelHeight": 4, "Compression": "lzfse", "Texture Pixel Format": "ASTC 4x4 sRGB"}}]}], open(d + "/info.json", "w"))
        s = summarise([t])["m-x-iphoneos"]
        assert s["car"] and s["textures"][0]["graphics"] == "APPLE2" and s["textures"][0]["levels"] == [[4, 4, "lzfse", "ASTC 4x4 sRGB"]] and s["warnings"] == ["./W.textureset: warning: bad key"], s
        assert s["unassigned_child_warnings"] == 1, s
    print("self-test ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: self_test()
    elif len(sys.argv) >= 3: json.dump(summarise(sys.argv[2:]), open(sys.argv[1], "w"), indent=1, sort_keys=True)
    else: sys.exit(__doc__)
