#!/usr/bin/env python3
"""3.INIX-639: the fixture App (examples/xcodeproj-fixtures, GENERATE_INFOPLIST_FILE = YES) against Xcode 26 and Xcode 27: its build settings as
ingest resolves them, and the Info.plist that `inix build` (build_project.py, unsigned) generates, per SDK (iphonesimulator, iphoneos) and
configuration (Debug, Release). 3.INIX-656: the same for Core.framework, the App's embedded framework (GENERATE_INFOPLIST_FILE = YES), when the
oracle log and the evidence have it (key `core` of a cell; settings cells `Core:SDK-CONFIG`), and the Linux build has no
SKIP_EMBEDDED_FRAMEWORKS_VALIDATION. Evidence: docs/research/evidence/inix-639 (App only) and docs/research/evidence/inix-656 (App and Core).

  plist639.py record --oracle-log LOG --run ID --out ORACLE.json
      ORACLE.json (plist639-oracle-v1) from the job log of an xcodebuild-oracle run, suite plist639 (oracle639.sh): per cell the build's exit
      status, diagnostics, bundle paths, Info.plist and the Info.plist settings of -showBuildSettings (PLIST_SETTINGS).
  plist639.py linux --dir DIR --out LINUX.json
      LINUX.json (plist639-linux-v1) from build_project.py results DIR/SDK-CONFIG.json: status, Xcode lane, bundle paths, Info.plist; with
      the build's DIR/SDK-CONFIG/dd also Core.framework's paths and Info.plist, and the Info.plist of the copy embedded in App.app.
  plist639.py settings --oracle-log LOG --plan PLAN.json [--json OUT]
      every setting of each cell's -showBuildSettings (the log has them whole) against PLAN.json (ingest.py --builtins App, with the SDK and
      platform data of that Xcode): the settings the project names (compared when ingest resolves them without a reference) and, through
      builtins_compare.classify, every other one (match, host, differs, missing, refused with a reason). The same for Core when the log has it.
  plist639.py check [--evidence DIR]
      offline (CI): ingest's resolved Info.plist settings and LINUX's Info.plist and bundle paths against ORACLE, for both Xcodes, from the
      committed evidence (each of EVIDENCE, or DIR), and the recorded `settings` results (settings-xcodeN.json: nothing differs or
      is missing; refusals carry their reason). Exit 1 on any difference that has no stated reason.
  plist639.py --self-test
      check on the committed evidence, plus mutants that must be rejected.
Stdlib only.
"""
import argparse, copy, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ingest  # noqa: E402
from bundle_compare import compare as bundle_compare, oracle_block  # noqa: E402
from build_project import bundle_paths, info_plist, jsonable  # noqa: E402

REPO = os.path.normpath(os.path.join(HERE, "..", ".."))
PROJECT = os.path.join(REPO, "examples", "xcodeproj-fixtures", "App.xcodeproj")
EVIDENCES = [os.path.join(REPO, "docs", "research", "evidence", d) for d in ("inix-639", "inix-656")]
EVIDENCE = EVIDENCES[-1]
CELLS = [(sdk, cfg) for sdk in ("iphonesimulator", "iphoneos") for cfg in ("Debug", "Release")]
# the settings Swift Build's Info.plist generation reads for this target (ProcessInfoPlistFile and the generated keys)
PLIST_SETTINGS = re.compile(r"(\w*INFOPLIST\w*|\w*PLIST\w*|PRODUCT_BUNDLE_IDENTIFIER|PRODUCT_BUNDLE_PACKAGE_TYPE|MARKETING_VERSION|CURRENT_PROJECT_VERSION|"
                            r"EXECUTABLE_NAME|PRODUCT_NAME|PRODUCT_MODULE_NAME|DEVELOPMENT_LANGUAGE|TARGETED_DEVICE_FAMILY|IPHONEOS_DEPLOYMENT_TARGET|"
                            r"SUPPORTED_PLATFORMS|SDK_NAME|PLATFORM_NAME)")
norm = lambda v: " ".join(str(v).split())


def oracle_cells(log):
    """Per SDK-CONFIG: rc, diagnostics, files, Info.plist and the App's -showBuildSettings, from an oracle639.sh job log."""
    ver = (oracle_block(log, "xcodebuild-version.txt") or "").strip().splitlines()
    out = {"xcodebuild": ver[0].strip() if ver else None, "build": re.sub(r"^Build version ", "", ver[1].strip()) if len(ver) > 1 else None, "cells": {}}
    for sdk, cfg in CELLS:
        n = f"{sdk}-{cfg}"
        b = lambda f: oracle_block(log, f"{n}-{f}")
        st = b("settings.json")
        bs = next((e["buildSettings"] for e in json.loads(st) if e.get("target") == "App"), None) if st and st.strip() else None
        info = b("Info.json")
        out["cells"][n] = {"rc": (b("rc.txt") or "").strip(), "diagnostics": [l for l in (b("diagnostics.txt") or "").splitlines() if l.strip()],
                           "files": [l for l in (b("files.txt") or "").splitlines() if l.strip()],
                           "info_plist": json.loads(info) if info and info.strip() else None, "build_settings": bs}
        cst = b("Core-settings.json")
        if cst is not None:  # 3.INIX-656 captures
            j = lambda t: json.loads(t) if t and t.strip() else None
            out["cells"][n]["core"] = {"files": [l for l in (b("Core-files.txt") or "").splitlines() if l.strip()], "info_plist": j(b("Core-Info.json")),
                                       "embedded_info_plist": j(b("CoreEmbedded-Info.json")),
                                       "build_settings": next((e["buildSettings"] for e in json.loads(cst) if e.get("target") == "Core"), None) if cst.strip() else None}
    dest = {sdk: {"rc": (oracle_block(log, f"dest-{sdk}-rc.txt") or "").strip(),
                  "diagnostics": [l for l in (oracle_block(log, f"dest-{sdk}-diagnostics.txt") or "").splitlines() if l.strip()]}
            for sdk in ("iphonesimulator", "iphoneos") if oracle_block(log, f"dest-{sdk}-rc.txt") is not None}
    if dest: out["destination"] = dest
    return out


def plist_settings(bs):
    root = bs.get("SRCROOT", "\0")
    return {k: norm(v.replace(root, ".")) for k, v in sorted(bs.items()) if PLIST_SETTINGS.fullmatch(k)}


def record(log, run):
    o = oracle_cells(log)
    cells = {}
    for n, c in o["cells"].items():
        c["settings"] = plist_settings(c.pop("build_settings") or {})
        if "core" in c: c["core"]["settings"] = plist_settings(c["core"].pop("build_settings") or {})
        c["diagnostics"] = [re.sub(r"/\S*/(App\.xcodeproj|App\.app|Scripts)", r"\1", l) for l in c["diagnostics"]]
        cells[n] = c
    res = {"schema": "plist639-oracle-v1", "xcodebuild": o["xcodebuild"], "build": o["build"], "run": run, "cells": cells}
    if "destination" in o:
        res["destination"] = {k: dict(v, diagnostics=[re.sub(r"/\S*/(App\.xcodeproj|App\.app|Core\.framework|Scripts)", r"\1", l) for l in v["diagnostics"]])
                              for k, v in o["destination"].items()}
    return res


def linux(d):
    cells = {}
    for sdk, cfg in CELLS:
        r = json.load(open(os.path.join(d, f"{sdk}-{cfg}.json")))
        cells[f"{sdk}-{cfg}"] = c = {"status": r["status"], "stage": r.get("stage"), "reason": (r.get("reason") or "")[:200], "xcode": r.get("xcode"), "paths": r.get("paths"), "info_plist": r.get("info_plist")}
        prod = os.path.join(d, f"{sdk}-{cfg}", "dd", "Products", f"{cfg}-{sdk}")
        fw, emb = os.path.join(prod, "Core.framework"), os.path.join(prod, "App.app", "Frameworks", "Core.framework")
        if os.path.isdir(fw):  # 3.INIX-656
            c["core"] = {"paths": bundle_paths(fw), "info_plist": jsonable(info_plist(fw)), "embedded_info_plist": jsonable(info_plist(emb)) if os.path.isdir(emb) else None}
    return {"schema": "plist639-linux-v1", "cells": cells}


def ingest_cells(target="App"):
    """SDK-CONFIG -> the TARGET's settings that ingest resolves without a reference (no SDK data needed)."""
    t = next(t for t in ingest.ingest(PROJECT)["projects"][0]["targets"] if t["name"] == target)
    return {f"{sdk}-{cfg}": {k: norm(v) for k, v in t["resolved"][cfg][sdk]["settings"].items() if not re.search(r"\$[({]", v)} for sdk, cfg in CELLS}


def compare_settings(n, named, settings, row, bad):
    for k, v in named.items():
        if not PLIST_SETTINGS.fullmatch(k): continue
        o = settings.get(k)
        # offline ingest has no SDK version (the settings evidence, made with --sdk-version, has the whole value); as compare_xcodebuild.norm
        if k == "SDK_NAME" and o: o = re.sub(r"[0-9.]+$", "", o)
        row["settings"][k] = "match" if o == v else {"ingest": v, "xcodebuild": o}
        if o != v: bad.append(f"{n}: setting {k}: ingest {v!r}, xcodebuild {o!r}")


def compare_plist(n, lc, oc, files, major, row, bad):
    """LC (Linux: xcode, paths, info_plist) against OC (oracle: rc, FILES key, info_plist)."""
    if oc["info_plist"] is None: bad.append(f"{n}: Xcode wrote no Info.plist (rc {oc.get('rc')})")
    elif not lc or lc.get("info_plist") is None: bad.append(f"{n}: the Linux build wrote no Info.plist ({(lc or {}).get('status')})")
    elif (lc.get("xcode") or {}).get("major") != major: bad.append(f"{n}: Linux lane {(lc.get('xcode') or {}).get('major')} is not Xcode {major}")
    else:
        c = bundle_compare(lc["paths"], lc["info_plist"], oc[files], oc["info_plist"], False)
        row["plist"] = {k: c[k] for k in ("equal", "paths_equal", "only_linux", "only_reference", "info_plist_equal", "unexpected_differences", "allowed")}
        row["plist"]["keys"] = len(oc["info_plist"])
        if not c["equal"]:
            bad.append(f"{n}: Info.plist or paths differ: " + json.dumps({k: c[k] for k in ("only_linux", "only_reference")} | {"keys": {k: c["info_plist_differences"][k] for k in c["unexpected_differences"]}}))


def check_one(oracle, lin, named, core_named=None):
    """Differences of one Xcode: settings (ingest's resolved value of an Info.plist setting the project names, against the oracle's) and the
    Linux Info.plist and bundle paths against the oracle's. A Linux build whose Xcode lane is not the oracle's Xcode is refused. 3.INIX-656: the
    same for Core.framework when the oracle cell has it (and the embedded copy's Info.plist equals the built framework's, on both sides); a
    Linux build that passed SKIP_EMBEDDED_FRAMEWORKS_VALIDATION is refused then."""
    major = int(re.search(r"\d+", oracle["xcodebuild"] or "0")[0])
    rows, bad = {}, []
    for n, oc in oracle["cells"].items():
        row = {"oracle_rc": oc["rc"], "settings": {}, "plist": None}
        compare_settings(n, named[n], oc["settings"], row, bad)
        lc = lin["cells"].get(n)
        compare_plist(n, lc, oc, "files", major, row, bad)
        if "core" in oc:
            occ, lcc = oc["core"], dict((lc or {}).get("core") or {}, xcode=(lc or {}).get("xcode"), status=(lc or {}).get("status"))
            crow = row["core"] = {"settings": {}, "plist": None}
            compare_settings(f"{n} Core", (core_named or ingest_cells("Core"))[n], occ["settings"], crow, bad)
            compare_plist(f"{n} Core", lcc if "info_plist" in lcc else None, dict(occ, rc=oc["rc"]), "files", major, crow, bad)
            for side, c in (("Xcode", occ), ("Linux", lcc)):
                if c.get("info_plist") is not None and c.get("embedded_info_plist") != c.get("info_plist"):
                    bad.append(f"{n} Core: the {side} embedded copy's Info.plist is not the framework's")
            if any("SKIP_EMBEDDED_FRAMEWORKS_VALIDATION" in s for s in (lin.get("settings") or [])):
                bad.append(f"{n}: the Linux build passed SKIP_EMBEDDED_FRAMEWORKS_VALIDATION")
        rows[n] = row
    return {"xcode": oracle["xcodebuild"], "build": oracle["build"], "run": oracle.get("run"), "cells": rows, "differences": bad}


def check(evidence):
    named, core_named = ingest_cells(), ingest_cells("Core")
    res = {}
    for x in (26, 27):
        o = json.load(open(os.path.join(evidence, f"oracle-xcode{x}.json")))
        l = json.load(open(os.path.join(evidence, f"linux-xcode{x}.json")))
        res[x] = check_one(o, l, named, core_named)
        # the recorded `settings` result (whole -showBuildSettings against ingest --builtins): nothing may differ or be missing
        st = json.load(open(os.path.join(evidence, f"settings-xcode{x}.json")))
        for n, c in sorted(st["cells"].items()):
            for k, v in sorted(c["named"]["differs"].items()) + sorted(c["builtins"]["differs"].items()): res[x]["differences"].append(f"{n}: setting {k} differs: {v}")
            for k in c["builtins"]["missing"]: res[x]["differences"].append(f"{n}: setting {k} missing from ingest")
    return res


def settings(log, plan):
    import builtins_compare
    o = oracle_cells(log)
    targets = {t["name"]: t for t in json.load(open(plan))["projects"][0]["targets"]}
    out = {"xcodebuild": o["xcodebuild"], "build": o["build"], "cells": {}}
    work = [(f"{sdk}-{cfg}", "App", sdk, cfg, o["cells"][f"{sdk}-{cfg}"]["build_settings"]) for sdk, cfg in CELLS]
    work += [(f"Core:{sdk}-{cfg}", "Core", sdk, cfg, o["cells"][f"{sdk}-{cfg}"]["core"]["build_settings"]) for sdk, cfg in CELLS if "core" in o["cells"][f"{sdk}-{cfg}"]]
    for n, tname, sdk, cfg, bs in work:
        cell = targets[tname]["resolved"][cfg][sdk]
        root = bs.get("SRCROOT", "\0")
        # unresolved: a $ reference ingest leaves for swift-build; machine: SDKROOT, which -sdk turns into the absolute SDK path
        named = {"match": [], "differs": {}, "unresolved": [], "machine": []}
        for k, v in sorted(cell["settings"].items()):
            if re.search(r"\$[({]", v): named["unresolved"].append(k); continue
            if k == "SDKROOT": named["machine"].append(k); continue
            ov = norm(bs[k].replace(root, ".")) if k in bs else None
            (named["match"].append(k) if ov == norm(v) else named["differs"].__setitem__(k, {"ingest": norm(v), "xcodebuild": ov}))
        b = builtins_compare.classify(set(cell["settings"]), dict(cell.get("builtins", {})), bs)
        b.pop("xcode")
        plist = {k: ("match" if k in b["match"] or k in named["match"] else "host" if k in b["host"] else b["refused"].get(k) or (b["differs"].get(k) or named["differs"].get(k)) or
                     ("missing" if k in b["missing"] else "unresolved" if k in named["unresolved"] else "?")) for k in sorted(bs) if PLIST_SETTINGS.fullmatch(k)}
        out["cells"][n] = {"named": named, "builtins": b, "plist_settings": plist}
    return out


def self_test():
    for ev in EVIDENCES:
        for x, r in check(ev).items():
            assert not r["differences"], (ev, x, r["differences"][:5])
            assert all(c["plist"] and c["plist"]["equal"] and c["settings"].get("GENERATE_INFOPLIST_FILE") == "match" for c in r["cells"].values()), (ev, x)
            if ev == EVIDENCE:  # 3.INIX-656: Core too
                assert all(c["core"]["plist"] and c["core"]["plist"]["equal"] and c["core"]["settings"].get("GENERATE_INFOPLIST_FILE") == "match"
                           for c in r["cells"].values()), (ev, x)
    named = ingest_cells()
    o = json.load(open(os.path.join(EVIDENCE, "oracle-xcode27.json")))
    l = json.load(open(os.path.join(EVIDENCE, "linux-xcode27.json")))
    # teeth: a changed Info.plist key, a missing bundle path, a wrong lane and a changed setting must each be reported
    for mutate, want in ((lambda o, l: l["cells"]["iphoneos-Release"]["info_plist"].__setitem__("CFBundleShortVersionString", "9.9"), "Info.plist or paths differ"),
                         (lambda o, l: o["cells"]["iphonesimulator-Debug"]["files"].append("./Extra"), "Info.plist or paths differ"),
                         (lambda o, l: l["cells"]["iphoneos-Debug"]["xcode"].__setitem__("major", 26), "Linux lane 26"),
                         (lambda o, l: o["cells"]["iphonesimulator-Release"]["settings"].__setitem__("GENERATE_INFOPLIST_FILE", "NO"), "setting GENERATE_INFOPLIST_FILE"),
                         # 3.INIX-656: Core's Info.plist key, Core's setting, a Linux embedded copy that differs, and the validation skip
                         (lambda o, l: l["cells"]["iphoneos-Debug"]["core"]["info_plist"].__setitem__("CFBundleIdentifier", "x"), "Core: Info.plist or paths differ"),
                         (lambda o, l: o["cells"]["iphoneos-Release"]["core"]["settings"].__setitem__("GENERATE_INFOPLIST_FILE", "NO"), "Core: setting GENERATE_INFOPLIST_FILE"),
                         (lambda o, l: l["cells"]["iphonesimulator-Debug"]["core"].__setitem__("embedded_info_plist", None), "Linux embedded copy"),
                         (lambda o, l: l["settings"].append("SKIP_EMBEDDED_FRAMEWORKS_VALIDATION=YES"), "passed SKIP_EMBEDDED_FRAMEWORKS_VALIDATION")):
        mo, ml = copy.deepcopy(o), copy.deepcopy(l)
        mutate(mo, ml)
        assert any(want in d for d in check_one(mo, ml, named)["differences"]), want
    print("plist639 self-test: inix-639 (App) and inix-656 (App and Core), Xcode 26 and 27, %d cells each, settings and Info.plist equal; 8 mutants rejected" % len(CELLS))


def main():
    if sys.argv[1:] == ["--self-test"]: self_test(); return 0
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=("record", "linux", "settings", "check"))
    ap.add_argument("--setting", action="append", default=[], help="linux: a --setting the builds passed to build_project.py (recorded)")
    for n in ("oracle-log", "run", "out", "dir", "plan", "json", "evidence"): ap.add_argument("--" + n)
    a = ap.parse_args()
    if a.cmd == "record": res = record(a.oracle_log, a.run)
    elif a.cmd == "linux": res = dict(linux(a.dir), settings=a.setting)
    elif a.cmd == "settings": res = settings(a.oracle_log, a.plan)
    else:
        bad = False
        for ev in ([a.evidence] if a.evidence else EVIDENCES):
            res = check(ev)
            for x, r in res.items():
                for d in r["differences"]: print(f"{os.path.basename(ev)} Xcode {x}: {d}")
                print("plist639 check %s (%s %s): %d cells, %d differences" % (os.path.basename(ev), r["xcode"], r["build"], len(r["cells"]), len(r["differences"])))
            bad = bad or any(r["differences"] for r in res.values())
        return 1 if bad else 0
    text = json.dumps(res, indent=1, sort_keys=True) + "\n"
    dst = a.out or a.json
    open(dst, "w").write(text) if dst else sys.stdout.write(text)
    if a.cmd == "settings":
        for n, c in res["cells"].items():
            b = c["builtins"]
            print(n, "named:", len(c["named"]["match"]), "match", len(c["named"]["differs"]), "differ;", "builtins:", len(b["match"]), "match",
                  len(b["differs"]), "differ", len(b["missing"]), "missing", len(b["refused"]), "refused", len(b["host"]), "host;",
                  "Info.plist settings not matching:", {k: v for k, v in c["plist_settings"].items() if v not in ("match", "host")})
    return 0


if __name__ == "__main__":
    sys.exit(main())
