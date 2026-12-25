#!/usr/bin/env python3
"""RGBA8 level bytes of texturecar.py that equal actool's, over the committed oracle cars (7.INIX-471 method, 7.INIX-477).

  python3 texture_counts.py [-v] [--jobs N]     # examples/asset-oracle/t460 and t471, every <catalogue>--<platform> car

Prints `<set> <bytes equal> of <bytes>` per set and for both; with -v also every car that has differing bytes (cars the writer refuses, such as explicit-bad, are left out)."""
import os, sys, tempfile, shutil
from multiprocessing import Pool
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import make_oracle_460, texturecar
ROOT = os.path.join(HERE, "../../examples/asset-oracle")

def job(a):
    d, name, work = a; cat, plat = name.split("--")
    try: mine, _ = texturecar.compile_catalogues([os.path.join(work, cat + ".xcassets")], None, plat)
    except texturecar.CarError: return d, name, None, None
    r = texturecar.compare_cars(mine, open(os.path.join(ROOT, d, name, "Assets.car"), "rb").read()); return d, name, r["rgba_bytes"], r["rgba_bytes_differ"]

def main(argv):
    jobs = int(argv[argv.index("--jobs") + 1]) if "--jobs" in argv else min(8, os.cpu_count() or 1); verbose = "-v" in argv
    work = tempfile.mkdtemp(); make_oracle_460.write(work)
    try:
        todo = [(d, n, work) for d in ("t460", "t471") for n in sorted(os.listdir(os.path.join(ROOT, d))) if "--" in n and os.path.exists(os.path.join(ROOT, d, n, "Assets.car"))]
        with Pool(jobs) as p: res = p.map(job, todo)
    finally: shutil.rmtree(work, ignore_errors=True)
    tot = {"t460": [0, 0], "t471": [0, 0]}
    for d, n, b, x in res:
        if b is None: continue
        tot[d][0] += b; tot[d][1] += x
        if x and verbose: print(d, n, b, x)
    for d, (b, x) in tot.items(): print(d, b - x, "of", b)
    print("both", sum(b - x for b, x in tot.values()), "of", sum(b for b, x in tot.values()))

if __name__ == "__main__": main(sys.argv[1:])
