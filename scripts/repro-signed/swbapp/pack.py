#!/usr/bin/env python3 -I
"""INIX-420: sign an `.app` that Swift Build built and package it, as scripts/repro-signed/build.py does for the other backends.

  pack.py --app ResApp.app --ident IDENT_DIR --rcodesign BIN --out DIR [--signing-time RFC3339]   -> DIR/out/{ResApp.xcarchive,export/ResApp.ipa,ResApp.dmg}, DIR/sha256.json

Swift Build's own ad hoc seal (CodeSign through the stand-in) is dropped first (`_CodeSignature`; rcodesign replaces the signature inside the executable).
The `.app` goes into an `.xcarchive` (scripts/bundle layout), is signed there with the development identity of ident.py and the entitlements of its
profile, exported as `.ipa`, and signed again as the content of a `.dmg` (UDIF with the signature in the koly trailer). The dmg holds the iOS `.app`: package_pif.py
writes iOS applications only, so there is no Swift Build macOS `.app` here.
"""
import argparse, datetime, glob, hashlib, json, os, plistlib, shutil, subprocess, sys
H = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(H, "..", "..", "bundle"))
from assemble import export_ipa, make_macos_dmg
from common import slices


def sh(argv, **kw):
    p = subprocess.run(argv, capture_output=True, **kw)
    if p.returncode: sys.exit(f"FAILED {argv[:3]}: {p.stderr.decode(errors='replace')[-600:]}")
    return p.stdout


def pack(app, ident, rcodesign, out, signing_time="2023-11-14T22:13:20Z", team="TESTTEAM01"):
    out = os.path.abspath(out); shutil.rmtree(out, ignore_errors=True); os.makedirs(out + "/out")
    name = os.path.basename(app)[:-4]; arc = f"{out}/out/{name}.xcarchive"; iapp = f"{arc}/Products/Applications/{name}.app"
    os.makedirs(os.path.dirname(iapp)); shutil.copytree(app, iapp, symlinks=True)
    shutil.rmtree(iapp + "/_CodeSignature", ignore_errors=True)
    info = plistlib.load(open(iapp + "/Info.plist", "rb")); exe = f"{iapp}/{info['CFBundleExecutable']}"
    props = {"ApplicationPath": f"Applications/{name}.app", "Architectures": [s[0] for s in slices(exe)], "CFBundleIdentifier": info["CFBundleIdentifier"],
             "CFBundleShortVersionString": info.get("CFBundleShortVersionString", "1.0"), "CFBundleVersion": info.get("CFBundleVersion", "1"),
             "SigningIdentity": "Apple Development: Test Developer (TESTTEAM01)", "Team": team}
    with open(arc + "/Info.plist", "wb") as f: plistlib.dump({"ApplicationProperties": props, "ArchiveVersion": 2, "CreationDate": datetime.datetime(2025, 1, 1), "Name": name, "SchemeName": name}, f, fmt=plistlib.FMT_XML)
    prof = glob.glob(ident + "/*.mobileprovision")[0]; shutil.copy(prof, iapp + "/embedded.mobileprovision")
    ent = out + "/ent.plist"; plistlib.dump(plistlib.loads(sh(["openssl", "cms", "-verify", "-noverify", "-inform", "DER", "-in", prof]))["Entitlements"], open(ent, "wb"))
    pem = [f"--pem-file={ident}/{p}" for p in ("dev.pem", "dev.key", "wwdr.pem")]
    sign = lambda path, extra=(): sh([rcodesign, "sign", *pem, "--timestamp-url", "none", "--signing-time", signing_time, *extra, path])
    sign(iapp, ["-e", ent])
    export_ipa(arc, out + "/out/export")
    dmg = make_macos_dmg(iapp, f"{out}/out/{name}.dmg"); sign(dmg)
    res = {os.path.relpath(os.path.join(dp, n), out + "/out"): hashlib.sha256(open(os.path.join(dp, n), "rb").read()).hexdigest() for dp, _, fn in os.walk(out + "/out") for n in fn}
    json.dump(dict(sorted(res.items())), open(out + "/sha256.json", "w"), indent=1)
    return res


if __name__ == "__main__":
    a = argparse.ArgumentParser(); a.add_argument("--app"); a.add_argument("--ident"); a.add_argument("--rcodesign"); a.add_argument("--out"); a.add_argument("--signing-time", default="2023-11-14T22:13:20Z"); a = a.parse_args()
    if not (a.app and a.ident and a.rcodesign and a.out): sys.exit(__doc__)
    r = pack(a.app, a.ident, a.rcodesign, a.out, a.signing_time); print(f"packed {len(r)} files in {a.out}")
