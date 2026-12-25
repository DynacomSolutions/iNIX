#!/usr/bin/env python3
"""3.INIX-520, 4.INIX-538, 4.INIX-550: compare ingest.py's resolved settings with the Mac oracle (`xcodebuild -showBuildSettings -json`) for the corpus.

  corpus_compare.py PLANS_DIR ORACLE_DIR OUT.json
ORACLE_DIR holds corpus_oracle.py output: <slug>__<Config>__<sdk|default>.json (-alltargets, per -sdk) and <slug>__<Config>__dest_<sdk>__<scheme>.json
(-scheme with -destination generic/platform=..., or __host__ for platform=macOS). A cell is (target, config, plan cell, source file) present on both sides.
Which plan cell a run destination builds a target with is ingest's (the target's "run_destinations"); for platform=macOS the scheme's targets decide
between the target's own macOS platform, Mac Catalyst and Designed for iPad, and that choice is checked against the destination xcodebuild used
("destination_choice"). A scheme destination xcodebuild refused is checked against ingest finding no target that supports it ("destination_refusals").
Compared: every setting ingest reports ("settings" with "derived" and the destination's values on top, as -showBuildSettings shows them). A reference
ingest leaves to a built-in path that only the Mac knows ($(BUILT_PRODUCTS_DIR), $(SDKROOT), $(TOOLCHAIN_DIR), ...) is replaced by the oracle's value of
that built-in and counted as `substituted`; a value with a reference the oracle does not define either is not compared. An -sdk capture of a target that
does not list that SDK's platform (xcodebuild -sdk forces SDKROOT on every target) is not compared and is counted as `sdk_not_supported`.
"""
import json, os, re, sys
plans, oracle, out = sys.argv[1:4]
MACHINE = {"SRCROOT", "SDKROOT", "TARGET_NAME", "PROJECT_NAME", "CONFIGURATION", "SDK_NAME", "PLATFORM_NAME"}
REF = re.compile(r'\$\(([A-Za-z0-9_]+)\)|\$\{([A-Za-z0-9_]+)\}')
VARIANT_KEY = {"macos": "macosx", "maccatalyst": "macosx:maccatalyst", "designed-for-ipad": "iphoneos:designed-for-ipad"}
norm = lambda v: " ".join(v.split())
res = {}

def scheme_targets(plan, slug_scheme):
    """The targets that decide a scheme's destinations: the one it runs (LaunchAction), else the ones it builds for running, else all; or the
    target of an Xcode-created scheme of the same name."""
    pr = plan["projects"][0]
    for s in pr.get("schemes", []):
        if re.sub(r'\W', '_', s["name"]) == slug_scheme:
            if s.get("launch_target"): return [s["launch_target"]]
            run = [e["target"] for e in s["build_entries"] if "running" in e["for"]]
            return run or [e["target"] for e in s["build_entries"]]
    return [t["name"] for t in pr["targets"] if re.sub(r'\W', '_', t["name"]) == slug_scheme]

def used_variant(err_text, entries):
    """The macOS destination xcodebuild used: the first of several matching ones it names, else what the settings show."""
    m = re.search(r'Using the first of multiple matching destinations:\n(\{[^}]*\})', err_text)
    if m: line = m.group(1)
    elif entries:
        b = entries[0]["buildSettings"]
        return "maccatalyst" if b.get("IS_MACCATALYST") == "YES" else "designed-for-ipad" if b.get("PLATFORM_NAME") == "iphoneos" else "macos"
    else: return None
    return "maccatalyst" if "Mac Catalyst" in line else "designed-for-ipad" if "Designed for" in line else "macos"

for f in sorted(os.listdir(oracle)):
    m = re.match(r'(.+?)__(Debug|Release)__(?:dest_(\w+?)__(host__)?(.+)|(\w+))\.(json|err)$', f)
    if not m or not os.path.exists(os.path.join(plans, m[1] + ".json")): continue
    slug, config, dest, host, scheme, sdk, ext = m.groups()
    if ext == "err" and dest is None: continue
    plan = json.load(open(os.path.join(plans, slug + ".json")))
    tg = {t["name"]: t for t in plan["projects"][0]["targets"] if t["disposition"] == "mapped"}
    r = res.setdefault(slug, {"cells": 0, "destination_cells": 0, "comparisons": 0, "substituted": 0, "diffs": {}, "no_oracle_target": 0,
                              "sdk_not_supported": 0, "not_compared": {}, "destination_keys": {}, "destination_choice": {"agree": 0, "disagree": [], "not_planned": []}, "destination_refusals": {"agree": 0, "disagree": []}})
    variant = None
    if dest:
        st = [t for t in scheme_targets(plan, scheme) if t in tg]
        rd = lambda t: tg[t].get("run_destinations", {}).get(config, {})
        if dest == "macosx":  # platform=macOS: the first variant any of the scheme's targets offers (generic: no Designed for iPad)
            offered = {v for t in st for v in rd(t).get("macos", []) if host or v != "designed-for-ipad"}
            variant = next((v for v in ("macos", "maccatalyst", "designed-for-ipad") if v in offered), None)
            dkey = VARIANT_KEY.get(variant)
        else: dkey = dest
        jpath = os.path.join(oracle, f[:-4] + ".json")
        if ext == "err":
            if os.path.getsize(jpath) if os.path.exists(jpath) else 0: continue  # handled with the .json
            if not st: continue
            supported = dkey and any(rd(t).get("by_destination", {}).get(dkey, {}).get("supports") for t in st)
            txt = open(os.path.join(oracle, f)).read()
            # Xcode 27 captures keep the last 4000 characters: the refusal line is gone, the exit status (64) and the destination list stay
            if "Unable to find a destination matching" not in txt and not (txt.startswith("rc=64") and "{ platform:" in txt): continue
            if not supported: r["destination_refusals"]["agree"] += 1
            else: r["destination_refusals"]["disagree"].append(f)
            continue
    if ext != "json" or not os.path.getsize(os.path.join(oracle, f)): continue
    entries = json.load(open(os.path.join(oracle, f)))
    if dest == "macosx" and not st:  # the scheme's targets are none ingest plans (a target type ingest does not plan; aggregate targets are planned since 4.INIX-561)
        r["destination_choice"]["not_planned"].append({"source": f, "targets": scheme_targets(plan, scheme)})
    elif dest == "macosx":
        errp = os.path.join(oracle, f[:-5] + ".err")
        used = used_variant(open(errp).read() if os.path.exists(errp) else "", entries)
        if used == variant: r["destination_choice"]["agree"] += 1
        else: r["destination_choice"]["disagree"].append({"source": f, "ingest": variant, "xcodebuild": used})
    for e in entries:
        bs, tn = e["buildSettings"], e["target"]
        if tn not in tg: r["no_oracle_target"] += 1; continue
        by_key = tg[tn]["resolved"].get(config, {})
        if dest:
            pick = tg[tn].get("run_destinations", {}).get(config, {}).get("by_destination", {}).get(dkey or "", {})
            key = pick.get("key")
            layer = "concrete:arm64" if host and pick.get("supports") else "generic"
            if key is None:
                r["diffs"].setdefault("@run_destination", []).append({"target": tn, "config": config, "source": f, "ingest": pick.get("none", "no destination"),
                                                                     "xcodebuild": bs.get("PLATFORM_NAME", "") + bs.get("EFFECTIVE_PLATFORM_NAME", "")})
                continue
        else:
            # default: xcodebuild uses the target's own SDKROOT (ingest's run_destinations "default")
            key = sdk if sdk != "default" else tg[tn].get("run_destinations", {}).get(config, {}).get("default")
            if key not in by_key:
                if by_key: r["sdk_not_supported"] += 1
                else: r["no_oracle_target"] += 1
                continue
        r["cells"] += 1; r["destination_cells"] += bool(dest)
        if dest: r["destination_keys"][key] = r["destination_keys"].get(key, 0) + 1
        root = bs.get("SRCROOT", "\0")
        cell = by_key[key]
        run_dest = cell.get("destination", {}).get(layer, {}) if dest else {}
        for k, v in {**cell["settings"], **cell.get("derived", {}), **run_dest}.items():
            if k in MACHINE: continue
            v0 = v
            for _ in range(10):  # innermost references first, so a composed name ($(A_$(B))) is the oracle's too
                refs = [a or b for a, b in REF.findall(v)]
                if not refs or any(x not in bs for x in refs): break
                v = REF.sub(lambda q: bs[q[1] or q[2]], v)
            if re.search(r'\$[({]', v):
                r["not_compared"][k] = r["not_compared"].get(k, 0) + 1; r.setdefault("not_compared_examples", {}).setdefault(k, [v, f, tn]); continue
            if v != v0: r["substituted"] += 1
            r["comparisons"] += 1
            o = norm(bs[k].replace(root, ".")) if k in bs else None
            v = norm(v.replace(root, "."))
            if (o or "") != v:  # xcodebuild omits a setting assigned the empty string
                r["diffs"].setdefault(k, []).append({"target": tn, "config": config, "sdk": key, "source": f, "ingest": v[:300], "xcodebuild": (o or "")[:300] if o is not None else None})
for r in res.values(): r["diff_keys"] = {k: len(v) for k, v in sorted(r["diffs"].items())}
json.dump(res, open(out, "w"), indent=1, sort_keys=True)
dc = lambda r, k: "%d/%d" % (r[k]["agree"], r[k]["agree"] + len(r[k]["disagree"]))
for s, r in res.items(): print(s, r["cells"], "cells", r["destination_cells"], "by destination", r["comparisons"], "comparisons", r["substituted"], "substituted",
                               sum(r["diff_keys"].values()), "differences", r["diff_keys"], "choice", dc(r, "destination_choice"), "refusals", dc(r, "destination_refusals"))
t = {k: sum(r[k] for r in res.values()) for k in ("cells", "destination_cells", "comparisons", "substituted", "sdk_not_supported", "no_oracle_target")}
dk = {}
for r in res.values():
    for k, n in r["destination_keys"].items(): dk[k] = dk.get(k, 0) + n
print("cells by destination, by the plan cell used:", json.dumps(dict(sorted(dk.items()))))
ag = lambda k: (sum(r[k]["agree"] for r in res.values()), sum(r[k]["agree"] + len(r[k]["disagree"]) for r in res.values()))
print("total", t["cells"], "cells", t["destination_cells"], "by destination", t["comparisons"], "comparisons", t["substituted"], "substituted",
      sum(sum(r["diff_keys"].values()) for r in res.values()), "differences;", "destination choice %d/%d agree," % ag("destination_choice"),
      "destination refusals %d/%d agree;" % ag("destination_refusals"), sum(len(r["destination_choice"]["not_planned"]) for r in res.values()), "choices of unplanned targets;", t["sdk_not_supported"], "sdk_not_supported", t["no_oracle_target"], "no_oracle_target")
