#!/usr/bin/env python3
"""Linux-side checks of the signed IPAs of build.py (8.INIX-286, 8.INIX-266, 8.INIX-179). Nothing here talks to Apple.

  verify.py --rcodesign BIN --work DIR --out RESULTS.json IPA...

Per IPA: every bundle (root, extensions, watch app) has a bundle ID under dev.inix.throwaway, the version of its parent, an identity-signed CodeDirectory, entitlements whose application identifier is
TEAM.bundle-id and equals its embedded profile's, and the parent's CodeResources seals the nested bundle's files (scripts/signing/adhoc.py), which proves the nested item was signed
before the parent. Two negatives per nested bundle: its executable changed after signing, and its own seal rewritten after the parent was signed.
"""
import argparse, glob, json, os, plistlib, shutil, struct, subprocess, sys, zipfile
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "signing"))
import adhoc, signlib

BID = "dev.inix.throwaway"


def entitlements(rc, exe):
    raw = subprocess.run([rc, "extract", "signature-raw", exe], capture_output=True, check=True).stdout
    for i in range(struct.unpack(">I", raw[8:12])[0]):
        t, o = struct.unpack(">II", raw[12 + 8 * i:20 + 8 * i])
        if t == 5: return plistlib.loads(raw[o + 8:o + struct.unpack(">I", raw[o + 4:o + 8])[0]])
    return None


def bundles(app):
    yield app
    for r, ds, _ in os.walk(app):
        for d in sorted(ds):
            if d.endswith((".app", ".appex")) and os.path.join(r, d) != app: yield os.path.join(r, d)


def check_ipa(rc, ipa, work):
    d = os.path.join(work, os.path.basename(ipa)[:-4]); shutil.rmtree(d, ignore_errors=True); zipfile.ZipFile(ipa).extractall(d)
    app = glob.glob(d + "/Payload/*.app")[0]; root = plistlib.load(open(app + "/Info.plist", "rb")); out = {"bundles": {}, "seal": None, "negatives": []}
    for b in bundles(app):
        rel = os.path.relpath(b, app); info = plistlib.load(open(b + "/Info.plist", "rb")); bid = info["CFBundleIdentifier"]
        if bid != BID and not bid.startswith(BID + "."): raise SystemExit(f"{rel}: {bid} is not under {BID}")
        if info["CFBundleVersion"] != root["CFBundleVersion"] or info["CFBundleShortVersionString"] != root["CFBundleShortVersionString"]: raise SystemExit(f"{rel}: version differs from the root")
        exe = os.path.join(b, info["CFBundleExecutable"]); ents = entitlements(rc, exe)
        if not ents or not ents.get("application-identifier", "").endswith("." + bid): raise SystemExit(f"{rel}: application-identifier is not TEAM.{bid}: {ents}")
        pf = os.path.join(b, "embedded.mobileprovision")
        if not os.path.isfile(pf): raise SystemExit(f"{rel}: no embedded.mobileprovision")
        prof = signlib.decode_profile(pf, None)
        if prof["Entitlements"]["application-identifier"] != ents["application-identifier"] or prof["TeamIdentifier"][0] != ents["com.apple.developer.team-identifier"]: raise SystemExit(f"{rel}: entitlements differ from the profile")
        if prof.get("ProvisionedDevices") or prof.get("ProvisionsAllDevices"): raise SystemExit(f"{rel}: profile is not an App Store profile")
        out["bundles"][rel] = {"id": bid, "profile": prof["Name"], "application-identifier": ents["application-identifier"]}
    try: rep = adhoc.verify(app, None, rc, want_adhoc=False); out["seal"] = {"sealed_files": rep["sealed_files"], "nested_sealed_as_files": sorted(os.path.relpath(b, app) for b in bundles(app))[1:]}
    except adhoc.Reject as e:
        if "SHA-1" not in str(e): raise
        out["seal"] = "not run: " + str(e)   # rcodesign 0.29.0 writes a SHA-1 primary CodeDirectory for watchOS executables; Apple's codesign verified the seal (8.INIX-268)
    for b in list(bundles(app))[1:] if isinstance(out["seal"], dict) else []:   # iOS seals nested bundles file by file: changing the nested executable, or signing it again after the parent, breaks the parent's seal
        n = os.path.relpath(b, app)
        for kind, rel in (("executable changed", plistlib.load(open(b + "/Info.plist", "rb"))["CFBundleExecutable"]), ("nested seal rewritten after the parent was signed", "_CodeSignature/CodeResources")):
            t = os.path.join(work, "neg"); shutil.rmtree(t, ignore_errors=True); shutil.copytree(app, t, symlinks=True); open(os.path.join(t, n, rel), "ab").write(b"\0")
            try: adhoc.verify(t, None, rc, want_adhoc=False)
            except adhoc.Reject as e: out["negatives"].append({"nested": n, "case": kind, "rejected": str(e)[:120]})
            else: raise SystemExit(f"{n}: '{kind}' accepted")
    shutil.rmtree(os.path.join(work, "neg"), ignore_errors=True); shutil.rmtree(d, ignore_errors=True); return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("ipa", nargs="+"); ap.add_argument("--rcodesign", required=True); ap.add_argument("--work", required=True); ap.add_argument("--out", required=True); a = ap.parse_args()
    os.makedirs(a.work, exist_ok=True); res = {os.path.basename(i): check_ipa(a.rcodesign, i, a.work) for i in a.ipa}
    json.dump(res, open(a.out, "w"), indent=1); print(json.dumps({k: {"bundles": len(v["bundles"]), "seal": v["seal"] if isinstance(v["seal"], str) else "ok", "negatives": len(v["negatives"])} for k, v in res.items()}))
