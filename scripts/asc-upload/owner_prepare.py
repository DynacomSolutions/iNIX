#!/usr/bin/env python3
"""Owner-approved, run outside the agent (8.INIX-273/274): create what the four platforms still need for the throwaway app dev.inix.throwaway.

  python3 -I owner_prepare.py              real run (account writes, listed below)
  python3 -I owner_prepare.py --self-test  offline, fake client, no network

Account writes, each skipped when it already exists (or, for certificates, when the p12 is already in ~/.secrets):
  POST /v1/certificates  MAC_APP_DISTRIBUTION and MAC_INSTALLER_DISTRIBUTION (keys and CSRs generated locally, deleted afterwards)
  POST /v1/profiles      one TVOS_APP_STORE profile and one MAC_APP_STORE profile
Read only: the bundle ID (its platform is reported, never changed), the existing distribution certificate.
visionOS uses the IOS_APP_STORE profile already created: the API's ProfileType list has no visionOS value (Apple documentation, not tried here).
Results go to ~/.secrets as INIX_THROWAWAY_* after a backup. Prints step names, OK/FAIL, HTTP status and non-secret ids only.
"""
import base64, os, secrets, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import ascup as A

TVOS_NAME = "iNIX throwaway tvOS App Store"; MAC_NAME = "iNIX throwaway macOS App Store"
CERTS = (("MAC_APP_DISTRIBUTION", "INIX_THROWAWAY_MAC_APP"), ("MAC_INSTALLER_DISTRIBUTION", "INIX_THROWAWAY_MAC_INSTALLER"))

def openssl(*a, **kw): return subprocess.run(["openssl", *a], capture_output=True, check=True, **kw)

def new_cert(svc, ctype, keydir):
    """Key + CSR locally, POST /certificates, return (certificate id, p12 bytes, password). Key files are removed before returning."""
    key, csr = os.path.join(keydir, "mac.key"), os.path.join(keydir, "mac.csr")
    try:
        openssl("req", "-new", "-newkey", "rsa:2048", "-nodes", "-keyout", key, "-out", csr, "-subj", "/CN=iNIX throwaway/O=iNIX/C=GB"); os.chmod(key, 0o600)
        body = {"data": {"type": "certificates", "attributes": {"certificateType": ctype, "csrContent": open(csr).read()}}}
        d = svc.req("POST", "/certificates", body)[1]["data"]
        pem = openssl("x509", "-inform", "DER", input=base64.b64decode(d["attributes"]["certificateContent"])).stdout
        cpem = os.path.join(keydir, "mac.pem"); A.write_private(cpem, pem)
        pw = secrets.token_urlsafe(24); p12 = os.path.join(keydir, "mac.p12")
        # 3DES/SHA1 like Keychain Access exports: the widest tool compatibility (rcodesign, Security framework)
        subprocess.run(["openssl", "pkcs12", "-export", "-inkey", key, "-in", cpem, "-out", p12, "-passout", "env:P12OUT", "-certpbe", "PBE-SHA1-3DES", "-keypbe", "PBE-SHA1-3DES", "-macalg", "sha1"],
                       env={**os.environ, "P12OUT": pw}, capture_output=True, check=True)
        return d["id"], open(p12, "rb").read(), pw
    finally:
        for f in ("mac.key", "mac.csr", "mac.pem", "mac.p12"):
            try: os.remove(os.path.join(keydir, f))
            except FileNotFoundError: pass

def run(svc, leaf_pub, sec, keydir):
    S = A.read_secrets(sec, ("INIX_THROWAWAY_",)); backup = A.backup_name(sec); first = [True]
    def save(vals):
        A.update_secrets(sec, vals, backup if first[0] else None); first[0] = False; S.update(vals)
    b = A.find_exact(svc, "bundleIds", "identifier", A.BUNDLE)
    if not b: A.say("bundle ID", False, A.BUNDLE + " is not registered; run owner_register first"); return 1
    bid = b[0]["id"]; plat = b[0]["attributes"].get("platform"); A.say("bundle ID", True, f"id={bid} platform={plat}")
    if plat == "IOS": A.note("bundle ID platform is IOS; Apple may refuse the macOS profile. The API cannot change a platform: set it to Universal in the Developer portal if the macOS profile step fails.")
    cid = A.dist_cert_id(svc, leaf_pub)
    if not cid: A.say("match distribution certificate", False, "no certificate matches the p12; aborted"); return 1
    A.say("match distribution certificate", True, f"id={cid}")
    A.note("visionOS: use the IOS_APP_STORE profile (no visionOS profile type in the API)")
    # certificates first: the Mac profile needs the app certificate
    ids = {}
    for ctype, pre in CERTS:
        if S.get(pre + "_P12_BASE64") and S.get(pre + "_P12_PASSWORD") and S.get(pre + "_CERT_ID"): ids[pre] = S[pre + "_CERT_ID"]; A.say(ctype, True, f"already in secrets id={ids[pre]}"); continue
        try: i, p12, pw = new_cert(svc, ctype, keydir)
        except A.AscError as e: A.say(ctype, False, str(e)); return 1
        save({pre + "_P12_BASE64": base64.b64encode(p12).decode(), pre + "_P12_PASSWORD": pw, pre + "_CERT_ID": i}); ids[pre] = i; A.say(ctype, True, f"created HTTP 201 id={i}")
    for name, kind, cert, key in ((TVOS_NAME, "TVOS_APP_STORE", cid, "INIX_THROWAWAY_TVOS_APPSTORE_PROFILE"), (MAC_NAME, "MAC_APP_STORE", ids["INIX_THROWAWAY_MAC_APP"], "INIX_THROWAWAY_MAC_APPSTORE_PROFILE")):
        f = A.find_exact(svc, "profiles", "name", name)
        if f and f[0]["attributes"]["profileType"] == kind and f[0]["attributes"]["profileState"] == "ACTIVE": p = f[0]; how = "exists"
        elif f: A.say(kind, False, "a profile with that name exists but is not an ACTIVE " + kind); return 1
        else:
            try: p = A.post_profile(svc, name, bid, [cert], kind); how = "created HTTP 201"
            except A.AscError as e: A.say(kind, False, str(e)); return 1
        if "profileContent" not in p["attributes"]: p = svc.req("GET", f"/profiles/{p['id']}")[1]["data"]
        save({key + "_BASE64": p["attributes"]["profileContent"], key + "_ID": p["id"]}); A.say(kind, True, f"{how} id={p['id']}")
    A.say("secrets", True, f"updated {os.path.basename(sec)} (mode 0600), backup {os.path.basename(backup)}"); return 0

def main():
    os.makedirs(A.KEYDIR, mode=0o700, exist_ok=True); p12 = os.path.join(A.KEYDIR, "dist.p12")
    try:
        svc = A.open_client(); A.write_private(p12, base64.b64decode(os.environ["INIX_APPLE_DISTRIBUTION_P12_BASE64"]))
        return run(svc, A.leaf_pub_from_p12(p12), A.SECRETS, A.KEYDIR)
    except Exception as e: A.say("run", False, type(e).__name__ + ": " + str(e).splitlines()[0][:200]); return 1
    finally: A.cleanup("dist.p12", "asc-api-key.p8", "mac.key", "mac.csr", "mac.pem", "mac.p12")

def self_test():
    import base64 as b64, contextlib, io, json, shutil, stat
    d = tempfile.mkdtemp(dir=os.path.dirname(os.path.abspath(__file__)), prefix="selftest-")
    try:
        P = lambda n: os.path.join(d, n)
        openssl("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-keyout", P("ca.key"), "-out", P("ca.pem"), "-subj", "/CN=fakeca", "-days", "2")
        mine = openssl("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-keyout", P("m.key"), "-out", P("m.pem"), "-subj", "/CN=m", "-days", "2") and openssl("x509", "-in", P("m.pem"), "-outform", "DER").stdout
        class Fake:
            def __init__(s, platform="UNIVERSAL", with_dist=True):
                s.writes = []; s.bundles = [{"id": "B1", "attributes": {"identifier": A.BUNDLE, "platform": platform}}]; s.profiles = []; s.certs = []
                if with_dist: s.certs.append({"id": "D1", "attributes": {"certificateType": "DISTRIBUTION", "certificateContent": b64.b64encode(mine).decode()}})
            def list(s, kind, query=""):
                assert " " not in query, query
                return {"bundleIds": s.bundles, "profiles": s.profiles, "certificates": s.certs}[kind]
            def req(s, method, path, body=None):
                if method == "GET": return 200, {"data": next(p for p in s.profiles if p["id"] == path.split("/")[-1])}
                s.writes.append(f"{method} {path}"); a = body["data"]["attributes"]
                if path == "/certificates":
                    assert "BEGIN CERTIFICATE REQUEST" in a["csrContent"]; open(P("r.csr"), "w").write(a["csrContent"])
                    der = openssl("x509", "-req", "-in", P("r.csr"), "-CA", P("ca.pem"), "-CAkey", P("ca.key"), "-CAcreateserial", "-days", "2", "-outform", "DER").stdout
                    c = {"id": "C%d" % len(s.certs), "attributes": {"certificateType": a["certificateType"], "certificateContent": b64.b64encode(der).decode()}}; s.certs.append(c); return 201, {"data": c}
                assert path == "/profiles" and body["data"]["relationships"]["devices"] == {"data": []}
                pr = {"id": "P%d" % len(s.profiles), "attributes": {"name": a["name"], "profileType": a["profileType"], "profileState": "ACTIVE", "profileContent": "PROFILEBYTES=="}}; s.profiles.append(pr); return 201, {"data": pr}
        sec = P("secrets"); lp = A.pubkey(mine)
        def go(svc, secpath=None, kd=None):
            buf = io.StringIO(); out = io.StringIO()
            with contextlib.redirect_stdout(buf): rc = run(svc, lp, secpath or sec, kd or d)
            return rc, buf.getvalue()
        # 1 fresh
        open(sec, "w").write("KEEP=1\n"); os.chmod(sec, 0o644); f = Fake(); rc, out = go(f)
        txt = open(sec).read(); S = A.read_secrets(sec, ("INIX_THROWAWAY_",))
        assert rc == 0 and [w.split()[1] for w in f.writes] == ["/certificates", "/certificates", "/profiles", "/profiles"], f.writes
        assert "KEEP=1" in txt and stat.S_IMODE(os.stat(sec).st_mode) == 0o600 and len([x for x in os.listdir(d) if x.startswith("secrets.bak.")]) == 1
        for pre in ("INIX_THROWAWAY_MAC_APP", "INIX_THROWAWAY_MAC_INSTALLER"):
            open(P("t.p12"), "wb").write(b64.b64decode(S[pre + "_P12_BASE64"]))
            r = subprocess.run(["openssl", "pkcs12", "-in", P("t.p12"), "-passin", "env:PW", "-nokeys"], env={**os.environ, "PW": S[pre + "_P12_PASSWORD"]}, capture_output=True); assert r.returncode == 0, r.stderr
        assert S["INIX_THROWAWAY_TVOS_APPSTORE_PROFILE_BASE64"] == "PROFILEBYTES==" and "P0" in S["INIX_THROWAWAY_TVOS_APPSTORE_PROFILE_ID"]
        assert not [x for x in os.listdir(d) if x.startswith("mac.")], "temp key files left behind"
        assert S["INIX_THROWAWAY_MAC_APP_P12_PASSWORD"] not in out and "PROFILEBYTES" not in out and "OK" in out
        # 2 idempotent: certificates in secrets, profiles exist, so no writes
        f.writes.clear(); rc, out = go(f); assert rc == 0 and f.writes == [], f.writes
        # 4 abort: no matching distribution certificate, bundle ID missing, wrong-type profile
        open(sec, "w").write("KEEP=1\n"); f = Fake(with_dist=False); rc, out = go(f); assert rc == 1 and f.writes == [] and "FAIL" in out
        f = Fake(); f.bundles = []; rc, out = go(f); assert rc == 1 and f.writes == []
        f = Fake(); f.profiles = [{"id": "X", "attributes": {"name": TVOS_NAME, "profileType": "IOS_APP_STORE", "profileState": "ACTIVE"}}]; rc, out = go(f); assert rc == 1 and "not an ACTIVE" in out
        # 5 IOS platform note
        open(sec, "w").write("KEEP=1\n"); f = Fake(platform="IOS"); rc, out = go(f); assert "platform is IOS" in out
        print("self-test owner_prepare: 5 scenarios pass (fresh, idempotent, aborts, p12 readable, no temp keys, no secrets printed)")
    finally: shutil.rmtree(d, ignore_errors=True)

if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: self_test()
    elif len(sys.argv) == 1: sys.exit(main())
    else: sys.exit("usage: owner_prepare.py [--self-test]")
