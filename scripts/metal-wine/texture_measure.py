#!/usr/bin/env python3 -I
"""Measure TextureConverter output (4.INIX-409). Standard library only.

  texture_measure.py effects DIR [--json FILE]      what each option of the conv-*, hdr-* and resize-* cases of examples/texture-fixtures/cases.txt does to the pixels, against the
                                                    base case on the same input (conv-base, hdr-base, conv-base-odd)
  texture_measure.py quality DIR [--json FILE]      PSNR (dB, RGB) of every dec/cmp-*.ktx2 (the case, compressed and decompressed again by texture_cases.sh) against the uncompressed convert of the same source
  texture_measure.py same A.ktx2 B.ktx2             exit 0 when the two files are byte equal or differ only in the data format descriptor (the tool leaves its alpha-premultiplied flag byte unstable on opaque input); prints which
  texture_measure.py compare A_DIR B_DIR [--json FILE]  case by case: exit code, file present, byte equal; when not equal which part (header, key/value data, level data) and the largest pixel difference
  texture_measure.py --self-test
DIR is the output of scripts/metal-wine/texture_cases.sh (NAME.ktx2, results.txt). The uncompressed cases are RGBA8 (vkFormat 37, sRGB 43) and RGBA32 float (109) KTX2 files with one level.
"""
import json, os, struct, sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import texture as T


def load(d, name):
    p = os.path.join(d, name + ".ktx2")
    return T.ktx2(open(p, "rb").read()) if os.path.isfile(p) and os.path.getsize(p) else None


def pixels(k):
    """Level 0 as tuples: 8-bit RGBA (vk 37, 43) or float RGBA (vk 109); None for other formats."""
    return T.level_rgba8(k) if k["vk"] in (37, 43) else T.level_f32(k) if k["vk"] == 109 else None


def diff(a, b):
    """Largest and mean absolute difference per channel and the number of differing pixels of two pixel lists of equal length."""
    n = len(a); ch = len(a[0])
    mx = [max(abs(p[c] - q[c]) for p, q in zip(a, b)) for c in range(ch)]
    mean = [sum(abs(p[c] - q[c]) for p, q in zip(a, b)) / n for c in range(ch)]
    return {"max": [round(x, 4) for x in mx], "mean": [round(x, 4) for x in mean], "pixels_differing": sum(1 for p, q in zip(a, b) if p != q), "pixels": n}


def probe(k, pts):
    px = pixels(k); w = k["w"]
    return {f"{x},{y}": [round(v, 4) if isinstance(v, float) else v for v in px[y * w + x]] for x, y in pts if y * w + x < len(px)}


# pixels of swatch.png worth reading: grey ramp (x * 4), a flat colour of each primary, mid grey, the alpha ramp
PTS = [(2, 0), (8, 0), (16, 0), (32, 0), (63, 0), (0, 16), (8, 16), (16, 16), (48, 16), (63, 32), (16, 40), (32, 40), (63, 40)]
BASE = {"conv": "conv-base", "hdr": "hdr-base", "resize": "conv-base-odd"}


def effects(d):
    out = {}
    for name in sorted(f[:-5] for f in os.listdir(d) if f.endswith(".ktx2")):
        kind = name.split("-")[0]
        k = load(d, name)
        if kind not in BASE or k is None: continue
        r = {"vk": k["vk"], "size": [k["w"], k["h"]], "levels": k["levels"]}
        base = load(d, BASE[kind]) if name != BASE[kind] else None
        if kind == "resize" and name.startswith("resize-"): base = load(d, "conv-base-odd")
        if base is not None and (k["w"], k["h"]) == (base["w"], base["h"]) and pixels(k) and pixels(base):
            r["vs_base"] = diff(pixels(k), pixels(base))
        if kind == "conv": r["probe"] = probe(k, PTS)
        out[name] = r
    return out


REF = {"swatch.png": "conv-base", "odd.png": "conv-base-odd"}


def quality(d, cases):
    """PSNR over RGB of each decoded cmp-* case against the convert of its source. CASES is the path of cases.txt (case -> source file)."""
    src = {l.split("|")[0]: l.split("|")[1] for l in open(cases) if "|" in l and not l.startswith("#")}
    out = {}
    for name in sorted(f[:-5] for f in os.listdir(os.path.join(d, "dec")) if f.endswith(".ktx2")) if os.path.isdir(os.path.join(d, "dec")) else []:
        ref = REF.get(src.get(name))
        k, r = load(os.path.join(d, "dec"), name), load(d, ref) if ref else None
        if k and r and k["vk"] in (37, 43) and (k["w"], k["h"]) == (r["w"], r["h"]): out[name] = {"psnr_rgb_db": T.psnr(pixels(k), pixels(r), (0, 1, 2)), "size": [k["w"], k["h"]]}
    return out


def parts(b):
    """Byte ranges of a KTX2 file: header, data format descriptor, key/value data, level data."""
    dfd, dfl, kvd, kvl = struct.unpack_from("<4I", b, 48)
    first = min(struct.unpack_from("<Q", b, 80 + 24 * i)[0] for i in range(max(struct.unpack_from("<I", b, 40)[0], 1)))
    return {"header": (0, 80), "index": (80, dfd), "dfd": (dfd, dfd + dfl), "kvd": (kvd, kvd + kvl), "levels": (first, len(b))}


def same(fa, fb):
    ba, bb = open(fa, "rb").read(), open(fb, "rb").read()
    if ba == bb: print("identical"); return True
    pa, pb = parts(ba), parts(bb)
    eq = {p: ba[slice(*pa[p])] == bb[slice(*pb[p])] for p in pa if p != "dfd"}
    if len(ba) == len(bb) and all(eq.values()): print("equal apart from the data format descriptor (%d bytes)" % sum(x != y for x, y in zip(ba, bb))); return True
    print("differs in", [p for p, v in eq.items() if not v] or "size"); return False


def compare(a_dir, b_dir):
    ra = dict(l.split(" rc=") for l in open(os.path.join(a_dir, "results.txt")).read().split("\n") if " rc=" in l)
    rb = dict(l.split(" rc=") for l in open(os.path.join(b_dir, "results.txt")).read().split("\n") if " rc=" in l)
    out = {}
    for name in sorted(set(ra) | set(rb)):
        r = {"rc": [ra.get(name), rb.get(name)]}
        fa, fb = [os.path.join(x, name + ".ktx2") for x in (a_dir, b_dir)]
        ok = [os.path.isfile(f) and os.path.getsize(f) > 0 for f in (fa, fb)]
        r["file"] = ok
        if all(ok):
            ba, bb = open(fa, "rb").read(), open(fb, "rb").read()
            r["bytes"] = [len(ba), len(bb)]
            r["equal"] = ba == bb
            if ba != bb and ba[:12] == bb[:12] == b"\xabKTX 20\xbb\r\n\x1a\n":
                pa, pb = parts(ba), parts(bb)
                r["parts_equal"] = {p: ba[slice(*pa[p])] == bb[slice(*pb[p])] for p in pa}
                ka, kb = T.ktx2(ba), T.ktx2(bb)
                if ka["levels"] == kb["levels"] and [r[1] - r[0] for r in ka["ranges"]] == [r[1] - r[0] for r in kb["ranges"]]:  # same level layout: which levels hold the same bytes
                    r["levels_equal"] = [ba[x[0]:x[1]] == bb[y[0]:y[1]] for x, y in zip(ka["ranges"], kb["ranges"])]
                if (ka["vk"], ka["w"], ka["h"]) == (kb["vk"], kb["w"], kb["h"]) and pixels(ka) and pixels(kb): r["pixels"] = diff(pixels(ka), pixels(kb))
        out[name] = r
    return out


def self_test():
    import tempfile
    with tempfile.TemporaryDirectory() as t:
        for n, f in (("a", 0), ("b", 0), ("c", 3)):
            os.makedirs(f"{t}/{n}")
            open(f"{t}/{n}/x.ktx2", "wb").write(T.ktx2_write(37, 2, 2, [bytes([f + i for i in range(16)])]))
            open(f"{t}/{n}/results.txt", "w").write("x rc=0\ny rc=1\n")
        assert compare(f"{t}/a", f"{t}/b")["x"]["equal"] is True
        c = compare(f"{t}/a", f"{t}/c")
        assert c["x"]["equal"] is False and c["x"]["parts_equal"]["levels"] is False and c["x"]["parts_equal"]["header"] is True, c
        assert c["x"]["pixels"]["max"] == [3, 3, 3, 3] and c["x"]["pixels"]["pixels_differing"] == 4, c
        assert same(f"{t}/a/x.ktx2", f"{t}/b/x.ktx2") and not same(f"{t}/a/x.ktx2", f"{t}/c/x.ktx2")
        assert c["x"]["levels_equal"] == [False], c
        assert c["y"]["file"] == [False, False] and c["y"]["rc"] == ["1", "1"]
        os.makedirs(f"{t}/e")
        open(f"{t}/e/conv-base.ktx2", "wb").write(T.ktx2_write(37, 2, 1, [bytes([0, 100, 200, 255, 10, 20, 30, 255])]))
        open(f"{t}/e/conv-gamma.ktx2", "wb").write(T.ktx2_write(37, 2, 1, [bytes([0, 50, 100, 255, 10, 20, 30, 255])]))
        e = effects(f"{t}/e")["conv-gamma"]["vs_base"]
        assert e["max"] == [0, 50, 100, 0] and e["pixels_differing"] == 1 and e["pixels"] == 2, e
        os.makedirs(f"{t}/q/dec")
        open(f"{t}/q/conv-base-odd.ktx2", "wb").write(T.ktx2_write(37, 2, 1, [bytes([10, 20, 30, 255, 40, 50, 60, 255])]))
        open(f"{t}/q/dec/cmp-x.ktx2", "wb").write(T.ktx2_write(37, 2, 1, [bytes([10, 20, 30, 255, 40, 50, 60, 255])]))
        open(f"{t}/cases.txt", "w").write("cmp-x|odd.png|--compression_format=BC1\n")
        assert quality(f"{t}/q", f"{t}/cases.txt")["cmp-x"]["psnr_rgb_db"] == 99.0
    print("self-test ok")


if __name__ == "__main__":
    a = sys.argv[1:]
    js = a[a.index("--json") + 1] if "--json" in a else None
    if a[:1] == ["--self-test"]: self_test(); sys.exit(0)
    if a[:1] == ["effects"] and len(a) >= 2: res = effects(a[1])
    elif a[:1] == ["quality"] and len(a) >= 2: res = quality(a[1], os.path.join(os.path.dirname(os.path.realpath(__file__)), "../../examples/texture-fixtures/cases.txt"))
    elif a[:1] == ["same"] and len(a) == 3: sys.exit(0 if same(a[1], a[2]) else 1)
    elif a[:1] == ["compare"] and len(a) >= 3: res = compare(a[1], a[2])
    else: sys.exit(__doc__)
    s = json.dumps(res, indent=1)
    if js: open(js, "w").write(s + "\n")
    else: print(s)
