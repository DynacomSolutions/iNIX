#!/usr/bin/env python3 -I
"""3.INIX-219: turn one executable product of a Swift package into an iOS `.app` PIF plus build parameters for `swbuild build`.

  package_pif.py --package DIR --product NAME --sdk-manifest swift-sdk.json --triple arm64-apple-ios[-simulator] --host-swift-bin DIR --out OUT
                 [--identity -] [--bundle-id ID] [--setting KEY=VALUE ...]
  package_pif.py --self-test

Why a generator and not a SwiftPM patch: the manifest has no application product (only library and executable), SwiftPM's PIF builder maps an
executable to `com.apple.product-type.tool` and sets CODE_SIGN_IDENTITY="" for every package target, so a patch would add manifest API that
upstream does not have and would need the SwiftPM driver built again (the 3.INIX-077 binary is gone). Swift Build already signs an
application target (3.INIX-121, 3.INIX-151). So this reads the package graph with `swift package dump-package` (offline, host toolchain) and
writes the PIF target SwiftPM would not: the executable target as an application, its Swift files as sources and its `.process` resources in
the resources phase (asset and string catalogues, xib; the same types as app_pif.FILETYPES).
Resources of an app live in the app bundle, so `Bundle.module` (which SwiftPM generates for a resource target) is generated as `Bundle.main`.
Refused with a reason, never dropped: target or package dependencies, per-target settings, `sources`, `.copy` and `embedInCode` rules,
C-family sources, a product with more than one target.
"""
import argparse, json, os, subprocess, sys, tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import app_pif  # noqa: E402

LEAF_DIRS = (".xcassets",)  # directories the resource compilers take whole
C_FAMILY = {".c", ".m", ".mm", ".cpp", ".cc", ".h"}
ACCESSOR = "import Foundation\nextension Foundation.Bundle {\n    static let module: Bundle = .main\n}\n"


def refuse(msg): raise SystemExit("package_pif: refused: " + msg)


def walk(path, skip):
    """Files below PATH, a directory ending in a LEAF_DIRS suffix counted as one file, sorted, minus the SKIP paths."""
    if os.path.splitext(path)[1] in LEAF_DIRS or os.path.isfile(path): yield path; return
    for n in sorted(os.listdir(path)):
        p = os.path.join(path, n)
        if p not in skip: yield from walk(p, skip)


def plan(dump, root, product):
    """(target name, Swift sources, resources, iOS deployment target, Swift language version) for PRODUCT."""
    pr = next((p for p in dump["products"] if p["name"] == product), None)
    if pr is None or "executable" not in pr["type"]: refuse(f"no executable product {product}")
    if len(pr["targets"]) != 1: refuse(f"product {product} has targets {pr['targets']}")
    if dump["dependencies"]: refuse("package dependencies")
    tg = next(t for t in dump["targets"] if t["name"] == pr["targets"][0])
    if tg["type"] != "executable" or tg["dependencies"] or tg["settings"]: refuse(f"target {tg['name']}: dependencies, settings or not an executable target")
    if tg.get("sources"): refuse(f"target {tg['name']}: a `sources` list")
    tdir = os.path.join(root, tg.get("path") or os.path.join("Sources", tg["name"]))
    skip = {os.path.join(tdir, e) for e in tg["exclude"]}
    res = []
    for r in tg["resources"]:
        if "process" not in r["rule"]: refuse(f"resource rule {list(r['rule'])[0]} for {r['path']}")
        p = os.path.join(tdir, r["path"]); skip.add(p)
        res += [f for f in walk(p, set()) if os.path.splitext(f)[1] in app_pif.FILETYPES or refuse(f"no resource compiler for {f}")]
    srcs = []
    for f in walk(tdir, skip):
        ext = os.path.splitext(f)[1]
        if ext == ".swift": srcs.append(f)
        elif ext in C_FAMILY: refuse(f"C-family source {f}")
    if not srcs: refuse(f"no Swift sources in {tdir}")
    srcs.sort(key=lambda f: (os.path.basename(f) != "main.swift", f))  # app_pif.pif treats the first source as `main`
    ios = next((p["version"] for p in dump["platforms"] if p["platformName"] == "ios"), "12.0")  # SwiftPM's own default
    langs = dump.get("swiftLanguageVersions") or [str(int(dump["toolsVersion"]["_version"].split(".")[0]))]
    return tg["name"], srcs, res, ios, langs[-1]


def build(package, product, out, identity, sim, bundle_id, extra, dump=None):
    package = os.path.abspath(package)
    if dump is None:
        dump = json.loads(subprocess.run(["swift", "package", "--package-path", package, "dump-package"], check=True, capture_output=True, text=True).stdout)
    name, srcs, res, ios, lang = plan(dump, package, product)
    os.makedirs(out, exist_ok=True)
    if res:
        acc = os.path.join(out, "resource_bundle_accessor.swift"); open(acc, "w").write(ACCESSOR); srcs.append(acc)
    settings = [f"IPHONEOS_DEPLOYMENT_TARGET={ios}", f"SWIFT_VERSION={lang}", f"PRODUCT_BUNDLE_IDENTIFIER={bundle_id or 'org.inix.' + name.lower()}"]
    return app_pif.pif(srcs[0], res, identity, sim, name=name, extra=settings + list(extra), sources=srcs[1:]), name


def write(a):
    pif, name = build(a.package, a.product, a.out, a.identity, a.triple.endswith("-simulator"), a.bundle_id, a.setting)
    json.dump(pif, open(os.path.join(a.out, "pif.json"), "w"), indent=1)
    json.dump(app_pif.params(a.sdk_manifest, a.triple, a.host_swift_bin), open(os.path.join(a.out, "params.json"), "w"), indent=1)
    print(f"package_pif: product {a.product} -> {name}.app ({a.triple}, identity {a.identity!r})")


def self_test():
    with tempfile.TemporaryDirectory() as t:
        def put(rel, txt=""):
            p = os.path.join(t, rel); os.makedirs(os.path.dirname(p), exist_ok=True); open(p, "w").write(txt)
        for r in ("main.swift", "Util.swift", "Resources/Localizable.xcstrings", "Resources/Assets.xcassets/Contents.json", "Resources/Assets.xcassets/A.imageset/Contents.json",
                  "Resources/Sub/V.xib", "Skipped/Junk.swift"): put("Sources/App/" + r)
        base = {"name": "p", "dependencies": [], "toolsVersion": {"_version": "6.0.0"}, "swiftLanguageVersions": None,
                "platforms": [{"platformName": "ios", "version": "17.0", "options": []}], "products": [{"name": "App", "targets": ["App"], "type": {"executable": None}}],
                "targets": [{"name": "App", "type": "executable", "dependencies": [], "settings": [], "exclude": ["Skipped"],
                             "resources": [{"path": "Resources", "rule": {"process": {}}}]}]}
        name, srcs, res, ios, lang = plan(base, t, "App")
        r = lambda l: [os.path.relpath(f, t + "/Sources/App") for f in l]
        assert name == "App" and r(srcs) == ["main.swift", "Util.swift"] and ios == "17.0" and lang == "6"
        assert r(res) == ["Resources/Assets.xcassets", "Resources/Localizable.xcstrings", "Resources/Sub/V.xib"], r(res)  # a catalogue is one file, its Contents.json is not
        pif, n = build(t, "App", os.path.join(t, "o"), "-", True, None, ["MARKETING_VERSION=2"], dump=base)
        s = pif[2]["contents"]["buildConfigurations"][0]["buildSettings"]; ph = pif[2]["contents"]["buildPhases"]
        assert s["SDKROOT"] == "iphonesimulator" and s["IPHONEOS_DEPLOYMENT_TARGET"] == "17.0" and s["PRODUCT_BUNDLE_IDENTIFIER"] == "org.inix.app" and s["MARKETING_VERSION"] == "2"
        assert [len(p["buildFiles"]) for p in ph] == [3, 3]  # main, Util and the generated Bundle.module accessor; the three resources
        assert pif[2]["contents"]["productTypeIdentifier"] == "com.apple.product-type.application" and "Bundle = .main" in open(os.path.join(t, "o/resource_bundle_accessor.swift")).read()
        def bad(mut, word):
            d = json.loads(json.dumps(base)); mut(d)
            try: plan(d, t, "App"); raise AssertionError("expected refusal: " + word)
            except SystemExit as e: assert word in str(e), e
        bad(lambda d: d["dependencies"].append({}), "package dependencies")
        bad(lambda d: d["targets"][0]["dependencies"].append({}), "dependencies")
        bad(lambda d: d["targets"][0]["resources"][0].update(rule={"copy": {}}), "copy")
        bad(lambda d: d["products"][0].update(targets=["App", "B"]), "targets")
        bad(lambda d: d["products"][0].update(type={"library": None}), "no executable product")
        put("Sources/App/Resources/x.png")
        bad(lambda d: None, "no resource compiler")
        os.remove(os.path.join(t, "Sources/App/Resources/x.png")); put("Sources/App/c.c")
        bad(lambda d: None, "C-family")
    print("self-test ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--self-test", action="store_true")
    for n in ("package", "product", "sdk-manifest", "triple", "out", "host-swift-bin"): ap.add_argument("--" + n)
    ap.add_argument("--identity", default="-"); ap.add_argument("--bundle-id"); ap.add_argument("--setting", action="append", default=[])
    a = ap.parse_args()
    if a.self_test: self_test()
    else: write(a)
