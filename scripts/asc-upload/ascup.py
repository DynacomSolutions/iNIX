"""Shared helpers for the 8.INIX-273/274 App Store Connect scripts (owner_prepare.py, build_artefacts.py, owner_upload.py).

Nothing here talks to Apple unless a Client is built, and Client refuses without INIX_REAL_APPLE=1. Secret values are never printed.
"""
import base64, os, shutil, subprocess, sys, time, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "signing"))
import real_apple as R

BUNDLE = "dev.inix.throwaway"
KEYDIR = os.environ.get("INIX_SECRETS_DIR", os.path.expanduser("~/.inix/secrets/inix-273"))
SECRETS = os.path.expanduser("~/.secrets")

def say(step, ok, extra=""): print(f"{step}: {'OK' if ok else 'FAIL'}" + (f" {extra}" if extra else ""), flush=True)
def note(msg): print("note: " + msg, flush=True)
def q(v): return urllib.parse.quote(v, safe="")

def pubkey(der):
    return subprocess.run(["openssl", "x509", "-inform", "DER", "-pubkey", "-noout"], input=der, capture_output=True, check=True).stdout.strip()

def read_secrets(path, prefixes):
    """Only the keys starting with one of `prefixes`, as a dict. The rest of the file is never kept."""
    out = {}
    for line in open(path, encoding="utf-8"):
        k, _, v = line.strip().removeprefix("export ").partition("=")
        if k.startswith(tuple(prefixes)): out[k] = v.strip().strip("'\"")
    return out

def update_secrets(path, values, backup=None):
    """Replace or append KEY=value lines, file stays 0600. backup: path to copy the old file to first (0600), or None."""
    if backup: shutil.copy2(path, backup); os.chmod(backup, 0o600)
    lines = [l for l in open(path, encoding="utf-8").read().splitlines() if l.removeprefix("export ").partition("=")[0] not in values]
    lines += [f"{k}={v}" for k, v in values.items()]
    tmp = path + ".new"; fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600); os.write(fd, ("\n".join(lines) + "\n").encode()); os.close(fd)
    os.replace(tmp, path); os.chmod(path, 0o600)

def backup_name(path): return f"{path}.bak.{int(time.time())}"

def write_private(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        os.fchmod(fd, 0o600)
        os.write(fd, data if isinstance(data, bytes) else data.encode())
    finally:
        os.close(fd)

def write_private_exclusive(path, data):
    """Create a brand-new 0600 secret file without following symlinks or reusing an existing file."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags, 0o600)
    try:
        os.fchmod(fd, 0o600)
        os.write(fd, data if isinstance(data, bytes) else data.encode())
    finally:
        os.close(fd)

class AscError(RuntimeError):
    def __init__(self, status, detail): super().__init__(f"HTTP {status}" + (": " + detail if detail else "")); self.status = status

def apple_errors(raw):
    """Apple's error objects (code, title, detail) as one line. They hold no credentials."""
    import json
    try: es = json.loads(raw).get("errors", [])
    except Exception: return ""
    return "; ".join(" ".join(str(e.get(k, "")) for k in ("code", "title", "detail")).strip() for e in es)[:600]

class Client(R.RealAppleService):
    """INIX-132 client plus Apple's error text and a larger call budget (uploads poll)."""
    MAX_CALLS = 200
    def req(self, method, path, body=None, expect=(200, 201, 204)):
        import json
        if self.calls >= self.MAX_CALLS: raise RuntimeError("API call budget exhausted")
        self.calls += 1
        h = {"Authorization": "Bearer " + R.make_jwt(self.keyfile, self.kid, self.iss), "Content-Type": "application/json"}
        st, raw = self.transport(method, R.API + path, h, json.dumps(body).encode() if body is not None else None)
        if st not in expect: raise AscError(st, apple_errors(raw))
        return st, (json.loads(raw) if raw else {})

def find_exact(svc, kind, field, value):
    return [x for x in svc.list(kind, f"&filter[{field}]={q(value)}") if x["attributes"][field] == value]

def dist_cert_id(svc, leaf_pub):
    """Id of the iOS/Apple distribution certificate whose public key equals the p12 leaf, or None."""
    for c in svc.list("certificates"):
        if c["attributes"]["certificateType"] in ("IOS_DISTRIBUTION", "DISTRIBUTION") and pubkey(base64.b64decode(c["attributes"]["certificateContent"])) == leaf_pub: return c["id"]

def post_profile(svc, name, bundle_res, cert_ids, kind):
    body = {"data": {"type": "profiles", "attributes": {"name": name, "profileType": kind}, "relationships": {
        "bundleId": {"data": {"type": "bundleIds", "id": bundle_res}}, "certificates": {"data": [{"type": "certificates", "id": i} for i in cert_ids]}, "devices": {"data": []}}}}
    return svc.req("POST", "/profiles", body)[1]["data"]

def open_client():
    """Real client from ~/.secrets (INIX_* keys only), decoding the API key to a 0600 file under KEYDIR. Caller deletes KEYDIR/asc-api-key.p8."""
    os.environ["INIX_REAL_APPLE"] = "1"; R.load_secrets(); os.makedirs(KEYDIR, mode=0o700, exist_ok=True)
    return Client(KEYDIR)

DYNACOM = {"INIX_APP_STORE_CONNECT_API_KEY_BASE64": "DYNACOM_APPLE_ASC_KEY_P8_BASE64", "INIX_APP_STORE_CONNECT_API_KEY_ID": "DYNACOM_APPLE_ASC_KEY_ID", "INIX_APP_STORE_CONNECT_ISSUER_ID": "DYNACOM_APPLE_ASC_ISSUER_ID"}

def open_dynacom_client(secrets=None):
    """Like open_client but with the Dynacom admin key (DYNACOM_APPLE_ASC_*), which the Client reads through the INIX_* environment names. ~/.secrets is not edited. Caller deletes KEYDIR/asc-api-key.p8."""
    S = read_secrets(secrets or SECRETS, ("DYNACOM_APPLE_ASC_",)); miss = [v for v in DYNACOM.values() if not S.get(v)]
    if miss: raise RuntimeError("missing in secrets: " + ", ".join(miss))
    os.environ["INIX_REAL_APPLE"] = "1"; os.environ.update({k: S[v] for k, v in DYNACOM.items()}); os.makedirs(KEYDIR, mode=0o700, exist_ok=True)
    return Client(KEYDIR)

def leaf_pub_from_p12(path):
    import signlib as S
    os.environ["P12PASS"] = os.environ["INIX_APPLE_DISTRIBUTION_P12_PASSWORD"]
    return pubkey(S.cert_info(S.import_p12(path, "P12PASS", None)[0])["der"])

def cleanup(*names):
    for n in names:
        try: os.remove(os.path.join(KEYDIR, n))
        except FileNotFoundError: pass
