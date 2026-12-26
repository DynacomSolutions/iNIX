#!/usr/bin/env python3
"""4.INIX-552: run the Linux actool stand-in over the corpus552 catalogues and compare every file with actool's (examples/asset-oracle/c552).

compare_552.py [--xcode 26|27] [--ref DIR] [CASE...]
Each case and run (S: GenerateAssetSymbols, C: CompileAssetCatalogVariant thinned, see make_oracle_552.py) ends as one of
  equal    the stand-in exits 0 and writes the same files, byte for byte (the runner's work path replaced by ours);
  equal-order  the same symbols, but for what actool leaves to chance (see loose);
  refused  the stand-in exits non-zero with an error and writes no output file;
  skipped  the run needs viraptor/actool (INIX_VIRAPTOR_ACTOOL) and the host has none;
  WRONG    anything else. The exit status is 1 when a run is WRONG.
"""
import os, plistlib, re, shutil, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import make_oracle_552 as M

ROOT = os.path.normpath(os.path.join(HERE, "../.."))
REF = {"26": os.path.join(ROOT, "examples/asset-oracle/c552"), "27": os.path.join(ROOT, "examples/asset-oracle-xcode27/c552")}
ACTOOL = os.path.join(ROOT, "scripts/swiftbuild/standins/actool.py")
RUNNER_ENV = os.environ.get("INIX_MAC_RUNNER_ROOT")
RUNNER_RE = re.compile(rb"/Users/[^/\s\x00]+/(?:[^/\s\x00]+/)*?iNIX/iNIX/work")
def norm_runner(b, work_b):
    if RUNNER_ENV:
        return b.replace((RUNNER_ENV + "/work").encode(), work_b)
    return RUNNER_RE.sub(lambda _: work_b, b)
SKIP = ("exit.txt", "stdout.txt")  # stdout carries simulator runtime noise lines (objc[...]) on some runs; the exit status is compared on its own


def files(d):
    return sorted(os.path.relpath(os.path.join(r, f), d) for r, _, fs in os.walk(d) for f in fs) if os.path.isdir(d) else []


def loose(ours, theirs, catalogue):
    """Are two symbol files the same but for what actool leaves to chance? That is the order of the sets with one leaf name, such as the layers "Content" of two image stacks, and the scratch catalogue with a random name that the
    large icon of a tvOS brand asset comes from: actool names its layers without the folder of the brand asset, and as the first or the last of the sets with their name (mo-u65lcr)."""
    if not ours.startswith(b"<?xml"):
        a, b = ([p.strip("\n") for p in t.decode().split("\n\n")] for t in (ours, theirs)); word = lambda p: re.sub(r"\W", "", p.split('"')[1].rsplit("/", 1)[-1]) if '"' in p else p
        return sorted(a) == sorted(b) and [word(p) for p in a if " resource namespace." not in p] == [word(p) for p in b if " resource namespace." not in p]  # a namespace stands where its first set is
    a, b = plistlib.loads(ours), plistlib.loads(theirs); leaf = lambda e: os.path.basename(e["relativePath"]); scratch = {e["relativePath"] for v in b.values() for e in v if "/Large-AppIcon-Scratch-" in e["catalogPath"]}
    for e in (e for d in (a, b) for v in d.values() for e in v):
        if (path := re.sub(r"^\./[^/]*\.brandassets/", "./", e["relativePath"])) in scratch: e.update(catalogPath=catalogue, relativePath=path)
    return a.keys() == b.keys() and all([leaf(e) for e in a[k]] == [leaf(e) for e in b[k]] and sorted(a[k], key=lambda e: sorted(e.items())) == sorted(b[k], key=lambda e: sorted(e.items())) for k in a)


def run(xcode, ref, names):
    work = tempfile.mkdtemp(prefix="c552-")
    M.main(work, names)
    script = open(os.path.join(work, "run.sh")).read().replace("xcrun actool", f'"{sys.executable}" -I "{ACTOOL}"').replace('W="$(cd "$(dirname "$0")" && pwd)"', f'W="{work}"')
    open(os.path.join(work, "run.sh"), "w").write(script)
    env = dict(os.environ, INIX_ACTOOL_XCODE=xcode)
    subprocess.run(["sh", os.path.join(work, "run.sh")], env=env, check=True)
    res = {}
    for n in names or M.CASES:
        for r in ("S", "C"):
            mine, theirs = os.path.join(work, "out", n, r), os.path.join(ref, n, r)
            rc = int(open(os.path.join(mine, "exit.txt")).read())
            out = [f for f in files(mine) if f not in SKIP]
            want = [f for f in files(theirs) if f not in SKIP and not f.endswith(".assetutil.json")]
            want = [f.replace("car/Assets.car", "Assets.car") for f in want]  # extract_oracle.py keeps cars under car/
            if rc:
                err = open(os.path.join(mine, "stdout.txt")).read().strip().splitlines()
                if any("INIX_VIRAPTOR_ACTOOL" in l for l in err): res[(n, r)] = ("skipped", "no viraptor/actool on this host"); continue
                res[(n, r)] = ("refused" if not out and any(": error: " in l for l in err) else "WRONG", err[-1] if err else "")
            elif sorted(out) != sorted(want):
                res[(n, r)] = ("WRONG", f"files {sorted(set(out) ^ set(want))}")
            else:
                bad, chance, catalogue = [], False, os.path.join(work, n, "in/Assets.xcassets")
                for f in want:
                    a = open(os.path.join(mine, f), "rb").read()
                    b = norm_runner(open(os.path.join(theirs, f.replace("Assets.car", "car/Assets.car") if f.endswith("Assets.car") else f), "rb").read(), work.encode())
                    if a == b: continue
                    if os.path.basename(f).startswith("GeneratedAssetSymbols") and loose(a, b, catalogue): chance = True
                    else: bad.append(f)
                ok = not bad and int(open(os.path.join(theirs, "exit.txt")).read()) == 0
                res[(n, r)] = ("equal-order" if ok and chance else "equal" if ok else "WRONG", f"differs {bad}" if bad else "")
    shutil.rmtree(work, ignore_errors=True)
    return res


def main(argv):
    xcode, ref, names = "26", None, []
    while argv:
        a = argv.pop(0)
        if a == "--xcode": xcode = argv.pop(0)
        elif a == "--ref": ref = argv.pop(0)
        else: names.append(a)
    res = run(xcode, ref or REF[xcode], names)
    for (n, r), (st, why) in sorted(res.items()):
        print(f"{n:15} {r} {st:11} {why}")
    counts = {k: sum(1 for v in res.values() if v[0] == k) for k in ("equal", "equal-order", "refused", "skipped", "WRONG")}
    print("compare_552:", ", ".join(f"{v} {k}" for k, v in counts.items()))
    return 1 if counts["WRONG"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
