#!/usr/bin/env python3 -I
"""Validate examples/shared-core/coverage.json (INIX-023).

  python3 -I scripts/coverage/validate.py [--manifest PATH] [--root REPO]
  python3 -I scripts/coverage/validate.py --self-test

Fails when a capability lacks an assertion, a symbol or test it names does not exist,
an inventory row owned by 5.INIX-023 has no capability, or a platform status claims
more than the recorded builds and tests support.
JSON Schema shape is checked separately by `go test ./schemas/`.
"""
import argparse, copy, csv, json, os, re, sys
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../lib"))
import board_refs  # rows of TASKS.md by old or new id (scripts/lib/board_refs.py)

OWNER = "5.INIX-023"
CROSS = ("macOS", "iOS", "iOSSimulator", "tvOS", "watchOS", "visionOS")


def validate(m, root):
    errs = []
    pkg = os.path.join(root, m["package"])
    read = lambda rel: open(os.path.join(pkg, rel), encoding="utf-8").read()
    builds = {b["id"]: b for b in m["builds"]}
    if len(builds) != len(m["builds"]):
        errs.append("duplicate build id")
    owned = {r["id"] for r in csv.DictReader(open(os.path.join(root, m["inventory"]), encoding="utf-8")) if OWNER in r["owning_row"]}
    covered = {c["csv_id"] for c in m["capabilities"]}
    for missing in sorted(owned - covered):
        errs.append(f"inventory row {missing} has no capability")
    for extra in sorted(covered - owned):
        errs.append(f"csv_id {extra} is not owned by {OWNER}")
    ids = [c["id"] for c in m["capabilities"]]
    if len(set(ids)) != len(ids):
        errs.append("duplicate capability id")
    for c in m["capabilities"]:
        cid = c["id"]
        if not c.get("assertions"):
            errs.append(f"{cid}: no assertion")
        if not c.get("symbols"):
            errs.append(f"{cid}: no symbol")
        for s in c.get("symbols", []):
            try:
                if not re.search(r"\b" + re.escape(s["name"]) + r"\b", read(s["file"])):
                    errs.append(f"{cid}: symbol {s['name']} not in {s['file']}")
            except OSError:
                errs.append(f"{cid}: symbol file {s['file']} unreadable")
        tests, bids = [], []
        for a in c.get("assertions", []):
            if a["kind"] == "test":
                tests.append(a["id"])
                cls, _, fn = a["id"].partition(".")
                src = "".join(read(os.path.join("Tests/ShareCoreTests", f)) for f in sorted(os.listdir(os.path.join(pkg, "Tests/ShareCoreTests"))) if f.endswith(".swift"))
                if not (re.search(r"class\s+" + re.escape(cls) + r"\b", src) and re.search(r"func\s+" + re.escape(fn) + r"\s*\(", src)):
                    errs.append(f"{cid}: test {a['id']} not found")
                elif not re.search(r"\bXCT\w+\(", src[src.index("func " + fn):].split("\n    func ")[0]):
                    errs.append(f"{cid}: test {a['id']} has no XCT assertion")
            elif a["id"] in builds:
                bids.append(a["id"])
            else:
                errs.append(f"{cid}: unknown build assertion {a['id']}")
        p = c["platforms"]
        if p["linux"] == "host-tested" and not tests:
            errs.append(f"{cid}: linux host-tested without a test assertion")
        if p["linux"] == "cross-compiled" or any(p[k] == "host-tested" for k in CROSS):
            errs.append(f"{cid}: status not possible on that platform")
        for k in CROSS:
            passed = any(b["platform"] == k and b["result"] == "pass" for b in builds.values())
            if (p[k] == "cross-compiled") != passed:
                errs.append(f"{cid}: {k} is {p[k]} but builds say pass={passed}")
    errs += validate_canaries(m, root)
    errs += validate_ui(m, root)
    errs += validate_vision(m, root)
    errs += validate_macos(m, root)
    errs += validate_ios(m, root)
    errs += validate_ios_ext(m, root)
    errs += validate_companion(m, root)
    errs += validate_tv(m, root)
    errs += validate_media(m, root)
    errs += validate_ui(m, root, "persist_net", PERSIST_OWNER)
    return errs


def validate_canaries(m, root):
    """5.INIX-028: every canary in api-canaries/canaries.json is mapped, exists in its source and has an owned inventory row."""
    errs = []
    cm = json.load(open(os.path.join(root, "examples/api-canaries/canaries.json")))
    rows = {r["id"]: r for r in csv.DictReader(open(os.path.join(root, m["inventory"]), encoding="utf-8"))}
    mapped = {c["id"]: c for c in m.get("canaries", [])}
    for c in cm["canaries"]:
        x = mapped.get(c["id"])
        if not x:
            errs.append(f"canary {c['id']} is not mapped in coverage.json"); continue
        if x["symbol"] != c["symbol"] or x["file"] != "examples/api-canaries/" + c["source"]:
            errs.append(f"canary {c['id']}: symbol or file differs from canaries.json")
        try:
            if not re.search(r"\b" + re.escape(x["symbol"]) + r"\b", open(os.path.join(root, x["file"]), encoding="utf-8").read()):
                errs.append(f"canary {c['id']}: symbol {x['symbol']} not in {x['file']}")
        except OSError:
            errs.append(f"canary {c['id']}: file {x['file']} unreadable")
        if not x.get("availability") or not x.get("assertion"):
            errs.append(f"canary {c['id']}: no availability or assertion")
        if c["kind"] == "api" and (c.get("csv_id") != x.get("csv_id") or "5.INIX-028" not in rows.get(x.get("csv_id"), {}).get("owning_row", "") or rows[x["csv_id"]]["new_in_27"] != "yes"):
            errs.append(f"canary {c['id']}: csv_id must be a new-in-27 inventory row owned by 5.INIX-028")
    for k in sorted(set(mapped) - {c["id"] for c in cm["canaries"]}):
        errs.append(f"canary {k} is mapped but not in canaries.json")
    if {c["kind"] for c in cm["canaries"]} != {"api", "compiler"}:
        errs.append("canaries need at least one api and one compiler entry")
    return errs


UI_OWNER = "5.INIX-025"
PERSIST_OWNER = "5.INIX-024"
UI_TID = {"iOS": "ios", "iOSSimulator": "iossimulator", "tvOS": "tvos", "macOS": "macos"}


def validate_ui(m, root, key="ui_probes", owner=UI_OWNER):
    """5.INIX-025 (ui_probes) and 5.INIX-024 (persist_net): probe blocks with the same shape. Cells claim only what the evidence record and the sources support."""
    errs = []
    ui = m.get(key)
    if not ui:
        return [f"{key} block missing"]
    rd = lambda rel: open(os.path.join(root, rel), encoding="utf-8").read()
    ev = json.load(open(os.path.join(root, ui["evidence"]), encoding="utf-8"))
    ok_cmd = {c["id"] for c in ev["commands"] if c["exit_code"] == 0}
    neg_ok = {n["id"] for n in ev["negative_tests"] if n["result"] == "pass"}
    builds = {b["id"]: b for b in ui["builds"]}
    if len(builds) != len(ui["builds"]):
        errs.append(f"{key}: duplicate build id")
    for b in builds.values():
        if b["id"].rsplit("-", 1)[1] != UI_TID[b["platform"]]:
            errs.append(f"{key} build {b['id']}: id does not match platform {b['platform']}")
        if (b["result"] == "pass") != (b["id"] + "-assert" in ok_cmd):
            errs.append(f"{key} build {b['id']}: result {b['result']} disagrees with the evidence record")
    owned = {r["id"] for r in csv.DictReader(open(os.path.join(root, m["inventory"]), encoding="utf-8")) if owner in r["owning_row"]}
    covered = {p["csv_id"] for p in ui["probes"]}
    gapped = {g["csv_id"] for g in ui["gaps"]}
    for x in sorted(owned - covered - gapped):
        errs.append(f"{key}: inventory row {x} has neither a probe nor a recorded gap")
    for x in sorted((covered | gapped) - owned):
        errs.append(f"{key}: csv_id {x} is not owned by {owner}")
    for x in sorted(covered & gapped):
        errs.append(f"{key}: csv_id {x} is both covered and a gap")
    ids = [p["id"] for p in ui["probes"]]
    if len(set(ids)) != len(ids):
        errs.append(f"{key}: duplicate probe id")
    tests_src = ""
    for tdir, _, fs in sorted(os.walk(os.path.join(root, ui["package"], "Tests"))):
        for f in sorted(fs):
            if f.endswith(".swift"):
                tests_src += open(os.path.join(tdir, f), encoding="utf-8").read()
    for p in ui["probes"]:
        pid = p["id"]
        try:
            if not re.search(r"\b" + re.escape(p["symbol"]) + r"\b", rd(p["file"])):
                errs.append(f"{pid}: symbol {p['symbol']} not in {p['file']}")
        except OSError:
            errs.append(f"{pid}: file {p['file']} unreadable")
        if not p.get("builds") and not p.get("tests"):
            errs.append(f"{pid}: no build and no test")
        for b in p.get("builds", []):
            if b not in builds:
                errs.append(f"{pid}: unknown build {b}")
        for t in p.get("tests", []):
            cls, _, fn = t.partition(".")
            body = tests_src[tests_src.find("func " + fn):].split("\n    func ")[0] if re.search(r"func\s+" + re.escape(fn) + r"\s*\(", tests_src) else ""
            if not re.search(r"class\s+" + re.escape(cls) + r"\b", tests_src) or not re.search(r"\bXCT\w+\(", body):
                errs.append(f"{pid}: test {t} not found or has no XCT assertion")
        pl = p["platforms"]
        if ("linux" in pl) != bool(p.get("tests")):
            errs.append(f"{pid}: linux host-tested needs tests, and tests need linux host-tested")
        for plat, tid in UI_TID.items():
            passed = any(builds[b]["platform"] == plat and builds[b]["result"] == "pass" for b in p.get("builds", []) if b in builds)
            if (pl[plat] == "cross-compiled") != passed:
                errs.append(f"{pid}: {plat} is {pl[plat]} but its builds say pass={passed}")
            if pl[plat] == "unavailable" and f"neg-unavailable-{tid}" not in neg_ok:
                errs.append(f"{pid}: {plat} unavailable without a passing negative compile test")
        for plat in ("watchOS", "visionOS"):
            if pl[plat] != "not-run":
                errs.append(f"{pid}: {plat} is {pl[plat]} but no {plat} build exists in this row")
    for g in ui["gaps"]:
        if not g.get("reason"):
            errs.append(f"gap {g['csv_id']}: no reason")
    return errs


VISION_OWNER = "7.INIX-037"


def validate_vision(m, root):
    """7.INIX-037: examples/visionos-lab. Statuses follow the evidence record; the Reality asset row may never claim a build."""
    errs = []
    v = m.get("visionos_lab")
    if not v:
        return ["visionos_lab block missing"]
    rd = lambda rel: open(os.path.join(root, rel), encoding="utf-8").read()
    ev = json.load(open(os.path.join(root, v["evidence"]), encoding="utf-8"))
    ok_cmd = {c["id"] for c in ev["commands"] if c["exit_code"] == 0}
    neg_ok = {n["id"] for n in ev["negative_tests"] if n["result"] == "pass"}
    builds = {b["id"]: b for b in v["builds"]}
    for b in builds.values():
        if (b["result"] == "pass") != (b["id"] + "-assert" in ok_cmd):
            errs.append(f"vision build {b['id']}: result {b['result']} disagrees with the evidence record")
    if v["canary_gate"] not in ok_cmd:
        errs.append(f"vision: canary gate command {v['canary_gate']} did not pass in the evidence record")
    for n in ("neg-ios-only-api-device", "neg-no-scene-manifest-device"):
        if n not in neg_ok:
            errs.append(f"vision: negative test {n} did not pass in the evidence record")
    allpass = bool(builds) and all(b["result"] == "pass" for b in builds.values())
    rows = board_refs.load_optional(root)
    owned = {r["id"] for r in csv.DictReader(open(os.path.join(root, m["inventory"]), encoding="utf-8")) if VISION_OWNER in r["owning_row"]}
    seen = [c["csv_id"] for c in v["capabilities"]]
    for x in sorted(owned - set(seen)):
        errs.append(f"vision: inventory row {x} has no capability")
    for x in sorted(set(seen) - owned):
        errs.append(f"vision: csv_id {x} is not owned by {VISION_OWNER}")
    if len(set(seen)) != len(seen):
        errs.append("vision: duplicate csv_id")
    pkg = v["package"]
    sym = lambda x, what: (errs.append(f"{what}: symbol {x['symbol']} not in {x['file']}") if not _has(rd(os.path.join(pkg, x["file"])), x["symbol"]) else None)
    for c in v["capabilities"]:
        try:
            sym(c, c["id"])
        except OSError:
            errs.append(f"{c['id']}: file {c['file']} unreadable")
        real = c["csv_id"] == "reality-assets"
        # Reality content is a packed USDZ (7.INIX-250): packaged at best, never cross-compiled (no .reality is built).
        if (c["status"] == ("packaged" if real else "cross-compiled")) != allpass:
            errs.append(f"{c['id']}: status {c['status']} disagrees with the builds (pass={allpass})")
        if real and c["status"] == "cross-compiled":
            errs.append(f"{c['id']}: no Linux tool compiles Reality content, so it cannot claim {c['status']}")
        if c["status"] == "not-run" and not (c.get("reason") and c.get("row")):
            errs.append(f"{c['id']}: not-run needs a reason and a row")
        if c.get("row") and not board_refs.exists(rows, c["row"]):
            errs.append(f"{c['id']}: row {c['row']} is not on the board")
    for f in v["features"]:
        try:
            sym(f, f["id"])
        except OSError:
            errs.append(f"{f['id']}: file {f['file']} unreadable")
        if (f["status"] == "cross-compiled") != allpass:
            errs.append(f"{f['id']}: status {f['status']} disagrees with the builds (pass={allpass})")
    for g in v["gaps"]:
        for r in g["rows"]:
            if not board_refs.exists(rows, r):
                errs.append(f"gap {g['id']}: row {r} is not on the board")
    return errs


TV_OWNER = "6.INIX-031"


def validate_tv(m, root):
    """6.INIX-031: examples/tvos-lab. Statuses follow the evidence record; the brand-assets row may never claim a build."""
    errs = []
    v = m.get("tvos_lab")
    if not v:
        return ["tvos_lab block missing"]
    rd = lambda rel: open(os.path.join(root, rel), encoding="utf-8").read()
    ev = json.load(open(os.path.join(root, v["evidence"]), encoding="utf-8"))
    ok_cmd = {c["id"] for c in ev["commands"] if c["exit_code"] == 0}
    neg_ok = {n["id"] for n in ev["negative_tests"] if n["result"] == "pass"}
    builds = {b["id"]: b for b in v["builds"]}
    for b in builds.values():
        if (b["result"] == "pass") != (b["id"] + "-assert" in ok_cmd):
            errs.append(f"tv build {b['id']}: result {b['result']} disagrees with the evidence record")
    if v["canary_gate"] not in ok_cmd:
        errs.append(f"tv: canary gate command {v['canary_gate']} did not pass in the evidence record")
    for n in ("neg-ios-only-api-device", "neg-coremotion-device", "neg-appex-wrong-folder-device", "neg-actool-brand-assets"):
        if n not in neg_ok:
            errs.append(f"tv: negative test {n} did not pass in the evidence record")
    allpass = bool(builds) and all(b["result"] == "pass" for b in builds.values())
    rows = board_refs.load_optional(root)
    owned = {r["id"] for r in csv.DictReader(open(os.path.join(root, m["inventory"]), encoding="utf-8")) if TV_OWNER in r["owning_row"]}
    seen = [c["csv_id"] for c in v["capabilities"]]
    for x in sorted(owned - set(seen)):
        errs.append(f"tv: inventory row {x} has no capability")
    for x in sorted(set(seen) - owned):
        errs.append(f"tv: csv_id {x} is not owned by {TV_OWNER}")
    if len(set(seen)) != len(seen):
        errs.append("tv: duplicate csv_id")
    pkg = v["package"]
    sym = lambda x, what: (errs.append(f"{what}: symbol {x['symbol']} not in {x['file']}") if not _has(rd(os.path.join(pkg, x["file"])), x["symbol"]) else None)
    for c in v["capabilities"]:
        try:
            sym(c, c["id"])
        except OSError:
            errs.append(f"{c['id']}: file {c['file']} unreadable")
        if (c["status"] == "cross-compiled") != (allpass and c["csv_id"] != "tv-brand-assets"):
            errs.append(f"{c['id']}: status {c['status']} disagrees with the builds (pass={allpass})")
        if c["csv_id"] == "tv-brand-assets" and c["status"] != "not-run":
            errs.append(f"{c['id']}: no Linux tool writes tvOS brand assets, so it cannot claim {c['status']}")
        if c["status"] == "not-run" and not (c.get("reason") and c.get("row")):
            errs.append(f"{c['id']}: not-run needs a reason and a row")
        if c.get("row") and not board_refs.exists(rows, c["row"]):
            errs.append(f"{c['id']}: row {c['row']} is not on the board")
    for f in v["features"]:
        try:
            sym(f, f["id"])
        except OSError:
            errs.append(f"{f['id']}: file {f['file']} unreadable")
        if (f["status"] == "cross-compiled") != allpass:
            errs.append(f"{f['id']}: status {f['status']} disagrees with the builds (pass={allpass})")
    for g in v["gaps"]:
        for r in g["rows"]:
            if not board_refs.exists(rows, r):
                errs.append(f"gap {g['id']}: row {r} is not on the board")
    return errs


IOS_OWNER = "6.INIX-029"


def validate_ios(m, root):
    """6.INIX-029: examples/ios-ipados-lab. Statuses follow the evidence record; the arm64e.x1 row claims a build only when the device-arm64e-x1 build passed."""
    errs = []
    v = m.get("ios_lab")
    if not v:
        return ["ios_lab block missing"]
    rd = lambda rel: open(os.path.join(root, rel), encoding="utf-8").read()
    ev = json.load(open(os.path.join(root, v["evidence"]), encoding="utf-8"))
    ok_cmd = {c["id"] for c in ev["commands"] if c["exit_code"] == 0}
    neg_ok = {n["id"] for n in ev["negative_tests"] if n["result"] == "pass"}
    builds = {b["id"]: b for b in v["builds"]}
    for b in builds.values():
        if (b["result"] == "pass") != (b["id"] + "-assert" in ok_cmd):
            errs.append(f"ios build {b['id']}: result {b['result']} disagrees with the evidence record")
    if v["canary_gate"] not in ok_cmd:
        errs.append(f"ios: canary gate command {v['canary_gate']} did not pass in the evidence record")
    for n in ("neg-unavailable-api-device", "neg-no-camera-usage-device", "neg-no-ipad-orientations-device", "neg-gate-floor-27.1"):
        if n == "neg-gate-floor-27.1" and "neg-gate-floor-27.9" in neg_ok: continue  # 5.INIX-518: against the 27.1 SDK the lab gate rejects floor 27.9 instead
        if n not in neg_ok:
            errs.append(f"ios: negative test {n} did not pass in the evidence record")
    allpass = bool(builds) and all(b["result"] == "pass" for b in builds.values())
    rows = board_refs.load_optional(root)
    owned = {r["id"] for r in csv.DictReader(open(os.path.join(root, m["inventory"]), encoding="utf-8")) if IOS_OWNER in r["owning_row"]}
    seen = [c["csv_id"] for c in v["capabilities"]]
    for x in sorted(owned - set(seen)):
        errs.append(f"ios: inventory row {x} has no capability")
    for x in sorted(set(seen) - owned):
        errs.append(f"ios: csv_id {x} is not owned by {IOS_OWNER}")
    if len(set(seen)) != len(seen):
        errs.append("ios: duplicate csv_id")
    pkg = v["package"]
    sym = lambda x, what: (errs.append(f"{what}: symbol {x['symbol']} not in {x['file']}") if not _has(rd(os.path.join(pkg, x["file"])), x["symbol"]) else None)
    onboard = lambda r: board_refs.exists(rows, r)
    for c in v["capabilities"]:
        try:
            sym(c, c["id"])
        except OSError:
            errs.append(f"{c['id']}: file {c['file']} unreadable")
        if (c["status"] == "cross-compiled") != allpass:
            errs.append(f"{c['id']}: status {c['status']} disagrees with the builds (pass={allpass})")
        if c["csv_id"] == "arm64e-x1" and c["status"] != "not-run" and "device-arm64e-x1" not in builds:
            errs.append(f"{c['id']}: no arm64e.x1 build is listed, so it cannot claim {c['status']}")
        if c["status"] == "not-run" and not (c.get("reason") and c.get("row")):
            errs.append(f"{c['id']}: not-run needs a reason and a row")
        if c.get("row") and not onboard(c["row"]):
            errs.append(f"{c['id']}: row {c['row']} is not on the board")
    for f in v["features"]:
        try:
            sym(f, f["id"])
        except OSError:
            errs.append(f"{f['id']}: file {f['file']} unreadable")
        if (f["status"] == "cross-compiled") != allpass:
            errs.append(f"{f['id']}: status {f['status']} disagrees with the builds (pass={allpass})")
    for g in v["gaps"]:
        for r in g["rows"]:
            if not onboard(r):
                errs.append(f"gap {g['id']}: row {r} is not on the board")
    return errs


COMPANION_OWNER = "7.INIX-036"


def validate_companion(m, root):
    """7.INIX-036: examples/watch-companion. Statuses follow the evidence record: cross-compiled needs every slice linked, the Linux codec tests passed and every negative reproduced."""
    errs = []
    v = m.get("watch_companion")
    if not v:
        return ["watch_companion block missing"]
    rd = lambda rel: open(os.path.join(root, rel), encoding="utf-8").read()
    ev = json.load(open(os.path.join(root, v["evidence"]), encoding="utf-8"))
    ok_cmd = {c["id"] for c in ev["commands"] if c["exit_code"] == 0}
    neg_ok = {n["id"] for n in ev["negative_tests"] if n["result"] == "pass"}
    for b in v["builds"]:
        if (b["result"] == "pass") != (b["command"] in ok_cmd):
            errs.append(f"companion build {b['id']}: result {b['result']} disagrees with the evidence record")
    cd = v["codec"]
    if cd["command"] not in ok_cmd:
        errs.append(f"companion codec: Linux test command {cd['command']} did not pass in the evidence record")
    for case in cd["cases"]:
        if not re.search(r"func " + re.escape(case) + r"\(", rd(cd["tests"])):
            errs.append(f"companion codec: test case {case} not in {cd['tests']}")
    for n in v["negatives"]:
        if n not in neg_ok:
            errs.append(f"companion: negative test {n} did not pass in the evidence record")
    allpass = bool(v["builds"]) and all(b["result"] == "pass" for b in v["builds"]) and cd["command"] in ok_cmd and all(n in neg_ok for n in v["negatives"])
    rows = board_refs.load_optional(root)
    onboard = lambda r: board_refs.exists(rows, r)
    owned = {r["id"] for r in csv.DictReader(open(os.path.join(root, m["inventory"]), encoding="utf-8")) if COMPANION_OWNER in r["owning_row"]}
    seen = [c["csv_id"] for c in v["capabilities"]]
    errs += [f"companion: inventory row {x} has no capability" for x in sorted(owned - set(seen))] + [f"companion: csv_id {x} is not owned by {COMPANION_OWNER}" for x in sorted(set(seen) - owned)]
    if len(set(seen)) != len(seen):
        errs.append("companion: duplicate csv_id")
    for c in v["capabilities"] + v["features"]:
        try:
            if not _has(rd(os.path.join(v["package"], c["file"])), c["symbol"]):
                errs.append(f"{c['id']}: symbol {c['symbol']} not in {c['file']}")
        except OSError:
            errs.append(f"{c['id']}: file {c['file']} unreadable")
        if (c["status"] == "cross-compiled") != allpass:
            errs.append(f"{c['id']}: status {c['status']} disagrees with the builds (pass={allpass})")
    for g in v["gaps"]:
        for r in g["rows"]:
            if not onboard(r):
                errs.append(f"gap {g['id']}: row {r} is not on the board")
    return errs


IOSEXT_OWNER = "6.INIX-030"


def validate_ios_ext(m, root):
    """6.INIX-030: examples/ios-extensions. Statuses follow the evidence record: packaged needs all three builds assembled, signed ad hoc and asserted; nothing is stronger."""
    errs = []
    v = m.get("ios_extensions")
    if not v:
        return ["ios_extensions block missing"]
    rd = lambda rel: open(os.path.join(root, rel), encoding="utf-8").read()
    ev = json.load(open(os.path.join(root, v["evidence"]), encoding="utf-8"))
    ok_cmd = {c["id"] for c in ev["commands"] if c["exit_code"] == 0}
    neg_ok = {n["id"] for n in ev["negative_tests"] if n["result"] == "pass"}
    builds = {b["id"]: b for b in v["builds"]}
    for b in builds.values():
        if (b["result"] == "pass") != (b["id"] + "-assert" in ok_cmd and b["id"] + "-signed-assert" in ok_cmd):
            errs.append(f"iosext build {b['id']}: result {b['result']} disagrees with the evidence record")
    if "device-gate" not in ok_cmd:
        errs.append("iosext: canary gate command device-gate did not pass in the evidence record")
    for n in ("neg-wrong-point-widget-device", "neg-extension-in-frameworks-device", "neg-bundle-id-prefix-device", "neg-extension-unsafe-api-device", "neg-unavailable-api-device", "neg-group-mismatch-device",
              "neg-signed-group-mismatch-device", "neg-tamper-executable-device"):
        if n not in neg_ok:
            errs.append(f"iosext: negative test {n} did not pass in the evidence record")
    allpass = {"device", "simulator"} <= set(builds) <= {"device", "simulator", "simulator-x86_64"} and all(b["result"] == "pass" for b in builds.values())
    rows = board_refs.load_optional(root)
    onboard = lambda r: board_refs.exists(rows, r)
    owned = {r["id"] for r in csv.DictReader(open(os.path.join(root, m["inventory"]), encoding="utf-8")) if IOSEXT_OWNER in r["owning_row"]}
    seen = [c["csv_id"] for c in v["capabilities"]]
    for x in sorted(owned - set(seen)):
        errs.append(f"iosext: inventory row {x} has no capability")
    for x in sorted(set(seen) - owned):
        errs.append(f"iosext: csv_id {x} is not owned by {IOSEXT_OWNER}")
    if len(set(seen)) != len(seen):
        errs.append("iosext: duplicate csv_id")
    pkg = v["package"]
    info = json.load(open(os.path.join(root, pkg, "config/info.json"), encoding="utf-8"))["extensions"]
    for x in v["capabilities"] + v["extensions"]:
        try:
            if not _has(rd(os.path.join(pkg, x["file"])), x["symbol"]):
                errs.append(f"{x['id']}: symbol {x['symbol']} not in {x['file']}")
        except OSError:
            errs.append(f"{x['id']}: file {x['file']} unreadable")
        if x["status"] != ("packaged" if allpass else "not-run"):
            errs.append(f"{x['id']}: status {x['status']} disagrees with the builds (pass={allpass})")
        if x["status"] == "not-run" and not (x.get("reason") and x.get("row")):
            errs.append(f"{x['id']}: not-run needs a reason and a row")
        if x.get("row") and not onboard(x["row"]):
            errs.append(f"{x['id']}: row {x['row']} is not on the board")
    ids = [x["id"] for x in v["extensions"]]
    if sorted(ids) != sorted(info) or len(set(ids)) != len(ids):
        errs.append(f"iosext: extensions {sorted(ids)} differ from config/info.json {sorted(info)}")
    for x in v["extensions"]:
        if x["id"] in info and info[x["id"]]["NSExtension"]["NSExtensionPointIdentifier"] != x["point"]:
            errs.append(f"{x['id']}: point {x['point']} differs from config/info.json")
    for g in v["gaps"]:
        for r in g["rows"]:
            if not onboard(r):
                errs.append(f"gap {g['id']}: row {r} is not on the board")
    return errs


MACOS_OWNER = "6.INIX-032"


def validate_macos(m, root):
    """6.INIX-032: examples/macos-lab. Statuses follow the evidence record: cross-compiled needs both architecture builds, packaged also the signed bundle; nothing is stronger."""
    errs = []
    v = m.get("macos_lab")
    if not v:
        return ["macos_lab block missing"]
    rd = lambda rel: open(os.path.join(root, rel), encoding="utf-8").read()
    ev = json.load(open(os.path.join(root, v["evidence"]), encoding="utf-8"))
    ok_cmd = {c["id"] for c in ev["commands"] if c["exit_code"] == 0}
    neg_ok = {n["id"] for n in ev["negative_tests"] if n["result"] == "pass"}
    builds = {b["id"]: b for b in v["builds"]}
    proof = {"arm64": "swbuild-sign", "x86_64": "swbuild-sign", "bundle": "assert-signed"}   # x86_64: ledgers from before 10.INIX-939
    for b in builds.values():
        if (b["result"] == "pass") != (proof[b["id"]] in ok_cmd):
            errs.append(f"macos build {b['id']}: result {b['result']} disagrees with the evidence record")
    for g in v["canary_gates"]:
        if g not in ok_cmd:
            errs.append(f"macos: canary gate command {g} did not pass in the evidence record")
    for n in ("neg-ios-only-api", "neg-no-bookmark-entitlement", "neg-xpc-wrong-path", "neg-gate-27-1"):
        if n not in neg_ok:
            errs.append(f"macos: negative test {n} did not pass in the evidence record")
    passed = lambda *ids: all(i in builds and builds[i]["result"] == "pass" for i in ids)
    archs = [i for i in builds if i != "bundle"]   # 10.INIX-939: arm64 only; a ledger from before it also lists x86_64
    allowed = {"cross-compiled": passed("arm64", *archs), "packaged": passed("arm64", *archs, "bundle"), "not-run": True}
    rows = board_refs.load_optional(root)
    owned = {r["id"] for r in csv.DictReader(open(os.path.join(root, m["inventory"]), encoding="utf-8")) if MACOS_OWNER in r["owning_row"]}
    seen = [c["csv_id"] for c in v["capabilities"]]
    for x in sorted(owned - set(seen)):
        errs.append(f"macos: inventory row {x} has no capability")
    for x in sorted(set(seen) - owned):
        errs.append(f"macos: csv_id {x} is not owned by {MACOS_OWNER}")
    if len(set(seen)) != len(seen):
        errs.append("macos: duplicate csv_id")
    pkg = v["package"]
    for kind, items in (("capability", v["capabilities"]), ("feature", v["features"])):
        for c in items:
            try:
                if not _has(rd(os.path.join(pkg, c["file"])), c["symbol"]):
                    errs.append(f"{c['id']}: symbol {c['symbol']} not in {c['file']}")
            except OSError:
                errs.append(f"{c['id']}: file {c['file']} unreadable")
            if not allowed[c["status"]]:
                errs.append(f"{c['id']}: status {c['status']} disagrees with the builds")
            if c["status"] == "not-run" and not (c.get("reason") and c.get("row")):
                errs.append(f"{c['id']}: not-run needs a reason and a row")
            if c.get("row") and not board_refs.exists(rows, c["row"]):
                errs.append(f"{c['id']}: row {c['row']} is not on the board")
    for g in v["gaps"]:
        for r in g["rows"]:
            if not board_refs.exists(rows, r):
                errs.append(f"gap {g['id']}: row {r} is not on the board")
    return errs


def _has(text, symbol):
    return re.search(r"(?<![A-Za-z0-9_])" + re.escape(symbol) + r"(?![A-Za-z0-9_])", text) is not None


MEDIA_OWNER = "5.INIX-026"


def validate_media(m, root):
    """5.INIX-026: media, graphics and hardware probes. Compile/link/package cells follow the evidence record; hardware and GPU runtime is always needs-apple."""
    errs = []
    mh = m.get("media_hw_probes")
    if not mh:
        return ["media_hw_probes block missing"]
    ev = json.load(open(os.path.join(root, mh["evidence"]), encoding="utf-8"))
    ok_cmd = {c["id"] for c in ev["commands"] if c["exit_code"] == 0}
    neg_ok = {n["id"] for n in ev["negative_tests"] if n["result"] == "pass"}
    pj = json.load(open(os.path.join(root, mh["package"], "probes.json"), encoding="utf-8"))
    apis = {a["id"]: a for a in pj["apis"]}
    builds = {b["id"]: b for b in mh["builds"]}
    if len(builds) != len(mh["builds"]):
        errs.append("media: duplicate build id")
    for b in builds.values():
        if b["id"] != f"{b['api']}-{UI_TID[b['platform']]}":
            errs.append(f"media build {b['id']}: id does not match api and platform")
        if (b["result"] == "pass") != (b["id"] + "-assert" in ok_cmd):
            errs.append(f"media build {b['id']}: result {b['result']} disagrees with the evidence record")
    owned = {r["id"] for r in csv.DictReader(open(os.path.join(root, m["inventory"]), encoding="utf-8")) if MEDIA_OWNER in r["owning_row"]}
    covered = {p["csv_id"] for p in mh["probes"]}
    for x in sorted(owned - covered):
        errs.append(f"media: inventory row {x} has no probe")
    for x in sorted(covered - owned):
        errs.append(f"media: csv_id {x} is not owned by {MEDIA_OWNER}")
    for p in mh["probes"]:
        pid = p["id"]
        a = apis.get(pid)
        if a is None:
            errs.append(f"{pid}: not in probes.json"); continue
        try:
            src = open(os.path.join(root, mh["package"], "probes", pid, "main.swift"), encoding="utf-8").read()
            if not re.search(r"\b" + re.escape(a["symbol"]) + r"\b", src):
                errs.append(f"{pid}: symbol {a['symbol']} not in its source")
        except OSError:
            errs.append(f"{pid}: source unreadable")
        if p.get("hardware_runtime") != "needs-apple":
            errs.append(f"{pid}: hardware_runtime must be needs-apple (nothing was run)")
        pl = p["platforms"]
        for plat, tid in UI_TID.items():
            passed = f"{pid}-{tid}" in builds and builds[f"{pid}-{tid}"]["result"] == "pass"
            if (pl[plat] == "cross-compiled") != passed:
                errs.append(f"{pid}: {plat} is {pl[plat]} but its build says pass={passed}")
            if (tid in a["platforms"]) != (pl[plat] == "cross-compiled"):
                errs.append(f"{pid}: {plat} is {pl[plat]} but probes.json platforms say {a['platforms']}")
            if pl[plat] == "unavailable" and not any(n in neg_ok for n in p.get("unavailable_by", {}).get(plat, [])):
                errs.append(f"{pid}: {plat} unavailable without a passing negative compile test")
            if pl[plat] not in ("cross-compiled", "unavailable"):
                errs.append(f"{pid}: {plat} is {pl[plat]}")
        for plat in ("watchOS", "visionOS"):
            if pl[plat] != "not-run":
                errs.append(f"{pid}: {plat} is {pl[plat]} but no {plat} build exists in this row")
        for k in a["usage"]:
            if f"neg-missing-usage-{pid}-{k}" not in neg_ok:
                errs.append(f"{pid}: no passing negative test for missing {k}")
    for n in pj["negatives"]:
        if n["id"] not in neg_ok:
            errs.append(f"media: negative {n['id']} is not a pass in the evidence record")
    return errs


def self_test(m, root):
    assert validate(m, root) == [], validate(m, root)
    def mut(label, fn, want):
        x = copy.deepcopy(m); fn(x)
        errs = validate(x, root)
        if not any(want in e for e in errs):
            sys.exit(f"self-test FAIL: {label}: wanted '{want}' in {errs}")
        print(f"self-test ok: {label}")
    mut("no assertion", lambda x: x["capabilities"][0].update(assertions=[]), "no assertion")
    mut("missing test", lambda x: x["capabilities"][0].update(assertions=[{"kind": "test", "id": "NoSuch.testNothing"}]), "not found")
    mut("unknown build", lambda x: x["capabilities"][0].update(assertions=[{"kind": "build", "id": "nope"}]), "unknown build")
    mut("missing symbol", lambda x: x["capabilities"][0]["symbols"].append({"name": "NoSuchSymbol", "file": x["capabilities"][0]["symbols"][0]["file"]}), "NoSuchSymbol")
    mut("uncovered inventory row", lambda x: x["capabilities"].__delitem__(slice(0, len(x["capabilities"]))), "has no capability")
    mut("false cross claim", lambda x: x["builds"][0].update(result="fail"), "builds say pass=False")
    mut("host-tested on cross platform", lambda x: x["capabilities"][0]["platforms"].update(iOS="host-tested"), "not possible")
    mut("unmapped canary", lambda x: x["canaries"].pop(), "is not mapped")
    mut("canary symbol missing", lambda x: x["canaries"][0].update(symbol="no_such_canary"), "differs")
    mut("canary csv row not owned", lambda x: x["canaries"][0].update(csv_id="foundation"), "csv_id must be")
    uip = lambda x, i=0: x["ui_probes"]["probes"][i]
    mut("ui: missing symbol", lambda x: uip(x).update(symbol="NoSuchUiSymbol"), "NoSuchUiSymbol")
    mut("ui: build failed but cell claims cross-compiled", lambda x: x["ui_probes"]["builds"][0].update(result="fail"), "disagrees with the evidence")
    mut("ui: cross-compiled without a build", lambda x: uip(x).update(builds=["swiftui-prog-ios"]), "builds say pass=False")
    mut("ui: watchOS claimed", lambda x: uip(x)["platforms"].update(watchOS="cross-compiled"), "no watchOS build exists")
    mut("ui: unavailable without a negative test", lambda x: x["ui_probes"].update(evidence="docs/research/evidence/inix-028-evidence.json"), "without a passing negative")
    mut("ui: uncovered inventory row", lambda x: x["ui_probes"]["gaps"].pop(), "has neither a probe nor a recorded gap")
    mut("ui: missing host test", lambda x: next(p for p in x["ui_probes"]["probes"] if p.get("tests")).update(tests=["PluralTests.testNothing"]), "not found")
    mut("ui: probe with no assertion", lambda x: uip(x).update(builds=[]), "no build and no test")
    vp = lambda x: x["visionos_lab"]
    mut("vision: build failed but cells claim cross-compiled", lambda x: vp(x)["builds"][0].update(result="fail"), "disagrees with the evidence")
    mut("vision: reality assets claim a build", lambda x: next(c for c in vp(x)["capabilities"] if c["csv_id"] == "reality-assets").update(status="cross-compiled"), "cannot claim")
    mut("vision: uncovered inventory row", lambda x: vp(x)["capabilities"].pop(), "has no capability")
    mut("vision: missing symbol", lambda x: vp(x)["capabilities"][0].update(symbol="NoSuchVisionSymbol"), "NoSuchVisionSymbol")
    mut("vision: gate command not in evidence", lambda x: vp(x).update(canary_gate="no-such-gate"), "did not pass")
    mut("vision: gap row invalid", lambda x: vp(x)["gaps"][0].update(rows=["not-a-row"]), "is not on the board")
    mut("vision: feature not cross-compiled", lambda x: vp(x)["features"][0].update(status="not-run"), "disagrees with the builds")
    tp = lambda x: x["tvos_lab"]
    mut("tv: build failed but cells claim cross-compiled", lambda x: tp(x)["builds"][0].update(result="fail"), "disagrees with the evidence")
    mut("tv: brand assets claim a build", lambda x: next(c for c in tp(x)["capabilities"] if c["csv_id"] == "tv-brand-assets").update(status="cross-compiled"), "cannot claim")
    mut("tv: uncovered inventory row", lambda x: tp(x)["capabilities"].pop(), "has no capability")
    mut("tv: missing symbol", lambda x: tp(x)["capabilities"][0].update(symbol="NoSuchTvSymbol"), "NoSuchTvSymbol")
    mut("tv: gate command not in evidence", lambda x: tp(x).update(canary_gate="no-such-gate"), "did not pass")
    mut("tv: gap row invalid", lambda x: tp(x)["gaps"][0].update(rows=["not-a-row"]), "is not on the board")
    mut("tv: feature not cross-compiled", lambda x: tp(x)["features"][0].update(status="not-run"), "disagrees with the builds")
    ip = lambda x: x["ios_lab"]
    mut("ios: build failed but cells claim cross-compiled", lambda x: ip(x)["builds"][0].update(result="fail"), "disagrees with the evidence")
    mut("ios: arm64e.x1 claims a build that is not listed", lambda x: ip(x).update(builds=[b for b in ip(x)["builds"] if b["id"] != "device-arm64e-x1"]), "cannot claim")
    mut("ios: arm64e.x1 build failed but the cell claims a build", lambda x: next(b for b in ip(x)["builds"] if b["id"] == "device-arm64e-x1").update(result="fail"), "disagrees with the evidence")
    mut("ios: uncovered inventory row", lambda x: ip(x)["capabilities"].pop(), "has no capability")
    mut("ios: missing symbol", lambda x: ip(x)["capabilities"][0].update(symbol="NoSuchIosSymbol"), "NoSuchIosSymbol")
    mut("ios: gate command not in evidence", lambda x: ip(x).update(canary_gate="no-such-gate"), "did not pass")
    mut("ios: gap row invalid", lambda x: ip(x)["gaps"][0].update(rows=["not-a-row"]), "is not on the board")
    mut("ios: feature not cross-compiled", lambda x: ip(x)["features"][0].update(status="not-run"), "disagrees with the builds")
    cp = lambda x: x["watch_companion"]
    mut("companion: build failed but cells claim cross-compiled", lambda x: cp(x)["builds"][0].update(result="fail"), "disagrees with the evidence")
    mut("companion: build command not in evidence", lambda x: cp(x)["builds"][0].update(command="no-such-link"), "disagrees with the evidence")
    mut("companion: uncovered inventory row", lambda x: cp(x)["capabilities"].pop(), "has no capability")
    mut("companion: missing symbol", lambda x: cp(x)["capabilities"][0].update(symbol="NoSuchCompanionSymbol"), "NoSuchCompanionSymbol")
    mut("companion: codec command not in evidence", lambda x: cp(x)["codec"].update(command="no-such-test"), "did not pass")
    mut("companion: codec case not in the test file", lambda x: cp(x)["codec"]["cases"].append("testNothing"), "not in")
    mut("companion: negative not reproduced", lambda x: cp(x)["negatives"].append("neg-nothing"), "did not pass")
    mut("companion: gap row invalid", lambda x: cp(x)["gaps"][0].update(rows=["not-a-row"]), "is not on the board")
    mut("companion: feature not cross-compiled", lambda x: cp(x)["features"][0].update(status="not-run"), "disagrees with the builds")
    ie = lambda x: x["ios_extensions"]
    mut("iosext: build failed but cells claim packaged", lambda x: ie(x)["builds"][0].update(result="fail"), "disagrees with the evidence")
    mut("iosext: uncovered inventory row", lambda x: ie(x)["capabilities"].pop(), "has no capability")
    mut("iosext: missing symbol", lambda x: ie(x)["capabilities"][0].update(symbol="NoSuchExtSymbol"), "NoSuchExtSymbol")
    mut("iosext: extension point differs from the plist", lambda x: ie(x)["extensions"][0].update(point="com.apple.wrong"), "differs from config/info.json")
    mut("iosext: extension dropped", lambda x: ie(x)["extensions"].pop(), "differ from config/info.json")
    mut("iosext: gap row invalid", lambda x: ie(x)["gaps"][0].update(rows=["not-a-row"]), "is not on the board")
    mut("iosext: status against the builds", lambda x: ie(x)["extensions"][0].update(status="not-run"), "disagrees with the builds")
    mut("iosext: evidence without the negative", lambda x: ie(x).update(evidence="docs/research/evidence/inix-029-evidence.json"), "did not pass")
    mp_ = lambda x: x["macos_lab"]
    mut("macos: build failed but cells claim cross-compiled", lambda x: mp_(x)["builds"][0].update(result="fail"), "disagrees with the evidence")
    mut("macos: packaged without the bundle build", lambda x: next(b for b in mp_(x)["builds"] if b["id"] == "bundle").update(result="not_run"), "disagrees with the evidence")
    mut("macos: uncovered inventory row", lambda x: mp_(x)["capabilities"].pop(), "has no capability")
    mut("macos: missing symbol", lambda x: mp_(x)["capabilities"][0].update(symbol="NoSuchMacSymbol"), "NoSuchMacSymbol")
    mut("macos: gate command not in evidence", lambda x: mp_(x).update(canary_gates=["no-such-gate"]), "did not pass")
    mut("macos: gap row invalid", lambda x: mp_(x)["gaps"][0].update(rows=["not-a-row"]), "is not on the board")
    mut("macos: feature status against the builds", lambda x: (mp_(x)["builds"][1].update(result="fail"), mp_(x)["features"][0].update(status="cross-compiled")), "disagrees with the builds")
    mut("macos: not-run without a reason", lambda x: mp_(x)["features"][0].update(status="not-run"), "needs a reason and a row")
    pn = lambda x, i=0: x["persist_net"]["probes"][i]
    mut("persist: missing symbol", lambda x: pn(x).update(symbol="NoSuchPersistSymbol"), "NoSuchPersistSymbol")
    mut("persist: build result disagrees with the evidence", lambda x: x["persist_net"]["builds"][0].update(result="fail"), "disagrees with the evidence")
    mut("persist: cross-compiled without a build", lambda x: pn(x).update(builds=[]), "builds say pass=False")
    mut("persist: visionOS claimed", lambda x: pn(x)["platforms"].update(visionOS="cross-compiled"), "no visionOS build exists")
    mut("persist: unavailable without a negative test", lambda x: (pn(x)["platforms"].update(tvOS="unavailable"), x["persist_net"].update(evidence="docs/research/evidence/inix-028-evidence.json")), "without a passing negative")
    mut("persist: uncovered inventory row", lambda x: x["persist_net"]["probes"].pop(), "has neither a probe nor a recorded gap")
    mut("persist: missing host test", lambda x: pn(x).update(tests=["FailureTests.testNothing"]), "not found")
    mut("persist: probe with no assertion", lambda x: pn(x).update(builds=[], tests=[], platforms={k: v for k, v in pn(x)["platforms"].items() if k != "linux"}), "no build and no test")
    mp = lambda x, i=0: x["media_hw_probes"]["probes"][i]
    mut("media: unknown probe id", lambda x: mp(x).update(id="nosuch"), "not in probes.json")
    mut("media: build failed but cell claims cross-compiled", lambda x: x["media_hw_probes"]["builds"][0].update(result="fail"), "disagrees with the evidence")
    mut("media: cross-compiled cell without a build", lambda x: x["media_hw_probes"]["builds"].pop(0), "build says pass=False")
    mut("media: runtime claimed", lambda x: mp(x).update(hardware_runtime="host-tested"), "must be needs-apple")
    mut("media: watchOS claimed", lambda x: mp(x)["platforms"].update(watchOS="cross-compiled"), "no watchOS build exists")
    mut("media: unavailable without a negative test", lambda x: next(p for p in x["media_hw_probes"]["probes"] if p["id"] == "coremotion")["unavailable_by"].update(tvOS=["neg-nothing"]), "without a passing negative")
    mut("media: uncovered inventory row", lambda x: x["media_hw_probes"]["probes"].pop(), "has no probe")
    print("self-test passed")


def main():
    ap = argparse.ArgumentParser()
    here = os.path.dirname(os.path.abspath(__file__))
    ap.add_argument("--root", default=os.path.dirname(os.path.dirname(here)))
    ap.add_argument("--manifest")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    m = json.load(open(a.manifest or os.path.join(a.root, "examples/shared-core/coverage.json")))
    if a.self_test:
        return self_test(m, a.root)
    errs = validate(m, a.root)
    for e in errs:
        print("FAIL:", e)
    if errs:
        sys.exit(1)
    print(f"ok: {len(m['capabilities'])} capabilities, all with assertions")


main()
