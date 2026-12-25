#!/usr/bin/env python3
"""INIX-082: differential test of ingest.py setting resolution against swift-build's SWBMacro.

  oracle_diff.py                      offline: compare ingest.py with the recorded oracle output (CI)
  oracle_diff.py --oracle BIN --record   run the oracle binary (scripts/xcodeproj-ingest/oracle/README.md),
                                         rewrite examples/xcodeproj-fixtures/oracle/expected.json
Exit 1 on any unexplained difference. Stdlib only.
"""
import itertools, json, os, re, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ingest

ODIR = os.path.join(HERE, "..", "..", "examples", "xcodeproj-fixtures", "oracle")
SDKS, CONFIGS, ARCHS = ["iphoneos", "iphonesimulator", "macosx"], ["Debug", "Release"], [None, "arm64", "x86_64"]
# INIX-099: SDK condition values as swift-build builds them (SDK.settingConditionValues): canonical name first, then
# fallback names. Scenarios with "sdk_forms": true run every form; the others only the bare base name.
SDK_FORMS = {"": lambda b: [b], "@26.0": lambda b: [b + "26.0"], "@26.0+base": lambda b: [b + "26.0", b],
             "@26.0+embedded": lambda b: [b + "26.0", "embedded"]}

def builtin(target):
    return {"TARGET_NAME": target, "PRODUCT_NAME": "$(TARGET_NAME)"}

def spec_layers(spec, target):
    """Layer list in ingest.py form for a scenario spec."""
    layers = [[(k, [], v) for k, v in builtin(target).items()]]
    for L in spec["layers"]:
        if "xcconfig" in L:
            layers.append(ingest.Xcconfig(os.path.join(ODIR, L["xcconfig"]), []).assigns)
        else:
            layers.append(ingest.settings_layer(L["settings"]))
    return layers

def keys_of(layers):
    return sorted({k for layer in layers for k, _, _ in layer})

def ingest_cell(spec, sdk, config, target, arch):
    layers = spec_layers(spec, target)
    ctx = {"sdk": sdk, "config": [config], "target": [target]}
    if arch: ctx["arch"] = [arch]
    env, _ = ingest.resolve_layers(layers, ctx)
    out = {}
    for k in keys_of(layers):
        v = " ".join(ingest.expand(env.get(k, ""), env, []).split())
        out[k] = re.sub(r'\$[({][^)}]*[)}]', "", v).strip()  # swift-build evaluates an undefined macro to ""
    return out

def oracle_cell(binary, spec, sdk, config, target, arch):
    layers = [{"settings": builtin(target)}] + [
        {"xcconfig": os.path.join(ODIR, L["xcconfig"])} if "xcconfig" in L else L for L in spec["layers"]]
    req = {"layers": layers, "sdk": sdk, "config": config, "target": target, "arch": arch,
           "query": keys_of(spec_layers(spec, target))}
    r = subprocess.run([binary], input=json.dumps(req), capture_output=True, text=True, check=True)
    vals = json.loads(r.stdout)["values"]
    return {k: " ".join(v.split()) for k, v in vals.items()}

def cells(spec):
    for target in spec.get("targets", ["App"]):
        forms = SDK_FORMS if spec.get("sdk_forms") else {"": SDK_FORMS[""]}
        for (sdk, form), config, arch in itertools.product(itertools.product(SDKS, forms), CONFIGS, ARCHS):
            yield "%s|%s%s|%s|%s" % (target, sdk, form, config, arch or "-"), (forms[form](sdk), config, target, arch)

FIXTURE = os.path.join(HERE, "..", "..", "examples", "xcodeproj-fixtures", "App.xcodeproj")

def project_cells(binary, expected, record):
    n, diffs = 0, []
    for form, fn in SDK_FORMS.items():
        a, b = project_form(binary, expected, record, form, {s: fn(s) for s in SDKS} if form else None)
        n, diffs = n + a, diffs + b
    return n, diffs

def project_form(binary, expected, record, form, sdk_values):
    """The Fixture.xcworkspace project: ingest.ingest() output against the oracle fed the same pbxproj/xcconfig layers."""
    plan = ingest.ingest(FIXTURE, sdk_values)
    pr = ingest.Project(FIXTURE, [])
    pcfgs = pr.configs(pr.proj["buildConfigurationList"])
    n, diffs = 0, []
    for t in plan["projects"][0]["targets"]:
        tcfgs = pr.configs(pr.o[[x for x in pr.proj["targets"] if pr.o[x]["name"] == t["name"]][0]]["buildConfigurationList"])
        for cname, by_sdk in t["resolved"].items():
            for sdk, cell in by_sdk.items():
                if cell.get("sdk_variant"): continue  # 4.INIX-550: a Mac Catalyst cell (macosx SDK, iosmac variant); the recorded SWBMacro runs have no variant
                vals = (sdk_values or {}).get(sdk, [sdk])
                layers = [{"settings": {"TARGET_NAME": t["name"], "PROJECT_NAME": pr.name, "CONFIGURATION": cname,
                                        "SDK_NAME": vals[0], "SRCROOT": ".", "PLATFORM_NAME": sdk}}]
                for cfg in (pcfgs[cname], tcfgs[cname]):
                    if "baseConfigurationReference" in cfg:
                        layers.append({"xcconfig": os.path.join(pr.dir, pr.path_of(cfg["baseConfigurationReference"]))})
                    layers.append({"settings": {k: v for k, v in cfg["buildSettings"].items() if isinstance(v, str)}})
                name = "project|%s|%s|%s%s" % (t["name"], cname, sdk, form)
                if record:
                    req = {"layers": layers, "sdk": vals, "config": cname, "target": t["name"], "arch": None, "query": sorted(cell["settings"])}
                    r = subprocess.run([binary], input=json.dumps(req), capture_output=True, text=True, check=True)
                    expected[name] = {k: " ".join(v.split()) for k, v in json.loads(r.stdout)["values"].items()}
                for k, v in cell["settings"].items():
                    n += 1
                    if re.search(r'\$[({]', v): continue  # unresolved built-in (DERIVED_FILE_DIR etc.), oracle has no platform defaults
                    if expected[name].get(k) != v:
                        diffs.append({"scenario": name, "cell": "-", "setting": k, "ingest": v, "oracle": expected[name].get(k)})
    return n, diffs

def load():
    return json.load(open(os.path.join(ODIR, "scenarios.json")))

def run(binary=None, record=False):
    scenarios, expected, diffs, n = load(), {}, [], 0
    if not record:
        expected = json.load(open(os.path.join(ODIR, "expected.json")))
    for spec in scenarios["scenarios"]:
        known = spec.get("known_divergences", {})
        for cell, args in cells(spec):
            mine = ingest_cell(spec, *args)
            if record:
                expected.setdefault(spec["name"], {})[cell] = oracle_cell(binary, spec, *args)
            want = expected[spec["name"]][cell]
            for k in sorted(set(mine) | set(want)):
                n += 1
                if mine.get(k) != want.get(k) and k not in known:
                    diffs.append({"scenario": spec["name"], "cell": cell, "setting": k, "ingest": mine.get(k), "oracle": want.get(k)})
    pn, pd = project_cells(binary, expected, record)
    n, diffs = n + pn, diffs + pd
    if record:
        with open(os.path.join(ODIR, "expected.json"), "w") as f:
            json.dump(expected, f, indent=0, sort_keys=True); f.write("\n")
    return n, diffs

if __name__ == "__main__":
    a = sys.argv[1:]
    n, diffs = run(a[a.index("--oracle") + 1] if "--oracle" in a else None, "--record" in a)
    for d in diffs[:40]: print(json.dumps(d))
    print("oracle_diff: %d comparisons, %d differences" % (n, len(diffs)))
    sys.exit(1 if diffs else 0)
