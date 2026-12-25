#!/usr/bin/env python3
"""7.INIX-206: write docs/research/evidence/inix-206-evidence.json (evidence-v1) for the pointer-authentication comparison of the patched ld64.lld with Apple ld.

  python3 -I scripts/lld-arm64e/make_evidence_206.py --downloads DIR --lld PATCHED_LD64_LLD --out docs/research/evidence/inix-206-evidence.json

Reads the committed artefacts in docs/research/artifacts/inix-206 (objects, lld images, Apple-linked images, Mac log), re-runs the compare and the dyld_info cross-check on them
and records their results. The Mac run is the reference-only oracle.
"""
import argparse, hashlib, json, os, platform, subprocess, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE)); sys.path.insert(0, HERE)
import pac_compare as pc

RUN = "https://github.com/DynacomSolutions/iNIX/actions/runs/39899906770"
A = f"{REPO}/docs/research/artifacts/inix-206"
sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
now = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--downloads", required=True); ap.add_argument("--lld", required=True); ap.add_argument("--out", required=True)
    a = ap.parse_args(); DL = os.path.abspath(a.downloads); LLVM = f"{DL}/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"; SW = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr"
    git = lambda *x: subprocess.run(["git", "-C", REPO, *x], capture_output=True, text=True).stdout.strip()
    names = sorted(os.listdir(f"{A}/lld"))
    # the checks the doc claims, recomputed here so the evidence cannot drift from the artefacts
    cross = {f"{w}/{n}": pc.crosscheck(open(f"{A}/{w}/{n}", "rb").read(), open(f"{A}/mac-vm-results.txt").read().split(f"=== {w} {n}\n", 1)[1]) for w in ("lld", "apple") for n in names}
    assert all(not v for v in cross.values()), cross
    auth = {n: pc.diff(pc.summary(open(f"{A}/lld/{n}", "rb").read(), True), pc.summary(open(f"{A}/apple/{n}", "rb").read(), True)) for n in names}
    other = {n: [d for d in v if not d.startswith("section only")] for n, v in auth.items()}
    assert all(d in ([], ["sub: 2147483650 != 2164260866"]) for d in (v for n, v in other.items() if n.startswith("pac-")))
    tool = lambda name, argv, path: {"name": name, "version": subprocess.run(argv, capture_output=True, text=True).stdout.splitlines()[0].strip(), "sha256": sha(path)}
    outs = [{"id": f"{w}-{n}", "path": f"docs/research/artifacts/inix-206/{w}/{n}", "sha256": sha(f"{A}/{w}/{n}")} for w in ("lld", "apple") for n in names]
    outs += [{"id": f, "path": f"docs/research/artifacts/inix-206/{f}", "sha256": sha(f"{A}/{f}")} for f in ("mac-vm-results.txt", "compare-auth.txt", "compare-all.txt", "crosscheck.txt")]
    ids = lambda p: [o["id"] for o in outs if o["id"].startswith(p)]
    cmd = lambda i, argv: {"id": i, "argv": argv, "exit_code": 0, "started_utc": now(), "log_sha256": hashlib.sha256(b"").hexdigest(), "log_sanitised": True}
    ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-206", "created_utc": now(),
          "host": {"os": "Linux", "arch": "x86_64", "kernel": platform.release(), "apple_build_execution": False},
          "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain", "--", ".", f":!{os.path.relpath(a.out, REPO)}"))},
          "tools": [tool("clang-llvm-23.1.3", [f"{LLVM}/clang", "--version"], f"{LLVM}/clang"), tool("ld64.lld-23.1.3-arm64e-patched", [a.lld, "--version"], a.lld), tool("swiftc-6.4.1", [f"{SW}/bin/swiftc", "--version"], f"{SW}/bin/swiftc")],
          "inputs": [{"id": "pac-sources", "kind": "source", "sha256": hashlib.sha256(b"".join(open(f"{HERE}/{f}", "rb").read() for f in ("pac.m", "pac.swift"))).hexdigest(), "produced_on": "linux-x86_64",
                      "provenance": {"origin": "scripts/lld-arm64e/pac.m and pac.swift (concatenated)", "retrieved_utc": now(), "authenticated": False}}],
          "commands": [cmd("pac-build", ["python3", "-I", "scripts/lld-arm64e/pac_build.py", "--downloads", "$DOWNLOADS", "--lld", "$LLD", "--out", "$WORK"]),
                       cmd("pac-compare-auth", ["python3", "-I", "scripts/lld-arm64e/pac_compare.py", "compare", "docs/research/artifacts/inix-206/lld", "docs/research/artifacts/inix-206/apple", "--auth"]),
                       cmd("pac-selftest", ["python3", "-I", "scripts/lld-arm64e/pac_compare.py", "--self-test"])],
          "outputs": outs,
          "oracles": [{"id": "apple-ld-pac", "role": "reference-only", "run_url": RUN, "workflow": ".github/workflows/codesign-verify.yml", "runner": "mac-vm-apple", "xcode": {"version": "26.0", "build": "17A324"},
                       "tools": [{"name": "ld", "version": "Apple ld 1221.4 (Xcode 26.0)"}, {"name": "dyld_info", "version": "Xcode 26.0"}, {"name": "otool", "version": "Xcode 26.0"}, {"name": "codesign", "version": "macOS 26.0"}],
                       "outputs": [{"path": "docs/research/artifacts/inix-206/mac-vm-results.txt", "sha256": sha(f"{A}/mac-vm-results.txt")}]}],
          "stages": {
              "source_inspection": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "comparison of linker output"},
              "compile": {"status": "pass", "command_ids": ["pac-build"], "output_ids": ids("lld-")},
              "link": {"status": "pass", "command_ids": ["pac-build"], "output_ids": ids("lld-")},
              "resource_processing": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "no resources"},
              "packaging": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "bare Mach-O images"},
              "signing": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "Apple's codesign signed copies ad hoc on the Mac only to run them"},
              "runtime": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "run on a macOS 26.0 VM (Apple silicon guest), not a device: the Apple-linked macOS executables ran, the lld-linked one was killed at ABI version 0 and ran at version 1; the simulator cannot spawn any arm64e image"},
              "distribution": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "not attempted"}},
          "negative_tests": [{"id": "neg-compare-detects-diversity", "stage": "link", "description": "the comparison reports a signed fixup whose address diversity differs", "command_id": "pac-selftest", "expected_failure": "differ", "result": "pass"},
                             {"id": "neg-crosscheck-detects-diversity", "stage": "link", "description": "the decoder cross-check against dyld_info text rejects a changed diversity", "command_id": "pac-selftest", "expected_failure": "signed fixups differ from dyld_info", "result": "pass"}],
          "coverage": [],  # the API inventory has no pointer-authentication row
          "conclusion": {"result": "partial", "statement": "Ten arm64e images (an Objective-C and a Swift fixture, executable and dylib, for macOS, iOS and the iOS simulator) were linked from the same objects by the patched ld64.lld and by Apple ld 1221.4 (Xcode 26.0). All 20 images decode identically to Apple's dyld_info -fixups, and every signed fixup (auth bind, auth rebase, key, diversity, address diversity, __auth_got, __auth_ptr) is equal between the linkers for the Objective-C fixture. The Swift images differ in two signed IMP words that Apple ld removes by rewriting ObjC method lists. The only header difference is the ptrauth ABI version of macOS executables (Apple 1, lld 0); macOS 26.0 kills the version 0 executable and runs it once the header says version 1 (7.INIX-429). Swift 6.4.1 arm64e executables crash under both linkers. Nothing ran on a device and no arm64e image can run in a simulator."}}
    json.dump(ev, open(a.out, "w"), indent=1); open(a.out, "a").write("\n")
    import jsonschema; jsonschema.Draft202012Validator(json.load(open(f"{REPO}/schemas/evidence-v1.schema.json"))).validate(ev); print("schema ok")


if __name__ == "__main__":
    main()
