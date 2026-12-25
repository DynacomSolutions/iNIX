#!/usr/bin/env python3
"""9.INIX-643: run Apple's actool of one Xcode release under dxrun (Linux, no Mac) over every asset symbol probe of compare_symbols_569.py and compare
GeneratedAssetSymbols.swift, GeneratedAssetSymbols.h, GeneratedAssetSymbols-Index.plist and the exit code byte for byte with the Xcode 27.0 Mac captures
(examples/asset-oracle-xcode27/symbols/sym, actool-oracle.yml scopes `symbols` and `symbols122b`).

  python3 -I scripts/darwinuser/sym643.py --app Xcode_27.1.app --work DIR [--seconds 300] [NAME...]

DXRUN and DXROOT name the dxrun build and the Darwin root (scripts/darwinuser/run.sh); the root must hold the app (fetchroot.sh with DXROOT_APP).
Inputs are copied under DXROOT<mac-runner-root> (examples/... and work/each/...), the oracle's checkout paths, so the catalogue
paths actool writes into the symbol index are the Mac's.
One line per case: NAME, then per file EQ, DIFF, MISSING (the Mac wrote it, dxrun did not), uncaptured (dxrun wrote it, the Mac job did not keep it) or none,
and rc=OK|DIFF. Exit 1 on any DIFF, MISSING or rc DIFF.
"""
import os, shutil, subprocess, sys, time

HERE = os.path.dirname(os.path.realpath(__file__)); ROOT = os.path.realpath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "scripts", "assets"))
import compare_symbols_569 as C  # noqa: E402

MAC = os.environ.get("INIX_MAC_RUNNER_ROOT", "/Users/runner/work/iNIX/iNIX")
REF = os.path.join(ROOT, "examples/asset-oracle-xcode27/symbols/sym")
FILES = ("GeneratedAssetSymbols.swift", "GeneratedAssetSymbols.h", "GeneratedAssetSymbols-Index.plist")


def main(argv):
    kw, only = {}, []
    while argv:
        a = argv.pop(0)
        if a.startswith("--"): kw[a] = argv.pop(0)
        else: only.append(a)
    app, work, secs = kw.get("--app", "Xcode_27.1.app"), os.path.abspath(kw["--work"]), kw.get("--seconds", "300")
    droot = os.environ["DXROOT"]; base = droot + MAC  # the Darwin path MAC is DXROOT/MAC on the host (dxrun looks in the root first)
    shutil.rmtree(base + "/sym643", ignore_errors=True); shutil.rmtree(base + "/examples", ignore_errors=True); shutil.rmtree(base + "/work/each", ignore_errors=True)  # work/<case> belongs to c552dx.py
    os.makedirs(work, exist_ok=True); tmp = os.path.join(work, "cases")
    cases = C.cases(tmp); bad = 0; out = open(os.path.join(work, "results.txt"), "w")
    for name, (plat, devs, mdt, extra, cats) in sorted(cases.items()):
        if only and name not in only: continue
        ref = os.path.join(REF, name)
        if not os.path.isdir(ref): continue  # no Mac capture of this case
        mc = []
        for c in cats:  # the Mac checkout is case insensitive (compare_symbols_569.macfs); the copy sits at the oracle's path, which the index names
            rel = os.path.relpath(c, tmp) if c.startswith(tmp + os.sep) else os.path.relpath(c, ROOT)
            rel = os.path.join("work", rel) if c.startswith(tmp + os.sep) else rel  # the workflow built the per-asset catalogues under work/each
            d = os.path.join(base, rel)
            if not os.path.isdir(d): C.macfs(c, d)
            mc.append(MAC + "/" + rel)
        o = os.path.join(base, "sym643", "out", name); os.makedirs(o + "/car", exist_ok=True); od = MAC + o[len(base):]
        cmd = [f"/Applications/{app}/Contents/Developer/usr/bin/actool", "--output-format", "human-readable-text", "--notices", "--warnings", "--errors", "--platform", plat]
        for d in devs: cmd += ["--target-device", d]
        cmd += ["--minimum-deployment-target", mdt, "--bundle-identifier", "com.example.symbols", "--compile", od + "/car",
                "--generate-swift-asset-symbols", od + "/GeneratedAssetSymbols.swift", "--generate-objc-asset-symbols", od + "/GeneratedAssetSymbols.h",
                "--generate-asset-symbol-index", od + "/GeneratedAssetSymbols-Index.plist", *extra, *mc]
        t0 = time.time()
        with open(o + "/actool.log", "wb") as lg:
            rc = subprocess.run(["sh", os.path.join(HERE, "run.sh"), secs, *cmd], stdout=lg, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL).returncode
        cols = []
        for f in FILES:
            a, b = os.path.join(o, f), os.path.join(ref, f)
            if os.path.exists(b): st = ("EQ" if open(a, "rb").read() == open(b, "rb").read() else "DIFF") if os.path.exists(a) else "MISSING"
            else: st = "uncaptured" if os.path.exists(a) else "none"  # the symbols122b job kept only the Swift file
            cols.append(f"{f.split('.')[-1] if f != FILES[2] else 'index'}={st}"); bad += st in ("DIFF", "MISSING")
        want = open(os.path.join(ref, "exit.txt")).read().strip() if os.path.exists(os.path.join(ref, "exit.txt")) else "?"
        rcs = "OK" if str(rc) == want or (rc != 0 and want not in ("0", "?")) else "DIFF"; bad += rcs == "DIFF"
        line = f"{name} rc={rc}/{want}:{rcs} {int(time.time() - t0)}s " + " ".join(cols)
        print(line, flush=True); out.write(line + "\n"); out.flush()
    out.write("DONE\n"); out.close()
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
