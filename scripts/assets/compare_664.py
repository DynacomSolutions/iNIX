#!/usr/bin/env python3
"""7.INIX-664: the tvOS catalogues of other asset kinds and other stack shapes (make_oracle_240.CASES664), compiled by the Linux actool stand-in and compared with actool.

compare_664.py [--xcode 26|27] [--out FILE.json] [CASE...]
The reference is examples/asset-oracle/c664 (Xcode 26.0, actool 24127) or examples/asset-oracle-xcode27/c664, captured by actool-oracle.yml scope tvos240 (see docs/research/inix-664-tvos-kinds.md).
Every case is compiled with the arguments of that job (appletvos, tv, 17.0, --app-icon Brand) and INIX_ACTOOL_STRICT=1, and ends as one of
  equal    actool exits 0 and the stand-in writes the same Assets.car, byte for byte, and the same partial Info.plist (as a property list);
  refused  the stand-in exits non-zero with an error line and writes no Assets.car (the reason is printed);
  WRONG    anything else: a car or plist that differs, a car actool did not write, or a crash. The exit status is 1 when a case is WRONG or none was compared.
Python 3 standard library only."""
import json, os, plistlib, shutil, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import make_oracle_240 as M
ROOT = os.path.normpath(os.path.join(HERE, "..", ".."))
STANDIN = os.path.join(ROOT, "scripts", "swiftbuild", "standins", "actool.py")
REF = {"26": os.path.join(ROOT, "examples", "asset-oracle", "c664"), "27": os.path.join(ROOT, "examples", "asset-oracle-xcode27", "c664")}


def one(name, ref, xcode, tmp):
    M.write(tmp, name, **M.CASES664[name]); out = os.path.join(tmp, "o"); pl = os.path.join(tmp, "partial.plist")
    args = [sys.executable, "-I", STANDIN, "--compile", out, "--platform", "appletvos", "--minimum-deployment-target", "17.0", "--target-device", "tv", "--app-icon", "Brand",
            "--output-format", "human-readable-text", "--notices", "--warnings", "--errors", "--output-partial-info-plist", pl, os.path.join(tmp, name + ".xcassets")]
    r = subprocess.run(args, capture_output=True, text=True, env=dict(os.environ, INIX_ACTOOL_STRICT="1", INIX_ACTOOL_XCODE=xcode), timeout=600)
    car = os.path.join(out, "Assets.car"); rd = os.path.join(ref, name)
    want_car = os.path.join(rd, "car", "Assets.car"); want_rc = int(open(os.path.join(rd, "exit.txt")).read().split()[0])
    lines = (r.stderr + r.stdout).splitlines()
    if r.returncode:
        err = next((l.split("error: ")[-1] for l in lines if ": error: " in l), None)
        if err and not os.path.exists(car) and "Traceback" not in r.stderr: return {"result": "refused", "why": err[:200]}
        return {"result": "WRONG", "why": f"exit {r.returncode} " + (lines[-1] if lines else "")[:200]}
    if os.path.exists(want_car) != os.path.exists(car): return {"result": "WRONG", "why": f"actool {'wrote' if os.path.exists(want_car) else 'wrote no'} Assets.car (exit {want_rc}), the stand-in {'did' if os.path.exists(car) else 'did not'}"}
    mine, theirs = (open(car, "rb").read(), open(want_car, "rb").read()) if os.path.exists(car) else (b"", b"")  # neither wrote a car: only the partial Info.plist is compared
    if mine != theirs: return {"result": "WRONG", "why": f"Assets.car differs ({len(mine)} / {len(theirs)} bytes)"}
    wp = os.path.join(rd, "partial.plist")
    if os.path.exists(wp) and plistlib.load(open(wp, "rb")) != plistlib.load(open(pl, "rb")): return {"result": "WRONG", "why": "partial Info.plist differs"}
    return {"result": "equal", "bytes": len(mine), "actool_exit": want_rc}


def run(xcode, names):
    ref = REF[xcode]; res = {}
    for n in names or [n for n in M.CASES664 if os.path.isfile(os.path.join(ref, n, "exit.txt"))]:
        tmp = tempfile.mkdtemp(prefix="c664-")
        try: res[n] = one(n, ref, xcode, tmp)
        finally: shutil.rmtree(tmp, True)
    return res


def main(argv):
    xcode = argv[argv.index("--xcode") + 1] if "--xcode" in argv else "26"; out = argv[argv.index("--out") + 1] if "--out" in argv else None
    names = [a for i, a in enumerate(argv) if not a.startswith("--") and (i == 0 or argv[i - 1] not in ("--xcode", "--out"))]
    res = run(xcode, names)
    for n, v in res.items(): print(f"{n:22} {v['result']:8} {v.get('why', '')}")
    c = {k: sum(v["result"] == k for v in res.values()) for k in ("equal", "refused", "WRONG")}
    print(f"compare_664 xcode {xcode}: cases {len(res)}, equal {c['equal']}, refused {c['refused']}, WRONG {c['WRONG']}")
    if out:
        with open(out, "w") as f: json.dump({"xcode": xcode, "cases": res, "counts": c}, f, indent=1, sort_keys=True); f.write("\n")
    return 1 if c["WRONG"] or not res else 0


if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
