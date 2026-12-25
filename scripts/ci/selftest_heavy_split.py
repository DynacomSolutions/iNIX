#!/usr/bin/env python3
"""13.INIX-905: the tvos-run, ios-lab-run, inix-build-ios, watchos-lab-run and lld-arm64e-run toolchain cells run as two cells each (python3 -I selftest_heavy_split.py; offline, a few seconds).

Each harness takes `--part K/2` (scripts/tvos/run.py, scripts/ios-lab/run.py and scripts/watchos-lab/build.py: the targets of part K; scripts/lld-arm64e/check.py: the platforms of part K).
`inix build` passes the part to scripts/ios-lab/run.py with `harness_part` in the request (internal/stages.go). This test proves that the parts together are the old cell, with no test lost and none run twice:
  partition   PARTS holds every target (platform) once, no part is empty, --part K/N selects the part K (a bad K/N is refused), no part is only an x86_64 simulator target (owner rule: no x86_64 Apple target of its own)
  owners      a check that no target owns (tvos: the finding and the negative tests, ios-lab: the arm64e.x1 probes and the device-triple link, lld: the stock-linker check) sits behind one guard that names the owner,
              and main() builds only the selected targets
  go          internal/stages.go names the first target of each part of ios-lab (labPartFirst), the request files of the two inix-build cells name `harness_part` K/2, the simulator one needs no device product
  manifest    one cell per part, `--part K/2` (inix build: the request) for K in 1..2, the old cell is gone, the parts differ only in id, work folder, out file and part (a folder per part: two parts in one job never collide)
  weights     every part has a weight in toolchain_weights_ms and the old cell has none
Optional proof against real runs (needs the SDKs, run by hand): the evidence-v1 files of one whole run (the code before the split) and of the part runs of one revision.
  python3 -I scripts/ci/selftest_heavy_split.py --evidence tvos|ios-lab|watchos-lab FULL.json PART1.json PART2.json [--stand-in]
  python3 -I scripts/ci/selftest_heavy_split.py --evidence lld-arm64e FULL.log PART1.log PART2.log [--stand-in]
It checks that the command ids of the parts are those of the whole run, that an id that is not SHARED runs in one part only, that the negative tests, the outputs (and for lld the printed check lines) are the same set,
and that each result is the one of the whole run. A run with a stand-in linker (no patched ld64.lld on the host) gives --stand-in: then results need not pass, they only need to agree with the whole run.
"""
import importlib.util, inspect, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "..", ".."))
# name -> (harness, the old cell id, the ids of the part cells in part order)
CELLS = {"tvos": ("scripts/tvos/run.py", "tvos-run", ["tvos-run-device", "tvos-run-simulator"]),
         "ios-lab": ("scripts/ios-lab/run.py", "ios-lab-run", ["ios-lab-run-device", "ios-lab-run-simulator"]),
         "watchos-lab": ("scripts/watchos-lab/build.py", "watchos-lab-run", ["watchos-lab-run-device", "watchos-lab-run-simulator"]),
         "lld-arm64e": ("scripts/lld-arm64e/check.py", "lld-arm64e-run", ["lld-arm64e-run-ios-tvos", "lld-arm64e-run-watchos-visionos"])}
INIX_BUILD = ("inix-build-ios", ["inix-build-ios-device", "inix-build-ios-simulator"], ["inix-build-request-device.json", "inix-build-request-simulator.json"])
# the targets that each harness has, besides TARGETS: ios-lab builds the arm64e slices only with the patched linker
EXTRA = {"ios-lab": {"device-arm64e", "device-arm64e-x1"}}
# steps that every part runs, because each part bundles resources that need them (a part that builds the target of an SDK family runs the steps of its own family only)
SHARED = {"tvos": set(), "ios-lab": {"nib-compile", "strings-compile"}, "watchos-lab": set(), "lld-arm64e": set()}
# the outputs that every part records, because the step that makes them is shared
SHARED_OUTPUTS = {"ios-lab": {"nib"}}
# the ids that only the owner part runs (main() guards them behind one check on the owner)
OWNED = {"tvos": ("NEG_OWNER", {"finding-wrong-sdk-compile", "neg-wrong-sdk-link", "neg-sim-sdk-for-device", "neg-unavailable-objc", "neg-unavailable-swift", "neg-verify-platform", "neg-verify-sdk", "neg-verify-family"}),
         "ios-lab": ("OWNER", {"x1-clang-compile", "neg-x1-swiftc", "neg-device-triple-simulator-sdk"})}
OWNER_PART = {"tvos": "device-arm64", "ios-lab": "device"}
fails = []


def expect(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


def load(name):
    path = os.path.join(REPO, CELLS[name][0])
    spec = importlib.util.spec_from_file_location("heavy_" + name.replace("-", "_"), path)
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


def block(src, guard):
    """The indented block that follows the first line that starts with `guard` (four spaces in), up to the next line at that indent or less."""
    lines = src.splitlines()
    i = next((k for k, l in enumerate(lines) if l.startswith(guard)), None)
    if i is None:
        return None
    out = []
    for l in lines[i + 1:]:
        if l.strip() and not l.startswith("        "):
            break
        out.append(l)
    return "\n".join(out)


def ids_of(text):
    return set(re.findall(r'\b(?:run|negative|nt|control)\(\s*f?"([^"]+)"', text))


def part_selector(name, m):
    """(select(part) -> the ids of the part, every id of the harness without a part, the PARTS tuple)."""
    if name == "tvos":
        return (lambda p: list(m.select_targets(p))), list(m.TARGETS)
    if name == "ios-lab":
        full = dict.fromkeys(list(m.TARGETS) + sorted(EXTRA["ios-lab"]), 1)  # every id that the harness can build
        return (lambda p: list(m.select_targets(p, full))), list(full)
    if name == "watchos-lab":
        return (lambda p: m.select_targets(p, list(m.TARGETS))), list(m.TARGETS)
    return (lambda p: m.select_plats(p)[0]), list(m.PLATS)


def check_harness(name):
    m, src = load(name)
    n = len(m.PARTS)
    sel, everything = part_selector(name, m)
    flat = [t for p in m.PARTS for t in p]
    expect(n == 2 and all(m.PARTS), f"{name}: {n} parts, none empty")
    expect(sorted(flat) == sorted(everything) and len(flat) == len(set(flat)), f"{name}: the parts hold every target once ({flat})")
    expect(sel(None) == everything, f"{name}: no --part selects everything")
    expect(all(sel(f"{k}/{n}") == list(m.PARTS[k - 1]) for k in range(1, n + 1)), f"{name}: --part K/{n} selects part K")
    expect(all(refused(sel, s) for s in ("0/%d" % n, "%d/%d" % (n + 1, n), "1/%d" % (n + 1), "1/1", "x", "1", "")), f"{name}: a bad --part is refused")
    expect(not any(all("x86_64" in t for t in p) for p in m.PARTS), f"{name}: no part is only an x86_64 target")
    body = inspect.getsource(m.main)
    if name == "lld-arm64e":
        expect(m.select_plats(None)[1] and [m.select_plats(f"{k}/2")[1] for k in (1, 2)] == [k == m.STOCK_PART for k in (1, 2)], f"{name}: the stock-linker check runs without a part and in part {m.STOCK_PART} only")
        expect("    if stock:\n        p = link(" in body and body.count("stock-ios-arm64e") == 1, f"{name}: the stock-linker check sits behind the stock flag, once")
        expect("for plat in plats:" in body and "in PLATS" not in body, f"{name}: main() walks the selected platforms, never PLATS")
        return m
    if name == "watchos-lab":
        expect(re.search(r"names = select_targets\(a\.part, ", body) is not None, f"{name}: the targets to build come from select_targets")
        expect("pool.map(build_recorded, names)" in body and body.count("build_target(") == 2, f"{name}: only build_recorded builds, and it takes the selected targets")
        expect(not re.search(r"\bfor \w+ in TARGETS\b|TARGETS\.(items|values|keys)\(", body), f"{name}: main() never walks TARGETS")
        # `built` holds the selected targets only, and every later step (assertions, gate, bundles, negatives, gaps) reads a target from it, so a step of a target of the other part is skipped
        expect("for t, (ok, c, o) in zip(names, done): built[t] = ok" in body.replace("\n", " ").replace("    ", " ") or "built[t] = ok" in body, f"{name}: built holds the selected targets")
        # a line that names a target id needs `built`, `bpath`, `ok.get` or a TARGETS lookup on the line, on the line below (a `for` header whose body skips with `continue`), or in the guard of an enclosing block:
        # a step of the other part is then skipped, not crashed
        lines = body.splitlines()
        tid = re.compile(r'"(' + "|".join(re.escape(t) for t in m.TARGETS) + r')"')
        ok = ("built", "bpath", "TARGETS[", "ok.get")

        def guarded(i):
            if any(k in lines[i] for k in ok) or (i + 1 < len(lines) and any(k in lines[i + 1] for k in ok) and "continue" in lines[i + 1]):
                return True
            ind = len(lines[i]) - len(lines[i].lstrip())
            for j in range(i - 1, -1, -1):  # the enclosing block headers, nearest first
                jn = len(lines[j]) - len(lines[j].lstrip())
                if lines[j].strip() and jn < ind:
                    if lines[j].lstrip().startswith(("if ", "for ", "while ")) and any(k in lines[j] for k in ok):
                        return True
                    ind = jn
            return False
        bare = [l.strip() for i, l in enumerate(lines) if tid.search(l) and not guarded(i)]
        expect(not bare and body.count("built.get(") + body.count("in built") >= 8, f"{name}: every step that names a target reads it from `built` ({bare[:2]})")
        return m
    owner_name, owned = OWNED[name]
    owner = getattr(m, owner_name)
    expect(owner == OWNER_PART[name] and owner in m.TARGETS, f"{name}: the owner of the unowned checks is {OWNER_PART[name]} ({owner})")
    blk = block(src, f"    if {owner_name} in sel:")
    expect(blk is not None, f"{name}: main() has the {owner_name} guard")
    inside = ids_of(blk or "")
    expect(inside >= owned, f"{name}: the guarded block holds every owned id (missing {sorted(owned - inside)})")
    outside = ids_of(src.replace(blk or "\0", ""))
    expect(not (outside & owned), f"{name}: no owned id outside the guard ({sorted(outside & owned)})")
    expect(src.count(f"if {owner_name} in sel:") == 1, f"{name}: one guard")
    expect(not re.search(r"\bin TARGETS\b|TARGETS\.(items|values|keys)\(|len\(TARGETS\)|for \w+ in TARGETS|\bin targets\b|\btargets\.(items|values|keys)\(", body.replace("select_targets(a.part, targets)", "")), f"{name}: main() never walks TARGETS (it takes the selected targets)")
    expect(re.search(r"for tid, \(.*\) in sel\.items\(\)", body) is not None, f"{name}: the target loop takes the selected targets")
    return m


def check_manifest(name, m, old, ids, cells, w):
    harness = CELLS[name][0] if name in CELLS else None
    n = len(ids)
    byid = {c["id"]: c for c in cells}
    expect(old not in byid, f"{name}: the old cell {old} is gone from the manifest")
    expect(all(i in byid for i in ids), f"{name}: the part cells {ids} are in the manifest")
    if not all(i in byid for i in ids):
        return
    mine = [byid[i] for i in ids]
    if harness:
        expect(sorted(c["id"] for c in cells if c.get("harness") == harness) == sorted(ids), f"{name}: the cells that run {harness} are the part cells")
    first = mine[0]
    for k, c in enumerate(mine, 1):
        a = c["argv"]
        if harness:
            expect(a.count("--part") == 1 and a[a.index("--part") + 1] == f"{k}/{n}", f"{name}: part {k} runs --part {k}/{n}")
            expect(len({x["argv"][x["argv"].index("--work") + 1] for x in mine}) == n, f"{name}: each part has its own work folder")
            expect(all(x["argv"][x["argv"].index("--out") + 1] == x["argv"][x["argv"].index("--work") + 1] + ".json" for x in mine) if "--out" in a else True, f"{name}: each out file is its work folder and .json")
            keep = lambda argv: [x for i, x in enumerate(argv) if x not in ("--part", "--work", "--out") and (i == 0 or argv[i - 1] not in ("--part", "--work", "--out"))]
            expect(keep(a) == keep(first["argv"]), f"{name}: part {k} runs the same command as part 1 but for the part, work folder and out file")
        expect({key: v for key, v in c.items() if key not in ("id", "argv")} == {key: v for key, v in first.items() if key not in ("id", "argv")}, f"{name}: part {k} has the group, recipes, timeout and needs of part 1")
    tw = w["toolchain_weights_ms"]
    expect(all(i in tw for i in ids) and old not in tw, f"{name}: toolchain_weights_ms has every part and no old cell")


def check_go():
    src = open(os.path.join(REPO, "internal/stages.go")).read()
    m = re.search(r"var labPartFirst = \[\]string\{([^}]*)\}", src)
    go = re.findall(r'"([^"]+)"', m.group(1)) if m else None
    lab, _ = load("ios-lab")
    expect(go == [p[0] for p in lab.PARTS], f"inix-build-ios: internal/stages.go labPartFirst {go} is the first target of each part of ios-lab {[p[0] for p in lab.PARTS]}")
    old, ids, reqs = INIX_BUILD
    cells = {c["id"]: c for c in json.load(open(os.path.join(REPO, "scripts/runner/manifest.json")))["cells"]}
    expect(old not in cells and all(i in cells for i in ids), f"inix-build-ios: the old cell is gone and the part cells {ids} are in the manifest")
    if not all(i in cells for i in ids):
        return
    outs, files = set(), []
    for k, (i, rq) in enumerate(zip(ids, reqs), 1):
        a = cells[i]["argv"]
        req = a[a.index("--request") + 1]
        expect(req == "examples/ios-ipados-lab/" + rq and os.path.isfile(os.path.join(REPO, req)), f"inix-build-ios: part {k} reads {req}")
        doc = json.load(open(os.path.join(REPO, req)))
        files.append(doc)
        expect(doc.get("harness_part") == f"{k}/2", f"inix-build-ios: {rq} has harness_part {k}/2")
        outs.add(a[a.index("--out") + 1])
    expect(len(outs) == 2, "inix-build-ios: each part has its own out file")
    expect(files[0].get("ipa_dir") and "launch_check" not in files[0], "inix-build-ios: part 1 (device) packages and signs the .ipa and keeps the launch check")
    expect(files[1].get("launch_check") == "off" and "ipa_dir" not in files[1], "inix-build-ios: part 2 (simulator) has no device product: launch check off, no .ipa")
    rest = [{k: v for k, v in files[i].items() if k not in ("harness_part", "ipa_dir", "launch_check")} for i in (0, 1)]
    base = {k: v for k, v in json.load(open(os.path.join(REPO, "examples/ios-ipados-lab/inix-build-request.json"))).items() if k != "ipa_dir"}
    expect(rest[0] == rest[1] == base, "inix-build-ios: the parts differ from the whole request (still in the repository) in harness_part, ipa_dir and launch_check only")
    a0, a1 = (cells[i]["argv"] for i in ids)
    drop = lambda a: [x for x in a if not x.endswith(".json")]
    expect(drop(a0) == drop(a1), "inix-build-ios: the two cells run the same command but for the request and the out file")
    expect({k: v for k, v in cells[ids[0]].items() if k not in ("id", "argv")} == {k: v for k, v in cells[ids[1]].items() if k not in ("id", "argv")}, "inix-build-ios: the cells have the same group, recipes, timeout and needs")


def evidence_ids(path):
    ev = json.load(open(path))
    return ([c["id"] for c in ev["commands"]], {n["id"]: n["result"] for n in ev["negative_tests"]}, [o["id"] for o in ev.get("outputs", [])], ev)


def compare(name, whole, parts, stand_in):
    wc, wn, wo, wev = evidence_ids(whole)
    pcs, pns, pos, pevs = zip(*(evidence_ids(p) for p in parts))
    allc = [i for p in pcs for i in p]
    shared = SHARED[name]
    expect(len(parts) == 2, f"{name}: {len(parts)} part files")
    expect(len({e.get("source", {}).get("revision") for e in pevs}) == 1, f"{name}: the parts are of one revision")
    expect(set(allc) == set(wc), f"{name}: the parts run exactly the command ids of the whole run (lost {sorted(set(wc) - set(allc))}, extra {sorted(set(allc) - set(wc))})")
    twice = sorted(i for i in set(allc) if allc.count(i) > 1 and i not in shared)
    expect(not twice, f"{name}: no command id outside SHARED runs in two parts ({twice})")
    expect(all(allc.count(i) <= len(parts) for i in shared) and all(allc.count(i) == len(parts) for i in shared), f"{name}: each SHARED step runs once in each part ({sorted(shared)})")
    expect(len(wc) == len(set(wc)), f"{name}: the whole run has no repeated command id")
    pn = {}
    for d in pns:
        pn.update(d)
    expect(set(wn) == set(pn) and sum(len(d) for d in pns) == len(pn), f"{name}: the negative tests of the parts are those of the whole run, each once ({len(wn)})")
    expect(all(pn.get(i) == r for i, r in wn.items()), f"{name}: each negative test has the result of the whole run")
    allo = [i for p in pos for i in p]
    so = SHARED_OUTPUTS.get(name, set())
    once = [i for i in allo if i not in so]
    expect(sorted(once) == sorted(i for i in wo if i not in so) and all(allo.count(i) == len(parts) for i in so) and all(wo.count(i) == 1 for i in so),
           f"{name}: the output ids of the parts are those of the whole run, each once (a shared output once per part: {sorted(so)}); lost {sorted(set(wo) - set(allo))}, extra {sorted(set(allo) - set(wo))}, twice {sorted(i for i in set(once) if once.count(i) > 1)}")
    exits = lambda ev: {c["id"]: c["exit_code"] for c in ev["commands"]}
    we = exits(wev)
    same = all(exits(e)[i] == we[i] for e in pevs for i in exits(e) if i in we)
    expect(same, f"{name}: each command has the exit code of the whole run")
    res = lambda ev: ev["conclusion"]["result"]
    if stand_in:
        print(f"note: stand-in linker: whole run {res(wev)}, parts {[res(e) for e in pevs]}; results are compared, not required to pass")
    else:
        expect(res(wev) != "fail" and all(res(e) != "fail" for e in pevs) and all(r == "pass" for r in list(pn.values())), f"{name}: the whole run and every part record a pass")


def lld_lines(path):
    keys = []
    for l in open(path):
        l = re.sub(r"^\d+\.\d+ ", "", l.rstrip("\n"))  # an optional time stamp of the run script
        m = re.match(r"^(ok  |FAIL) (patched .+? (?:arm64e|arm64)|stock ld64\.lld)\b(.*)$", l)
        if m:
            keys.append((m[2], m[1].strip()))
    return keys


def compare_lld(whole, parts, stand_in):
    w = lld_lines(whole)
    ps = [lld_lines(p) for p in parts]
    allp = [k for p in ps for k in p]
    expect(len(w) > 0 and len(parts) == 2, f"lld-arm64e: {len(w)} check lines in the whole run, {len(parts)} part files")
    expect(sorted(k for k, _ in allp) == sorted(k for k, _ in w), f"lld-arm64e: the check lines of the parts are those of the whole run, each once (lost {sorted(set(k for k, _ in w) - set(k for k, _ in allp))}, extra {sorted(set(k for k, _ in allp) - set(k for k, _ in w))})")
    expect(len({k for k, _ in allp}) == len(allp), "lld-arm64e: no check line runs in two parts")
    expect(sum(1 for k, _ in allp if k.startswith("stock")) == 1, "lld-arm64e: the stock-linker check runs once")
    expect(dict(allp) == dict(w), "lld-arm64e: each check has the result of the whole run")
    if not stand_in:
        expect(all(r == "ok" for _, r in allp) and all(r == "ok" for _, r in w), "lld-arm64e: every check of the whole run and of the parts passes")
    else:
        print(f"note: stand-in linker: whole run {sum(1 for _, r in w if r == 'ok')} of {len(w)} checks ok, parts {sum(1 for _, r in allp if r == 'ok')} of {len(allp)}")


def main():
    argv = sys.argv[1:]
    stand_in = "--stand-in" in argv
    argv = [a for a in argv if a != "--stand-in"]
    if argv and argv[0] == "--evidence":
        name = argv[1] if len(argv) > 1 else ""
        if name not in CELLS or len(argv) < 5:
            sys.exit("usage: selftest_heavy_split.py --evidence tvos|ios-lab|watchos-lab|lld-arm64e FULL PART1 PART2 [--stand-in]")
        if name == "lld-arm64e":
            compare_lld(argv[2], argv[3:], stand_in)
        else:
            compare(name, argv[2], argv[3:], stand_in)
    elif argv:
        sys.exit("usage: selftest_heavy_split.py [--evidence NAME FULL PART PART [--stand-in]]")
    else:
        cells = json.load(open(os.path.join(REPO, "scripts/runner/manifest.json")))["cells"]
        w = json.load(open(os.path.join(REPO, "scripts/runner/shard-weights.json")))
        for name, (harness, old, ids) in CELLS.items():
            m = check_harness(name)
            check_manifest(name, m, old, ids, cells, w)
        check_go()
        old, ids, _ = INIX_BUILD
        expect(old not in w["toolchain_weights_ms"] and all(i in w["toolchain_weights_ms"] for i in ids), "inix-build-ios: toolchain_weights_ms has both parts and no old cell")
    print("FAILED: " + "; ".join(fails) if fails else "ALL OK")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
