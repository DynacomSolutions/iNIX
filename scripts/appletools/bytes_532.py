#!/usr/bin/env python3
"""Compare the libraries msl.compile_library writes with Xcode's, byte for byte (4.INIX-532).

  python3 -I scripts/appletools/bytes_532.py ORACLE_DIR XCODE(26|27) [--json OUT] [SOURCE-PLATFORM...]

ORACLE_DIR holds <source>-<platform>.metallib from Xcode (docs/research/artifacts/inix-532/oracle-xcode26 and -xcode27; sources and platforms as in cmp532.py). Needs the Wine Metal tools
(INIX_WINE, INIX_METAL_CACHE, INIX_7Z). Exit 1 if a library differs.
"""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import cmp532, metal, msl


def compare(odir, xv, only=()):
    out = {}
    for name, path in cmp532.SOURCES.items():
        for p in cmp532.PLATFORMS:
            k = f"{name}-{p}"
            if only and k not in only and name not in only: continue
            f = os.path.join(odir, k + ".metallib")
            if not os.path.exists(f): continue
            air, lib = msl.compile_library(open(os.path.join(cmp532.ROOT, path)).read(), p + ("27" if xv == "27" else ""), os.path.basename(path))
            out[k] = lib == open(f, "rb").read()
    return out


if __name__ == "__main__":
    a = sys.argv[1:]; js = None
    if "--json" in a: i = a.index("--json"); js = a[i + 1]; del a[i:i + 2]
    res = compare(a[0], a[1], a[2:])
    for k, v in res.items(): print(k, "metallib", "equal" if v else "DIFFERENT")
    n = sum(res.values()); print(f"{n} of {len(res)} metallib files byte-equal")
    if js: json.dump({"equal": n, "total": len(res), "cases": res}, open(js, "w"), indent=1)
    sys.exit(0 if n == len(res) else 1)
