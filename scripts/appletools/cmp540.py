#!/usr/bin/env python3
"""Compare gen.py's AIR text for a corpus file with metal-opt's text of the Windows front end's output, in canonical form (metadata resolved; SDK flag, ident and source path ignored).

  python3 -I scripts/appletools/cmp540.py PROJECT FILE...     (needs the cached Windows output of refloop540/winecc540 under /var/tmp/inix-540/wine)
"""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import metal, mslast, gen, cmp532

ROOT = os.path.join(HERE, "..", "..")
WINE = "/var/tmp/inix-540/wine"


def include_dirs(proj, rel):
    pins = json.load(open(os.path.join(ROOT, "examples/metal-real-corpus/pins.json")))
    p = [x for x in pins["projects"] if x["name"] == proj][0]; root = os.path.join(ROOT, "examples/metal-real-corpus", proj)
    return sorted({os.path.dirname(os.path.join(root, f["path"])) for f in p["files"] + p.get("headers", [])} | {root}), os.path.join(root, rel)


def norm(text):
    body, nm = cmp532.norm(text)
    types = sorted(l for l in body if l.startswith("%") and " = type " in l)
    rest = [l for l in body if not (l.startswith("%") and " = type " in l) and not l.startswith(";")]
    attrs = sorted(l for l in rest if l.startswith("attributes #"))
    rest = [l for l in rest if not l.startswith("attributes #")]
    return types + rest + sorted(attrs), nm


def compare(proj, rel, platform="macosx", strict=False, show=True):
    inc, path = include_dirs(proj, rel)
    ref = os.path.join(WINE, "_ref", os.path.basename(rel) + ".air.ll")
    if os.environ.get("INIX540_REF") == "mac":    # the Mac oracle's .air, disassembled by Apple's Windows metal-opt
        air = f"/var/tmp/inix-540/ox26/{proj}__{rel.replace('/', '__')}@macosx.air"; ref = f"/var/tmp/inix-540/macll/{proj}__{os.path.basename(rel)}.ll"
        if not os.path.exists(ref):
            sys.path.insert(0, os.path.join(HERE, "..", "metal-wine")); import toolchain; os.makedirs(os.path.dirname(ref), exist_ok=True)
            rc, t = toolchain.run_tool("metal-opt.exe", ["-S", air, "-o", ref], env=os.environ, timeout=300)
            if rc: return f"metal-opt: {t.strip()[:100]}"
    if not os.path.exists(ref): return "no-ref"
    try: mine = gen.to_text(path, platform, inc, None, strict)
    except (metal.Unsupported, mslast.ParseError) as e: return f"refused: {e}"
    a, b = norm(mine), norm(open(ref).read())
    if a == b: return "equal"
    d = [(x, y) for x, y in zip(a[0], b[0]) if x != y]
    dn = [k for k in b[1] if a[1].get(k) != b[1][k]]
    if show:
        print(f"--- {rel}: lines {len(a[0])}/{len(b[0])}, named {dn}")
        for x, y in d[:4]: print("  mine:", x[:200]); print("  ref: ", y[:200])
        if len(a[0]) != len(b[0]) and not d: print("  extra mine:", [x[:100] for x in a[0][len(b[0]):][:3]], "extra ref:", [x[:100] for x in b[0][len(a[0]):][:3]])
        for k in dn[:3]: print(f"  {k}: mine {str(a[1].get(k))[:200]}\n         ref  {str(b[1][k])[:200]}")
    return "different"


if __name__ == "__main__":
    proj = sys.argv[1]
    pins = json.load(open(os.path.join(ROOT, "examples/metal-real-corpus/pins.json")))
    files = [f["path"] for p in pins["projects"] if p["name"] == proj for f in p["files"]]
    import collections
    c = collections.Counter()
    for rel in files:
        if sys.argv[2:] and not any(o in rel for o in sys.argv[2:]): continue
        r = compare(proj, rel)
        c[r.split(":")[0]] += 1
        if r.startswith("refused"): print("REFUSED", rel, r[9:160])
    print(dict(c))
