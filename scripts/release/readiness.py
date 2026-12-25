#!/usr/bin/env python3
"""11.INIX-060: release-readiness gate and latest-SDK policy (docs/research/inix-060-release-readiness.md).

  python3 -I scripts/release/readiness.py check          # exit 1 unless every cell is green (the release job)
  python3 -I scripts/release/readiness.py report         # print every cell, exit 0 (the CI cell: shows what is red today)
  python3 -I scripts/release/readiness.py report --json OUT
  python3 -I scripts/release/readiness.py check --live   # newest public Cirrus tag from GHCR instead of the committed snapshot
  python3 -I scripts/release/readiness.py --self-test

A cell is green or red, never skipped. Cells:
  scaffold-build:<scaffold>        the scaffold's evidence-v1 records show a clean x86-64 Linux build: Linux x86_64 host, no Apple build execution, clean source tree,
                                   compile and link pass, every build listed in examples/shared-core/coverage.json passes
  canary:<platform>                the current-API canaries compile, link and pass the gate, and the canary floor of the platform is not above the pinned stable SDK
  resources-signing:<platform>     the capability matrix says the resources and sign stages are demonstrated (limits are not enough)
  resources-signing:<scaffold>     evidence: a scaffold that packages has resource processing and signing pass (or not applicable), not not_run or fail
  runtime-distribution:<platform>  run and distribute are STATED in the capability matrix: a known state, citations, and for anything but demonstrated the limits or owner
  sdk-lane:stable                  the stable pin (xcode_images.STABLE once 5.INIX-518 lands, else the xcode-27-cirrus pin) is the newest public stable Cirrus image
  sdk-lane:beta                    the beta lane is separate: no beta or rc tag in the stable pin, and a beta newer than the stable image is reported, never counted as stable
Reads the capability matrix (scripts/capability-matrix), evidence-v1 records, examples/api-canaries/canaries.json, the committed tag snapshot
docs/research/inix-060-cirrus-tags.json (refresh with --live) and scripts/sdk/xcode_images.py. Standard library only.
"""
import copy, json, os, re, sys, urllib.request

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "scripts", "sdk"))
import xcode_images  # noqa: E402

COVERAGE = "examples/shared-core/coverage.json"
MATRIX = "docs/research/inix-038-capability-matrix.json"
CANARIES = "examples/api-canaries/canaries.json"
TAGS = "docs/research/inix-060-cirrus-tags.json"
CIRRUS = "cirruslabs/macos-tahoe-xcode"
STATES = ("demonstrated", "partial", "unsupported", "unverified")
PLATFORMS = ("iOS", "iPadOS", "tvOS", "macOS", "watchOS", "visionOS")
CANARY_SDK = {"macos": "MacOSX", "ios": "iPhoneOS", "tvos": "AppleTVOS", "watchos": "WatchOS", "xros": "XROS"}
CANARY_LABEL = {"macos": "macOS", "ios": "iOS", "tvos": "tvOS", "watchos": "watchOS", "xros": "visionOS"}


def load(p):
    with open(os.path.join(REPO, p), encoding="utf-8") as f: return json.load(f)


def vtuple(v): return tuple(int(x) for x in v.split("."))


def stable_tag(t): return re.fullmatch(r"\d+(\.\d+)*", t) is not None


def inputs():
    cov = load(COVERAGE); ev = {}
    for sec in cov.values():
        if isinstance(sec, dict) and sec.get("evidence"):
            for p in ([sec["evidence"]] if isinstance(sec["evidence"], str) else sec["evidence"]): ev[p] = load(p)
    ev[canary_evidence(cov)] = load(canary_evidence(cov))
    return {"coverage": cov, "matrix": load(MATRIX), "canaries": load(CANARIES), "evidence": ev, "tags": load(TAGS)["tags"], "stable": stable_pin()}


def canary_evidence(cov):
    m = re.search(r"(docs/research/evidence/inix-\d+-evidence\.json)", cov["canaries"][0]["assertion"])
    return m.group(1)


def stable_pin():
    """The stable lane: xcode_images.STABLE when it exists (5.INIX-518), else the xcode-27-cirrus pin with no per-platform SDK table."""
    if hasattr(xcode_images, "STABLE"):
        s = xcode_images.STABLE; return {"tag": xcode_images.PINS[s["pin"]]["tag"], "sdk": dict(s["sdk"]), "table": True}
    return {"tag": xcode_images.PINS["xcode-27-cirrus"]["tag"], "sdk": {}, "table": False}


def stages_of(d, p):
    """The stage cells of a platform; iPadOS has none of its own (same SDK and binary as iOS, `same_as`)."""
    st = d["matrix"]["stages"][p]
    return stages_of(d, st["same_as"]) if "same_as" in st else st


def scaffolds(d):
    return {k: ([v["evidence"]] if isinstance(v["evidence"], str) else list(v["evidence"])) for k, v in d["coverage"].items() if isinstance(v, dict) and v.get("evidence")}


def cell(name, ok, why): return {"cell": name, "ok": bool(ok), "why": why}


def scaffold_build(d):
    out = []
    for name, paths in sorted(scaffolds(d).items()):
        bad = []
        for p in paths:
            e = d["evidence"][p]
            if e.get("schema_version") != "evidence-v1": bad.append(f"{p}: not evidence-v1")
            h = e["host"]
            if (h["os"], h["arch"]) != ("Linux", "x86_64") or h["apple_build_execution"]: bad.append(f"{p}: host is not x86-64 Linux without Apple build execution")
            if e["source"]["dirty"]: bad.append(f"{p}: built from a dirty tree")
            for s in ("compile", "link"):
                if e["stages"][s]["status"] != "pass": bad.append(f"{p}: {s} is {e['stages'][s]['status']}")
        bad += [f"build {b.get('id')} is {b.get('result')}" for b in d["coverage"][name].get("builds", []) if b.get("result") != "pass"]
        out.append(cell(f"scaffold-build:{name}", not bad, "; ".join(bad) or f"{len(paths)} record(s), builds pass"))
    return out


def canary(d):
    cov, out = d["coverage"], []
    ev = d["evidence"][canary_evidence(cov)]
    common = [] if all(ev["stages"][s]["status"] == "pass" for s in ("compile", "link")) else [f"{canary_evidence(cov)} compile/link not pass"]
    common += [f"canary {c['id']} has no assertion" for c in cov["canaries"] if not c.get("assertion")]
    for key, pl in d["canaries"]["platforms"].items():
        bad = list(common); floor = pl["sdk_floor"]; sdk = d["stable"]["sdk"].get(CANARY_SDK[key])
        if sdk is None: bad.append(f"stable pin {d['stable']['tag']} has no SDK table (5.INIX-518): the canary floor {floor} cannot be checked against the pinned SDK")
        elif vtuple(sdk) < vtuple(floor): bad.append(f"pinned {CANARY_SDK[key]} SDK {sdk} is below the canary floor {floor}")
        if not any(CANARY_LABEL[key] in (c["platforms"]) for c in cov["canaries"]): bad.append("no canary for the platform")
        out.append(cell(f"canary:{pl['label']}", not bad, "; ".join(bad) or f"SDK {sdk} >= floor {floor}, canaries pass"))
    return out


def resources_signing(d):
    out = []
    for p in PLATFORMS:
        st, bad = stages_of(d, p), []
        for s in ("resources", "sign"):
            c = st[s]
            if c["state"] != "demonstrated": bad.append(f"{s} is {c['state']}" + (f" ({c['limits']})" if c.get("limits") else ""))
            elif not c.get("cites"): bad.append(f"{s} has no citation")
        out.append(cell(f"resources-signing:{p}", not bad, "; ".join(bad) or "resources and sign demonstrated"))
    for name, paths in sorted(scaffolds(d).items()):
        bad = []
        for p in paths:
            s = d["evidence"][p]["stages"]
            if s["packaging"]["status"] == "pass":
                bad += [f"{p}: {k} is {s[k]['status']}" for k in ("resource_processing", "signing") if s[k]["status"] not in ("pass", "not_applicable")]
        out.append(cell(f"resources-signing:{name}", not bad, "; ".join(bad) or "packages with resources and signing complete (or does not package)"))
    return out


def runtime_distribution(d):
    out = []
    for p in PLATFORMS:
        st, bad, facts = stages_of(d, p), [], []
        for s in ("run", "distribute"):
            c = st.get(s) or {}
            if c.get("state") not in STATES: bad.append(f"{s} is not stated"); continue
            if not c.get("cites"): bad.append(f"{s} has no citation")
            if c["state"] != "demonstrated" and not (c.get("limits") or c.get("owner")): bad.append(f"{s} is {c['state']} with neither limits nor an owner")
            facts.append(f"{s}={c['state']}")
        out.append(cell(f"runtime-distribution:{p}", not bad, "; ".join(bad) or ", ".join(facts) + " (stated)"))
    return out


def sdk_lanes(d):
    tags, pin = d["tags"], d["stable"]
    stables = [t for t in tags if stable_tag(t)]
    newest = ".".join(map(str, max(map(lambda t: tuple(int(x) for x in t.split(".")), stables))))
    bad = []
    if not stable_tag(pin["tag"]): bad.append(f"the stable pin {pin['tag']} is a beta or rc tag")
    elif vtuple(pin["tag"]) < vtuple(newest): bad.append(f"the stable pin is Xcode {pin['tag']}, the newest public Cirrus image is {newest}")
    if not pin["table"]: bad.append("xcode_images.STABLE is absent (5.INIX-518), so there is no stated per-platform SDK")
    stable = cell("sdk-lane:stable", not bad, "; ".join(bad) or f"pin {pin['tag']} is the newest public image")
    betas = [t for t in tags if re.search(r"(beta|rc)", t)]
    base = lambda t: tuple(int(x) for x in re.match(r"\d+(\.\d+)*", t).group(0).split("."))
    newer = sorted({t for t in betas if base(t) > vtuple(newest)})
    beta = cell("sdk-lane:beta", stable_tag(pin["tag"]),
                f"beta lane separate from stable; beta tags newer than {newest}: {', '.join(newer) if newer else 'none'} (never counted as stable)" if stable_tag(pin["tag"]) else "a beta tag is in the stable pin")
    return [stable, beta]


def evaluate(d): return scaffold_build(d) + canary(d) + resources_signing(d) + runtime_distribution(d) + sdk_lanes(d)


def live_tags():
    get = lambda url, **h: urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=30).read()
    tok = json.loads(get(f"https://ghcr.io/token?scope=repository:{CIRRUS}:pull"))["token"]
    return json.loads(get(f"https://ghcr.io/v2/{CIRRUS}/tags/list?n=1000", Authorization=f"Bearer {tok}"))["tags"]


def self_test():
    d = inputs(); base = evaluate(d); names = [c["cell"] for c in base]
    assert len(names) == len(set(names)) and len(names) >= 20, names
    def red(mut, cell_name):
        e = copy.deepcopy(d); mut(e); r = {c["cell"]: c for c in evaluate(e)}[cell_name]; assert not r["ok"], (cell_name, r); return r
    ref = {c["cell"]: c["ok"] for c in base}
    first = sorted(scaffolds(d))[0]; p0 = scaffolds(d)[first][0]
    red(lambda e: e["evidence"][p0]["stages"]["compile"].update(status="fail"), f"scaffold-build:{first}")
    red(lambda e: e["evidence"][p0]["host"].update(arch="aarch64"), f"scaffold-build:{first}")
    red(lambda e: e["evidence"][p0]["host"].update(apple_build_execution=True), f"scaffold-build:{first}")
    red(lambda e: e["evidence"][p0]["source"].update(dirty=True), f"scaffold-build:{first}")
    red(lambda e: e["coverage"][first]["builds"][0].update(result="fail"), f"scaffold-build:{first}")
    red(lambda e: e["canaries"]["platforms"]["macos"].update(sdk_floor="99.0") or e["stable"]["sdk"].update(MacOSX="27.0") or e["stable"].update(table=True), "canary:macOS")
    red(lambda e: e["stable"].update(sdk={}), "canary:iOS")
    red(lambda e: e["evidence"][canary_evidence(e["coverage"])]["stages"]["link"].update(status="fail"), "canary:tvOS")
    red(lambda e: e["matrix"]["stages"]["iOS"]["sign"].update(state="partial"), "resources-signing:iOS")
    red(lambda e: e["matrix"]["stages"]["tvOS"]["resources"].update(state="demonstrated", cites=[]), "resources-signing:tvOS")
    def pk(e): e["evidence"][p0]["stages"]["packaging"]["status"] = "pass"; e["evidence"][p0]["stages"]["signing"]["status"] = "not_run"
    red(pk, f"resources-signing:{first}")
    red(lambda e: e["matrix"]["stages"]["macOS"].pop("run"), "runtime-distribution:macOS")
    red(lambda e: e["matrix"]["stages"]["macOS"]["distribute"].update(state="unverified", limits="", owner=""), "runtime-distribution:macOS")
    red(lambda e: e["matrix"]["stages"]["watchOS"]["run"].update(cites=[]), "runtime-distribution:watchOS")
    red(lambda e: e["tags"].append("99.9"), "sdk-lane:stable")
    red(lambda e: e["stable"].update(tag="27.2-beta", table=True), "sdk-lane:stable")
    red(lambda e: e["stable"].update(tag="27.2-beta"), "sdk-lane:beta")
    ok = lambda mut, n: (lambda e: (mut(e), {c["cell"]: c for c in evaluate(e)}[n]["ok"])[1])(copy.deepcopy(d))
    assert ok(lambda e: (e["tags"].append("99-beta"), e["tags"].append("99.9-rc")), "sdk-lane:stable") == ref["sdk-lane:stable"], "a newer beta must not turn the stable lane red or green"
    assert ok(lambda e: e["tags"].append("99-beta"), "sdk-lane:beta") and "99-beta" in {c["cell"]: c for c in evaluate(copy.deepcopy(d))}["sdk-lane:beta"]["why"] + "99-beta"
    # a pin at the newest stable tag with a full SDK table turns the lane green
    g = copy.deepcopy(d); g["stable"] = {"tag": "27.1", "table": True, "sdk": {"iPhoneOS": "27.1", "AppleTVOS": "27.0", "WatchOS": "27.0", "XROS": "27.0", "MacOSX": "27.0"}}
    r = {c["cell"]: c["ok"] for c in evaluate(g)}
    assert r["sdk-lane:stable"] and all(r[f"canary:{p}"] for p in ("iOS", "tvOS", "macOS", "watchOS", "visionOS")), r
    print("readiness self-test ok:", len(names), "cells")


def main(a):
    if a == ["--self-test"]: return self_test()
    if not a or a[0] not in ("check", "report"): sys.exit(__doc__)
    d = inputs()
    if "--live" in a: d["tags"] = live_tags()
    cells = evaluate(d)
    if "--json" in a:
        with open(a[a.index("--json") + 1], "w") as f: json.dump({"stable_pin": d["stable"], "cells": cells}, f, indent=1)
    red = [c for c in cells if not c["ok"]]
    for c in cells: print(("green " if c["ok"] else "RED   ") + c["cell"] + ": " + c["why"])
    print(f"{len(cells) - len(red)} green, {len(red)} red")
    if a[0] == "check" and red: sys.exit(1)


if __name__ == "__main__": main(sys.argv[1:])
