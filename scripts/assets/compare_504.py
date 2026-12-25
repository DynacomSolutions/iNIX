#!/usr/bin/env python3
"""4.INIX-504: the visionOS whole cars of actool-oracle.yml scope vision149 (1024 px solid image stack app icons), compiled by the Linux actool stand-in and compared with actool.

compare_504.py [--xcode 26|27] [--ref DIR] [--out FILE.json]
The reference is examples/asset-oracle (Xcode 26.0, actool 24127) or examples/asset-oracle-xcode27 (Xcode 27.0, actool 25098), or DIR when given (a directory written by
extract_oracle.py from a fresh vision149 job log). The committed oracle holds no car for v149-lab-mdt2 (5.5 MB); its SHA-256 from runs 41819742616 and 41819747966 stands in.
Every run is compiled with the arguments of that job (xros, vision, --app-icon AppIcon) and INIX_ACTOOL_STRICT=1, and ends as one of
  equal    the stand-in writes the same Assets.car, byte for byte, and the same partial Info.plist (as a property list);
  refused  the stand-in exits non-zero with an error line and writes no Assets.car;
  WRONG    anything else. The exit status is 1 when a run is WRONG or none was compared.
Python 3 standard library only."""
import hashlib, json, os, plistlib, shutil, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.normpath(os.path.join(HERE, "..", ".."))
STANDIN = os.path.join(ROOT, "scripts", "swiftbuild", "standins", "actool.py")
REF = {"26": os.path.join(ROOT, "examples", "asset-oracle"), "27": os.path.join(ROOT, "examples", "asset-oracle-xcode27")}
RUNS = {"v149-lab": ("1.0", "examples/visionos-lab/Assets.xcassets"), "v149-lab-mdt2": ("2.0", "examples/visionos-lab/Assets.xcassets"),
        "v149-two": ("1.0", "examples/asset-fixtures-vision/two.xcassets"), "v149-one": ("1.0", "examples/asset-fixtures-vision/one.xcassets")}
SHA = {("26", "v149-lab-mdt2"): "738fef76094354e0695c43818af8e2477f191d90fd479239e35d87b1c6a6d550",  # run 41819742616 (Xcode 26.0)
       ("27", "v149-lab-mdt2"): "9821321a33a740b100a309bc8b2adad7250e64f08ac820397f6c05bb2e72d92a"}  # run 41819747966 (Xcode 27.0)


def one(name, ref, xcode, tmp):
    mdt, cat = RUNS[name]; out = os.path.join(tmp, "o"); pl = os.path.join(tmp, "partial.plist")
    args = [sys.executable, "-I", STANDIN, "--compile", out, "--platform", "xros", "--minimum-deployment-target", mdt, "--target-device", "vision", "--app-icon", "AppIcon",
            "--output-format", "human-readable-text", "--notices", "--warnings", "--errors", "--output-partial-info-plist", pl, os.path.join(ROOT, cat)]
    r = subprocess.run(args, capture_output=True, text=True, env=dict(os.environ, INIX_ACTOOL_STRICT="1", INIX_ACTOOL_XCODE=xcode), timeout=900)
    car = os.path.join(out, "Assets.car"); rd = os.path.join(ref, name); lines = (r.stderr + r.stdout).splitlines()
    if r.returncode:
        err = next((l.split("error: ")[-1] for l in lines if ": error: " in l), None)
        if err and not os.path.exists(car) and "Traceback" not in r.stderr: return {"result": "refused", "why": err[:200]}
        return {"result": "WRONG", "why": f"exit {r.returncode} " + (lines[-1] if lines else "")[:200]}
    if not os.path.exists(car): return {"result": "WRONG", "why": "exit 0 without Assets.car"}
    mine = open(car, "rb").read(); want = os.path.join(rd, "car", "Assets.car")
    if os.path.exists(want):
        if mine != open(want, "rb").read(): return {"result": "WRONG", "why": f"Assets.car differs ({len(mine)} / {os.path.getsize(want)} bytes)"}
    elif (xcode, name) in SHA:
        if hashlib.sha256(mine).hexdigest() != SHA[xcode, name]: return {"result": "WRONG", "why": "Assets.car SHA-256 differs from the recorded actool car"}
    else: return {"result": "WRONG", "why": "no reference car"}
    wp = os.path.join(rd, "partial.plist")
    if os.path.exists(wp) and plistlib.loads(open(wp, "rb").read().strip()) != plistlib.load(open(pl, "rb")): return {"result": "WRONG", "why": "partial Info.plist differs"}
    return {"result": "equal", "bytes": len(mine), "sha256": hashlib.sha256(mine).hexdigest()}


def main(argv):
    xcode = argv[argv.index("--xcode") + 1] if "--xcode" in argv else "26"; out = argv[argv.index("--out") + 1] if "--out" in argv else None
    ref = argv[argv.index("--ref") + 1] if "--ref" in argv else REF[xcode]; res = {}
    for n in RUNS:
        if not os.path.isdir(os.path.join(ref, n)): continue
        tmp = tempfile.mkdtemp(prefix="c504-")
        try: res[n] = one(n, ref, xcode, tmp)
        finally: shutil.rmtree(tmp, True)
    for n, v in res.items(): print(f"{n:16} {v['result']:8} {v.get('why', '')}")
    c = {k: sum(v["result"] == k for v in res.values()) for k in ("equal", "refused", "WRONG")}
    print(f"compare_504 xcode {xcode}: runs {len(res)}, equal {c['equal']}, refused {c['refused']}, WRONG {c['WRONG']}")
    if out:
        with open(out, "w") as f: json.dump({"xcode": xcode, "runs": res, "counts": c}, f, indent=1, sort_keys=True); f.write("\n")
    return 1 if c["WRONG"] or not res else 0


if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
