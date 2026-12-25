#!/usr/bin/env python3
"""14.INIX-816: join the metal2vulkan result and the air2spv census of one metallib, function by function, and validate each SPIR-V file.

  python3 -I compare816.py M2V_TSV M2V_SPV_DIR AIR2SPV_DIR CENSUS_JSON OUT_PREFIX

M2V_TSV      stdout of m2v816 (index, name, stage, function compile, pipeline, SPIR-V files)
M2V_SPV_DIR  the SPIR-V files m2v816 wrote
AIR2SPV_DIR  the folder census611.py gave air2spv for the library (<function>.spv and library.txt)
CENSUS_JSON  census611.py --json file
OUT_PREFIX   writes OUT_PREFIX-functions.tsv and OUT_PREFIX-summary.txt

spirv-val runs on every file with --target-env vulkan1.3 and the two layout features the m2v gate profile declares (uniformBufferStandardLayout,
scalarBlockLayout). The summary also counts files that pass with no feature flag (strict). A function counts as translated by a tool when the tool wrote SPIR-V for it
and spirv-val accepts it. Needs spirv-val on PATH.
"""
import collections, json, os, re, subprocess, sys


FEATURES = ["--uniform-buffer-standard-layout", "--scalar-block-layout"]  # features the m2v gate profile (gate-lavapipe.json) declares as true


def val(path, features=True):
    p = subprocess.run(["spirv-val", "--target-env", "vulkan1.3"] + (FEATURES if features else []) + [path], capture_output=True, text=True)
    return "ok" if p.returncode == 0 else "fail: " + (p.stderr.strip().splitlines() or ["?"])[0][:140]


def fold(r):
    r = re.sub(r"\(with vertex [^)]*\)", "(with vertex V)", r)
    r = re.sub(r"%[\w.\"$-]+", "%x", r)
    return re.sub(r"\d+", "N", r)[:140]


def main(a):
    if len(a) != 5: sys.exit(__doc__)
    tsv, spv, air_dir, census, out = a
    m2v = {}
    strict = collections.Counter()
    for l in open(tsv).read().splitlines():
        c = l.split("\t")
        if len(c) < 5: continue
        files = c[5].split(",") if len(c) > 5 and c[5] else []
        v = [val(os.path.join(spv, f)) for f in files]
        strict["m2v files"] += len(files); strict["m2v strict ok"] += sum(val(os.path.join(spv, f), False) == "ok" for f in files)
        ok = c[4].startswith("ok") and files and all(x == "ok" for x in v)
        reason = "" if ok else c[4] if not c[4].startswith("ok") else "spirv-val " + "; ".join(x for x in v if x != "ok")
        m2v[c[1]] = {"stage": c[2].lower(), "fn_compile": c[3], "pipeline": c[4], "ok": bool(ok), "reason": reason, "files": len(files)}
    air = {f["name"]: f for r in json.load(open(census)) for f in r["functions"]}
    rows = []
    for n in sorted(set(m2v) | set(air)):
        m, x = m2v.get(n), air.get(n)
        av = "none"
        if x and x["stage"] != "unsupported":
            av = val(os.path.join(air_dir, n + ".spv"))
            strict["air2spv files"] += 1; strict["air2spv strict ok"] += val(os.path.join(air_dir, n + ".spv"), False) == "ok"
        rows.append({"name": n, "stage": (m or {}).get("stage") or (x or {}).get("stage", ""),
                     "m2v": "translated" if m and m["ok"] else "refused" if m else "missing", "m2v_reason": (m or {}).get("reason", ""),
                     "air2spv": "translated" if x and x["stage"] != "unsupported" and av == "ok" else "refused" if x else "missing",
                     "air2spv_reason": (x or {}).get("reason", "") if x and x["stage"] == "unsupported" else ("" if av in ("ok", "none") else av)})
    with open(out + "-functions.tsv", "w") as f:
        f.write("function\tstage\tm2v\tm2v_reason\tair2spv\tair2spv_reason\n")
        for r in rows: f.write("\t".join(r[k].replace("\t", " ") for k in ("name", "stage", "m2v", "m2v_reason", "air2spv", "air2spv_reason")) + "\n")
    both = collections.Counter((r["m2v"], r["air2spv"]) for r in rows)
    L = [f"functions: {len(rows)}",
         f"m2v translated {sum(r['m2v'] == 'translated' for r in rows)}, refused {sum(r['m2v'] == 'refused' for r in rows)}",
         f"air2spv translated {sum(r['air2spv'] == 'translated' for r in rows)}, refused {sum(r['air2spv'] == 'refused' for r in rows)}",
         "overlap (m2v, air2spv): count"]
    L += [f"  {k[0]}, {k[1]}: {v}" for k, v in sorted(both.items())]
    for tool in ("m2v", "air2spv"):
        L.append(f"{tool} refusal reasons:")
        c = collections.Counter(fold(r[tool + "_reason"]) for r in rows if r[tool] == "refused")
        L += [f"  {v:3}  {k}" for k, v in c.most_common(10)]
    L.append("spirv-val without layout features (strict): " + ", ".join(f"{k} {strict[k]}" for k in ("m2v files", "m2v strict ok", "air2spv files", "air2spv strict ok")))
    L.append("by stage (m2v translated/total, air2spv translated/total):")
    for s in sorted({r["stage"] for r in rows}):
        rs = [r for r in rows if r["stage"] == s]
        L.append(f"  {s}: m2v {sum(r['m2v'] == 'translated' for r in rs)}/{len(rs)}, air2spv {sum(r['air2spv'] == 'translated' for r in rs)}/{len(rs)}")
    open(out + "-summary.txt", "w").write("\n".join(L) + "\n")
    print("\n".join(L))


main(sys.argv[1:])
