#!/usr/bin/env python3 -I
"""Apple GrandSlam SRP-6a + 2FA protocol client (mo-0qpeay, R1).

Implements the GrandSlam authentication primitives using Python stdlib plus
optional ``cryptography`` (required for in-process AES-256-CBC ``SPD`` and
AES-256-GCM encrypted app-token ``et`` decryption; fails closed when absent):
  - PBKDF2-HMAC-SHA256 password derivation (``s2k`` and ``s2k_fo``)
  - RFC 5054 2048-bit SRP-6a client exchange (``A``, ``M1``, ``M2``, session key ``K``)
  - ``SPD`` AES-256-CBC decryption via HMAC-derived key
  - 2FA trusted-device request (``GET /auth/verify/trusteddevice``) and code
    submission via ``security-code`` header with empty body (per AltSign)
  - App-token exchange for ``com.apple.gs.xcode.auth`` (including AES-256-GCM
    ``et`` encrypted token payloads)

Note: offline selftests verify the AltSign wire protocol against mock servers;
live Apple server authentication requires an interactive Apple ID credential run.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass, field
import hashlib
import hmac
import plistlib
import secrets
import ssl
from typing import Callable
import urllib.error
import urllib.parse
import urllib.request


GSA_URL = "https://gsa.apple.com/grandslam/GsService2"
GSA_HOST = "gsa.apple.com"
GSA_TRUSTED_DEVICE_URL = "https://gsa.apple.com/auth/verify/trusteddevice"
GSA_VALIDATE_URL = "https://gsa.apple.com/grandslam/GsService2/validate"
XCODE_AUTH_APP_NAME = "com.apple.gs.xcode.auth"
MAX_PBKDF2_ITERATIONS = 1_000_000
SECONDARY_AUTH_ERROR_CODE = -22421
TWO_FACTOR_AUTH_TYPES = frozenset({"secondaryAuth", "trustedDeviceSecondaryAuth"})

# RFC 5054 Appendix A: 2048-bit MODP Group (generator g = 2).
SRP_N_2048 = int(
    "AC6BDB41324A9A9BF166DE5E1389582FAF72B6651987EE07FC3192943DB56050"
    "A37329CBB4A099ED8193E0757767A13DD52312AB4B03310DCD7F48A9DA04FD50"
    "E8083969EDB767B0CF6095179A163AB3661A05FBD5FAAAE82918A9962F0B93B8"
    "55F97993EC975EEAA80D740ADBF4FF747359D041D5C33EA71D281E446B14773B"
    "CA97B43A23FB801676BD207A436C6481F1D2B9078717461A5B9D32E688F87748"
    "544523B524B0D57D5EA77A2775D2ECFA032CFBDBF52FB3786160279004E57AE6"
    "AF874E7303CE53299CCC041C7BC308D82A5698F3A8D0C38271AE35F8E9DBFBB6"
    "94B5C803D89F7AE435DE236D525F54759B65E372FCD68EF20FA7111F9E4AFF73",
    16,
)
SRP_G = 2
SRP_N_LEN = 256


class GSAError(RuntimeError):
    """Base error for GrandSlam authentication failures."""


class GSAProtocolError(GSAError):
    """Raised on malformed responses, bad SRP proofs, or server errors."""


class GSATwoFactorRequired(GSAError):
    """Raised when Apple requires a 2FA verification code."""

    def __init__(self, message: str, auth_token: str = "", dsid: str = "") -> None:
        super().__init__(message)
        self.auth_token = auth_token
        self.dsid = dsid


@dataclass(frozen=True)
class GSASession:
    """Authenticated GrandSlam session."""

    apple_id: str
    adsid: str
    gsid: str = field(repr=False)
    session_key: bytes = field(repr=False)
    spd: dict[str, object] = field(repr=False)


@dataclass(frozen=True)
class GSAppToken:
    """Scoped app token exchanged from a GrandSlam session."""

    app_name: str
    token: str = field(repr=False)
    expiry: str = ""


TransportFn = Callable[[str, bytes, dict[str, str], float], tuple[int, bytes]]


def _int_to_bytes(val: int, length: int | None = None) -> bytes:
    size = length if length is not None else max(1, (val.bit_length() + 7) // 8)
    return val.to_bytes(size, "big")


def _pad(val: int, length: int = SRP_N_LEN) -> bytes:
    return _int_to_bytes(val, length)


def _h(*parts: bytes) -> bytes:
    digest = hashlib.sha256()
    for part in parts:
        digest.update(part)
    return digest.digest()


def _h_int(*parts: bytes) -> int:
    return int.from_bytes(_h(*parts), "big")


def derive_s2k_password(
    password: str,
    salt: bytes,
    iterations: int,
    protocol: str = "s2k",
) -> bytes:
    """Derive the Apple GrandSlam password key via PBKDF2-HMAC-SHA256.

    ``s2k`` hashes the UTF-8 password with SHA-256 directly; ``s2k_fo`` passes the
    lowercase hex digest into PBKDF2-HMAC-SHA256 as used by newer GrandSlam flows.
    """
    if iterations <= 0 or iterations > MAX_PBKDF2_ITERATIONS:
        raise GSAProtocolError(
            f"Invalid PBKDF2 iteration count: {iterations} (must be 1..{MAX_PBKDF2_ITERATIONS})"
        )
    pw_digest = hashlib.sha256(password.encode("utf-8")).digest()
    if protocol == "s2k":
        material = pw_digest
    elif protocol == "s2k_fo":
        material = pw_digest.hex().encode("ascii")
    else:
        raise GSAProtocolError(f"Unsupported GrandSlam password protocol: {protocol!r}")
    return hashlib.pbkdf2_hmac("sha256", material, salt, iterations, dklen=32)


def _create_hmac_key(session_key: bytes, label: str) -> bytes:
    return hmac.new(session_key, label.encode("ascii"), hashlib.sha256).digest()


def decrypt_spd_aes_cbc(spd_blob: bytes, session_key: bytes) -> dict[str, object]:
    """Decrypt an AES-256-CBC encrypted GrandSlam ``spd`` plist blob in-process.

    Requires the ``cryptography`` package. Fails closed when absent rather than
    passing symmetric keys or IVs on a subprocess command line.
    """
    extra_data_key = _create_hmac_key(session_key, "extra data key:")
    extra_data_iv = _create_hmac_key(session_key, "extra data iv:")[:16]

    try:
        from cryptography.hazmat.primitives import padding
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    except ImportError as exc:
        raise GSAError(
            "In-process AES-256-CBC decryption requires the 'cryptography' package "
            "(subprocess openssl -K/-iv fallback is disabled for security)"
        ) from exc

    cipher = Cipher(algorithms.AES(extra_data_key), modes.CBC(extra_data_iv))
    decryptor = cipher.decryptor()
    try:
        padded = decryptor.update(spd_blob) + decryptor.finalize()
    except ValueError as exc:
        raise GSAProtocolError(f"Failed to decrypt SPD payload (invalid ciphertext length): {exc}") from exc
    unpadder = padding.PKCS7(128).unpadder()
    try:
        plaintext = unpadder.update(padded) + unpadder.finalize()
    except ValueError as exc:
        raise GSAProtocolError(f"Failed to decrypt SPD payload (invalid padding): {exc}") from exc

    try:
        parsed = plistlib.loads(plaintext)
    except Exception as exc:
        raise GSAProtocolError(f"Decrypted SPD is not a valid plist: {exc}") from exc
    if not isinstance(parsed, dict):
        raise GSAProtocolError("Decrypted SPD plist root must be a dict")
    return parsed


def decrypt_app_token_aes_gcm(et_blob: bytes, sk: bytes) -> dict[str, object]:
    """Decrypt an AES-256-GCM encrypted GrandSlam ``et`` app-token blob in-process.

    Uses ``spd["sk"]`` (Apple's app-token key, matching AltSign/SideStore/xtool),
    never the SRP session key ``K``. Format: ``header (3 bytes, AAD) ||
    iv (16 bytes) || ciphertext || tag (16 bytes)``. Fails closed when
    ``cryptography`` is absent or when authentication/parsing fails.
    """
    if len(et_blob) < 3 + 16 + 16:
        raise GSAProtocolError("Encrypted app token 'et' payload is too short")
    try:
        from cryptography.exceptions import InvalidTag
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError as exc:
        raise GSAError(
            "In-process AES-256-GCM app-token decryption requires the 'cryptography' package"
        ) from exc

    header = et_blob[:3]
    iv = et_blob[3:19]
    ciphertext_and_tag = et_blob[19:]
    try:
        plaintext = AESGCM(sk).decrypt(iv, ciphertext_and_tag, header)
    except (InvalidTag, ValueError) as exc:
        raise GSAProtocolError(f"Failed to decrypt app token 'et' payload: {exc}") from exc

    try:
        parsed = plistlib.loads(plaintext)
    except Exception as exc:
        raise GSAProtocolError(f"Decrypted app token 'et' is not a valid plist: {exc}") from exc
    if not isinstance(parsed, dict):
        raise GSAProtocolError("Decrypted app token 'et' plist root must be a dict")
    return parsed


class SRP6aClient:
    """RFC 5054 2048-bit SRP-6a client with SHA-256 (GrandSlam profile)."""

    def __init__(self, username: str, *, a_priv: int | None = None) -> None:
        self.username = username
        self.N = SRP_N_2048
        self.g = SRP_G
        self.k = _h_int(_pad(self.N), _pad(self.g))
        self._a = a_priv if a_priv is not None else int.from_bytes(secrets.token_bytes(32), "big") % (self.N - 1) + 1
        self.A = pow(self.g, self._a, self.N)
        self.session_key: bytes | None = None
        self.M1: bytes | None = None
        self.M2: bytes | None = None

    def public_a_bytes(self) -> bytes:
        return _int_to_bytes(self.A)

    def process_challenge(
        self,
        password_key: bytes,
        salt: bytes,
        server_b_bytes: bytes,
    ) -> tuple[bytes, bytes]:
        """Process server ``(salt, B)`` and return ``(M1, session_key)``."""
        if len(server_b_bytes) > SRP_N_LEN:
            raise GSAProtocolError(
                f"SRP server public value B exceeds {SRP_N_LEN} bytes (got {len(server_b_bytes)})"
            )
        B = int.from_bytes(server_b_bytes, "big")
        if B <= 0 or B >= self.N:
            raise GSAProtocolError("SRP server public value B is out of bounds (must satisfy 0 < B < N)")

        u = _h_int(_pad(self.A), _pad(B))
        if u == 0:
            raise GSAProtocolError("SRP scrambling parameter u is zero")

        # GrandSlam hashes ":" + password_key with salt (empty username per Apple SRP).
        x = _h_int(salt, _h(b":" + password_key))
        v = pow(self.g, x, self.N)
        base = (B - self.k * v) % self.N
        exp = (self._a + u * x) % (self.N - 1)
        S = pow(base, exp, self.N)
        if not S:
            raise GSAProtocolError("Invalid shared key")
        K = _h(_int_to_bytes(S))

        hn = _h(_pad(self.N))
        hg = _h(_pad(self.g))
        hn_xor_hg = bytes(a ^ b for a, b in zip(hn, hg))
        hu = _h(self.username.encode("utf-8"))
        M1 = _h(hn_xor_hg, hu, salt, self.public_a_bytes(), server_b_bytes, K)
        M2 = _h(self.public_a_bytes(), M1, K)

        self.session_key = K
        self.M1 = M1
        self.M2 = M2
        return M1, K

    def verify_server_proof(self, server_m2: bytes) -> bool:
        """Verify server proof ``M2`` in constant time."""
        if self.M2 is None:
            raise GSAProtocolError("SRP challenge has not been processed yet")
        return hmac.compare_digest(self.M2, server_m2)


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse all HTTP 3xx redirects so credentials are never forwarded or downgraded."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        raise GSAError(f"Refusing HTTP {code} redirect from GrandSlam server")


_NO_REDIRECT_OPENER = urllib.request.build_opener(_NoRedirectHandler)


def _is_gsa_url(url: str) -> bool:
    parsed = urllib.parse.urlsplit(url)
    return parsed.scheme == "https" and (parsed.hostname or "").lower() == GSA_HOST


def _opener_for(url: str, ssl_context: ssl.SSLContext | None) -> urllib.request.OpenerDirector:
    if ssl_context is not None and _is_gsa_url(url):
        return urllib.request.build_opener(
            _NoRedirectHandler,
            urllib.request.HTTPSHandler(context=ssl_context),
        )
    return _NO_REDIRECT_OPENER


def _default_transport(
    url: str,
    body: bytes,
    headers: dict[str, str],
    timeout: float,
    *,
    ssl_context: ssl.SSLContext | None = None,
) -> tuple[int, bytes]:
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with _opener_for(url, ssl_context).open(req, timeout=timeout) as resp:
            return int(resp.status), resp.read()
    except urllib.error.HTTPError as exc:
        data = exc.read() if exc.fp is not None else b""
        return int(exc.code), data
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise GSAError(f"GrandSlam request failed: {exc}") from exc


def _default_get_transport(
    url: str,
    headers: dict[str, str],
    timeout: float,
    *,
    ssl_context: ssl.SSLContext | None = None,
) -> tuple[int, bytes]:
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with _opener_for(url, ssl_context).open(req, timeout=timeout) as resp:
            return int(resp.status), resp.read()
    except urllib.error.HTTPError as exc:
        data = exc.read() if exc.fp is not None else b""
        return int(exc.code), data
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise GSAError(f"GrandSlam GET request failed: {exc}") from exc


GetTransportFn = Callable[[str, dict[str, str], float], tuple[int, bytes]]


class GrandSlamClient:
    """Apple GrandSlam authentication and app-token exchange client."""

    def __init__(
        self,
        anisette_headers: dict[str, str],
        *,
        url: str = GSA_URL,
        trusted_device_url: str = GSA_TRUSTED_DEVICE_URL,
        validate_url: str = GSA_VALIDATE_URL,
        timeout: float = 20.0,
        transport: TransportFn | None = None,
        get_transport: GetTransportFn | None = None,
        header_provider: Callable[[], dict[str, str]] | None = None,
        ssl_context: ssl.SSLContext | None = None,
    ) -> None:
        self.url = url
        self.trusted_device_url = trusted_device_url
        self.validate_url = validate_url
        self.timeout = float(timeout)
        self.anisette_headers = dict(anisette_headers)
        self._header_provider = header_provider
        self._ssl_context = ssl_context
        if transport is not None:
            self._transport = transport
        elif ssl_context is not None:
            self._transport = lambda u, b, h, t: _default_transport(
                u, b, h, t, ssl_context=ssl_context if _is_gsa_url(u) else None
            )
        else:
            self._transport = _default_transport
        if get_transport is not None:
            self._get_transport: GetTransportFn = get_transport
        elif transport is not None:
            self._get_transport = lambda u, h, t: transport(u, b"", h, t)
        elif ssl_context is not None:
            self._get_transport = lambda u, h, t: _default_get_transport(
                u, h, t, ssl_context=ssl_context if _is_gsa_url(u) else None
            )
        else:
            self._get_transport = _default_get_transport

    def _post_plist(
        self,
        body_dict: dict[str, object],
        *,
        url: str | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> dict[str, object]:
        headers_now = self._header_provider() if self._header_provider else self.anisette_headers
        cpd = {k: v for k, v in headers_now.items() if k.startswith("X-")}
        body_dict["cpd"] = {"bootstrap": True, "icscrec": True, "pbe": False, "prkgen": True,
                            "svct": "iCloud", "capp": "Xcode", "loc": "en_US", **cpd}
        envelope = {
            "Header": {"Version": "1.0.1"},
            "Request": body_dict,
        }
        body = plistlib.dumps(envelope, fmt=plistlib.FMT_XML)
        headers = {
            "Content-Type": "text/x-xml-plist",
            "Accept": "*/*",
            "User-Agent": "akd/1.0 CFNetwork/978.0.7 Darwin/18.7.0",
            **headers_now,
            **(extra_headers or {}),
        }
        target_url = url or self.url
        status, raw = self._transport(target_url, body, headers, self.timeout)
        if status != 200:
            raise GSAProtocolError(f"GrandSlam HTTP {status}")
        try:
            resp = plistlib.loads(raw)
        except Exception as exc:
            raise GSAProtocolError(f"Invalid plist response from GrandSlam: {exc}") from exc
        if not isinstance(resp, dict):
            raise GSAProtocolError("GrandSlam response root must be a dict")
        response = resp.get("Response")
        if not isinstance(response, dict):
            raise GSAProtocolError("GrandSlam response missing 'Response' dictionary")
        return response

    def authenticate(
        self,
        apple_id: str,
        password: str,
        *,
        two_factor_code: str | None = None,
        _is_retry: bool = False,
    ) -> GSASession:
        """Perform SRP-6a GrandSlam login and optional 2FA check.

        Fails closed if server proof ``M2``, encrypted ``spd``, ``adsid``, or
        ``GsIdmsToken`` are missing or invalid.
        """
        srp = SRP6aClient(apple_id)
        init_resp = self._post_plist(
            {
                "o": "init",
                "ps": ["s2k", "s2k_fo"],
                "A2k": srp.public_a_bytes(),
                "u": apple_id,
            }
        )
        status_info = init_resp.get("Status") or {}
        if isinstance(status_info, dict) and status_info.get("ec", 0) != 0:
            raise GSAProtocolError(f"GrandSlam init error: {status_info.get('em', status_info.get('ec'))}")

        salt = init_resp.get("s")
        server_b = init_resp.get("B")
        iters = init_resp.get("i")
        c_token = init_resp.get("c")
        protocol = str(init_resp.get("sp", "s2k"))
        if not isinstance(salt, (bytes, bytearray)) or not isinstance(server_b, (bytes, bytearray)):
            raise GSAProtocolError("GrandSlam init response missing salt or server public value")
        if not isinstance(iters, int):
            raise GSAProtocolError("GrandSlam init response missing PBKDF2 iteration count")

        pw_key = derive_s2k_password(password, bytes(salt), iters, protocol=protocol)
        m1, session_key = srp.process_challenge(pw_key, bytes(salt), bytes(server_b))

        complete_req: dict[str, object] = {
            "o": "complete",
            "M1": m1,
            "c": c_token,
            "u": apple_id,
        }
        complete_resp = self._post_plist(complete_req)
        c_status = complete_resp.get("Status") or {}
        au = c_status.get("au") if isinstance(c_status, dict) else None
        ec = c_status.get("ec", 0) if isinstance(c_status, dict) else 0
        needs_2fa = (au in TWO_FACTOR_AUTH_TYPES) or (ec == SECONDARY_AUTH_ERROR_CODE)
        if ec != 0 and not needs_2fa:
            raise GSAProtocolError(f"GrandSlam complete error: {c_status.get('em', ec)}")

        server_m2 = complete_resp.get("M2")
        if not isinstance(server_m2, (bytes, bytearray)):
            raise GSAProtocolError("GrandSlam complete response missing required server proof M2")
        if not srp.verify_server_proof(bytes(server_m2)):
            raise GSAProtocolError("SRP server proof M2 mismatch")

        spd_blob = complete_resp.get("spd")
        if not isinstance(spd_blob, (bytes, bytearray)):
            raise GSAProtocolError("GrandSlam complete response missing required SPD payload")
        if self._header_provider or "np" in complete_resp:
            proof = complete_resp.get("np")
            sc = complete_resp.get("sc", b"")
            if not isinstance(proof, bytes) or not isinstance(sc, bytes):
                raise GSAProtocolError("Missing GrandSlam negotiation proof")
            transcript = b"s2k,s2k_fo||" + protocol.encode("ascii") + b"|"
            transcript += len(spd_blob).to_bytes(4, "little") + spd_blob + b"|"
            if "sc" in complete_resp:
                transcript += len(sc).to_bytes(4, "little") + sc
            expected = hmac.digest(_create_hmac_key(session_key, "HMAC key:"), _h(transcript + b"|"), "sha256")
            if not hmac.compare_digest(proof, expected):
                raise GSAProtocolError("GrandSlam negotiation proof mismatch")
        spd = decrypt_spd_aes_cbc(bytes(spd_blob), session_key)
        needs_2fa = needs_2fa or spd.get("hsc") == 409 or spd.get("status-code") == 409

        adsid = spd.get("adsid")
        gsid = spd.get("GsIdmsToken")
        if not isinstance(adsid, str) or not adsid:
            raise GSAProtocolError("Decrypted SPD missing required adsid")
        if not isinstance(gsid, str) or not gsid:
            raise GSAProtocolError("Decrypted SPD missing required GsIdmsToken")

        if needs_2fa:
            if _is_retry:
                raise GSAProtocolError("GrandSlam still requires 2FA after code verification")
            if not two_factor_code:
                self.request_2fa_code(adsid, gsid)
                raise GSATwoFactorRequired(
                    "Apple ID requires 2FA verification code (trusted device or SMS)",
                    auth_token=gsid,
                    dsid=adsid,
                )
            self.submit_2fa_code(adsid, gsid, two_factor_code)
            # Re-run SRP login after 2FA validation to obtain the authenticated session.
            return self.authenticate(apple_id, password, two_factor_code=two_factor_code, _is_retry=True)

        return GSASession(
            apple_id=apple_id,
            adsid=adsid,
            gsid=gsid,
            session_key=session_key,
            spd=spd,
        )

    def _two_factor_headers(self, dsid: str, gsid: str) -> dict[str, str]:
        identity_token = base64.b64encode(f"{dsid}:{gsid}".encode("utf-8")).decode("ascii")
        return {
            "Accept": "*/*",
            "User-Agent": "akd/1.0 CFNetwork/978.0.7 Darwin/18.7.0",
            "X-Apple-Identity-Token": identity_token,
            "X-Apple-I-Identity-Id": dsid,
            "X-Apple-App-Info": XCODE_AUTH_APP_NAME,
            "X-Xcode-Version": "16.2 (16C5032a)",
            **(self._header_provider() if self._header_provider else self.anisette_headers),
        }

    def request_2fa_code(self, dsid: str, gsid: str) -> None:
        """Request a trusted-device 2FA code via ``GET /auth/verify/trusteddevice``."""
        base_headers = self._two_factor_headers(dsid, gsid)
        td_status, _ = self._get_transport(self.trusted_device_url, base_headers, self.timeout)
        if td_status != 200:
            raise GSAProtocolError(f"Trusted-device 2FA request failed: HTTP {td_status}")

    def submit_2fa_code(self, dsid: str, gsid: str, code: str) -> bool:
        """Submit a 6-digit 2FA code via ``GET /grandslam/GsService2/validate``.

        Matches AltSign / SideStore / xtool (``validateCode`` in Apple's
        ``GsService2/lookup``): sends ``GET`` with an empty body,
        ``X-Apple-Identity-Token: base64(f"{dsid}:{gsid}")``, and the 6-digit
        code in the ``security-code`` header. Accepts top-level ``ec`` directly
        as well as ``Response``-wrapped dicts.
        """
        cleaned = code.strip()
        if len(cleaned) != 6 or not cleaned.isascii() or not cleaned.isdigit():
            raise GSAProtocolError("2FA verification code must be 6 digits")
        validate_headers = {**self._two_factor_headers(dsid, gsid), "security-code": cleaned}
        status, raw = self._get_transport(self.validate_url, validate_headers, self.timeout)
        if status != 200:
            raise GSAProtocolError(f"2FA verification HTTP {status}")
        if raw.strip():
            try:
                parsed = plistlib.loads(raw)
            except Exception as exc:
                raise GSAProtocolError(f"Invalid plist response from 2FA validation: {exc}") from exc
            if not isinstance(parsed, dict):
                raise GSAProtocolError("2FA validation response root must be a dict")
            response_dict = parsed.get("Response") if isinstance(parsed.get("Response"), dict) else parsed
            if "ec" in response_dict:
                ec = response_dict.get("ec", 0)
                if ec != 0:
                    raise GSAProtocolError(f"2FA verification failed: {response_dict.get('em', ec)}")
            else:
                st = response_dict.get("Status")
                if isinstance(st, dict) and st.get("ec", 0) != 0:
                    raise GSAProtocolError(f"2FA verification failed: {st.get('em', st.get('ec'))}")
        return True

    def verify_2fa(self, dsid: str, gsid: str, code: str) -> bool:
        """Convenience wrapper that requests a trusted-device code and submits ``code``."""
        self.request_2fa_code(dsid, gsid)
        return self.submit_2fa_code(dsid, gsid, code)

    def fetch_app_token(
        self,
        session: GSASession,
        app_name: str = XCODE_AUTH_APP_NAME,
    ) -> GSAppToken:
        """Exchange an authenticated GrandSlam session for a scoped app token.

        Computes the HMAC-SHA256 checksum using ``spd['sk']`` (Apple's app-token
        signing key), never the SRP session key. Supports both plaintext ``t``
        and AES-256-GCM encrypted ``et`` token payloads.
        """
        sk = session.spd.get("sk")
        if not isinstance(sk, (bytes, bytearray)) or not sk:
            raise GSAProtocolError("Session SPD missing required 'sk' key for app-token checksum")
        checksum = hmac.new(
            bytes(sk),
            f"apptokens{session.adsid}{app_name}".encode("utf-8"),
            hashlib.sha256,
        ).digest()
        resp = self._post_plist(
            {
                "o": "apptokens",
                "u": session.adsid,
                "app": [app_name],
                "c": session.spd.get("c", b""),
                "t": session.gsid,
                "checksum": checksum,
            }
        )
        status = resp.get("Status") or {}
        if isinstance(status, dict) and status.get("ec", 0) != 0:
            raise GSAProtocolError(f"App token exchange failed: {status.get('em', status.get('ec'))}")

        if "et" in resp:
            et_blob = resp.get("et")
            if not isinstance(et_blob, (bytes, bytearray)):
                raise GSAProtocolError("Response field 'et' must be bytes")
            decrypted = decrypt_app_token_aes_gcm(bytes(et_blob), bytes(sk))
            tokens = decrypted.get("t")
        else:
            tokens = resp.get("t")

        if not isinstance(tokens, dict) or app_name not in tokens:
            raise GSAProtocolError(f"Response missing app token for {app_name}")
        entry = tokens[app_name]
        if isinstance(entry, dict):
            tok = str(entry.get("token", ""))
            exp = str(entry.get("expiry", ""))
        else:
            tok = str(entry)
            exp = ""
        if not tok:
            raise GSAProtocolError(f"Empty app token for {app_name}")
        return GSAppToken(app_name=app_name, token=tok, expiry=exp)
