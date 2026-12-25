#!/usr/bin/env python3
"""Compare the libraries msl.compile_library_native writes with Xcode's, byte for byte, with no Apple tool and no Wine (4.INIX-534).

  python3 -I scripts/appletools/bytes_534.py [--json OUT]

Gate: the 154 libraries of 4.INIX-532 and 4.INIX-535 (docs/research/artifacts/inix-532/oracle-xcode26 and -xcode27: 11 sources, 7 platforms, 2 releases) and the 54 wide-kernel libraries of 4.INIX-530
(oracle docs/research/artifacts/inix-519/oracle-xcode27/appletools/wide/metal). Exit 1 if one differs.
"""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import cmp532, metal, msl

ROOT = cmp532.ROOT
W127 = os.path.join(ROOT, "examples/appletools-wide-fixtures/metal")
O27 = os.path.join(ROOT, "docs/research/artifacts/inix-519/oracle-xcode27/appletools/wide/metal")
O26 = os.path.join(ROOT, "docs/research/artifacts/inix-127/oracle/wide/metal")


def compare_532(only=()):
    out = {}
    for xv in ("26", "27"):
        odir = os.path.join(ROOT, f"docs/research/artifacts/inix-532/oracle-xcode{xv}")
        for name, path in cmp532.SOURCES.items():
            for p in cmp532.PLATFORMS:
                k = f"x{xv}-{name}-{p}"
                if only and not any(o in k for o in only): continue
                with open(os.path.join(odir, f"{name}-{p}.metallib"), "rb") as fh: want = fh.read()
                with open(os.path.join(ROOT, path)) as fh: air, lib = msl.compile_library_native(fh.read(), p + ("27" if xv == "27" else ""), os.path.basename(path))
                out[k] = lib == want
    return out


def compare_wide(only=()):
    out = {}
    for f in sorted(os.listdir(W127)):
        name = f[:-6]
        for plat, pp in (("macosx27", "macosx"), ("iphoneos27", "iphoneos")):
            k = f"wide-{name}-{pp}"
            if only and not any(o in k for o in only): continue
            with open(os.path.join(O27, f"{name}-{pp}.metallib"), "rb") as fh: want = fh.read()
            with open(os.path.join(W127, f)) as fh: air, lib = metal.compile_msl(fh.read(), plat, f, writer="native")
            out[k] = lib == want
    return out


if __name__ == "__main__":
    a = sys.argv[1:]; js = None
    if "--json" in a: i = a.index("--json"); js = a[i + 1]; del a[i:i + 2]
    res = {**compare_532(a), **compare_wide(a)}
    for k, v in res.items():
        if not v: print(k, "DIFFERENT")
    n = sum(res.values()); print(f"{n} of {len(res)} metallib files byte-equal")
    if js: json.dump({"equal": n, "total": len(res), "cases": res}, open(js, "w"), indent=1)
    sys.exit(0 if n == len(res) else 1)
