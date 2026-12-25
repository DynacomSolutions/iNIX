#!/usr/bin/env python3
"""Evidence for 7.INIX-460: the Linux texture set writer (texturecar.py) against actool's cars, and the ASTC decoder (astc.py) against Apple's TextureConverter.
  make_evidence_460.py [--oracle examples/asset-oracle/t460] [--out docs/research/artifacts/inix-460-textures.json] [--only NAME,...]
Oracle cars: examples/asset-oracle/t460/<catalogue>--<platform>/Assets.car (actool oracle runs 40174781908 and 40179705916, scope texture460); catalogues from make_oracle_460.py."""
import json, os, struct, sys, tempfile, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import astc, make_oracle_460, texturecar

def ktx2_level0(path):
    d = open(path, "rb").read(); vk, _, w, h = struct.unpack("<IIII", d[12:28]); off, ln, _ = struct.unpack("<QQQ", d[80:104]); return vk, w, h, d[off:off + ln]

def astc_pairs(tcdir):
    out = {}
    for n in sorted(os.listdir(tcdir)):
        if not n.endswith("-dec.ktx2"): continue
        base = n[:-9]; vk, w, h, enc = ktx2_level0(os.path.join(tcdir, base + ".ktx2")); _, _, _, ref = ktx2_level0(os.path.join(tcdir, n))
        dec, bad = astc.decode_image(enc, w, h); out[base] = dict(blocks=len(enc) // 16, invalid_blocks=bad, bytes=len(ref), bytes_differ=sum(1 for x, y in zip(dec, ref) if x != y))
    return out

def main(argv):
    oracle = os.path.join(HERE, "../../examples/asset-oracle/t460"); out = os.path.join(HERE, "../../docs/research/artifacts/inix-460-textures.json"); only = None
    i = 0
    while i < len(argv):
        if argv[i] == "--oracle": oracle = argv[i + 1]; i += 2
        elif argv[i] == "--out": out = argv[i + 1]; i += 2
        elif argv[i] == "--only": only = argv[i + 1].split(","); i += 2
        else: sys.exit(__doc__)
    work = tempfile.mkdtemp(); make_oracle_460.write(work); res = {}
    for name in sorted(os.listdir(oracle)):
        p = os.path.join(oracle, name, "Assets.car")
        if "--" not in name or not os.path.exists(p) or (only and name not in only): continue
        cat, plat = name.split("--"); t = time.time()
        try: mine, _ = texturecar.compile_catalogues([os.path.join(work, cat + ".xcassets")], None, plat)
        except texturecar.CarError as e: res[name] = {"error": str(e)}; continue
        r = texturecar.compare_cars(mine, open(p, "rb").read()); r["seconds"] = round(time.time() - t, 1); res[name] = r; print(name, {k: v for k, v in r.items() if k != "astc_psnr_vs_actool"}, flush=True)
    tcdir = os.path.join(oracle, "tc"); ev = dict(cars=res, astc_decoder_vs_textureconverter=astc_pairs(tcdir) if os.path.isdir(tcdir) else {})
    os.makedirs(os.path.dirname(out), exist_ok=True); json.dump(ev, open(out, "w"), indent=1, sort_keys=True)
    return 0

if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
