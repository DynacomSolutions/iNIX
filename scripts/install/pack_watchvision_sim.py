#!/usr/bin/env python3
"""Package the Linux-built watchOS and visionOS simulator labs as signed IPAs for 8.INIX-267. Linux only, Python 3.9 compatible, stdlib.

  pack_watchvision_sim.py --rcodesign BIN --out DIR [--zips examples/runtime-artefacts]
The inputs are the 10.INIX-259 simulator labs (WatchLab with its Complication extension, VisionLab). Each is signed ad hoc by the iNIX `codesign` stand-in (scripts/swiftbuild/standins/codesign.py,
rcodesign inside): nested code first, one call per bundle, and no entitlements, because the simulator refuses to spawn a binary whose signature carries them (8.INIX-424). The result is
`Payload/X.app` zipped by scripts/bundle/assemble.make_ipa. Prints the SHA-256 of each IPA.
"""
import argparse, glob, hashlib, os, shutil, subprocess, sys, tempfile, zipfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "bundle")); import assemble
STANDIN = os.path.join(HERE, "..", "swiftbuild", "standins", "codesign.py")
LABS = {"WatchLab-watchsimulator": "WatchLab-watchsimulator-arm64.zip", "VisionLab-xrsimulator": "VisionLab-xrsimulator-arm64.zip"}


def sign_tree(app, rcodesign):
    """Every .appex and .app below `app` deepest first, then `app`: one stand-in call each, no entitlements."""
    env = dict(os.environ, INIX_RCODESIGN=rcodesign)
    nested = sorted(glob.glob(app + "/**/*.appex", recursive=True) + glob.glob(app + "/**/*.app", recursive=True), key=lambda p: -p.count("/"))
    for p in nested + [app]: subprocess.run([sys.executable, "-I", STANDIN, "--force", "--sign", "-", p], env=env, check=True, capture_output=True)
    return len(nested) + 1


def pack(zipped, out, rcodesign):
    t = tempfile.mkdtemp(prefix="inix267-", dir=out)
    try:
        zipfile.ZipFile(zipped).extractall(t); app = glob.glob(t + "/*.app")[0]; n = sign_tree(app, rcodesign)
        ipa = assemble.make_ipa(app, os.path.join(out, os.path.basename(zipped).split("-arm64")[0] + ".ipa"))
        return ipa, n
    finally: shutil.rmtree(t, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--rcodesign", required=True); ap.add_argument("--out", required=True); ap.add_argument("--zips", default=os.path.join(HERE, "..", "..", "examples", "runtime-artefacts")); a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    for z in LABS.values():
        ipa, n = pack(os.path.join(a.zips, z), a.out, a.rcodesign); print(f"{os.path.basename(ipa)} {hashlib.sha256(open(ipa, 'rb').read()).hexdigest()} ({n} bundles signed)")


if __name__ == "__main__": main()
