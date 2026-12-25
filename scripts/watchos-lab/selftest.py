#!/usr/bin/env python3
"""Offline self-test for examples/watchos-lab (INIX-035): sources, bundle layouts, coverage manifest and evidence record. No SDK, Swift or network needed.

  python3 -I scripts/watchos-lab/selftest.py
Scratch goes under $INIX_TEST_TMPDIR (default: the system temporary directory) and is removed afterwards.
"""
import copy, csv, json, os, plistlib, re, shutil, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(ROOT, "scripts/bundle"))
from specs import FAMILIES, IOS_ID, bundle_specs
from common import make_macho
from assemble import assemble
from check import check
sys.path.append(os.path.join(ROOT, "scripts/lib"))
import board_refs  # rows of TASKS.md by old or new id (scripts/lib/board_refs.py)

LAB = os.path.join(ROOT, "examples/watchos-lab"); T = tempfile.mkdtemp(prefix="inix035-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
fails = []
def expect(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond: fails.append(msg)

# 1. Sources: each lab feature is present; watch code uses no iOS-only API; ShareCore is linked.
FEATURES = {"navigation": ("Sources/WatchLab/RootView.swift", "NavigationStack"), "digital-crown": ("Sources/WatchLab/CrownView.swift", "digitalCrownRotation"),
            "watchkit": ("Sources/WatchLab/CrownView.swift", "WKInterfaceDevice"), "workout": ("Sources/WatchLab/WorkoutView.swift", "HKWorkoutSession"),
            "notifications": ("Sources/WatchLab/NotificationView.swift", "UNUserNotificationCenter"), "connectivity": ("Sources/WatchLab/ConnectivityView.swift", "WCSession"),
            "complication": ("Sources/WatchLabComplication/Complication.swift", "WidgetBundle"), "shared-core": ("Sources/WatchLab/LabModel.swift", "import ShareCore"),
            "companion": ("Sources/WatchLabCompanion/CompanionApp.swift", "WCSession")}
IOS_ONLY = re.compile(r"import\s+(CoreTelephony|ARKit|WebKit|MessageUI|SafariServices|UIKit|AppKit)\b|\bUIApplication\b|\bUIDevice\b")
def feature_errors(read):
    errs = [f"{k}: {pat} not in {f}" for k, (f, pat) in FEATURES.items() if pat not in read(f)]
    for t in ("WatchLab", "WatchLabComplication"):
        for f in sorted(os.listdir(os.path.join(LAB, "Sources", t))):
            if IOS_ONLY.search(read(f"Sources/{t}/{f}")): errs.append(f"iOS-only API in Sources/{t}/{f}")
    return errs
rd = lambda f: open(os.path.join(LAB, f), encoding="utf-8").read()
expect(feature_errors(rd) == [], f"lab sources carry all {len(FEATURES)} features and no iOS-only API {feature_errors(rd)}")
expect(any("iOS-only" in e for e in feature_errors(lambda f: rd(f) + "\nimport WebKit\n")), "mutant: import WebKit in watch code is rejected")
expect(any("iOS-only" in e for e in feature_errors(lambda f: rd(f) + "\nlet a = UIApplication.shared\n")), "mutant: UIApplication in watch code is rejected")
expect(any("digitalCrownRotation" in e for e in feature_errors(lambda f: rd(f).replace("digitalCrownRotation", "x"))), "mutant: missing Digital Crown is rejected")
pkg = rd("Package.swift")
expect('.package(path: "../shared-core")' in pkg and pkg.count('package: "shared-core"') == 3, "Package.swift links the three targets to ../shared-core")

# 2. Bundles from synthetic Mach-O files (real ones: build.py).
SDK = {p: {"canonical": f"{p}27.0", "version": "27.0"} for p in ("iphoneos", "iphonesimulator", "watchos", "watchsimulator")}
n = [0]
def exe(platform, minos, deps=(), rpaths=()):
    n[0] += 1; f = os.path.join(T, f"bin{n[0]}"); open(f, "wb").write(make_macho(platform, deps, rpaths, minos)); return f
def lab_assets(plat):
    """Assets.car and partial plist for examples/watchos-lab/Assets.xcassets from the INIX-078 actool stand-in (INIX-141 writer)."""
    od = os.path.join(T, "assets-" + plat)
    if os.path.isfile(od + "/Assets.car"): return {"car": od + "/Assets.car", "plist": od + ".plist"}
    r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "scripts/swiftbuild/standins/actool.py"), os.path.join(LAB, "Assets.xcassets"), "--compile", od, "--platform", plat,
        "--minimum-deployment-target", "10.0", "--target-device", "watch", "--app-icon", "AppIcon", "--complication", "Complication", "--output-partial-info-plist", od + ".plist"], capture_output=True, text=True)
    expect(r.returncode == 0, f"{plat}: the actool stand-in compiles the lab catalogue {r.stderr[-200:]}")
    return {"car": od + "/Assets.car", "plist": od + ".plist"}
def specs(fam):
    ip, wp = FAMILIES[fam]
    return bundle_specs(fam, exe(ip, (17, 0), rpaths=["@executable_path/Frameworks"]), exe(wp, (26, 0), rpaths=["@executable_path/Frameworks"]), exe(wp, (26, 0), rpaths=["@executable_path/../../Frameworks"]), SDK, "26.0", lab_assets(wp))
def build(spec, tag): out = os.path.join(T, tag); shutil.rmtree(out, ignore_errors=True); os.makedirs(out); return assemble(spec, out)
bad = lambda path: [k for k, v in check(path).items() if not v]
try:
    for fam in FAMILIES:
        built = {v: build(s, f"{fam}-{v}") for v, s in specs(fam).items()}
        for v, p in built.items(): expect(not bad(p), f"{fam} {v} bundle passes ({len(check(p))} checks)")
        w = lambda v: plistlib.load(open(os.path.join(built[v], "Info.plist" if v == "standalone" else "Watch/WatchLab.app/Info.plist"), "rb"))
        sa = w("standalone")
        expect(sa.get("WKWatchOnly") is True and "WKCompanionAppBundleIdentifier" not in sa and "WKRunsIndependentlyOfCompanionApp" not in sa, f"{fam} standalone: WKWatchOnly, no companion keys")
        c, i = w("companion"), w("companion-independent")
        expect(c["WKCompanionAppBundleIdentifier"] == IOS_ID and "WKRunsIndependentlyOfCompanionApp" not in c and "WKWatchOnly" not in c, f"{fam} companion: companion identifier, not independent")
        expect(i["WKCompanionAppBundleIdentifier"] == IOS_ID and i["WKRunsIndependentlyOfCompanionApp"] is True, f"{fam} companion-independent: companion identifier and independent flag")
        expect("NSHealthShareUsageDescription" in c and c["WKBackgroundModes"] == ["workout-processing"], f"{fam} watch app declares HealthKit usage and workout background mode")
        expect(c["CFBundleIcons"]["CFBundlePrimaryIcon"]["CFBundleIconName"] == "AppIcon" and c["CLKComplicationDefaultImagesAssetName"] == "Complication", f"{fam} watch Info.plist carries the icon and complication keys of the actool partial plist")
        for v, rel in (("standalone", "Assets.car"), ("companion", "Watch/WatchLab.app/Assets.car")):
            expect(os.path.isfile(os.path.join(built[v], rel)) and any(k.endswith("Assets.car parses and holds renditions") and ok for k, ok in check(built[v]).items()), f"{fam} {v} bundle holds a readable Assets.car")
        def edit_info(label, fn, want):
            d = os.path.join(T, f"ed-{fam}-{label}"); shutil.copytree(built["companion"], d + "/WatchLabCompanion.app", symlinks=True); f = d + "/WatchLabCompanion.app/Watch/WatchLab.app/Info.plist"
            i = plistlib.load(open(f, "rb")); fn(i); plistlib.dump(i, open(f, "wb"), fmt=plistlib.FMT_BINARY)
            expect(any(want in b for b in bad(d + "/WatchLabCompanion.app")), f"{fam} mutant: {label} is rejected ({want})")
        edit_info("icon name absent from Assets.car", lambda i: i["CFBundleIcons"]["CFBundlePrimaryIcon"].update(CFBundleIconName="NoSuchIcon"), "is an app icon in Assets.car")
        edit_info("complication set absent from Assets.car", lambda i: i.update(CLKComplicationDefaultImagesAssetName="NoSuchSet"), "has images in Assets.car")
        # Wrong embedding locations are rejected.
        def mut(label, src, dst, want):
            d = os.path.join(T, f"mut-{fam}-{label}"); shutil.copytree(built["companion"], d + "/WatchLabCompanion.app", symlinks=True); app = d + "/WatchLabCompanion.app"
            os.makedirs(os.path.dirname(f"{app}/{dst}"), exist_ok=True); shutil.move(f"{app}/{src}", f"{app}/{dst}")
            expect(any(want in b for b in bad(app)), f"{fam} mutant: {label} is rejected ({want})")
        mut("watch app in PlugIns", "Watch/WatchLab.app", "PlugIns/WatchLab.app", "sits in")
        mut("watch app in Frameworks", "Watch/WatchLab.app", "Frameworks/WatchLab.app", "sits in")
        mut("watch app at the root", "Watch/WatchLab.app", "WatchLab.app", "sits in")
        mut("complication beside the watch app", "Watch/WatchLab.app/PlugIns/Complication.appex", "Watch/Complication.appex", "sits in")
        mut("complication in the iOS PlugIns", "Watch/WatchLab.app/PlugIns/Complication.appex", "PlugIns/Complication.appex", "Mach-O platform id")
        # The assembler refuses a mismatched family and a watch app inside a watch app.
        other = "sim" if fam == "device" else "device"; s = specs(fam)["companion"]; s["watch"][0]["platform"] = FAMILIES[other][1]
        try: build(s, "pair"); refused = False
        except ValueError: refused = True
        expect(refused, f"{fam} assembler refuses a {FAMILIES[other][1]} app in a {FAMILIES[fam][0]} app")
        s = specs(fam)["standalone"]; s["watch"] = [specs(fam)["standalone"]]
        try: build(s, "nest"); refused = False
        except ValueError: refused = True
        expect(refused, f"{fam} assembler refuses a watch app inside a watch app")
finally:
    shutil.rmtree(T, ignore_errors=True)

# 3. Coverage manifest and evidence.
def validate(m, ev):
    errs = []
    rows = {r["id"]: r for r in csv.DictReader(open(os.path.join(ROOT, m["inventory"]), encoding="utf-8"))}
    owned = {k for k, r in rows.items() if m["owner"] in r["owning_row"]}
    covered = {f["csv_id"] for f in m["features"] if f.get("csv_id")}
    errs += [f"inventory row {k} has no feature" for k in sorted(owned - covered)] + [f"csv_id {k} is not owned by {m['owner']}" for k in sorted(covered - owned)]
    outs = {o["id"] for o in ev["outputs"]}; neg = {x["id"]: x["result"] for x in ev["negative_tests"]}
    for s, d in m["slices"].items():
        if d["output"] not in outs: errs.append(f"slice {s}: output {d['output']} not in the evidence record")
    for f in m["features"]:
        for sl, st in f["status"].items():
            if st not in ("cross-compiled", "not-run"): errs.append(f"{f['id']}: status {st}")
            if sl != "runtime" and sl not in m["slices"]: errs.append(f"{f['id']}: unknown slice {sl}")
            if st == "cross-compiled" and sl in m["slices"] and m["slices"][sl]["output"] not in outs: errs.append(f"{f['id']}: {sl} claimed without a linked output")
        if f["status"].get("runtime") != "not-run": errs.append(f"{f['id']}: runtime must be not-run")
        for s in f["symbols"]:
            if not re.search(r"\b" + re.escape(s["name"]) + r"\b", open(os.path.join(ROOT, m["package"], s["file"]), encoding="utf-8").read()): errs.append(f"{f['id']}: symbol {s['name']} not in {s['file']}")
    tasks = board_refs.load_optional(ROOT)
    for g in m["gaps"]:
        if not board_refs.exists(tasks, g["row"]): errs.append(f"gap row {g['row']} is not on the board")
        if g.get("negative") and neg.get(g["negative"]) != "pass": errs.append(f"gap {g['row']}: negative test {g['negative']} not recorded as reproduced")
    return errs
m = json.load(open(os.path.join(LAB, "coverage.json"))); ev = json.load(open(os.path.join(ROOT, m["evidence"])))
expect(validate(m, ev) == [], f"coverage manifest is consistent with the evidence record {validate(m, ev)}")
def mutant(label, fn, want):
    x = copy.deepcopy(m); fn(x); errs = validate(x, ev); expect(any(want in e for e in errs), f"mutant: {label} is rejected")
mutant("owned inventory row dropped", lambda x: x["features"].pop(0), "has no feature")
mutant("claim without a linked output", lambda x: x["slices"]["device-arm64"].update(output="nope"), "not in the evidence record")
mutant("unknown status", lambda x: x["features"][0]["status"].update({"device-arm64": "host-tested"}), "status host-tested")
mutant("runtime claimed", lambda x: x["features"][0]["status"].update(runtime="cross-compiled"), "runtime must be not-run")
mutant("missing symbol", lambda x: x["features"][0]["symbols"].append({"name": "NoSuchSymbol", "file": x["features"][0]["symbols"][0]["file"]}), "NoSuchSymbol")
mutant("gap row invalid", lambda x: x["gaps"][0].update(row="not-a-row"), "not on the board")
expect(ev["source"]["dirty"] is False and ev["investigation_id"] == "INIX-035" and all(x["result"] == "pass" for x in ev["negative_tests"]), "evidence: committed source, INIX-035, all negative tests as expected")
sys.exit(1 if fails else print(f"selftest passed") or 0)
