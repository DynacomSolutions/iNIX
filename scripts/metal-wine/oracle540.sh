#!/bin/bash
# 4.INIX-540: compile every .metal of examples/metal-real-corpus (pins.json) with the Mac's xcrun metal and metallib, for macosx and iphoneos, and print one line each:
#   RESULT <project>/<file> <sdk> metal=<rc> metallib=<rc> sha256=<hash of the library> size=<bytes> | <first error line>
# The libraries and .air files are printed gzipped and base64 between markers (macosx for every file, or only the names in SHIP="<project>/<file>:<sdk> ...").
# Run by xctest-oracle.yml (script=this file, runner=xcode26|xcode27).
set +e
cd "$(dirname "$0")/../.."
R=$PWD; O=$R/out540; rm -rf "$O"; mkdir -p "$O"
xcodebuild -version; xcrun metal --version >/dev/null 2>&1 || { xcodebuild -downloadComponent MetalToolchain 2>&1 | tail -5; }
xcrun metal --version
python3 - "$R" "$O" "${SHIP:-}" <<'PY'
import json, os, subprocess, sys, hashlib, base64
R, O, ship = sys.argv[1], sys.argv[2], sys.argv[3].split()
C = os.path.join(R, "examples/metal-real-corpus"); pins = json.load(open(os.path.join(C, "pins.json")))
for p in pins["projects"]:
    root = os.path.join(C, p["name"])
    inc = {root}
    for f in p["files"] + p.get("headers", []): inc.add(os.path.dirname(os.path.join(root, f["path"])))
    flags = [x for d in sorted(inc) for x in ("-I", d)]
    for f in p["files"]:
        key = f"{p['name']}/{f['path']}"
        for sdk in ("macosx", "iphoneos"):
            stem = os.path.join(O, hashlib.md5((key + sdk).encode()).hexdigest())
            a = subprocess.run(["xcrun", "-sdk", sdk, "metal", *flags, "-c", os.path.join(root, f["path"]), "-o", stem + ".air"], capture_output=True, text=True, cwd=os.path.dirname(os.path.join(root, f["path"])))
            ml, sha, size, err = "-", "-", 0, a.stderr.strip().splitlines()
            if a.returncode == 0:
                b = subprocess.run(["xcrun", "-sdk", sdk, "metallib", stem + ".air", "-o", stem + ".metallib"], capture_output=True, text=True)
                ml = b.returncode
                if b.returncode == 0:
                    data = open(stem + ".metallib", "rb").read(); sha = hashlib.sha256(data).hexdigest(); size = len(data)
                else: err = b.stderr.strip().splitlines()
            first = next((l for l in err if "error" in l), err[0] if err else "")
            print(f"RESULT {key} {sdk} metal={a.returncode} metallib={ml} sha256={sha} size={size} | {first[:300]}", flush=True)
            if (f"{key}:{sdk}" in ship or (not ship and sdk == "macosx")) and a.returncode == 0 and ml == 0:
                import gzip, textwrap
                for ext in (".air", ".metallib"):
                    print(f"=== F540 {key}:{sdk}{ext}")
                    print("\n".join(textwrap.wrap(base64.b64encode(gzip.compress(open(stem + ext, "rb").read(), 9, mtime=0)).decode(), 200)))
                    print("=== F540 END", flush=True)
PY
