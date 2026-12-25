#!/usr/bin/env python3
"""10.INIX-396: turn the simulator probe results (vm_run.py output, committed as docs/research/artifacts/inix-396-probe-results.json) into capability matrix coverage.

  runtime_evidence.py check        the committed evidence-v1 record holds exactly the coverage these results yield, every stored verdict still follows from its record
                                   (expect.py), and every outcome equals the expected one
  runtime_evidence.py --self-test

Only a pass or a fail enters the matrix. timeout, skip, inconclusive and blocked leave the cell unverified (owner 10.INIX-422). A UI probe credits only its primary
row (`swiftui`, `uikit`): that the app launches and stays alive says nothing about navigation, accessibility, localisation, privacy or asset-catalogue behaviour.
Standard library only.
"""
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import expect  # noqa: E402

RESULTS = "docs/research/artifacts/inix-396-probe-results.json"
EVIDENCE = "docs/research/evidence/inix-396-evidence.json"
LABEL = {"watchos": "watchOS", "visionos": "visionOS"}
RANK = {"fail": 0, "pass": 1}


def problems(doc):
    """Verdicts that do not follow from their record, or differ from the expected outcome."""
    out = []
    for plat in ("watchos", "visionos"):
        for r in doc[plat]["results"]:
            v, _ = expect.verdict(r["probe"], plat, r)
            if v != r["verdict"]:
                out.append("%s: stored verdict %s, recomputed %s" % (r["id"], r["verdict"], v))
            if v not in expect.expected(r["probe"], plat):
                out.append("%s: outcome %s, expected %s" % (r["id"], v, "/".join(expect.expected(r["probe"], plat))))
    return out


def coverage(doc):
    cov = {}
    for plat in ("watchos", "visionos"):
        for r in doc[plat]["results"]:
            if r["verdict"] not in RANK:
                continue
            # a UI probe credits its primary row only; the others credit every row they exercise by output
            for row in (r["rows"][:1] if r["probe"].startswith("ui-") else r["rows"]):
                k = (row, LABEL[plat], "runtime")
                if k not in cov or RANK[r["verdict"]] < RANK[cov[k]]:
                    cov[k] = r["verdict"]
    return [{"csv_id": k[0], "platform": k[1], "assertion": k[2], "result": v} for k, v in sorted(cov.items())]


def check(root=REPO):
    doc = json.load(open(os.path.join(root, RESULTS)))
    ev = json.load(open(os.path.join(root, EVIDENCE)))
    errs = problems(doc)
    if ev["coverage"] != coverage(doc):
        errs.append("%s coverage differs from the probe results" % EVIDENCE)
    return errs


def self_test():
    rec = lambda **k: dict(dict(method="spawn", exit=0, timed_out=False, stdout="", stderr=""), **k)
    assert expect.verdict("pn-sqlite", "watchos", rec(stdout="true false false false\n"))[0] == "pass"
    assert expect.verdict("pn-sqlite", "watchos", rec(stdout="true true false false\n"))[0] == "fail"          # wrong output
    assert expect.verdict("pn-sqlite", "watchos", rec(exit=134))[0] == "fail"                                   # trap
    assert expect.verdict("pn-urlsession", "watchos", rec(exit=None, timed_out=True))[0] == "timeout"
    assert expect.verdict("ws-system-stat", "watchos", rec())[0] == "skip"
    assert expect.verdict("mh-metal", "visionos", rec())[0] == "inconclusive"
    assert expect.verdict("mh-corelocation", "watchos", rec())[0] == "pass"
    assert expect.verdict("pn-network", "watchos", rec(stdout="true false false\noffline or denied x: Network is down\n"))[0] == "pass"   # line order is racy
    assert expect.verdict("ui-swiftui-prog", "watchos", dict(method="launch", alive=True))[0] == "pass"
    assert expect.verdict("ui-swiftui-prog", "visionos", dict(method="launch", alive=False, stdout="", stderr="The system shell (SurfBoard:3437) probably crashed."))[0] == "blocked"
    assert expect.verdict("ui-swiftui-prog", "watchos", dict(method="launch", alive=False, stdout="dyld: Library not loaded", stderr=""))[0] == "fail"
    mk = lambda plat, rs: {plat: {"results": rs}}
    doc = {**mk("watchos", [dict(id="a", probe="pn-sqlite", rows=["sqlite3"], verdict="pass", **rec(stdout="true false false false\n")),
                            dict(id="b", probe="ui-swiftui-res", rows=["swiftui", "asset-catalog"], verdict="pass", method="launch", alive=True),
                            dict(id="c", probe="pn-urlsession", rows=["urlsession"], verdict="timeout", **rec(exit=None, timed_out=True))]),
           **mk("visionos", [dict(id="d", probe="pn-keychain", rows=["keychain"], verdict="fail", **rec(exit=134))])}
    cov = coverage(doc)
    assert {(c["csv_id"], c["platform"], c["result"]) for c in cov} == {("sqlite3", "watchOS", "pass"), ("swiftui", "watchOS", "pass"), ("keychain", "visionOS", "fail")}, cov   # a timeout and the asset-catalogue row credit nothing
    assert any("expected" in p for p in problems(doc))                                                                 # d fails but is expected to pass in this synthetic case
    doc["visionos"]["results"][0]["verdict"] = "pass"
    assert any("stored verdict" in p for p in problems(doc))                                                           # a hand-edited verdict is caught
    print("runtime_evidence self-test: ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        self_test()
    elif sys.argv[1:] == ["check"]:
        e = check()
        print("\n".join(e) if e else "probe results match the evidence")
        sys.exit(1 if e else 0)
    else:
        sys.exit(__doc__)
