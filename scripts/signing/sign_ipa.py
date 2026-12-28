#!/usr/bin/env python3 -I
"""11.INIX-516: sign the app inside an .ipa with rcodesign on Linux and repack it (the `inix sign` stage).

  sign_ipa.py --rcodesign BIN [--p12-file F --p12-password-file F] [--profile F] [--entitlements F] IN.ipa OUT.ipa
  sign_ipa.py --watch-profiles DIR --p12-file F --p12-password-file F IN.ipa OUT.ipa

Without --p12-file the signature is ad hoc and is checked with adhoc.py (exit 1 and `REJECT: reason` if it fails). Extraction keeps Unix modes and symlinks;
repacking is assemble.make_ipa, so top-level folders other than Payload (SwiftSupport, Symbols) are kept.
"""
import argparse, datetime, glob, os, plistlib, shutil, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", "bundle"), os.path.join(HERE, "..", "lib")]
import safe_extract
from assemble import make_ipa

ap = argparse.ArgumentParser()
ap.add_argument("--rcodesign")
ap.add_argument("--watch-profiles", help="iOS App Store profiles for the watch-only iPhone container, watch app and extensions")
for o in ("p12-file", "p12-password-file", "profile", "entitlements"): ap.add_argument("--" + o)
ap.add_argument("src"); ap.add_argument("out"); a = ap.parse_args()
if a.watch_profiles:
    if not a.p12_file or not a.p12_password_file or a.profile or a.entitlements:
        ap.error("--watch-profiles requires --p12-file and --p12-password-file and replaces --profile and --entitlements")
elif not a.rcodesign: ap.error("--rcodesign is required without --watch-profiles")


def sign_watch(app, work):
    """Use the same profile resolution, nested signing order and final checks as -exportArchive."""
    import export_archive as E
    try:
        E.W.require_store_app(app, signed=False)
        identity = E.Identity(a.p12_file, a.p12_password_file)
        archive = E.W.write_archive(app, os.path.join(work, "Watch.xcarchive"))
        support = os.path.join(work, "SwiftSupport")
        if os.path.lexists(support):
            E.W.guard_tree(support, "SwiftSupport")
            shutil.copytree(support, os.path.join(archive, "SwiftSupport"), symlinks=True)
        opts = {"method": "app-store-connect", "teamID": identity.team}
        ipa, _ = E.export(archive, os.path.join(work, "export"), opts, [identity], E.load_profiles(a.watch_profiles, None),
                          a.rcodesign, datetime.datetime.now(datetime.timezone.utc))
        shutil.copyfile(ipa, a.out)
    except (ValueError, OSError, E.Refusal, E.S.Reject) as e: sys.exit(f"REJECT: watch-only signing: {e}")


d = tempfile.mkdtemp(prefix="inix-sign-")
try:
    try:
        with safe_extract.open_zip(a.src) as z: safe_extract.extract_zip(z, d)
    except safe_extract.Unsafe as e: sys.exit(f"REJECT: {e}")
    apps = glob.glob(d + "/Payload/*.app")
    if len(apps) != 1: sys.exit("REJECT: an .ipa holds exactly one Payload/*.app")
    app = apps[0]
    if a.watch_profiles:
        sign_watch(app, d)
        print(a.out)
        sys.exit(0)
    if a.p12_file and os.path.isdir(os.path.join(app, "Watch")):
        with open(os.path.join(app, "Info.plist"), "rb") as f:
            if plistlib.load(f).get("ITSWatchOnlyContainer") is True:
                sys.exit("REJECT: a watch-only iPhone container needs --watch-profiles DIR (watch_profiles) with a store profile for each bundle")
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
