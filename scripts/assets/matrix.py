#!/usr/bin/env python3
"""Capability matrix for 4.INIX-018: compile each fixture asset with the Linux tools and compare with the actool oracle.
Usage: matrix.py --fixtures DIR --oracle DIR --assetkit BIN --viraptor BIN --work DIR --out matrix.json
The oracle dir comes from extract_oracle.py (one DIR/<platform>--<asset>/car/Assets.car per asset)."""
import argparse, hashlib, json, os, re, shutil, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import car

PLAT = {"ios": ("iphoneos", "iphone", "18.0"), "macos": ("macosx", "mac", "14.0"), "tvos": ("appletvos", "tv", "17.0"), "watchos": ("watchos", "watch", "10.0"), "visionos": ("xros", "vision", "1.0")}

def run(argv, tmo=120):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=tmo)
        return p.returncode, (p.stdout + p.stderr)
    except subprocess.TimeoutExpired: return 124, "timeout"

def reason(out):
    m = re.search(r"(Fatal error: [^\n]{0,400}|error: [^\n]{0,300})", out)
    return re.sub(r"/\S*/([^/\s]+)", r"\1", m.group(1))[:300] if m else "no Assets.car emitted, no diagnostic"

def main():
    ap = argparse.ArgumentParser(); [ap.add_argument("--" + n, required=True) for n in ("fixtures", "oracle", "assetkit", "viraptor", "work", "out")]; a = ap.parse_args()
    res = {}
    for d in sorted(os.listdir(a.oracle)):
        if "--" not in d: continue
        plat, asset = d.split("--", 1); ref = f"{a.oracle}/{d}/car/Assets.car"
        if not os.path.exists(ref): res[d] = {"oracle": "no car (actool produced none)"}; continue
        src = f"{a.fixtures}/{plat}.xcassets/{asset}"
        if not os.path.isdir(src) or not os.listdir(src) or asset == "Namespaced": res[d] = {"oracle": "no content"}; continue
        ocar = car.parse(open(ref, "rb").read())
        t = f"{a.work}/{d}.xcassets"; shutil.rmtree(t, ignore_errors=True); os.makedirs(t)
        shutil.copy(f"{a.fixtures}/{plat}.xcassets/Contents.json", t); shutil.copytree(src, f"{t}/{asset}")
        e = {"oracle": {"renditions": len(ocar["renditions"]), "sha256": hashlib.sha256(open(ref, "rb").read()).hexdigest()}}
        p, dev, mdt = PLAT[plat]; icon = ["--app-icon", asset.rsplit(".", 1)[0]] if asset.endswith((".appiconset", ".brandassets", ".solidimagestack")) else []
        devs = sum((["--target-device", x] for x in (dev, "ipad") if dev != "iphone" or x), []) if dev == "iphone" else ["--target-device", dev]
        for tool, cmd in (("assetkit", [a.assetkit, t, f"{a.work}/{d}.ak", mdt]), ("viraptor", [a.viraptor, "--compile", f"{a.work}/{d}.va", "--platform", p, "--minimum-deployment-target", mdt, *devs, *icon, "--output-partial-info-plist", f"{a.work}/{d}.va/p.plist", "--errors", "--warnings", t])):
            out = f"{a.work}/{d}." + ("ak" if tool == "assetkit" else "va"); shutil.rmtree(out, ignore_errors=True); os.makedirs(out)
            rc, log = run(cmd)
            f = f"{out}/Assets.car"
            if rc != 0 or not os.path.exists(f): e[tool] = {"write": False, "why": reason(log)}; continue
            try: mine = car.parse(open(f, "rb").read())
            except Exception as x: e[tool] = {"write": True, "parse": False, "why": str(x)[:120]}; continue
            c1, c2 = car.compare(ocar, mine), car.compare(ocar, mine, True)
            e[tool] = {"write": True, "parse": True, "renditions": len(mine["renditions"]), "keys_equal": c1["identical"], "keys_layout_equal": c2["identical"],
                       "byte_equal": hashlib.sha256(open(f, "rb").read()).hexdigest() == e["oracle"]["sha256"], "missing": len(c1["only_a"]), "extra": len(c1["only_b"]), "sample_missing": c1["only_a"][:2], "sample_extra": c1["only_b"][:2]}
        res[d] = e
    # Icon Composer .icon: whole-catalogue oracle run, viraptor only (AssetKit has no .icon support)
    ref = f"{a.oracle}/ios-whole-iconcomposer/car/Assets.car"
    if os.path.exists(ref):
        o = f"{a.work}/icon.va"; shutil.rmtree(o, ignore_errors=True); os.makedirs(o)
        rc, log = run([a.viraptor, "--compile", o, "--platform", "iphoneos", "--minimum-deployment-target", "26.0", "--target-device", "iphone", "--target-device", "ipad", "--app-icon", "AppIcon", "--output-partial-info-plist", f"{o}/p.plist", f"{a.fixtures}/icon/AppIcon.icon"])
        e = {"oracle": {"note": "AppIcon rows of ios-whole-iconcomposer"}, "assetkit": {"write": False, "why": ".icon not supported"}}
        if os.path.exists(f"{o}/Assets.car"):
            oc = car.parse(open(ref, "rb").read()); oc["renditions"] = [r for r in oc["renditions"] if (r["facet"] or r["name"]).startswith("AppIcon")]
            mine = car.parse(open(f"{o}/Assets.car", "rb").read()); c1 = car.compare(oc, mine)
            e["oracle"]["renditions"] = len(oc["renditions"])
            e["viraptor"] = {"write": True, "parse": True, "renditions": len(mine["renditions"]), "keys_equal": c1["identical"], "keys_layout_equal": False, "byte_equal": False, "common": c1["common"], "missing": len(c1["only_a"]), "extra": len(c1["only_b"])}
        else: e["viraptor"] = {"write": False, "why": reason(log)}
        res["icon--AppIcon.icon"] = e
    json.dump(res, open(a.out, "w"), indent=1, sort_keys=True)
    for d, e in res.items():
        print(d, "|", *(f"{t}:{'W' if e.get(t, {}).get('write') else '-'}{'K' if e.get(t, {}).get('keys_equal') else '-'}{'L' if e.get(t, {}).get('keys_layout_equal') else '-'}{'B' if e.get(t, {}).get('byte_equal') else '-'}" for t in ("assetkit", "viraptor")))

if __name__ == "__main__": main()
