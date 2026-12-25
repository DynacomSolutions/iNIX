#!/usr/bin/env python3
"""4.INIX-550, 4.INIX-561: compare the built-in settings ingest models (a cell's "builtins", from `ingest.py --builtins TARGET`) with the Mac oracle
(`xcodebuild -showBuildSettings -json`, corpus_oracle.py captures) for the settings the project never names.

  builtins_compare.py PLANS_DIR ORACLE_DIR OUT.json [--summary]
--summary writes counts in place of the lists of matching, host and missing settings.
Two targets per platform: Alamofire's framework targets, each with its device and simulator SDK (-sdk captures), and Mac Catalyst (the iOS
target's generic platform=macOS capture); and (4.INIX-561) Nuke's multiplatform framework target on its 9 SDKs, and the Kingfisher-Demo iOS
application on iphoneos, iphonesimulator and Mac Catalyst (Nuke's platform=macOS capture is its own macOS); and SwiftyJSON's SwiftLint, an
aggregate target, on macosx; and (4.INIX-575) ReactiveSwift's five framework targets, each with its device and simulator SDK (and
Mac Catalyst for ReactiveSwift-iOS), ingested with its submodules. Debug and Release. The platform data must be Apple's for both Xcodes (--platform-data; Xcode 27's from the Cirrus image
with scripts/sdk/lazy_xcode.py plists, 4.INIX-561). A setting the project names (it is in the cell's "settings") is
corpus_compare.py's; every other setting the oracle shows is compared here and lands in one bucket:
  match        ingest's value is the oracle's (a reference to a host input is replaced by the oracle's value of it first)
  host         a host input or a value made from one (swb_builtins.HOST_INPUTS, or a path of the Mac, its Xcode or its derived data)
  differs      ingest has a different value
  missing      ingest has no value
  refused      differs or missing, for a stated reason (REFUSED): what decides the value is not in swift-build 495f7280 or not on Linux
Plans without "builtins" (ingest before 4.INIX-550) have no value for any of them. Stdlib only.
"""
import json, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import swb_builtins

ALL = ("iphoneos", "iphonesimulator", "macosx", "appletvos", "appletvsimulator", "watchos", "watchsimulator", "xros", "xrsimulator")
CELLS = [(slug, t, s) for slug, t, sdks in (
    ("Alamofire__Alamofire.xcodeproj", "Alamofire iOS", ("iphoneos", "iphonesimulator", "maccatalyst")),
    ("Alamofire__Alamofire.xcodeproj", "Alamofire macOS", ("macosx",)),
    ("Alamofire__Alamofire.xcodeproj", "Alamofire tvOS", ("appletvos", "appletvsimulator")),
    ("Alamofire__Alamofire.xcodeproj", "Alamofire watchOS", ("watchos", "watchsimulator")),
    ("Alamofire__Alamofire.xcodeproj", "Alamofire visionOS", ("xros", "xrsimulator")),
    ("Nuke__Nuke.xcodeproj", "Nuke", ALL),
    ("Kingfisher__Demo_Kingfisher-Demo.xcodeproj", "Kingfisher-Demo", ("iphoneos", "iphonesimulator", "maccatalyst")),
    ("SwiftyJSON__SwiftyJSON.xcodeproj", "SwiftLint", ("macosx",)),
    # 4.INIX-575: ReactiveSwift's per-platform framework targets, ingested with its submodules (Carthage/Checkouts/xcconfigs, corpus_clone.py)
    ("ReactiveSwift__ReactiveSwift.xcodeproj", "ReactiveSwift-iOS", ("iphoneos", "iphonesimulator", "maccatalyst")),
    ("ReactiveSwift__ReactiveSwift.xcodeproj", "ReactiveSwift-macOS", ("macosx",)),
    ("ReactiveSwift__ReactiveSwift.xcodeproj", "ReactiveSwift-tvOS", ("appletvos", "appletvsimulator")),
    ("ReactiveSwift__ReactiveSwift.xcodeproj", "ReactiveSwift-watchOS", ("watchos", "watchsimulator")),
    ("ReactiveSwift__ReactiveSwift.xcodeproj", "ReactiveSwift-xrOS", ("xros", "xrsimulator"))) for s in sdks]
CONFIGS = ("Debug", "Release")
REF = re.compile(r'\$\(([A-Za-z0-9_]+)\)|\$\{([A-Za-z0-9_]+)\}')
HOST_PATH = re.compile(r'/Users/|/Volumes/|/var/folders/|/Applications/Xcode|DerivedData|/private/var/')
norm = lambda v: " ".join(v.split())

# Why a setting is not modelled: (setting or regex, Xcode major or None for both) -> reason. Only a setting that differs or is missing is refused.
CLOSED = "set by Xcode's own (closed) build system, not by swift-build 495f7280"
NEWER = "Xcode 27's build service is newer than swift-build 495f7280 (the pinned source); the value or setting is not in it"
REFUSED = [
    (r"PACKAGE_TYPE", None, CLOSED + " (no swift-build spec or code names it)"),
    (r"(LINK_FILE_LIST|LM_AUX_CONST_METADATA_LIST_PATH|SWIFT_RESPONSE_FILE_PATH)_\w+", None,
     CLOSED + ": per-variant, per-architecture tool files that -showBuildSettings lists (swift-build's script environment leaves them as a FIXME, "
     "SWBCore/ShellScript.swift:170-175)"),
    (r"SUPPORTED_PLATFORMS", None, "Mac Catalyst: swift-build appends macosx to the macOS platform's SUPPORTED_PLATFORMS (Settings.swift:1520-1527), "
     "which gives 'macosx macosx'; xcodebuild shows 'macosx' once"),
    (r"AVAILABLE_PLATFORMS|SWIFT_EMIT_CONST_VALUE_PROTOCOLS|VALID_ARCHS|ARCH_COHORT_\w+|EFFECTIVE_SWIFT_VERSION|"
     r"ENABLE_HARDWARE_CHECKED_POINTER_ARITHMETIC_SLICE|ONLY_ARCH|SCANNING_PCM_KEEP_CACHE_DIRECTORY|SKIP_COPYING_TEST_FRAMEWORKS|__ARCHS__", 27, NEWER),
]

def refusal(k, xcode):
    return next((why for pat, x, why in REFUSED if (x is None or x == xcode) and re.fullmatch(pat, k)), None)

def oracle_cell(oracle, slug, config, target, sdk):
    f = "%s__%s__dest_macosx__%s.json" % (slug, config, re.sub(r'\W', '_', target)) if sdk == "maccatalyst" else "%s__%s__%s.json" % (slug, config, sdk)
    p = os.path.join(oracle, f)
    if not os.path.exists(p) or not os.path.getsize(p): return f, None
    bs = next((e["buildSettings"] for e in json.load(open(p)) if e["target"] == target), None)
    if sdk == "maccatalyst" and bs is not None and bs.get("IS_MACCATALYST") != "YES": return f, "macos"  # xcodebuild chose the target's own macOS
    return f, bs

def substitute(v, bs):
    """Innermost references first; a reference the oracle does not show is empty there (-showBuildSettings leaves out empty settings)."""
    for _ in range(10):
        if not REF.search(v): break
        v = REF.sub(lambda q: bs.get(q[1] or q[2], ""), v)
    return v

def classify(named, ing, bs):
    """One cell: every setting the oracle shows (BS, -showBuildSettings) that the project does not name (NAMED), against ingest's built-ins (ING),
    in the buckets of the module docstring. Also used by plist639.py (3.INIX-639) for the fixture App."""
    root = bs.get("SRCROOT", "\0")
    xcode = int(bs.get("XCODE_VERSION_MAJOR", "0")) // 100
    row = {"xcode": xcode, "match": [], "host": [], "differs": {}, "missing": [], "refused": {}}
    for k, o in sorted(bs.items()):
        if k in named: continue
        v = ing.get(k)
        o = norm(o.replace(root, "."))  # the project's own directory is the same on both sides
        # a host input, a value made from the Mac's paths that ingest leaves as a reference, or a tool the Mac found on its PATH (CHOWN = /usr/sbin/chown)
        if k in swb_builtins.HOST_INPUTS or HOST_PATH.search(o) and (v is None or "$(" in v) or (v and "/" not in v and o.startswith("/") and o.endswith("/" + v)):
            row["host"].append(k); continue
        if v is not None:
            v = norm(substitute(v, bs).replace(root, "."))
            if v == o: row["match"].append(k); continue
        why = refusal(k, xcode)
        if why: row["refused"][k] = why
        elif v is None: row["missing"].append(k)
        else: row["differs"][k] = {"ingest": v[:300], "xcodebuild": o[:300]}
    return row

def compare(plans, oracle):
    out = {"cells": [], "totals": {}}
    for slug, target, sdk in CELLS:
        plan = json.load(open(os.path.join(plans, slug + ".json")))
        t = next(t for t in plan["projects"][0]["targets"] if t["name"] == target)
        for config in CONFIGS:
            src, bs = oracle_cell(oracle, slug, config, target, sdk)
            cell = t.get("resolved", {}).get(config, {}).get(sdk)  # an unplanned (aggregate, before 4.INIX-561) target has none
            if bs is None or bs == "macos" or cell is None:
                why = "no oracle capture" if bs is None else "the platform=macOS capture is the target's own macOS, not Mac Catalyst" if bs == "macos" else "no plan cell"
                out["cells"].append({"target": target, "sdk": sdk, "config": config, "source": src, "not_compared": why})
                continue
            named = set(cell["settings"])
            ing = dict(cell.get("builtins", {}))
            dests = ing.pop("@destination", {})
            if sdk == "maccatalyst":  # -scheme TARGET -destination generic/platform=macOS
                ing.update(dests.get("generic", {}))
                # the overrides xcodebuild adds for a -scheme build (CLANG_COVERAGE_MAPPING, ingest.scheme_coverage, 4.INIX-575)
                ing.update(next((sc.get("build_overrides", {}) for sc in plan["projects"][0].get("schemes", []) if sc["name"] == target), {}))
            out["cells"].append(dict({"target": target, "sdk": sdk, "config": config, "source": src}, **classify(named, ing, bs)))
    rows = [r for r in out["cells"] if "not_compared" not in r]
    out["totals"] = {b: sum(len(r[b]) for r in rows) for b in ("match", "host", "differs", "missing", "refused")}
    out["totals"]["compared"] = out["totals"]["match"] + out["totals"]["differs"] + out["totals"]["missing"] + out["totals"]["refused"]
    out["totals"]["refused_by_reason"] = {}
    for r in rows:
        for why in r["refused"].values(): out["totals"]["refused_by_reason"][why] = out["totals"]["refused_by_reason"].get(why, 0) + 1
    out["totals"]["cells"] = len(rows)
    return out

def summary(res):
    """The result with counts in place of the lists of matching, host and missing settings; the missing ones are listed once, in the totals."""
    rows = [r for r in res["cells"] if "not_compared" not in r]
    cells = [dict(r, match=len(r["match"]), host=len(r["host"]), missing=len(r["missing"])) if "not_compared" not in r else r for r in res["cells"]]
    return {"cells": cells, "totals": dict(res["totals"], missing_settings=sorted({k for r in rows for k in r["missing"]}))}

if __name__ == "__main__":
    plans, oracle, dst = sys.argv[1:4]
    res = compare(plans, oracle)
    json.dump(summary(res) if "--summary" in sys.argv[4:] else res, open(dst, "w"), indent=1, sort_keys=True)
    for r in res["cells"]:
        if "not_compared" in r: print(r["target"], r["sdk"], r["config"], "not compared:", r["not_compared"]); continue
        print(r["target"], r["sdk"], r["config"], len(r["match"]), "match", len(r["differs"]), "differ", len(r["missing"]), "missing", len(r["refused"]), "refused",
              len(r["host"]), "host")
    t = res["totals"]
    print("total", t["cells"], "cells", t["compared"], "compared", t["match"], "match", t["compared"] - t["match"], "differences:", t["differs"], "differ",
          t["missing"], "missing", t["refused"], "refused (stated reason);", t["host"], "host inputs not compared")
