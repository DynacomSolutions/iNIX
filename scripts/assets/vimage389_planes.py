#!/usr/bin/env python3
"""4.INIX-389 workflow helper: python3 vimage389_planes.py OUTDIR CATALOGUE LAYER...: writes OUTDIR/<catalogue>_<layer>_ux.bin and _uy.bin (float32, 1024 x 1024), the unit-gradient planes that vtexture.py convolves."""
import array, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import make_oracle_237 as M, vtexture as T
out = sys.argv[1]
for a in sys.argv[2:]:
    c, l = a.split(":")
    alpha = bytes(b"".join(bytes(r) for r in M.alpha(c, l)))
    ux, uy = T._unit_gradient(T.distance_field(alpha), 1024)
    for n, u in (("ux", ux), ("uy", uy)):
        with open(f"{out}/{c}_{l}_{n}.bin", "wb") as f: array.array("f", [v for r in u for v in r]).tofile(f)
    print("planes", c, l, flush=True)
