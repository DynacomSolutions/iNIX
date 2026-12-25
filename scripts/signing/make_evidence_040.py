#!/usr/bin/env python3 -I
"""Run the 8.INIX-040 signing suite and write docs/research/inix-040-results.json plus the evidence-v1 record (validated here with jsonschema).

  make_evidence_040.py --rcodesign BIN --labs DIR --work DIR [--xtool BIN]
Refuses a dirty tree (the two output files excepted). DIR is laid out as for `suite.py run`.
"""
import argparse, datetime, hashlib, json, os, subprocess, sys

ap = argparse.ArgumentParser(); ap.add_argument("--rcodesign", required=True); ap.add_argument("--labs", required=True); ap.add_argument("--work", required=True); ap.add_argument("--xtool"); a = ap.parse_args()
RES, OUT = "docs/research/inix-040-results.json", "docs/research/evidence/inix-040-evidence.json"
sh = lambda *c: subprocess.run(c, capture_output=True, text=True).stdout.strip()
sha = lambda b: hashlib.sha256(b).hexdigest(); shaf = lambda p: sha(open(os.path.realpath(p), "rb").read())
now = lambda: datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
if sh("git", "status", "--porcelain", "--", ".", f":!{RES}", f":!{OUT}"): sys.exit("working tree is dirty; commit first")
home = os.path.expanduser("~"); cmds = []
def go(cid, argv, env=None):
    t = now(); r = subprocess.run(argv, capture_output=True, text=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}); log = (r.stdout + r.stderr).replace(home, "$HOME").replace(a.work, "$WORK").replace(a.labs, "$LABS").replace(a.rcodesign, "$RCODESIGN")
    cmds.append({"id": cid, "argv": [x.replace(home, "$HOME").replace(a.work, "$WORK").replace(a.labs, "$LABS").replace(a.rcodesign, "$RCODESIGN") for x in argv], "exit_code": r.returncode, "started_utc": t, "log_sha256": sha(log.encode()), "log_sanitised": True})
    if r.returncode: sys.exit(f"{cid} failed:\n{log[-1500:]}")
go("suite-selftest", ["python3", "-I", "scripts/signing/suite.py", "--self-test"])
go("adhoc-selftest", ["python3", "-I", "scripts/signing/adhoc.py", "--self-test"])
go("suite-run", ["python3", "-I", "scripts/signing/suite.py", "run", "--rcodesign", a.rcodesign, "--labs", a.labs, "--work", a.work, "--out", RES] + (["--xtool", a.xtool] if a.xtool else []))
res = json.load(open(RES)); rev = sh("git", "rev-parse", "HEAD")
def tree(d):
    h = hashlib.sha256()
    for r, ds, fs in sorted(os.walk(d)):
        ds.sort()
        for f in sorted(fs): p = os.path.join(r, f); h.update(f"{os.path.relpath(p, d)}\0{shaf(p)}\n".encode())
    return h.hexdigest()
t0 = now(); inputs = [{"id": f"lab-bundle-{t}", "kind": "fixture", "sha256": tree(os.path.join(a.labs, t)), "produced_on": "linux-x86_64",
                       "provenance": {"origin": f"{t} lab bundle from its example row (unsigned or linker-signed), copied before signing", "retrieved_utc": t0, "authenticated": False}} for t in res["targets"]]
neg = []
for t, sg in res["targets"].items():
    for s, e in sg.items():
        for c in e["cases"]:
            neg.append({"id": f"neg-{t}-{s}-{c['name']}", "stage": "signing", "description": f"{t} {s}: tamper class {c['class']} must fail verification", "command_id": "suite-run", "expected_failure": c["reason"], "result": "pass"})
n_ctl = sum(1 for sg in res["targets"].values() for _ in sg)
tools = [{"name": "python3", "version": sh("python3", "-V"), "sha256": shaf(sh("which", "python3"))}, {"name": "openssl", "version": sh("openssl", "version"), "sha256": shaf(sh("which", "openssl"))},
         {"name": "rcodesign", "version": sh(a.rcodesign, "--version"), "sha256": shaf(a.rcodesign)}]
if a.xtool: tools.append({"name": "xtool", "version": res["xtool"]["version"], "sha256": shaf(a.xtool)})
na = lambda why: {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": why}
ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-040", "created_utc": now(), "host": {"os": "Linux", "arch": "x86_64", "kernel": os.uname().release, "apple_build_execution": False},
      "source": {"repository": "DynacomSolutions/iNIX", "revision": rev, "dirty": False}, "tools": tools, "inputs": inputs, "commands": cmds,
      "outputs": [{"id": "results", "path": RES, "sha256": shaf(RES)}],
      "stages": {"source_inspection": na("no source inspected"), **{s: na("the lab bundles are inputs from their own rows; this row only signs and verifies them") for s in ("compile", "link", "resource_processing", "packaging")},
                 "signing": {"status": "pass", "command_ids": ["suite-selftest", "adhoc-selftest", "suite-run"], "output_ids": ["results"]},
                 "runtime": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "no Apple device, simulator or Apple codesign; owners are listed under gaps in the results file (8.INIX-253, 8.INIX-041)"},
                 "distribution": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "notarisation 8.INIX-042, watchOS and visionOS distribution 8.INIX-044, profile embedding 8.INIX-255"}},
      "negative_tests": neg, "coverage": [],
      "conclusion": {"result": "partial", "statement": f"{n_ctl} target and signer combinations (iOS with extensions and a synthetic framework, tvOS, macOS with XPC service, login item, plug-in and helper, watchOS companion with watch app and complication, visionOS; ad hoc, ad hoc with restrict, linker-signed and launch and library constraints through the codesign stand-in (3.INIX-298), and a throwaway development identity) are signed with rcodesign 0.29.0 and verify: CodeDirectory pages, Info and Resources slots, sealed resources, nested seals, exact flags, XML and DER entitlements against the slot digests and the expected dictionaries, and for the identity the CMS signature (openssl and rcodesign verify). {len(neg)} tamper cases are each rejected for the expected reason. Not shown: Apple's codesign --verify of the restricted bundles, device install, notarisation, a real Apple chain, constraint schema checks; each has an owner row in the results file."}}
json.dump(ev, open(OUT, "w"), indent=1, ensure_ascii=False); open(OUT, "a").write("\n")
import jsonschema; jsonschema.Draft202012Validator(json.load(open("schemas/evidence-v1.schema.json"))).validate(ev)
print("schema ok", rev, len(neg), "negative tests")
