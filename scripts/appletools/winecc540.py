#!/usr/bin/env python3
"""Compile the real-project corpus with the Windows Metal front end under Wine (a local stand-in for the Mac while iterating; the Mac is the oracle for the gate).

  python3 -I scripts/appletools/winecc540.py OUTDIR [PROJECT...]      writes OUTDIR/<project>/<file>.air and .log; needs INIX_WINE, INIX_METAL_CACHE, INIX_7Z
"""
import json, os, sys, subprocess, concurrent.futures as cf
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "..", "metal-wine"))
import toolchain
ROOT = os.path.join(HERE, "..", "..")
C = os.path.join(ROOT, "examples/metal-real-corpus")


def one(args):
    p, f, out = args
    root = os.path.join(C, p["name"]); inc = {root} | {os.path.dirname(os.path.join(root, x["path"])) for x in p["files"] + p.get("headers", [])}
    flags = []
    for d in sorted(inc): flags += ["-I", d]
    dst = os.path.join(out, p["name"], f["path"] + ".air"); os.makedirs(os.path.dirname(dst), exist_ok=True)
    rc, text = toolchain.run_tool("metal.exe", ["-mmacosx-version-min=26.0", *flags, "-c", os.path.join(root, f["path"]), "-o", dst], env=os.environ, timeout=300)
    open(dst[:-4] + ".log", "w").write(text)
    return p["name"], f["path"], rc


if __name__ == "__main__":
    out = sys.argv[1]; only = set(sys.argv[2:])
    pins = json.load(open(os.path.join(C, "pins.json")))
    jobs = [(p, f, out) for p in pins["projects"] if not only or p["name"] in only for f in p["files"]]
    with cf.ThreadPoolExecutor(4) as ex:
        for r in ex.map(one, jobs): print(*r, flush=True)
