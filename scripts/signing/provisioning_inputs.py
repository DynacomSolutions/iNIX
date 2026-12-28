#!/usr/bin/env python3 -I
"""8.INIX-220: the provisioning inputs Xcode's IDE computes and Swift Build's console cannot (patch 0012 reads them from INIX_PROVISIONING_DIR).

  provisioning_inputs.py --profile F.mobileprovision --cert CERT.cer --out DIR [--root APPLE_ROOTS.pem]
  provisioning_inputs.py --self-test

Decodes the profile (CMS; signature verified when --root is given), requires that the signing certificate is one of its DeveloperCertificates and that it has not
expired, and writes DIR/inputs.json (identity hash and name, profile name/UUID, team, the profile's entitlements) and DIR/profile.mobileprovision (the file Swift Build embeds).
Build settings that must match: CODE_SIGN_IDENTITY = inputs.json codeSignIdentity, PROVISIONING_PROFILE_SPECIFIER = the profile name. No key material is read.
"""
import argparse, datetime, json, os, shutil, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import signlib as S

def build(profile, cert_der, out, root=None, now=None):
    now = now or datetime.datetime.now(datetime.timezone.utc)
    p = S.decode_profile(profile, root)
    if not isinstance(p, dict):
        raise S.Reject("profile payload is not a dictionary")
    certs = p.get("DeveloperCertificates")
    if not isinstance(certs, list):
        raise S.Reject("profile has missing or invalid DeveloperCertificates")
    team_ids = p.get("TeamIdentifier")
    if not isinstance(team_ids, list) or not all(isinstance(t, str) and t for t in team_ids):
        raise S.Reject("profile has missing or invalid TeamIdentifier")
    name = p.get("Name")
    if not isinstance(name, str) or not name:
        raise S.Reject("profile has missing or invalid Name")
    uuid = p.get("UUID")
    if not isinstance(uuid, str) or not uuid:
        raise S.Reject("profile has missing or invalid UUID")
    entitlements = p.get("Entitlements")
    if not isinstance(entitlements, dict):
        raise S.Reject("profile has missing or invalid Entitlements")
    pem = S.sh(["openssl", "x509", "-inform", "DER"], cert_der); ci = S.cert_info(pem)
    if not S.certificate_valid_at(ci["not_before"], ci["not_after"], now): raise S.Reject("signing certificate is not valid now")
    if ci["sha1"] not in {S.cert_info(S.sh(["openssl", "x509", "-inform", "DER"], bytes(c)))["sha1"] for c in certs}: raise S.Reject("the profile does not list the signing certificate")
    if p.get("ExpirationDate") is None: raise S.Reject("profile has no ExpirationDate")
    if not S.profile_valid_at(p["ExpirationDate"], now): raise S.Reject("profile has expired")
    if ci["team"] not in team_ids: raise S.Reject(f"certificate team {ci['team']} is not the profile team {team_ids}")
    os.makedirs(out, exist_ok=True)
    shutil.copyfile(profile, os.path.join(out, "profile.mobileprovision"))
    j = {"codeSignIdentity": ci["cn"].split(":")[0], "identityName": ci["cn"], "identityHash": ci["sha1"], "profileSpecifier": name, "profileName": name,
         "profileUUID": uuid, "teamID": ci["team"], "entitlements": entitlements}
    with open(os.path.join(out, "inputs.json"), "w") as inputs:
        json.dump(j, inputs, indent=1)
    return j

def self_test():
    with tempfile.TemporaryDirectory() as t:
        k, c, pf, pl = (os.path.join(t, n) for n in ("k", "c.pem", "p.mobileprovision", "p.plist"))
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", k, "-out", c, "-days", "30", "-subj", "/CN=Apple Distribution: Test (TEAM123456)/OU=TEAM123456"], check=True, capture_output=True)
        der = subprocess.run(["openssl", "x509", "-in", c, "-outform", "DER"], check=True, capture_output=True).stdout
        now = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)
        import plistlib
        def mk(certs, exp=datetime.datetime(2099, 1, 1)):
            open(pl, "wb").write(plistlib.dumps({"Name": "T", "UUID": "U", "TeamIdentifier": ["TEAM123456"], "ExpirationDate": exp, "DeveloperCertificates": certs, "Entitlements": {"application-identifier": "TEAM123456.x", "get-task-allow": False}}))
            subprocess.run(["openssl", "cms", "-sign", "-signer", c, "-inkey", k, "-in", pl, "-out", pf, "-outform", "DER", "-nodetach"], check=True, capture_output=True)
        mk([der]); j = build(pf, der, os.path.join(t, "o"))
        assert j["codeSignIdentity"] == "Apple Distribution" and j["teamID"] == "TEAM123456" and len(j["identityHash"]) == 40 and os.path.isfile(os.path.join(t, "o/profile.mobileprovision"))
        for what, fn, msg in (("other cert", lambda: mk([b"x"]) or build(pf, der, t + "/o2"), "does not list"), ("expired profile", lambda: mk([der], datetime.datetime(2000, 1, 1)) or build(pf, der, t + "/o3"), "expired"),
                              ("profile at exact expiry", lambda: mk([der], now.replace(tzinfo=None)) or build(pf, der, t + "/o4", now=now), "expired")):
            try: fn(); raise AssertionError(what + " accepted")
            except (S.Reject, subprocess.CalledProcessError) as e: assert what == "other cert" or msg in str(e), e
    print("self-test ok")

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--self-test", action="store_true"); ap.add_argument("--profile"); ap.add_argument("--cert"); ap.add_argument("--out"); ap.add_argument("--root")
    a = ap.parse_args()
    if a.self_test: self_test()
    else: print("wrote", list(build(a.profile, open(a.cert, "rb").read(), a.out, a.root)))
