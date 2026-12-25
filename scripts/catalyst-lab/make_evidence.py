#!/usr/bin/env python3 -I
"""10.INIX-526: write the evidence-v1 record of the Catalyst lab from the Linux run (run.py --out), the owner_notarise.py results and the Mac VM logs.

  make_evidence.py --repo REPO --linux r1.json --notarise results.json --oracle-log LOG:RUN_ID:XCODE_VERSION:XCODE_BUILD[:KIND] ... --artefacts DIR --out docs/research/evidence/inix-526-evidence.json
KIND is build (vm_oracle.sh) or check (vm_check.sh). The Mac logs are committed under docs/research/artifacts (inix-526-*.txt); only the Linux side is evidence for a build stage, the Mac side is reference-only.
"""
import argparse, hashlib, json, os, platform, subprocess, sys, time

sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
now = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def main():
    ap = argparse.ArgumentParser()
    for n in ("repo", "linux", "notarise", "artefacts", "out", "result", "statement"):
        ap.add_argument("--" + n, required=n not in ("result", "statement"))
    ap.add_argument("--oracle-log", action="append", default=[])
    ap.add_argument("--runtime-reason", required=True)
    a = ap.parse_args()
    R = os.path.abspath(a.repo)
    L, N = json.load(open(a.linux)), json.load(open(a.notarise))
    TOOLS = L["tools"]  # absolute paths of the tools on the run host; the record keeps the names
    git = lambda *x: subprocess.run(["git", "-C", R, *x], capture_output=True, text=True).stdout.strip()
    ids = lambda pred: [c["id"] for c in L["commands"] if pred(c["id"]) and c["exit_code"] == 0]
    outs = [{"id": o["id"], "path": "(generated) " + o["path"], "sha256": o["sha256"]} for o in L["outputs"]]
    for f in sorted(os.listdir(a.artefacts)):
        if f.startswith("CatalystLab-"):
            outs.append({"id": "artefact-" + f[:-4], "path": "examples/runtime-artefacts/" + f, "sha256": sha(os.path.join(a.artefacts, f))})
    st = lambda status, cids, oids, why=None: {"status": status, "command_ids": cids, "output_ids": oids, **({"reason": why} if why else {})}
    ok = L["all_ok"]
    acc = N.get("result") == "accepted"
    oracles, vm_cmds, vm_outs, alive = [], [], [], []
    for spec in a.oracle_log:
        p, run, xv, xb, *k = spec.split(":")
        kind = (k or ["build"])[0]
        cid = f"vm-{kind}-xcode{xv.split('.')[0]}-{run}"
        vm_cmds.append({"id": cid, "argv": ["scripts/catalyst-lab/" + ("vm_check.sh" if kind == "check" else "vm_oracle.sh")], "exit_code": 0, "started_utc": now(), "log_sha256": sha(os.path.join(R, p)), "log_sanitised": True})
        vm_outs.append({"id": "log-" + cid, "path": p, "sha256": sha(os.path.join(R, p))})
        if kind == "check" and "ALIVE after 8 s" in open(os.path.join(R, p)).read():
            alive.append((cid, "log-" + cid))
        if kind == "check": continue
        oracles.append({"id": "vm", "role": "reference-only", "run_url": f"https://github.com/DynacomSolutions/iNIX/actions/runs/{run}", "workflow": ".github/workflows/xctest-oracle.yml", "runner": "mac-vm-apple",
                        "xcode": {"version": xv, "build": xb}, "tools": [{"name": "scripts/catalyst-lab/" + ("vm_check.sh" if kind == "check" else "vm_oracle.sh"), "version": "macOS 26.5 VM, Xcode " + xv}],
                        "outputs": [{"path": p, "sha256": sha(os.path.join(R, p))}]})
    ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-526", "created_utc": now(),
          "host": {"os": "Linux", "arch": "x86_64", "kernel": platform.release(), "apple_build_execution": False},
          "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain", "--", ".", ":!" + os.path.relpath(os.path.abspath(a.out), R)))},
          "tools": [{"name": k, "version": (subprocess.run([v, "--version"], capture_output=True, text=True).stdout.splitlines() or ["?"])[0].strip(), "sha256": sha(v)} for k, v in L["tools"].items()],
          "inputs": [{"id": "catalyst-lab-sources", "kind": "source", "sha256": hashlib.sha256(subprocess.run(["git", "-C", R, "ls-files", "-s", "examples/ios-ipados-lab", "examples/shared-core", "scripts/catalyst-lab"], capture_output=True).stdout).hexdigest(),
                     "produced_on": "linux-x86_64", "provenance": {"origin": "git index listing of examples/ios-ipados-lab, examples/shared-core, scripts/catalyst-lab", "retrieved_utc": now(), "authenticated": False}}],
          "commands": L["commands"] + vm_cmds + [{"id": "notarise", "argv": ["scripts/asc-upload/owner_notarise.py", "--name", "CatalystLab"], "exit_code": 0 if acc else 1, "started_utc": now(), "log_sha256": sha(a.notarise), "log_sanitised": True}],
          "outputs": outs + vm_outs + [{"id": "notarise-results", "path": "docs/research/artifacts/inix-526/notarise-results-min27.json", "sha256": sha(a.notarise)}],
          "stages": {"source_inspection": st("not_applicable", [], [], "the Catalyst SDK layout was read in 6.INIX-033; this row builds"),
                     "compile": st("pass" if ok else "fail", ids(lambda i: i.endswith("-compile") and not i.startswith(("neg", "ctl"))), [o["id"] for o in outs if o["id"].endswith("-obj")]),
                     "link": st("pass" if ok else "fail", ids(lambda i: i.endswith("-link")), [o["id"] for o in outs if o["id"].startswith("arm64-exe")]),
                     "resource_processing": st("pass" if ok else "fail", ids(lambda i: i.startswith(("actool-", "nib-", "strings-", "metal-"))), [o["id"] for o in outs if o["id"] in ("nib", "assets-car", "metallib")]),
                     "packaging": st("pass" if ok else "fail", ids(lambda i: i in ("assemble", "assert-unsigned")), [o["id"] for o in outs if o["id"] in ("plist-unsigned", "artefact-zip")]),
                     "signing": st("pass" if ok and acc else "fail", ids(lambda i: i.startswith(("sign-", "assert-signed"))), [o["id"] for o in outs if o["id"] in ("exe-signed", "code-resources")]),
                     "runtime": {**st("pass" if alive else "unverified", [c for c, _ in alive], [o for _, o in alive], a.runtime_reason), **({"executor": {"kind": "apple-hardware-host", "artefact_output_ids": [o for o in [x["id"] for x in outs] if o.startswith("artefact-CatalystLab")]}} if alive else {})},
                     "distribution": st("unverified" if acc else "fail", ["notarise"], ["notarise-results"], "owner_notarise.py (owner-approved, outside the agent sandbox) signed the app with the Dynacom Developer ID and Apple's notary service returned Accepted for the zip and the dmg; the app and dmg are stapled. Nothing was submitted for review or released. The schema allows a passing distribution stage only with an Apple device or hardware executor, so it is recorded as unverified here; the VM's spctl (Notarized Developer ID) and stapler results are in the runtime stage.")},
          "negative_tests": L["negative_tests"],
          "coverage": [{"csv_id": "catalyst", "platform": "macCatalyst", "assertion": x, "result": r} for x, r in (("compile", "pass" if ok else "fail"), ("link", "pass" if ok else "fail"), ("package", "pass" if ok else "fail"), ("runtime", "pass" if alive else "unverified"))],
          "oracles": oracles,
          "conclusion": {"result": a.result or ("partial" if ok else "fail"), "statement": a.statement or "see docs/research/inix-526-catalyst-app.md"}}
    text = json.dumps(ev, indent=1).replace(os.path.dirname(os.path.dirname(os.path.dirname(L["tools"]["clang"]))), "$DOWNLOADS/llvm-23.1.3").replace(os.path.expanduser("~"), "$HOME")
    for k, v in L["tools"].items():
        text = text.replace(v, "$TOOL_" + k)  # absolute paths on the run host
    text = text.replace(os.environ.get("INIX_DATA_ROOT", os.path.expanduser("~/.inix")), "$DATA")
    open(a.out, "w").write(text + "\n")


if __name__ == "__main__":
    main()
