#!/usr/bin/env python3
"""13.INIX-905: the ios-ext-run, tvos-lab-run, visionos-lab-run and catalyst-lab-run toolchain cells run as one cell per part (python3 -I selftest_toolchain_split.py; offline, a few seconds).

Each harness (scripts/ios-ext/run.py, scripts/tvos-lab/run.py: two targets and `--part K/2`, scripts/visionos-lab/run.py: two targets and `--part K/2`) takes `--part`. The manifest has one cell per part instead of the old cell.
This test proves that the parts together are the old cell, with no test lost and none run twice:
  partition   PARTS holds every target of TARGETS exactly once, no part is empty, and --part K/N selects the targets of part K (a bad K/N is refused)
  once        a check that no target owns (ONCE) is owned by a target of the harness, and the harness source guards exactly the ONCE checks and nothing else
  loops       main() never walks TARGETS directly: every loop takes the selected targets, so a part cannot build a target of another part
  manifest    one cell per part, `--part K/N` for K in 1..N, the old cell is gone, the parts differ only in id, work folder and part (a folder per part: two parts in one job never collide)
  weights     every part has a weight in toolchain_weights_ms and the old cell has none
scripts/catalyst-lab/run.py has two parts, `--part K/2`: `universal` (the app, arm64 only since 10.INIX-939; the part keeps its name for the cell ids) and `api` (the checks that need no build).
It has units, not targets: its own checks (`check_catalyst`) pin the ids of each unit and that the api ids sit in the api block only.
Optional proof against real runs (needs the SDKs, run by hand): the evidence-v1 files of one whole run (the code before the split) and of the N part runs of one revision.
  python3 -I scripts/ci/selftest_toolchain_split.py --evidence ios-ext FULL.json PART1.json PART2.json
It checks that the command ids of the parts are the command ids of the whole run, that the negative tests are the same set, and that an id that is not in SHARED runs in one part only.
"""
import importlib.util, inspect, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "..", ".."))
# harness name -> (harness path, id of the old whole cell, prefix of the part cell ids)
CELLS = {"ios-ext": ("scripts/ios-ext/run.py", "ios-ext-run"), "tvos-lab": ("scripts/tvos-lab/run.py", "tvos-lab-run"), "visionos-lab": ("scripts/visionos-lab/run.py", "visionos-lab-run"), "catalyst-lab": ("scripts/catalyst-lab/run.py", "catalyst-lab-run")}
# Steps that a part runs again because its own bundle needs them: they build an input and are no test. Each maps to the targets that need it: a part runs the step when
# one of its targets is in the set. Any other command id outside a target runs in one part only (ONCE). The ONCE owners are pinned here, so a changed owner fails.
ALL = {"device", "simulator"}
ALL_VISION = {"device", "simulator"}
SHARED = {"ios-ext": {"actool-iphoneos": {"device"}, "actool-iphonesimulator": {"simulator"}}, "tvos-lab": {"tvcar-demo-catalogue": ALL, "tvcar-compile": ALL}, "visionos-lab": {}, "catalyst-lab": {}}
OWNERS = {"ios-ext": {"neg-device-triple-simulator-sdk": "device"},
          "tvos-lab": {"neg-actool-brand-assets": "simulator", "inspect-tv-asset-writers": "simulator", "ctl-ios": "device", "neg-device-triple-simulator-sdk": "device"},
          "visionos-lab": {"inspect-scene-role": "device", "inspect-reality-tools": "device", "inspect-xros-platform-tools": "device", "ctl-ios-only-api-ios": "simulator", "neg-device-triple-simulator-sdk": "device"}}
# catalyst-lab: the command and check ids of each unit (an {arch} id is one per architecture). `api` holds the checks that need no build.
CATALYST_UNITS = {"universal": {"nib-compile", "strings-compile", "actool-maccatalyst", "metal-maccatalyst", "{arch}-{n}-compile", "{arch}-link", "assemble", "assert-unsigned", "sign-adhoc", "assert-signed",
                                "neg-{mid}", "neg-wrong-minos", "neg-tampered-resource", "sign-no-runtime", "neg-no-hardened-runtime", "neg-no-iossupport-{arch}", "neg-as-macos-{arch}", "app-built"},
                  "api": {"neg-unavailable-api", "ctl-unavailable-api-ios", "ctl-ios-compiles"}}
# ids of main() that name no {tid} and belong to a device block (`if tid == "device"`), and the f-string ids of a step that is no target step
DEVICE_ONLY = {"device-gate", "device-link-gate", "neg-gate-floor-27.9", "neg-gate-27.1", "device-{n}-compile"}
ALIAS = {"actool-{plat}": "actool-", "ctl-{n}-ios": "ctl-ios"}
fails = []


def expect(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


def load(name):
    path = os.path.join(REPO, CELLS[name][0])
    spec = importlib.util.spec_from_file_location("harness_" + name.replace("-", "_"), path)
    m = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode = True
    spec.loader.exec_module(m)
    return m, open(path).read()


def refused(fn, *a):
    try:
        fn(*a)
    except SystemExit as e:
        return bool(e.code)
    return False


def check_harness(name):
    m, src = load(name)
    n = len(m.PARTS)
    flat = [t for p in m.PARTS for t in p]
    expect(n >= 2 and all(m.PARTS), f"{name}: {n} parts, none empty")
    expect(sorted(flat) == sorted(m.TARGETS) and len(flat) == len(set(flat)), f"{name}: the parts hold every target once ({flat})")
    expect(list(m.select_targets(None)) == list(m.TARGETS), f"{name}: no --part selects every target")
    expect(all(list(m.select_targets(f"{k}/{n}")) == list(m.PARTS[k - 1]) for k in range(1, n + 1)), f"{name}: --part K/{n} selects the targets of part K")
    expect(all(refused(m.select_targets, s) for s in ("0/%d" % n, "%d/%d" % (n + 1, n), "1/%d" % (n + 1), "1/1", "x", "1", "")), f"{name}: a bad --part is refused")
    expect(all(owner in m.TARGETS for owner in m.ONCE.values()), f"{name}: every ONCE check has an owner target")
    body = inspect.getsource(m.main)
    used = set(re.findall(r'(?:own\(|ONCE\[)"([^"]+)"', body))
    expect(used == set(m.ONCE), f"{name}: main() guards the ONCE checks {sorted(m.ONCE)} (found {sorted(used)})")
    expect(m.ONCE == OWNERS[name], f"{name}: the ONCE owners are {OWNERS[name]} (found {m.ONCE})")
    ids = set(re.findall(r'\b(?:run|negative|control)\(\s*f?"([^"]+)"', body))
    free = {i for i in ids if "{tid}" not in i}
    known = set(m.ONCE) | set(SHARED[name]) | DEVICE_ONLY | set(ALIAS)
    expect(free <= known, f"{name}: every id of main() outside the target loop is owned, shared or device-only (unknown: {sorted(free - known)})")
    expect(not re.search(r"\bin TARGETS\b|TARGETS\.(items|values|keys)\(|len\(TARGETS\)|for \w+ in TARGETS", body), f"{name}: main() never walks TARGETS (it takes the selected targets)")
    expect("sel" in body and re.search(r"for tid, \(.*\) in sel\.items\(\)", body) is not None, f"{name}: the target loop takes the selected targets")
    return m


def check_catalyst(name):
    m, src = load(name)
    units = [u for p in m.PARTS for u in p]
    expect(len(m.PARTS) == 2 and all(m.PARTS), f"{name}: {len(m.PARTS)} parts, none empty")
    expect(sorted(units) == sorted(CATALYST_UNITS) and len(units) == len(set(units)), f"{name}: the parts hold every unit once ({units})")
    expect(m.select_units(None) == units, f"{name}: no --part selects every unit")
    expect(all(m.select_units(f"{k}/2") == list(m.PARTS[k - 1]) for k in (1, 2)), f"{name}: --part K/2 selects the units of part K")
    expect(all(refused(m.select_units, s) for s in ("0/2", "3/2", "1/3", "1/1", "x", "1", "")), f"{name}: a bad --part is refused")
    body = inspect.getsource(m.main)
    ids = lambda text: set(re.findall(r'\b(?:run|negative|check)\(\s*f?"([^"]+)"', text))
    blk = re.search(r'^    if "api" in units:.*?\n\n', body, re.M | re.S)
    expect(blk is not None, f"{name}: main() has an api block")
    inside = ids(blk.group(0)) if blk else set()
    outside = ids(body.replace(blk.group(0), "")) if blk else set()
    expect(inside == CATALYST_UNITS["api"], f"{name}: the api block holds exactly the api ids (found {sorted(inside)})")
    expect(not (outside & CATALYST_UNITS["api"]), f"{name}: no api id outside the api block ({sorted(outside & CATALYST_UNITS['api'])})")
    norm = lambda i: re.sub(r"\{[a-z_\[\]0-9]+\}", "{x}", i)
    known = {re.sub(r"\{[a-z]+\}", "{x}", i) for u in CATALYST_UNITS.values() for i in u}
    missing = sorted(i for i in CATALYST_UNITS["universal"] if norm(i) not in {norm(o) for o in outside})
    expect(not missing, f"{name}: every universal id is in main() outside the api block (missing {missing})")
    expect(all(re.sub(r"\{[a-z_\[\]0-9]+\}", "{x}", i) in known for i in outside), f"{name}: every id outside the api block is a universal id (unknown: {sorted(i for i in outside if re.sub(r'{[a-z_0-9]+}', '{x}', i) not in known)})")
    expect('if "universal" in units:' in body and body.count('"universal" in units') >= 4, f"{name}: the universal steps are guarded by the unit")
    expect(not re.search(r"for \w+ in ARCHS\b[^\n]*:\n\s+(?:okc_a|p, _ = run)", body), f"{name}: main() builds the architectures in the pool, not in a loop")
    return m


def check_manifest(name, m):
    cells = json.load(open(os.path.join(REPO, "scripts/runner/manifest.json")))["cells"]
    harness, old = CELLS[name]
    n = len(m.PARTS)
    ids = [c["id"] for c in cells]
    expect(old not in ids, f"{name}: the old cell {old} is gone from the manifest")
    mine = [c for c in cells if c.get("harness") == harness]
    expect(len(mine) == n, f"{name}: {n} cells run {harness} (found {len(mine)})")
    by_part = {}
    for c in mine:
        a = c["argv"]
        spec = a[a.index("--part") + 1] if a.count("--part") == 1 else None
        mt = re.fullmatch(r"(\d+)/(\d+)", spec or "")
        if mt and int(mt[2]) == n:
            by_part[int(mt[1])] = c
    expect(sorted(by_part) == list(range(1, n + 1)), f"{name}: the cells take --part 1/{n} to {n}/{n} once each")
    if sorted(by_part) != list(range(1, n + 1)):
        return
    for k, t in ((k, m.PARTS[k - 1]) for k in by_part):
        c = by_part[k]
        expect(c["id"] == f"{old}-{'-'.join(t)}", f"{name}: part {k} is the cell {old}-{'-'.join(t)} (found {c['id']})")
    first = by_part[1]
    for k, c in by_part.items():
        same = {key: v for key, v in c.items() if key not in ("id", "argv")} == {key: v for key, v in first.items() if key not in ("id", "argv")}
        expect(same, f"{name}: part {k} has the group, recipes, timeout and needs of part 1")
        a = c["argv"]
        w, o = a[a.index("--work") + 1], a[a.index("--out") + 1]
        suffix = "" if m.PARTS[k - 1] == m.PARTS[0] else "-" + "-".join(m.PARTS[k - 1])  # part 1 keeps the old folder: the device part, whose {work}/ios-ext/out/device scripts/nested-store/build.py reads
        expect(w == "{work}/" + name + suffix and o == "{work}/" + name + suffix + ".json", f"{name}: part {k} has its own work folder and out file ({w}, {o})")
        rest = [x for i, x in enumerate(a) if x not in ("--part",) and (i == 0 or a[i - 1] != "--part") and x != w and x != o]
        base = [x for i, x in enumerate(first["argv"]) if x not in ("--part",) and (i == 0 or first["argv"][i - 1] != "--part") and x != first["argv"][first["argv"].index("--work") + 1] and x != first["argv"][first["argv"].index("--out") + 1]]
        expect(rest == base, f"{name}: part {k} runs the same command as part 1 but for the part, work folder and out file")
    w = json.load(open(os.path.join(REPO, "scripts/runner/shard-weights.json")))
    tw = w.get("toolchain_weights_ms", {})
    expect(all(c["id"] in tw for c in by_part.values()) and old not in tw, f"{name}: toolchain_weights_ms has every part and no old cell")


def compare(name, whole_path, part_paths):
    ids = lambda p: [c["id"] for c in json.load(open(p))["commands"]]
    negs = lambda p: {n["id"]: n["result"] for n in json.load(open(p))["negative_tests"]}
    whole, parts = ids(whole_path), [ids(p) for p in part_paths]
    allp = [i for p in parts for i in p]
    shared = SHARED[name]
    parts_targets = []
    for p in part_paths:
        ev = json.load(open(p))
        parts_targets.append({t for t in ALL if f"{t}-assemble" in [c["id"] for c in ev["commands"]]})
    revs = {json.load(open(p)).get("source", {}).get("revision", "none recorded") for p in part_paths}  # the whole run is of the old code, so it has an older revision (catalyst-lab records none)
    expect(len(revs) == 1, f"{name}: the parts are of one revision ({sorted(revs)})")
    expect(len(parts) >= 2, f"{name}: {len(parts)} part files")
    expect(set(allp) == set(whole), f"{name}: the parts run exactly the command ids of the whole run (lost {sorted(set(whole) - set(allp))}, extra {sorted(set(allp) - set(whole))})")
    twice = sorted(i for i in set(allp) if allp.count(i) > 1 and i not in shared)
    expect(not twice, f"{name}: no command id outside SHARED runs in two parts ({twice})")
    want = {i: sum(1 for ts in parts_targets if ts & need) for i, need in shared.items()}
    expect(all(allp.count(i) == want[i] for i in shared), f"{name}: each SHARED step runs in each part that has a target that needs it ({ {i: (allp.count(i), want[i]) for i in shared} })")
    expect(len(whole) == len(set(whole)), f"{name}: the whole run has no repeated command id")
    wn, pn = negs(whole_path), {}
    for p in part_paths:
        pn.update(negs(p))
    expect(set(wn) == set(pn), f"{name}: the negative tests of the parts are those of the whole run ({len(wn)} each)")
    expect(len(wn) == sum(len(negs(p)) for p in part_paths), f"{name}: no negative test runs in two parts")
    expect(all(v == "pass" for v in pn.values()), f"{name}: every negative test of the parts passes")
    chk = lambda p: [c["id"] for c in json.load(open(p)).get("checks", [])]  # catalyst-lab has checks beside the negative tests
    allc = [i for p in part_paths for i in chk(p)]
    expect(sorted(allc) == sorted(chk(whole_path)), f"{name}: the checks of the parts are those of the whole run, each once ({sorted(chk(whole_path))})")
    expect(all(c["result"] == "pass" for p in part_paths for c in json.load(open(p)).get("checks", [])), f"{name}: every check of the parts passes")
    outs = lambda p: [o["id"] for o in json.load(open(p)).get("outputs", [])]
    allo = [i for p in part_paths for i in outs(p)]
    expect(sorted(allo) == sorted(outs(whole_path)), f"{name}: the output ids of the parts are those of the whole run, each once (lost {sorted(set(outs(whole_path)) - set(allo))}, extra {sorted(set(allo) - set(outs(whole_path)))}, twice {sorted(i for i in set(allo) if allo.count(i) > 1)})")
    good = lambda p: (lambda e: e["all_ok"] if "all_ok" in e else e.get("conclusion", {}).get("result") != "fail")(json.load(open(p)))  # catalyst-lab: all_ok; visionos-lab: conclusion.result (partial is a pass)
    expect(good(whole_path) and all(good(p) for p in part_paths), f"{name}: the whole run and every part record a pass")


def main():
    argv = sys.argv[1:]
    if argv and argv[0] == "--evidence":
        name = argv[1]
        if name not in CELLS or len(argv) < 5:
            sys.exit("usage: selftest_toolchain_split.py --evidence ios-ext|tvos-lab|visionos-lab|catalyst-lab FULL.json PART1.json PART2.json ...")
        compare(name, argv[2], argv[3:])
    elif argv:
        sys.exit("usage: selftest_toolchain_split.py [--evidence NAME FULL.json PART.json...]")
    else:
        for name in CELLS:
            check_manifest(name, check_catalyst(name) if name == "catalyst-lab" else check_harness(name))
    print("FAILED: " + "; ".join(fails) if fails else "ALL OK")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
