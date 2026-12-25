#!/usr/bin/env python3
"""INIX-100: compare ingest.py's resolved settings with real `xcodebuild -showBuildSettings -json` output.

  compare_xcodebuild.py                       offline: ingest.py against the committed corpus (CI)
  compare_xcodebuild.py --capture DIR --record   trim the files captured by the xcodebuild-oracle workflow
                                              to the keys ingest.py claims and rewrite the corpus of that Xcode
  compare_xcodebuild.py --self-test           offline comparison plus a mutant that must be rejected
  --corpus FILE                               another corpus file (each mode); --record without it picks the corpus of the
                                              captured Xcode major version
Corpora: examples/xcodeproj-fixtures/xcodebuild/expected.json (Xcode 26) and expected-xcode27.json (Xcode 27, 9.INIX-585,
3.INIX-639); offline mode and the self-test check both. Exit 1 on any difference. Stdlib only.
"""
import copy, json, os, re, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ingest

FIXTURES = os.path.join(HERE, "..", "..", "examples", "xcodeproj-fixtures")
PROJECT = os.path.join(FIXTURES, "App.xcodeproj")
CORPUS = os.path.join(FIXTURES, "xcodebuild", "expected.json")
CORPORA = {"26": CORPUS, "27": os.path.join(FIXTURES, "xcodebuild", "expected-xcode27.json")}
ARCHS = ["default", "arm64", "x86_64"]
# SRCROOT is an absolute checkout path; SDKROOT is replaced by the absolute SDK path because the capture passes -sdk.
MACHINE = {"SRCROOT", "SDKROOT"}

def norm(key, value):
    if value is None: return None
    value = " ".join(value.split())
    if key == "SDK_NAME": value = re.sub(r'[0-9.]+$', '', value)  # xcodebuild reports iphonesimulator26.0
    return value

def claims(plan):
    """name -> {key: value} per (target, config, sdk, arch) that ingest.py resolves."""
    out = {}
    for t in plan["projects"][0]["targets"]:
        for config, by_sdk in t["resolved"].items():
            for sdk, cell in by_sdk.items():
                for arch in ARCHS:
                    s = {k: v for k, v in cell["settings"].items() if k not in MACHINE and not re.search(r'\$[({]', v)}
                    # Finding: showBuildSettings does not apply [arch=] conditions even with -arch (swift-build binds arch only
                    # per task), so per_arch keys are expected to show their unconditional value, or none.
                    if arch != "default":
                        for k in cell["per_arch"].get(arch, {}): s[k] = cell["settings"].get(k)
                    out["%s__%s__%s__%s" % (t["name"], config, sdk, arch)] = {k: norm(k, v) for k, v in s.items()}
    return out

def record(capdir):
    expected = {"xcodebuild": open(os.path.join(capdir, "xcodebuild-version.txt")).read().split("\n")[0].strip(),
                "build": re.sub(r'^Build version ', '', open(os.path.join(capdir, "xcodebuild-version.txt")).read().split("\n")[1].strip()),
                "cells": {}}
    for name, keys in claims(ingest.ingest(PROJECT)).items():
        path = os.path.join(capdir, name + ".json")
        if not os.path.exists(path): continue  # e.g. macosx: ingest.py resolves iphoneos and iphonesimulator only
        bs = json.load(open(path))[0]["buildSettings"]
        expected["cells"][name] = {k: norm(k, bs[k]) if k in bs else None for k in keys}
    return expected

def compare(expected):
    n, diffs = 0, []
    for name, keys in claims(ingest.ingest(PROJECT)).items():
        if name not in expected["cells"]: continue
        for k, v in keys.items():
            n += 1
            if expected["cells"][name].get(k) != v:
                diffs.append({"cell": name, "setting": k, "ingest": v, "xcodebuild": expected["cells"][name].get(k)})
    return n, diffs

def main(a):
    if "--capture" in a:
        expected = record(a[a.index("--capture") + 1])
        if "--record" in a:
            corpus = a[a.index("--corpus") + 1] if "--corpus" in a else CORPORA[expected["xcodebuild"].split()[1].split(".")[0]]
            with open(corpus, "w") as f: json.dump(expected, f, indent=1, sort_keys=True); f.write("\n")
        corpora = [expected]
    else:
        corpora = [json.load(open(p)) for p in ([a[a.index("--corpus") + 1]] if "--corpus" in a else CORPORA.values())]
    rc = 0
    for expected in corpora:
        n, diffs = compare(expected)
        if "--self-test" in a:  # teeth: a changed expectation must be reported
            bad = copy.deepcopy(expected)
            cell = next(c for c in bad["cells"].values() if "OTHER_SWIFT_FLAGS" in c)
            cell["OTHER_SWIFT_FLAGS"] += " -DMUTANT"
            assert compare(bad)[1], "mutant not rejected"
        for d in diffs[:40]: print(json.dumps(d))
        print("compare_xcodebuild (%s %s): %d comparisons in %d cells, %d differences" % (expected["xcodebuild"], expected["build"], n, len(expected["cells"]), len(diffs)))
        rc |= 1 if diffs else 0
    return rc

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
