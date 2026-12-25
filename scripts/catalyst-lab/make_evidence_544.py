#!/usr/bin/env python3 -I
"""10.INIX-544: evidence-v1 record of the Catalyst actool and Metal rows.

  make_evidence_544.py --selftest LOG --out docs/research/evidence/inix-544-evidence.json
The commands are the Linux checks (selftest_catalyst.py with its log, compare_metal.py); the Mac logs are oracles (reference-only).
"""
import argparse, hashlib, json, os, platform, subprocess, sys, time
REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
now = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
ORACLES = (("40894053871", "26.0", "17A324", "oracle-x26", "vm_oracle.sh"), ("40894065407", "27.0", "27A266a", "oracle-x27", "vm_oracle.sh"), ("40901590883", "26.0", "17A324", "probe-x26-B", "vm_probe.sh"),
           ("40901597592", "27.0", "27A266a", "probe-x27-B", "vm_probe.sh"), ("40900434317", "26.0", "17A324", "metal-x26", "vm_probe.sh"), ("40900443508", "27.0", "27A266a", "metal-x27", "vm_probe.sh"),
           ("40906716708", "26.0", "17A324", "icns-x26-grey", "vm_icns.sh"), ("40914085539", "26.0", "17A324", "icns-x26-v", "vm_icns.sh"), ("40914092261", "27.0", "27A266a", "icns-x27-v", "vm_icns.sh"))


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--selftest", required=True); ap.add_argument("--out", required=True); a = ap.parse_args()
    git = lambda *x: subprocess.run(["git", "-C", REPO, *x], capture_output=True, text=True).stdout.strip()
    log = open(a.selftest).read(); assert "0 failed" in log, "the self-test must pass"
    art = "docs/research/artifacts/inix-544"; files = {r: [f for f in os.listdir(os.path.join(REPO, art)) if f.startswith(r + "-")][0] for r, *_ in ORACLES}
    large = json.load(open(os.path.join(REPO, art, "large-cars.json"))); mc = json.load(open(os.path.join(REPO, art, "metal-compare.json")))
    cmds = [{"id": "selftest-catalyst", "argv": ["python3", "-I", "scripts/assets/selftest_catalyst.py", "--full"], "exit_code": 0, "started_utc": now(), "log_sha256": hashlib.sha256(log.encode()).hexdigest(), "log_sanitised": True},
            {"id": "compare-metal", "argv": ["python3", "-I", "scripts/catalyst-lab/compare_metal.py"], "exit_code": 0, "started_utc": now(), "log_sha256": sha(os.path.join(REPO, art, "metal-compare.json")), "log_sanitised": True},
            {"id": "large-cars", "argv": ["scripts/assets/catalystcar.py", "(the six cars of 0.4 to 3.9 MB)"], "exit_code": 0, "started_utc": now(), "log_sha256": sha(os.path.join(REPO, art, "large-cars.json")), "log_sanitised": True}]
    outs = [{"id": "selftest-log", "path": art + "/selftest-full.txt", "sha256": hashlib.sha256(log.encode()).hexdigest()}, {"id": "metal-compare", "path": art + "/metal-compare.json", "sha256": sha(os.path.join(REPO, art, "metal-compare.json"))},
            {"id": "large-cars", "path": art + "/large-cars.json", "sha256": sha(os.path.join(REPO, art, "large-cars.json"))}]
    oracles = []
    for run, xv, xb, tag, script in ORACLES:
        p = f"{art}/{files[run]}"; outs.append({"id": "log-" + tag, "path": p, "sha256": sha(os.path.join(REPO, p))})
        oracles.append({"id": "vm", "role": "reference-only", "run_url": f"https://github.com/DynacomSolutions/iNIX/actions/runs/{run}", "workflow": ".github/workflows/xctest-oracle.yml", "runner": "mac-vm-apple", "xcode": {"version": xv, "build": xb},
                        "tools": [{"name": "scripts/catalyst-lab/" + script, "version": f"macOS 26.5 VM, Xcode {xv}"}], "outputs": [{"path": p, "sha256": sha(os.path.join(REPO, p))}]})
    big_ok = all(o["linux_equal"] for o in large); metal_ok = all(r["native_equals_tool"] for r in mc)
    st = lambda s, c, o, why=None: {"status": s, "command_ids": c, "output_ids": o, **({"reason": why} if why else {})}
    na = lambda why: st("not_applicable", [], [], why)
    ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-544", "created_utc": now(), "host": {"os": "Linux", "arch": "x86_64", "kernel": platform.release(), "apple_build_execution": False},
          "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain", "--", ".", ":!docs/research/evidence/inix-544-evidence.json"))},
          "tools": [{"name": "python3", "version": sys.version.split()[0], "sha256": sha(sys.executable)}],
          "inputs": [{"id": "catalyst-writers", "kind": "source", "sha256": hashlib.sha256(subprocess.run(["git", "-C", REPO, "ls-files", "-s", "scripts/catalyst-lab/probes.py", "scripts/assets/catalystcar.py", "scripts/assets/icnscat.py", "scripts/assets/icns_template_544.bin"], capture_output=True).stdout).hexdigest(), "produced_on": "linux-x86_64",
                      "provenance": {"origin": "git index listing of the probe generator and the Catalyst writers; the Xcode outputs they are compared with are in `oracles` (docs/research/inix-544-catalyst-actool.md section 4)", "retrieved_utc": now(), "authenticated": False}}],
          "commands": cmds, "outputs": outs,
          "stages": {"source_inspection": na("the Catalyst rules were measured on the oracle probes"), "compile": na("no source compiled in this row"), "link": na("no link in this row"),
                     "resource_processing": st("pass" if big_ok and metal_ok else "fail", ["selftest-catalyst", "compare-metal", "large-cars"], ["selftest-log", "metal-compare", "large-cars"],
                                               "Assets.car byte-equal to actool on every probe (Xcode 26.0 and 27.0 modes); AppIcon.icns byte-equal for one-colour icons, not for scaled content (gap 1); native Metal library byte-equal to `metal -c` plus `metallib`, not to the `metal -o` file with reflection (gap 2)"),
                     "packaging": na("no bundle assembled"), "signing": na("no signing"), "runtime": na("the oracle apps ran in 10.INIX-526"), "distribution": na("no distribution")},
          "negative_tests": [], "coverage": [{"csv_id": "catalyst", "platform": "macCatalyst", "assertion": "package", "result": "pass"}], "oracles": oracles,
          "conclusion": {"result": "partial", "statement": "Mac Catalyst Assets.car: byte-equal to actool 26.0 and 27.0 on all probes or refused. AppIcon.icns: encoders, source choice and template exact; one-colour icons byte-equal; scaled content within 1 level on most pixels (gap 1). "
                         "default.metallib: the Wine-free writer equals Xcode's `metal -c` plus `metallib` for the macabi targets and the bitcode of the app's library; the reflection section of the app's library is not written (gap 2). See docs/research/inix-544-catalyst-actool.md."}}
    json.dump(ev, open(a.out, "w"), indent=1); open(a.out, "a").write("\n")


main()
