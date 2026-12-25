#!/usr/bin/env python3
"""Evidence for 7.INIX-440 (docs/research/artifacts/inix-440/probes.json, docs/research/inix-238-visionos-grey.md section 7.INIX-440):
  python3 -I scripts/assets/make_evidence_440.py PROBES_DIR OUT.json [CARS_DIR]
PROBES_DIR is the output of scripts/assets/extract_oracle.py over a run of the actool-oracle scope vision440 (PROBES_DIR/<probe>/car/Assets.car). Per probe and layer (Back, Middle, Front) it
records the payload form of actool's rendition (header bytes, MLEC version word) and, for the second colour form, whether colourdm2 re-creates the decoded band streams byte for byte.
CARS_DIR: copy the cars that hold the second form there (they are the inputs of scripts/assets/selftest_atlas.py)."""
import json, os, shutil, struct, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import car, colourdm2, make_oracle_440 as M, watchcar

def layers(name):
    colour, alpha = M.PROBES[name]; out = {}
    for lay in ("Back", "Middle", "Front"):
        c = (M.noise_low if name == "noise-low" else M.noise_rows)() if name.startswith("noise") else colour
        a = alpha if lay == "Back" else (lambda x, y: 128) if lay == "Middle" else None
        out[lay] = watchcar.pixels_bgra(M.layer(c, a, lay == "Front"), 1024, 1024)[0]
    return out

def main(probes, out, cars=None):
    res = {}
    for name in M.PROBES:
        f = os.path.join(probes, name, "car", "Assets.car")
        if not os.path.exists(f): continue
        b = car.Bom(open(f, "rb").read()); forms, second = [], []
        for kb, vb in b.tree("RENDITIONS"):
            c = b.block(vb)
            if c[:4] != b"ISTC" or struct.unpack("<H", c[36:38])[0] != 12: continue
            tl, = struct.unpack("<I", c[168:172]); d = c[184 + tl:]
            forms.append({"pixel_format": c[24:28].decode("latin1").strip(), "mlec_version": d[4], "deepmap2_header": d[36:40].hex() if d[8] == 11 else None})
            if colourdm2.streams(c): second.append(colourdm2.streams(c))
        rec = {"renditions": forms}
        if second:
            mine = {lay: colourdm2.pixel_streams(px, 1024, 1024, 4096) for lay, px in layers(name).items()}
            rec["second_form_equal_to_layer"] = {lay: [i for i, ss in enumerate(second) if ss == m] for lay, m in mine.items()}
            if cars: os.makedirs(cars, exist_ok=True); shutil.copy(f, os.path.join(cars, name + ".car"))
        res[name] = rec
    json.dump(res, open(out, "w"), indent=1, sort_keys=True); open(out, "a").write("\n")

if __name__ == "__main__": main(*sys.argv[1:4])
