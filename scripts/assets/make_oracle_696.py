#!/usr/bin/env python3 -I
"""10.INIX-696: black-box probes for the macOS icon scaler forms still refused after 10.INIX-683 (docs/research/inix-683-macos-icon-scaler-forms.md section 6).

  make_oracle_696.py WORK      writes WORK/<case>/Assets.xcassets for every actool case, WORK/cases.txt and WORK/ci_jobs.tsv
actool cases:
  f_<form>   a 10-slot mac icon set with 16@1x, 16@2x and 128@1x missing (one 2x stage each: 32, 64 and 256 px sources), every present slot but 512@2x in the
             form: 16-bit grey, grey-alpha and RGB; tRNS on 8-bit and 16-bit grey and RGB; gAMA 1.0 alone on grey, grey-alpha, RGB, palette (with and without
             tRNS), 16-bit RGBA and 16-bit RGB. 512@2x stays 8-bit RGBA.
  s_<form>   256@1x (256 px) and 256@2x (512 px) in the form, 512@1x and 512@2x 8-bit RGBA, the rest missing: ic13 and ic07 one stage, ic11 and ic04 four stages
             from 512 and 256 px.
  c_<form>   only 512@2x, a smooth 1024 px source in the form: chains of 2 to 6 stages.
  e_<i>      only 512@2x, 1024 px with sharp stripes near every border and partial alpha (as c683 o_edge): the per-stage fetch offset at 3 to 6 stages.
Core Image jobs (ci_scale_669.swift): identity renders (float) of the 32@1x, 32@2x and 256@1x sources, 2D float renders of 1024 px half noise to 32 and 16 px
(5 and 6 stages) and of new seeds to 256, 128 and 64 px, and of 1024 px PNG sources to 128 and 32 px.
Nothing here touches an Apple binary: vm_696.sh runs actool and the public filter and prints what they write.
"""
import math, os, random, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from make_oracle_569 import png, put, MAC_SLOTS
from make_oracle_683 import ramp, smooth_alpha, edges, mac_set, raw_noise

GAMA = ((b"gAMA", struct.pack(">I", 100000)),)


def src_png(form, i, px):
    """One smooth source PNG of the given form: <kind>[16][t][_g] (kind grey, greya, rgb, rgba, pal, palt; 16: 16-bit; t: tRNS; _g: gAMA 1.0 alone)."""
    g = form.endswith("_g"); base = form[:-2] if g else form; extra = GAMA if g else ()
    deep = "16" in base; trns = base.endswith("t") and not base.startswith("pal"); kind = base.replace("16", "").rstrip("t") if trns else base.replace("16", "")
    rp = ramp(i, px, 3); al = smooth_alpha(px); d = 16 if deep else 8
    w16 = lambda v, x, y: min(65535, v * 257 + (x * 37 + y * 11) % 257) if deep else v  # 16-bit: not 257 * an 8-bit value
    if kind == "grey":
        tr = None
        if trns: lv = rp(5, 5)[0]; tr = list(struct.pack(">H", w16(lv, 5, 5)))  # one grey level present in the image becomes transparent
        return png(px, px, lambda x, y: (w16(rp(x, y)[0], x, y),), ctype=0, depth=d, extra=extra, trns=tr)
    if kind == "greya": return png(px, px, lambda x, y: (w16(rp(x, y)[0], x, y), w16(al(x, y), x, y)), ctype=4, depth=d, extra=extra)
    if kind == "rgb":
        tr = None
        if trns: tr = list(b"".join(struct.pack(">H", w16(v, 5, 5)) for v in rp(5, 5)))
        return png(px, px, lambda x, y: tuple(w16(v, x, y) for v in rp(x, y)), ctype=2, depth=d, extra=extra, trns=tr)
    if kind == "rgba": return png(px, px, lambda x, y: tuple(w16(v, x, y) for v in rp(x, y)) + (w16(al(x, y), x, y),), depth=d, extra=extra)
    if kind in ("pal", "palt"):
        r = random.Random(683 + i); pal = [(r.randrange(256), r.randrange(256), r.randrange(256)) for _ in range(256)]
        pal.sort(key=lambda c: c[0] * 3 + c[1] * 5 + c[2])
        tr = [255 - (k * 7) % 256 if k % 3 else 255 for k in range(256)] if kind == "palt" else None
        return png(px, px, lambda x, y: (rp(x, y)[0],), ctype=3, palette=pal, trns=tr, extra=extra)
    raise ValueError(form)


F_FORMS = ("grey16", "greya16", "rgb16", "greyt", "rgbt", "grey16t", "rgb16t",
           "grey_g", "greya_g", "rgb_g", "pal_g", "palt_g", "rgba16_g", "rgb16_g")
S_FORMS = ("rgba16", "rgba_g", "grey16", "rgb16", "greya16", "greyt", "rgbt", "rgb_g", "grey_g")
C_FORMS = ("rgba16", "rgba_g", "grey16", "rgb16", "greya", "greya16", "palt", "rgbt", "rgb_g")
MISSING = {(16, 1), (16, 2), (128, 1)}


def cases():
    c = {}
    for form in F_FORMS:
        c[f"f_{form}"] = {sl: (src_png(form, j, sl[0] * sl[1]) if sl != (512, 2) else src_png("rgba", j, 1024))
                          for j, sl in enumerate(MAC_SLOTS) if sl not in MISSING}
    for form in S_FORMS:
        c[f"s_{form}"] = {(256, 1): src_png(form, 6, 256), (256, 2): src_png(form, 7, 512), (512, 1): src_png("rgba", 8, 512), (512, 2): src_png("rgba", 9, 1024)}
    for form in C_FORMS: c[f"c_{form}"] = {(512, 2): src_png(form, 9, 1024)}
    for i in range(3, 7): c[f"e_{i}"] = {(512, 2): edges(i, 1024)}
    return c


def main(work):
    os.makedirs(os.path.join(work, "src"), exist_ok=True); names = []; rows = []
    for case, slots in cases().items():
        cat = os.path.join(work, case, "Assets.xcassets"); put(cat, {}); mac_set(cat, slots); names.append(case)
        for (pt, sc), data in slots.items():
            fn = f"src/{case}-{pt}-{sc}.png"; open(os.path.join(work, fn), "wb").write(data); px = pt * sc
            if (pt, sc) in ((32, 1), (32, 2), (256, 1)): rows.append(f"png\t{fn}\t{px}\thalve\tsw\tf\t1\trgbaf\tci/dec-{case}-{pt}-{sc}.rgbaf")
            if px == 1024 and case.startswith(("c_", "e_")):
                for t in (128, 32): rows.append(f"png\t{fn}\t{t}\thalve\tsw\th\t1\trgbaf\tci/d2-{case}-{t}.rgbaf")
    open(os.path.join(work, "cases.txt"), "w").write("\n".join(names) + "\n")
    for seed, opq, ts in ((6961, False, (32, 16)), (6962, True, (32, 16)), (6963, False, (256, 128, 64))):
        f = f"n1024-{seed}.bin"; open(os.path.join(work, f), "wb").write(raw_noise(1024, seed, opq))
        for t in ts: rows.append(f"rawh\t{f}\t1024\t1024\th\t{t}\th\tsw\trgbaf\tci/d2-n{seed}-{t}.rgbaf")
    open(os.path.join(work, "ci_jobs.tsv"), "w").write("\n".join(rows) + "\n")
    print(work, len(names), "cases", len(rows), "ci jobs")


if __name__ == "__main__": main(sys.argv[1])
