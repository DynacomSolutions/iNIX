"""Real App Store Connect client (INIX-132). Refuses to construct unless INIX_REAL_APPLE=1 and the three API variables are set.

Auth is a short-lived ES256 JWT built with the openssl CLI (no extra dependency). Every call is counted against a hard budget and any
unexpected 4xx/5xx raises, so a probe stops at the first surprise. Secret values are never logged or returned in exceptions.
API reference: https://developer.apple.com/documentation/appstoreconnectapi
"""
import base64, hashlib, json, os, subprocess, tempfile, time, urllib.error, urllib.request

API = "https://api.appstoreconnect.apple.com/v1"
ENV_KEYS = ("INIX_APPLE_DISTRIBUTION_P12_BASE64", "INIX_APPLE_DISTRIBUTION_P12_PASSWORD", "INIX_APPLE_PROVISIONING_PROFILE_BASE64",
            "INIX_APPLE_TVOS_PROVISIONING_PROFILE_BASE64", "INIX_APPLE_TEAM_ID", "INIX_APP_STORE_CONNECT_API_KEY_BASE64",
            "INIX_APP_STORE_CONNECT_API_KEY_ID", "INIX_APP_STORE_CONNECT_ISSUER_ID")
# Apple CA files from https://www.apple.com/certificateauthority/ (DER). sha256 pinned; fetched copies must match.
APPLE_CA = {"AppleRootCA-G3.cer": "63343abfb89a6a03ebb57e9b3f5fa7be7c4f5c756f3017b3a8c488c3653e9179",
            "AppleIncRootCertificate.cer": "b0b1730ecbc7ff4505142c49f1295e6eda6bcaed7e2c68c5be91b5a11001f024",
            "AppleWWDRCAG3.cer": "dcf21878c77f4198e4b4614f03d696d89c66c66008d4244e1b99161aac91601f",
            "AppleWWDRCAG4.cer": "ea4757885538dd8cb59ff4556f676087d83c85e70902c122e42c0808b5bce14c",
            "AppleWWDRCAG6.cer": "bdd4ed6e74691f0c2bfd01be0296197af1379e0418e2d300efa9c3bef642ca30"}
ROOTS = ("AppleRootCA-G3.cer", "AppleIncRootCertificate.cer"); INTERMEDIATES = ("AppleWWDRCAG3.cer", "AppleWWDRCAG4.cer", "AppleWWDRCAG6.cer")

def load_secrets(path=None):
    """Read only ENV_KEYS from a KEY=value file into os.environ. Nothing else in the file is parsed into memory beyond line splitting."""
    for line in open(path or os.path.expanduser("~/.secrets"), encoding="utf-8"):
        k, _, v = line.strip().removeprefix("export ").partition("=")
        if k in ENV_KEYS: os.environ[k] = v.strip().strip("'\"")

def ca_url(n): return f"https://www.apple.com/{'appleca' if n == 'AppleIncRootCertificate.cer' else 'certificateauthority'}/{n}"

def fetch_ca(dest):
    """Download the pinned Apple CA files into `dest` and verify every sha256; raises on mismatch."""
    os.makedirs(dest, exist_ok=True)
    for n, want in APPLE_CA.items():
        b = urllib.request.urlopen(ca_url(n), timeout=30).read()
        if hashlib.sha256(b).hexdigest() != want: raise RuntimeError(f"{n}: sha256 does not match the pinned value")
        open(os.path.join(dest, n), "wb").write(b)

def der_to_pem(der): return subprocess.run(["openssl", "x509", "-inform", "DER"], input=der, capture_output=True, check=True).stdout

def ecdsa_der_to_raw(der, n=32):
    """ASN.1 ECDSA signature -> JOSE r||s (fixed width)."""
    assert der[0] == 0x30; i = 2 + (der[1] & 0x7F if der[1] & 0x80 else 0); out = b""
    for _ in range(2):
        assert der[i] == 0x02; ln = der[i + 1]; out += der[i + 2:i + 2 + ln].lstrip(b"\0").rjust(n, b"\0"); i += 2 + ln
    return out

def b64u(b): return base64.urlsafe_b64encode(b).rstrip(b"=").decode()

def make_jwt(key_pem_path, kid, issuer, now=None, ttl=600):
    now = int(now or time.time())
    head = b64u(json.dumps({"alg": "ES256", "kid": kid, "typ": "JWT"}).encode()); body = b64u(json.dumps({"iss": issuer, "iat": now, "exp": now + ttl, "aud": "appstoreconnect-v1"}).encode())
    sig = subprocess.run(["openssl", "dgst", "-sha256", "-sign", key_pem_path], input=f"{head}.{body}".encode(), capture_output=True, check=True).stdout
    return f"{head}.{body}.{b64u(ecdsa_der_to_raw(sig))}"

class AppleService:
    def issue_certificate(self, kind, csr_pem): raise NotImplementedError
    def register_device(self, udid, name): raise NotImplementedError
    def download_profile(self, bundle_id, kind, cert_der, udids): raise NotImplementedError

class RealAppleService(AppleService):
    MAX_CALLS = 20
    def __init__(self, key_dir, transport=None):
        if os.environ.get("INIX_REAL_APPLE") != "1": raise RuntimeError("real Apple service is disabled; set INIX_REAL_APPLE=1 to enable (owner-approved probes only)")
        miss = [k for k in ("INIX_APP_STORE_CONNECT_API_KEY_BASE64", "INIX_APP_STORE_CONNECT_API_KEY_ID", "INIX_APP_STORE_CONNECT_ISSUER_ID") if not os.environ.get(k)]
        if miss: raise RuntimeError("missing environment variables: " + ", ".join(miss))
        self.kid = os.environ["INIX_APP_STORE_CONNECT_API_KEY_ID"]; self.iss = os.environ["INIX_APP_STORE_CONNECT_ISSUER_ID"]
        os.makedirs(key_dir, mode=0o700, exist_ok=True); self.keyfile = os.path.join(key_dir, "asc-api-key.p8")
        fd = os.open(self.keyfile, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600); os.write(fd, base64.b64decode(os.environ["INIX_APP_STORE_CONNECT_API_KEY_BASE64"])); os.close(fd)
        self.calls = 0; self.transport = transport or self._http
    def _http(self, method, url, headers, body):
        r = urllib.request.Request(url, data=body, method=method, headers=headers)
        try:
            with urllib.request.urlopen(r, timeout=60) as resp: return resp.status, resp.read()
        except urllib.error.HTTPError as e: return e.code, e.read()
    def req(self, method, path, body=None, expect=(200, 201, 204)):
        if self.calls >= self.MAX_CALLS: raise RuntimeError("API call budget exhausted")
        self.calls += 1
        h = {"Authorization": "Bearer " + make_jwt(self.keyfile, self.kid, self.iss), "Content-Type": "application/json"}
        st, raw = self.transport(method, API + path, h, json.dumps(body).encode() if body is not None else None)
        if st not in expect: raise RuntimeError(f"{method} {path.split('?')[0]} returned HTTP {st}")  # body deliberately not echoed
        return st, (json.loads(raw) if raw else {})
    def list(self, kind, query=""): return self.req("GET", f"/{kind}?limit=200{query}")[1]["data"]
    def create_bundle_id(self, identifier, name):
        return self.req("POST", "/bundleIds", {"data": {"type": "bundleIds", "attributes": {"identifier": identifier, "name": name, "platform": "IOS"}}})[1]["data"]
    def create_profile(self, name, bundle_id_res, cert_ids, device_ids, kind="IOS_APP_DEVELOPMENT"):
        rel = lambda t, ids: {"data": [{"type": t, "id": i} for i in ids]}
        return self.req("POST", "/profiles", {"data": {"type": "profiles", "attributes": {"name": name, "profileType": kind}, "relationships": {
            "bundleId": {"data": {"type": "bundleIds", "id": bundle_id_res}}, "certificates": rel("certificates", cert_ids), "devices": rel("devices", device_ids)}}})[1]["data"]
    def delete(self, kind, rid): return self.req("DELETE", f"/{kind}/{rid}")[0]
    def exists(self, kind, rid): return self.req("GET", f"/{kind}/{rid}", expect=(200, 404))[0] == 200
    # Out of scope for this approval: no certificate creation, no device registration.
    def issue_certificate(self, kind, csr_pem): raise NotImplementedError("certificate creation was not approved")
    def register_device(self, udid, name): raise NotImplementedError("device registration was not approved")
