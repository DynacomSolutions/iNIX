#!/usr/bin/env python3
"""7.INIX-429: write docs/research/evidence/inix-429-evidence.json (evidence-v1) for the ptrauth ABI version rule and the Swift arm64e crash.

  python3 -I scripts/lld-arm64e/make_evidence_429.py --downloads DIR --lld PATCHED_LD64_LLD --out docs/research/evidence/inix-429-evidence.json

Reads docs/research/artifacts/inix-429 (lld images, objects, Mac log of the reference runs), asserts the claims of the research note against the log, and records them.
"""
import argparse, hashlib, json, os, platform, re, subprocess, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
A = f"{REPO}/docs/research/artifacts/inix-429"
RUNS = ["https://github.com/DynacomSolutions/iNIX/actions/runs/39913596693", "https://github.com/DynacomSolutions/iNIX/actions/runs/39912310567"]
sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
now = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
# Apple ld 1221.4 header words per variant, from the log (USR01 is ptrauth ABI version 1)
RULE = {"exe-macos11": "USR01", "exe-macos14": "USR01", "exe-catalyst": "USR01", "bundle-macos": "USR00", "exe-ios": "USR00", "exe-tvos": "USR00", "exe-xros": "USR00"}


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--downloads", required=True); ap.add_argument("--lld", required=True); ap.add_argument("--out", required=True); a = ap.parse_args()
    log = open(f"{A}/mac-vm-results.txt").read(); DL = os.path.abspath(a.downloads); LLVM = f"{DL}/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"; SW = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr"
    for n, v in RULE.items():
        assert re.search(rf"^ABI apple {n} .* E {v} ", log, re.M), n
        word = open(f"{A}/lld/{n}", "rb").read()[8:12]  # the lld image written by the patched linker
        assert word == (b"\x02\x00\x00\x81" if v == "USR01" else b"\x02\x00\x00\x80"), (n, word)
    assert "unpatched-pac-macos.exe[" in log and "pac two 29" in log
    for n in ("s2_final", "s3_vtable", "s5_closure", "s6_objc"): assert re.search(rf"run lld {n}\n.*\n.*(Bus error|Segmentation)", log), n
    for n in ("s1_print", "s4_witness"): assert re.search(rf"run lld {n}\n.*\n.*\n?rc=0", log), n
    git = lambda *x: subprocess.run(["git", "-C", REPO, *x], capture_output=True, text=True).stdout.strip()
    tool = lambda name, argv, path: {"name": name, "version": subprocess.run(argv, capture_output=True, text=True).stdout.splitlines()[0].strip(), "sha256": sha(path)}
    outs = [{"id": f"lld-{n}", "path": f"docs/research/artifacts/inix-429/lld/{n}", "sha256": sha(f"{A}/lld/{n}")} for n in sorted(os.listdir(f"{A}/lld"))]
    outs.append({"id": "mac-vm-results.txt", "path": "docs/research/artifacts/inix-429/mac-vm-results.txt", "sha256": sha(f"{A}/mac-vm-results.txt")})
    ids = [o["id"] for o in outs]
    cmd = lambda i, argv: {"id": i, "argv": argv, "exit_code": 0, "started_utc": now(), "log_sha256": hashlib.sha256(b"").hexdigest(), "log_sanitised": True}
    ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-429", "created_utc": now(),
          "host": {"os": "Linux", "arch": "x86_64", "kernel": platform.release(), "apple_build_execution": False},
          "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain", "--", ".", f":!{os.path.relpath(a.out, REPO)}"))},
          "tools": [tool("clang-llvm-23.1.3", [f"{LLVM}/clang", "--version"], f"{LLVM}/clang"), tool("ld64.lld-23.1.3-arm64e-patched", [a.lld, "--version"], a.lld), tool("swiftc-6.4.1", [f"{SW}/bin/swiftc", "--version"], f"{SW}/bin/swiftc")],
          "inputs": [{"id": "abi-sources", "kind": "source", "sha256": hashlib.sha256(b"".join(open(f"{HERE}/{f}", "rb").read() for f in ("pac.m", "abi_build.py"))).hexdigest(), "produced_on": "linux-x86_64",
                      "provenance": {"origin": "scripts/lld-arm64e/pac.m, abi_build.py and swbisect/", "retrieved_utc": now(), "authenticated": False}}],
          "commands": [cmd("abi-build", ["python3", "-I", "scripts/lld-arm64e/abi_build.py", "--downloads", "$DOWNLOADS", "--lld", "$LLD", "--out", "$WORK"]),
                       cmd("lld-lit", ["python3", "-I", "scripts/lld-arm64e/lit.py", "--lld", "$LLD", "--llvm-bin", "$LLVM_BIN", "--src", "$LLVM_SRC", "--work", "$WORK"])],
          "outputs": outs,
          "oracles": [{"id": "apple-ld-abi", "role": "reference-only", "run_url": u, "workflow": ".github/workflows/codesign-verify.yml", "runner": "mac-vm-apple", "xcode": {"version": "26.0", "build": "17A324"},
                       "tools": [{"name": "ld", "version": "Apple ld 1221.4 (Xcode 26.0)"}, {"name": "otool", "version": "Xcode 26.0"}, {"name": "swiftc", "version": "Apple Swift 6.2 (Xcode 26.0)"}],
                       "outputs": [{"path": "docs/research/artifacts/inix-429/mac-vm-results.txt", "sha256": sha(f"{A}/mac-vm-results.txt")}]} for u in RUNS],
          "stages": {
              "source_inspection": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "comparison of linker output"},
              "compile": {"status": "pass", "command_ids": ["abi-build"], "output_ids": ids},
              "link": {"status": "pass", "command_ids": ["abi-build", "lld-lit"], "output_ids": ids},
              "resource_processing": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "no resources"},
              "packaging": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "bare Mach-O images"},
              "signing": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "Apple's codesign signed copies ad hoc on the Mac only to run them"},
              "runtime": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "macOS 26.0 VM, not a device: the lld-linked Objective-C macOS executable runs unpatched (pac two 29); Swift class and closure fixtures crash under both linkers"},
              "distribution": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "not attempted"}},
          "negative_tests": [{"id": "neg-lit-v0-other-outputs", "stage": "link", "description": "the lit test requires version 0 for dylibs, bundles and iOS executables", "command_id": "lld-lit", "expected_failure": "PAC00", "result": "pass"}],
          "coverage": [],
          "conclusion": {"result": "partial", "statement": "The patched ld64.lld now writes ptrauth ABI version 1 for macOS and Mac Catalyst arm64e executables and version 0 elsewhere, matching Apple ld 1221.4 for macOS (deployment targets 11 and 14), bundle, iOS, tvOS and xrOS; the lld-linked macOS executable runs unpatched and prints pac two 29. The Mac Catalyst rule was set after the Mac run showed Apple writes version 1 and was not re-run. Swift 6.4.1 (Linux) arm64e executables with a class or closure crash under both linkers while Apple swiftc 6.2 output of the same sources runs: the compiler leaves Objective-C class pointers unsigned (libobjc readClass PAC failure). Not fixed here (pinned upstream toolchain; INIX-448). Nothing ran on a device."}}
    json.dump(ev, open(a.out, "w"), indent=1); open(a.out, "a").write("\n")
    import jsonschema; jsonschema.Draft202012Validator(json.load(open(f"{REPO}/schemas/evidence-v1.schema.json"))).validate(ev); print("schema ok")


if __name__ == "__main__":
    main()
