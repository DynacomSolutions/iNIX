#!/usr/bin/env python3
"""4.INIX-589: decode an Assets.car on Linux the way scripts/assets/coreui_check.m does on the Mac, and check it against the committed CoreUI output.

  python3 -I scripts/assets/carread.py decode A.car                      one JSON row per image of the car: the size and hash, or the reason it is refused
  python3 -I scripts/assets/carread.py check [--out result.json] [--cars K/N]  every car of docs/research/artifacts/inix-589/coreui27-hashes.json against the Mac lines
  python3 -I scripts/assets/carread.py hashes LOG.gz RUN                 rewrite coreui27-hashes.json from a payload234 capture (Xcode 27) made by coreui_fixture.py
  python3 -I scripts/assets/carread.py --self-test [--no-check]          --no-check leaves out the final check of every car (13.INIX-905: CI runs `check --cars K/N` for that part)

The hash is the one coreui_check prints: SHA-256 of the premultiplied RGBA pixels, rows without padding. BGRA bitmaps and packed members decode to it, because the car holds exactly those bytes (an opaque image draws with alpha 255).
Radiosity cells (MLEC type 6) are expanded with the arithmetic of CoreUI's _decodeRadiosity, read from the Xcode 27.0 binary (INIX-604, docs/research/inix-604-coreui-from-binary.md).
GA8 greys are drawn with the 8-bit unpremultiply and premultiply of the vImage kernels that CoreGraphics runs for them (INIX-614, docs/research/inix-614-grey-draw-vimage.md).
Everything else is refused with a reason and never guessed: JPEG, PDF and SVG, which CoreUI makes at run time with Apple's decoders.
A rendition that is no image at all (colour, data, multisize set, stack) has status `not-an-image`."""
import fractions, hashlib, json, math, os, re, struct, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import car, watchcar
# math.fma is Python 3.13+. The fallback is exact: the sum is formed in rationals and rounded once, as fma does (finite inputs only).
_fma = getattr(math, "fma", None) or (lambda x, y, z: float(fractions.Fraction(x) * fractions.Fraction(y) + fractions.Fraction(z)))
ROOT = os.path.join(HERE, "..", "..")
REF = os.path.join(ROOT, "docs/research/artifacts/inix-589/coreui27-hashes.json")
NOT_IMAGE = {1000: "data", 1002: "stack", 1007: "layer reference", 1008: "texture image", 1009: "colour", 1010: "multisize set", 1017: "vector", 1018: "data"}


def rgba_sha(rows):
    return hashlib.sha256(b"".join(bytes(v for i in range(0, len(r), 4) for v in (r[i + 2], r[i + 1], r[i], r[i + 3])) for r in rows)).hexdigest()


def tlvs(c):
    tl, = struct.unpack("<I", c[168:172]); t, p = c[184:184 + tl], 0
    while p + 8 <= len(t):
        tag, ln = struct.unpack("<II", t[p:p + 8]); yield tag, t[p + 8:p + 8 + ln]; p += 8 + ln


def renditions(data):
    b = car.Bom(data); kf = b.block(b.vars["KEYFORMAT"]); n, = struct.unpack("<I", kf[8:12]); toks = struct.unpack(f"<{n}I", kf[12:12 + 4 * n])
    facets = {}
    for k, v in b.tree("FACETKEYS"):
        val = b.block(v); cnt, = struct.unpack("<H", val[4:6])
        a = dict(struct.unpack("<HH", val[6 + 4 * i:10 + 4 * i]) for i in range(cnt))
        if 17 in a: facets[a[17]] = b.block(k).decode("utf-8", "replace")
    for kb, vb in b.tree("RENDITIONS"):
        k = {car.ATTR.get(t, t): v for t, v in zip(toks, struct.unpack(f"<{n}H", b.block(kb)[:2 * n]))}; c = b.block(vb)
        yield k, c, facets.get(k.get("identifier"), "")


def base(k, c, facet):
    w, h = struct.unpack("<II", c[12:20])
    return {"facet": facet, "name": c[40:168].split(b"\0")[0].decode("latin1"), "layout": struct.unpack("<H", c[36:38])[0], "size": f"{w}x{h}", "scale": struct.unpack("<I", c[20:24])[0] / 100}


def sheet_key(k): return (k.get("scale", 0), k.get("idiom", 0), k.get("subtype", 0), k.get("dimension1", 0))


def _recip(a): return 65536 // a if a else 0  # vImage's reciprocal table at 0x18a54ad60 of the macOS 26.6.2 cache: K[a] = floor(65536 / a), K[0] = 0


def _grey_draw(v, a):
    """One premultiplied GA8 pixel as CoreGraphics draws it into the premultiplied sRGB RGBA8 context of coreui_check (INIX-614). CoreGraphics hands the
    conversion to vImageConvert_AnyToAny with a ColorSync converter (Generic Gray Gamma 2.2 to sRGB), which runs these vImage kernels:
    vImageUnpremultiplyData_Chunky8AlphaLast, u = ((min(v, a) * 255 + (a >> 1)) * K[a]) >> 16; then the colour stages (vLookupTable_Planar8toPlanar16,
    vMatrixMultiply_Planar16S, vLookupTable_Planar16, vConvert_Planar16Q12toARGB8888), which return every 8-bit grey unchanged; then
    vPremultiplyData_RGBA8888, t = u * a + 128, (t + (t >> 8)) >> 8. Alpha passes unchanged; alpha 0 draws as 0."""
    if not a: return 0
    u = ((min(v, a) * 255 + (a >> 1)) * _recip(a)) >> 16; t = u * a + 128
    return (t + (t >> 8)) >> 8


GREY_DRAW = {(v, a): _grey_draw(v, a) for a in range(256) for v in range(256)}


def grey_sha(g):
    """The hash of GA8 bytes. CoreUI hands them to CoreGraphics unchanged, as premultiplied Generic Gray Gamma 2.2 (INIX-604), and every GA8 image, of any size,
    draws through the vImage pipeline of _grey_draw (INIX-614): the grey is unpremultiplied and premultiplied again in 8 bits, so a pixel with partial alpha
    may come out one lower, and an opaque one is unchanged."""
    return hashlib.sha256(b"".join(bytes((d, d, d, a)) for d, a in ((GREY_DRAW[v, a], a) for v, a in zip(g[0::2], g[1::2])))).hexdigest()


def bitmap(row, c):
    fmt = c[24:28]; d = c[184 + struct.unpack("<I", c[168:172])[0]:]
    if d[:4] == b"MLEC" and struct.unpack("<I", d[8:12])[0] == 6:
        try: return {**row, "status": "decoded", "sha256": rgba_sha(radiosity(d[16:])[2])}
        except (struct.error, ValueError) as e: return {**row, "status": "refused", "reason": f"radiosity cells not read: {e}"}
    if fmt == b"BGRA":
        try: _, _, rows = watchcar.csi_pixels(c)
        except ValueError as e: return {**row, "status": "refused", "reason": f"BGRA bitmap not read: {e}"}
        return {**row, "status": "decoded", "sha256": rgba_sha(opaque(c, rows))}
    if fmt == watchcar.GA8:
        try: return {**row, "status": "decoded", "sha256": grey_sha(watchcar.ga8_bytes(c))}
        except ValueError as e: return {**row, "status": "refused", "reason": f"GA8 bitmap not read: {e}"}
    return {**row, "status": "refused", "reason": f"pixel format {fmt!r} has no Linux decoder"}


def _f32(x): return struct.unpack("<f", struct.pack("<f", x))[0]


def radiosity(body):
    """Radiosity cells (MLEC type 6) expanded to premultiplied BGRA rows, ported from CoreUI's _decodeRadiosity (Xcode 27.0 AssetRuntime CoreUI, INIX-604): a u16 width, u16 height,
    u32 cell size (a power of two) and f32 tension, then int16 cells (value / 64) in rows of cells, four channels each. Every pixel blends the three nearest cells with cubic weights,
    first along rows, then down columns, in float32 with fused multiply-add, and is quantised as trunc(v + 0.5) clamped to 0..255."""
    W, H, cell, F = struct.unpack("<HHIf", body[:12])
    if cell < 1 or cell & (cell - 1): raise ValueError(f"cell size {cell} is not a power of two")
    k = cell.bit_length() - 1; nx = (cell - 1 + W) >> k; ny = (cell - 1 + H) >> k
    v = [x / 64 for x in struct.unpack(f"<{nx * ny * 4}h", body[12:12 + 8 * nx * ny])]
    fma, half, wt = _fma, cell / 2, []
    for i in range(cell):  # the weights in the order and precision of the binary: double with fused multiply-add, stored as float32
        t = (i + 0.5 - half) / half; t2 = t * t; t2x = -(t * (t + t))
        a = (t + fma(-t2, t, t2) - 1) * 0.5
        b = (fma(t, -5.0, fma(t * (t * 3), t, t2x)) + 4) * 0.125
        c = fma(t2, t, t2) - t - 1; c *= 0.5
        d = (fma(t, 5.0, fma(t * (t * -3.0), t, t2x)) + 4) * 0.125
        wt.append((_f32(fma(a, F, b)), _f32(fma(fma(-t, t, 1.0), F, t2 * 0.5)), _f32(fma(c, F, d))))
    hb = []
    for cy in range(ny):  # along rows
        row = [0.0] * (W * 4); o = cy * nx * 4
        for x in range(W):
            cx = x >> k; w0, w1, w2 = wt[x & (cell - 1)]
            for ch in range(4):
                s = _f32(fma(w0, v[o + (cx - 1) * 4 + ch], 0.0)) if cx > 0 else 0.0
                s = _f32(fma(w1, v[o + cx * 4 + ch], s))
                if cx + 1 < nx: s = _f32(fma(w2, v[o + (cx + 1) * 4 + ch], s))
                row[x * 4 + ch] = s
        hb.append(row)
    out = []
    for y in range(H):  # down columns (vDSP_vsma per row of cells)
        cy = y >> k; w0, w1, w2 = wt[y & (cell - 1)]; acc = [0.0] * (W * 4)
        if cy > 0: acc = [_f32(fma(p, w0, q)) for p, q in zip(hb[cy - 1], acc)]
        acc = [_f32(fma(p, w1, q)) for p, q in zip(hb[cy], acc)]
        if cy + 1 < ny: acc = [_f32(fma(p, w2, q)) for p, q in zip(hb[cy + 1], acc)]
        out.append(bytes(min(255, max(0, math.trunc(_f32(p + 0.5)))) for p in acc))
    return W, H, out


def opaque(c, rows):
    """Bit 1 of the MLEC version marks an opaque image (alpha-info 5 in the Mac lines): CoreGraphics skips the alpha byte and draws 255."""
    d = c[184 + struct.unpack("<I", c[168:172])[0]:]
    if d[:4] != b"MLEC" or not struct.unpack("<I", d[4:8])[0] & 2: return rows
    return [bytes(v for i in range(0, len(r), 4) for v in (r[i], r[i + 1], r[i + 2], 255)) for r in rows]


def member(row, c, sheets):
    """A packed member (layout 1003): its rectangle cut out of the sheet."""
    for tag, body in tlvs(c):
        if tag != 1010: continue
        x, y, mw, mh = struct.unpack("<4I", body[8:24]); m, = struct.unpack("<H", body[26:28]); pr = struct.unpack(f"<{m // 2}H", body[30:30 + m]); a = dict(zip(pr[0::2], pr[1::2]))
        sc = sheets.get((a.get(12, 0), a.get(15, 0), a.get(16, 0), a.get(8, 0))); row = {**row, "size": f"{mw}x{mh}"}
        if sc is None: return {**row, "status": "refused", "reason": "packed member without its sheet"}
        sw, H = struct.unpack("<II", sc[12:20]); top = H - y - mh
        if sc[24:28] == watchcar.GA8:
            try: g = watchcar.ga8_bytes(sc)
            except ValueError as e: return {**row, "status": "refused", "reason": f"GA8 sheet not read: {e}"}
            return {**row, "status": "decoded", "sha256": grey_sha(b"".join(g[(top + r) * sw * 2 + 2 * x:(top + r) * sw * 2 + 2 * (x + mw)] for r in range(mh)))}
        if sc[24:28] != b"BGRA": return {**row, "status": "refused", "reason": f"sheet pixel format {sc[24:28]!r} has no Linux decoder"}
        try: _, _, rows = watchcar.csi_pixels(sc)
        except ValueError as e: return {**row, "status": "refused", "reason": f"sheet not read: {e}"}
        return {**row, "status": "decoded", "sha256": rgba_sha(opaque(sc, [r[4 * x:4 * (x + mw)] for r in rows[top:top + mh]]))}
    return {**row, "status": "refused", "reason": "packed member without a rectangle TLV (1010)"}


def decode(data):
    rs = list(renditions(data)); sheets = {sheet_key(k): c for k, c, _ in rs if struct.unpack("<H", c[36:38])[0] == 1004}
    return [one(base(k, c, facet), c, sheets) for k, c, facet in rs]


def one(row, c, sheets=None):
    """The decode of one rendition; damaged data is refused, never raised."""
    try: return _one(row, c, sheets or {})
    except (struct.error, IndexError, ValueError, KeyError) as e: return {**row, "status": "refused", "reason": f"damaged rendition: {e}"}


def _one(row, c, sheets):
    lay = row["layout"]
    if c[24:28] in (b"GEPJ", b" FDP", b" GVS") and lay in (9, 12): return {**row, "status": "refused", "reason": f"{c[24:28][::-1].decode().strip()} needs Apple's decoder"}
    if lay in (0, 12, 1004): return bitmap(row, c)
    if lay == 1003: return member(row, c, sheets)
    if lay in NOT_IMAGE: return {**row, "status": "not-an-image", "kind": NOT_IMAGE[lay]}
    return {**row, "status": "refused", "reason": f"unknown layout {lay}"}


def check_one(rows, lines):
    """Every Mac image line against the Linux rows of its facet: an equal hash, or a refused row that explains it. A refused vector or JPEG row explains a line of any size, because CoreUI
    makes that image at run time. A decoded row whose hash the Mac did not print is listed too: the Mac prints only what the catalogue picks for a name, so these are counted, not failed."""
    res = {"matched": 0, "refused": [], "not_decoded": [], "different": [], "non_image_lines": 0, "decoded_not_printed": 0}; macs = {l["sha256"] for l in lines}
    for l in lines:
        if len(l["sha256"]) != 64: res["non_image_lines"] += 1; continue
        rs = [r for r in rows if r["facet"] == l["name"]]; same = [r for r in rs if r["size"] == l["size"]]
        run_time = [r for r in rs if r["status"] == "refused" and (r["layout"] == 9 or "decoder" in r["reason"])]
        if any(r.get("sha256") == l["sha256"] for r in same): res["matched"] += 1
        elif run_time: res["refused"].append({**l, "reason": run_time[0]["reason"]})
        elif ref := [r for r in same if r["status"] == "refused"]: res["refused"].append({**l, "reason": ref[0]["reason"]})
        elif any(r["status"] == "decoded" for r in same): res["different"].append(l)
        else: res["not_decoded"].append(l)
    res["decoded_not_printed"] = sum(1 for r in rows if r["status"] == "decoded" and r["sha256"] not in macs)
    return res


def check(out=None, part=None):
    """part (K, N): only the cars at positions K, K+N, K+2N, ... of the reference list (13.INIX-905: CI runs N cells, K in 1..N, which together check every car once)."""
    ref = json.load(open(REF)); res = {}; tot = dict(matched=0, refused=0, different=0, not_decoded=0, non_image_lines=0, decoded_not_printed=0); reasons = {}
    old = dict(expected=0, reproduced=0, refused=0, unaccounted=[])
    if part and not list(ref["cars"])[part[0] - 1::part[1]]: sys.exit(f"check: --cars {part[0]}/{part[1]}: no car in this part ({len(ref['cars'])} cars)")  # an empty part would pass with no check
    for pos, (path, want) in enumerate(ref["cars"].items()):
        if part and pos % part[1] != part[0] - 1: continue
        data = open(os.path.join(ROOT, path), "rb").read()
        assert hashlib.sha256(data).hexdigest() == want["car_sha256"], f"{path} is not the car the Mac read"
        rows = decode(data); r = check_one(rows, want["lines"]); res[path] = r
        for k in tot: tot[k] += r[k] if isinstance(r[k], int) else len(r[k])
        for x in r["refused"]: reasons[x["reason"]] = reasons.get(x["reason"], 0) + 1
        print(f"{path}: matched {r['matched']} refused {len(r['refused'])} different {len(r['different'])} not-decoded {len(r['not_decoded'])} non-image {r['non_image_lines']} decoded-not-printed {r['decoded_not_printed']}")
        import compare_coreui_234 as old234
        if "v149-lab" in path or "v311-a-four-classes" in path: continue  # the old check took only grey reference hashes from these two
        hashes = {x.get("sha256") for x in rows}; refused = {(x["facet"], x["size"]) for x in rows if x["status"] == "refused"} | {(x["name"], x["size"]) for x in rows if x["status"] == "refused"}
        for name, _, w, h, sha in old234.expected(data)[0]:
            old["expected"] += 1
            if sha in hashes: old["reproduced"] += 1
            elif sha == "GA8" and any(k[1] == f"{w}x{h}" for k in refused): old["refused"] += 1
            elif sha == "GA8" and f"{w}x{h}" in {x["size"] for x in rows if x["status"] == "decoded"}: old["reproduced"] += 1
            else: old["unaccounted"].append(f"{path} {name} {w}x{h}")
    print("TOTAL", json.dumps(tot)); print("REFUSED", json.dumps(reasons, sort_keys=True)); print("OLD-182", json.dumps(old))
    if out: json.dump({"totals": tot, "refused_reasons": reasons, "old_check": old, "cars": res}, open(out, "w"), indent=1, sort_keys=True)
    return 1 if tot["different"] or tot["not_decoded"] or old["unaccounted"] else 0


def mac_lines(path):
    """The `N` lines of every `coreui` section of a capture written by coreui_fixture.py, per car: name, size, scale and hash, or name and class for a non-image entry."""
    import gzip, re
    cars, cur = {}, None
    for line in gzip.open(path, "rt", errors="replace"):
        text = re.sub(r"^[^\t]*\t[^\t]*\t\S+ ", "", line.rstrip("\n"))
        if m := re.search(r"=====BEGIN coreui (.+?)=====", text): cur = cars.setdefault(m.group(1), []); continue
        if "=====END coreui" in text: cur = None; continue
        if cur is None or not text.startswith("N "): continue
        t = text[2:].split(" ")
        if len(t) >= 4 and re.fullmatch(r"[0-9a-f]{64}", t[-1]): cur.append({"name": " ".join(t[:-3]), "size": t[-3], "scale": t[-2], "sha256": t[-1]})
        else: cur.append({"name": " ".join(t[:-1]), "size": "", "scale": "", "sha256": t[-1]})
    return cars


def hashes(log, run):
    """coreui27-hashes.json from a payload234 capture: every car CoreUI read, pinned by the SHA-256 of the committed car (which must be the bytes the Mac read)."""
    cars = mac_lines(log); n = sum(len(v) for v in cars.values())
    ref = {"cars": {p: {"car_sha256": hashlib.sha256(open(os.path.join(ROOT, p), "rb").read()).hexdigest(), "lines": v} for p, v in sorted(cars.items())},
           "source": f"scripts/assets/coreui_check.m on Xcode 27.0 (CoreUI 1010), actool-oracle.yml scope payload234, run {run}, N lines of its log"}
    with open(REF, "w") as f: json.dump(ref, f, indent=1, sort_keys=True)
    print(f"{len(cars)} cars, {n} lines from run {run}")


def self_test(with_check=True):
    row = dict(facet="a", name="a.png", layout=12, size="2x2", scale=1.0)
    line = dict(name="a", size="2x2", scale="1", sha256="0" * 64)
    assert check_one([{**row, "status": "decoded", "sha256": "0" * 64}], [line])["matched"] == 1
    assert len(check_one([{**row, "status": "decoded", "sha256": "1" * 64}], [line])["different"]) == 1  # a wrong decode is a failure, not a refusal
    assert len(check_one([], [line])["not_decoded"]) == 1
    assert len(check_one([{**row, "status": "refused", "reason": "x"}], [line])["refused"]) == 1
    assert check_one([], [dict(line, sha256="CUINamedData")])["non_image_lines"] == 1
    assert grey_sha(bytes((58, 255, 37, 128))) == hashlib.sha256(bytes((58, 58, 58, 255, 37, 37, 37, 128))).hexdigest()  # opaque greys and p007 draw unchanged
    import base64; rec = base64.b64decode(json.load(open(os.path.join(ROOT, "docs/research/artifacts/inix-614/grey-draw-table.json")))["grey_base64"])
    assert all(GREY_DRAW[v, a] == rec[256 * a + v] for a in range(256) for v in range(256))  # every (grey, alpha) pair against Apple's draw, recorded on the INIX-596 runner
    cells = struct.pack("<HHIf", 3, 2, 4, 0.0) + struct.pack("<4h", 64 * 100, 0, 64 * 200, 64 * 255)
    W, H, rows = radiosity(cells); assert (W, H, len(rows), len(rows[0])) == (3, 2, 2, 12) and rows[0][3] < 255  # one cell blends towards its missing neighbours
    try: radiosity(struct.pack("<HHIf", 3, 2, 3, 0.0) + bytes(8)); raise AssertionError("a cell size of 3 must be refused")
    except ValueError: pass
    try: radiosity(struct.pack("<HHIf", 9, 9, 4, 0.0)); raise AssertionError("missing cells must be refused")
    except struct.error: pass
    data = open(os.path.join(ROOT, "docs/research/artifacts/inix-234/watch-small-lzvn.car"), "rb").read()
    k, c, f = next(x for x in renditions(data) if x[1][24:28] == b"BGRA" and struct.unpack("<H", x[1][36:38])[0] == 12)
    assert one(base(k, c, f), c)["status"] == "decoded"
    assert one(base(k, c, f), c[:188 + struct.unpack("<I", c[168:172])[0]])["status"] == "refused"  # truncated pixel data
    assert one(base(k, c, f), c[:24] + b"XXXX" + c[28:])["status"] == "refused"  # an unknown pixel format
    fake = bytearray(c); fake[36:38] = struct.pack("<H", 4242); d = bytearray(data); i = data.index(c); d[i:i + len(c)] = fake
    assert any(r["status"] == "refused" and "unknown layout 4242" in r["reason"] for r in decode(bytes(d)))
    assert not with_check or check() == 0
    print("carread self-test: ok")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["decode"]: print(json.dumps(decode(open(a[1], "rb").read()), indent=1))
    elif a[:1] == ["check"]:
        m = re.fullmatch(r"([1-9]\d*)/([1-9]\d*)", a[a.index("--cars") + 1]) if "--cars" in a and a.index("--cars") + 1 < len(a) else None
        if "--cars" in a and (not m or int(m[1]) > int(m[2])): sys.exit("check: --cars K/N with 1 <= K <= N")
        sys.exit(check(a[a.index("--out") + 1] if "--out" in a else None, (int(m[1]), int(m[2])) if m else None))
    elif a[:1] == ["hashes"] and len(a) == 3: hashes(a[1], a[2])
    elif a == ["--self-test"]: self_test()
    elif a == ["--self-test", "--no-check"]: self_test(False)
    else: sys.exit(__doc__)
