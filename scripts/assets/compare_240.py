#!/usr/bin/env python3
"""Compare two tvOS Assets.car files by payload (7.INIX-240): compare_240.py MINE.car ACTOOL.car [--verbose]
Renditions are paired by (facet name or rendition name, key without the name identifier and dimension1). Per pair the verdict is `bytes` (the whole rendition equal), `pixels`
(decoded pixels equal, the encoding differs), `undecoded` (a payload form not read here, for example actool's lossy colour deepmap2) or `differs`. Atlas members (layout 1003) are compared by their rectangle on the sheet and the sheet by its decoded pixels, so a different
packing shows as a difference of the sheets. Exit status 1 when a rendition is missing, extra or differs. `--all` compiles the catalogues of make_oracle_240.py (7.INIX-473) that have a committed car and counts the renditions byte-equal to the committed actool cars."""
import os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import car as carlib, watchcar

def renditions(data):
    """{(label, key tuple): (csi bytes, layout, pixel format)}; label is the facet name or, for sheets, the rendition name."""
    b = carlib.Bom(data); kf = b.block(b.vars["KEYFORMAT"]); n, = struct.unpack("<I", kf[8:12]); toks = struct.unpack(f"<{n}I", kf[12:12 + 4 * n])
    ids = {}
    for k, v in b.tree("FACETKEYS"):
        val = b.block(v); cnt, = struct.unpack("<H", val[4:6]); ids[dict(struct.unpack("<HH", val[6 + 4 * i:10 + 4 * i]) for i in range(cnt)).get(17)] = b.block(k).decode()
    out = {}
    for kb, vb in b.tree("RENDITIONS"):
        key, c = b.block(kb), b.block(vb); a = {carlib.ATTR[t]: x for t, x in zip(toks, struct.unpack(f"<{n}H", key[:2 * n]))}
        layout, = struct.unpack("<H", c[36:38]); name = c[40:168].split(b"\0")[0].decode("latin1")
        label = name if layout == 1004 else ids.get(a.get("identifier"), name)
        k = tuple(sorted((t, x) for t, x in a.items() if t not in ("identifier",) and x and not (layout != 1004 and t == "dimension1")))
        out[label, k + ((("name", name),) if layout == 1004 else ())] = (c, layout, c[24:28])
    return out

def decoded(c, layout, pf):
    if layout in (12, 1004, 0) and pf == watchcar.GA8: return watchcar.ga8_bytes(c)
    if layout in (12, 1004, 0): return b"".join(watchcar.csi_pixels(c)[2])
    return None

def member(c):
    """The sheet rectangle and sheet key of an atlas member (tlv 1010) and its other tlvs."""
    tl, = struct.unpack("<I", c[168:172]); t, p, out = c[184:184 + tl], 0, {}
    while p < len(t):
        tag, ln = struct.unpack("<II", t[p:p + 8]); out[tag] = t[p + 8:p + 8 + ln]; p += 8 + ln
    return out.get(1010)

def compare(mine, ref):
    a, b = renditions(mine), renditions(ref); res = {"bytes": [], "pixels": [], "undecoded": [], "differs": [], "why": {}, "only_mine": sorted(set(a) - set(b)), "only_actool": sorted(set(b) - set(a))}
    for k in sorted(set(a) & set(b)):
        (ca, la, pa), (cb, lb, pb) = a[k], b[k]
        if ca == cb: res["bytes"].append(k); continue
        if la == lb == 1003: same, why = member(ca) == member(cb) and ca[12:20] == cb[12:20], "member position or size"
        elif (la, pa, ca[12:20]) != (lb, pb, cb[12:20]): same, why = False, f"layout {la}/{lb} pixel format {pa}/{pb} size {struct.unpack('<II', ca[12:20])}/{struct.unpack('<II', cb[12:20])}"
        else:
            try: x, y = decoded(ca, la, pa), decoded(cb, lb, pb); same, why = x is not None and x == y, ("not a bitmap" if x is None else "pixels")
            except ValueError as e: res["undecoded"].append(k); res["why"][k] = str(e)[:60]; continue
        if not same: res["why"][k] = why
        res["pixels" if same else "differs"].append(k)
    return res

def one(name):
    """Compile the probe catalogue `name` (make_oracle_240.py) with tvcar and compare it with the committed actool car: (bytes equal, total, report)."""
    import shutil, tempfile, make_oracle_240, tvcar
    tmp = tempfile.mkdtemp()
    try:
        make_oracle_240.write(tmp, name, **make_oracle_240.CATALOGUES[name]); mine, _, _ = tvcar.compile_catalogues([os.path.join(tmp, name + ".xcassets")], "17.0", "Brand")
        r = compare(mine, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../examples/asset-oracle/tvos-valid", name, "Assets.car"), "rb").read())
        n = sum(len(r[k]) for k in ("bytes", "pixels", "undecoded", "differs")) + len(r["only_actool"])
        bad = len(r["undecoded"]) + len(r["differs"]) + len(r["only_mine"]) + len(r["only_actool"])
        return len(r["bytes"]), n, bad, f"{name}: bytes {len(r['bytes'])}/{n} pixels-only {len(r['pixels'])} undecoded {len(r['undecoded'])} differs {len(r['differs'])} only_mine {len(r['only_mine'])} only_actool {len(r['only_actool'])}"
    finally: shutil.rmtree(tmp)

def all_catalogues(min_bytes=None):
    """compare_240.py --all [--min-bytes N]: every catalogue of make_oracle_240.py against its committed car, one process each. Prints the renditions byte-equal / total.
    9.INIX-585 (offline CI cell assets-compare240): exit status 1 when a rendition is undecoded, differs, missing or extra, or fewer than N are byte-equal
    (the rest may only be pixel-equal). Catalogues with no committed car (4.INIX-504's t240_B_* cases) are named and skipped."""
    import multiprocessing, make_oracle_240
    ref = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../examples/asset-oracle/tvos-valid")
    names = [n for n in sorted(make_oracle_240.CATALOGUES) if os.path.isfile(os.path.join(ref, n, "Assets.car"))]
    with multiprocessing.Pool(min(len(names), os.cpu_count() or 1)) as p: res = p.map(one, names)
    for *_, line in res: print(line)
    skipped = sorted(set(make_oracle_240.CATALOGUES) - set(names))
    if skipped: print(f"no committed car, not compared: {len(skipped)} ({' '.join(skipped)})")
    eq, bad = sum(r[0] for r in res), sum(r[2] for r in res)
    print(f"renditions byte-equal / total: {eq} / {sum(r[1] for r in res)}; undecoded, differing, missing or extra: {bad}")
    return 1 if bad or (min_bytes is not None and eq < min_bytes) else 0

def main(argv):
    if argv[:1] == ["--all"]: return all_catalogues(int(argv[argv.index("--min-bytes") + 1]) if "--min-bytes" in argv else None)
    r = compare(open(argv[0], "rb").read(), open(argv[1], "rb").read())
    for n in ("bytes", "pixels", "undecoded", "differs", "only_mine", "only_actool"):
        print(f"{n}: {len(r[n])}")
        if "--verbose" in argv or n in ("undecoded", "differs", "only_mine", "only_actool"):
            for k in r[n]: print("   ", k[0], {t: v for t, v in k[1] if t in ("idiom", "part", "scale", "dimension1")}, r["why"].get(k, ""))
    return 1 if r["differs"] or r["undecoded"] or r["only_mine"] or r["only_actool"] else 0

if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
