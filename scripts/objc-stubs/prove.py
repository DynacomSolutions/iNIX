#!/usr/bin/env python3
"""INIX-140: prove the ld64.lld arm64_32 Objective-C selector-stub gap and the systematic workaround (scripts/lib/objc_stubs.py).

  systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M timeout 600 nice -n19 \
    python3 -I scripts/objc-stubs/prove.py --data DATA --work WORK --repo REPO [--out docs/research/evidence/inix-140-evidence.json]

--out refuses a dirty tree, so the record names a committed HEAD. Nothing is executed on Apple hardware; SDKs are read in place.
"""
import argparse, hashlib, json, os, platform, shutil, struct, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), "scripts/lib"))
from objc_stubs import objc_stub_flags
from lld_path import ld64_lld

sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
now = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
# id -> (SDK, triple, expected Mach-O (magic, cputype), selector stubs kept by the helper)
CELLS = {
    "watch-arm64_32": ("WatchOS", "arm64_32-apple-watchos10.0", (0xFEEDFACE, 0x0200000C), False),
    "watch-arm64": ("WatchOS", "arm64-apple-watchos26.0", (0xFEEDFACF, 0x0100000C), True),
    "watchsim-arm64": ("WatchSimulator", "arm64-apple-watchos10.0-simulator", (0xFEEDFACF, 0x0100000C), True),
    "ios-arm64": ("iPhoneOS", "arm64-apple-ios17.0", (0xFEEDFACF, 0x0100000C), True),
}


def main():
    ap = argparse.ArgumentParser()
    for n in ("data", "work", "repo"): ap.add_argument("--" + n, required=True)
    ap.add_argument("--out"); a = ap.parse_args()
    D, W, REPO = a.data, a.work, a.repo; DL = f"{D}/downloads"
    git = lambda *x: subprocess.run(["git", "-C", REPO, *x], capture_output=True, text=True).stdout.strip()
    if a.out and git("status", "--porcelain"): sys.exit("dirty tree: commit first so the record names HEAD")
    LLVM = f"{DL}/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"; sdk = lambda n: f"{DL}/xcode-27-cirrus/sdks/{n}.platform/Developer/SDKs/{n}.sdk"
    src = f"{REPO}/scripts/objc-stubs/repro.m"
    shutil.rmtree(W, ignore_errors=True); os.makedirs(f"{W}/logs"); os.makedirs(f"{W}/out")
    cmds, outs, neg, res = [], [], [], {}
    scrub = lambda s: s.replace(D, "$DATA").replace(W, "$WORK").replace(REPO, "$REPO").replace(os.path.expanduser("~"), "$HOME")

    def run(cid, argv):
        t = now(); p = subprocess.run(argv, capture_output=True, text=True); log = scrub(p.stdout + p.stderr)
        open(f"{W}/logs/{cid}.log", "w").write(log)
        cmds.append({"id": cid, "argv": [scrub(x) for x in argv], "exit_code": p.returncode, "started_utc": t, "log_sha256": hashlib.sha256(log.encode()).hexdigest(), "log_sanitised": True})
        return p, log

    def clang(t, flags, *x, stock=False):  # stock: the gap is a property of the prebuilt ld64.lld (the patched one of INIX_LLD_ARM64E carries the arm64e stub code and links without the flag)
        return [f"{LLVM}/clang", "-target", CELLS[t][1], "-isysroot", sdk(CELLS[t][0]), "-mlinker-version=1000", f"--ld-path={LLVM + '/ld64.lld' if stock else ld64_lld(LLVM, CELLS[t][1])}", *flags, *x]

    def link(cid, t, flags, tag):
        o = f"{W}/out/{tag}"
        return run(f"{cid}-link", clang(t, flags, src, "-framework", "Foundation", "-o", o)), o

    for t, (_, triple, (magic, cpu), stubs) in CELLS.items():
        fl = objc_stub_flags(triple)
        asm, text = run(f"{t}-asm", clang(t, fl, "-S", src, "-o", "-"))
        (p, log), o = link(t, t, fl, t)
        ok = p.returncode == 0 and os.path.exists(o)
        if ok:
            m, c = struct.unpack("<II", open(o, "rb").read(8)); ok = (m, c) == (magic, cpu)
            outs.append({"id": f"{t}-exe", "path": f"out/{t}", "sha256": sha(o)})
        res[f"{t}: links with the helper flags {fl or '(none)'}, Mach-O header as expected"] = ok
        # clang emits the stub call for AArch64 unless the helper switched it off (no x86_64 cell: iNIX builds arm64 only, 10.INIX-942).
        res[f"{t}: selector stubs {'kept' if stubs else 'absent'} in the generated assembly"] = ("objc_msgSend$" in text) == stubs

    def negative(nid, stage, desc, cid, want, ok):
        neg.append({"id": nid, "stage": stage, "description": desc, "command_id": cid, "expected_failure": want, "result": "pass" if ok else "fail"})

    # Negative 1: the recorded failure, without the flag.
    p, log = run("neg-arm64_32-noflag-link", clang("watch-arm64_32", [], src, "-framework", "Foundation", "-o", f"{W}/out/noflag", stock=True))
    negative("arm64_32-selector-stubs-noflag", "link", "arm64_32 reproducer linked WITHOUT -fno-objc-msgsend-selector-stubs must fail (the lld gap)", "neg-arm64_32-noflag-link", "ld64.lld: error: TODO: implement this", p.returncode != 0 and "ld64.lld: error: TODO: implement this" in log)
    # Negative 2: arm64e fails for a different reason; the flag does not help, so it is not the same root cause.
    for tag, fl in (("noflag", []), ("flag", ["-fno-objc-msgsend-selector-stubs"])):
        p, log = run(f"neg-arm64e-{tag}-link", [f"{LLVM}/clang", "-target", "arm64e-apple-watchos10.0", "-isysroot", sdk("WatchOS"), "-mlinker-version=1000", f"--ld-path={LLVM}/ld64.lld", *fl, src, "-framework", "Foundation", "-o", f"{W}/out/e-{tag}"])
        negative(f"arm64e-{tag}", "link", f"arm64e reproducer {'with' if fl else 'without'} the selector-stub flag must fail with the cfstring relocation error, not the stub TODO", f"neg-arm64e-{tag}-link", "ld64.lld: error: INVALID relocation has invalid width of 8 bytes", p.returncode != 0 and "INVALID relocation has invalid width of 8 bytes" in log and "TODO: implement this" not in log)
    allok = all(res.values()) and all(n["result"] == "pass" for n in neg)
    for k, v in res.items(): print(("ok   " if v else "FAIL ") + k)
    for n in neg: print(("ok   " if n["result"] == "pass" else "FAIL ") + "negative " + n["id"])
    json.dump({"results": res, "negatives": neg}, open(f"{W}/summary.json", "w"), indent=1)
    if a.out: write_evidence(a, D, W, REPO, DL, LLVM, cmds, outs, neg, allok, sdk, src, git)
    sys.exit(0 if allok else 1)


def write_evidence(a, D, W, REPO, DL, LLVM, cmds, outs, neg, allok, sdk, src, git):
    insp = {e["sdk"].split(".")[0]: e["tree_sha256"] for e in json.load(open(f"{DL}/xcode-27-cirrus/inspect.json"))}
    inputs = [{"id": f"{n.lower()}-sdk-27.0", "kind": "sdk", "sha256": insp[n], "produced_on": "linux-x86_64", "provenance": {"origin": f"Xcode 27.1 (27A9275) {n} SDK extracted from the THIRD-PARTY public Cirrus Labs tart image ghcr.io/cirruslabs/macos-tahoe-xcode:27.1 (docs/research/inix-006-sdk-extraction.md section 7); sha256 is the SDK tree hash from inspect.json; no Apple signature checked", "retrieved_utc": "2026-10-17T00:00:00Z", "authenticated": False}} for n in ("WatchOS", "WatchSimulator", "iPhoneOS")]
    inputs.append({"id": "repro.m", "kind": "source", "sha256": sha(src), "produced_on": "linux-x86_64", "provenance": {"origin": "scripts/objc-stubs/repro.m in this repository", "retrieved_utc": now(), "authenticated": False}})
    def tool(name, argv, path): p = subprocess.run(argv, capture_output=True, text=True); return {"name": name, "version": (p.stdout or p.stderr).splitlines()[0].strip(), "sha256": sha(path)}
    ns = lambda st, why: {"status": st, "command_ids": [], "output_ids": [], "reason": why}
    ids = lambda *s: [c["id"] for c in cmds if c["id"].endswith(s) and not c["id"].startswith("neg")]
    ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-140", "created_utc": now(), "host": {"os": "Linux", "arch": "x86_64", "kernel": platform.release(), "apple_build_execution": False},
          "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": False},
          "tools": [tool("clang", [f"{LLVM}/clang", "--version"], f"{LLVM}/clang"), tool("ld64.lld", [f"{LLVM}/ld64.lld", "--version"], f"{LLVM}/ld64.lld"), tool("python3", ["python3", "--version"], shutil.which("python3"))],
          "inputs": inputs, "commands": cmds, "outputs": outs,
          "stages": {"source_inspection": ns("not_applicable", "the lld source citation is in the report; no build stage reads it"),
                     "compile": {"status": "pass" if allok else "fail", "command_ids": ids("-asm"), "output_ids": [o["id"] for o in outs], **({} if allok else {"reason": "a cell failed"})},
                     "link": {"status": "pass" if allok else "fail", "command_ids": ids("-link"), "output_ids": [o["id"] for o in outs], **({} if allok else {"reason": "a cell failed"})},
                     "resource_processing": ns("not_applicable", "bare executables"), "packaging": ns("not_applicable", "bare executables"), "signing": ns("not_run", "unsigned"),
                     "runtime": ns("unverified", "nothing was executed"), "distribution": ns("unverified", "no archive or upload")},
          "negative_tests": neg,
          "coverage": [{"csv_id": "watchos-arm64_32", "platform": "watchOS", "assertion": x, "result": "pass" if allok else "fail"} for x in ("compile", "link")],
          "conclusion": {"result": "pass" if allok else "fail", "statement": "With the flag added by scripts/lib/objc_stubs.py for arm64_32 only, the Objective-C reproducer links for watchOS arm64_32 and keeps selector stubs on arm64 device and simulator; without it the arm64_32 link fails with 'TODO: implement this'. arm64e fails with a different error whatever the flag. Nothing was executed."}}
    json.dump(ev, open(a.out, "w"), indent=1, ensure_ascii=False); open(a.out, "a").write("\n")
    import jsonschema; jsonschema.Draft202012Validator(json.load(open(f"{REPO}/schemas/evidence-v1.schema.json"))).validate(ev); print("evidence valid against evidence-v1")


main()
