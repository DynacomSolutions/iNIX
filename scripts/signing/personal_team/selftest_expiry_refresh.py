#!/usr/bin/env python3 -I
"""Layer B Deterministic Forced-Expiry & Auto-Refresh Verification Harness (mo-0qpeay).

Spins up:
  1. A local mock Anisette v3 HTTP server (with fault-injection HTTP 503 toggle).
  2. A local mock ``developerservices2`` HTTP server backed by a throwaway CA that
     mints real PKCS#7/CMS-signed ``.mobileprovision`` profiles with a ``60s`` TTL.
  3. A controllable mock clock starting at ``T0``.
  4. A simulated ``amfid`` launch gate verifying BOTH CMS signature integrity
     (via ``openssl cms -verify -inform DER``) AND ``now < ExpirationDate``.

Deterministic controls:
  - Control 1 (Auto-Refresh OFF): clock at ``T0 + 61s`` -> ``ERR_PROFILE_EXPIRED``.
  - Control 2 (Auto-Refresh ON, ``refresh_before_expiry = 30s``): at ``T0 + 31s``,
    ``RefreshEngine`` refreshes -> mints fresh CMS-signed ``E2 = T0 + 91s`` ->
    at ``T0 + 61s`` launch gate returns ``VALID``; tampered ``ExpirationDate`` is
    rejected with ``ERR_INVALID_CMS_SIGNATURE``.
  - Control 3 (Fault Injection, R7): Anisette returns HTTP 503 at ``T0 + 31s`` ->
    existing valid ``.ipa`` stays byte-identical (atomic rollback), ``expiry_warning``
    fires, retry at ``T0 + 40s`` succeeds with ``E2 = T0 + 100s``.
  - Control 4 (Slot Ceiling & Entitlements, R3/R6): 3-active-app & 10-App-ID weekly
    limits enforced; paid-only entitlements rejected; free-tier native APIs pass.
  - Unit checks for ``anisette.py``, ``gsa.py`` (RFC 5054 SRP-6a + s2k + SPD), and
    ``bootstrap.py``.

Stdlib plus ``openssl`` CLI; zero network egress outside ``127.0.0.1``.
"""
from __future__ import annotations

import datetime
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
import zipfile

# Support `python3 -I` execution directly from any cwd.
_PKG_PARENT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PKG_PARENT not in sys.path:
    sys.path.insert(0, _PKG_PARENT)

from personal_team.anisette import (  # noqa: E402
    AnisetteClient,
    AnisetteConfigError,
    validate_anisette_url,
)
from personal_team.bootstrap import (  # noqa: E402
    BootstrapCapabilities,
    build_install_command,
    build_pair_command,
    detect_capabilities,
)
from personal_team.devservices import (  # noqa: E402
    DevServicesClient,
    PersonalTeamQuotaTracker,
    QuotaExceededError,
    validate_personal_team_entitlements,
)
from personal_team.gsa import (  # noqa: E402
    SRP6aClient,
    SRP_G,
    SRP_N_2048,
    _create_hmac_key,
    _h,
    _h_int,
    _pad,
    decrypt_spd_aes_cbc,
    derive_s2k_password,
)
from personal_team.refresh_engine import AppRecord, RefreshEngine, RefreshEvent  # noqa: E402


TEAM_ID = "FREE0TEAM1"
BUNDLE_ID = "com.example.refreshprobe"
PROFILE_TTL_SECONDS = 60


def _run_openssl(args: list[str], *, inp: bytes | None = None) -> bytes:
    proc = subprocess.run(["openssl", *args], input=inp, capture_output=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"openssl {' '.join(args[:3])} failed: {proc.stderr.decode('utf-8', errors='replace').strip()}")
    return proc.stdout


class MockClock:
    def __init__(self, start: datetime.datetime) -> None:
        self._now = start

    def now(self) -> datetime.datetime:
        return self._now

    def advance(self, seconds: int) -> datetime.datetime:
        self._now = self._now + datetime.timedelta(seconds=seconds)
        return self._now


class LocalCMSAuthority:
    """Throwaway CA that signs real DER PKCS#7/CMS ``.mobileprovision`` blobs."""

    def __init__(self, workdir: str) -> None:
        self.workdir = workdir
        self.root_key = os.path.join(workdir, "root.key")
        self.root_pem = os.path.join(workdir, "root.pem")
        self.psign_key = os.path.join(workdir, "psign.key")
        self.psign_csr = os.path.join(workdir, "psign.csr")
        self.psign_pem = os.path.join(workdir, "psign.pem")
        self.psign_ext = os.path.join(workdir, "psign.ext")

        _run_openssl(
            [
                "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                "-keyout", self.root_key, "-out", self.root_pem,
                "-days", "30", "-subj", "/C=US/O=iNIX Test/CN=Test Root CA",
            ]
        )
        _run_openssl(
            [
                "req", "-new", "-newkey", "rsa:2048", "-nodes",
                "-keyout", self.psign_key, "-out", self.psign_csr,
                "-subj", "/C=US/O=iNIX Test/CN=Test Profile Signer",
            ]
        )
        with open(self.psign_ext, "w", encoding="utf-8") as fh:
            fh.write("basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n")
        _run_openssl(
            [
                "x509", "-req", "-in", self.psign_csr, "-days", "30",
                "-extfile", self.psign_ext, "-CA", self.root_pem,
                "-CAkey", self.root_key, "-CAcreateserial", "-out", self.psign_pem,
            ]
        )

    def mint_profile(
        self,
        *,
        created_at: datetime.datetime,
        ttl_seconds: int = PROFILE_TTL_SECONDS,
        bundle_id: str = BUNDLE_ID,
        team_id: str = TEAM_ID,
    ) -> tuple[bytes, dict[str, object]]:
        expires_at = created_at + datetime.timedelta(seconds=ttl_seconds)
        plist_data: dict[str, object] = {
            "Name": f"iOS Team Provisioning Profile: {bundle_id}",
            "UUID": str(uuid.uuid4()).upper(),
            "TeamIdentifier": [team_id],
            "TeamName": "Personal Team Test",
            "ApplicationIdentifierPrefix": [team_id],
            "Platform": ["iOS"],
            "CreationDate": created_at,
            "ExpirationDate": expires_at,
            "Entitlements": {
                "application-identifier": f"{team_id}.{bundle_id}",
                "com.apple.developer.team-identifier": team_id,
                "get-task-allow": True,
                "keychain-access-groups": [f"{team_id}.*"],
            },
            "Version": 1,
        }
        raw_plist = plistlib.dumps(plist_data, fmt=plistlib.FMT_XML)
        in_path = os.path.join(self.workdir, "profile_in.plist")
        out_path = os.path.join(self.workdir, "profile_out.mobileprovision")
        with open(in_path, "wb") as fh:
            fh.write(raw_plist)
        _run_openssl(
            [
                "cms", "-sign", "-nodetach", "-binary", "-outform", "DER",
                "-in", in_path, "-signer", self.psign_pem, "-inkey", self.psign_key,
                "-out", out_path,
            ]
        )
        with open(out_path, "rb") as fh:
            return fh.read(), plist_data


class AmfidGate:
    """Simulated iOS ``amfid`` launch gate enforcing CMS integrity and profile expiry."""

    def __init__(self, root_ca_pem_path: str) -> None:
        self.root_ca_pem_path = root_ca_pem_path

    def verify_ipa(self, ipa_path: str, now: datetime.datetime) -> tuple[bool, str, dict[str, object] | None]:
        with zipfile.ZipFile(ipa_path, "r") as zf:
            profiles = [n for n in zf.namelist() if n.endswith(".app/embedded.mobileprovision")]
            if len(profiles) != 1:
                return False, "ERR_MISSING_PROFILE", None
            cms_bytes = zf.read(profiles[0])
        return self.verify_profile_bytes(cms_bytes, now)

    def verify_profile_bytes(
        self,
        cms_bytes: bytes,
        now: datetime.datetime,
    ) -> tuple[bool, str, dict[str, object] | None]:
        with tempfile.TemporaryDirectory() as tmp:
            in_cms = os.path.join(tmp, "embedded.mobileprovision")
            out_plist = os.path.join(tmp, "verified.plist")
            with open(in_cms, "wb") as fh:
                fh.write(cms_bytes)
            proc = subprocess.run(
                [
                    "openssl", "cms", "-verify", "-inform", "DER",
                    "-in", in_cms, "-out", out_plist,
                    "-CAfile", self.root_ca_pem_path, "-purpose", "any",
                ],
                capture_output=True,
                check=False,
            )
            if proc.returncode != 0:
                return False, "ERR_INVALID_CMS_SIGNATURE", None
            with open(out_plist, "rb") as fh:
                plist = plistlib.load(fh)
        exp = plist.get("ExpirationDate")
        if not isinstance(exp, datetime.datetime):
            return False, "ERR_INVALID_EXPIRATION", None
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=datetime.timezone.utc)
        if now >= exp:
            return False, "ERR_PROFILE_EXPIRED", plist
        return True, "VALID", plist


def _write_test_ipa(path: str, profile_bytes: bytes, payload_tag: str = "probe-v1") -> None:
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "Payload/InixRefreshProbe.app/Info.plist",
            plistlib.dumps(
                {
                    "CFBundleIdentifier": BUNDLE_ID,
                    "CFBundleName": "InixRefreshProbe",
                    "CFBundleExecutable": "InixRefreshProbe",
                },
                fmt=plistlib.FMT_XML,
            ),
        )
        zf.writestr("Payload/InixRefreshProbe.app/InixRefreshProbe", payload_tag.encode("utf-8"))
        zf.writestr("Payload/InixRefreshProbe.app/embedded.mobileprovision", profile_bytes)


def _resign_ipa_with_profile(src_ipa: str, profile_bytes: bytes, dst_ipa: str) -> datetime.datetime:
    """Re-pack the staged ``.ipa`` with the new CMS-signed ``embedded.mobileprovision``."""
    with zipfile.ZipFile(src_ipa, "r") as zin, zipfile.ZipFile(
        dst_ipa, "w", compression=zipfile.ZIP_DEFLATED
    ) as zout:
        for item in zin.infolist():
            if item.filename.endswith(".app/embedded.mobileprovision"):
                zout.writestr(item, profile_bytes)
            else:
                zout.writestr(item, zin.read(item.filename))
    # Extract verified ExpirationDate from the newly minted profile.
    with tempfile.TemporaryDirectory() as tmp:
        p_in = os.path.join(tmp, "p.mobileprovision")
        p_out = os.path.join(tmp, "p.plist")
        with open(p_in, "wb") as fh:
            fh.write(profile_bytes)
        _run_openssl(
            ["cms", "-verify", "-inform", "DER", "-noverify", "-in", p_in, "-out", p_out]
        )
        with open(p_out, "rb") as fh:
            plist = plistlib.load(fh)
    exp = plist["ExpirationDate"]
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=datetime.timezone.utc)
    return exp


def _sha256(path: str) -> str:
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def _start_mock_servers(
    ca: LocalCMSAuthority,
    clock: MockClock,
) -> tuple[ThreadingHTTPServer, ThreadingHTTPServer, dict[str, object]]:
    state: dict[str, object] = {
        "anisette_status": 200,
        "anisette_hits": 0,
        "devservices_hits": 0,
        "minted_profiles": [],
    }

    class AnisetteHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            state["anisette_hits"] = int(state["anisette_hits"]) + 1
            code = int(state["anisette_status"])
            if code != 200:
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"error":"service unavailable"}')
                return
            payload = {
                "X-Apple-I-MD": "MOCK_MD_TOKEN",
                "X-Apple-I-MD-M": "MOCK_MACHINE_ID",
                "X-Apple-I-MD-RINFO": "17106176",
                "X-MMe-Client-Info": "<Linux> <iNIX/1.0>",
            }
            body = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

    class DevServicesHandler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            _ = self.rfile.read(length)
            state["devservices_hits"] = int(state["devservices_hits"]) + 1
            if self.path.endswith("downloadTeamProvisioningProfile.action"):
                prof_bytes, plist = ca.mint_profile(
                    created_at=clock.now(),
                    ttl_seconds=PROFILE_TTL_SECONDS,
                )
                state["minted_profiles"].append(plist)  # type: ignore[union-attr]
                resp = {
                    "resultCode": 0,
                    "provisioningProfile": {
                        "encodedProfile": prof_bytes,
                        "UUID": plist["UUID"],
                    },
                }
            else:
                resp = {"resultCode": 0}
            body = plistlib.dumps(resp, fmt=plistlib.FMT_XML)
            self.send_response(200)
            self.send_header("Content-Type", "text/x-xml-plist")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

    anisette_srv = ThreadingHTTPServer(("127.0.0.1", 0), AnisetteHandler)
    dev_srv = ThreadingHTTPServer(("127.0.0.1", 0), DevServicesHandler)
    threading.Thread(target=anisette_srv.serve_forever, daemon=True).start()
    threading.Thread(target=dev_srv.serve_forever, daemon=True).start()
    return anisette_srv, dev_srv, state


def _verify_module_unit_checks(workdir: str) -> None:
    # anisette config validation (zero hardcoded SaaS fallback)
    for bad in ("", "   ", "ftp://example.com", "not-a-url"):
        try:
            validate_anisette_url(bad)
            raise AssertionError(f"Expected AnisetteConfigError for {bad!r}")
        except AnisetteConfigError:
            pass
    assert validate_anisette_url("http://127.0.0.1:6969/") == "http://127.0.0.1:6969"

    # gsa SRP-6a round-trip + s2k/s2k_fo + SPD AES-256-CBC decryption
    salt = b"0123456789abcdef"
    pw_s2k = derive_s2k_password("hunter2", salt, 1000, protocol="s2k")
    pw_fo = derive_s2k_password("hunter2", salt, 1000, protocol="s2k_fo")
    assert len(pw_s2k) == 32 and len(pw_fo) == 32 and pw_s2k != pw_fo

    user = "user@example.com"
    client = SRP6aClient(user, a_priv=123456789012345678901234567890)
    b_priv = 987654321098765432109876543210
    x = _h_int(salt, _h(b":" + pw_s2k))
    v = pow(SRP_G, x, SRP_N_2048)
    B = (client.k * v + pow(SRP_G, b_priv, SRP_N_2048)) % SRP_N_2048
    m1, K = client.process_challenge(pw_s2k, salt, _pad(B))
    assert len(m1) == 32 and len(K) == 32
    expected_m2 = _h(_pad(client.A), m1, K)
    assert client.verify_server_proof(expected_m2)
    assert not client.verify_server_proof(bytes(b ^ 0xFF for b in expected_m2))

    # Encrypt a mock SPD plist with openssl and verify decrypt_spd_aes_cbc recovers it.
    spd_plain = plistlib.dumps({"adsid": "00012345", "GsIdmsToken": "tok-abc"}, fmt=plistlib.FMT_XML)
    key = _create_hmac_key(K, "extra data key:")
    iv = _create_hmac_key(K, "extra data iv:")[:16]
    spd_enc = _run_openssl(
        ["enc", "-e", "-aes-256-cbc", "-K", key.hex(), "-iv", iv.hex()],
        inp=spd_plain,
    )
    spd_dec = decrypt_spd_aes_cbc(spd_enc, K)
    assert spd_dec["adsid"] == "00012345" and spd_dec["GsIdmsToken"] == "tok-abc"

    # bootstrap capability detection & command generation (Linux, zero Mac)
    _ = detect_capabilities()
    fake_caps = BootstrapCapabilities(
        has_pymobiledevice3=True,
        idevice_id=None,
        idevicepair=None,
        ideviceinstaller=None,
        usbmuxd="/usr/sbin/usbmuxd",
    )
    pair_cmd = build_pair_command(fake_caps, os.path.join(workdir, "pair.plist"), udid="00008110-TEST")
    inst_cmd = build_install_command(fake_caps, os.path.join(workdir, "app.ipa"), udid="00008110-TEST")
    assert "pymobiledevice3" in pair_cmd and "--udid" in pair_cmd
    assert "pymobiledevice3" in inst_cmd and "install" in inst_cmd
    print("ok: unit checks (anisette config, gsa SRP-6a/s2k/SPD, bootstrap)")


def main() -> int:
    t0 = datetime.datetime(2026, 12, 28, 12, 0, 0, tzinfo=datetime.timezone.utc)
    with tempfile.TemporaryDirectory(prefix="inix-layer-b-") as workdir:
        _verify_module_unit_checks(workdir)

        ca = LocalCMSAuthority(workdir)
        gate = AmfidGate(ca.root_pem)
        clock = MockClock(t0)
        anisette_srv, dev_srv, state = _start_mock_servers(ca, clock)
        try:
            anisette_url = f"http://127.0.0.1:{anisette_srv.server_port}"
            dev_url = f"http://127.0.0.1:{dev_srv.server_port}"

            # Mint initial 60s-TTL profile E1 = T0 + 60s
            p1_bytes, p1_plist = ca.mint_profile(created_at=t0, ttl_seconds=PROFILE_TTL_SECONDS)
            e1 = p1_plist["ExpirationDate"]
            assert isinstance(e1, datetime.datetime)
            assert e1 == t0 + datetime.timedelta(seconds=60)

            # ---- Control 1: Auto-Refresh OFF ----
            ipa_off = os.path.join(workdir, "probe_off.ipa")
            _write_test_ipa(ipa_off, p1_bytes)
            ok0, code0, _ = gate.verify_ipa(ipa_off, t0)
            assert ok0 and code0 == "VALID", (ok0, code0)
            ok1, code1, _ = gate.verify_ipa(ipa_off, t0 + datetime.timedelta(seconds=61))
            assert not ok1 and code1 == "ERR_PROFILE_EXPIRED", (ok1, code1)
            print("ok: Control 1 (Auto-Refresh OFF) blocked at T0+61s with ERR_PROFILE_EXPIRED")

            # ---- Control 2: Auto-Refresh ON (refresh_before_expiry = 30s) ----
            ipa_on = os.path.join(workdir, "probe_on.ipa")
            _write_test_ipa(ipa_on, p1_bytes)
            clock._now = t0
            events_c2: list[RefreshEvent] = []
            engine_c2 = RefreshEngine(
                anisette_client=AnisetteClient(anisette_url, timeout=5.0),
                devservices_factory=lambda hdrs: DevServicesClient(
                    adsid="0001",
                    xcode_token="mock-tok",
                    anisette_headers=hdrs,
                    base_url=dev_url,
                    timeout=5.0,
                ),
                resign_fn=_resign_ipa_with_profile,
                refresh_before_expiry=datetime.timedelta(seconds=30),
                clock=clock.now,
                event_handler=events_c2.append,
            )
            engine_c2.register_app(
                AppRecord(
                    bundle_id=BUNDLE_ID,
                    team_id=TEAM_ID,
                    app_id_id="APPID1",
                    ipa_path=ipa_on,
                    expiration_date=e1,
                )
            )
            clock.advance(31)  # T0 + 31s (29s left <= 30s threshold)
            res_c2 = engine_c2.run_tick()
            assert len(res_c2) == 1 and res_c2[0].kind == "refresh_succeeded", res_c2
            e2 = engine_c2.get_app(BUNDLE_ID).expiration_date
            assert e2 == t0 + datetime.timedelta(seconds=91), e2
            ok2, code2, _ = gate.verify_ipa(ipa_on, t0 + datetime.timedelta(seconds=61))
            assert ok2 and code2 == "VALID", (ok2, code2)

            # Tamper ExpirationDate inside CMS blob -> amfid MUST reject
            tampered = bytearray(p1_bytes)
            needle = b"2026-12-28T12:01:00Z"
            idx = tampered.find(needle)
            assert idx != -1, "expected ExpirationDate string in DER CMS payload"
            tampered[idx + len(needle) - 3] = ord("9")
            ok_t, code_t, _ = gate.verify_profile_bytes(bytes(tampered), t0)
            assert not ok_t and code_t == "ERR_INVALID_CMS_SIGNATURE", (ok_t, code_t)
            print("ok: Control 2 (Auto-Refresh ON) refreshed E2=T0+91s, valid at T0+61s, tamper rejected")

            # ---- Control 3: Fault Injection (Anisette HTTP 503 -> Atomic Rollback + Retry) ----
            ipa_fault = os.path.join(workdir, "probe_fault.ipa")
            _write_test_ipa(ipa_fault, p1_bytes)
            orig_sha = _sha256(ipa_fault)
            clock._now = t0
            events_c3: list[RefreshEvent] = []
            engine_c3 = RefreshEngine(
                anisette_client=AnisetteClient(anisette_url, timeout=5.0),
                devservices_factory=lambda hdrs: DevServicesClient(
                    adsid="0001",
                    xcode_token="mock-tok",
                    anisette_headers=hdrs,
                    base_url=dev_url,
                    timeout=5.0,
                ),
                resign_fn=_resign_ipa_with_profile,
                refresh_before_expiry=datetime.timedelta(seconds=30),
                clock=clock.now,
                event_handler=events_c3.append,
            )
            engine_c3.register_app(
                AppRecord(
                    bundle_id=BUNDLE_ID,
                    team_id=TEAM_ID,
                    app_id_id="APPID1",
                    ipa_path=ipa_fault,
                    expiration_date=e1,
                )
            )
            # Inject 503 at T0 + 31s
            state["anisette_status"] = 503
            clock.advance(31)
            res_fail = engine_c3.run_tick()
            assert res_fail[0].kind == "refresh_failed_rollback", res_fail
            assert any(ev.kind == "expiry_warning" for ev in events_c3), events_c3
            assert _sha256(ipa_fault) == orig_sha, "IPA was modified during failed refresh!"
            ok_still, code_still, _ = gate.verify_ipa(ipa_fault, t0 + datetime.timedelta(seconds=31))
            assert ok_still and code_still == "VALID", (ok_still, code_still)

            # Recover Anisette and retry at T0 + 40s
            state["anisette_status"] = 200
            clock.advance(9)  # T0 + 40s
            res_retry = engine_c3.run_tick()
            assert res_retry[0].kind == "refresh_succeeded", res_retry
            e3 = engine_c3.get_app(BUNDLE_ID).expiration_date
            assert e3 == t0 + datetime.timedelta(seconds=100), e3
            ok_r, code_r, _ = gate.verify_ipa(ipa_fault, t0 + datetime.timedelta(seconds=61))
            assert ok_r and code_r == "VALID", (ok_r, code_r)
            print("ok: Control 3 (Fault Injection) 503 rolled back cleanly, warned, retry succeeded E2=T0+100s")

            # ---- Control 4: Slot Ceiling (R6) & Entitlement Validation (R3) ----
            quota = PersonalTeamQuotaTracker()
            for i in range(3):
                quota.activate_app(f"com.example.app{i}")
            try:
                quota.activate_app("com.example.app3")
                raise AssertionError("4th active app must exceed ceiling")
            except QuotaExceededError:
                pass
            for i in range(10):
                quota.register_app_id(f"com.example.id{i}", t0)
            try:
                quota.register_app_id("com.example.id10", t0 + datetime.timedelta(days=1))
                raise AssertionError("11th App ID in 7d must exceed ceiling")
            except QuotaExceededError:
                pass
            # After 8 days, window rolls over cleanly.
            quota.register_app_id("com.example.id10", t0 + datetime.timedelta(days=8))

            paid_report = validate_personal_team_entitlements(
                {
                    "aps-environment": "development",
                    "com.apple.security.application-groups": ["group.com.example"],
                    "com.apple.developer.icloud-services": ["CloudKit"],
                    "com.apple.developer.associated-domains": ["applinks:example.com"],
                    "get-task-allow": True,
                }
            )
            assert not paid_report.ok
            assert set(paid_report.blocked.keys()) == {
                "aps-environment",
                "com.apple.security.application-groups",
                "com.apple.developer.icloud-services",
                "com.apple.developer.associated-domains",
            }
            free_report = validate_personal_team_entitlements(
                {
                    "application-identifier": f"{TEAM_ID}.{BUNDLE_ID}",
                    "com.apple.developer.team-identifier": TEAM_ID,
                    "get-task-allow": True,
                    "keychain-access-groups": [f"{TEAM_ID}.*"],
                },
                info_plist={
                    "NSBluetoothAlwaysUsageDescription": "BLE sensor",
                    "NSCameraUsageDescription": "Scanner",
                    "NSMicrophoneUsageDescription": "Audio",
                    "NSSupportsLiveActivities": True,
                },
            )
            assert free_report.ok and not free_report.blocked
            print("ok: Control 4 (Slot Ceiling R6 & Entitlements R3) verified")
        finally:
            anisette_srv.shutdown()
            dev_srv.shutdown()
            anisette_srv.server_close()
            dev_srv.server_close()

    print("mo-0qpeay Layer B forced-expiry verification harness passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
