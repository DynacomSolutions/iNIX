"""Offline identity and provisioning-profile checks (INIX-039). Stdlib plus the openssl CLI; no network, no Apple service.

An identity is a PKCS#12 file. A profile is a CMS-signed plist (the .mobileprovision format; `security cms -D` on macOS
is `openssl cms -verify -inform DER` here). All checks raise Reject with a reason, so callers fail closed.
"""
import datetime, fnmatch, hashlib, os, plistlib, re, subprocess, tempfile

class Reject(Exception): pass

UTC = datetime.timezone.utc

def normalize_time(value):
    """Return a timezone-aware UTC datetime for plist and certificate values."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)

def certificate_valid_at(not_before, not_after, now):
    """X.509 validity includes both boundary instants."""
    ts = normalize_time(now)
    return normalize_time(not_before) <= ts <= normalize_time(not_after)

def profile_valid_at(expiration, now):
    """Apple provisioning profiles expire at ExpirationDate, with no equality grace."""
    return isinstance(expiration, datetime.datetime) and normalize_time(now) < normalize_time(expiration)

# Apple certificate-profile extension OIDs (marker extensions), from apple-codesign certificate.rs (apple-platform-rs, MPL-2.0).
APPLE_OIDS = {"1.2.840.113635.100.6.1.2": "iPhone Developer (Apple Development)", "1.2.840.113635.100.6.1.4": "iPhone Distribution (Apple Distribution)",
              "1.2.840.113635.100.6.1.12": "Mac Developer", "1.2.840.113635.100.6.1.7": "Mac App Distribution", "1.2.840.113635.100.6.1.13": "Developer ID Application",
              "1.2.840.113635.100.6.2.1": "Apple Worldwide Developer Relations CA"}
# Entitlement key -> capability. Keys: https://developer.apple.com/documentation/bundleresources/entitlements (one page per key).
# aps-environment is the iOS key; macOS uses com.apple.developer.aps-environment (https://developer.apple.com/documentation/bundleresources/entitlements/aps-environment).
CAPABILITIES = {"aps-environment": "Push Notifications", "com.apple.developer.aps-environment": "Push Notifications", "com.apple.developer.associated-domains": "Associated Domains",
                "com.apple.developer.applesignin": "Sign in with Apple", "com.apple.security.application-groups": "App Groups",
                "keychain-access-groups": "Keychain Sharing", "com.apple.developer.icloud-container-identifiers": "iCloud",
                "com.apple.developer.icloud-services": "iCloud", "com.apple.developer.healthkit": "HealthKit",
                "com.apple.developer.in-app-payments": "Apple Pay", "com.apple.developer.networking.networkextension": "Network Extensions",
                "com.apple.developer.networking.wifi-info": "Access WiFi Information", "com.apple.developer.homekit": "HomeKit",
                "com.apple.developer.siri": "Siri", "com.apple.developer.usernotifications.time-sensitive": "Time Sensitive Notifications",
                "com.apple.developer.game-center": "Game Center", "com.apple.developer.nfc.readersession.formats": "NFC Tag Reading",
                "get-task-allow": "Debugging (development profiles only)", "beta-reports-active": "TestFlight crash reports",
                "application-identifier": "App ID", "com.apple.developer.team-identifier": "Team"}
# Not gated by a profile: macOS sandbox switches (com.apple.security.*) except application-groups.
ALLOWED_VALUES = {k: ("development", "production") for k in ("aps-environment", "com.apple.developer.aps-environment")}
def self_asserted(k): return k.startswith("com.apple.security.") and k != "com.apple.security.application-groups"

def sh(argv, inp=None, env=None):
    p = subprocess.run(argv, input=inp, capture_output=True, env={**os.environ, **(env or {})})
    if p.returncode: raise Reject(f"{argv[1]} failed: {p.stderr.decode(errors='replace').strip()[:200]}")
    return p.stdout

def parse_time(s): return datetime.datetime.strptime(s, "%b %d %H:%M:%S %Y GMT").replace(tzinfo=datetime.timezone.utc)

def cert_info(pem):
    """PEM bytes -> dict of subject fields, validity, sha1, Apple OIDs, EKU."""
    txt = sh(["openssl", "x509", "-noout", "-text", "-nameopt", "RFC2253"], pem).decode()
    subj = sh(["openssl", "x509", "-noout", "-subject", "-nameopt", "RFC2253"], pem).decode().strip()[len("subject="):]
    f = dict(kv.split("=", 1) for kv in re.split(r",(?=[A-Za-z.0-9]+=)", subj))
    nb = parse_time(re.search(r"Not Before: (.*)", txt).group(1).strip()); na = parse_time(re.search(r"Not After : (.*)", txt).group(1).strip())
    der = sh(["openssl", "x509", "-outform", "DER"], pem)
    return {"subject": f, "cn": f.get("CN", ""), "team": f.get("OU", ""), "not_before": nb, "not_after": na, "sha1": hashlib.sha1(der).hexdigest().upper(), "der": der,
            "apple_oids": [o for o in APPLE_OIDS if re.search(re.escape(o) + r":", txt)], "codesign_eku": "Code Signing" in txt}

def import_p12(path, password_env, work):
    """PKCS#12 -> (leaf cert PEM, key PEM, extra CA PEM). Password comes from an environment variable, never argv."""
    env = {"P12PASS": os.environ[password_env]} if password_env in os.environ else None
    if env is None: raise Reject(f"password variable {password_env} is not set")
    args = ["openssl", "pkcs12", "-in", path, "-passin", "env:P12PASS"]
    try: cert = sh(args + ["-clcerts", "-nokeys"], env=env); key = sh(args + ["-nocerts", "-nodes"], env=env); ca = sh(args + ["-cacerts", "-nokeys"], env=env)
    except Reject: raise Reject("cannot read PKCS#12 (wrong password or unsupported algorithm)")
    return cert, key, ca

def key_matches(cert, key):
    a = sh(["openssl", "x509", "-pubkey", "-noout"], cert); b = sh(["openssl", "pkey", "-pubout"], key)
    if a != b: raise Reject("private key does not match the certificate")

def verify_chain(cert, chain, root, now):
    """Apple marks its 1.2.840.113635.100.6.* extensions critical and openssl has no handler for them, hence -ignore_critical
    (the OID presence is checked below instead). Leaf -> intermediate -> trusted root, valid at `now`. Apple's real root is not bundled; pass it as `root`."""
    with tempfile.TemporaryDirectory() as d:
        for n, b in (("c", cert), ("i", chain), ("r", root)): open(f"{d}/{n}.pem", "wb").write(b)
        sh(["openssl", "verify", "-ignore_critical", "-attime", str(int(normalize_time(now).timestamp())), "-CAfile", f"{d}/r.pem", "-untrusted", f"{d}/i.pem", f"{d}/c.pem"])
    ci = cert_info(cert)
    if not ci["apple_oids"]: raise Reject("certificate has no Apple signing OID")
    if not ci["codesign_eku"]: raise Reject("certificate lacks the Code Signing EKU")
    if not certificate_valid_at(ci["not_before"], ci["not_after"], now): raise Reject(f"certificate not valid at {now:%Y-%m-%d}")
    return ci

def decode_profile(path, root=None):
    """CMS-signed profile -> plist dict. Signature is verified against `root` (PEM path); root=None skips it and the caller must say so."""
    with tempfile.TemporaryDirectory() as d:
        a = ["openssl", "cms", "-verify", "-inform", "DER", "-in", path, "-out", f"{d}/p.plist", "-purpose", "any"]
        try: sh(a + (["-CAfile", root] if root else ["-noverify"]))
        except Reject as e: raise Reject(f"profile signature invalid: {e}")
        try: return plistlib.load(open(f"{d}/p.plist", "rb"))
        except Exception as e: raise Reject(f"profile payload is not a plist: {e}")

def match_app_id(pattern, app_id):
    """Profile application-identifier (TEAM.com.example.* or exact) against TEAM.bundle-id. Apple allows only a trailing `*`."""
    if "*" in pattern[:-1]: raise Reject(f"wildcard only allowed at the end of the App ID: {pattern}")
    ok = app_id == pattern or (pattern.endswith("*") and app_id.startswith(pattern[:-1]))
    if not ok: raise Reject(f"bundle id {app_id} does not match profile App ID {pattern}")

def ent_granted(key, want, have):
    if isinstance(want, bool): return (not want) or have is True
    if isinstance(want, list):
        if not isinstance(have, list): return False
        return all(any(w == h or (h.endswith("*") and w.startswith(h[:-1])) for h in have) for w in want)
    return want == have or (isinstance(have, str) and have.endswith("*") and isinstance(want, str) and want.startswith(have[:-1]))

def check_entitlements(requested, granted):
    """Return capability list for the requested entitlements; reject any the profile does not grant."""
    caps = []
    for k, v in requested.items():
        if self_asserted(k): continue
        if k not in CAPABILITIES: raise Reject(f"unknown entitlement {k}: no capability mapping")
        if k in ALLOWED_VALUES and v not in ALLOWED_VALUES[k]: raise Reject(f"entitlement {k} value {v!r} not one of {ALLOWED_VALUES[k]}")
        if k not in granted: raise Reject(f"entitlement {k} ({CAPABILITIES[k]}) not granted by the profile")
        if not ent_granted(k, v, granted[k]): raise Reject(f"entitlement {k} value {v!r} not covered by profile value {granted[k]!r}")
        caps.append(CAPABILITIES[k])
    return sorted(set(caps))

def validate(profile, identity_cert, bundle_id, requested, now, udid=None, team=None):
    """All profile-vs-identity-vs-app checks. Returns a report dict, or raises Reject."""
    ci = cert_info(identity_cert); ent = profile.get("Entitlements", {})
    if not isinstance(profile.get("ExpirationDate"), datetime.datetime): raise Reject("profile has no ExpirationDate")
    if not profile_valid_at(profile["ExpirationDate"], now): raise Reject(f"profile expired {profile['ExpirationDate']:%Y-%m-%d}")
    teams = profile.get("TeamIdentifier") or []
    if not teams: raise Reject("profile has no TeamIdentifier")
    if team and team not in teams: raise Reject(f"team {team} not in profile TeamIdentifier {teams}")
    if ci["team"] not in teams: raise Reject(f"certificate team {ci['team']} not in profile TeamIdentifier {teams}")
    if ci["sha1"] not in {hashlib.sha1(c).hexdigest().upper() for c in profile.get("DeveloperCertificates", [])}: raise Reject("signing certificate is not in the profile DeveloperCertificates")
    aid = ent.get("application-identifier", "")
    if not aid.startswith(teams[0] + "."): raise Reject("application-identifier is not prefixed by the team")
    match_app_id(aid, f"{teams[0]}.{bundle_id}")
    if udid is not None:
        devs = profile.get("ProvisionedDevices")
        if profile.get("ProvisionsAllDevices"): pass
        elif devs is None: raise Reject("profile has no device list (distribution profile, cannot be installed on a device)")
        elif udid.lower() not in {d.lower() for d in devs}: raise Reject(f"device {udid} is not in ProvisionedDevices")
    return {"capabilities": check_entitlements(requested, ent), "team": teams[0], "certificate": ci["cn"], "profile": profile.get("Name"), "expires": f"{profile['ExpirationDate']:%Y-%m-%d}"}
