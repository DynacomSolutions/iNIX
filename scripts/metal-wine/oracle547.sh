#!/bin/bash
# 4.INIX-547: the library `metal -o` (the driver link Swift Build runs for default.metallib) writes for every source of the 532 corpus (and, on Xcode 27, the 54 wide kernels of 4.INIX-530),
# next to the `metallib` tool's output, so that the reflection section can be read from many shapes. Run by xctest-oracle.yml (script=this file, runner=xcode26|xcode27). Always exits 0.
set +e
cd "$(dirname "$0")/../.."
R=$PWD; O=$R/out547; rm -rf "$O"; mkdir -p "$O"
xcodebuild -version; xcrun metal --version >/dev/null 2>&1 || { xcodebuild -downloadComponent MetalToolchain 2>&1 | tail -5; }
xcrun metal --version
XV=26; xcodebuild -version | grep -q "Xcode 27" && XV=27
python3 - "$R" "$O" "$XV" <<'PY'
import base64, hashlib, json, subprocess, sys, pathlib
R, O, XV = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]), sys.argv[3]
cases = json.loads((R / f"examples/metal-wine-corpus/cases-532-x{XV}.json").read_text())["cases"]
if XV == "27":
    for c in json.loads((R / "examples/metal-wine-corpus/cases-wide27.json").read_text())["cases"]:
        c = dict(c); c["id"] = "wide-" + c["id"]; c["sdk"] = "macosx" if c["id"].endswith("macosx") else "iphoneos"; cases.append(c)
for src in sorted((R / "examples/metal-reflection-probes").glob("*.metal")):  # reflection shapes the corpus lacks
    for sdk, flag in (("macosx", "-mmacosx-version-min=26.0"), ("iphoneos", "-mios-version-min=26.0")):
        cases.append({"id": f"rp-{src.stem}-{sdk}", "src": f"examples/metal-reflection-probes/{src.name}", "sdk": sdk, "args": [flag, "-std=metal3.2" if src.stem in ("vfunc", "vstage") else "-std=metal3.1"]})
for sdk, flag in (("macosx", "-mmacosx-version-min=26.0"), ("iphoneos", "-mios-version-min=26.0")):  # the language version against the metadata kinds of a mesh library
    cases.append({"id": f"rp4-vfunc-{sdk}", "src": "examples/metal-reflection-probes/vfunc.metal", "sdk": sdk, "args": [flag]})
    cases.append({"id": f"rp4-kattrs-{sdk}", "src": "examples/metal-reflection-probes/kattrs.metal", "sdk": sdk, "args": [flag]})
    cases.append({"id": f"rp32-mesh-{sdk}", "src": "examples/metal-wine-corpus/mesh.metal", "sdk": sdk, "args": [flag, "-std=metal3.2"]})
def emit(name, path):
    b = path.read_bytes(); print(f"=====BEGIN-FILE {name} {hashlib.sha256(b).hexdigest()} {len(b)}=====\n" + "\n".join(base64.b64encode(b).decode()[i:i + 100] for i in range(0, len(base64.b64encode(b)), 100)) + f"\n=====END-FILE {name}=====", flush=True)
for c in cases:
    a = O / f"{c['id']}.air"; d = O / f"{c['id']}-driver.metallib"
    p = subprocess.run(["xcrun", "-sdk", c["sdk"], "metal", *c["args"], "-c", str(R / c["src"]), "-o", str(a)], capture_output=True, text=True)
    if p.returncode: print(c["id"], "metal -c rc", p.returncode, p.stderr.strip()[:200]); continue
    p = subprocess.run(["xcrun", "-sdk", c["sdk"], "metal", *c["args"], "-o", str(d), str(a)], capture_output=True, text=True)
    print(c["id"], "metal -o rc", p.returncode, p.stderr.strip()[:200], flush=True)
    if p.returncode == 0:
        emit(c["id"] + "-driver.metallib", d); emit(c["id"] + ".air", a)
        d2 = O / f"{c['id']}-again.metallib"  # the same link again: is the UUID a function of the input?
        subprocess.run(["xcrun", "-sdk", c["sdk"], "metal", *c["args"], "-o", str(d2), str(a)], capture_output=True, text=True)
        print(c["id"], "relink identical:", d2.read_bytes() == d.read_bytes() if d2.exists() else "no output", flush=True)
        if d2.exists(): emit(c["id"] + "-again.metallib", d2)
        a2 = O / f"{c['id']}-moved.air"; d3 = O / f"{c['id']}-moved.metallib"  # the same air under another file name, linked to the first output name in another directory
        a2.write_bytes(a.read_bytes()); (O / "sub").mkdir(exist_ok=True); d4 = O / "sub" / f"{c['id']}-driver.metallib"
        subprocess.run(["xcrun", "-sdk", c["sdk"], "metal", *c["args"], "-o", str(d4), str(a2)], capture_output=True, text=True)
        if d4.exists(): emit(c["id"] + "-moved-driver.metallib", d4)
PY
echo "=== INIX-547 END"
