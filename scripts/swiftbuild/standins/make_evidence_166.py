#!/usr/bin/env python3 -I
"""Build the evidence-v1 record for INIX-166 and validate it against schemas/evidence-v1.schema.json (needs the jsonschema module).

  make_evidence_166.py LAB_EVIDENCE.json RCODESIGN OUT
LAB_EVIDENCE.json is the output of scripts/macos-lab/run.py (the lab now signs through the codesign stand-in) from a committed tree whose stand-in and lab scripts equal
HEAD's. The record is that run plus the stand-in self-tests run here (the options self-test with the real rcodesign). REPO is the current directory and must be clean.
"""
import datetime, hashlib, json, os, subprocess, sys
lab, RC, OUT = sys.argv[1:4]
git = lambda *a: subprocess.check_output(["git", *a], text=True).strip()
if git("status", "--porcelain"): sys.exit("refusing to write evidence from a dirty tree")
ev = json.load(open(lab)); rev = ev["source"]["revision"]
if git("diff", rev, "HEAD", "--", "scripts/swiftbuild/standins/codesign.py", "scripts/swiftbuild/standins/codesign_assert.py", "scripts/macos-lab"): sys.exit("stand-in or lab changed since the lab run")
now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
home = os.path.expanduser("~")
new = []
for cid, script, env in (("selftest-standins", "scripts/swiftbuild/standins/selftest.py", {}), ("selftest-codesign-options-offline", "scripts/swiftbuild/standins/selftest166.py", {}),
                         ("selftest-codesign-options-rcodesign", "scripts/swiftbuild/standins/selftest166.py", {"INIX_RCODESIGN": RC})):
    r = subprocess.run(["python3", "-I", script], capture_output=True, text=True, env={**os.environ, **env, "PYTHONDONTWRITEBYTECODE": "1"})
    log = (r.stdout + r.stderr).replace(home, "$HOME")
    new.append({"id": cid, "argv": ["python3", "-I", script], "exit_code": r.returncode, "started_utc": now, "log_sha256": hashlib.sha256(log.encode()).hexdigest(), "log_sanitised": True})
ev["commands"] += new
ev.update(investigation_id="INIX-166", created_utc=now, source={"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": False})
ok = all(c["exit_code"] == 0 for c in new) and ev["conclusion"]["result"] == "partial"
ev["stages"]["signing"]["command_ids"] += [c["id"] for c in new]
ev["coverage"] = []
ev["conclusion"] = {"result": "partial" if ok else "fail", "statement":
    "The 3.INIX-078 codesign stand-in maps --options runtime to the hardened-runtime flag, honours per-path --entitlements (nested code first, bundle paths shallow), --timestamp=none, --force, "
    "--generate-entitlement-der and --identifier, and fails on unknown options, other --options values, a missing entitlements file and a bundle identifier that differs from CFBundleIdentifier. "
    "The macOS lab (6.INIX-032) now signs through it and passes rcodesign print-signature-info assertions: runtime flag, own entitlements and DER entitlements on the app and each nested bundle; "
    "a bundle signed without runtime is rejected. Nothing was executed on Apple hardware."}
json.dump(ev, open(OUT, "w"), indent=1); open(OUT, "a").write("\n")
import jsonschema
jsonschema.Draft202012Validator(json.load(open("schemas/evidence-v1.schema.json"))).validate(ev)
print("schema ok;", "ok" if ok else "NOT OK"); sys.exit(0 if ok else 1)
