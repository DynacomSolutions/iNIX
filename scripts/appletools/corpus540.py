#!/usr/bin/env python3
"""4.INIX-540: run the Linux front end over the real-project corpus (examples/metal-real-corpus, pinned in pins.json) and report compiled / refused with the reason.

  python3 -I scripts/appletools/corpus540.py [--json OUT] [--front msl|gen]

--front msl: the shape-based front end of 4.INIX-532 (msl.py); gen: the general lowering (gen.py). A file is `compiled` when the front end returns AIR text for every function in it and the
bitcode writer accepts it; otherwise `refused` with the first reason, normalised to a category.
"""
import json, os, re, sys, collections
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import metal, mslparse

ROOT = os.path.join(HERE, "..", "..")
CORPUS = os.path.join(ROOT, "examples/metal-real-corpus")


def files():
    pins = json.load(open(os.path.join(CORPUS, "pins.json")))
    for p in pins["projects"]:
        for f in p["files"]: yield p["name"], f["path"], os.path.join(CORPUS, p["name"], f["path"])


def include_dirs(proj):
    root = os.path.join(CORPUS, proj); ds = [root]
    for d, _, fs in os.walk(root):
        if any(f.endswith((".h", ".hpp", ".metalh")) for f in fs): ds.append(d)
    return ds


def category(msg, front="msl"):
    m = re.sub(r"\d+", "N", msg)
    if front != "msl": return "other: " + m[:70]
    for pat, cat in ((r"preprocessor line", "preprocessor (#include/#define/#if)"), (r"function without kernel", "no kernel/vertex/fragment qualifier at top level"),
                     (r"no supported role", "parameter attribute not supported"), (r"cannot read the source", "lexer"), (r"unexpected .* in an expression", "expression syntax"),
                     (r"expected", "syntax"), (r"does not have the structure", "internal: unmatched structure"), (r"kernel .*: lower_", "kernel body matches no shape"),
                     (r"vertex .*: lower_", "vertex body matches no shape"), (r"fragment", "fragment body matches no shape"), (r"not the", "body matches no shape")):
        if re.search(pat, m): return cat
    return "other: " + m[:70]


STRICT = True


def run(front):
    if front == "msl":
        import msl
        def comp(src, name): return msl.to_text(src, "macosx", name)
    else:
        import gen
        comp = None
    out = []
    for proj, rel, path in files():
        src = open(path, encoding="utf-8", errors="replace").read()
        try:
            if comp: comp(src, os.path.basename(rel))
            else: gen.compile_native(path, "macosx", [os.path.dirname(path)] + include_dirs(proj), strict=STRICT)
            out.append((proj, rel, "compiled", ""))
        except (metal.Unsupported, mslparse.ParseError, __import__("mslast").ParseError) as e: out.append((proj, rel, "refused", str(e)))
        except Exception as e: out.append((proj, rel, "crash", f"{type(e).__name__}: {e}"))
    return out


if __name__ == "__main__":
    a = sys.argv[1:]; js = None; front = "msl"
    if "--json" in a: i = a.index("--json"); js = a[i + 1]; del a[i:i + 2]
    if "--front" in a: i = a.index("--front"); front = a[i + 1]; del a[i:i + 2]
    if "--lax" in a: STRICT = False
    res = run(front)
    n = collections.Counter(r[2] for r in res)
    cats = collections.Counter(category(r[3], front) for r in res if r[2] != "compiled")
    print(f"front={front} files={len(res)} " + " ".join(f"{k}={v}" for k, v in n.items()) + f" coverage={100.0 * n['compiled'] / len(res):.1f}%")
    for c, v in cats.most_common(): print(f"  {v:4d}  {c}")
    if js: json.dump({"front": front, "files": [dict(project=r[0], path=r[1], status=r[2], reason=r[3]) for r in res], "summary": dict(n), "reasons": dict(cats)}, open(js, "w"), indent=1)
