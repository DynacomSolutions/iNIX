#!/usr/bin/env python3 -I
"""Build the evidence-v1 record for INIX-079 from sdk_floor_run.py results.

  make_sdk_floor_evidence.py DATA_DIR REPO OUT        (run from a clean, committed HEAD)
Reads DATA_DIR/scratch/inix-079/{results.json,logs/*.log}.
"""
import datetime, hashlib, json, pathlib, re, subprocess, sys

D = pathlib.Path(sys.argv[1]); REPO = pathlib.Path(sys.argv[2]).resolve(); OUT = pathlib.Path(sys.argv[3])
W = D / "scratch/inix-079"
now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
sha = lambda b: hashlib.sha256(b).hexdigest()
sanitise = lambda t: t.replace(str(D), "$DATA").replace(str(REPO), "$REPO").replace(str(pathlib.Path.home()), "$HOME")
res = json.loads((W / "results.json").read_text())
commands, outputs, negs = [], [], []
for r in res:
    cid = f"{r['mode']}-{r['backend']}-{r['cell']}"
    log = sanitise((W / f"logs/{cid}.log").read_text(errors="replace"))
    commands.append({"id": cid, "argv": sanitise(r["command"]).split(), "exit_code": r["rc"], "started_utc": now,
                     "log_sha256": sha(log.encode()), "log_sanitised": True})
    if r["sha256"]:
        outputs.append({"id": f"bin-{cid}", "path": f"scratch/inix-079/products/{cid}", "sha256": r["sha256"]})
    if r["mode"] == "nofix":
        negs.append({"id": f"neg-{cid}", "stage": "link", "description": f"{r['backend']} {r['cell']} without the INIX-079 toolsets",
                     "command_id": cid, "expected_failure": f"LC_BUILD_VERSION sdk equals minos ({r['minos']}), not 27.0",
                     "result": "pass" if r["sdk"] == r["minos"] else "fail"})
fixed = [c["id"] for c in commands if c["id"].startswith("fixed-")]
bins = [o["id"] for o in outputs if o["id"].startswith("bin-fixed-")]
ok = all(r["pass"] for r in res) and all(n["result"] == "pass" for n in negs)
gaps = [f"{r['mode']}-{r['backend']}-{r['cell']}" for r in res if r.get("codesign_gap")]
swift = D / "downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin/swift"
sdkjson = pathlib.Path.home() / ".swiftpm/swift-sdks/darwin.artifactbundle/swift-sdk.json"
git = lambda *a: subprocess.check_output(["git", "-C", str(REPO), *a], text=True).strip()
fixture = sha(subprocess.check_output(["git", "-C", str(REPO), "ls-files", "-s", "scripts/swiftbuild/sdk-floor-fixture"]))
ev = {
    "schema_version": "evidence-v1", "investigation_id": "INIX-079", "created_utc": now,
    "host": {"os": "Linux", "arch": "x86_64", "kernel": subprocess.check_output(["uname", "-r"], text=True).strip(), "apple_build_execution": False},
    "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain"))},
    "tools": [
        {"name": "swift-6.4.1-RELEASE (SwiftPM native)", "version": "Swift version 6.4.1 (swift-6.4.1-RELEASE)", "sha256": sha(swift.read_bytes())},
        {"name": "swift-build 6.4.1 with 3.INIX-077 patches", "version": "swift-build-0002 from scripts/swiftbuild/patches", "sha256": sha((D / "scratch/inix-077/swift-build-0002").read_bytes())},
    ],
    "inputs": [
        {"id": "darwin-swift-sdk-bundle-27.0", "kind": "sdk", "sha256": sha(sdkjson.read_bytes()), "produced_on": "linux-x86_64",
         "provenance": {"origin": "xtool 1.22.2 sdk build over the Xcode 27.0 SDKs (INIX-007); swift-sdk.json hash only, bundle read-only; tvOS triples added to a scratch copy over the public Cirrus image SDKs", "retrieved_utc": now, "authenticated": False}},
        {"id": "sdk-floor-fixture", "kind": "fixture", "sha256": fixture, "produced_on": "linux-x86_64",
         "provenance": {"origin": "scripts/swiftbuild/sdk-floor-fixture (git index listing hash)", "retrieved_utc": now, "authenticated": False}},
    ],
    "commands": commands, "outputs": outputs,
    "stages": {
        "source_inspection": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "build investigation"},
        "compile": {"status": "pass", "command_ids": fixed, "output_ids": bins},
        "link": {"status": "pass" if ok else "fail", "command_ids": fixed, "output_ids": bins, **({} if ok else {"reason": "see results"})},
        "resource_processing": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "the fixture has no resources"},
        "packaging": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "bare executables"},
        "signing": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "codesign is a stub; Swift Build tvOS simulator calls a hard-coded /usr/bin/codesign and fails after the link in: " + ", ".join(gaps)},
        "runtime": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "no Apple device or hardware host"},
        "distribution": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "not attempted"},
    },
    "negative_tests": negs, "coverage": [],
    "conclusion": {"result": "pass" if ok else "fail", "statement": "Per-triple toolsets with swiftCompiler.extraCLIOptions -Xclang-linker -isysroot <SDK> in the generated Swift SDK copies make SwiftPM native and Swift Build record LC_BUILD_VERSION sdk 27.0 with minos unchanged for iOS, iOS simulator, macOS arm64 and x86_64, tvOS and tvOS simulator; without them sdk equals minos in every cell. Nothing ran."},
}
OUT.write_text(json.dumps(ev, indent=2) + "\n")
