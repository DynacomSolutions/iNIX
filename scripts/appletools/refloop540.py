#!/usr/bin/env python3
"""Writer test on real compiler output (4.INIX-540): for a corpus file, the Windows front end writes an .air (winecc540.py), metal-opt prints it as text, llir.py/bcw.py write the
bitcode of each entry function, and the result is compared with the bitcode metallib.exe linked for the same file. This checks the bitcode writer against constructs the shape-based
front ends never produced.

  python3 -I scripts/appletools/refloop540.py WINE_OUT_DIR PROJECT [FILE...]
"""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "..", "metal-wine"))
import metal, toolchain, llir, bcw, bitcode as B

ROOT = os.path.join(HERE, "..", "..")


def ref(air_path, tmp):
    """(metal-opt text, {function: linked bitcode}, parsed library) for a Windows-written .air."""
    txt = os.path.join(tmp, os.path.basename(air_path) + ".ll"); lib = os.path.join(tmp, os.path.basename(air_path) + ".metallib")
    if not os.path.exists(txt):
        rc, t = toolchain.run_tool("metal-opt.exe", ["-S", air_path, "-o", txt], env=os.environ, timeout=300)
        if rc: raise metal.Unsupported(f"metal-opt: {t.strip()[:100]}")
    if not os.path.exists(lib):
        rc, t = toolchain.run_tool("metallib.exe", ["--split-module", air_path, "-o", lib], env=os.environ, timeout=300)
        if rc: raise metal.Unsupported(f"metallib: {t.strip()[:100]}")
    p = metal.parse(open(lib, "rb").read())
    return open(txt).read(), {f["name"]: f["bitcode"] for f in (p.get("functions") or [p])}, p


def check(air_path, tmp):
    text, want, p = ref(air_path, tmp)
    # the Windows tools' version strings: the writer is told the producer string the linker wrote
    out = {}
    for name, bc in want.items():
        try:
            m = llir.parse(text)
            top, w = bcw.compile_entry(m, name, "32023.850.1")
            got = bcw.fix_and_write(top, w)
            out[name] = got == bc
            if got != bc: out[name] = f"differs ({len(got)} vs {len(bc)} bytes)"
        except metal.Unsupported as e: out[name] = f"unsupported: {str(e)[:90]}"
        except Exception as e: out[name] = f"CRASH {type(e).__name__}: {str(e)[:90]}"
    return out


if __name__ == "__main__":
    wine, proj = sys.argv[1], sys.argv[2]
    tmp = os.path.join(wine, "_ref"); os.makedirs(tmp, exist_ok=True)
    import collections
    c = collections.Counter(); reasons = collections.Counter()
    pins = json.load(open(os.path.join(ROOT, "examples/metal-real-corpus/pins.json")))
    files = [f["path"] for p in pins["projects"] if p["name"] == proj for f in p["files"]]
    only = sys.argv[3:]
    for rel in files:
        if only and not any(o in rel for o in only): continue
        air = os.path.join(wine, proj, rel + ".air")
        if not os.path.exists(air): continue
        try: res = check(air, tmp)
        except metal.Unsupported as e: c["ref-fail"] += 1; print("REFFAIL", rel, str(e)[:80]); continue
        for fn, r in res.items():
            if r is True: c["equal"] += 1
            else: c["bad"] += 1; reasons[r[:60]] += 1; print("BAD", rel, fn, r)
    print(dict(c))
    for k, v in reasons.most_common(15): print(v, k)
