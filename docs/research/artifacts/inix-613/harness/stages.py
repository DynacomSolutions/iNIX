"""stages.py APPLETOOLS_DIR LIBDIR: per library, function names and MTLB function types."""
import sys, os, json, collections
sys.path.insert(0, sys.argv[1]); import metal
out, c = {}, collections.Counter()
for fn in sorted(os.listdir(sys.argv[2])):
    if not fn.endswith(".metallib"): continue
    try: lib = metal.parse(open(os.path.join(sys.argv[2], fn), "rb").read())
    except metal.Unsupported: out[fn] = []; c["no-functions-lib"] += 1; continue
    fs = [(f["name"], f["type"]) for f in lib.get("functions", [lib])]
    out[fn] = fs; c.update(t for _, t in fs)
print(json.dumps({"libs": len(out), "functions": sum(map(len, out.values())), "types": c}))
json.dump(out, open(sys.argv[3], "w"), indent=0)
