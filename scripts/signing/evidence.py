#!/usr/bin/env python3
"""Generate docs/research/evidence/inix-039-evidence.json from the committed HEAD (INIX-039). Refuses a dirty tree.

  python3 -I scripts/signing/evidence.py [--rcodesign BINARY] [--out FILE]
Runs the offline self-test (optionally with rcodesign 0.29.0 as a cross-check) and turns each observed rejection into a negative test.
"""
import argparse, datetime, hashlib, json, os, re, subprocess, sys

a = argparse.ArgumentParser(); a.add_argument("--rcodesign"); a.add_argument("--out", default="docs/research/evidence/inix-039-evidence.json"); a = a.parse_args()
dirty = subprocess.run(["git", "status", "--porcelain", "--", ".", f":!{a.out}"], capture_output=True, text=True).stdout.strip()
if dirty: sys.exit("working tree is dirty; commit first:\n" + dirty)
sh = lambda *c: subprocess.run(c, capture_output=True, text=True).stdout.strip()
sha = lambda b: hashlib.sha256(b).hexdigest(); shaf = lambda p: sha(open(os.path.realpath(p), "rb").read())
now = lambda: datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
rev = sh("git", "rev-parse", "HEAD"); t = now()
env = {**os.environ, **({"RCODESIGN": a.rcodesign} if a.rcodesign else {})}
p = subprocess.run(["python3", "-I", "scripts/signing/selftest.py"], capture_output=True, text=True, env=env)
log = p.stdout + p.stderr; assert p.returncode == 0, log[-800:] and "selftest failed:\n" + log[-800:]
cmd = {"id": "selftest", "argv": ["python3", "-I", "scripts/signing/selftest.py"], "exit_code": 0, "started_utc": t, "log_sha256": sha(log.encode()), "log_sanitised": True}
neg = [{"id": "neg-" + re.sub(r"\W+", "-", l.lower()).strip("-"), "stage": "signing", "description": f"checker rejects: {l}", "command_id": "selftest", "expected_failure": w.strip(), "result": "pass"}
       for l, w in re.findall(r"^  rejected: (.+?)(?: -> (.*))?$", log, re.M) if w]
assert len(neg) >= 12, neg
tools = [{"name": "python3", "version": sh("python3", "-V"), "sha256": shaf("/usr/bin/python3")}, {"name": "openssl", "version": sh("openssl", "version"), "sha256": shaf(sh("which", "openssl"))}]
inputs = []
if a.rcodesign:
    tools.append({"name": "rcodesign", "version": sh(a.rcodesign, "--version"), "sha256": shaf(a.rcodesign)})
    assert "rcodesign analyze-certificate agrees" in log
ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-039", "created_utc": t,
      "host": {"os": "Linux", "arch": "x86_64", "kernel": os.uname().release, "apple_build_execution": False},
      "source": {"repository": "DynacomSolutions/iNIX", "revision": rev, "dirty": False}, "tools": tools, "inputs": inputs, "commands": [cmd], "outputs": [],
      "stages": {"source_inspection": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "OID and entitlement tables are cited by URL in the research note, not hashed"},
                 **{s: {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "no code built or packaged by this row"} for s in ("compile", "link", "resource_processing", "packaging")},
                 "signing": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "identity import, profile CMS decoding and matching only; code signing and verification is INIX-040"},
                 "runtime": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "no device"},
                 "distribution": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "real issuance, device registration and profile download need an Apple account (INIX-132)"}},
      "negative_tests": neg, "coverage": [],
      "conclusion": {"result": "partial", "statement": "Offline on Linux with throwaway test material: PKCS#12 import (AES and legacy 3DES), Apple-profile certificate chain, CMS profile decode and verify, expiry, team, certificate-in-profile, bundle-id wildcard, device UDID and entitlement-to-capability checks all work and every negative case is rejected. Not shown: any real Apple certificate, profile or API call; whether real Apple profiles and certificates behave identically; code signing (INIX-040)."}}
os.makedirs(os.path.dirname(a.out), exist_ok=True); json.dump(ev, open(a.out, "w"), indent=1, ensure_ascii=False); open(a.out, "a").write("\n")
import jsonschema; jsonschema.validate(ev, json.load(open("schemas/evidence-v1.schema.json")))
print("valid", rev, len(neg), "negative tests")
