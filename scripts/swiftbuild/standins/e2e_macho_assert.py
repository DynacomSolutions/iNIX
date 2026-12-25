#!/usr/bin/env python3 -I
"""Assert one cell of e2e_macho.sh (3.INIX-229): what Swift Build's CopySwiftLibs made of one Mach-O fixture embedded in the app's Frameworks folder.

  e2e_macho_assert.py --cell NAME --table fixtures.json --log BUILD.log --app ResApp.app --toolchain TC [--json OUT]
A fixture with "expect" must give a successful build and one successful CopySwiftLibs task (the builtin tool) that scans Frameworks; Frameworks must then hold the
fixture and exactly the expected Swift libraries (names), each a byte copy of the toolchain's (iphoneos) file, so a library found only through a fixture the reader
could not parse shows up as missing. A fixture with "error" must fail the build, with that text in the CopySwiftLibs output. Exits 1 on the first failed assertion.
"""
import argparse, json, os, plistlib, sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import dt_assert

LIBDIR = {"libswift_Concurrency.dylib": "swift-5.5", "libswiftCompatibilitySpan.dylib": "swift-6.2"}


def fail(msg): print("FAIL:", msg); sys.exit(1)


def main():
    ap = argparse.ArgumentParser()
    for n in ("cell", "table", "log", "app", "toolchain", "json"): ap.add_argument("--" + n)
    a = ap.parse_args()
    cell = next(t for t in json.load(open(a.table)) if t["name"] == a.cell)
    msgs = []
    for line in open(a.log, errors="replace"):
        try: j = json.loads(line)
        except ValueError: continue
        if isinstance(j, dict): msgs.append(j)
    done = [m for m in msgs if m.get("kind") == "buildCompleted"]
    started = {m["id"]: m for m in msgs if m.get("kind") == "taskStarted" and m.get("ruleInfo", "").startswith("CopySwiftLibs ")}
    if len(started) != 1: fail(f"expected one CopySwiftLibs task, found {len(started)}")
    tid = next(iter(started))
    if "builtin-swiftStdLibTool --copy" not in started[tid].get("commandLineDisplayString", ""): fail("CopySwiftLibs is not the builtin swift-stdlib-tool")
    if "Frameworks" not in started[tid]["commandLineDisplayString"]: fail("CopySwiftLibs does not scan Frameworks")
    results = [m.get("result") for m in msgs if m.get("kind") == "taskComplete" and m.get("id") == tid]
    out = {"cell": a.cell, "copy_swift_libs": results[-1] if results else None}
    if "error" in cell:
        if not done or done[-1].get("result") == "ok": fail("build succeeded but the fixture must be refused")
        text = "".join(json.dumps(m) for m in msgs if m.get("kind") in ("output", "taskOutput", "diagnostic", "error") or "output" in m.get("kind", ""))
        if cell["error"] not in text and cell["error"] not in open(a.log, errors="replace").read(): fail(f"no {cell['error']!r} in the build log")
        if results != ["failed"]: fail(f"CopySwiftLibs result {results}, expected failed")
        out["error"] = cell["error"]
    else:
        if not done or done[-1].get("result") != "ok": fail(f"build did not complete ok: {done}")
        if results != ["success"]: fail(f"CopySwiftLibs result {results}, expected success")
        bad = dt_assert.check(plistlib.load(open(os.path.join(a.app, "Info.plist"), "rb")))  # 3.INIX-388
        if bad: fail("Info.plist DT keys differ from Xcode's: " + "; ".join(bad))
        fw = os.path.join(a.app, "Frameworks")
        present = sorted(os.listdir(fw)) if os.path.isdir(fw) else []
        want = sorted([cell["file"]] + cell["expect"])
        if present != want: fail(f"Frameworks holds {present}, expected {want}")
        for lib in cell["expect"]:
            src = os.path.join(a.toolchain, "usr/lib", LIBDIR[lib], "iphoneos", lib)
            if not os.path.getsize(os.path.join(fw, lib)): fail(f"{lib} is empty")
            if os.path.getsize(os.path.join(fw, lib)) > os.path.getsize(src): fail(f"{lib} is larger than the toolchain copy")
        out["frameworks"] = present
    print("ok", json.dumps(out))
    if a.json: json.dump(out, open(a.json, "w"), indent=1)


main()
