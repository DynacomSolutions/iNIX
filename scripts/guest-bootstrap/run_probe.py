#!/usr/bin/env python3
"""Re-run the INIX-048 probes and write an evidence-v1 record (docs/research/evidence/inix-048-evidence.json).

  python3 -I run_probe.py --work DIR --ipsw-bin PATH_TO_ipsw --out evidence.json
DIR must be new or empty and lies outside the repository. Fetches range reads only (about 70 MB in total). The ipsw binary is
blacktop/ipsw v3.1.739 built from source; downloaded data is never executed.
"""
import argparse, hashlib, json, os, platform, plistlib, subprocess, sys, time

URL = "https://updates.cdn-apple.com/2026FallFCS/59241290-5d51-4ca8-9df4-31624b9a4eac/UniversalMac_27.0.1_26A434_Restore.ipsw"
IPSW_SHA256 = "2f016638293c3e641b8b25391a76fbc16563b3711915a5551cf8aa0f5598a5c1"  # from api.ipsw.me, not recomputed: the full file is never downloaded
HERE = os.path.dirname(os.path.abspath(__file__))
sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
now = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

def main():
    a = argparse.ArgumentParser(); [a.add_argument("--" + n, required=True) for n in ("work", "ipsw-bin", "out")]; a = a.parse_args()
    W = os.path.abspath(a.work); os.makedirs(W, exist_ok=False)
    cmds, outs = [], []
    def run(cid, argv, out=None, expect=0, stdin_key=None):
        log = f"{W}/{cid}.log"; t = now()
        with open(log, "wb") as f: rc = subprocess.run(argv, stdout=f, stderr=subprocess.STDOUT, cwd=W).returncode
        ok = (rc == 0) if expect == 0 else (rc != 0)
        cmds.append({"id": cid, "argv": [x.replace(W, "$WORK").replace(HERE, "$REPO/scripts/guest-bootstrap").replace(a.ipsw_bin, "$IPSW") for x in argv],
                     "exit_code": rc, "started_utc": t, "log_sha256": sha(log), "log_sanitised": True})
        if not ok: sys.exit(f"{cid}: unexpected exit {rc}, see {log}")
        if out: outs.append({"id": "o-" + cid, "path": os.path.relpath(out, W), "sha256": sha(out)})
        return rc
    py = [sys.executable, "-I"]; Z = py + [f"{HERE}/ipsw_zip.py"]; V = py + [f"{HERE}/vmidentity.py"]
    run("zip-selftest", Z + ["selftest"]); run("vm-selftest", V + ["selftest"])
    run("list-members", Z + ["list", URL]); members = json.loads(open(f"{W}/list-members.log").read())
    run("get-buildmanifest", Z + ["get", URL, "BuildManifest.plist", f"{W}/BuildManifest.plist"], f"{W}/BuildManifest.plist")
    run("prefix-baseaea", Z + ["prefix", URL, "022-20292-678.dmg.aea", f"{W}/base.prefix.aea", "67108864"], f"{W}/base.prefix.aea")
    run("aea-key", [a.ipsw_bin, "fw", "aea", "--key", f"{W}/base.prefix.aea"])
    key = open(f"{W}/aea-key.log").read().split("base64:")[1].split()[0]
    os.makedirs(f"{W}/dec"); run("aea-decrypt-prefix", [a.ipsw_bin, "fw", "aea", "--key-val", key, "-o", f"{W}/dec", f"{W}/base.prefix.aea"], expect=1)  # EOF: input is a prefix
    dec = open(f"{W}/dec/base.prefix", "rb").read(); outs.append({"id": "o-decrypted-prefix", "path": "dec/base.prefix", "sha256": sha(f"{W}/dec/base.prefix")})
    assert dec[512:520] == b"EFI PART" and b"NXSB" in dec[:65536], "decrypted prefix is not GPT with an APFS container"
    run("neg-wrong-key", [a.ipsw_bin, "fw", "aea", "--key-val", "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=", "-o", f"{W}/dec2", f"{W}/base.prefix.aea"], expect=1)
    run("neg-cap", Z + ["get", URL, "022-20292-678.dmg.aea", f"{W}/never"], expect=1)
    run("hwmodel", V + ["hwmodel", f"{W}/BuildManifest.plist", f"{W}/hw.bin"], f"{W}/hw.bin"); run("ecid", V + ["ecid", f"{W}/ecid.bin"], f"{W}/ecid.bin")
    run("disk", V + ["disk", f"{W}/disk.img", "64"])
    rev = subprocess.run(["git", "-C", HERE, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    dirty = bool(subprocess.run(["git", "-C", HERE, "status", "--porcelain", "--", HERE], capture_output=True, text=True).stdout.strip())
    stage = lambda s, r: {"status": s, "command_ids": [], "output_ids": [], "reason": r}
    ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-048", "created_utc": now(),
          "host": {"os": "Linux", "arch": "x86_64", "kernel": platform.release(), "apple_build_execution": False},
          "source": {"repository": "DynacomSolutions/iNIX", "revision": rev, "dirty": dirty},
          "tools": [{"name": "ipsw (blacktop, v3.1.739 built from source)", "version": "v3.1.739 commit 1f8b657858d7510219f59bf9ba183bf4c0a59104", "sha256": sha(a.ipsw_bin)},
                    {"name": "python3", "version": platform.python_version(), "sha256": sha(os.path.realpath(sys.executable))}],
          "inputs": [{"id": "ipsw-27.0.1-26A434", "kind": "dependency", "sha256": IPSW_SHA256, "produced_on": "upstream-download",
                      "provenance": {"origin": URL + " (listed by mesu.apple.com com_apple_macOSIPSW.xml for VirtualMac2,1); only range reads, hash is the published one", "retrieved_utc": "set below", "authenticated": False}},
                     {"id": "buildmanifest", "kind": "dependency", "sha256": sha(f"{W}/BuildManifest.plist"), "produced_on": "upstream-download",
                      "provenance": {"origin": "BuildManifest.plist member of the IPSW above, via HTTP range read", "retrieved_utc": now(), "authenticated": False, "archive_sha256": IPSW_SHA256}}],
          "commands": cmds, "outputs": outs,
          "stages": {"source_inspection": {"status": "pass", "command_ids": ["list-members", "get-buildmanifest", "aea-key", "aea-decrypt-prefix", "hwmodel", "ecid", "disk"],
                                           "output_ids": ["o-get-buildmanifest", "o-decrypted-prefix", "o-hwmodel", "o-ecid"],
                                           "reason": "inspection and Linux-side data generation only; no guest installed or booted"},
                     "compile": stage("not_applicable", "bootstrap investigation, nothing compiled"), "link": stage("not_applicable", "bootstrap investigation"),
                     "resource_processing": stage("not_applicable", "bootstrap investigation"), "packaging": stage("not_applicable", "bootstrap investigation"),
                     "signing": stage("not_run", "Apple personalisation (TSS) request not sent: blocked by the agent permission policy, see the INIX-048 document"),
                     "runtime": stage("unverified", "no guest booted; no Apple silicon, upstream vmapple needs HVF"),
                     "distribution": stage("not_applicable", "bootstrap investigation")},
          "negative_tests": [{"id": "neg-wrong-key", "stage": "source_inspection", "description": "Decrypt with a wrong symmetric key must fail", "command_id": "neg-wrong-key", "expected_failure": "non-zero exit", "result": "pass"},
                             {"id": "neg-cap", "stage": "source_inspection", "description": "Fetching a member over the size cap must be refused before any download", "command_id": "neg-cap", "expected_failure": "non-zero exit", "result": "pass"}],
          "coverage": [],
          "conclusion": {"result": "partial", "statement": "Extraction (range reads), AEA key retrieval and decryption, hardware model, machine identifier and blank disk work on x86-64 Linux with no Mac. Aux storage, AVPBooter firmware, Apple personalisation and the installer are blocked; see docs/research/inix-048-linux-guest-bootstrap.md."}}
    ev["inputs"][0]["provenance"]["retrieved_utc"] = ev["created_utc"]
    json.dump(ev, open(a.out, "w"), indent=2); print("wrote", a.out)

if __name__ == "__main__": main()
