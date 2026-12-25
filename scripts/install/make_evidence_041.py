#!/usr/bin/env python3 -I
"""Re-run scripts/install/artefacts.py (the committed results and IPAs stay) and write the evidence-v1 record (validated here with jsonschema).

  make_evidence_041.py --rcodesign BIN --labs DIR --sim-ios APP --sim-tvos APP --work DIR --vm-results docs/research/artifacts/inix-041-sim-results.json
Refuses a dirty tree (the output files excepted).
"""
import argparse, datetime, hashlib, json, os, subprocess, sys

ap = argparse.ArgumentParser()
for k in ("rcodesign", "labs", "sim-ios", "sim-tvos", "work", "vm-results"): ap.add_argument("--" + k, required=True)
a = ap.parse_args()
RES, OUT = "docs/research/inix-041-results.json", "docs/research/evidence/inix-041-evidence.json"
sh = lambda *c: subprocess.run(c, capture_output=True, text=True).stdout.strip()
sha = lambda b: hashlib.sha256(b).hexdigest(); shaf = lambda p: sha(open(os.path.realpath(p), "rb").read())
now = lambda: datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
if sh("git", "status", "--porcelain", "--", ".", f":!{RES}", f":!{OUT}"): sys.exit("working tree is dirty; commit first")
home = os.path.expanduser("~"); cmds = []
def go(cid, argv):
    t = now(); r = subprocess.run(argv, capture_output=True, text=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    clean = lambda s: s.replace(a.rcodesign, "$RCODESIGN").replace(home, "$HOME").replace(a.work, "$WORK").replace(a.labs, "$LABS").replace(a.sim_ios, "$SIM_IOS").replace(a.sim_tvos, "$SIM_TVOS"); log = clean(r.stdout + r.stderr)
    cmds.append({"id": cid, "argv": [clean(x) for x in argv], "exit_code": r.returncode, "started_utc": t, "log_sha256": sha(log.encode()), "log_sanitised": True})
    if r.returncode: sys.exit(f"{cid} failed:\n{log[-1500:]}")
go("artefacts-selftest", ["python3", "-I", "scripts/install/artefacts.py", "--self-test"])
go("artefacts-run", ["python3", "-I", "scripts/install/artefacts.py", "run", "--rcodesign", a.rcodesign, "--labs", a.labs, "--sim-ios", a.sim_ios, "--sim-tvos", a.sim_tvos, "--work", a.work, "--out", os.path.join(a.work, "rerun.json")])  # RES and the IPAs under examples/ are the committed ones the VM ran
res = json.load(open(RES)); vm = json.load(open(a.vm_results))
for c in vm["cases"]: assert any(v["sha256"] == c["ipa_sha256"] for v in res["variants"]), c["case"] + ": the VM ran an IPA that is not in the results"
rev = sh("git", "rev-parse", "HEAD"); t0 = now()
tree = lambda d: sha(b"".join(f"{os.path.relpath(os.path.join(r, f), d)}\0{shaf(os.path.join(r, f))}\n".encode() for r, ds, fs in sorted(os.walk(d)) for f in sorted(fs)))
inputs = [{"id": "labs", "kind": "fixture", "sha256": tree(a.labs), "produced_on": "linux-x86_64", "provenance": {"origin": "iOS and tvOS lab bundles of 6.INIX-030 and 6.INIX-031 (unsigned), copied before signing", "retrieved_utc": t0, "authenticated": False}},
          {"id": "sim-ios", "kind": "fixture", "sha256": tree(a.sim_ios), "produced_on": "linux-x86_64", "provenance": {"origin": "simulator app of 6.INIX-029 from examples/runtime-artefacts (10.INIX-053), minimum OS patched to 26.0", "retrieved_utc": t0, "authenticated": False}},
          {"id": "sim-tvos", "kind": "fixture", "sha256": tree(a.sim_tvos), "produced_on": "linux-x86_64", "provenance": {"origin": "tvOS simulator arm64 build of the 6.INIX-031 lab (unsigned), minimum OS lowered to 26.0 without recompiling", "retrieved_utc": t0, "authenticated": False}}]
neg = [{"id": f"neg-{n['platform']}-{n['variant']}-{n['name']}", "stage": "packaging", "description": f"{n['platform']} {n['variant']}: {n['name']} must fail validation", "command_id": "artefacts-run", "expected_failure": n["reason"], "result": "pass"} for n in res["negatives"]]
refused = [c for c in vm["cases"] if c["expect"] == "refuse"]; installed = [c for c in vm["cases"] if c["expect"] == "install"]
tools = [{"name": "python3", "version": sh("python3", "-V"), "sha256": shaf(sh("which", "python3"))}, {"name": "openssl", "version": sh("openssl", "version"), "sha256": shaf(sh("which", "openssl"))}, {"name": "rcodesign", "version": sh(a.rcodesign, "--version"), "sha256": shaf(a.rcodesign)}]
na = lambda why: {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": why}
ok = all(c["met"] for c in vm["cases"])
ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-041", "created_utc": now(), "host": {"os": "Linux", "arch": "x86_64", "kernel": os.uname().release, "apple_build_execution": False},
      "source": {"repository": "DynacomSolutions/iNIX", "revision": rev, "dirty": False}, "tools": tools, "inputs": inputs, "commands": cmds,
      "outputs": [{"id": "results", "path": RES, "sha256": shaf(RES)}],
      "stages": {"source_inspection": na("no source inspected"), **{s: na("the lab bundles are inputs from their own rows") for s in ("compile", "link", "resource_processing")},
                 "packaging": {"status": "pass", "command_ids": ["artefacts-selftest", "artefacts-run"], "output_ids": ["results"]},
                 "signing": {"status": "pass", "command_ids": ["artefacts-run"], "output_ids": ["results"]},
                 "runtime": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "no Apple device (8.INIX-263); the simulator run on the macOS VM is recorded under oracles as reference only"},
                 "distribution": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "over-the-air installation 8.INIX-265, Apple tooling acceptance of device-signed IPAs 8.INIX-264"}},
      "oracles": [{"id": "vm-simulator-install", "role": "reference-only", "run_url": "https://github.com/DynacomSolutions/iNIX/actions/runs/" + str(vm["run"]["run_id"]), "workflow": ".github/workflows/install-sim.yml", "runner": "mac-vm-apple",
                 "xcode": {"version": vm["xcode"].split()[1], "build": vm["xcode"].split()[-1]}, "tools": [{"name": "xcrun simctl", "version": vm["xcode"]}, {"name": "codesign", "version": "macOS " + vm["host"]}], "outputs": [{"path": a.vm_results, "sha256": shaf(a.vm_results)}]}],
      "negative_tests": neg, "coverage": [],
      "conclusion": {"result": "partial", "statement": f"{len(res['variants'])} IPAs (development, ad hoc distribution and ad hoc signature for iOS and tvOS device, plus an iOS and a tvOS simulator IPA) are built on Linux with rcodesign and a throwaway identity and pass check.py, adhoc.py, suite.py and signlib.py; {len(res['negatives'])} broken IPAs are each rejected for the expected reason. On the macOS VM simulator, {sum(c['met'] for c in installed)} of {len(installed)} simulator IPAs install, launch and uninstall and {sum(c['met'] for c in refused)} of {len(refused)} device-signed IPAs are refused. Not shown: installation on a physical device, Apple's acceptance of a device-signed IPA, over-the-air installation; each has an owner row."}}
json.dump(ev, open(OUT, "w"), indent=1, ensure_ascii=False); open(OUT, "a").write("\n")
import jsonschema; jsonschema.Draft202012Validator(json.load(open("schemas/evidence-v1.schema.json"))).validate(ev)
print("schema ok", rev, len(neg), "negative tests")
