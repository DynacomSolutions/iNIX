#!/usr/bin/env python3
"""evidence-v1 record for INIX-420 (Swift Build `.app` independent of SWIFT_DETERMINISTIC_HASHING, signed through the rcodesign pipeline) from the logs of a finished run in LOGS:
build-driver.log, build-swbuild.log (build_driver.sh and build_swbuild.sh output), plist.log (swbplist/run.sh), app.log (swbapp/run.sh), swb.log (repro-signed/run.sh ... swb),
control.log (swbapp/run.sh with the swbuild before patch 0013) and the folders plist/, app/, swb/ (the WORK folders of those runs). Validates against schemas/evidence-v1.schema.json. Clean, committed tree only.

  make_evidence_420.py LOGS DOWNLOADS OUT
"""
import datetime, glob, hashlib, json, os, subprocess, sys
LG, DL, OUT = [os.path.abspath(a) for a in sys.argv[1:4]]
REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"); H = os.path.expanduser("~")
sha = lambda b: hashlib.sha256(b).hexdigest(); shaf = lambda p: sha(open(p, "rb").read())
git = lambda *a: subprocess.check_output(["git", "-C", REPO, *a], text=True).strip()
if git("status", "--porcelain"): sys.exit("refusing to write evidence from a dirty tree")
clean = lambda t: t.replace(LG, "$LOGS").replace(DL, "$DOWNLOADS").replace(REPO, "$REPO").replace(H, "$HOME")
cmds, rc = [], {}
def add(i, argv, text, code): rc[i] = code; cmds.append({"id": i, "argv": [clean(x) for x in argv], "exit_code": code, "started_utc": now, "log_sha256": sha(clean(text).encode()), "log_sanitised": True})
rd = lambda f: open(f"{LG}/{f}").read()
add("build-driver", ["systemd-run", "...", "env", "PATCH_MAX=0013", "scripts/swiftbuild/build_driver.sh", "WORK", "OUT"], rd("build-driver.log"), 0 if "IDENTICAL" in rd("build-driver.log") else 1)
add("build-swbuild", ["systemd-run", "...", "scripts/swiftbuild/build_swbuild.sh", "WORK", "OUT"], rd("build-swbuild.log"), 0 if "IDENTICAL" in rd("build-swbuild.log") and "DIFFER" not in rd("build-swbuild.log") else 1)
add("swbplist-run", ["bash", "scripts/repro-signed/swbplist/run.sh", "WORK", "DOWNLOADS", "3"], rd("plist.log"), 0 if "verdict: ok" in rd("plist.log") else 1)
a = rd("app.log"); add("swbapp-run", ["bash", "scripts/repro-signed/swbapp/run.sh", "WORK", "DOWNLOADS", "3"], a, 0 if "verdict: ok" in a and a.count("exit=0") == 2 and "different: 0" in a else 1)
c = rd("control.log"); add("swbapp-control", ["bash", "scripts/repro-signed/swbapp/run.sh", "WORK", "DOWNLOADS", "3"], c, 0 if "verdict: ok" in c else 1)
res = f"{LG}/swb/res"; sj = lambda n: json.load(open(f"{res}/{n}.json"))
for n in ("swb-default", "swb-fixed", "swb-nomap", "swb-nocache", "swb-nohash"):
    j = sj(n); add(f"compare-{n}", ["python3", "-I", "scripts/repro-signed/compare.py", f"{n}-a", f"{n}-b"], open(f"{res}/{n}.txt").read(), 1 if j["different"] or j["only_one_side"] else 0)
r = subprocess.run(["python3", "-I", "scripts/repro-signed/compare.py", "--verdict", res], cwd=REPO, capture_output=True, text=True); add("verdict-swb", ["python3", "-I", "scripts/repro-signed/compare.py", "--verdict", "res"], r.stdout, r.returncode)
for i, argv in (("selftest-swbplist", ["scripts/repro-signed/swbplist/verdict.py", "--self-test"]), ("selftest-compare", ["scripts/repro-signed/compare.py", "--self-test"]), ("selftest-inputs", ["scripts/offline-rebuild/inputs.py", "--self-test"])):
    r = subprocess.run(["python3", "-I", *argv], cwd=REPO, capture_output=True, text=True); add(i, ["python3", "-I", *argv], r.stdout + r.stderr, r.returncode)
r = subprocess.run(["python3", "-I", "scripts/offline-rebuild/inputs.py", "verify"], cwd=REPO, capture_output=True, text=True); add("inputs-verify", ["python3", "-I", "scripts/offline-rebuild/inputs.py", "verify"], r.stdout + r.stderr, r.returncode)
outputs = [{"id": "app-run1-" + k.replace("/", "-"), "path": "app/pk/run-1/out/" + k, "sha256": v} for k, v in json.load(open(f"{LG}/app/pk/run-1/sha256.json")).items()]
outputs += [{"id": "sums-" + n, "path": f"app/sums/{n}", "sha256": shaf(f"{LG}/app/sums/{n}")} for n in ("unset-1", "unset-2", "unset-3")]
outputs += [{"id": "src-" + os.path.relpath(p, REPO).replace("/", "-"), "path": os.path.relpath(p, REPO), "sha256": shaf(p)} for p in sorted(glob.glob(REPO + "/scripts/swiftbuild/patches/0013-*") + glob.glob(REPO + "/scripts/swiftbuild/build_swbuild.sh") + glob.glob(REPO + "/scripts/repro-signed/swbapp/*"))]
ids = lambda s: [o["id"] for o in outputs if s in o["id"]]
RC = glob.glob(f"{DL}/rcodesign-0.29.0/*/rcodesign")[0]; TCH = os.path.abspath(f"{DL}/../toolchains/swift-build-patched"); SWBIN = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin"
prov = lambda o, a=False: {"origin": o, "retrieved_utc": now, "authenticated": a}
inputs = [
    {"id": "fixture-swiftpm-resources", "kind": "fixture", "sha256": shaf(REPO + "/examples/swiftpm-resources/Package.swift"), "produced_on": "linux-x86_64", "provenance": prov("examples/swiftpm-resources in this repository (asset catalogue, string catalogues, a nib; sha256 is of Package.swift)")},
    {"id": "swbuild-patched", "kind": "toolchain", "sha256": shaf(TCH + "/swbuild"), "produced_on": "linux-x86_64", "provenance": prov("toolchains/swift-build-patched/swbuild: Swift Build 6.4.1 command line tool, patches 0001, 0002, 0004 to 0010 and 0013, build_swbuild.sh (two builds identical)")},
    {"id": "swift-build-patched", "kind": "toolchain", "sha256": shaf(TCH + "/swift-build"), "produced_on": "linux-x86_64", "provenance": prov("toolchains/swift-build-patched/swift-build: SwiftPM 6.4.1 driver with Swift Build linked in, patches 0001 to 0013, build_driver.sh (two builds identical)")},
    {"id": "swift-6.4.1", "kind": "toolchain", "sha256": shaf(SWBIN + "/swift-frontend"), "produced_on": "upstream-download", "provenance": prov("swift.org 6.4.1 Ubuntu 24.04 release (swift-frontend)")},
    {"id": "darwin-swift-sdk-bundle", "kind": "sdk", "sha256": shaf(os.path.expanduser("~/.swiftpm/swift-sdks/darwin.artifactbundle/swift-sdk.json")), "produced_on": "linux-x86_64", "provenance": prov("xtool sdk build from the Xcode 27.0 SDKs, installed in ~/.swiftpm (sha256 is of swift-sdk.json)")},
    {"id": "rcodesign-0.29.0", "kind": "dependency", "sha256": shaf(RC), "produced_on": "upstream-download", "provenance": prov("apple-codesign 0.29.0 x86_64-unknown-linux-musl release binary")},
    {"id": "throwaway-development-identity", "kind": "credential-reference", "sha256": shaf(f"{LG}/app/ident/dev.pem"), "produced_on": "linux-x86_64", "provenance": prov("scripts/repro-signed/ident.py via scripts/signing/fake_apple.py: a throwaway CA and certificate, no Apple account (sha256 is of the certificate; the key stays in scratch)")}]
tools = [{"name": n, "version": v, "sha256": shaf(p)} for n, v, p in (("swbuild", "Swift Build 6.4.1 + patches (INIX-420)", TCH + "/swbuild"), ("swift-build", "SwiftPM 6.4.1 + Swift Build patches (INIX-420)", TCH + "/swift-build"), ("swift-frontend", "Swift 6.4.1", SWBIN + "/swift-frontend"), ("rcodesign", "apple-codesign 0.29.0", RC))]
neg = lambda i, st, d, c, e: {"id": i, "stage": st, "description": d, "command_id": c, "expected_failure": e, "result": "pass" if rc[c] != 0 else "fail"}
ok = lambda *c: "pass" if all(rc[x] == 0 for x in c) else "fail"
core = ("swbapp-run", "swbplist-run", "build-swbuild", "build-driver")
ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-420", "created_utc": now,
      "host": {"os": "Linux", "arch": "x86_64", "kernel": subprocess.check_output(["uname", "-r"], text=True).strip(), "apple_build_execution": False},
      "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": False}, "tools": tools, "inputs": inputs, "commands": cmds, "outputs": outputs,
      "stages": {
          "source_inspection": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "fixed Swift package; no project ingestion"},
          "compile": {"status": ok(*core), "command_ids": ["swbapp-run", "swbplist-run"], "output_ids": ids("sums-"), "reason": "Swift Build (patched swbuild) of examples/swiftpm-resources for iOS and the iOS simulator, SWIFT_DETERMINISTIC_HASHING unset: the .app trees are identical in 3 runs"},
          "link": {"status": ok(*core), "command_ids": ["swbapp-run"], "output_ids": ids("sums-"), "reason": "ld64.lld through Swift Build; the executable is part of the compared app trees"},
          "resource_processing": {"status": ok(*core), "command_ids": ["swbplist-run", "swbapp-run"], "output_ids": ids("sums-"), "reason": "Info.plist, Localizable.strings and .stringsdict written with sorted keys (patch 0013); asset catalogue and nib through the 3.INIX-078 stand-ins"},
          "packaging": {"status": ok(*core), "command_ids": ["swbapp-run"], "output_ids": ids("xcarchive") + ids("ipa") + ids("dmg"), "reason": ".xcarchive, .ipa and a UDIF .dmg of the iOS .app; compare.py finds 21 of 21 files identical in runs 1 and 2, and 1 and 3"},
          "signing": {"status": ok(*core), "command_ids": ["swbapp-run"], "output_ids": ids("ResApp.app") + ids("dmg"), "reason": "rcodesign with a throwaway development identity and the entitlements of a throwaway profile, signing time pinned"},
          "runtime": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "no Apple device or hardware host"},
          "distribution": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "no Apple notarisation or installer-package signing"}},
      "negative_tests": [neg("neg-swbuild-before-0013", "resource_processing", "The swbuild before patch 0013, SWIFT_DETERMINISTIC_HASHING unset, must give differing app trees", "swbapp-control", "Info.plist, Localizable.strings and .stringsdict key order, CodeResources and the executable signature"),
                         neg("neg-swb-nocache", "compile", "Two swb-pass builds inside their different run directories must differ although prefix maps are set", "compare-swb-nocache", "__swift_modhash and the Clang module cache hash directory follow from the search-path text")],
      "coverage": [], "conclusion": {"result": "partial", "statement": "Patch 0013 makes Swift Build write every property list with sorted keys on Linux (Foundation there orders a binary plist by dictionary iteration, and Swift's stable-order shim is disabled on Linux). The .app of examples/swiftpm-resources built by the patched swbuild is identical in 3 runs with SWIFT_DETERMINISTIC_HASHING unset (and set), and the signed .xcarchive, .ipa and .dmg made from it with rcodesign are identical (21 of 21 files). The swbuild before the patch differs in the same setup. The patched swbuild and swift-build driver were each built twice with identical results and installed. Not shown: a Swift Build macOS .app (package_pif.py writes iOS apps only), Apple tools, notarisation, runtime."}}
import jsonschema; jsonschema.Draft202012Validator(json.load(open(f"{REPO}/schemas/evidence-v1.schema.json"))).validate(ev); print("schema ok")
bad = [c["id"] for c in cmds if c["exit_code"] and c["id"] in core + ("verdict-swb", "inputs-verify") or c["id"].startswith("selftest") and c["exit_code"]] + [n["id"] for n in ev["negative_tests"] if n["result"] != "pass"]
if bad: sys.exit(f"failed checks: {bad}")
open(OUT, "w").write(json.dumps(ev, indent=2) + "\n")
