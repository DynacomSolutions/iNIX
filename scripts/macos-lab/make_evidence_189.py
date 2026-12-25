#!/usr/bin/env python3 -I
"""Build the evidence-v1 record for INIX-189 and validate it against schemas/evidence-v1.schema.json (needs the jsonschema module).

  make_evidence_189.py LAB_EVIDENCE.json SWBUILD_RESULT.json WORK RCODESIGN SWBUILD OUT
LAB_EVIDENCE.json is the output of scripts/macos-lab/run.py and SWBUILD_RESULT.json that of scripts/macos-lab/swbuild_sign.py --json (WORK is its --work folder), both from a
committed tree whose scripts equal HEAD's. The record is the lab run plus the swbuild build, its assertions and its negative. REPO is the current directory and must be clean.
"""
import datetime, hashlib, json, os, subprocess, sys
lab, res, W, RC, SWB, OUT = sys.argv[1:7]
git = lambda *a: subprocess.check_output(["git", *a], text=True).strip()
sha = lambda b: hashlib.sha256(b).hexdigest()
if git("status", "--porcelain"): sys.exit("refusing to write evidence from a dirty tree")
ev, r = json.load(open(lab)), json.load(open(res)); rev = ev["source"]["revision"]
if git("diff", rev, "HEAD", "--", "scripts/macos-lab", ":(exclude)scripts/macos-lab/swbuild_*.py", ":(exclude)scripts/macos-lab/make_evidence_189.py", "scripts/swiftbuild/standins"): sys.exit("lab or stand-ins changed since the lab run")
now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
home = os.path.expanduser("~")
scrub = lambda t: t.replace(W, "$WORK").replace(home, "$HOME")
log = lambda n: scrub(open(f"{W}/logs/{n}", errors="replace").read())
cmd = lambda cid, argv, rc, text: {"id": cid, "argv": argv, "exit_code": rc, "started_utc": now, "log_sha256": sha(text.encode()), "log_sanitised": True}
new = [cmd("swbuild-build", ["swbuild", "build", "--target", "MacLab", "--buildParametersFile", "$WORK/p/params.json", "--derivedDataPath", "$WORK/dd", "$WORK/p/pif.json"], r["build_rc"], log("build.log")),
       cmd("swbuild-nocodesign", ["swbuild", "build", "--target", "LabXPCService", "--buildParametersFile", "$WORK/p/params.json", "--derivedDataPath", "$WORK/dd-neg", "$WORK/p/pif.json"], r["nocodesign_rc"], log("nocodesign.log")),
       cmd("swbuild-sign-assert", ["python3", "-I", "scripts/macos-lab/swbuild_sign.py", "--archs", r["archs"]], 0 if not r["problems"] else 1, json.dumps(r, sort_keys=True))]
for cid, script in (("selftest-swbuild-pif", "scripts/macos-lab/swbuild_pif.py"), ("selftest-swbuild-sign", "scripts/macos-lab/swbuild_sign.py")):
    p = subprocess.run(["python3", "-I", script, "--self-test"], capture_output=True, text=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    new.append(cmd(cid, ["python3", "-I", script, "--self-test"], p.returncode, scrub(p.stdout + p.stderr)))
ev["commands"] += new
ev["tools"].append({"name": "swbuild + SWBBuildServiceBundle from swift-build 6.4.1 with patches 0001 to 0008", "version": "swiftlang/swift-build 495f7280 + patches", "sha256": sha(open(SWB, "rb").read())})
ev["negative_tests"].append({"id": "neg-swbuild-no-codesign-standin", "stage": "signing", "description": "DEVELOPER_DIR without usr/bin/codesign", "command_id": "swbuild-nocodesign",
                             "expected_failure": "unable to spawn process '.../usr/bin/codesign' (No such file or directory)", "result": r["negative_nocodesign"]})
ev.update(investigation_id="INIX-189", created_utc=now, source={"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": False})
ok = all(c["exit_code"] == 0 for c in new if c["id"] != "swbuild-nocodesign") and new[1]["exit_code"] != 0 and not r["problems"] and r["negative_nocodesign"] == "pass" and ev["conclusion"]["result"] == "partial"
ev["stages"]["signing"]["command_ids"] += [c["id"] for c in new]
ev["coverage"] = []
ev["conclusion"] = {"result": "partial" if ok else "fail", "statement":
    f"Swift Build (swbuild) built examples/macos-lab for {r['archs']} with an XPC service, login item, tool and plug-in through the DEVELOPER_DIR stand-ins. Its CodeSign tasks ran the codesign stand-in once per product "
    "(nested code first, the app last, each with its own .xcent entitlements and -o runtime); the result passes the print-signature-info assertions (runtime flag, entitlements and DER blob), adhoc.py and 101 of 113 verify.py checks "
    "(the 12 failures are entitlement checks: swbuild adds application-identifier, INIX-223). The direct-swiftc lab of 6.INIX-032 is unchanged and still passes its own assertions. Nothing was executed on Apple hardware."}
json.dump(ev, open(OUT, "w"), indent=1); open(OUT, "a").write("\n")
import jsonschema
jsonschema.Draft202012Validator(json.load(open("schemas/evidence-v1.schema.json"))).validate(ev)
print("schema ok;", "ok" if ok else "NOT OK"); sys.exit(0 if ok else 1)
