#!/usr/bin/env python3
"""4.INIX-533: write the libraries the runtime load test uses, through the Linux route (msl.compile_library), and check each against the committed Xcode output of 4.INIX-532.

  python3 -I scripts/appletools/gen_533.py OUTDIR

OUTDIR/xcode26 and OUTDIR/xcode27 get <source>-<platform>.metallib for every source and platform of cmp532.py. Needs the Wine Metal tools (INIX_WINE, INIX_METAL_CACHE, INIX_7Z).
"""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import cmp532, msl

ROOT = cmp532.ROOT
out = sys.argv[1]
for xv in ("26", "27"):
    os.makedirs(os.path.join(out, "xcode" + xv), exist_ok=True)
    for name, path in cmp532.SOURCES.items():
        for p in cmp532.PLATFORMS:
            with open(os.path.join(ROOT, path)) as fh: air, lib = msl.compile_library(fh.read(), p + ("27" if xv == "27" else ""), os.path.basename(path))
            ref = os.path.join(ROOT, f"docs/research/artifacts/inix-532/oracle-xcode{xv}/{name}-{p}.metallib")
            with open(ref, "rb") as fh: same = fh.read() == lib
            with open(os.path.join(out, "xcode" + xv, f"{name}-{p}.metallib"), "wb") as fh: fh.write(lib)
            print(xv, name, p, "byte-equal to Xcode" if same else "DIFFERENT")
            if not same: sys.exit(1)
