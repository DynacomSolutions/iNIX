#!/usr/bin/env python3
"""9.INIX-586: per-component tool-hash gate for a new Xcode release, read from the public Cirrus image on Linux (no Mac).

  python3 -I scripts/intake/gate.py check  --tools DIR/x/tools.json [--fits FITS] [--out gate.json]   exit 1 on any refusal
  python3 -I scripts/intake/gate.py accept --tools DIR/x/tools.json --version 27.2 --component ictool --refit REPORT.json [--reviewed TEXT [--review REVIEW.json]] [--fits FITS]
  python3 -I scripts/intake/gate.py --self-test

The Linux writers were fitted to Apple's tools of the Xcode builds listed in fits.json. For each gated component, `check` compares the identity of every
binary the candidate Xcode ships for it (sha256 of the file; for a dylib of the macOS dyld shared cache, its LC_UUID) with every fitted build:
  - the same identity as a fitted build: the fit carries over (status "carried");
  - any other identity, a binary that is missing, or a component that was not read: the component is REFUSED, naming the tool, the files and the
    re-fit command (scripts/sdk/refit.py diff, INIX-587). There is no silent pass: an unread component is a refusal, not a skip.
Info.plist files are not gated: every bundle of a new Xcode build carries a new DTXcodeBuild. Version fields are reported by the drift step instead.

`accept` records the candidate's identities for one component as a new fitted build. It needs the JSON report of `scripts/sdk/refit.py diff` for that
component (its `tool` is the component, its `new.release` the version), stored in fits.json by path, sha256 and status, so no hash enters fits.json
without a re-fit behind it. A report whose normalised functions all match (binaries rebuilt, no function changed, added or removed) is accepted as it is;
one with any changed, added or removed function, or a new or removed binary, needs --reviewed TEXT: what was checked in those functions and which writer
was re-fitted. The text is stored with the fit. 9.INIX-643: --review names the scripts/sdk/refit_review.py JSON of the same report (each changed function
classed `buildroot` or `code`); it must cover every changed function of the report and leave none unread, and its path, sha256 and counts are stored too.
"""
import hashlib, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
FITS = os.path.join(HERE, "fits.json")
REFIT = "scripts/sdk/refit.py (INIX-587)"


def identities(files):
    """{file: identity} of the gated binaries of one component of tools.json. Plists are left out (see the module text)."""
    out = {}
    for f, row in files.items():
        if f.endswith(".plist"):
            continue
        if row.get("missing"):
            out[f] = "missing"
        elif row.get("uuid"):
            out[f] = "uuid:" + row["uuid"]
        elif row.get("sha256"):
            out[f] = "sha256:" + row["sha256"]
        else:  # a binary too large to hash (MAX_HASH) or unread: it has no identity, so it cannot match a fit
            out[f] = "unread"
    return out


def check(tools, fits):
    """Per gated component: {status: carried|REFUSED, tool, fit, detail, changed}."""
    rep = {}
    for comp, spec in fits["components"].items():
        cand = identities(tools.get(comp) or {})
        row = {"tool": spec["tool"], "writers": spec.get("writers", []), "refit": REFIT}
        if not tools.get(comp):
            rep[comp] = {**row, "status": "REFUSED", "fit": None, "changed": [],
                         "detail": f"{spec['tool']} was not read from the image (component missing from tools.json); re-run fetch, then re-fit with {REFIT} if it moved"}
            continue
        match = next((v for v, fit in spec["fitted"].items() if fit["files"] == cand), None)
        if match:
            rep[comp] = {**row, "status": "carried", "fit": match, "changed": [], "detail": f"{len(cand)} {'binary' if len(cand) == 1 else 'binaries'} identical to fitted Xcode {match}"}
            continue
        ref_v, ref = max(spec["fitted"].items(), key=lambda kv: [int(x) for x in kv[0].split(".")])  # report against the newest fitted build
        changed = [{"file": f, "fitted": ref["files"].get(f), "candidate": cand.get(f)} for f in sorted(set(ref["files"]) | set(cand)) if ref["files"].get(f) != cand.get(f)]
        bad = [c for c in cand.values() if c in ("missing", "unread")]
        rep[comp] = {**row, "status": "REFUSED", "fit": None, "changed": changed,
                     "detail": f"{spec['tool']}: tool hash changed against fitted Xcode {ref_v} ({len(changed)} of {len(ref['files'])} {'binary' if len(ref['files']) == 1 else 'binaries'}"
                               + (f", {len(bad)} missing or unread" if bad else "") + f"; first {changed[0]['file'] if changed else '-'}). "
                               f"The Linux writers ({', '.join(spec.get('writers', [])) or 'none named'}) are not fitted to this build: re-fit from the binary with "
                               f"`python3 -I scripts/sdk/refit.py diff --tool {comp} --old {ref_v} --new <candidate> --work DIR --out REPORT.json --functions` ({REFIT}), "
                               f"then record it with `gate.py accept --component {comp} --version <candidate> --refit REPORT.json`."}
    return rep


def function_changes(r):
    """{binary: [changed, added and removed function names, or the binary's new/removed status]} of a scripts/sdk/refit.py report; empty when every function matches."""
    out = {}
    for f, b in (r.get("binaries") or {}).items():
        names = [n for k in ("changed", "added", "removed") for n in (b.get(k) or [])]
        if b.get("status") in ("new", "removed", "missing"): names.append(f"binary {b['status']}")
        if names: out[f] = names
    return out


def accept(tools, fits, comp, version, report, reviewed=None, review=None):
    if comp not in fits["components"]:
        raise SystemExit(f"unknown component {comp}")
    if not os.path.isfile(report):
        raise SystemExit(f"no re-fit report at {report}: a hash enters fits.json only with the {REFIT} report for it")
    try: r = json.load(open(report))
    except ValueError: raise SystemExit(f"{report} is not a {REFIT} JSON report")
    if r.get("tool") != comp or str((r.get("new") or {}).get("release")) != version or r.get("status") not in ("unchanged", "changed"):
        raise SystemExit(f"{report}: a {REFIT} report for tool {comp} with new release {version} is needed (got tool {r.get('tool')}, new {(r.get('new') or {}).get('release')}, status {r.get('status')})")
    fc = function_changes(r)
    if fc and not reviewed:
        raise SystemExit(f"{comp}: the re-fit found {sum(map(len, fc.values()))} changed, added or removed functions in {len(fc)} binaries (first {next(iter(fc))}: {fc[next(iter(fc))][0]}); "
                         f"re-fit the writers against them, then accept with --reviewed TEXT")
    rv = {}
    if review:
        if not reviewed: raise SystemExit(f"{comp}: --review needs --reviewed TEXT")
        try: v = json.load(open(review))
        except (OSError, ValueError): raise SystemExit(f"{review} is not a scripts/sdk/refit_review.py JSON review")
        sm = v.get("summary") or {}; want = {f: len(b.get("changed") or []) for f, b in (r.get("binaries") or {}).items() if b.get("changed")}
        got = {f: b.get("changed") for f, b in (v.get("binaries") or {}).items()}
        if v.get("tool") != comp or str((v.get("new") or {}).get("release")) != version or got != want or sm.get("unread", 1) or sm.get("buildroot", 0) + sm.get("code", 0) != sum(want.values()):
            raise SystemExit(f"{review}: not a complete review of {report} (tool {v.get('tool')}, new {(v.get('new') or {}).get('release')}, changed {got} vs {want}, unread {sm.get('unread')})")
        rv = {"review": review, "review_sha256": hashlib.sha256(open(review, "rb").read()).hexdigest(), "review_summary": sm}
    cand = identities(tools.get(comp) or {})
    if not cand or any(v in ("missing", "unread") for v in cand.values()):
        raise SystemExit(f"{comp}: candidate has missing or unread binaries; nothing to accept")
    fits["components"][comp]["fitted"][version] = {"basis": "refit", "refit_report": report, "refit_report_sha256": hashlib.sha256(open(report, "rb").read()).hexdigest(),
                                                  "refit_status": r["status"], "refit_old": (r.get("old") or {}).get("release"),
                                                  "functions_changed": sum(map(len, fc.values())), **({"reviewed": reviewed} if fc else {}), **rv, "files": cand}
    return fits


def markdown(rep):
    L = ["| Component | Tool | Gate | Detail |", "|---|---|---|---|"]
    L += [f"| {c} | {r['tool']} | {r['status']} | {r['detail']} |" for c, r in rep.items()]
    return "\n".join(L) + "\n"


def self_test():
    fits = {"components": {"ictool": {"tool": "ictool", "writers": ["w.py"], "fitted": {"27.0": {"files": {"bin/ictool": "sha256:aa", "F.framework/Versions/A/F": "sha256:bb"}},
                                                                                      "27.1": {"files": {"bin/ictool": "sha256:cc", "F.framework/Versions/A/F": "sha256:dd"}}}},
                           "coreui": {"tool": "CoreUI", "fitted": {"27.0": {"files": {"dyld:CoreUI": "uuid:U1"}}}}}}
    plist = {"sha256": "ee", "fields": {"DTXcodeBuild": "new"}}
    same = {"ictool": {"bin/ictool": {"sha256": "cc", "size": 1}, "F.framework/Versions/A/F": {"sha256": "dd", "size": 1}, "F.framework/Versions/A/Resources/Info.plist": plist},
            "coreui": {"dyld:CoreUI": {"uuid": "U1", "sha256": "text-moves"}}}
    r = check(same, fits)
    assert r["ictool"]["status"] == "carried" and r["ictool"]["fit"] == "27.1" and r["coreui"]["status"] == "carried", r  # Info.plist and the cache __TEXT bytes are not gated
    # negative: one changed hash must be refused, naming the tool, the file and scripts/sdk/refit.py
    neg = json.loads(json.dumps(same)); neg["ictool"]["bin/ictool"]["sha256"] = "ff"
    r = check(neg, fits)["ictool"]
    assert r["status"] == "REFUSED" and [c["file"] for c in r["changed"]] == ["bin/ictool"] and "ictool" in r["detail"] and "scripts/sdk/refit.py diff --tool" in r["detail"], r
    # a new UUID of a cache dylib, a missing binary, an unread binary and an unread component are refusals too
    n2 = json.loads(json.dumps(same)); n2["coreui"]["dyld:CoreUI"]["uuid"] = "U2"; assert check(n2, fits)["coreui"]["status"] == "REFUSED"
    n3 = json.loads(json.dumps(same)); n3["ictool"]["bin/ictool"] = {"missing": True}; assert check(n3, fits)["ictool"]["status"] == "REFUSED"
    n4 = json.loads(json.dumps(same)); n4["ictool"]["bin/ictool"] = {"size": 9 << 30}; assert check(n4, fits)["ictool"]["status"] == "REFUSED"
    n5 = {"ictool": same["ictool"]}; assert check(n5, fits)["coreui"]["status"] == "REFUSED"
    n6 = json.loads(json.dumps(same)); n6["ictool"]["bin/extra"] = {"sha256": "11", "size": 1}; assert check(n6, fits)["ictool"]["status"] == "REFUSED"  # an added binary
    # a mix of builds (one file of 27.0, one of 27.1) is not a fitted build
    n7 = json.loads(json.dumps(same)); n7["ictool"]["bin/ictool"]["sha256"] = "aa"; assert check(n7, fits)["ictool"]["status"] == "REFUSED"
    # accept needs a re-fit report, then the same candidate carries over
    try: accept(neg, json.loads(json.dumps(fits)), "ictool", "27.2", "/nonexistent/report"); raise AssertionError("accept without a report")
    except SystemExit as e: assert "re-fit report" in str(e)
    rp = os.path.join(os.environ.get("INIX_TEST_TMPDIR") or "/tmp", f"gate-selftest-{os.getpid()}.json")
    try:
        for bad in ({"tool": "actool", "status": "unchanged", "new": {"release": "27.2"}}, {"tool": "ictool", "status": "changed", "new": {"release": "27.1"}}, {"tool": "ictool", "status": "missing", "new": {"release": "27.2"}}):
            json.dump(bad, open(rp, "w"))
            try: accept(neg, json.loads(json.dumps(fits)), "ictool", "27.2", rp); raise AssertionError(f"accepted {bad}")
            except SystemExit as e: assert "report for tool ictool" in str(e), e
        chg = {"tool": "ictool", "status": "changed", "old": {"release": "27.1"}, "new": {"release": "27.2"}, "binaries": {"bin/ictool": {"status": "changed", "changed": ["_f"], "added": [], "removed": []}}}
        json.dump(chg, open(rp, "w"))  # a changed function is not accepted without a review note
        try: accept(neg, json.loads(json.dumps(fits)), "ictool", "27.2", rp); raise AssertionError("accepted a changed function without --reviewed")
        except SystemExit as e: assert "--reviewed" in str(e), e
        assert accept(neg, json.loads(json.dumps(fits)), "ictool", "27.2", rp, "checked _f")["components"]["ictool"]["fitted"]["27.2"]["reviewed"] == "checked _f"
        # 9.INIX-643: a review must cover every changed function of the report, read them all, and come with --reviewed
        vp = rp + ".review"
        try:
            good = {"tool": "ictool", "new": {"release": "27.2"}, "binaries": {"bin/ictool": {"changed": 1, "buildroot": 1, "code": 0, "unread": 0}}, "summary": {"changed": 1, "buildroot": 1, "code": 0, "unread": 0}}
            json.dump(good, open(vp, "w"))
            f3 = accept(neg, json.loads(json.dumps(fits)), "ictool", "27.2", rp, "build paths only", vp)["components"]["ictool"]["fitted"]["27.2"]
            assert f3["review"] == vp and f3["review_summary"]["buildroot"] == 1 and len(f3["review_sha256"]) == 64
            try: accept(neg, json.loads(json.dumps(fits)), "ictool", "27.2", rp, None, vp); raise AssertionError("accepted --review without --reviewed")
            except SystemExit as e: assert "--reviewed" in str(e), e
            for bad in ({**good, "summary": {**good["summary"], "unread": 1}}, {**good, "binaries": {"bin/ictool": {"changed": 2}}, "summary": {"changed": 2, "buildroot": 2, "code": 0, "unread": 0}},
                        {**good, "tool": "actool"}, {**good, "new": {"release": "27.1"}}, {**good, "binaries": {}, "summary": {"changed": 0, "buildroot": 0, "code": 0, "unread": 0}}):
                json.dump(bad, open(vp, "w"))
                try: accept(neg, json.loads(json.dumps(fits)), "ictool", "27.2", rp, "x", vp); raise AssertionError(f"accepted review {bad}")
                except SystemExit as e: assert "not a complete review" in str(e), e
        finally:
            if os.path.exists(vp): os.remove(vp)
        chg["binaries"]["bin/ictool"].update(changed=[]); json.dump(chg, open(rp, "w"))  # rebuilt, every function the same
        f2 = accept(neg, json.loads(json.dumps(fits)), "ictool", "27.2", rp)
        assert check(neg, f2)["ictool"]["status"] == "carried" and f2["components"]["ictool"]["fitted"]["27.2"]["basis"] == "refit"
    finally: os.remove(rp)
    # the committed fits: every component of fetch.COMPONENTS but the version plist is gated, and the committed 27.0 baseline carries over
    sys.path.insert(0, HERE); import fetch
    real = json.load(open(FITS))
    assert set(real["components"]) == set(fetch.COMPONENTS) - {"xcode"}, set(fetch.COMPONENTS) ^ set(real["components"])
    root = os.path.join(HERE, "..", "..")
    for c, spec in real["components"].items():
        for v, fit in spec["fitted"].items():  # every accepted re-fit keeps its report, unchanged, in the repo
            if fit.get("basis") == "refit":
                rp_ = os.path.join(root, fit["refit_report"]); assert hashlib.sha256(open(rp_, "rb").read()).hexdigest() == fit["refit_report_sha256"], (c, v)
                assert fit["functions_changed"] == 0 or fit.get("reviewed"), (c, v)
        assert spec["fitted"] and all(fit["files"] and "unread" not in fit["files"].values() and "missing" not in fit["files"].values() for fit in spec["fitted"].values()), c
    base = json.load(open(os.path.join(HERE, "baselines", "xcode-27.0-tools.json")))
    r = check(base, real); assert all(x["status"] == "carried" and x["fit"] == "27.0" for c, x in r.items() if c in base), {c: x["status"] for c, x in r.items()}
    # negative on the committed data: one changed byte of actool's hash is refused
    nb = json.loads(json.dumps(base)); nb["actool"]["Developer/usr/bin/actool"]["sha256"] = "0" * 64
    r = check(nb, real)["actool"]; assert r["status"] == "REFUSED" and r["changed"][0]["file"] == "Developer/usr/bin/actool" and "scripts/sdk/refit.py diff --tool" in r["detail"]
    # the command line: exit 1 and the refusal text on stdout, as `intake.py run` and a person see it
    import subprocess
    tp = os.path.join(os.environ.get("INIX_TEST_TMPDIR") or "/tmp", f"gate-selftest-{os.getpid()}.json"); json.dump({"tools": nb}, open(tp, "w"))
    try: p = subprocess.run([sys.executable, "-I", os.path.abspath(__file__), "check", "--tools", tp], capture_output=True, text=True)
    finally: os.remove(tp)
    assert p.returncode == 1 and "| actool | actool | REFUSED |" in p.stdout and "scripts/sdk/refit.py diff --tool" in p.stdout, (p.returncode, p.stdout[-400:], p.stderr[-400:])
    print("gate self-test ok")


if __name__ == "__main__":
    a = sys.argv[1:]; kw = dict(zip(a[1::2], a[2::2]))
    if a == ["--self-test"]: self_test()
    elif a[:1] == ["check"]:
        tools = json.load(open(kw["--tools"])); tools = tools.get("tools", tools)
        rep = check(tools, json.load(open(kw.get("--fits", FITS))))
        if "--out" in kw: json.dump(rep, open(kw["--out"], "w"), indent=1)
        print(markdown(rep), end="")
        sys.exit(1 if any(r["status"] == "REFUSED" for r in rep.values()) else 0)
    elif a[:1] == ["accept"]:
        tools = json.load(open(kw["--tools"])); tools = tools.get("tools", tools); p = kw.get("--fits", FITS)
        json.dump(accept(tools, json.load(open(p)), kw["--component"], kw["--version"], kw["--refit"], kw.get("--reviewed"), kw.get("--review")), open(p, "w"), indent=1, sort_keys=True); open(p, "a").write("\n")
        print(f"accepted {kw['--component']} of Xcode {kw['--version']}")
    else: sys.exit(__doc__)
