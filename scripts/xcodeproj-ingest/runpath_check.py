#!/usr/bin/env python3
"""4.INIX-561, 4.INIX-575: check ingest.py's linked run paths (a link step's "linked_run_paths") against an xcodebuild run-path oracle.

  runpath_check.py EVIDENCE.json --xcode-version V [--sdk-data iphonesimulator=PATH.sdk] [--sdk-data iphoneos=PATH.sdk]
  runpath_check.py --self-test   the four evidence files, with the iphoneos and iphonesimulator SDKSettings.json values the rule reads (the same in
                                 the Xcode 26.0 and 27.0 SDKs: SwiftOSRuntimeMinimumDeploymentTarget 12.2, SwiftConcurrencyMinimumDeploymentTarget 15.0,
                                 SwiftSpanMinimumDeploymentTarget 26.0)
EVIDENCE.json: the LC_RPATH list of the fixture App (examples/xcodeproj-fixtures, iphonesimulator, Debug) that the xcodebuild-oracle workflow's
run-path suite captured, for the two variants it builds: "main" (App/main.swift) and "lib" (main.swift replaced by an @main Entry.swift);
docs/research/evidence/inix-561/runpath-xcode26.json and -xcode27.json (runs 41118902625 and 41118907784, Xcode 26.0 17A324 and 27.0 27A266a). The build directory is written as
$(BUILT_PRODUCTS_DIR). The lib variant is made here as the workflow makes it, on a copy of the fixture (our own data). Exit 1 on a difference.
4.INIX-575 evidence (docs/research/evidence/inix-575/runpath-xcode26.json and -xcode27.json, the runpath575 suite, oracle575.sh) has "cells" keyed
VARIANT/SDK/CONFIGURATION for iphonesimulator and iphoneos, Debug and Release, and a third variant dt26: main with IPHONEOS_DEPLOYMENT_TARGET=26.0
(the oracle passes it on the command line; here Config/Common.xcconfig, which gives the App target its 17.0, says 26.0 instead).
Stdlib only.
"""
import json, os, re, shutil, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ingest  # noqa: E402

FIXTURE = os.path.join(HERE, "..", "..", "examples", "xcodeproj-fixtures")


def variant(root, v):
    """The workflow's variants: lib renames App/main.swift to Entry.swift (an @main type) in the sources and the pbxproj."""
    if v == "main": return
    if v == "dt26":
        x = os.path.join(root, "Config", "Common.xcconfig")
        txt = open(x, encoding="utf-8").read()
        assert "IPHONEOS_DEPLOYMENT_TARGET = 17.0" in txt
        open(x, "w", encoding="utf-8").write(txt.replace("IPHONEOS_DEPLOYMENT_TARGET = 17.0", "IPHONEOS_DEPLOYMENT_TARGET = 26.0"))
        return
    os.rename(os.path.join(root, "App", "main.swift"), os.path.join(root, "App", "Entry.swift"))
    with open(os.path.join(root, "App", "Entry.swift"), "w") as f:
        f.write("import Core\nimport LocalKit\n\n@main struct Entry {\n    static func main() { print(coreGreeting(), localKitName()) }\n}\n")
    pb = os.path.join(root, "App.xcodeproj", "project.pbxproj")
    txt = open(pb, encoding="utf-8").read().replace("main.swift", "Entry.swift")
    open(pb, "w", encoding="utf-8").write(txt)


EVIDENCE = os.path.join(HERE, "..", "..", "docs", "research", "evidence")
ST = {"SwiftOSRuntimeMinimumDeploymentTarget": "12.2", "SwiftConcurrencyMinimumDeploymentTarget": "15.0", "SwiftSpanMinimumDeploymentTarget": "26.0",
      "DefaultDeploymentTarget": "26.0"}
SELF = {b: ("(self-test)", {"SupportedTargets": {b: ST}}) for b in ("iphonesimulator", "iphoneos")}


def cells(ev):
    """(variant, sdk, configuration, wanted LC_RPATH) of either evidence format."""
    if "cells" in ev:
        return [tuple(k.split("/")) + (c["LC_RPATH"],) for k, c in sorted(ev["cells"].items())]
    return [(v, ev["sdk"], ev["configuration"], w["LC_RPATH"]) for v, w in sorted(ev["variants"].items())]


def main(a):
    ev = json.load(open(a[0]))
    kw, sdk_data = {}, {}
    for k, val in zip(a[1::2], a[2::2]):
        if k == "--sdk-data":
            base, path = val.split("=", 1)
            sdk_data[base] = (path, json.load(open(os.path.join(path, "SDKSettings.json"))))
        else: kw[k] = val
    sdk_data = sdk_data or SELF
    bad, plans, cs = 0, {}, cells(ev)
    for v in sorted({c[0] for c in cs}):
        tmp = tempfile.mkdtemp(prefix="runpath-")
        try:
            root = os.path.join(tmp, "f"); shutil.copytree(FIXTURE, root); variant(root, v)
            plans[v] = ingest.ingest(os.path.join(root, "App.xcodeproj"), sdk_data=sdk_data, xcode_version=kw["--xcode-version"])
        finally:
            shutil.rmtree(tmp)
    for v, sdk, cfg, want in cs:
        t = next(t for t in plans[v]["projects"][0]["targets"] if t["name"] == "App")
        lk = t["resolved"][cfg][sdk]["link"]
        ok = lk["linked_run_paths"] == want
        bad += not ok
        print(("ok   " if ok else "DIFF ") + "%s %s/%s/%s: xcodebuild %s, ingest %s (%s)" % (ev["xcode"], v, sdk, cfg, want, lk["linked_run_paths"], "; ".join(lk["linked_run_paths_rules"])))
    print("runpath_check: %s (run %s), %d cells, %d differences" % (ev["xcode"], ev["run"], len(cs), bad))
    return 1 if bad else 0


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        rc = [main([os.path.join(EVIDENCE, row, "runpath-xcode%d.json" % x), "--xcode-version", "%d.0" % x]) for row in ("inix-561", "inix-575") for x in (26, 27)
              if os.path.exists(os.path.join(EVIDENCE, row, "runpath-xcode%d.json" % x))]
        sys.exit(0 if not any(rc) else 1)
    if len(sys.argv) < 4: sys.exit(__doc__)
    sys.exit(main(sys.argv[1:]))
