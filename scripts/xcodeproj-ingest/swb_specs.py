#!/usr/bin/env python3
"""4.INIX-550: the build-setting data of swift-build's specs that ingest.py evaluates, vendored as swb_specs.json.

  swb_specs.py gen SWIFT_BUILD_CHECKOUT      rewrite swb_specs.json from the checkout's Sources/*/Specs/*.xcspec
  swb_specs.py check SWIFT_BUILD_CHECKOUT    exit 1 unless swb_specs.json is exactly what `gen` would write
SWIFT_BUILD_CHECKOUT: swiftlang/swift-build at PIN (`git fetch --depth 1 origin <commit>`). swift-build is Apache-2.0 with the Runtime Library
Exception; the file keeps only setting names, default values and the spec fields that place them (identifier, type, BasedOn, domain).
Stdlib only.
"""
import glob, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
PIN = "495f7280b7d9a2eba9230d016c1b3d97bd10b2a6"  # swift-6.4.1-RELEASE, the source of toolchains/swift-build-patched
VENDORED = os.path.join(HERE, "swb_specs.json")
TYPES = ("Architecture", "ProductType", "PackageType", "BuildSystem", "BuildSettings", "Compiler", "Linker", "Tool")
FIELDS = ("BasedOn", "Class", "IsAbstract", "RealArchitectures", "ArchitectureSetting", "DeploymentTargetRange", "PackageTypes",
          "DefaultBuildProperties", "DefaultBuildSettings", "DeprecatedError", "ErrorOutsideDeploymentTargetRange")  # the last two: 4.INIX-575

def _parse(path):
    sys.path.insert(0, HERE)
    import ingest  # the pbxproj (ASCII plist) parser reads xcspec files too
    d = ingest.parse_plist(open(path, encoding="utf-8").read())
    return d if isinstance(d, list) else [d]

def generate(root):
    out = []
    for f in sorted(glob.glob(os.path.join(root, "Sources", "*", "Specs", "*.xcspec"))):
        rel = os.path.relpath(f, os.path.join(root, "Sources"))
        for s in _parse(f):
            if s.get("Type") not in TYPES: continue
            e = {"file": rel, "id": s["Identifier"], "type": s["Type"], "domain": s.get("Domain", s.get("_Domain", ""))}
            for k in FIELDS:
                if k in s: e[k] = s[k]
            opts = [o for o in s.get("Options", []) + s.get("Properties", []) if isinstance(o, dict) and "Name" in o]
            if opts: e["options"] = [[o["Name"], o.get("Type", ""), o.get("DefaultValue")] for o in opts]
            out.append(e)
    return {"schema": "swb-specs-v1", "swift_build": PIN, "specs": out}

def dump(doc):
    return json.dumps(doc, indent=0, sort_keys=True, ensure_ascii=False) + "\n"

def load():
    with open(VENDORED, encoding="utf-8") as f:
        return json.load(f)

def check(root):
    want = dump(generate(root))
    have = open(VENDORED, encoding="utf-8").read() if os.path.exists(VENDORED) else ""
    ok = want == have
    print("swb_specs: %s specs from %s, vendored copy %s" % (len(json.loads(want)["specs"]), PIN[:8], "matches" if ok else "DIFFERS (run swb_specs.py gen)"))
    return 0 if ok else 1

if __name__ == "__main__":
    cmd, root = sys.argv[1:3]
    if cmd == "gen":
        open(VENDORED, "w", encoding="utf-8").write(dump(generate(root))); print("wrote", VENDORED)
    elif cmd == "check": sys.exit(check(root))
    else: sys.exit("usage: swb_specs.py gen|check SWIFT_BUILD_CHECKOUT")
