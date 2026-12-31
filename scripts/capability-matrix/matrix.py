#!/usr/bin/env python3
"""INIX-038/511: capability matrix for iOS, iPadOS, tvOS, macOS, watchOS and visionOS, generated from evidence.

  matrix.py generate   rewrite docs/research/inix-038-capability-matrix.{json,md}
  matrix.py check      fail when the committed matrix differs from what the evidence yields
  matrix.py --self-test

Offline, stdlib only. The nine stages per platform (and app extensions) live in stages.json beside this file; every cell cites a run id
("run:N", must appear in a committed doc), a PR ("pr:N", must appear in TASKS.md or a doc) or an evidence path ("path#stages.X" is also checked
against that file's stage status). States: demonstrated, partial, unverified; negative results sit in their own list, never as support.
API rows (watchOS, visionOS) still derive from evidence JSON; stages.json "api_overrides" may replace a non-pass cell once a later row closed it. Inputs: the 5.INIX-024..027 and 7.INIX-035..037 evidence files, the INIX-003 inventory CSV,
the INIX-146 SDK availability JSON and TASKS.md (owner rows must exist). No cell is ever defaulted to pass.
"""
import csv, hashlib, json, os, re, shutil, sys, tempfile

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.append(os.path.join(REPO, "scripts/lib"))
import board_refs  # rows of TASKS.md by old or new id (scripts/lib/board_refs.py)
EV = "docs/research/evidence/inix-%s-evidence.json"
EVIDENCE = {n: EV % n for n in ("024", "025", "026", "027", "035", "036", "037", "215", "216", "259", "396", "258")}
INVENTORY = "docs/research/inix-003-api-inventory.csv"
SDK146 = "docs/research/inix-201-sdk-availability.json"
STAGES_JSON = "scripts/capability-matrix/stages.json"
OUT_JSON = "docs/research/inix-038-capability-matrix.json"
OUT_MD = "docs/research/inix-038-capability-matrix.md"
PLATFORMS = ("watchOS", "visionOS")
STAGES = ("compile", "link", "resources", "sign", "package", "install", "run", "test", "distribute")
STATES = ("demonstrated", "partial", "unverified")
ASSERTIONS = ("compile", "link", "package", "runtime")
# worst first; not_applicable only wins when nothing else reports
RANK = ["fail", "unsupported", "gap", "not_run", "unverified", "partial", "pass", "unavailable", "not_applicable"]

# Owner of every non-passing cell. Shared probes never built for a platform belong to the reserved follow-ups.
APPLY_ROW = {"watchOS": "7.INIX-215", "visionOS": "7.INIX-216"}
RUNTIME_ROW = "10.INIX-422"  # was 10.INIX-053, then 10.INIX-396; the cells 10.INIX-396 could not run on the Xcode 26 simulators move to 10.INIX-422
ROW_OWNER = {  # (csv_id, platform) -> owner overriding the defaults above
    ("reality-assets", "visionOS"): "7.INIX-148",
    ("watchconnectivity", "watchOS"): "7.INIX-178", ("watch-packaging", "watchOS"): "7.INIX-179",
}
# Build-assertion gaps (compile, link, package) that no 5.INIX-024..026 probe can close; 7.INIX-215 and 7.INIX-216 built every shared probe.
BUILD_OWNER = {("asset-catalog", "visionOS"): "7.INIX-289"}
# 5.INIX-252 closed the appintents package cells: the Linux-linked app and Widget extension are discovered by Apple's tools on the macOS VM (inix-027-evidence.json, oracle inix-252-discovery.json).


def load(p):
    with open(os.path.join(REPO, p), encoding="utf-8") as f:
        return json.load(f)


def sha(p):
    return hashlib.sha256(open(os.path.join(REPO, p), "rb").read()).hexdigest()


def worst(rs):
    return min(rs, key=RANK.index)


def tasks_rows():
    """qualified row id (epic.INIX-n, the old id, or epic.n, the numeric id) -> status, or None when TASKS.md is retired."""
    text = board_refs.load_optional(REPO)
    return None if text is None else board_refs.statuses(text)


def build():
    ev = {n: load(p) for n, p in EVIDENCE.items()}
    inv = {r["id"]: r for r in csv.DictReader(open(os.path.join(REPO, INVENTORY), encoding="utf-8"))}
    s146 = load(SDK146)
    ids = sorted({c["csv_id"] for d in ev.values() for c in d["coverage"]})
    cov = {}  # (id, platform, assertion) -> [(result, file)]
    ev_of = {}  # id -> evidence files
    for n, d in ev.items():
        for c in d["coverage"]:
            cov.setdefault((c["csv_id"], c["platform"], c["assertion"]), []).append((c["result"], EVIDENCE[n]))
            ev_of.setdefault(c["csv_id"], set()).add(EVIDENCE[n])
    rows = []
    for i in ids:
        if i not in inv:
            raise SystemExit("evidence csv_id %r has no inventory row" % i)
        row = {"id": i, "framework": inv[i]["framework"], "feature": inv[i]["symbol_or_feature"], "platforms": {}}
        for plat in PLATFORMS:
            key = plat.lower()
            s = s146.get(i, {}).get("cells", {}).get(key)
            if s:
                avail, src = s["state"], SDK146
            else:
                avail, src = ("unavailable" if inv[i][plat] == "unavailable" else "available"), INVENTORY
            cells = {}
            for a in ASSERTIONS:
                hits = cov.get((i, plat, a))
                owner = ROW_OWNER.get((i, plat)) or (BUILD_OWNER.get((i, plat)) if a != "runtime" else None)
                if hits:
                    # a runtime run (pass or fail) supersedes the placeholders (not_run, unverified) earlier evidence recorded for the same cell
                    ran = [h for h in hits if h[0] in ("pass", "fail")] if a == "runtime" else []
                    hits = ran or hits
                    res, cites = worst([h[0] for h in hits]), sorted({h[1] for h in hits})
                elif avail == "unavailable":
                    res, cites = "unavailable", [src]
                elif a == "runtime":
                    res, cites = "unverified", sorted(ev_of[i])
                    owner = owner or RUNTIME_ROW
                else:
                    res, cites = "gap", sorted(ev_of[i])
                if res in ("not_run", "unverified", "gap", "fail"):
                    owner = owner or (RUNTIME_ROW if a == "runtime" else APPLY_ROW[plat])
                else:
                    owner = None
                cells[a] = {"result": res, "cites": cites, **({"owner": owner} if owner else {})}
            row["platforms"][plat] = {"availability": avail, "availability_source": src, "cells": cells}
        rows.append(row)
    S = load(STAGES_JSON)
    byid = {r["id"]: r for r in rows}
    ovr = []
    for o in S["api_overrides"]:
        c = byid[o["id"]]["platforms"][o["platform"]]["cells"][o["assertion"]]
        if c["result"] == "pass":
            raise SystemExit("api_override %s/%s/%s: evidence already says pass, remove the override" % (o["id"], o["platform"], o["assertion"]))
        c.clear()
        c.update({"result": o["result"], "cites": o["cites"], "note": o["note"], **({"owner": o["owner"]} if o.get("owner") else {})})
        ovr.append(o)
    return {
        "schema": "capability-matrix-v2", "investigation_id": "INIX-038",
        "sources": {p: sha(p) for p in [*EVIDENCE.values(), INVENTORY, SDK146, STAGES_JSON]},
        "scope": "iOS, iPadOS, tvOS, macOS, watchOS and visionOS by the nine stages and app extensions (stages.json); inventory API rows with evidence in 5.INIX-024..027 or 7.INIX-035..037, for watchOS and visionOS",
        "rows": rows, "stages": {k: v for k, v in S["platforms"].items()}, "extensions": S["extensions"],
        "stage_states": S.get("states", []),
        "negative_results": S["negative_results"],
    }


def render(m):
    sym = {"pass": "pass", "fail": "FAIL", "not_run": "not run", "unverified": "unverified", "gap": "GAP", "unavailable": "n/a (SDK)", "not_applicable": "n/a",
           "partial": "partial", "unsupported": "unsupported", "demonstrated": "demonstrated"}
    short = lambda x: x if x.startswith(("run:", "pr:")) else x.replace("docs/research/evidence/", "").replace("docs/research/", "")
    out = ["# INIX-038 capability matrix: every platform by the nine stages", "",
           "Generated by `scripts/capability-matrix/matrix.py generate` from `scripts/capability-matrix/stages.json` and the evidence JSON; do not edit. `matrix.py check` fails on drift.",
           "Scope: %s." % m["scope"],
           "States: `demonstrated` (ran on Linux, checks committed, Apple tool accepted where one judges), `partial` (named gaps in Limits), `unsupported` (route closed or blocked), `unverified` (no cited run; never a pass). "
           "Negative results are listed at the end and are not support. `simulator` basis means an Apple simulator on the macOS VM; no physical device ran any iNIX artefact. "
           "`run:N` is a GitHub Actions run id, `pr:N` a merged pull request, others are paths under `docs/research/`.", ""]

    def table(cells):
        t = ["| Stage | State | Basis | Owner | Evidence | Limits |", "|---|---|---|---|---|---|"]
        for st in STAGES:
            c = cells[st]
            t.append("| %s | %s | %s | %s | %s | %s |" % (st, c["state"], c.get("basis", ""), c.get("owner", ""), "; ".join(short(x) for x in c["cites"]), c.get("limits", c.get("no_owner", ""))))
        return t
    out += ["## Platforms", ""]
    for plat, cells in m["stages"].items():
        out += ["### %s" % plat, ""]
        out += ["Same as iOS. %s" % cells["note"], ""] if "same_as" in cells else table(cells) + [""]
    out += ["## App extensions", ""]
    for k, cells in m["extensions"].items():
        out += ["### %s" % k, ""] + table(cells) + [""]
    out += ["Not covered: visionOS has no extension fixture.", "", "## Negative results (not support)", "", "| Investigation | Evidence |", "|---|---|"]
    out += ["| %s | %s |" % (n["what"], "; ".join(short(x) for x in n["cites"])) for n in m["negative_results"]]
    out += [""]
    for plat in PLATFORMS:
        out += ["## %s APIs" % plat, "", "| API | Availability | compile | link | package | runtime |", "|---|---|---|---|---|---|"]
        for r in m["rows"]:
            p = r["platforms"][plat]
            cs = []
            for a in ASSERTIONS:
                c = p["cells"][a]
                cs.append(sym[c["result"]] + (" (%s)" % c["owner"] if "owner" in c else ""))
            out.append("| %s | %s | %s |" % (r["id"], p["availability"], " | ".join(cs)))
        out.append("")
    notes = []
    for plat in PLATFORMS:
        for r in m["rows"]:
            for a in ASSERTIONS:
                c = r["platforms"][plat]["cells"][a]
                if "note" in c:
                    notes.append("| %s | %s | %s | %s | %s |" % (plat, r["id"], a, sym[c["result"]], c["note"]))
    if notes:
        out += ["## API override notes", "", "| Platform | API | Assertion | Result | Note |", "|---|---|---|---|---|"] + notes + [""]
    out += ["## Citations", "", "Per-cell evidence is in `inix-038-capability-matrix.json` (`cites`). API availability comes from `inix-201-sdk-availability.json` where it has the row, else `inix-003-api-inventory.csv` (not SDK-checked; owned by 5.INIX-201).", ""]
    return "\n".join(out)


_TEXT = {}


def text_index():
    """TASKS.md (when present) plus every committed research doc except the generated matrix: what a run id or PR number must appear in."""
    if _TEXT.get("r") != REPO:
        board = board_refs.load_optional(REPO)
        parts = [board] if board is not None else []
        for d, _, fs in os.walk(os.path.join(REPO, "docs/research")):
            for f in fs:
                if f.endswith((".md", ".json", ".csv", ".log", ".txt")) and not f.startswith("inix-038-capability-matrix"):
                    parts.append(open(os.path.join(d, f), encoding="utf-8", errors="replace").read())
        _TEXT.update(r=REPO, t="\n".join(parts), has_board=board is not None)
    return _TEXT["t"]


def check_cite(where, x, state, errs):
    if x.startswith("run:"):
        if not re.fullmatch(r"\d{10,}", x[4:]) or x[4:] not in text_index():
            errs.append("%s: run id %s not found in any committed doc" % (where, x))
    elif x.startswith("pr:"):
        idx = text_index()
        if not re.fullmatch(r"\d+", x[3:]):
            errs.append("%s: bad PR citation %s" % (where, x))
        elif _TEXT.get("has_board") and not re.search(r"(#|pull/)%s\b" % re.escape(x[3:]), idx):
            errs.append("%s: PR %s not found in TASKS.md or a doc" % (where, x))
    else:
        path, _, frag = x.partition("#")
        full = os.path.join(REPO, path)
        if not os.path.exists(full):
            errs.append("%s: cited file %s missing" % (where, path))
        elif frag.startswith("stages."):
            st = json.load(open(full, encoding="utf-8")).get("stages", {}).get(frag[7:], {}).get("status")
            if state == "demonstrated" and st != "pass":
                errs.append("%s: demonstrated but %s says %s" % (where, x, st))
            if state in ("unverified", "unsupported") and st == "pass":
                errs.append("%s: %s but %s says pass" % (where, state, x))
        elif frag:
            errs.append("%s: bad cite fragment %s" % (where, x))


def validate(m):
    """Structural rules the matrix must meet whatever the evidence says."""
    errs, known = [], tasks_rows()

    def owner(where, c, need):
        o = c.get("owner")
        if o and known is None:
            if not board_refs.valid_ref(o):
                errs.append("%s: owner row %s does not exist" % (where, o))
        elif o and known.get(o) is None:
            errs.append("%s: owner row %s does not exist" % (where, o))
        elif o and known[o] in ("done", "dropped"):
            errs.append("%s: owner row %s is %s, so the gap has no open owner" % (where, o, known[o]))
        elif need and not o and not c.get("no_owner"):
            errs.append("%s: %s without an owner row or a no_owner reason" % (where, c.get("state") or c.get("result")))

    def cell(where, c):
        if not c.get("cites"):
            errs.append("%s: no citation" % where)
        for x in c.get("cites", []):
            check_cite(where, x, c.get("state") or c.get("result"), errs)
        if c["result"] in ("not_run", "unverified", "gap", "fail"):
            o = c.get("owner")
            ok = board_refs.valid_ref(o) if (known is None and o) else (o in known if known is not None else False)
            if not ok:
                errs.append("%s: %s without an existing owner row (%s)" % (where, c["result"], o))

    for r in m["rows"]:
        for plat, p in r["platforms"].items():
            for a, c in p["cells"].items():
                cell("%s/%s/%s" % (r["id"], plat, a), c)
                if c["result"] in ("partial", "unsupported"):
                    owner("%s/%s/%s" % (r["id"], plat, a), c, False)
    stage_states = m.get("stage_states")
    if not isinstance(stage_states, list) or not stage_states:
        errs.append("stages.json must include a non-empty states list matching %s" % (list(STATES),))
    elif "unsupported" in stage_states:
        errs.append("stages.json states list forbids 'unsupported' (see docs/PARITY-INVARIANT.md)")
    elif stage_states != list(STATES):
        errs.append("stages.json states %r does not match %s" % (stage_states, list(STATES)))
    groups = [(plat, cells) for plat, cells in m["stages"].items()] + list(m["extensions"].items())
    for name, cells in groups:
        if "same_as" in cells:
            if cells["same_as"] not in m["stages"]:
                errs.append("%s: same_as %s unknown" % (name, cells["same_as"]))
            continue
        for st in STAGES:
            c = cells.get(st)
            where = "stage %s/%s" % (name, st)
            if not c:
                errs.append("%s: missing" % where)
                continue
            if c.get("state") not in STATES:
                errs.append("%s: state %r is not one of %s" % (where, c.get("state"), STATES))
                continue
            if not c.get("cites"):
                errs.append("%s: no citation" % where)
            for x in c.get("cites", []):
                check_cite(where, x, c["state"], errs)
            owner(where, c, c["state"] != "demonstrated")
    for n in m["negative_results"]:
        if not n.get("cites"):
            errs.append("negative result %r: no citation" % n.get("what"))
        for x in n.get("cites", []):
            check_cite("negative %s" % n["what"], x, "unsupported", errs)
    return errs


def check():
    _TEXT.clear()
    want = build()
    errs = validate(want)
    for path, text in ((OUT_JSON, json.dumps(want, indent=1) + "\n"), (OUT_MD, render(want))):
        try:
            have = open(os.path.join(REPO, path), encoding="utf-8").read()
        except OSError:
            have = None
        if have != text:
            errs.append("%s differs from the evidence: run scripts/capability-matrix/matrix.py generate" % path)
    return errs


def generate():
    m = build()
    errs = validate(m)
    if errs:
        raise SystemExit("\n".join(errs))
    open(os.path.join(REPO, OUT_JSON), "w", encoding="utf-8").write(json.dumps(m, indent=1) + "\n")
    open(os.path.join(REPO, OUT_MD), "w", encoding="utf-8").write(render(m))


def _raises(f):
    try:
        f()
    except SystemExit as e:
        return e
    return None


def self_test():
    global REPO
    real, tmp = REPO, tempfile.mkdtemp(prefix="inix-038-st-", dir=os.environ.get("INIX_TEST_TMPDIR"))
    try:
        shutil.copytree(os.path.join(real, "docs/research"), os.path.join(tmp, "docs/research"))
        os.makedirs(os.path.join(tmp, "scripts/capability-matrix"))
        shutil.copy(os.path.join(real, STAGES_JSON), os.path.join(tmp, STAGES_JSON))
        REPO = tmp
        # Without TASKS.md (retired to Momento), check() passes and validates owner/PR syntax.
        assert check() == [], check()
        # Synthetic TASKS.md covers the board-backed validation rules (missing row, done owner, PR text match).
        syn_board = "\n".join([
            "## 7. Watch",
            "| ID | Task | Status | Owner | Branch | Depends | ETA | Notes |",
            "|---|---|---|---|---|---|---|---|",
            "| 302 | Watch | todo | a | b | | | Was INIX-436. |",
            "## 10. Runtime",
            "| ID | Task | Status | Owner | Branch | Depends | ETA | Notes |",
            "|---|---|---|---|---|---|---|---|",
            "| 377 | Runtime | done | a | b | | | Done in #517 #523 #525 #532 #534. Was INIX-422. |",
            "| 400 | Vision | todo | a | b | | | Was INIX-485. |",
            "| 401 | Mac test | todo | a | b | | | Was INIX-507. |",
            "| 402 | Mac run | todo | a | b | | | Was INIX-704. |",
            "| 403 | Mac res | todo | a | b | | | Was INIX-718. |",
            "## 11. Assets",
            "| ID | Task | Status | Owner | Branch | Depends | ETA | Notes |",
            "|---|---|---|---|---|---|---|---|",
            "| 500 | Glass | todo | a | b | | | Was INIX-563. |",
            "",
        ])
        t = os.path.join(tmp, "TASKS.md")
        open(t, "w", encoding="utf-8").write(syn_board)
        assert check() == [], check()
        # negative 1: evidence flips a result; matrix not regenerated
        p = os.path.join(tmp, EVIDENCE["037"])
        d = json.load(open(p))
        d["coverage"][0]["result"] = "unverified"
        json.dump(d, open(p, "w"))
        assert any("differs from the evidence" in e for e in check())
        # negative 2: hand-edited cell
        shutil.copy(os.path.join(real, EVIDENCE["037"]), p)
        j = os.path.join(tmp, OUT_JSON)
        m = json.load(open(j))
        m["rows"][0]["platforms"]["watchOS"]["cells"]["runtime"]["result"] = "pass"
        json.dump(m, open(j, "w"), indent=1)
        assert any("differs from the evidence" in e for e in check())
        shutil.copy(os.path.join(real, OUT_JSON), j)
        # negative 3: owner row missing from the board
        open(t, "w", encoding="utf-8").write(syn_board.replace("Was INIX-436.", "Was INIX-9999."))
        assert any("does not exist" in e for e in check())
        open(t, "w", encoding="utf-8").write(syn_board)
        # negative 4: missing citation
        m = build()
        m["rows"][0]["platforms"]["watchOS"]["cells"]["compile"]["cites"] = []
        assert any("no citation" in e for e in validate(m))
        # stage cells: each way evidence and stages.json can disagree must be caught
        sj, ev = os.path.join(tmp, STAGES_JSON), os.path.join(tmp, "docs/research/evidence/inix-029-evidence.json")
        good_s, good_e = open(sj).read(), open(ev).read()

        def stages_edit(f):
            d = json.loads(good_s)
            f(d)
            open(sj, "w").write(json.dumps(d, indent=1) + "\n")
            return check()
        d = json.loads(good_e)
        d["stages"]["compile"]["status"] = "fail"
        open(ev, "w").write(json.dumps(d))
        assert any("demonstrated but" in e for e in check()), "evidence flipped to fail must break a demonstrated cell"
        open(ev, "w").write(good_e)
        assert any("run:1234567890123 not found" in e for e in stages_edit(lambda d: d["platforms"]["iOS"]["install"]["cites"].append("run:1234567890123")))
        assert any("pr:99999 not found" in e for e in stages_edit(lambda d: d["platforms"]["iOS"]["install"]["cites"].append("pr:99999")))
        assert any("is done" in e for e in stages_edit(lambda d: d["platforms"]["macOS"]["test"].update(owner="10.INIX-422")))
        assert any("does not exist" in e for e in stages_edit(lambda d: d["platforms"]["macOS"]["test"].update(owner="10.INIX-9999")))
        assert any("without an owner" in e for e in stages_edit(lambda d: d["platforms"]["macOS"]["test"].pop("owner")))
        assert any("no citation" in e for e in stages_edit(lambda d: d["platforms"]["tvOS"]["sign"].update(cites=[])))
        assert any("not one of" in e for e in stages_edit(lambda d: d["platforms"]["tvOS"]["sign"].update(state="pass")))
        assert any("not one of" in e for e in stages_edit(lambda d: d["platforms"]["tvOS"]["sign"].update(state="unsupported")))
        assert any("forbids 'unsupported'" in e for e in stages_edit(lambda d: d["states"].append("unsupported")))
        assert any("non-empty states list" in e for e in stages_edit(lambda d: d.pop("states", None)))
        assert any("non-empty states list" in e for e in stages_edit(lambda d: d.update(states=[])))
        assert any("unverified but" in e for e in stages_edit(lambda d: d["platforms"]["tvOS"]["compile"].update(state="unverified", no_owner="x")))
        assert any("differs from the evidence" in e for e in stages_edit(lambda d: d["platforms"]["tvOS"]["sign"].update(limits="edited")))  # not regenerated
        assert any("evidence already says pass" in str(e) for e in [_raises(lambda: stages_edit(lambda d: d["api_overrides"].append(dict(d["api_overrides"][0], id="asset-catalog", assertion="compile", platform="watchOS"))))])
        open(sj, "w").write(good_s)
        assert check() == []
        # Retired-board mode (no TASKS.md) still rejects malformed owners and PR citations.
        os.remove(t)
        assert any("does not exist" in e for e in stages_edit(lambda d: d["platforms"]["macOS"]["test"].update(owner="not-a-row")))
        assert any("bad PR citation" in e for e in stages_edit(lambda d: d["platforms"]["iOS"]["install"]["cites"].append("pr:bad")))
        open(sj, "w").write(good_s)
        assert check() == []
        # no cell is silently a pass: every pass cites a file that holds a pass for it
        m = build()
        for r in m["rows"]:
            for plat, pl in r["platforms"].items():
                for a, c in pl["cells"].items():
                    if c["result"] == "pass":
                        assert any(x["csv_id"] == r["id"] and x["platform"] == plat and x["assertion"] == a and x["result"] == "pass"
                                   for f in c["cites"] for x in load(f)["coverage"]), (r["id"], plat, a)
        print("capability-matrix self-test: ok")
    finally:
        REPO = real
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["--self-test"]:
        self_test()
    elif a == ["generate"]:
        generate()
    elif a == ["check"]:
        e = check()
        print("\n".join(e) if e else "capability matrix matches evidence")
        sys.exit(1 if e else 0)
    else:
        sys.exit(__doc__)
