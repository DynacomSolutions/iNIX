#!/usr/bin/env python3
"""Compare the Linux-built Metal outputs with Xcode 27.0's, byte for byte (4.INIX-530; 4.INIX-414 did the same for Xcode 26.0).

  python3 -I scripts/appletools/bytes_530.py [--json OUT.json] [NAME...]

Every wide kernel (examples/appletools-wide-fixtures/metal) has an Xcode 27.0 oracle in docs/research/artifacts/inix-519/oracle-xcode27/appletools/wide/metal: macosx and iphoneos,
`.air` and `.metallib`. The Linux route is metal.compile_msl with platform macosx27 and iphoneos27 (Apple's metal-as and linker from the Metal Developer Tools 6.2 under Wine; INIX_WINE,
INIX_METAL_CACHE, INIX_7Z). Exit 1 if a `.metallib` differs.
"""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import metal

ROOT = os.path.join(HERE, "..", "..")
W127 = os.path.join(ROOT, "examples/appletools-wide-fixtures/metal")
O27 = os.path.join(ROOT, "docs/research/artifacts/inix-519/oracle-xcode27/appletools/wide/metal")


def compare(only=(), plats=("macosx27", "iphoneos27")):
    out = {}
    for f in sorted(os.listdir(W127)):
        name = f[:-6]
        if not f.endswith(".metal") or (only and name not in only): continue
        for plat in plats:
            base = os.path.join(O27, f"{name}-{plat[:-2]}")
            if not (os.path.exists(base + ".air") and os.path.exists(base + ".metallib")): continue
            air, lib = metal.compile_msl(open(os.path.join(W127, f)).read(), plat, f)
            out[f"{name}-{plat[:-2]}"] = {k: open(base + k, "rb").read() == v for k, v in ((".air", air), (".metallib", lib))}
    return out


if __name__ == "__main__":
    args = sys.argv[1:]; js = None
    if args[:1] == ["--json"]: js, args = args[1], args[2:]
    res = compare(args)
    for k, v in res.items(): print(k, "air", "equal" if v[".air"] else "DIFFERENT", "metallib", "equal" if v[".metallib"] else "DIFFERENT")
    n, a = sum(v[".metallib"] for v in res.values()), sum(v[".air"] for v in res.values())
    print(f"{n} of {len(res)} metallib files byte-equal; {a} of {len(res)} air files byte-equal")
    if js:
        with open(js, "w") as f: json.dump({"metallib_equal": n, "air_equal": a, "cases_total": len(res), "cases": res}, f, indent=1)
    sys.exit(0 if n == len(res) else 1)
