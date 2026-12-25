#!/usr/bin/env python3
"""4.INIX-597: run actool under dxrun on the probe catalogues of docs/research/artifacts/inix-528/oracle-xcode27/probe/actool and compare with the Mac oracle.

  python3 -I scripts/darwinuser/actool_batch.py [--platforms appletvos,watchos,xros] [--cases control-image,m-levels] [--timeout 240] [--retry 1] > results.txt

The catalogues are copied to the Mac runner's paths inside the Darwin root, because actool writes its input and output paths into the log.
Only their Contents.json files are committed. The images are put back the way scripts/metal-wine/texture_probe_mac.sh placed them: swatch.png and
odd.png (scripts/metal-wine/texture_fixtures.py) in each set, or odd.png and the committed half.png in a mipmap set whose levels name half.png.
DXRUN and DXROOT select the build and the root, as for run.sh. A line reads: case platform rc seconds car= plist= log=.
car uses oracle_eq.py car (EQ, EQ-IR, none when neither side wrote one). plist and log are compared after removing the oracle's one extra trailing newline; the log also without the NOISE lines."""
import argparse, os, shutil, subprocess, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import oracle_eq
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "metal-wine"))
import texture_fixtures

REPO = os.path.dirname(os.path.dirname(HERE))
ORACLE = os.path.join(REPO, "docs/research/artifacts/inix-528/oracle-xcode27/probe/actool")
MAC = os.environ.get("INIX_MAC_RUNNER_ROOT", "/Users/runner/work/iNIX/iNIX") + "/out/actool"
# stderr lines with no Mac counterpart: no Metal device (IOMainPort, the car's IR-120(sw)), and no CoreSimulator service or simulator disk
NOISE = (b"IOMainPort failed", b"CoreSim", b"SimDisk")
TOOL = "/Applications/Xcode_27.app/Contents/Developer/usr/bin/actool"


def images(fx, cat):
    """Copy the probe's images into every leaf set of the catalogue cat (fx holds swatch.png and odd.png)."""
    for d, subs, files in os.walk(cat):
        if d == cat or "Contents.json" not in files or any("." in s for s in subs): continue
        names = ("odd.png", "half.png") if "half.png" in open(os.path.join(d, "Contents.json")).read() else ("swatch.png", "odd.png")
        for n in names: shutil.copy(os.path.join(ORACLE if n == "half.png" else fx, n), d)


def run_one(root, case, plat, timeout, fx):
    src = f"{ORACLE}/in/{case}/X.xcassets"; din = f"{root}{MAC}/in/{case}"
    shutil.rmtree(din, ignore_errors=True); os.makedirs(din); shutil.copytree(src, din + "/X.xcassets"); images(fx, din + "/X.xcassets")
    out = f"{MAC}/out/{case}-{plat}"; hout = root + out
    shutil.rmtree(hout, ignore_errors=True); os.makedirs(hout)
    cmd = ["sh", f"{HERE}/run.sh", str(timeout), TOOL, "--output-format", "human-readable-text", "--notices", "--warnings", "--errors", "--platform", plat,
           "--minimum-deployment-target", "17.0", "--compile", out, "--output-partial-info-plist", out + "/p.plist", f"{MAC}/in/{case}/X.xcassets"]
    t = time.time()
    with open(hout + "/actool.log", "wb") as log: rc = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT).returncode
    secs = int(time.time() - t); o = f"{ORACLE}/out/{case}-{plat}"
    oc, hc = os.path.exists(o + "/Assets.car"), os.path.exists(hout + "/Assets.car")
    car = oracle_eq.car(hout + "/Assets.car", o + "/Assets.car") if oc and hc else "none" if not oc and not hc else "MISSING" if oc else "EXTRA"

    def same(n):
        a, b = hout + "/" + n, o + "/" + n
        if not os.path.exists(a) or not os.path.exists(b): return "none" if not os.path.exists(a) and not os.path.exists(b) else "DIFF"
        mine = b"\n".join(l for l in open(a, "rb").read().split(b"\n") if not any(k in l for k in NOISE))
        return "EQ" if mine.rstrip(b"\n") == open(b, "rb").read().rstrip(b"\n") else "DIFF"
    return f"{case} {plat} rc={rc} {secs}s car={car} plist={same('p.plist')} log={same('actool.log')}"


def same(r):
    return (" car=EQ" in r or " car=none" in r) and " plist=EQ" in r and " log=EQ" in r


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--platforms", default="appletvos,watchos,xros"); ap.add_argument("--cases", default=""); ap.add_argument("--timeout", type=int, default=240)
    ap.add_argument("--retry", type=int, default=1, help="run a case that differs once more (under qemu-user a run now and then stops early)")
    a = ap.parse_args()
    root = os.environ.get("DXROOT", "/var/tmp/inix-596/root")
    plats = a.platforms.split(","); want = set(a.cases.split(",")) if a.cases else None
    cases = sorted(d for d in os.listdir(ORACLE + "/in") if not d.startswith("y-"))
    ok = n = 0
    fx = os.path.join(root, "private/tmp/inix-actool-fixtures"); texture_fixtures.write(fx)
    for c in cases:
        if want and c not in want: continue
        for p in plats:
            if not os.path.isdir(f"{ORACLE}/out/{c}-{p}"): continue
            r = run_one(root, c, p, a.timeout, fx)
            if not same(r) and a.retry: r = run_one(root, c, p, a.timeout, fx) + " (second run)"
            print(r, flush=True); n += 1; ok += same(r)
    print(f"# {ok}/{n} equal (car EQ or EQ-IR or none, plist and log EQ)")


if __name__ == "__main__":
    main()
