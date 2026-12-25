#!/usr/bin/env python3
"""Evidence for 4.INIX-234 (deepmap2 and FSE payloads): python3 -I scripts/assets/make_evidence_234.py --out docs/research/artifacts/inix-234-payloads.json [--liblzfse PATH/liblzfse.so]
Per parity141 case and sheet: payload bytes here and in the actool 24127 car, pixel equality of the decoded sheets, whole-car sizes, the 1024 icon rendition, and how many committed actool payloads
the pure-Python reader decodes. With --liblzfse (Apple's library built locally, development only) every LZFSE stream of the written cars is also decoded with it and compared."""
import argparse, ctypes, glob, json, os, shutil, struct, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import car, lzfse, make_fixtures, parity141, selftest_atlas as SA, watchcar

FX, ORACLE = os.path.join(HERE, "..", "..", "examples", "asset-fixtures"), os.path.join(HERE, "..", "..", "examples", "asset-oracle")

def streams(data):
    """Every LZFSE stream inside the bitmap renditions of a car (deepmap2 index planes of 4096 bytes or more, LZFSE data, chunks), with its decoded length where the header holds it."""
    out = []
    for c in [*SA.renditions(data, 12).values(), *SA.renditions(data, 1004).values()]:
        d = SA.payload(c)
        if d[:4] != b"MLEC": continue
        ver, typ, n = struct.unpack("<III", d[4:16])
        if typ == 11:
            body = d[32:16 + n]; w, h, cnt = struct.unpack("<HHH", body[8:14]); q = 16 + 4 * cnt; sl, = struct.unpack("<I", body[q:q + 4])
            if w * h >= 4096: out.append(body[q + 4:q + 4 + sl])
        elif typ == 4 and ver == 2: out.append(d[16:16 + n])
        elif typ == 4:
            q = 20
            for _ in range(n): ln, = struct.unpack("<I", d[q + 12:q + 16]); out.append(d[q + 16:q + 16 + ln]); q += 16 + ln + 4
    return out

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--out", required=True); ap.add_argument("--liblzfse"); a = ap.parse_args(); res = {"cases": {}}
    lib = ctypes.CDLL(a.liblzfse) if a.liblzfse else None; checked = 0
    for cid, (cat, orc, opts) in parity141.CASES.items():
        kw = {"app_icon": opts[opts.index("--app-icon") + 1]} if "--app-icon" in opts else {}
        if "--complication" in opts: kw["comp"] = opts[opts.index("--complication") + 1]
        mine_b = watchcar.compile_catalogues([os.path.join(FX, cat)], **kw)[0]; ref_b = open(f"{ORACLE}/{orc}/car/Assets.car", "rb").read(); sheets = []
        ms, rs = SA.renditions(mine_b, 1004), SA.renditions(ref_b, 1004)
        for k, c in ms.items():
            o = rs[k]; sheets.append({"name": c[40:168].split(b"\0")[0].decode(), "size": list(struct.unpack("<II", c[12:20])), "pixels_equal": watchcar.csi_pixels(c) == watchcar.csi_pixels(o),
                                      "payload_bytes": len(SA.payload(c)), "actool_payload_bytes": len(SA.payload(o)), "kind": "deepmap2" if SA.deepmap2_palette(c) else "lzfse", "actool_kind": "deepmap2" if SA.deepmap2_palette(o) else "lzfse"})
        icons = {}
        for tag, b in (("ours", mine_b), ("actool", ref_b)):
            icons[tag] = sorted(len(c) for c in SA.renditions(b, 12).values() if struct.unpack("<II", c[12:20]) == (1024, 1024))
        if lib:
            for z in streams(mine_b):
                n = struct.unpack("<I", z[4:8])[0] if z[:4] in (b"bvx2", b"bvx-") else None
                want = lzfse.decode(z); buf = ctypes.create_string_buffer(len(want) + 1); got = lib.lzfse_decode_buffer(buf, len(buf), z, len(z), None)
                assert got == len(want) and buf.raw[:got] == want, cid; checked += 1
        res["cases"][cid] = {"car_bytes": len(mine_b), "actool_car_bytes": len(ref_b), "sheets": sheets, "icon_1024_rendition_bytes": icons}
    n = ok = 0
    for f in sorted(glob.glob(f"{ORACLE}/*/car/Assets.car")):
        for layout in (12, 1004):
            for c in SA.renditions(open(f, "rb").read(), layout).values():
                if c[24:28] != b"BGRA": continue
                n += 1
                try: watchcar.csi_pixels(c); ok += 1
                except ValueError: pass
    res["actool_bgra_bitmap_payloads"] = {"total": n, "decoded": ok, "not_read": n - ok, "not_read_reason": "the 1024 px layer images of v149-lab, v149-one and v149-two use a second deepmap2 form (body header 2 1 10 4)"}
    if lib: res["liblzfse_streams_equal"] = checked
    with tempfile.TemporaryDirectory() as t:
        d = os.path.join(t, "W.xcassets"); shutil.copytree(os.path.join(FX, "watchos.xcassets"), d)
        open(f"{d}/AppIcon.appiconset/i.png", "wb").write(make_fixtures.png(1024, 1024, (30, 60, 200, 255)))
        res["flat_1024_icon"] = {"car_bytes": len(watchcar.compile_catalogues([d], app_icon="AppIcon")[0]), "car_bytes_on_main_before_4_inix_234": 50104}  # measured once with watchcar.py of cbea66e: LZVN blocks, icon rendition about 31 KB
    json.dump(res, open(a.out, "w"), indent=1, sort_keys=True); open(a.out, "a").write("\n")

if __name__ == "__main__": main()
