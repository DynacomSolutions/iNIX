#!/bin/bash
# 4.INIX-525: compile the Wine corpus (cases.json) and the lab shaders (cases-labs.json) with the Mac's own xcrun metal/metallib, two runs.
# Run by the xctest-oracle workflow (runner=xcode27 or xcode26, script=this file). Output: version lines plus a base64 tar between markers.
set +e
cd "$(dirname "$0")/../.."
R=$PWD; O=$R/out525; rm -rf "$O"; mkdir -p "$O"
xcodebuild -version; sw_vers; xcode-select -p
# the toolchain `metal` is a shim until the Metal Toolchain component is installed (4.INIX-045)
xcrun metal --version >/dev/null 2>&1 || { xcodebuild -downloadComponent MetalToolchain 2>&1 | tail -15; xcrun --find metal; }
xcrun metal --version; xcrun metallib --version
for sdk in macosx iphoneos appletvos xros iphonesimulator; do echo "sdk $sdk $(xcrun --sdk $sdk --show-sdk-version 2>&1)"; done
python3 - "$R" "$O" <<'PY'
import json, subprocess, sys, pathlib, shutil
R, O = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
def sdk(a):
    j = " ".join(a)
    if "simulator" in j: return "iphonesimulator"
    if "xros" in j: return "xros"
    if "tvos" in j: return "appletvos"
    if "iphoneos" in j or "ios" in j: return "iphoneos"
    return "macosx"
for f in ("cases.json", "cases-labs.json"):
    for c in json.loads((R / "examples/metal-wine-corpus" / f).read_text())["cases"]:
        if c.get("expect", "ok") != "ok": continue
        for run in (1, 2):
            d = O / f"r{run}"; d.mkdir(exist_ok=True)
            s = sdk(c["args"]); src = R / c["src"]
            p = subprocess.run(["xcrun", "-sdk", s, "metal", *c["args"], "-c", str(src), "-o", str(d / f"{c['id']}.air")], capture_output=True, text=True)
            print(f"{c['id']} r{run} metal rc={p.returncode} sdk={s} {p.stderr.strip()[:200]}", flush=True)
            if p.returncode == 0 and c.get("link", True):
                p = subprocess.run(["xcrun", "-sdk", s, "metallib", str(d / f"{c['id']}.air"), "-o", str(d / f"{c['id']}.metallib")], capture_output=True, text=True)
                print(f"{c['id']} r{run} metallib rc={p.returncode} {p.stderr.strip()[:200]}", flush=True)
PY
cd "$O" && diff -rq r1 r2 && echo "RUNS IDENTICAL"
find . -type f | sort | xargs shasum -a 256
# a tarball of everything did not reach the log; ship the files the comparison needs one at a time
for f in r1/fixture-macos r1/fixture-ios r1/compute-macos-m40 r1/render-macos r1/mesh-visionos r1/lab-macos r1/lab-ios r1/pipeline-macos; do
  for e in air metallib; do echo "=== F525 $f.$e"; base64 < $f.$e | fold -w 160; echo "=== F525 END"; done
done
