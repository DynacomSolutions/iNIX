#!/usr/bin/env python3
"""Offline self-test (INIX-039). Generates a throwaway CA, identities and profiles at run time; asserts good paths pass and every
negative case is rejected. Private keys live only in a temporary directory (INIX_TEST_TMPDIR if set) and are deleted on exit."""
import datetime, os, plistlib, shutil, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import signlib as S, check as C
from fake_apple import FakeAppleService, RealAppleService, AppleService

UDID = "00008110-001A2B3C4D5E6F78"; BID = "com.example.demo"
os.environ["P12PASS"] = "throwaway-" + os.urandom(6).hex()  # generated per run, protects only the throwaway keys
d = tempfile.mkdtemp(prefix="inix039-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
try:
    api = FakeAppleService(d); api.register_device(UDID, "test phone")
    dev, devcert = api.new_identity("development"); dist, distcert = api.new_identity("distribution")
    root = api.p("root.pem"); now = datetime.datetime.now(datetime.timezone.utc)
    for n, legacy in ((dev, False), (dist, True)): api.export_p12(n, api.p(n + ".p12"), "P12PASS", legacy)
    ent = {"aps-environment": "development", "com.apple.developer.associated-domains": ["applinks:example.com"], "get-task-allow": True, "com.apple.security.app-sandbox": True}
    grant = {"aps-environment": "development", "com.apple.developer.associated-domains": ["*"], "keychain-access-groups": ["TESTTEAM01.*"]}
    prof = api.download_profile(BID, "development", devcert, [UDID], grant)
    ep = api.p("app.entitlements"); plistlib.dump(ent, open(ep, "wb"))
    base = ["--p12", api.p(dev + ".p12"), "--profile", prof, "--root", root, "--bundle-id", BID, "--entitlements", ep, "--udid", UDID, "--team", api.TEAM]
    def ok(extra=(), **over):
        a = base[:]
        for k, v in over.items():
            f = "--" + k.replace("_", "-")
            if f in a: a[a.index(f) + 1] = v
            else: a += [f, v]
        return C.main(a + list(extra))
    def bad(label, **kw):
        extra = kw.pop("extra", ()); rc = ok(extra, **kw); assert rc == 1, f"{label}: expected REJECT"; print("  rejected:", label, "->", C.LAST[:90])
    # good paths
    assert ok() == 0; print("ok: development p12 + profile + entitlements + device")
    assert S.cert_info(open(devcert, "rb").read())["apple_oids"] == ["1.2.840.113635.100.6.1.2"]
    assert S.cert_info(open(distcert, "rb").read())["apple_oids"] == ["1.2.840.113635.100.6.1.4"]
    dprof = api.download_profile("com.example.*", "distribution", distcert, None, {"aps-environment": "production", "keychain-access-groups": ["TESTTEAM01.*"]})
    plistlib.dump({"aps-environment": "production"}, open(api.p("dist.ent"), "wb"))
    assert C.main(["--p12", api.p(dist + ".p12"), "--profile", dprof, "--root", root, "--bundle-id", "com.example.other", "--entitlements", api.p("dist.ent")]) == 0
    print("ok: legacy (3DES/SHA1) distribution p12 + wildcard App ID")
    # negatives
    bad("expired profile", profile=api.download_profile(BID, "development", devcert, [UDID], grant, days=-1))
    bad("expired certificate (clock past cert validity)", now=(now + datetime.timedelta(days=400)).strftime("%Y-%m-%dT%H:%M:%S"))
    other, othercert = api.new_identity("development", "Other Dev"); api.export_p12(other, api.p(other + ".p12"), "P12PASS")
    bad("certificate not in profile", p12=api.p(other + ".p12"))
    bad("bundle id mismatch", bundle_id="org.other.app")
    bad("device not listed", udid="00008110-DEADBEEFDEADBEEF")
    bad("wrong team expected", team="OTHERTEAM1")
    bad("missing p12 password", password_env="NOPE")
    plistlib.dump({**ent, "com.apple.developer.healthkit": True}, open(api.p("e2"), "wb")); bad("entitlement not granted", entitlements=api.p("e2"))
    plistlib.dump({**ent, "aps-environment": "production"}, open(api.p("e3"), "wb")); bad("entitlement value not covered", entitlements=api.p("e3"))
    mac = {"com.apple.developer.aps-environment": "production"}
    assert S.check_entitlements(mac, mac) == ["Push Notifications"]
    for r, g in (({"com.apple.developer.aps-environment": "staging"}, {"com.apple.developer.aps-environment": "staging"}), (mac, {}), (mac, {"aps-environment": "production"})):
        try: S.check_entitlements(r, g); raise SystemExit(f"macOS push {r} vs {g} should reject")
        except S.Reject: pass
    print("  rejected: macOS push key with a bad value, not granted, or granted under the iOS key")
    other_root = FakeAppleService(d + "/other"); bad("untrusted root / chain", root=other_root.p("root.pem"))
    t = bytearray(open(prof, "rb").read()); t[len(t) // 3] ^= 1; open(api.p("t.mobileprovision"), "wb").write(t); bad("tampered profile", profile=api.p("t.mobileprovision"))
    bad("distribution profile on a device", profile=dprof, p12=api.p(dist + ".p12"), bundle_id="com.example.x")
    # wildcard rule unit checks
    S.match_app_id("T.com.example.*", "T.com.example.a.b"); S.match_app_id("T.*", "T.anything"); S.match_app_id("T.a", "T.a")
    for p, a in (("T.com.example.*", "T.com.exampl"), ("T.a", "T.ab"), ("T.*.x", "T.a.x"), ("T.a", "U.a")):
        try: S.match_app_id(p, a); raise SystemExit(f"wildcard {p} vs {a} should reject")
        except S.Reject: pass
    # not-yet-valid / future cert check
    try: S.verify_chain(open(devcert, "rb").read(), open(api.p("wwdr.pem"), "rb").read(), open(root, "rb").read(), now + datetime.timedelta(days=4000)); raise SystemExit("future cert accepted")
    except S.Reject: print("  rejected: certificate expiry")
    # service interface: real client refuses, fake obeys
    os.environ.pop("INIX_REAL_APPLE", None)
    try: RealAppleService(d + "/k"); raise SystemExit("real service must not be constructible")
    except RuntimeError: pass
    os.environ["INIX_REAL_APPLE"] = "1"
    for k in ("INIX_APP_STORE_CONNECT_API_KEY_BASE64", "INIX_APP_STORE_CONNECT_API_KEY_ID", "INIX_APP_STORE_CONNECT_ISSUER_ID"): os.environ.pop(k, None)
    try: RealAppleService(d + "/k"); raise SystemExit("real service must need credentials")
    except RuntimeError: pass
    # JWT + budget with a stub transport: throwaway EC key, no network
    import base64, json, real_apple as R
    ek = api.p("ec.pem"); subprocess.run(["openssl", "ecparam", "-genkey", "-name", "prime256v1", "-noout", "-out", ek], check=True, capture_output=True)
    os.environ.update(INIX_REAL_APPLE="1", INIX_APP_STORE_CONNECT_API_KEY_BASE64=base64.b64encode(open(ek, "rb").read()).decode(), INIX_APP_STORE_CONNECT_API_KEY_ID="KID", INIX_APP_STORE_CONNECT_ISSUER_ID="ISS")
    seen = []; svc = RealAppleService(d + "/k", lambda m, u, h, b: (seen.append(h["Authorization"]) or (200, b'{"data": []}')))
    svc.list("devices"); tok = seen[0].split()[1].split("."); assert len(tok) == 3 and len(base64.urlsafe_b64decode(tok[2] + "==")) == 64
    assert json.loads(base64.urlsafe_b64decode(tok[0] + "=="))["alg"] == "ES256"
    try: svc.req("GET", "/x", expect=(404,)); raise SystemExit("unexpected 200 accepted")
    except RuntimeError: pass
    svc.calls = svc.MAX_CALLS
    try: svc.list("devices"); raise SystemExit("budget not enforced")
    except RuntimeError: print("  rejected: real client without flag, without credentials, over budget, unexpected status")
    for k in ("INIX_REAL_APPLE", "INIX_APP_STORE_CONNECT_API_KEY_BASE64", "INIX_APP_STORE_CONNECT_API_KEY_ID", "INIX_APP_STORE_CONNECT_ISSUER_ID"): os.environ.pop(k)
    assert len(R.APPLE_CA) == 5 and all(len(v) == 64 for v in R.APPLE_CA.values())
    try: api.download_profile(BID, "development", devcert, ["unregistered"]); raise SystemExit("unregistered device accepted")
    except AssertionError: print("  rejected: unregistered device at profile download")
    # optional cross-check with rcodesign (not required in CI)
    rc = os.environ.get("RCODESIGN")
    if rc:
        out = subprocess.run([rc, "analyze-certificate", "--pem-source", devcert], capture_output=True, text=True).stdout
        assert "iPhone Developer" in out or "1.2.840.113635.100.6.1.2" in out, out; print("ok: rcodesign analyze-certificate agrees")
    print("INIX-039 selftest passed")
finally: shutil.rmtree(d, ignore_errors=True)
