#!/usr/bin/env python3
"""Evidence for 7.INIX-237: the Linux texture renditions against the actool cars of the probe catalogues (scripts/assets/make_oracle_237.py).
  python3 -I scripts/assets/make_evidence_237.py OUT.json CAR_NAME=PATH...        CAR_NAME is the catalogue name (t1, t2, ...), PATH the actool Assets.car (workflow scope texture237)
  python3 -I scripts/assets/make_evidence_237.py OUT.json --oracle                 the v149 cars committed under examples/asset-oracle
For every layer (Front, Middle, Back) of every car it decodes the two texture renditions, computes ours from the layer's alpha plane (vtexture.py) and records: SHA-256 of both, whether the distance fields
are bit for bit equal, and for the normals the share of differing bytes, the share differing by more than one and the largest difference. Runs in about ten seconds per layer."""
import array, hashlib, json, os, struct, sys
from concurrent.futures import ProcessPoolExecutor
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import car, make_oracle_237 as M, vtexture as T, visioncar, watchcar
ROOT = os.path.join(HERE, "..", "..")
LAYERS = ("Front", "Middle", "Back")

def actool_textures(path):
    b = car.Bom(open(path, "rb").read()); out = {}
    for k, v in b.tree("RENDITIONS"):
        key = b.block(k); c = b.block(v)
        if struct.unpack("<H", c[36:38])[0] == 1008: out[struct.unpack("<H", key[12:14])[0], struct.unpack("<H", key[10:12])[0]] = visioncar._decode(c)
    return out

def one(job):
    name, path, alpha = job
    tx = actool_textures(path); ident = watchcar.name_hash(f"AppIcon/{name[1]}/Content"); ref = tx[ident, 1], tx[ident, 2]
    sdf = T.distance_field(alpha); mine = T.sdf_bytes(sdf), T.normal_field(sdf)
    d = [abs(a - b) for a, b in zip(array.array("b", mine[1]), array.array("b", ref[1])) if a != b]
    return {"catalogue": name[0], "layer": name[1], "alpha_sha256": hashlib.sha256(alpha).hexdigest(), "actool_sdf_sha256": hashlib.sha256(ref[0]).hexdigest(), "sdf_equal": mine[0] == ref[0],
            "actool_normals_sha256": hashlib.sha256(ref[1]).hexdigest(), "linux_normals_sha256": hashlib.sha256(mine[1]).hexdigest(), "normals_equal": mine[1] == ref[1],
            "normal_bytes_differing": len(d), "normal_bytes_differing_by_more_than_one": sum(1 for x in d if x > 1), "normal_max_difference": max(d, default=0), "normal_bytes": len(ref[1])}

def main(argv):
    out, args = argv[0], argv[1:]; jobs = []
    if args == ["--oracle"]:  # the lab icon has Front, Middle and Back, the two-layer icon Front and Back
        for ora, cat, layers in (("v149-lab", "examples/visionos-lab/Assets.xcassets", LAYERS), ("v149-two", "examples/asset-fixtures-vision/two.xcassets", ("Front", "Back"))):
            for layer in layers:
                lp = os.path.join(ROOT, cat, "AppIcon.solidimagestack", layer + ".solidimagestacklayer", "Content.imageset", "layer.png")
                jobs.append(((ora, layer), os.path.join(ROOT, "examples/asset-oracle", ora, "car", "Assets.car"), bytes(watchcar.png_decode(open(lp, "rb").read())[2][3::4])))
    else:
        for a in args:
            n, p = a.split("=", 1)
            for layer in LAYERS: jobs.append(((n, layer), p, bytes(b"".join(bytes(r) for r in M.alpha(n, layer)))))
    with ProcessPoolExecutor() as ex: rows = list(ex.map(one, jobs))
    json.dump({"layers": rows, "layers_total": len(rows), "sdf_equal": sum(r["sdf_equal"] for r in rows), "normals_equal": sum(r["normals_equal"] for r in rows)}, open(out, "w"), indent=1)
    for r in rows: print(r["catalogue"], r["layer"], "sdf equal" if r["sdf_equal"] else "SDF DIFFERS", f"normals differ in {r['normal_bytes_differing']} of {r['normal_bytes']} bytes, by more than one in {r['normal_bytes_differing_by_more_than_one']}, max {r['normal_max_difference']}")
    return 0 if all(r["sdf_equal"] for r in rows) else 1

if __name__ == "__main__":
    if len(sys.argv) < 3: sys.exit(__doc__)
    sys.exit(main(sys.argv[1:]))
