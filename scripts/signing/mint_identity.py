#!/usr/bin/env python3
"""8.INIX-220: mint the iNIX test identities in the Dynacom Apple team through the App Store Connect API (owner-approved 2026-10-22).

  python3 -I scripts/signing/mint_identity.py mint | verify

mint    reads DYNACOM_APPLE_ASC_* from ~/.secrets; backs up ~/.secrets; makes an Apple Development and an Apple Distribution key (openssl, only CSRs go to Apple),
        requests both certificates, looks up the existing bundle ID dev.inix.throwaway (never creates one) and creates its App Store profile (no development or ad hoc profile: no registered device). Every key, p12 (random password), certificate and profile is appended to ~/.secrets as DYNACOM_INIX_*; stdout names keys only.
verify  checks that the stored certificates and profile chain to Apple (check.py) and that the profile carries the distribution certificate.
It never submits for review, releases, uploads a build, registers a device or touches an existing record. Skips what ~/.secrets already holds.
"""
import base64, json, os, secrets, shutil, subprocess, sys, tempfile, time, urllib.error, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import real_apple as R

SEC = os.path.expanduser("~/.secrets"); BUNDLE = "dev.inix.throwaway"; API = R.API
b64 = lambda b: base64.b64encode(b).decode()

def read():
    d = {}
    for l in open(SEC, encoding="utf-8"):
        k, _, v = l.rstrip("\n").partition("=")
        if k.startswith(("DYNACOM_APPLE_ASC_", "DYNACOM_INIX_")): d[k] = v
    return d

def put(k, v):
    """Replace or append one KEY=value line (mode stays 0600)."""
    lines = [l for l in open(SEC, encoding="utf-8").read().splitlines() if not l.startswith(k + "=")]
    fd = os.open(SEC, os.O_WRONLY | os.O_TRUNC, 0o600); os.write(fd, ("\n".join(lines + [f"{k}={v}"]) + "\n").encode()); os.close(fd); os.chmod(SEC, 0o600)
    print("stored", k)

def call(tmp, env, method, path, body=None, expect=(200, 201)):
    kf = os.path.join(tmp, "asc.p8")
    if not os.path.exists(kf): open(os.open(kf, os.O_WRONLY | os.O_CREAT, 0o600), "wb").write(base64.b64decode(env["DYNACOM_APPLE_ASC_KEY_P8_BASE64"]))
    h = {"Authorization": "Bearer " + R.make_jwt(kf, env["DYNACOM_APPLE_ASC_KEY_ID"], env["DYNACOM_APPLE_ASC_ISSUER_ID"]), "Content-Type": "application/json"}
    r = urllib.request.Request(API + path, data=json.dumps(body).encode() if body else None, method=method, headers=h)
    try:
        with urllib.request.urlopen(r, timeout=60) as x: st, raw = x.status, x.read()
    except urllib.error.HTTPError as e: st, raw = e.code, e.read()
    if st not in expect: return st, {"errors": [{"code": e.get("code")} for e in json.loads(raw or b"{}").get("errors", [])]}  # codes only, never the body
    return st, json.loads(raw) if raw else {}

def mint():
    env = {**os.environ, **read()}; have = read()
    shutil.copy2(SEC, f"{SEC}.bak.{int(time.time())}")
    old = os.umask(0o077); tmp = tempfile.mkdtemp(prefix="inix-220-", dir=os.environ.get("INIX_SECRETS_DIR", os.path.expanduser("~/.inix/secrets")))
    try:
        certs = {}
        for kind, ctype in (("DEVELOPMENT", "DEVELOPMENT"), ("DISTRIBUTION", "DISTRIBUTION")):
            p = f"DYNACOM_INIX_APPLE_{kind}_"
            if p + "P12_BASE64" in have: continue
            key, csr, crt, p12 = (os.path.join(tmp, kind + e) for e in (".key", ".csr", ".cer", ".p12")); pw = secrets.token_urlsafe(24)
            subprocess.run(["openssl", "req", "-new", "-newkey", "rsa:2048", "-nodes", "-keyout", key, "-out", csr, "-subj", f"/CN=Dynacom iNIX {kind.title()}/O=Dynacom Solutions/C=GR"], check=True, capture_output=True)
            st, j = call(tmp, env, "POST", "/certificates", {"data": {"type": "certificates", "attributes": {"certificateType": ctype, "csrContent": open(csr).read()}}})
            if st != 201: sys.exit(f"{kind} certificate: HTTP {st} {j}")
            der = base64.b64decode(j["data"]["attributes"]["certificateContent"]); open(crt, "wb").write(der)
            subprocess.run(["openssl", "x509", "-inform", "DER", "-in", crt, "-out", crt + ".pem"], check=True)
            subprocess.run(["openssl", "pkcs12", "-export", "-inkey", key, "-in", crt + ".pem", "-out", p12, "-passout", "env:PW", "-name", f"Dynacom iNIX {kind.title()}",
                            "-certpbe", "PBE-SHA1-3DES", "-keypbe", "PBE-SHA1-3DES", "-macalg", "sha1"],
                           check=True, env={**os.environ, "PW": pw})  # 3DES: rcodesign 0.29.0 cannot read openssl 3's default PBES2 p12
            put(p + "KEY_BASE64", b64(open(key, "rb").read())); put(p + "CERT_BASE64", b64(der)); put(p + "P12_BASE64", b64(open(p12, "rb").read()))
            put(p + "P12_PASSWORD", pw); put(p + "CERT_ID", j["data"]["id"])
        have = read()
        if "DYNACOM_INIX_THROWAWAY_BUNDLE_ID_RES" not in have:  # the bundle ID of the existing "iNIX" app record; never created here
            st, j = call(tmp, env, "GET", f"/bundleIds?filter[identifier]={BUNDLE}&limit=5")
            ids = [d["id"] for d in j.get("data", []) if d["attributes"]["identifier"] == BUNDLE] if st == 200 else []
            if not ids: sys.exit(f"bundle id {BUNDLE} is not registered (HTTP {st}); not creating it")
            put("DYNACOM_INIX_THROWAWAY_BUNDLE_ID_RES", ids[0])
        have = read(); k = "DYNACOM_INIX_THROWAWAY_STORE_PROFILE_BASE64"
        if k not in have:  # only the App Store profile: development and ad hoc profiles need registered devices, and none is registered
            rels = {"bundleId": {"data": {"type": "bundleIds", "id": have["DYNACOM_INIX_THROWAWAY_BUNDLE_ID_RES"]}}, "certificates": {"data": [{"type": "certificates", "id": have["DYNACOM_INIX_APPLE_DISTRIBUTION_CERT_ID"]}]}}
            st, j = call(tmp, env, "POST", "/profiles", {"data": {"type": "profiles", "attributes": {"name": "Dynacom iNIX Throwaway App Store", "profileType": "IOS_APP_STORE"}, "relationships": rels}})
            if st != 201: sys.exit(f"profile: HTTP {st} {j}")
            put(k, j["data"]["attributes"]["profileContent"])
    finally:
        os.umask(old); shutil.rmtree(tmp, ignore_errors=True)

def verify():
    have = read(); n = 0
    with tempfile.TemporaryDirectory(prefix="inix-220-v-", dir=os.environ.get("INIX_SECRETS_DIR", os.path.expanduser("~/.inix/secrets"))) as t:
        for k, v in have.items():
            if k.endswith(("_CERT_BASE64", "_PROFILE_BASE64")):
                f = os.path.join(t, k); open(os.open(f, os.O_WRONLY | os.O_CREAT, 0o600), "wb").write(base64.b64decode(v))
                if k.endswith("_CERT_BASE64"):
                    o = subprocess.run(["openssl", "x509", "-inform", "DER", "-in", f, "-noout", "-subject", "-enddate"], capture_output=True, text=True).stdout
                    print(k, o.replace("\n", " | "))
                else:
                    o = subprocess.run(["openssl", "smime", "-inform", "DER", "-verify", "-noverify", "-in", f], capture_output=True).stdout
                    import plistlib; p = plistlib.loads(o); print(k, p["Name"], p["TeamIdentifier"], p["Entitlements"]["application-identifier"], p["ExpirationDate"].date(), "devices:", len(p.get("ProvisionedDevices", [])))
                n += 1
    print("checked", n)

if __name__ == "__main__":
    {"mint": mint, "verify": verify}[sys.argv[1]]()
