#!/usr/bin/env python3 -I
"""Layer B Deterministic Forced-Expiry & Auto-Refresh Verification Harness (mo-0qpeay).

Spins up:
  1. A local mock Anisette v3 HTTP server (with fault-injection HTTP 503 toggle
     and 3xx redirect test).
  2. A local mock ``developerservices2`` HTTP server backed by a throwaway CA that
     mints real PKCS#7/CMS-signed ``.mobileprovision`` profiles with a ``60s`` TTL.
  3. A controllable mock clock starting at ``T0``.
  4. A simulated ``amfid`` launch gate verifying BOTH CMS signature integrity
     (via ``openssl cms -verify -inform DER -CAfile <root>``) AND ``now < ExpirationDate``.

Deterministic controls:
  - Unit checks:
    * ``anisette.py`` config validation (loopback-only plain HTTP, explicit override)
      and ``AnisetteHeaders.__repr__`` secret redaction.
    * ``gsa.py`` RFC 5054 SRP-6a round-trip, PBKDF2 cap, ``B`` bounds, fail-closed
      without ``cryptography`` (for both ``SPD`` AES-CBC and ``et`` AES-GCM),
      non-16-byte SPD ``GSAProtocolError``, and ``GrandSlamClient`` mock tests
      (happy path, missing ``M2`` rejection, AltSign 2FA flow with
      ``GET /auth/verify/trusteddevice`` + ``GET /grandslam/GsService2/validate``
      with ``security-code`` header + ``base64(dsid:token)`` + top-level ``ec``,
      and app-token ``spd['sk']`` HMAC checksum + ``et`` AES-GCM decryption).
    * ``bootstrap.py`` UDID validation, ``0600`` pairing file export (including
      tightening pre-existing ``0644`` files via ``fchmod`` before write),
      missing record rejection, and ``-I`` flag on ``pymobiledevice3``.
    * HTTP 3xx redirect refusal across ``anisette``, ``gsa``, and ``devservices``.
  - Control 1 (Auto-Refresh OFF): clock at ``T0 + 61s`` -> ``ERR_PROFILE_EXPIRED``.
  - Control 2 (Auto-Refresh ON, ``refresh_before_expiry = 30s``): at ``T0 + 31s``,
    ``RefreshEngine`` requires ``profile_verifier`` by default, verifies CMS
    signature via ``verify_provisioning_profile``, refreshes ``E2 = T0 + 91s``,
    preserves IPA mode, passes at ``T0 + 61s``; valid-future-date tamper
    (``2099-01-01T00:00:00Z``) is rejected with ``ERR_INVALID_CMS_SIGNATURE``;
    ``UNSIGNED GARBAGE``, metadata mismatches, and mismatched/regressed expiries
    are rejected.
  - Control 3 (Fault Injection, R7):
    * Anisette HTTP 503 at ``T0 + 31s`` -> atomic rollback, ``expiry_warning``,
      retry at ``T0 + 40s`` succeeds with ``E2 = T0 + 100s``.
    * Mid-refresh failures (``RuntimeError``, ``subprocess.CalledProcessError``,
      ``zlib.error``, ``zipfile.BadZipFile``) after mutating target IPA -> atomic
      rollback restores exact original bytes/mode/expiry, leaves zero staged temp
      files, emits ``expiry_warning``, and allows subsequent apps in ``run_tick``
      to refresh.
    * Failing event callback never aborts ``run_tick``; absent record raises
      ``KeyError``; timezone-naive record expiry is normalized to UTC.
  - Control 4 (Slot Ceiling & Entitlements, R3/R6): 3-active-app & 10-App-ID weekly
    limits enforced; paid-only entitlements rejected; free-tier native APIs pass.

Note: offline tests verify the AltSign wire protocol against mock servers;
live Apple server authentication requires an interactive Apple ID credential run.

Stdlib plus ``openssl`` CLI; zero network egress outside ``127.0.0.1``.
"""
from __future__ import annotations

import base64
import builtins
import datetime
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import plistlib
import stat
import subprocess
import sys
import tempfile
import threading
import uuid
import zipfile
import zlib

# Support `python3 -I` execution directly from any cwd.
_PKG_PARENT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PKG_PARENT not in sys.path:
    sys.path.insert(0, _PKG_PARENT)

from personal_team.anisette import (  # noqa: E402
    AnisetteClient,
    AnisetteConfigError,
    AnisetteError,
    AnisetteHeaders,
    validate_anisette_url,
)
from personal_team.bootstrap import (  # noqa: E402
    BootstrapCapabilities,
    BootstrapError,
    build_install_command,
    build_pair_command,
    detect_capabilities,
    export_pairing_file,
    validate_udid,
)
from personal_team.devservices import (  # noqa: E402
    DevServicesClient,
    DevServicesError,
    PersonalTeamQuotaTracker,
    QuotaExceededError,
    validate_personal_team_entitlements,
)
from personal_team.gsa import (  # noqa: E402
    GSAError,
    GSAProtocolError,
    GSATwoFactorRequired,
    GrandSlamClient,
    MAX_PBKDF2_ITERATIONS,
    SECONDARY_AUTH_ERROR_CODE,
    SRP6aClient,
    SRP_G,
    SRP_N_2048,
    _create_hmac_key,
    _h,
    _h_int,
    _pad,
    decrypt_app_token_aes_gcm,
    decrypt_spd_aes_cbc,
    derive_s2k_password,
)
from personal_team.refresh_engine import (  # noqa: E402
    AppRecord,
    RefreshEngine,
    RefreshError,
    RefreshEvent,
    verify_provisioning_profile,
)


TEAM_ID = "FREE0TEAM1"
BUNDLE_ID = "com.example.refreshprobe"
PROFILE_TTL_SECONDS = 60


def _run_openssl(args: list[str], *, inp: bytes | None = None) -> bytes:
    proc = subprocess.run(["openssl", *args], input=inp, capture_output=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(
            f"openssl {' '.join(args[:3])} failed: {proc.stderr.decode('utf-8', errors='replace').strip()}"
        )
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

    def verify_and_extract_expiry(self, cms_bytes: bytes, now: datetime.datetime) -> datetime.datetime:
        ok, code, plist = self.verify_profile_bytes(cms_bytes, now)
        if not ok or plist is None:
            raise RuntimeError(f"CMS profile verification failed: {code}")
        exp = plist["ExpirationDate"]
        assert isinstance(exp, datetime.datetime)
        return exp if exp.tzinfo is not None else exp.replace(tzinfo=datetime.timezone.utc)


def _write_test_ipa(path: str, profile_bytes: bytes, payload_tag: str = "probe-v1", mode: int = 0o644) -> None:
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
    os.chmod(path, mode)


def _make_resigner(gate: AmfidGate):
    def _resign_ipa_with_profile(src_ipa: str, profile_bytes: bytes, dst_ipa: str) -> datetime.datetime:
        # Always verify CMS signature against the trusted root (never -noverify).
        now_approx = datetime.datetime.now(datetime.timezone.utc)
        ok, code, plist = gate.verify_profile_bytes(profile_bytes, datetime.datetime(2020, 1, 1, tzinfo=datetime.timezone.utc))
        if not ok or plist is None:
            raise RuntimeError(f"Refusing to embed unverified profile: {code}")
        with zipfile.ZipFile(src_ipa, "r") as zin, zipfile.ZipFile(
            dst_ipa, "w", compression=zipfile.ZIP_DEFLATED
        ) as zout:
            for item in zin.infolist():
                if item.filename.endswith(".app/embedded.mobileprovision"):
                    zout.writestr(item, profile_bytes)
                else:
                    zout.writestr(item, zin.read(item.filename))
        exp = plist["ExpirationDate"]
        assert isinstance(exp, datetime.datetime)
        _ = now_approx
        return exp if exp.tzinfo is not None else exp.replace(tzinfo=datetime.timezone.utc)

    return _resign_ipa_with_profile


def _sha256(path: str) -> str:
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def _start_mock_servers(
    ca: LocalCMSAuthority,
    clock: MockClock,
) -> tuple[ThreadingHTTPServer, ThreadingHTTPServer, ThreadingHTTPServer, dict[str, object]]:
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
            if self.path.partition("?")[0].endswith("downloadTeamProvisioningProfile.action"):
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

    class RedirectHandler(BaseHTTPRequestHandler):
        def _bounce(self) -> None:
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:9/leak")
            self.end_headers()

        def do_GET(self) -> None:  # noqa: N802
            self._bounce()

        def do_POST(self) -> None:  # noqa: N802
            self._bounce()

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

    anisette_srv = ThreadingHTTPServer(("127.0.0.1", 0), AnisetteHandler)
    dev_srv = ThreadingHTTPServer(("127.0.0.1", 0), DevServicesHandler)
    redir_srv = ThreadingHTTPServer(("127.0.0.1", 0), RedirectHandler)
    for srv in (anisette_srv, dev_srv, redir_srv):
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    return anisette_srv, dev_srv, redir_srv, state


def _verify_gsa_client_flows() -> None:
    salt = b"0123456789abcdef"
    pw_s2k = derive_s2k_password("hunter2", salt, 1000, protocol="s2k")
    pw_fo = derive_s2k_password("hunter2", salt, 1000, protocol="s2k_fo")
    assert len(pw_s2k) == 32 and len(pw_fo) == 32 and pw_s2k != pw_fo

    # PBKDF2 iteration cap enforced
    try:
        derive_s2k_password("hunter2", salt, MAX_PBKDF2_ITERATIONS + 1)
        raise AssertionError("PBKDF2 cap should reject excessive iterations")
    except GSAProtocolError:
        pass

    # B bounds enforced (0 and >= N and oversized bytes)
    c_bounds = SRP6aClient("user@example.com", a_priv=42)
    for bad_b in (b"\x00" * 256, (SRP_N_2048).to_bytes(256, "big"), b"\x01" * 257):
        try:
            c_bounds.process_challenge(pw_s2k, salt, bad_b)
            raise AssertionError("Out-of-bounds B should fail")
        except GSAProtocolError:
            pass

    # B1: verify decrypt_spd_aes_cbc fails closed when cryptography is unavailable
    # and never calls subprocess with -K/-iv.
    real_import = builtins.__import__

    def _block_cryptography(name: str, *args: object, **kwargs: object):
        if name.startswith("cryptography"):
            raise ImportError("blocked for security test")
        return real_import(name, *args, **kwargs)

    builtins.__import__ = _block_cryptography
    try:
        try:
            decrypt_spd_aes_cbc(b"x" * 32, b"k" * 32)
            raise AssertionError("decrypt_spd_aes_cbc must fail closed without cryptography")
        except GSAError as exc:
            assert "cryptography" in str(exc)
        try:
            decrypt_app_token_aes_gcm(b"XYZ" + b"\x00" * 32, b"k" * 32)
            raise AssertionError("decrypt_app_token_aes_gcm must fail closed without cryptography")
        except GSAError as exc:
            assert "cryptography" in str(exc)
    finally:
        builtins.__import__ = real_import

    # Helper to build a mock GrandSlam transport with optional missing M2, 2FA, or encrypted et
    b_priv = 987654321098765432109876543210
    sk_key = b"app-token-sk-0123456789abcdef012"
    expected_id_tok = base64.b64encode(b"00012345:tok-abc").decode("ascii")

    def _make_mock_transport(
        *,
        omit_m2: bool = False,
        require_2fa_once: bool = False,
        fail_2fa_ec: int | None = None,
        use_top_level_ec: bool = True,
        encrypted_et: bool = False,
    ):
        calls: list[tuple[str, str, dict[str, object] | None, dict[str, str]]] = []
        state = {"needs_2fa": require_2fa_once, "session_key": b"", "a_bytes": b""}

        def get_transport(url: str, headers: dict[str, str], timeout: float) -> tuple[int, bytes]:
            # AltSign 2FA step 1: GET /auth/verify/trusteddevice
            if url.endswith("/auth/verify/trusteddevice"):
                assert headers.get("X-Apple-Identity-Token") == expected_id_tok
                assert headers.get("X-Apple-I-Identity-Id") == "00012345"
                calls.append(("GET:trusteddevice", url, None, headers))
                return 200, b""

            # AltSign 2FA step 2: GET /grandslam/GsService2/validate (security-code header)
            if url.endswith("/grandslam/GsService2/validate"):
                assert headers.get("X-Apple-Identity-Token") == expected_id_tok
                assert headers.get("X-Apple-I-Identity-Id") == "00012345"
                assert headers.get("security-code") == "123456"
                calls.append(("GET:validate", url, None, headers))
                if fail_2fa_ec is not None:
                    resp_2fa = {"ec": fail_2fa_ec, "em": "bad code"}
                else:
                    state["needs_2fa"] = False
                    resp_2fa = {"ec": 0}
                payload_2fa = resp_2fa if use_top_level_ec else {"Response": resp_2fa}
                return 200, plistlib.dumps(payload_2fa, fmt=plistlib.FMT_XML)

            raise AssertionError(f"unexpected GET URL {url}")

        def transport(url: str, body: bytes, headers: dict[str, str], timeout: float) -> tuple[int, bytes]:
            if url.endswith("/auth/verify/trusteddevice") or url.endswith("/grandslam/GsService2/validate"):
                raise AssertionError(f"2FA endpoint {url} must use GET, not POST")

            env = plistlib.loads(body)
            req = env["Request"]
            op = req["o"]
            calls.append((str(op), url, req, headers))
            if op == "init":
                state["a_bytes"] = req["A2k"]
                A = int.from_bytes(req["A2k"], "big")
                x = _h_int(salt, _h(b":" + pw_s2k))
                v = pow(SRP_G, x, SRP_N_2048)
                k = _h_int(_pad(SRP_N_2048), _pad(SRP_G))
                B = (k * v + pow(SRP_G, b_priv, SRP_N_2048)) % SRP_N_2048
                u = _h_int(_pad(A), _pad(B))
                S = pow((A * pow(v, u, SRP_N_2048)) % SRP_N_2048, b_priv, SRP_N_2048)
                state["session_key"] = _h(S.to_bytes((S.bit_length() + 7) // 8, "big"))
                return 200, plistlib.dumps(
                    {"Response": {"Status": {"ec": 0}, "s": salt, "B": _pad(B), "i": 1000, "c": "c-1", "sp": "s2k"}},
                    fmt=plistlib.FMT_XML,
                )
            if op == "complete":
                K = state["session_key"]
                m2 = _h(state["a_bytes"], req["M1"], K)
                spd_plain = plistlib.dumps(
                    {"adsid": "00012345", "GsIdmsToken": "tok-abc", "sk": sk_key, "c": b"cookie"},
                    fmt=plistlib.FMT_XML,
                )
                # Use openssl solely inside test fixture to produce ciphertext.
                key = _create_hmac_key(K, "extra data key:")
                iv = _create_hmac_key(K, "extra data iv:")[:16]
                spd_enc = _run_openssl(
                    ["enc", "-e", "-aes-256-cbc", "-K", key.hex(), "-iv", iv.hex()],
                    inp=spd_plain,
                )
                resp: dict[str, object] = {"spd": spd_enc}
                if not omit_m2:
                    resp["M2"] = m2
                if state["needs_2fa"]:
                    resp["Status"] = {"ec": SECONDARY_AUTH_ERROR_CODE, "au": "trustedDeviceSecondaryAuth"}
                else:
                    resp["Status"] = {"ec": 0}
                return 200, plistlib.dumps({"Response": resp}, fmt=plistlib.FMT_XML)
            if op == "apptokens":
                assert req["u"] == "00012345" and req["t"] == "tok-abc"
                expected_cs = hmac.new(sk_key, b"apptokens00012345com.apple.gs.xcode.auth", "sha256").digest()
                assert hmac.compare_digest(req["checksum"], expected_cs), "app-token checksum must use spd['sk']"
                tok_plist = {"t": {"com.apple.gs.xcode.auth": {"token": "xcode-tok"}}}
                if encrypted_et:
                    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

                    hdr = b"XYZ"
                    iv = b"0123456789abcdef"
                    seal_key = state["session_key"] if encrypted_et == "wrong_key" else sk_key
                    ct = AESGCM(seal_key).encrypt(iv, plistlib.dumps(tok_plist, fmt=plistlib.FMT_XML), hdr)
                    return 200, plistlib.dumps(
                        {"Response": {"Status": {"ec": 0}, "et": hdr + iv + ct}},
                        fmt=plistlib.FMT_XML,
                    )
                return 200, plistlib.dumps(
                    {"Response": {"Status": {"ec": 0}, **tok_plist}},
                    fmt=plistlib.FMT_XML,
                )
            raise AssertionError(f"unexpected op {op}")

        return transport, get_transport, calls

    # Test real decrypt_spd_aes_cbc only if cryptography is installed in this interpreter.
    has_crypto = False
    try:
        import cryptography  # noqa: F401
        has_crypto = True
    except ImportError:
        has_crypto = False

    if has_crypto:
        # Non-16-byte-multiple SPD ciphertext must raise GSAProtocolError, not raw ValueError.
        try:
            decrypt_spd_aes_cbc(b"not-16-bytes", b"k" * 32)
            raise AssertionError("non-16-byte SPD must raise GSAProtocolError")
        except GSAProtocolError:
            pass

    # Missing M2 MUST be rejected even when Status.ec == 0
    t_nom2, g_nom2, _ = _make_mock_transport(omit_m2=True)
    gsa_nom2 = GrandSlamClient({"X-Apple-I-MD": "m"}, transport=t_nom2, get_transport=g_nom2)
    try:
        gsa_nom2.authenticate("user@example.com", "hunter2")
        raise AssertionError("missing M2 must fail closed")
    except GSAProtocolError as exc:
        assert "M2" in str(exc)

    # Test B2 & B3 mock GrandSlam flows unconditionally (even without `cryptography`).
    # Real decrypt_spd_aes_cbc / decrypt_app_token_aes_gcm were already verified to fail closed
    # without `cryptography` above; when `cryptography` is absent, patch decrypt_spd_aes_cbc
    # strictly inside this test helper so happy-path, AltSign 2FA + re-login, repr redaction,
    # and spd['sk'] checksum are always exercised.
    import personal_team.gsa as gsa_mod

    orig_decrypt = gsa_mod.decrypt_spd_aes_cbc
    if not has_crypto:
        def _test_decrypt_fixture(spd_blob: bytes, session_key: bytes) -> dict[str, object]:
            key = _create_hmac_key(session_key, "extra data key:")
            iv = _create_hmac_key(session_key, "extra data iv:")[:16]
            plain = _run_openssl(
                ["enc", "-d", "-aes-256-cbc", "-K", key.hex(), "-iv", iv.hex()],
                inp=spd_blob,
            )
            return plistlib.loads(plain)

        gsa_mod.decrypt_spd_aes_cbc = _test_decrypt_fixture

    try:
        # Happy path + app-token spd['sk'] checksum
        t_ok, g_ok, _ = _make_mock_transport()
        gsa_ok = GrandSlamClient({"X-Apple-I-MD": "m"}, transport=t_ok, get_transport=g_ok)
        sess = gsa_ok.authenticate("user@example.com", "hunter2")
        assert "tok-abc" not in repr(sess), "GSASession repr must redact secrets"
        app_tok = gsa_ok.fetch_app_token(sess)
        assert app_tok.token == "xcode-tok"
        assert "xcode-tok" not in repr(app_tok), "GSAppToken repr must redact token"

        # AES-256-GCM encrypted app-token 'et' uses spd['sk'] (never SRP session_key)
        if has_crypto:
            t_et, g_et, _ = _make_mock_transport(encrypted_et=True)
            gsa_et = GrandSlamClient({"X-Apple-I-MD": "m"}, transport=t_et, get_transport=g_et)
            sess_et = gsa_et.authenticate("user@example.com", "hunter2")
            app_tok_et = gsa_et.fetch_app_token(sess_et)
            assert app_tok_et.token == "xcode-tok"

            # Sealing with SRP session_key instead of spd['sk'] MUST fail closed
            t_et_bad, g_et_bad, _ = _make_mock_transport(encrypted_et="wrong_key")
            gsa_et_bad = GrandSlamClient({"X-Apple-I-MD": "m"}, transport=t_et_bad, get_transport=g_et_bad)
            sess_et_bad = gsa_et_bad.authenticate("user@example.com", "hunter2")
            try:
                gsa_et_bad.fetch_app_token(sess_et_bad)
                raise AssertionError("et sealed with SRP session_key instead of spd['sk'] must fail")
            except GSAProtocolError:
                pass

        # 2FA trustedDeviceSecondaryAuth sends GET /auth/verify/trusteddevice BEFORE raising GSATwoFactorRequired
        t_2fa_req, g_2fa_req, calls_2fa_req = _make_mock_transport(require_2fa_once=True)
        gsa_2fa_req = GrandSlamClient({"X-Apple-I-MD": "m"}, transport=t_2fa_req, get_transport=g_2fa_req)
        try:
            gsa_2fa_req.authenticate("user@example.com", "hunter2")
            raise AssertionError("trustedDeviceSecondaryAuth must raise GSATwoFactorRequired")
        except GSATwoFactorRequired:
            pass
        assert [c[0] for c in calls_2fa_req] == ["init", "complete", "GET:trusteddevice"], calls_2fa_req

        # 2FA with code submits GET /grandslam/GsService2/validate with security-code header
        # (no duplicate trusteddevice request), accepts top-level ec=0, and re-runs login
        t_2fa_ok, g_2fa_ok, calls_2fa = _make_mock_transport(require_2fa_once=True, use_top_level_ec=True)
        gsa_2fa_ok = GrandSlamClient({"X-Apple-I-MD": "m"}, transport=t_2fa_ok, get_transport=g_2fa_ok)
        sess_2fa = gsa_2fa_ok.authenticate("user@example.com", "hunter2", two_factor_code="123456")
        assert sess_2fa.adsid == "00012345"
        assert [c[0] for c in calls_2fa] == ["init", "complete", "GET:validate", "init", "complete"], calls_2fa

        # 2FA top-level non-zero ec fails closed
        t_2fa_bad, g_2fa_bad, _ = _make_mock_transport(require_2fa_once=True, fail_2fa_ec=-21669, use_top_level_ec=True)
        gsa_2fa_bad = GrandSlamClient({"X-Apple-I-MD": "m"}, transport=t_2fa_bad, get_transport=g_2fa_bad)
        try:
            gsa_2fa_bad.authenticate("user@example.com", "hunter2", two_factor_code="123456")
            raise AssertionError("top-level non-zero ec must fail 2FA")
        except GSAProtocolError as exc:
            assert "bad code" in str(exc) or "-21669" in str(exc)

        # 2FA Response-wrapped dict also works
        t_2fa_wrap, g_2fa_wrap, _ = _make_mock_transport(require_2fa_once=True, use_top_level_ec=False)
        gsa_2fa_wrap = GrandSlamClient({"X-Apple-I-MD": "m"}, transport=t_2fa_wrap, get_transport=g_2fa_wrap)
        sess_2fa_wrap = gsa_2fa_wrap.authenticate("user@example.com", "hunter2", two_factor_code="123456")
        assert sess_2fa_wrap.adsid == "00012345"
    finally:
        gsa_mod.decrypt_spd_aes_cbc = orig_decrypt


def _verify_module_unit_checks(workdir: str, redir_url: str) -> None:
    # anisette config validation (zero hardcoded SaaS fallback + loopback-only plain http)
    for bad in ("", "   ", "ftp://example.com", "not-a-url", "http://anisette.example.com"):
        try:
            validate_anisette_url(bad)
            raise AssertionError(f"Expected AnisetteConfigError for {bad!r}")
        except AnisetteConfigError:
            pass
    assert validate_anisette_url("http://127.0.0.1:6969/") == "http://127.0.0.1:6969"
    assert validate_anisette_url("http://anisette.example.com/", allow_insecure_http=True) == "http://anisette.example.com"

    # Low: AnisetteHeaders.__repr__ redacts OTP / sensitive headers
    ah = AnisetteHeaders(
        headers={
            "X-Apple-I-MD": "SUPER_SECRET_OTP",
            "X-Apple-I-MD-M": "SUPER_SECRET_MACHINE",
            "X-Apple-I-MD-RINFO": "17106176",
        }
    )
    ah_repr = repr(ah)
    assert "SUPER_SECRET_OTP" not in ah_repr and "SUPER_SECRET_MACHINE" not in ah_repr
    assert "<REDACTED>" in ah_repr and "17106176" in ah_repr

    # M7: all three HTTP clients refuse 3xx redirects
    try:
        AnisetteClient(redir_url, timeout=5.0).fetch_headers()
        raise AssertionError("AnisetteClient must refuse 3xx redirects")
    except AnisetteError as exc:
        assert "redirect" in str(exc).lower()
    try:
        GrandSlamClient({}, url=redir_url, timeout=5.0)._post_plist({"o": "init"})
        raise AssertionError("GrandSlamClient must refuse 3xx redirects")
    except GSAError as exc:
        assert "redirect" in str(exc).lower()
    try:
        DevServicesClient(adsid="1", xcode_token="t", base_url=redir_url, timeout=5.0).list_teams()
        raise AssertionError("DevServicesClient must refuse 3xx redirects")
    except DevServicesError as exc:
        assert "redirect" in str(exc).lower()

    # GSA B1/B2/B3 + Low tests
    _verify_gsa_client_flows()

    # bootstrap UDID validation, -I flag, missing lockdown record, and 0600 file mode
    _ = detect_capabilities()
    valid_udid = "00008110-001A2B3C4D5E6F78"
    assert validate_udid(valid_udid) == valid_udid
    assert validate_udid("a" * 40) == "a" * 40
    for bad_udid in ("../etc/passwd", "/etc/passwd", "bad udid", "12345"):
        try:
            validate_udid(bad_udid)
            raise AssertionError(f"Expected BootstrapError for {bad_udid!r}")
        except BootstrapError:
            pass
    try:
        export_pairing_file(os.path.join(workdir, "pair.plist"), udid=None, dry_run=True)
        raise AssertionError("export_pairing_file must require udid")
    except BootstrapError:
        pass

    fake_caps = BootstrapCapabilities(
        has_pymobiledevice3=True,
        idevice_id=None,
        idevicepair=None,
        ideviceinstaller=None,
        usbmuxd="/usr/sbin/usbmuxd",
    )
    pair_cmd = build_pair_command(fake_caps, os.path.join(workdir, "pair.plist"), udid=valid_udid)
    inst_cmd = build_install_command(fake_caps, os.path.join(workdir, "app.ipa"), udid=valid_udid)
    assert "-I" in pair_cmd and "pymobiledevice3" in pair_cmd and "--udid" in pair_cmd
    assert "-I" in inst_cmd and "pymobiledevice3" in inst_cmd and "install" in inst_cmd

    # Verify _write_private_file enforces 0600 on new and pre-existing 0644 files (M1 fchmod)
    from personal_team.bootstrap import _write_private_file

    priv_path = os.path.join(workdir, "pairing-private.plist")
    with open(priv_path, "wb") as fh:
        fh.write(b"old-public-placeholder")
    os.chmod(priv_path, 0o644)
    assert stat.S_IMODE(os.stat(priv_path).st_mode) == 0o644
    _write_private_file(priv_path, b"secret-pairing")
    assert stat.S_IMODE(os.stat(priv_path).st_mode) == 0o600
    print("ok: unit checks (anisette, no-redirect M7, gsa B1-B3, bootstrap M1-M3)")


def main() -> int:
    t0 = datetime.datetime(2026, 12, 28, 12, 0, 0, tzinfo=datetime.timezone.utc)
    with tempfile.TemporaryDirectory(prefix="inix-layer-b-") as workdir:
        ca = LocalCMSAuthority(workdir)
        gate = AmfidGate(ca.root_pem)
        clock = MockClock(t0)
        anisette_srv, dev_srv, redir_srv, state = _start_mock_servers(ca, clock)
        try:
            anisette_url = f"http://127.0.0.1:{anisette_srv.server_port}"
            dev_url = f"http://127.0.0.1:{dev_srv.server_port}"
            redir_url = f"http://127.0.0.1:{redir_srv.server_port}"

            _verify_module_unit_checks(workdir, redir_url)
            resigner = _make_resigner(gate)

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
            # M4: RefreshEngine requires profile_verifier by default unless opted out
            try:
                RefreshEngine(
                    anisette_client=AnisetteClient(anisette_url, timeout=5.0),
                    devservices_factory=lambda hdrs: DevServicesClient(
                        adsid="0001",
                        xcode_token="mock-tok",
                        anisette_headers=hdrs,
                        base_url=dev_url,
                        timeout=5.0,
                    ),
                    resign_fn=resigner,
                )
                raise AssertionError("RefreshEngine must require profile_verifier by default")
            except RefreshError:
                pass

            # M4: verify_provisioning_profile fails closed on missing ca_file, UNSIGNED GARBAGE,
            # wrong team/bundle/uuid/udid, and expired profiles; passes on valid signed profile.
            try:
                verify_provisioning_profile(p1_bytes, t0)
                raise AssertionError("verify_provisioning_profile must require ca_file by default")
            except RefreshError:
                pass
            try:
                verify_provisioning_profile(b"UNSIGNED GARBAGE", t0, ca_file=ca.root_pem)
                raise AssertionError("UNSIGNED GARBAGE must fail CMS verification")
            except RefreshError as exc:
                assert "ERR_INVALID_CMS_SIGNATURE" in str(exc)
            try:
                verify_provisioning_profile(b"UNSIGNED GARBAGE", t0, allow_metadata_only=True)
                raise AssertionError("UNSIGNED GARBAGE must fail metadata-only check")
            except RefreshError:
                pass
            assert (
                verify_provisioning_profile(
                    p1_bytes,
                    t0,
                    expected_team_id=TEAM_ID,
                    expected_bundle_id=BUNDLE_ID,
                    expected_uuid=str(p1_plist["UUID"]),
                    ca_file=ca.root_pem,
                )
                == e1
            )
            for kwargs in (
                {"expected_team_id": "WRONGTEAM1"},
                {"expected_bundle_id": "com.example.other"},
                {"expected_uuid": "00000000-0000-0000-0000-000000000000"},
                {"expected_udid": "00008110-001A2B3C4D5E6F78"},
            ):
                try:
                    verify_provisioning_profile(p1_bytes, t0, ca_file=ca.root_pem, **kwargs)
                    raise AssertionError(f"Expected RefreshError for {kwargs}")
                except RefreshError:
                    pass

            ipa_on = os.path.join(workdir, "probe_on.ipa")
            _write_test_ipa(ipa_on, p1_bytes, mode=0o640)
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
                resign_fn=resigner,
                profile_verifier=lambda b, ts: verify_provisioning_profile(
                    b,
                    ts,
                    expected_team_id=TEAM_ID,
                    expected_bundle_id=BUNDLE_ID,
                    ca_file=ca.root_pem,
                ),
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
            # Low: timezone-naive record expiry does not raise TypeError in should_refresh
            naive_rec = AppRecord(
                bundle_id="com.example.naive",
                team_id=TEAM_ID,
                app_id_id="APPIDN",
                ipa_path=ipa_on,
                expiration_date=e1.replace(tzinfo=None),
            )
            assert isinstance(engine_c2.should_refresh(naive_rec, t0), bool)

            # Low: absent record raises KeyError
            try:
                engine_c2.refresh_app("com.example.does-not-exist", now=t0)
                raise AssertionError("absent record must raise KeyError")
            except KeyError:
                pass

            clock.advance(31)  # T0 + 31s (29s left <= 30s threshold)
            res_c2 = engine_c2.run_tick()
            assert len(res_c2) == 1 and res_c2[0].kind == "refresh_succeeded", res_c2
            assert stat.S_IMODE(os.stat(ipa_on).st_mode) == 0o640, "IPA file mode must be preserved"
            e2 = engine_c2.get_app(BUNDLE_ID).expiration_date
            assert e2 == t0 + datetime.timedelta(seconds=91), e2
            ok2, code2, _ = gate.verify_ipa(ipa_on, t0 + datetime.timedelta(seconds=61))
            assert ok2 and code2 == "VALID", (ok2, code2)

            # M4: reject mismatched expiry between verifier and resigner
            def _mismatch_resigner(src_ipa: str, profile_bytes: bytes, dst_ipa: str) -> datetime.datetime:
                exp = resigner(src_ipa, profile_bytes, dst_ipa)
                return exp + datetime.timedelta(seconds=3600)

            engine_mismatch = RefreshEngine(
                anisette_client=AnisetteClient(anisette_url, timeout=5.0),
                devservices_factory=lambda hdrs: DevServicesClient(
                    adsid="0001",
                    xcode_token="mock-tok",
                    anisette_headers=hdrs,
                    base_url=dev_url,
                    timeout=5.0,
                ),
                resign_fn=_mismatch_resigner,
                profile_verifier=gate.verify_and_extract_expiry,
                refresh_before_expiry=datetime.timedelta(seconds=30),
                clock=clock.now,
            )
            engine_mismatch.register_app(
                AppRecord(
                    bundle_id=BUNDLE_ID,
                    team_id=TEAM_ID,
                    app_id_id="APPID1",
                    ipa_path=ipa_on,
                    expiration_date=e1,
                )
            )
            res_mm = engine_mismatch.refresh_app(BUNDLE_ID)
            assert res_mm.kind == "refresh_failed_rollback" and "does not match" in res_mm.message, res_mm

            # M4: reject regressed/non-advancing expiry
            engine_regress = RefreshEngine(
                anisette_client=AnisetteClient(anisette_url, timeout=5.0),
                devservices_factory=lambda hdrs: DevServicesClient(
                    adsid="0001",
                    xcode_token="mock-tok",
                    anisette_headers=hdrs,
                    base_url=dev_url,
                    timeout=5.0,
                ),
                resign_fn=resigner,
                profile_verifier=gate.verify_and_extract_expiry,
                refresh_before_expiry=datetime.timedelta(seconds=600),
                clock=clock.now,
            )
            engine_regress.register_app(
                AppRecord(
                    bundle_id=BUNDLE_ID,
                    team_id=TEAM_ID,
                    app_id_id="APPID1",
                    ipa_path=ipa_on,
                    expiration_date=t0 + datetime.timedelta(seconds=500),
                )
            )
            res_reg = engine_regress.refresh_app(BUNDLE_ID)
            assert res_reg.kind == "refresh_failed_rollback" and "did not advance" in res_reg.message, res_reg

            # Tamper ExpirationDate with a VALID future ISO timestamp (proves CMS check, not malformed date)
            tampered = bytearray(p1_bytes)
            needle = b"2026-12-28T12:01:00Z"
            replacement = b"2099-01-01T00:00:00Z"
            assert len(needle) == len(replacement)
            idx = tampered.find(needle)
            assert idx != -1, "expected ExpirationDate string in DER CMS payload"
            tampered[idx : idx + len(needle)] = replacement
            ok_t, code_t, _ = gate.verify_profile_bytes(bytes(tampered), t0)
            assert not ok_t and code_t == "ERR_INVALID_CMS_SIGNATURE", (ok_t, code_t)
            print("ok: Control 2 (Auto-Refresh ON) refreshed E2=T0+91s, mode preserved, valid-date tamper rejected")

            # ---- Control 3: Fault Injection (Anisette 503 + mid-refresh rollback + retry) ----
            fault_dir = os.path.join(workdir, "fault")
            ipa_fault = os.path.join(fault_dir, "probe_fault.ipa")
            _write_test_ipa(ipa_fault, p1_bytes, mode=0o640)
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
                resign_fn=resigner,
                profile_verifier=gate.verify_and_extract_expiry,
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
            # 3a: Inject Anisette 503 at T0 + 31s
            state["anisette_status"] = 503
            clock.advance(31)
            res_fail = engine_c3.run_tick()
            assert res_fail[0].kind == "refresh_failed_rollback", res_fail
            assert any(ev.kind == "expiry_warning" for ev in events_c3), events_c3
            assert _sha256(ipa_fault) == orig_sha, "IPA was modified during failed refresh!"
            assert not [n for n in os.listdir(fault_dir) if n.startswith(".inix-")], "staged temp file leaked"

            # 3b: Simulate mid-refresh corruption of target IPA followed by failure -> atomic restore!
            state["anisette_status"] = 200

            def _corrupt_and_fail(src_ipa: str, profile_bytes: bytes, dst_ipa: str) -> datetime.datetime:
                with open(src_ipa, "wb") as fh:
                    fh.write(b"corrupted-mid-refresh")
                raise RuntimeError("simulated mid-refresh crash")

            engine_mid = RefreshEngine(
                anisette_client=AnisetteClient(anisette_url, timeout=5.0),
                devservices_factory=lambda hdrs: DevServicesClient(
                    adsid="0001",
                    xcode_token="mock-tok",
                    anisette_headers=hdrs,
                    base_url=dev_url,
                    timeout=5.0,
                ),
                resign_fn=_corrupt_and_fail,
                profile_verifier=gate.verify_and_extract_expiry,
                refresh_before_expiry=datetime.timedelta(seconds=30),
                clock=clock.now,
            )
            engine_mid.register_app(
                AppRecord(
                    bundle_id=BUNDLE_ID,
                    team_id=TEAM_ID,
                    app_id_id="APPID1",
                    ipa_path=ipa_fault,
                    expiration_date=e1,
                )
            )
            res_mid = engine_mid.refresh_app(BUNDLE_ID)
            assert res_mid.kind == "refresh_failed_rollback", res_mid
            assert _sha256(ipa_fault) == orig_sha, "rollback must restore exact original IPA bytes"
            assert stat.S_IMODE(os.stat(ipa_fault).st_mode) == 0o640, "rollback must restore original mode"
            assert engine_mid.get_app(BUNDLE_ID).expiration_date == e1, "expiry must stay unchanged on rollback"
            assert not [n for n in os.listdir(fault_dir) if n.startswith(".inix-")], "staged temp file leaked"

            # 3c: M6 — inject subprocess.CalledProcessError, zlib.error, and zipfile.BadZipFile
            # after mutating target IPA; verify rollback, temp cleanup, warning event, and
            # continued run_tick execution for subsequent apps.
            ipa_second = os.path.join(fault_dir, "probe_second.ipa")
            _write_test_ipa(ipa_second, p1_bytes, mode=0o640)
            for label, exc_to_raise in (
                ("CalledProcessError", subprocess.CalledProcessError(1, ["codesign"])),
                ("zlib.error", zlib.error("Error -3 while decompressing")),
                ("BadZipFile", zipfile.BadZipFile("corrupt zip")),
            ):
                _write_test_ipa(ipa_fault, p1_bytes, mode=0o640)
                _write_test_ipa(ipa_second, p1_bytes, mode=0o640)
                orig_sha_loop = _sha256(ipa_fault)
                seen_events: list[RefreshEvent] = []

                def _fail_first_only(
                    src_ipa: str,
                    profile_bytes: bytes,
                    dst_ipa: str,
                    _exc: Exception = exc_to_raise,
                ) -> datetime.datetime:
                    if src_ipa == ipa_fault:
                        with open(src_ipa, "wb") as fh:
                            fh.write(b"corrupted-by-" + label.encode("utf-8"))
                        raise _exc
                    return resigner(src_ipa, profile_bytes, dst_ipa)

                def _flaky_handler(ev: RefreshEvent) -> None:
                    seen_events.append(ev)
                    if ev.kind == "expiry_warning":
                        raise RuntimeError("observer callback boom")

                engine_m6 = RefreshEngine(
                    anisette_client=AnisetteClient(anisette_url, timeout=5.0),
                    devservices_factory=lambda hdrs: DevServicesClient(
                        adsid="0001",
                        xcode_token="mock-tok",
                        anisette_headers=hdrs,
                        base_url=dev_url,
                        timeout=5.0,
                    ),
                    resign_fn=_fail_first_only,
                    profile_verifier=gate.verify_and_extract_expiry,
                    refresh_before_expiry=datetime.timedelta(seconds=30),
                    clock=clock.now,
                    event_handler=_flaky_handler,
                )
                engine_m6.register_app(
                    AppRecord(
                        bundle_id="com.example.failfirst",
                        team_id=TEAM_ID,
                        app_id_id="APPID1",
                        ipa_path=ipa_fault,
                        expiration_date=e1,
                    )
                )
                engine_m6.register_app(
                    AppRecord(
                        bundle_id="com.example.second",
                        team_id=TEAM_ID,
                        app_id_id="APPID2",
                        ipa_path=ipa_second,
                        expiration_date=e1,
                    )
                )
                res_m6 = engine_m6.run_tick()
                assert len(res_m6) == 2, res_m6
                assert res_m6[0].kind == "refresh_failed_rollback", (label, res_m6[0])
                assert res_m6[1].kind == "refresh_succeeded", (label, res_m6[1])
                assert any(ev.kind == "expiry_warning" and ev.bundle_id == "com.example.failfirst" for ev in seen_events)
                assert _sha256(ipa_fault) == orig_sha_loop, f"{label}: rollback must restore exact bytes"
                assert stat.S_IMODE(os.stat(ipa_fault).st_mode) == 0o640, f"{label}: rollback must restore mode"
                assert not [n for n in os.listdir(fault_dir) if n.startswith(".inix-")], f"{label}: temp file leaked"

            # 3c-2: Missing IPA parent directory must NOT abort run_tick for later apps
            missing_dir_ipa = os.path.join(fault_dir, "nonexistent-subdir", "missing.ipa")
            _write_test_ipa(ipa_second, p1_bytes, mode=0o640)
            engine_missing = RefreshEngine(
                anisette_client=AnisetteClient(anisette_url, timeout=5.0),
                devservices_factory=lambda hdrs: DevServicesClient(
                    adsid="0001",
                    xcode_token="mock-tok",
                    anisette_headers=hdrs,
                    base_url=dev_url,
                    timeout=5.0,
                ),
                resign_fn=resigner,
                profile_verifier=gate.verify_and_extract_expiry,
                refresh_before_expiry=datetime.timedelta(seconds=30),
                clock=clock.now,
            )
            engine_missing.register_app(
                AppRecord(
                    bundle_id="com.example.missingdir",
                    team_id=TEAM_ID,
                    app_id_id="APPID1",
                    ipa_path=missing_dir_ipa,
                    expiration_date=e1,
                )
            )
            engine_missing.register_app(
                AppRecord(
                    bundle_id="com.example.second",
                    team_id=TEAM_ID,
                    app_id_id="APPID2",
                    ipa_path=ipa_second,
                    expiration_date=e1,
                )
            )
            res_missing = engine_missing.run_tick()
            assert len(res_missing) == 2, res_missing
            assert res_missing[0].kind == "refresh_failed_rollback", res_missing[0]
            assert res_missing[1].kind == "refresh_succeeded", res_missing[1]

            # 3c-3: M4 CA pinning regression: unrelated CA in SSL_CERT_DIR MUST be rejected
            forger_dir = os.path.join(workdir, "forger-ca")
            os.makedirs(forger_dir, exist_ok=True)
            forger_key = os.path.join(forger_dir, "forger.key")
            forger_cert = os.path.join(forger_dir, "forger.crt")
            _run_openssl(
                [
                    "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                    "-keyout", forger_key, "-out", forger_cert,
                    "-days", "7", "-subj", "/CN=Untrusted Forger CA",
                    "-addext", "basicConstraints=critical,CA:TRUE",
                ]
            )
            forger_leaf_key = os.path.join(forger_dir, "leaf.key")
            forger_leaf_csr = os.path.join(forger_dir, "leaf.csr")
            forger_leaf_crt = os.path.join(forger_dir, "leaf.crt")
            _run_openssl(
                [
                    "req", "-newkey", "rsa:2048", "-nodes",
                    "-keyout", forger_leaf_key, "-out", forger_leaf_csr,
                    "-subj", "/CN=Forged TLS Server",
                ]
            )
            _run_openssl(
                [
                    "x509", "-req", "-in", forger_leaf_csr,
                    "-CA", forger_cert, "-CAkey", forger_key, "-CAcreateserial",
                    "-out", forger_leaf_crt, "-days", "7",
                ]
            )
            forged_plist = plistlib.dumps(
                {
                    "AppIDName": "Forged",
                    "CreationDate": t0,
                    "ExpirationDate": datetime.datetime(2099, 1, 1, tzinfo=datetime.timezone.utc),
                    "Entitlements": {"application-identifier": f"{TEAM_ID}.{BUNDLE_ID}"},
                    "ProvisionedDevices": ["00008110-001A2B3C4D5E6F78"],
                    "TeamIdentifier": [TEAM_ID],
                    "UUID": "FORGED-UUID-9999",
                },
                fmt=plistlib.FMT_XML,
            )
            forged_in = os.path.join(forger_dir, "forged.plist")
            forged_cms = os.path.join(forger_dir, "forged.mobileprovision")
            with open(forged_in, "wb") as fh:
                fh.write(forged_plist)
            _run_openssl(
                [
                    "cms", "-sign", "-nodetach", "-binary", "-outform", "DER",
                    "-in", forged_in, "-out", forged_cms,
                    "-signer", forger_leaf_crt, "-inkey", forger_leaf_key,
                    "-certfile", forger_cert,
                ]
            )
            with open(forged_cms, "rb") as fh:
                forged_bytes = fh.read()
            ssl_dir = os.path.join(forger_dir, "ssl_cert_dir")
            os.makedirs(ssl_dir, exist_ok=True)
            ca_hash = _run_openssl(["x509", "-noout", "-subject_hash", "-in", forger_cert]).decode("ascii").strip()
            with open(forger_cert, "rb") as src_fh, open(os.path.join(ssl_dir, f"{ca_hash}.0"), "wb") as dst_fh:
                dst_fh.write(src_fh.read())
            prev_ssl_dir = os.environ.get("SSL_CERT_DIR")
            os.environ["SSL_CERT_DIR"] = ssl_dir
            try:
                try:
                    verify_provisioning_profile(
                        forged_bytes,
                        t0,
                        ca_file=ca.root_pem,
                        expected_team_id=TEAM_ID,
                        expected_bundle_id=BUNDLE_ID,
                        expected_udid="00008110-001A2B3C4D5E6F78",
                    )
                    raise AssertionError("Forged profile from SSL_CERT_DIR CA must be rejected when ca_file is pinned")
                except RefreshError as exc:
                    assert "ERR_INVALID_CMS_SIGNATURE" in str(exc), exc
            finally:
                if prev_ssl_dir is None:
                    os.environ.pop("SSL_CERT_DIR", None)
                else:
                    os.environ["SSL_CERT_DIR"] = prev_ssl_dir

            # 3d: Retry at T0 + 40s succeeds cleanly
            _write_test_ipa(ipa_fault, p1_bytes, mode=0o640)
            clock.advance(9)  # T0 + 40s
            res_retry = engine_c3.run_tick()
            assert res_retry[0].kind == "refresh_succeeded", res_retry
            e3 = engine_c3.get_app(BUNDLE_ID).expiration_date
            assert e3 == t0 + datetime.timedelta(seconds=100), e3
            ok_r, code_r, _ = gate.verify_ipa(ipa_fault, t0 + datetime.timedelta(seconds=61))
            assert ok_r and code_r == "VALID", (ok_r, code_r)
            print("ok: Control 3 (Fault Injection) 503 + M6 rollback/continue + flaky callback + retry succeeded E2=T0+100s")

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
            for srv in (anisette_srv, dev_srv, redir_srv):
                srv.shutdown()
                srv.server_close()

    print("mo-0qpeay Layer B forced-expiry verification harness passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
