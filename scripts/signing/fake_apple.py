"""Interface for what genuinely needs Apple's servers (INIX-039), a fake backed by a throwaway CA, and an unimplemented real client.

Real issuance, device registration and profile download go through the App Store Connect API (certificates, devices, profiles
and bundleIds resources: https://developer.apple.com/documentation/appstoreconnectapi) and need an account and an API key.
Nothing here contacts Apple. The fake generates all key material at run time under a scratch directory.
"""
import datetime, os, plistlib, subprocess, sys, uuid
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from real_apple import AppleService, RealAppleService  # the real client is gated behind INIX_REAL_APPLE=1

def run(argv, **kw): return subprocess.run(argv, check=True, capture_output=True, **kw).stdout

class FakeAppleService(AppleService):
    TEAM = "TESTTEAM01"
    def __init__(self, d, now=None):
        self.d = d; self.devices = {}; self.now = now or datetime.datetime.now(datetime.timezone.utc); os.makedirs(d, exist_ok=True)
        self.root = self._ca("root", "Throwaway Test Apple Root CA", None, "basicConstraints=critical,CA:TRUE\nkeyUsage=critical,keyCertSign,cRLSign\n")
        self.inter = self._ca("wwdr", "Throwaway Test WWDR CA", "root", "basicConstraints=critical,CA:TRUE,pathlen:0\nkeyUsage=critical,keyCertSign,cRLSign\n1.2.840.113635.100.6.2.1=critical,ASN1:NULL\n")
        self.psign = self._ca("psign", "Throwaway Test Profile Signing", "root", "basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n")
    def p(self, n): return os.path.join(self.d, n)
    def _ca(self, n, cn, issuer, ext):
        run(["openssl", "req", "-new", "-newkey", "rsa:2048", "-nodes", "-keyout", self.p(n + ".key"), "-out", self.p(n + ".csr"), "-subj", f"/C=US/O=Throwaway Test/CN={cn}"])
        return self._sign(n, issuer, ext)
    def _sign(self, n, issuer, ext, days=365):
        open(self.p(n + ".ext"), "w").write(ext)
        a = ["openssl", "x509", "-req", "-in", self.p(n + ".csr"), "-days", str(days), "-extfile", self.p(n + ".ext"), "-out", self.p(n + ".pem")]
        a += ["-CA", self.p(issuer + ".pem"), "-CAkey", self.p(issuer + ".key"), "-CAcreateserial"] if issuer else ["-signkey", self.p(n + ".key")]
        run(a); return self.p(n + ".pem")
    def new_identity(self, kind, name="Test Developer"):
        """Returns (csr key+cert paths). kind: development | distribution. Mimics 'Apple Development: Name (ID)' subjects."""
        oid = {"development": "1.2.840.113635.100.6.1.2", "distribution": "1.2.840.113635.100.6.1.4"}[kind]
        label = "Apple Development" if kind == "development" else "Apple Distribution"; n = f"{kind}-{len(os.listdir(self.d))}"
        run(["openssl", "req", "-new", "-newkey", "rsa:2048", "-nodes", "-keyout", self.p(n + ".key"), "-out", self.p(n + ".csr"), "-subj", f"/UID=TESTUID{n[-2:]}/CN={label}: {name} ({self.TEAM})/OU={self.TEAM}/O={name}/C=US"])
        return n, self.issue_certificate(kind, n)
    def issue_certificate(self, kind, n):
        oid = {"development": "1.2.840.113635.100.6.1.2", "distribution": "1.2.840.113635.100.6.1.4"}[kind]
        return self._sign(n, "wwdr", f"basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=critical,codeSigning\n{oid}=critical,ASN1:NULL\n")
    def register_device(self, udid, name): self.devices[udid] = name
    def download_profile(self, bundle_id, kind, cert_pem, udids=None, entitlements=None, days=365, name=None, team=None, platform="iOS"):
        der = run(["openssl", "x509", "-outform", "DER", "-in", cert_pem]); team = team or self.TEAM
        for u in udids or []: assert u in self.devices, "device not registered"
        ent = {"application-identifier": f"{team}.{bundle_id}", "com.apple.developer.team-identifier": team, **(entitlements or {})}
        if kind == "development": ent.setdefault("get-task-allow", True)
        pl = {"Name": name or f"Test {kind} {bundle_id}", "UUID": str(uuid.uuid4()).upper(), "TeamIdentifier": [team], "TeamName": "Throwaway Test", "ApplicationIdentifierPrefix": [team],
              "Platform": [platform], "CreationDate": self.now, "ExpirationDate": self.now + datetime.timedelta(days=days), "DeveloperCertificates": [der], "Entitlements": ent, "Version": 1}
        if kind == "development" or udids: pl["ProvisionedDevices"] = list(udids or [])
        open(self.p("pl.plist"), "wb").write(plistlib.dumps(pl))
        out = self.p(f"{uuid.uuid4().hex[:8]}.mobileprovision")
        run(["openssl", "cms", "-sign", "-nodetach", "-binary", "-outform", "DER", "-in", self.p("pl.plist"), "-signer", self.p("psign.pem"), "-inkey", self.p("psign.key"), "-certfile", self.p("wwdr.pem"), "-out", out])
        return out
    def export_p12(self, n, out, password_env, legacy=False):
        """legacy=True uses 3DES/SHA1 like Keychain Access exports, so the importer is tested against both."""
        extra = ["-certpbe", "PBE-SHA1-3DES", "-keypbe", "PBE-SHA1-3DES", "-macalg", "sha1"] if legacy else []
        run(["openssl", "pkcs12", "-export", "-inkey", self.p(n + ".key"), "-in", self.p(n + ".pem"), "-certfile", self.p("wwdr.pem"), "-out", out, "-passout", f"env:{password_env}"] + extra, env=os.environ)
