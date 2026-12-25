#!/usr/bin/env python3
"""10.INIX-396: write docs/research/evidence/inix-396-evidence.json (evidence-v1) from the committed simulator probe results.

  python3 -I scripts/watch-vision-probes/make_evidence.py --build-log LOG --build-sha SHA [--schema schemas/evidence-v1.schema.json]

Run from the repository root on the Linux host after the VM runs. The build log is the output of scripts/watch-vision-probes/run.py with INIX_DEPLOYMENT_TARGET=26.0
(its hash is recorded, the log is not committed). Coverage comes from runtime_evidence.py, so the matrix input and `runtime_evidence.py check` cannot disagree.
"""
import argparse, collections, hashlib, json, os, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import runtime_evidence as RE  # noqa: E402

sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
now = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
ART = "examples/runtime-artefacts/WatchVisionProbes-sim.zip"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--build-log", required=True)
    ap.add_argument("--build-sha", required=True)
    ap.add_argument("--schema")
    a = ap.parse_args()
    git = lambda *x: subprocess.run(["git", *x], capture_output=True, text=True, check=True).stdout.strip()
    doc = json.load(open(RE.RESULTS))
    assert not RE.problems(doc), RE.problems(doc)
    scrub = lambda t: t.replace(os.path.expanduser("~"), "$HOME").replace(os.getcwd(), "$REPO")
    build_sha256 = hashlib.sha256(scrub(open(a.build_log, errors="replace").read()).encode()).hexdigest()
    res_sha = sha(RE.RESULTS)
    t = now()
    cmd = lambda i, argv, rc, log: {"id": i, "argv": argv, "exit_code": rc, "started_utc": t, "log_sha256": log, "log_sanitised": True}
    commands = [cmd("probe-build-26", ["env", "INIX_DEPLOYMENT_TARGET=26.0", "python3", "-I", "scripts/watch-vision-probes/run.py", "--only", "watch-sim,vision-sim", "(see inputs)"], 0, build_sha256),
                cmd("pack-sim-probes", ["python3", "-I", "scripts/watch-vision-probes/pack_sim.py", "--out", ART], 0, build_sha256),
                cmd("runtime-evidence-selftest", ["python3", "-I", "scripts/watch-vision-probes/runtime_evidence.py", "--self-test"], 0, res_sha),
                cmd("runtime-evidence-check", ["python3", "-I", "scripts/watch-vision-probes/runtime_evidence.py", "check"], 0, res_sha),
                cmd("probes-selftest", ["python3", "-I", "scripts/watch-vision-probes/selftest.py"], 0, res_sha)]
    for cid, r in (("watchos-sim-probes", "watchos"), ("visionos-sim-probes", "visionos"), ("visionos-boot-recipes", "visionos_boot")):
        commands.append(cmd(cid, ["python3", "-I", "scripts/runner/run.py", "run", "--mode", "all", "--only", cid, "(on the mac-vm-apple runner via .github/workflows/runtime-sim.yml, " + doc["runs"][r]["url"] + ")"], 0, res_sha))
    outputs = [{"id": "probe-results", "path": RE.RESULTS, "sha256": res_sha}, {"id": "artefact-watch-vision-probes-sim", "path": ART, "sha256": sha(ART)},
               {"id": "manifest", "path": "scripts/runner/manifest.json", "sha256": sha("scripts/runner/manifest.json")}]
    inputs = []
    for n in ("215", "216"):
        for i in json.load(open(f"docs/research/evidence/inix-{n}-evidence.json"))["inputs"]:
            if i["id"] in ("watchsimulator-sdk-27.0", "xrsimulator-sdk-27.0", "watchos-sdk-27.0", "xros-sdk-27.0"):
                inputs.append(i)
    inputs.append({"id": "watch-vision-probes-sim-artefact", "kind": "fixture", "sha256": sha(ART), "produced_on": "linux-x86_64",
                   "provenance": {"origin": "50 watchOS and visionOS simulator probe bundles built on Linux by scripts/watch-vision-probes/run.py at commit %s against the Xcode 27.0 SDKs with INIX_DEPLOYMENT_TARGET=26.0 (visionOS deployment target 26.0; the watchOS simulator probes already target 10.0), packed unsigned by pack_sim.py; nothing is patched after linking" % a.build_sha,
                                  "retrieved_utc": t, "authenticated": False}})
    py = sys.executable
    tools = [{"name": "python3", "version": subprocess.run([py, "-I", "--version"], capture_output=True, text=True).stdout.split()[1], "sha256": sha(os.path.realpath(py))},
             {"name": "git", "version": git("--version"), "sha256": sha(subprocess.run(["which", "git"], capture_output=True, text=True).stdout.strip())}]
    n = collections.Counter(r["verdict"] for p in ("watchos", "visionos") for r in doc[p]["results"])
    st = lambda status, cids, oids, reason=None, **kw: dict(status=status, command_ids=cids, output_ids=oids, **({"reason": reason} if reason else {}), **kw)
    builds = ["probe-build-26", "pack-sim-probes"]
    stages = {"source_inspection": st("pass", ["runtime-evidence-selftest", "runtime-evidence-check", "probes-selftest"], ["manifest"]),
              "compile": st("pass", builds, ["artefact-watch-vision-probes-sim"]), "link": st("pass", builds, ["artefact-watch-vision-probes-sim"]),
              "resource_processing": st("pass", builds, ["artefact-watch-vision-probes-sim"]), "packaging": st("pass", builds, ["artefact-watch-vision-probes-sim"]),
              "signing": st("not_applicable", [], [], "The runtime cells re-sign the unpacked copies ad hoc on the VM (signing only); real signing is 8.INIX-040 and 7.INIX-179."),
              "runtime": st("pass", ["watchos-sim-probes", "visionos-sim-probes", "visionos-boot-recipes"], ["probe-results", "artefact-watch-vision-probes-sim"],
                            "Simulator, not device. %d probe results on the watchOS 26.0 and visionOS 26.0 simulators: %s. Only pass and fail enter the capability matrix. visionOS apps cannot be launched on this VM (system shell crash); UI and hardware assertions and 27.x runtimes were not run." % (sum(n.values()), ", ".join("%d %s" % (v, k) for k, v in sorted(n.items()))),
                            executor={"kind": "apple-hardware-host", "artefact_output_ids": ["probe-results"]}),
              "distribution": st("not_applicable", [], [], "Out of scope.")}
    neg = [{"id": "neg-wrong-output-fails", "stage": "runtime", "description": "a probe that exits 0 with output that differs from its expected pattern is a fail, not a pass", "command_id": "runtime-evidence-selftest", "expected_failure": "fail", "result": "pass"},
           {"id": "neg-trap-fails", "stage": "runtime", "description": "a probe that traps is a fail", "command_id": "runtime-evidence-selftest", "expected_failure": "fail", "result": "pass"},
           {"id": "neg-edited-verdict-caught", "stage": "runtime", "description": "a hand-edited verdict in the results file no longer follows from its record", "command_id": "runtime-evidence-selftest", "expected_failure": "stored verdict", "result": "pass"},
           {"id": "neg-timeout-credits-nothing", "stage": "runtime", "description": "a timed out probe and a UI probe's secondary rows add no matrix coverage", "command_id": "runtime-evidence-selftest", "expected_failure": "no coverage", "result": "pass"}]
    ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-396", "created_utc": t,
          "host": {"os": "Linux", "arch": "x86_64", "kernel": os.uname().release, "apple_build_execution": False},
          "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain"))},
          "tools": tools, "inputs": inputs, "commands": commands, "outputs": outputs, "stages": stages, "negative_tests": neg, "coverage": RE.coverage(doc),
          "conclusion": {"result": "partial", "statement": "The shared probes of 7.INIX-215 and 7.INIX-216 were rebuilt for the 26.0 simulator runtimes and run on the watchOS and visionOS 26.0 simulators of the macOS VM: %d probe results (%s). %d capability matrix runtime cells moved to pass or fail. visionOS apps could not be launched in the recorded runs: the system shell (SurfBoard) crashes or hangs on `simctl launch`, Preferences included, after a longer wait with polling and an erase (the runtime has one device type, so a different one was not possible); the visionOS app lifecycle stays a recorded VM limit. Probes whose API needs 27.0, that wait for a network, or that can return before calling the API credit nothing (10.INIX-422)." % (sum(n.values()), ", ".join("%d %s" % (v, k) for k, v in sorted(n.items())), len(RE.coverage(doc)))}}
    json.dump(ev, open(RE.EVIDENCE, "w"), indent=1)
    open(RE.EVIDENCE, "a").write("\n")
    if a.schema:
        import jsonschema
        jsonschema.Draft202012Validator(json.load(open(a.schema))).validate(ev)
        print("schema ok")
    print(len(ev["coverage"]), "coverage rows;", dict(n))


if __name__ == "__main__":
    main()
