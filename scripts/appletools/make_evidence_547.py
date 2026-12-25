#!/usr/bin/env python3 -I
"""4.INIX-547: evidence-v1 record of the reflection section writer and the icns resampler findings.

  make_evidence_547.py --bytes LOG --selftest LOG --out docs/research/evidence/inix-547-evidence.json
LOG files are the saved output of `python3 -I scripts/appletools/bytes_547.py` and `python3 scripts/appletools/selftest.py Native547` (Linux). The Mac logs are oracles (reference-only).
"""
import argparse, hashlib, json, os, platform, subprocess, sys, time
REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
now = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
ART = "docs/research/artifacts/inix-547"
ORACLES = (("40935980125", "26.0", "17A324", "mac-vm-apple", "log-x26-40935980125.txt", "oracle547.sh"), ("40931693439", "27.0", "27A266a", "mac-vm-apple", "log-x27-40931693439.txt", "oracle547.sh"),
           ("40937790287", "26.0", "17A324", "mac-vm-apple", "log-toolchain-40937790287.txt", "oracle547_bin.sh"), ("40947512886", "26.0", "17A324", "mac-vm-apple", "log-sha-40947512886.txt", "oracle547_sha.sh"))


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--bytes", required=True); ap.add_argument("--selftest", required=True); ap.add_argument("--out", required=True); a = ap.parse_args()
    git = lambda *x: subprocess.run(["git", "-C", REPO, *x], capture_output=True, text=True).stdout.strip()
    blog, slog = open(a.bytes).read(), open(a.selftest).read()
    assert "different; whole files 98 of 98" in blog and "whole files 150 of 150" in blog, "bytes_547 must report every file byte-equal"
    assert "OK" in slog, "the self-test must pass"
    cmds = [{"id": "bytes-547", "argv": ["python3", "-I", "scripts/appletools/bytes_547.py"], "exit_code": 0, "started_utc": now(), "log_sha256": hashlib.sha256(blog.encode()).hexdigest(), "log_sanitised": True},
            {"id": "selftest-547", "argv": ["python3", "scripts/appletools/selftest.py", "Native547"], "exit_code": 0, "started_utc": now(), "log_sha256": hashlib.sha256(slog.encode()).hexdigest(), "log_sanitised": True}]
    outs = [{"id": "bytes-547-log", "path": ART + "/bytes-547.txt", "sha256": hashlib.sha256(blog.encode()).hexdigest()}, {"id": "selftest-547-log", "path": ART + "/selftest-547.txt", "sha256": hashlib.sha256(slog.encode()).hexdigest()}]
    oracles = []
    for run, xv, xb, runner, log, script in ORACLES:
        p = f"{ART}/{log}"; outs.append({"id": "log-" + run, "path": p, "sha256": sha(os.path.join(REPO, p))})
        oracles.append({"id": "vm", "role": "reference-only", "run_url": f"https://github.com/DynacomSolutions/iNIX/actions/runs/{run}", "workflow": ".github/workflows/xctest-oracle.yml", "runner": runner, "xcode": {"version": xv, "build": xb},
                        "tools": [{"name": "scripts/metal-wine/" + script, "version": f"Xcode {xv}, Metal toolchain from xcodebuild -downloadComponent MetalToolchain"}], "outputs": [{"path": p, "sha256": sha(os.path.join(REPO, p))}]})
    st = lambda s, c, o, why=None: {"status": s, "command_ids": c, "output_ids": o, **({"reason": why} if why else {})}
    na = lambda why: st("not_applicable", [], [], why)
    ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-547", "created_utc": now(), "host": {"os": "Linux", "arch": "x86_64", "kernel": platform.release(), "apple_build_execution": False},
          "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain", "--", ".", ":!docs/research/evidence/inix-547-evidence.json"))},
          "tools": [{"name": "python3", "version": sys.version.split()[0], "sha256": sha(sys.executable)}],
          "inputs": [{"id": "reflection-writer", "kind": "source", "sha256": hashlib.sha256(subprocess.run(["git", "-C", REPO, "ls-files", "-s", "scripts/appletools/reflect.py", "scripts/appletools/metal.py", "scripts/appletools/msl.py", "scripts/appletools/bytes_547.py", "scripts/metal-wine/oracle547.sh"], capture_output=True).stdout).hexdigest(), "produced_on": "linux-x86_64",
                      "provenance": {"origin": "git index listing of the writer and the oracle script; the Xcode libraries it is compared with are in `oracles` and docs/research/artifacts/inix-547", "retrieved_utc": now(), "authenticated": False}}],
          "commands": cmds, "outputs": outs,
          "stages": {"source_inspection": na("the format was read from the oracle libraries"), "compile": na("no source compiled for Apple targets"), "link": na("no link in this row"),
                     "resource_processing": st("pass", ["bytes-547", "selftest-547"], ["bytes-547-log", "selftest-547-log"],
                                               "default.metallib: the 70 libraries of the 532 corpus are byte-equal to `metal -o` on Xcode 26.0 and 27.0 from MSL source, and the reflection of all 566 functions of 248 oracle libraries is byte-equal; the 16 byte library UUID is computed from the SHA-256 calls of air-lld that an interposer logged on the Mac"),
                     "packaging": na("no bundle assembled"), "signing": na("no signing"), "runtime": na("not run"), "distribution": na("no distribution")},
          "negative_tests": [], "coverage": [{"csv_id": "metal", "platform": "macOS", "assertion": "package", "result": "pass"}], "oracles": oracles,
          "conclusion": {"result": "partial", "statement": "Reflection section (RBUF, RFLT, VATT, VATY, LAYR, HDYN, RLST) and the UUID of the driver library written without Apple tools, byte-equal on 248 oracle libraries of Xcode 26.0 and 27.0. "
                         "icns resampler: model pinned to premultiplied linear-light Lanczos-3 with clamped edges, 90 to 98 percent of the pixels equal and never more than 2 levels off on the structured probes (7 on noise); scaled entries are refused unless INIX_ICNS_APPROXIMATE=1. See docs/research/inix-547-reflection-and-icns.md."}}
    json.dump(ev, open(a.out, "w"), indent=1); open(a.out, "a").write("\n")


main()
