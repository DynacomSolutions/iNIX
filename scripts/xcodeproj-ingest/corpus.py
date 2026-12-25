#!/usr/bin/env python3
"""3.INIX-520 Linux side of the real-project corpus: run ingest.py and to_pif.py over the pinned projects and record, per project, pass or refused.

  corpus.py PINS.json SRCROOT OUTDIR [--sdk-manifest swift-sdk.json --host-swift-bin DIR] [--sdk-data macosx=PATH.sdk] [--platform-data P=PATH.platform] [--xcode-version V] [--builtins TARGET ...]
--sdk-data, --platform-data, --xcode-version and --builtins pass through to ingest.py (4.INIX-550).
SRCROOT/<name> holds a checkout of each pin (untrusted data). The projects are only parsed: ingest.py and to_pif.py run as separate `python3 -I`
processes with the project paths as arguments and "/" as working directory. Their build phases and scripts never run.
Writes OUTDIR/plans/<slug>.json (xcodeproj-plan-v1) and OUTDIR/corpus-linux.json.
"""
import json, os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
pins, srcroot, out = sys.argv[1:4]
extra = sys.argv[4:]
opt = lambda n: extra[extra.index(n) + 1] if n in extra else None
os.makedirs(os.path.join(out, "plans"), exist_ok=True)

def py(script, *args):
    r = subprocess.run(["python3", "-I", os.path.join(HERE, script), *args], capture_output=True, text=True, cwd="/", timeout=300)
    return r.returncode, (r.stderr.strip().splitlines() or [""])[-1] if r.returncode else ""

res = []
for pin in json.load(open(pins))["projects"]:
    for rel in pin["projects"]:
        slug = (pin["name"] + "__" + rel).replace("/", "_").replace(" ", "_")
        row = {"project": pin["name"], "xcodeproj": rel, "slug": slug}
        plan_path = os.path.join(out, "plans", slug + ".json")
        passthru = [y for i, x in enumerate(extra) if x in ("--sdk-data", "--platform-data", "--xcode-version", "--builtins") for y in (x, extra[i + 1])]
        rc, err = py("ingest.py", os.path.join(srcroot, pin["name"], rel), "--out", plan_path, *passthru)
        if rc:
            row.update(ingest="refused", reason=err); res.append(row); continue
        plan = json.load(open(plan_path)); pr = plan["projects"][0]
        row["ingest"] = "ok"
        row["targets"] = [{"name": t["name"], "product_type": t.get("product_type"), "disposition": t["disposition"], "dependencies": t.get("dependencies", []),
                           "package_products": t.get("package_products", []), "phases": [p["kind"] for p in t.get("phases", [])],
                           "sdks": sorted({s for c in t.get("resolved", {}).values() for s in c})} for t in pr["targets"]]
        row["packages"] = [p["kind"] for p in pr["packages"]]
        row["unsupported"] = sorted({u["kind"] for u in plan["unsupported"]})
        row["pif"] = {}
        for t in pr["targets"]:
            if t.get("product_type") != "com.apple.product-type.application": continue
            if "iphoneos" not in {s for c in t["resolved"].values() for s in c}:
                row["pif"][t["name"]] = "not checked here: no iphoneos configuration (this 3.INIX-520 record checks iOS device PIFs only; corpus_build.py builds every platform, 3.INIX-537: %s)" % ", ".join(sorted({s for c in t["resolved"].values() for s in c}))
                continue
            if not opt("--sdk-manifest"): continue
            rc, err = py("to_pif.py", "--project", os.path.join(srcroot, pin["name"], rel), "--target", t["name"], "--config", "Debug",
                         "--sdk-manifest", opt("--sdk-manifest"), "--triple", "arm64-apple-ios", "--host-swift-bin", opt("--host-swift-bin"),
                         "--out", os.path.join(out, "pif", slug, t["name"].replace("/", "_")))
            row["pif"][t["name"]] = "ok" if not rc else err
        res.append(row)
json.dump({"schema": "xcodeproj-corpus-linux-v1", "results": res}, open(os.path.join(out, "corpus-linux.json"), "w"), indent=1)
for r in res: print(r["slug"], r["ingest"], r.get("reason", ""), r.get("pif", ""))
