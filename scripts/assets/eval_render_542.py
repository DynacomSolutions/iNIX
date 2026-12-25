#!/usr/bin/env python3
"""4.INIX-542: the gate of the CPU port of RenderBox's rim passes (rbcpu.py): per fixture, the pixel error before (the measured tables of 4.INIX-509/527) and after (the model).
  eval_render_542.py [DIR [PROBE ...]]     INIX_ACTOOL_XCODE selects the mode (26 default, 27)
Without DIR: (1) the 256 level table of the layerless light picture (the table is the oracle: every rim pixel, eight grey fills), (2) the 500 measured fills of examples/asset-oracle*/icon527
(six pixels each: the colour residue), (3) ictool's own PNG of fillonly-blue (docs/research/artifacts/inix-542).
With DIR (extract_oracle.py output of an icon503 run, as eval_render_509.py): the flattened pictures of the layered probes, before and after."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import numpy as np
import iconcar, rbcpu, watchcar

ROOT = os.path.join(HERE, "..", "..")
PTS = [(512, 512), (300, 300), (512, 0), (512, 5), (512, 12), (5, 512)]

def stat(e):
    e = np.abs(np.asarray(e)); return f"exact {np.mean(e == 0):.4f}  within1 {np.mean(e <= 1):.4f}  rms {np.sqrt(np.mean(e.astype(float) ** 2)):.3f}  max {int(e.max())}"

def levels_gate():
    v = watchcar.XCODE
    band, _, _, _ = iconcar.tables(v); n, lv = iconcar.levels(v); band = np.array(band)
    V = (np.cumsum(np.frombuffer(lv, np.uint8).reshape(n, 256), axis=1, dtype=np.int64) & 255)
    y, x = band // 1024, band % 1024
    for c in (0, 32, 64, 96, 128, 160, 192, 224, 250):
        pred = rbcpu.rim_light(np.full((1024, 1, 3), float(c), np.float32), v)[y, x, 0].astype(int)
        print(f"levels c={c:3}   before: exact 1.0000 (the table)   after: {stat(pred - V[:, c])}")

def colours_gate():
    p = os.path.join(watchcar.oracle_root(ROOT), "icon527", "colours.txt")
    rows = np.array([list(map(int, l.split()[1:])) for l in open(p) if l.startswith("COLOUR")]); c, o = rows[:, :3], rows[:, 3:].reshape(-1, 6, 3)
    band, _, _, _ = iconcar.tables(watchcar.XCODE); pos = {i: k for k, i in enumerate(band)}; n, lv = iconcar.levels(watchcar.XCODE)
    for pi, (y, x) in enumerate(PTS):
        i = y * 1024 + x
        before = np.array([[(sum(lv[pos[i] * 256:pos[i] * 256 + int(v) + 1]) & 255) if i in pos else int(v) for v in r] for r in c])
        line = f"colours {y:4},{x:4}   before: {stat(before - o[:, pi])}"
        if True:
            after = np.array([rbcpu.rim_pixel(r, y, x, watchcar.XCODE) if min(r) < 252 or watchcar.XCODE == 27 else b for r, b in zip(c, before)]); line += f"\n{'':20}after:  {stat(after - o[:, pi])}"
        print(line)

def ictool_gate():
    from PIL import Image
    im = np.array(Image.open(os.path.join(ROOT, "docs", "research", "artifacts", "inix-542", "ictool26-fillonly-blue.png")).convert("RGBA")).astype(int)
    g = dict(rbcpu.GENERATIONS[26], radius=266.24); old = rbcpu.GENERATIONS[26]; rbcpu.GENERATIONS[26] = g
    try: m = rbcpu.rim_light(np.array([29.93, 89.95, 159.87]), 26, trip=False).astype(int)
    finally: rbcpu.GENERATIONS[26] = old
    D = rbcpu.inner_distance(266.24); ok = (im[..., 3] == 255) & (D > 1)
    print(f"ictool 26 fillonly-blue, rim (0 < D < 22)   {stat((m - im[..., :3])[ok & (D < 22)])}   (dither not modelled: the interior alone has rms {np.sqrt(np.mean((im[..., :3] - np.array([29.93, 89.95, 159.87]))[ok & (D > 30)] ** 2)):.2f})")
    print(f"ictool 26 fillonly-blue, interior (D > 30)  {stat((m - im[..., :3])[ok & (D > 30)])}")

def pictures(root, want):
    import eval_render_509
    saved = iconcar.rbcpu
    for label, mod, layers in (("before: tables only (4.INIX-509)", None, True), ("main: rim model, plain layers (4.INIX-542/558)", saved, False), ("after: rim model and layer model (4.INIX-563)", saved, True)):
        iconcar.rbcpu = mod
        if mod: mod.LAYERS = layers
        print(f"--- {label}"); eval_render_509.main([root] + want)
    iconcar.rbcpu = saved; saved.LAYERS = True

if __name__ == "__main__":
    a = sys.argv[1:]
    if a: pictures(a[0], a[1:])
    else: print(f"Xcode {watchcar.XCODE}"); levels_gate(); colours_gate(); ictool_gate() if watchcar.XCODE == 26 else None
