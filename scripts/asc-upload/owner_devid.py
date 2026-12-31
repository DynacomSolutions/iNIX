#!/usr/bin/env python3
"""Owner-approved, run outside the agent (8.INIX-269): create a Developer ID Application certificate for notarisation.

  python3 -I owner_devid.py [--type application|installer]              real run (one account write, below)
  python3 -I owner_devid.py --self-test                               offline, fake client, no network, no ~/.secrets

Account write: POST /v1/certificates with certificateType DEVELOPER_ID_APPLICATION (default) or DEVELOPER_ID_INSTALLER (key and CSR generated locally and deleted afterwards).
Every API call uses the Dynacom admin key DYNACOM_APPLE_ASC_KEY_P8_BASE64, _KEY_ID and _ISSUER_ID (creating Developer ID certificates needs the Account Holder or an admin key).
Before the write, a read-only GET /v1/certificates?filter[certificateType]=<TYPE>&limit=5 prints only its HTTP status and the count, so the run shows which team the key reaches.
Skipped when ~/.secrets already holds the matching P12_BASE64 and P12_PASSWORD keys. If the API refuses the type, the HTTP status and Apple's error text
(ids removed) are printed and the run stops without touching ~/.secrets.
Result: ~/.secrets (backed up first, mode 0600) gets DYNACOM_APPLE_DEVELOPER_ID_{P12_BASE64,P12_PASSWORD,CERT_ID} (or DYNACOM_APPLE_DEVELOPER_ID_INSTALLER_* for --type installer). Prints step names, OK/FAIL and HTTP status only.
"""
import argparse, base64, os, re, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import ascup as A
from owner_prepare import new_cert, openssl

PRE = "DYNACOM_APPLE_DEVELOPER_ID_"
PRE_INSTALLER = "DYNACOM_APPLE_DEVELOPER_ID_INSTALLER_"
CERT_TYPES = {
    "application": ("DEVELOPER_ID_APPLICATION", PRE),
    "installer": ("DEVELOPER_ID_INSTALLER", PRE_INSTALLER),
}
KEYDIR = os.environ.get("INIX_SECRETS_DIR", os.path.expanduser("~/.inix/secrets/inix-269"))
IDS = re.compile(r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}|\b[0-9a-f]{32,}\b")

def redact(s): return IDS.sub("<id>", s)

def run(svc, sec, keydir, cert_type="DEVELOPER_ID_APPLICATION", prefix=PRE):
    S = A.read_secrets(sec, (prefix,))
    if S.get(prefix + "P12_BASE64") and S.get(prefix + "P12_PASSWORD"): A.say(cert_type, True, "already in secrets, nothing created"); return 0
    try:
        st, j = svc.req("GET", f"/certificates?filter[certificateType]={cert_type}&limit=5"); A.say("preflight GET /certificates", True, f"HTTP {st} existing {cert_type} certificates visible: {len(j.get('data', []))}")
    except A.AscError as e: A.say("preflight GET /certificates", False, redact(str(e)) + " (stopped; nothing written)"); return 1
    try: cid, p12, pw = new_cert(svc, cert_type, keydir)
    except A.AscError as e: A.say(cert_type, False, redact(str(e)) + " (stopped; nothing written to secrets)"); return 1
    A.update_secrets(sec, {prefix + "P12_BASE64": base64.b64encode(p12).decode(), prefix + "P12_PASSWORD": pw, prefix + "CERT_ID": cid}, A.backup_name(sec))
    A.say(cert_type, True, "created HTTP 201; p12 saved to " + os.path.basename(sec) + " (mode 0600, backup kept)"); return 0

def parse_args(argv=None):
    ap = argparse.ArgumentParser(description="Create a Developer ID Application or Installer certificate.")
    ap.add_argument("--type", choices=sorted(CERT_TYPES), default="application", help="Developer ID certificate kind")
    return ap.parse_args(argv)

def main(argv=None):
    args = parse_args(argv)
    cert_type, prefix = CERT_TYPES[args.type]
    A.KEYDIR = KEYDIR; os.makedirs(KEYDIR, mode=0o700, exist_ok=True)
    try: return run(A.open_dynacom_client(), A.SECRETS, KEYDIR, cert_type=cert_type, prefix=prefix)
    except Exception as e: A.say("run", False, redact(type(e).__name__ + ": " + str(e).splitlines()[0][:200])); return 1
    finally: A.cleanup("asc-api-key.p8", "mac.key", "mac.csr", "mac.pem", "mac.p12")

def self_test():
    import contextlib, io, shutil, stat
    d = tempfile.mkdtemp(dir=os.path.dirname(os.path.abspath(__file__)), prefix="selftest-")
    try:
        P = lambda n: os.path.join(d, n)
        openssl("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-keyout", P("ca.key"), "-out", P("ca.pem"), "-subj", "/CN=fakeca", "-days", "2")
        class Fake:
            def __init__(s, refuse=False, cert_type="DEVELOPER_ID_APPLICATION"): s.writes = []; s.reads = 0; s.refuse = refuse; s.cert_type = cert_type
            def req(s, method, path, body=None):
                if method == "GET": assert path == f"/certificates?filter[certificateType]={s.cert_type}&limit=5"; s.reads += 1; return 200, {"data": [{"id": "X1"}, {"id": "X2"}]}
                assert (method, path) == ("POST", "/certificates"); a = body["data"]["attributes"]; assert a["certificateType"] == s.cert_type and "BEGIN CERTIFICATE REQUEST" in a["csrContent"]
                s.writes.append(path)
                if s.refuse: raise A.AscError(403, "FORBIDDEN_ERROR Forbidden id 11111111-2222-3333-4444-555555555555 not allowed")
                open(P("r.csr"), "w").write(a["csrContent"])
                der = openssl("x509", "-req", "-in", P("r.csr"), "-CA", P("ca.pem"), "-CAkey", P("ca.key"), "-CAcreateserial", "-days", "2", "-outform", "DER").stdout
                return 201, {"data": {"id": "CERT1", "attributes": {"certificateContent": base64.b64encode(der).decode()}}}
        sec = P("secrets")
        def go(svc, cert_type="DEVELOPER_ID_APPLICATION", prefix=PRE):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf): rc = run(svc, sec, d, cert_type=cert_type, prefix=prefix)
            return rc, buf.getvalue()
        open(sec, "w").write("KEEP=1\n"); os.chmod(sec, 0o644)
        f = Fake(); rc, out = go(f); S = A.read_secrets(sec, (PRE,))
        assert rc == 0 and f.writes == ["/certificates"] and "KEEP=1" in open(sec).read() and stat.S_IMODE(os.stat(sec).st_mode) == 0o600
        assert len([x for x in os.listdir(d) if x.startswith("secrets.bak.")]) == 1 and S[PRE + "CERT_ID"] == "CERT1"
        open(P("t.p12"), "wb").write(base64.b64decode(S[PRE + "P12_BASE64"]))
        r = subprocess.run(["openssl", "pkcs12", "-in", P("t.p12"), "-passin", "env:PW", "-nodes"], env={**os.environ, "PW": S[PRE + "P12_PASSWORD"]}, capture_output=True); assert r.returncode == 0 and b"PRIVATE KEY" in r.stdout
        assert "count" not in out and "visible: 2" in out and "X1" not in out and PRE.startswith("DYNACOM_")
        assert S[PRE + "P12_PASSWORD"] not in out and S[PRE + "P12_BASE64"] not in out and not [x for x in os.listdir(d) if x.startswith("mac.")]
        f.writes.clear(); f.reads = 0; rc, out = go(f); assert rc == 0 and f.writes == [] and f.reads == 0 and "already in secrets" in out
        open(sec, "w").write("KEEP=1\n"); before = open(sec).read(); rc, out = go(Fake(refuse=True))
        assert rc == 1 and "HTTP 403" in out and "FORBIDDEN_ERROR" in out and "11111111" not in out and open(sec).read() == before
        # Verify CLI arg parsing and CERT_TYPES mapping (prevents mis-routing installer -> application)
        assert CERT_TYPES["application"] == ("DEVELOPER_ID_APPLICATION", PRE)
        assert CERT_TYPES["installer"] == ("DEVELOPER_ID_INSTALLER", PRE_INSTALLER)
        assert parse_args([]).type == "application"
        assert parse_args(["--type", "application"]).type == "application"
        assert parse_args(["--type", "installer"]).type == "installer"
        assert CERT_TYPES[parse_args(["--type", "installer"]).type] == ("DEVELOPER_ID_INSTALLER", PRE_INSTALLER)
        # DEVELOPER_ID_INSTALLER scenario (mo-03tg72)
        open(sec, "w").write("KEEP=1\n"); os.chmod(sec, 0o644)
        fi = Fake(cert_type="DEVELOPER_ID_INSTALLER"); rc, out = go(fi, cert_type="DEVELOPER_ID_INSTALLER", prefix=PRE_INSTALLER)
        SI = A.read_secrets(sec, (PRE_INSTALLER,))
        assert rc == 0 and fi.writes == ["/certificates"] and "DEVELOPER_ID_INSTALLER" in out and SI[PRE_INSTALLER + "CERT_ID"] == "CERT1"
        assert SI[PRE_INSTALLER + "P12_PASSWORD"] not in out and SI[PRE_INSTALLER + "P12_BASE64"] not in out
        fi.writes.clear(); fi.reads = 0; rc, out = go(fi, cert_type="DEVELOPER_ID_INSTALLER", prefix=PRE_INSTALLER)
        assert rc == 0 and fi.writes == [] and fi.reads == 0 and "already in secrets" in out
        open(sec, "w").write("KEEP=1\n"); before = open(sec).read(); rc, out = go(Fake(refuse=True, cert_type="DEVELOPER_ID_INSTALLER"), cert_type="DEVELOPER_ID_INSTALLER", prefix=PRE_INSTALLER)
        assert rc == 1 and "HTTP 403" in out and open(sec).read() == before
        # the Dynacom key reaches the client through the INIX_* names without touching the secrets file
        ks = P("ks"); open(ks, "w").write("DYNACOM_APPLE_ASC_KEY_P8_BASE64=" + base64.b64encode(b"PEM").decode() + "\nDYNACOM_APPLE_ASC_KEY_ID=KID\nDYNACOM_APPLE_ASC_ISSUER_ID=ISS\nINIX_APP_STORE_CONNECT_KEY_ID=OLD\n")
        old = A.KEYDIR; A.KEYDIR = d
        try: c = A.open_dynacom_client(ks); assert (c.kid, c.iss) == ("KID", "ISS") and open(c.keyfile, "rb").read() == b"PEM" and stat.S_IMODE(os.stat(c.keyfile).st_mode) == 0o600
        finally: A.KEYDIR = old
        open(ks, "w").write("DYNACOM_APPLE_ASC_KEY_ID=KID\n")
        try: A.open_dynacom_client(ks); raise SystemExit("missing keys accepted")
        except RuntimeError as e: assert "DYNACOM_APPLE_ASC_ISSUER_ID" in str(e)
        print("self-test owner_devid: 4 scenarios pass (application + installer preflight/fresh/idempotent/refusal; no secrets or ids printed)")
    finally: shutil.rmtree(d, ignore_errors=True)

if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: self_test()
    else: sys.exit(main())
