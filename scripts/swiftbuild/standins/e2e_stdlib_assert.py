#!/usr/bin/env python3 -I
"""Assert the 3.INIX-150 result for one cell: Swift Build's swift-stdlib-tool (CopySwiftLibs, `builtin-swiftStdLibTool`) ran on Linux and succeeded.

  e2e_stdlib_assert.py --log BUILD.log --app ResApp.app --rcodesign BIN [--expect libswift_Concurrency.dylib ...] [--source-lib PATH ...] [--json OUT]
Without --expect nothing may be embedded (an iOS 17 app needs no back-deployed library). With --expect each named library must sit in Frameworks, be a
Mach-O dylib without a `__LLVM` (bitcode) segment, carry an ad hoc signature and be sealed in the app's CodeResources; --source-lib (same order) is the
toolchain copy it came from, which must still carry the bitcode segment and be larger. Exits 1 on the first failed assertion.
"""
import argparse, json, os, plistlib, struct, subprocess, sys


def fail(msg):
    print("FAIL:", msg); sys.exit(1)


def segments(path):
    """Names of the LC_SEGMENT_64 segments of a thin little-endian 64-bit Mach-O."""
    b = open(path, "rb").read()
    if b[:4] != b"\xcf\xfa\xed\xfe": fail(f"{path} is not a thin 64-bit little-endian Mach-O")
    ncmds = struct.unpack_from("<I", b, 16)[0]; off = 32; names = []
    for _ in range(ncmds):
        cmd, size = struct.unpack_from("<II", b, off)
        if cmd == 0x19: names.append(b[off + 8:off + 24].split(b"\0")[0].decode())
        off += size
    return names


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", required=True); ap.add_argument("--app", required=True); ap.add_argument("--rcodesign", required=True)
    ap.add_argument("--expect", action="append", default=[]); ap.add_argument("--source-lib", action="append", default=[]); ap.add_argument("--json")
    a = ap.parse_args()
    msgs = []
    for line in open(a.log, errors="replace"):
        try: j = json.loads(line)
        except ValueError: continue
        if isinstance(j, dict): msgs.append(j)
    done = [m for m in msgs if m.get("kind") == "buildCompleted"]
    if not done or done[-1].get("result") != "ok": fail(f"build did not complete ok: {done}")
    started = {m["id"]: m for m in msgs if m.get("kind") == "taskStarted" and m.get("ruleInfo", "").startswith("CopySwiftLibs ")}
    if len(started) != 1: fail(f"expected one CopySwiftLibs task, found {len(started)}")
    tid = next(iter(started))
    if not any(m.get("kind") == "taskComplete" and m.get("id") == tid and m.get("result") == "success" for m in msgs): fail("CopySwiftLibs did not succeed")
    cmd = started[tid].get("commandLineDisplayString", "")
    if "builtin-swiftStdLibTool --copy" not in cmd: fail("CopySwiftLibs is not the builtin swift-stdlib-tool")
    fw = os.path.join(a.app, "Frameworks")
    present = sorted(os.listdir(fw)) if os.path.isdir(fw) else []
    if present != sorted(a.expect): fail(f"Frameworks holds {present}, expected {sorted(a.expect)}")
    rep = []
    if a.expect:
        res = plistlib.load(open(os.path.join(a.app, "_CodeSignature/CodeResources"), "rb"))["files2"]
        for i, lib in enumerate(a.expect):
            p = os.path.join(fw, lib)
            segs = segments(p)
            if "__LLVM" in segs: fail(f"{lib}: bitcode segment still present")
            if a.source_lib:
                if "__LLVM" not in segments(a.source_lib[i]) or os.path.getsize(a.source_lib[i]) <= os.path.getsize(p): fail(f"{lib}: source is not a larger bitcode-carrying file")
            info = subprocess.run([a.rcodesign, "print-signature-info", p], capture_output=True, text=True).stdout
            if "CodeSignatureFlags(ADHOC)" not in info: fail(f"{lib}: no ad hoc signature")
            if "Frameworks/" + lib not in res: fail(f"{lib}: not sealed in CodeResources")
            rep.append({"lib": lib, "segments": segs, "bytes": os.path.getsize(p), "source_bytes": os.path.getsize(a.source_lib[i]) if a.source_lib else None})
    out = {"copy_swift_libs": "success", "frameworks": present, "libs": rep}
    print("ok", json.dumps(out)[:300])
    if a.json: json.dump(out, open(a.json, "w"), indent=1)


main()
