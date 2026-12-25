#!/bin/bash
# 4.INIX-532: compile every source of cases-532-x$XV.json with the Mac's xcrun metal/metallib and ship all outputs through the log (base64 between markers), one pass.
# Run by xctest-oracle.yml (script=this file, runner=xcode26|xcode27). XV picks the case file: xcode27 runner -> 27.
set +e
cd "$(dirname "$0")/../.."
R=$PWD; O=$R/out532; rm -rf "$O"; mkdir -p "$O"
xcodebuild -version; xcrun metal --version >/dev/null 2>&1 || { xcodebuild -downloadComponent MetalToolchain 2>&1 | tail -5; }
xcrun metal --version; xcrun metallib --version
XV=26; xcodebuild -version | grep -q "Xcode 27" && XV=27
python3 - "$R" "$O" "$XV" <<'PY'
import json, subprocess, sys, pathlib
R, O, XV = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]), sys.argv[3]
for c in json.loads((R / f"examples/metal-wine-corpus/cases-532-x{XV}.json").read_text())["cases"]:
    a = O / f"{c['id']}.air"
    p = subprocess.run(["xcrun", "-sdk", c["sdk"], "metal", *c["args"], "-c", str(R / c["src"]), "-o", str(a)], capture_output=True, text=True)
    print(c["id"], "metal rc", p.returncode, p.stderr.strip()[:200], flush=True)
    if p.returncode == 0:
        p = subprocess.run(["xcrun", "-sdk", c["sdk"], "metallib", str(a), "-o", str(O / f"{c['id']}.metallib")], capture_output=True, text=True)
        print(c["id"], "metallib rc", p.returncode, p.stderr.strip()[:200], flush=True)
PY
cd "$O"
for f in *.air *.metallib; do echo "=== F532 $f"; base64 < "$f" | fold -w 160; echo "=== F532 END"; done
