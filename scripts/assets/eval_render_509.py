#!/usr/bin/env python3
"""4.INIX-509: how close iconcar.render is to actool's flattened pictures.
  eval_render_509.py DIR [PROBE ...]     DIR: extract_oracle.py output of an icon503 run (cars of the probes in its `groups`); INIX_ACTOOL_XCODE selects the mode
Prints per probe and appearance the pixels that are exactly equal, within one level, the mean absolute difference and the largest."""
import os, shutil, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import iconcar, make_icons_503, selftest_icon503 as T, watchcar

def pictures(path):
    out = {}
    for key, name, c in T.renditions(open(path, "rb").read()):
        k = dict(key)
        if name.startswith(T.FLAT) and k.get("idiom") == 1 and not k.get("display_gamut"): out.setdefault({0: "light", 1: "dark", 10: "tinted"}[k.get("appearance", 0)], T.flat_pixels(c)[1])
    return out

def main(a):
    root, want = a[0], a[1:]; t = tempfile.mkdtemp(); make_icons_503.write(os.path.join(t, "p")); rows = []
    for n in sorted(os.listdir(root)):
        car = os.path.join(root, n, "car", "Assets.car")
        if not os.path.exists(car) or (want and n not in want): continue
        folder = os.path.join(t, "p", n, "AppIcon.icon"); j = iconcar.load_icon(folder)
        for ap, ref in pictures(car).items():
            mine = iconcar.render(j, folder, ap); eq = w1 = tot = mx = sq = 0
            for i in range(0, len(ref), 4):
                d = max(abs(mine[i] - ref[i]), abs(mine[i + 1] - ref[i + 1]), abs(mine[i + 2] - ref[i + 2])); eq += d == 0; w1 += d <= 1; tot += d; sq += d * d; mx = max(mx, d)
            px = len(ref) // 4; rows.append((n, ap, eq / px, w1 / px, tot / px, mx)); print(f"{n:24} {ap:7} exact {eq / px:7.4f}  within1 {w1 / px:7.4f}  mean {tot / px:6.3f}  rms {(sq / px) ** .5:6.3f}  max {mx}", flush=True)
    shutil.rmtree(t, True); return rows

if __name__ == "__main__": main(sys.argv[1:])
