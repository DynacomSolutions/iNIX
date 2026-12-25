#!/usr/bin/env python3
"""9.INIX-643: run Apple's actool of one Xcode release under dxrun (Linux, no Mac) over the corpus552 catalogues (scripts/assets/make_oracle_552.py, Swift
Build's GenerateAssetSymbols `S` and CompileAssetCatalogVariant `C` command lines) and compare every file byte for byte with the Xcode 27.0 Mac captures
(examples/asset-oracle-xcode27/c552).

  python3 -I scripts/darwinuser/c552dx.py --app Xcode_27.1.app --work DIR [--seconds 300] [CASE...]

DXRUN and DXROOT as for scripts/darwinuser/run.sh. The catalogues are written under DXROOT<mac-runner-root>/work, the Mac run's
path, so the paths actool writes (dependency file, symbol index) are the Mac's. stdout.txt is not compared (compare_552.py SKIP: simulator noise lines);
exit codes are. The Mac job moved each car to <dir>/car/Assets.car next to an assetutil dump (not compared); a car is compared with car271.verdict. One line per case and run: each file EQ, EQ-IR or EQ-RELEASE (cars), DIFF (cars: the BOM blocks that differ), MISSING (the Mac wrote it) or EXTRA. Exit 1 on anything else.
"""
import os, shlex, shutil, subprocess, sys, time

HERE = os.path.dirname(os.path.realpath(__file__)); ROOT = os.path.realpath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "scripts", "assets")); sys.path.insert(0, HERE)
import make_oracle_552 as M  # noqa: E402
import compare_552 as C  # noqa: E402
import car271  # noqa: E402  (EQ-RELEASE: the 27.0 car but for the release name and CoreImage's "IR-120(sw)"; else oracle_eq.car's BOM blocks)

MAC = os.environ.get("INIX_MAC_RUNNER_ROOT", "/Users/runner/work/iNIX/iNIX") + "/work"
REF = os.path.join(ROOT, "examples/asset-oracle-xcode27/c552")


def main(argv):
    kw, only = {}, []
    while argv:
        a = argv.pop(0)
        if a.startswith("--"): kw[a] = argv.pop(0)
        else: only.append(a)
    app, work, secs = kw.get("--app", "Xcode_27.1.app"), os.path.abspath(kw["--work"]), kw.get("--seconds", "300")
    host = os.environ["DXROOT"] + MAC
    shutil.rmtree(host, ignore_errors=True); os.makedirs(work, exist_ok=True)
    names = only or list(M.CASES); M.main(host, names)
    out, bad = open(os.path.join(work, "results.txt"), "w"), 0
    for ln in open(os.path.join(host, "run.sh")).read().splitlines():
        if not ln.startswith("rc=0; xcrun actool "): continue
        argv = shlex.split(ln[len("rc=0; xcrun actool "):].split(" > ")[0].replace('"$W', '"' + MAC))
        o = os.path.dirname(argv[argv.index("--export-dependency-info") + 1]); n, r = o.split("/")[-2:]
        ho = host + o[len(MAC):]; os.makedirs(ho + "/products", exist_ok=True); os.makedirs(ho + "/thinned", exist_ok=True)
        t0 = time.time()
        with open(ho + "/stdout.txt", "wb") as f:
            rc = subprocess.run(["sh", os.path.join(HERE, "run.sh"), secs, f"/Applications/{app}/Contents/Developer/usr/bin/actool", *argv], stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL).returncode
        ref = os.path.join(REF, n, r); want = open(os.path.join(ref, "exit.txt")).read().strip()
        cols = [f"rc={rc}/{want}:" + ("OK" if str(rc) == want else "DIFF")]; bad += str(rc) != want
        mine = {f.replace("/Assets.car", "/car/Assets.car") if f.endswith("/Assets.car") else f: f for f in C.files(ho)}
        for f in sorted(set(mine) | set(C.files(ref))):
            if os.path.basename(f) in C.SKIP or f.endswith(".assetutil.json"): continue
            a, b = os.path.join(ho, mine.get(f, f)), os.path.join(ref, f)
            if os.path.exists(a) and os.path.exists(b):
                st = car271.verdict(a, b).replace(" ", "+") if f.endswith(".car") else "EQ" if open(a, "rb").read() == open(b, "rb").read() else "DIFF"
            else: st = "MISSING" if os.path.exists(b) else "EXTRA"
            cols.append(f"{f}={st}"); bad += st not in ("EQ", "EQ-IR", "EQ-RELEASE")
        line = f"{n} {r} {int(time.time() - t0)}s " + " ".join(cols); print(line, flush=True); out.write(line + "\n"); out.flush()
    out.write("DONE\n"); out.close()
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
