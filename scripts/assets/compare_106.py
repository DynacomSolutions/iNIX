#!/usr/bin/env python3
"""4.INIX-106: compare the Xcode 27 actool oracle with the Xcode 26 one.
Usage: compare_106.py OLD_DIR NEW_DIR [--out summary.json]   (both from extract_oracle.py; OLD_DIR is examples/asset-oracle)
Per run directory present in both: exit code, normalised actool.log lines, partial.plist, Assets.car bytes, CoreUI version, key format,
rendition keys (car.compare, identifier and atlas dimensions dropped), per-rendition CSI size, and the assetutil --info entries."""
import json, os, re, sys, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import car
rd = lambda p: open(p, "rb").read() if os.path.exists(p) else None
def log_lines(b):  # drop the runner path prefix; the order of warnings differs between runs
    return collections.Counter(re.sub(r"^/Users/[^/]+/\S*?/(examples|out|work)/", r"\1/", l) for l in (b or b"").decode("utf-8", "replace").splitlines() if l.strip())
def ent(e): return json.dumps({k: v for k, v in e.items()}, sort_keys=True)

def run(old, new, d):
    o, n = f"{old}/{d}", f"{new}/{d}"; r = {"exit": [(rd(f"{o}/exit.txt") or b"?").decode().strip(), (rd(f"{n}/exit.txt") or b"?").decode().strip()]}
    lo, ln = log_lines(rd(f"{o}/actool.log")), log_lines(rd(f"{n}/actool.log")); r["log_only_old"] = sorted((lo - ln).elements()); r["log_only_new"] = sorted((ln - lo).elements())
    r["partial_plist_equal"] = rd(f"{o}/partial.plist") == rd(f"{n}/partial.plist") if os.path.exists(f"{o}/partial.plist") else None
    ja, jb = json.loads(rd(f"{o}/assetutil.json") or b"[]"), json.loads(rd(f"{n}/assetutil.json") or b"[]")
    ha, hb = (ja[0] if ja else {}), (jb[0] if jb else {})
    r["assetutil_header_changed"] = {k: [ha.get(k), hb.get(k)] for k in sorted(set(ha) | set(hb)) if ha.get(k) != hb.get(k) and k != "Timestamp"}
    nd = lambda e: {k: v for k, v in e.items() if k != "SHA1Digest"}  # the payload digest is reported apart
    ea, eb = collections.Counter(ent(nd(e)) for e in ja[1:]), collections.Counter(ent(nd(e)) for e in jb[1:])
    r["assetutil_entries"] = [len(ja) - 1, len(jb) - 1]; r["assetutil_entries_equal_ignoring_digest"] = ea == eb
    da, db = collections.Counter(ent(e) for e in ja[1:]), collections.Counter(ent(e) for e in jb[1:]); r["assetutil_entries_equal"] = da == db
    r["assetutil_digest_changed"] = sum((da - db).values()) if ea == eb else None
    r["assetutil_only_old"] = [json.loads(x).get("Name") for x in sorted((ea - eb).elements())][:10]; r["assetutil_only_new"] = [json.loads(x).get("Name") for x in sorted((eb - ea).elements())][:10]
    fa, fb = {k for e in ja[1:] for k in e}, {k for e in jb[1:] for k in e}; r["assetutil_fields_added"] = sorted(fb - fa); r["assetutil_fields_removed"] = sorted(fa - fb)
    co, cn = rd(f"{o}/car/Assets.car"), rd(f"{n}/car/Assets.car")
    if co is None or cn is None: r["car"] = "missing " + ("old" if co is None else "new"); return r
    a, b = car.parse(co), car.parse(cn)
    r["car_bytes"] = [len(co), len(cn)]; r["car_identical"] = co == cn
    if len(co) == len(cn): r["differing_bytes"] = sum(x != y for x, y in zip(co, cn))  # same-size cars: how much of the file differs (header version, authoring strings, timestamp)
    r["coreui"] = [a["header"]["coreui"], b["header"]["coreui"]]; r["storage"] = [a["header"]["storage"], b["header"]["storage"]]
    r["keyformat_equal"] = a["keyformat"] == b["keyformat"]; r["vars_equal"] = a["vars"] == b["vars"]; r["appearances_equal"] = a["appearances"] == b["appearances"]
    r["renditions"] = [len(a["renditions"]), len(b["renditions"])]
    c, cd = car.compare(a, b), car.compare(a, b, True)
    r["keys_equal"] = c["identical"]; r["keys_layout_pixel_equal"] = cd["identical"]; r["only_old"] = c["only_a"]; r["only_new"] = c["only_b"]
    ids = lambda c_: collections.Counter((x["facet"] or x["name"], json.dumps(sorted(x["key"].items())), x["layout"], x["pixel_format"], x["width"], x["height"], x["bytes"]) for x in c_["renditions"])
    r["csi_header_and_size_equal"] = ids(a) == ids(b)
    r["rendition_size_changed"] = sum((collections.Counter(x["bytes"] for x in a["renditions"]) - collections.Counter(x["bytes"] for x in b["renditions"])).values())
    return r

if __name__ == "__main__":
    old, new = sys.argv[1:3]; out = sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else None
    dirs = sorted(d for d in os.listdir(new) if os.path.isdir(f"{new}/{d}") and os.path.isdir(f"{old}/{d}"))
    res = {d: run(old, new, d) for d in dirs}
    res = {"runs": len(dirs), "only_new_dirs": sorted(d for d in os.listdir(new) if os.path.isdir(f"{new}/{d}") and not os.path.isdir(f"{old}/{d}")), "per_run": res}
    if out: json.dump(res, open(out, "w"), indent=1, sort_keys=True)
    pr = res["per_run"]; k = lambda f: sum(1 for v in pr.values() if f(v))
    print("runs", len(pr), "| car byte-identical", k(lambda v: v.get("car_identical")), "| old car not committed", k(lambda v: v.get("car", "").startswith("missing old")), "| exit differs", k(lambda v: v["exit"][0] != v["exit"][1]),
          "| keys equal", k(lambda v: v.get("keys_equal")), "| keys+layout+pixel equal", k(lambda v: v.get("keys_layout_pixel_equal")), "| csi header+size equal", k(lambda v: v.get("csi_header_and_size_equal")),
          "| assetutil entries equal", k(lambda v: v.get("assetutil_entries_equal")), "| equal ignoring digest", k(lambda v: v.get("assetutil_entries_equal_ignoring_digest")), "| log differs", k(lambda v: v["log_only_old"] or v["log_only_new"]),
          "| partial plist differs", k(lambda v: v["partial_plist_equal"] is False), "| coreui", sorted({tuple(v["coreui"]) for v in pr.values() if "coreui" in v}))
