#!/usr/bin/env python3 -I
"""11.INIX-516: sign the app inside an .ipa with rcodesign on Linux and repack it (the `inix sign` stage).

  sign_ipa.py --rcodesign BIN [--p12-file F --p12-password-file F] [--profile F] [--entitlements F] IN.ipa OUT.ipa

Without --p12-file the signature is ad hoc and is checked with adhoc.py (exit 1 and `REJECT: reason` if it fails). Extraction keeps Unix modes and symlinks;
repacking is assemble.make_ipa, so top-level folders other than Payload (SwiftSupport, Symbols) are kept.
"""
import argparse, glob, os, shutil, subprocess, sys, tempfile, zipfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", "bundle"), os.path.join(HERE, "..", "lib")]
import safe_extract
from assemble import make_ipa

ap = argparse.ArgumentParser()
ap.add_argument("--rcodesign", required=True)
for o in ("p12-file", "p12-password-file", "profile", "entitlements"): ap.add_argument("--" + o)
ap.add_argument("src"); ap.add_argument("out"); a = ap.parse_args()
d = tempfile.mkdtemp(prefix="inix-sign-")
try:
    try:
        with safe_extract.open_zip(a.src) as z: safe_extract.extract_zip(z, d)
    except safe_extract.Unsafe as e: sys.exit(f"REJECT: {e}")
    apps = glob.glob(d + "/Payload/*.app")
    if len(apps) != 1: sys.exit("REJECT: an .ipa holds exactly one Payload/*.app")
    app = apps[0]
    if a.profile: shutil.copy(a.profile, os.path.join(app, "embedded.mobileprovision"))  # before signing, so CodeResources seals it
    cmd = [a.rcodesign, "sign"]
    if a.p12_file: cmd += ["--p12-file", a.p12_file, "--timestamp-url", "none"] + (["--p12-password-file", a.p12_password_file] if a.p12_password_file else [])
    if a.entitlements: cmd += ["--entitlements-xml-file", a.entitlements]
    r = subprocess.run(cmd + [app], capture_output=True, text=True)
    if r.returncode: sys.exit("rcodesign sign failed: " + (r.stderr.strip().splitlines() or ["no output"])[-1])
    if not a.p12_file:
        v = subprocess.run([sys.executable, "-I", os.path.join(HERE, "adhoc.py"), "--rcodesign", a.rcodesign, app], capture_output=True, text=True)
        if v.returncode: sys.exit((v.stdout + v.stderr).strip().splitlines()[-1])
    extra = {n: os.path.join(d, n) for n in sorted(os.listdir(d)) if n != "Payload" and os.path.isdir(os.path.join(d, n))}
    make_ipa(app, a.out, extra)
    print(a.out)
finally:
    shutil.rmtree(d, ignore_errors=True)
