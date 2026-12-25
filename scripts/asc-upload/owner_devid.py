#!/usr/bin/env python3
"""Owner-approved, run outside the agent (8.INIX-269): create a Developer ID Application certificate for notarisation.

  python3 -I owner_devid.py              real run (one account write, below)
  python3 -I owner_devid.py --self-test  offline, fake client, no network, no ~/.secrets

Account write: POST /v1/certificates with certificateType DEVELOPER_ID_APPLICATION (key and CSR generated locally and deleted afterwards).
Every API call uses the Dynacom admin key DYNACOM_APPLE_ASC_KEY_P8_BASE64, _KEY_ID and _ISSUER_ID (creating Developer ID certificates needs the Account Holder or an admin key).
Before the write, a read-only GET /v1/certificates?filter[certificateType]=DEVELOPER_ID_APPLICATION&limit=5 prints only its HTTP status and the count, so the run shows which team the key reaches.
Skipped when ~/.secrets already holds DYNACOM_APPLE_DEVELOPER_ID_P12_BASE64 and _P12_PASSWORD. If the API refuses the type, the HTTP status and Apple's error text
(ids removed) are printed and the run stops without touching ~/.secrets.
Result: ~/.secrets (backed up first, mode 0600) gets DYNACOM_APPLE_DEVELOPER_ID_P12_BASE64, _P12_PASSWORD and _CERT_ID. Prints step names, OK/FAIL and HTTP status only.
"""
import base64, os, re, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import ascup as A
from owner_prepare import new_cert, openssl

PRE = "DYNACOM_APPLE_DEVELOPER_ID_"
KEYDIR = os.environ.get("INIX_SECRETS_DIR", os.path.expanduser("~/.inix/secrets/inix-269"))
IDS = re.compile(r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}|\b[0-9a-f]{32,}\b")

def redact(s): return IDS.sub("<id>", s)

def run(svc, sec, keydir):
    S = A.read_secrets(sec, (PRE,))
    if S.get(PRE + "P12_BASE64") and S.get(PRE + "P12_PASSWORD"): A.say("DEVELOPER_ID_APPLICATION", True, "already in secrets, nothing created"); return 0
    try:
        st, j = svc.req("GET", "/certificates?filter[certificateType]=DEVELOPER_ID_APPLICATION&limit=5"); A.say("preflight GET /certificates", True, f"HTTP {st} existing Developer ID Application certificates visible: {len(j.get('data', []))}")
    except A.AscError as e: A.say("preflight GET /certificates", False, redact(str(e)) + " (stopped; nothing written)"); return 1
    try: cid, p12, pw = new_cert(svc, "DEVELOPER_ID_APPLICATION", keydir)
    except A.AscError as e: A.say("DEVELOPER_ID_APPLICATION", False, redact(str(e)) + " (stopped; nothing written to secrets)"); return 1
    A.update_secrets(sec, {PRE + "P12_BASE64": base64.b64encode(p12).decode(), PRE + "P12_PASSWORD": pw, PRE + "CERT_ID": cid}, A.backup_name(sec))
    A.say("DEVELOPER_ID_APPLICATION", True, "created HTTP 201; p12 saved to " + os.path.basename(sec) + " (mode 0600, backup kept)"); return 0

def main():
    A.KEYDIR = KEYDIR; os.makedirs(KEYDIR, mode=0o700, exist_ok=True)
    try: return run(A.open_dynacom_client(), A.SECRETS, KEYDIR)
    except Exception as e: A.say("run", False, redact(type(e).__name__ + ": " + str(e).splitlines()[0][:200])); return 1
    finally: A.cleanup("asc-api-key.p8", "mac.key", "mac.csr", "mac.pem", "mac.p12")

def self_test():
    import contextlib, io, shutil, stat
    d = tempfile.mkdtemp(dir=os.path.dirname(os.path.abspath(__file__)), prefix="selftest-")
    try:
        P = lambda n: os.path.join(d, n)
        openssl("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-keyout", P("ca.key"), "-out", P("ca.pem"), "-subj", "/CN=fakeca", "-days", "2")
        class Fake:
            def __init__(s, refuse=False): s.writes = []; s.reads = 0; s.refuse = refuse
            def req(s, method, path, body=None):
                if method == "GET": assert path == "/certificates?filter[certificateType]=DEVELOPER_ID_APPLICATION&limit=5"; s.reads += 1; return 200, {"data": [{"id": "X1"}, {"id": "X2"}]}
                assert (method, path) == ("POST", "/certificates"); a = body["data"]["attributes"]; assert a["certificateType"] == "DEVELOPER_ID_APPLICATION" and "BEGIN CERTIFICATE REQUEST" in a["csrContent"]
                s.writes.append(path)
                if s.refuse: raise A.AscError(403, "FORBIDDEN_ERROR Forbidden id 11111111-2222-3333-4444-555555555555 not allowed")
                open(P("r.csr"), "w").write(a["csrContent"])
                der = openssl("x509", "-req", "-in", P("r.csr"), "-CA", P("ca.pem"), "-CAkey", P("ca.key"), "-CAcreateserial", "-days", "2", "-outform", "DER").stdout
                return 201, {"data": {"id": "CERT1", "attributes": {"certificateContent": base64.b64encode(der).decode()}}}
        sec = P("secrets")
        def go(svc):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf): rc = run(svc, sec, d)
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
        # the Dynacom key reaches the client through the INIX_* names without touching the secrets file
        ks = P("ks"); open(ks, "w").write("DYNACOM_APPLE_ASC_KEY_P8_BASE64=" + base64.b64encode(b"PEM").decode() + "\nDYNACOM_APPLE_ASC_KEY_ID=KID\nDYNACOM_APPLE_ASC_ISSUER_ID=ISS\nINIX_APP_STORE_CONNECT_KEY_ID=OLD\n")
        old = A.KEYDIR; A.KEYDIR = d
        try: c = A.open_dynacom_client(ks); assert (c.kid, c.iss) == ("KID", "ISS") and open(c.keyfile, "rb").read() == b"PEM" and stat.S_IMODE(os.stat(c.keyfile).st_mode) == 0o600
        finally: A.KEYDIR = old
        open(ks, "w").write("DYNACOM_APPLE_ASC_KEY_ID=KID\n")
        try: A.open_dynacom_client(ks); raise SystemExit("missing keys accepted")
        except RuntimeError as e: assert "DYNACOM_APPLE_ASC_ISSUER_ID" in str(e)
        print("self-test owner_devid: 3 scenarios pass (preflight count, fresh with p12 readable, idempotent, refusal reports status and stops; no secrets or ids printed)")
    finally: shutil.rmtree(d, ignore_errors=True)

if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: self_test()
    elif len(sys.argv) == 1: sys.exit(main())
    else: sys.exit("usage: owner_devid.py [--self-test]")
