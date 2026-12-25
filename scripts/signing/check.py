#!/usr/bin/env python3
"""Check a PKCS#12 identity, a provisioning profile and an app's requested entitlements together (INIX-039).

  P12PASS=... python3 -I check.py (--p12 id.p12 | --cert leaf.pem) --profile x.mobileprovision --root apple-root.pem --bundle-id com.example.app \\
      --entitlements app.entitlements.plist [--udid UDID] [--team TEAM] [--password-env P12PASS]
Exit 0 and a JSON report on success; exit 1 and `REJECT: reason` otherwise. The password is read from the environment only.
"""
import argparse, datetime, json, plistlib, sys, tempfile
import signlib as S
LAST = ""  # first line of the last rejection reason, for tests

def main(argv=None):
    a = argparse.ArgumentParser()
    for n in ("profile", "root", "bundle-id", "entitlements"): a.add_argument("--" + n, required=True)
    a.add_argument("--p12"); a.add_argument("--cert", help="certificate PEM instead of --p12 (no private key, so no key-match check)")
    a.add_argument("--intermediate", help="extra untrusted intermediate PEM for chain building")
    a.add_argument("--udid"); a.add_argument("--team"); a.add_argument("--password-env", default="P12PASS"); a.add_argument("--now")
    a = a.parse_args(argv)
    now = datetime.datetime.fromisoformat(a.now).replace(tzinfo=datetime.timezone.utc) if a.now else datetime.datetime.now(datetime.timezone.utc)
    try:
        if bool(a.p12) == bool(a.cert): raise S.Reject("give exactly one of --p12 and --cert")
        if a.p12: cert, key, chain = S.import_p12(a.p12, a.password_env, None); S.key_matches(cert, key)
        else: cert, chain = open(a.cert, "rb").read(), b""
        S.verify_chain(cert, chain + (open(a.intermediate, "rb").read() if a.intermediate else b""), open(a.root, "rb").read(), now)
        rep = S.validate(S.decode_profile(a.profile, a.root), cert, a.bundle_id, plistlib.load(open(a.entitlements, "rb")), now, a.udid, a.team)
    except S.Reject as e:
        global LAST; LAST = str(e).splitlines()[0]
        print("REJECT:", e); return 1
    print(json.dumps(rep, indent=1)); return 0

if __name__ == "__main__": sys.exit(main())
