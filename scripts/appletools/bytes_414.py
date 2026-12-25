#!/usr/bin/env python3
"""Compare the Linux-built Metal outputs with Xcode 26's, byte for byte (4.INIX-414).

  python3 -I scripts/appletools/bytes_414.py [--json OUT.json] [NAME...]

Every kernel that has an Xcode 26 oracle (docs/research/artifacts/inix-021 and inix-127: the `.air` file of `metal -c` and the `.metallib` of `metallib`, per platform) is
compiled by metal.compile_msl (Apple's metal-as and linker under Wine; INIX_WINE, INIX_METAL_CACHE, INIX_7Z) and compared as whole files. Exit 1 if a `.metallib` differs.
The `.air` files are reported but do not decide the exit code: they are the output of metal-as from text, and Xcode's front end writes constants and metadata in another order (and no
`air.function_groups` kind). Only the linker's rewrite, which is what a library contains, has Xcode's order.
"""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import metal

ROOT = os.path.join(HERE, "..", "..")
W127 = os.path.join(ROOT, "examples/appletools-wide-fixtures/metal")
O127 = os.path.join(ROOT, "docs/research/artifacts/inix-127/oracle/wide/metal")
O021 = os.path.join(ROOT, "docs/research/artifacts/inix-021/oracle")


def cases():
    """(name, source path, source file name Apple was given, oracle prefix) for every kernel with an oracle."""
    yield "Shader", os.path.join(ROOT, "examples/appletools-fixtures/Shader.metal"), "Shader.metal", os.path.join(O021, "shader-%s")
    for f in sorted(os.listdir(W127)):
        if f.endswith(".metal"): yield f[:-6], os.path.join(W127, f), f, os.path.join(O127, f[:-6] + "-%s")


def compare(only=()):
    out = {}
    for name, path, src, pat in cases():
        if only and name not in only: continue
        for plat in ("macosx", "iphoneos"):
            base = pat % plat
            if not (os.path.exists(base + ".air") and os.path.exists(base + ".metallib")): continue
            air, lib = metal.compile_msl(open(path).read(), plat, src)
            out[f"{name}-{plat}"] = {k: open(base + k, "rb").read() == v for k, v in ((".air", air), (".metallib", lib))}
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
