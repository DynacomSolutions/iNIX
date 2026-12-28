#!/usr/bin/env python3 -I
"""Apple GrandSlam SRP-6a + 2FA protocol client (mo-0qpeay, R1).

Implements the GrandSlam authentication primitives using Python stdlib only
(plus the ``openssl`` CLI as a fallback when optional ``cryptography`` is absent):
  - PBKDF2-HMAC-SHA256 password derivation (``s2k`` and ``s2k_fo``)
  - RFC 5054 2048-bit SRP-6a client exchange (``A``, ``M1``, ``M2``, session key ``K``)
  - ``SPD`` AES-256-CBC decryption via HMAC-derived key
  - 2FA trusted-device / SMS code submission
  - App-token exchange for ``com.apple.gs.xcode.auth``
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import hmac
import plistlib
import secrets
import shutil
import subprocess
from typing import Callable
import urllib.error
import urllib.request


GSA_URL = "https://gsa.apple.com/grandslam/GsService2"
XCODE_AUTH_APP_NAME = "com.apple.gs.xcode.auth"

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
    gsid: str
    session_key: bytes
    spd: dict[str, object]


@dataclass(frozen=True)
class GSAppToken:
    """Scoped app token exchanged from a GrandSlam session."""

    app_name: str
    token: str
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
    if iterations <= 0:
        raise GSAProtocolError(f"Invalid PBKDF2 iteration count: {iterations}")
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
    """Decrypt an AES-256-CBC encrypted GrandSlam ``spd`` plist blob.

    Uses ``cryptography`` if installed, otherwise falls back to ``openssl enc``.
    """
    extra_data_key = _create_hmac_key(session_key, "extra data key:")
    extra_data_iv = _create_hmac_key(session_key, "extra data iv:")[:16]

    try:
        from cryptography.hazmat.primitives import padding
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

        cipher = Cipher(algorithms.AES(extra_data_key), modes.CBC(extra_data_iv))
        decryptor = cipher.decryptor()
        padded = decryptor.update(spd_blob) + decryptor.finalize()
        unpadder = padding.PKCS7(128).unpadder()
        plaintext = unpadder.update(padded) + unpadder.finalize()
    except ImportError:
        if not shutil.which("openssl"):
            raise GSAError("AES-256-CBC decryption requires either 'cryptography' or 'openssl'")
        proc = subprocess.run(
            [
                "openssl",
                "enc",
                "-d",
                "-aes-256-cbc",
                "-K",
                extra_data_key.hex(),
                "-iv",
                extra_data_iv.hex(),
            ],
            input=spd_blob,
            capture_output=True,
            check=False,
        )
        if proc.returncode != 0:
            raise GSAProtocolError(
                f"Failed to decrypt SPD payload: {proc.stderr.decode('utf-8', errors='replace').strip()}"
            )
        plaintext = proc.stdout

    try:
        parsed = plistlib.loads(plaintext)
    except Exception as exc:
        raise GSAProtocolError(f"Decrypted SPD is not a valid plist: {exc}") from exc
    if not isinstance(parsed, dict):
        raise GSAProtocolError("Decrypted SPD plist root must be a dict")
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
        return _pad(self.A)

    def process_challenge(
        self,
        password_key: bytes,
        salt: bytes,
        server_b_bytes: bytes,
    ) -> tuple[bytes, bytes]:
        """Process server ``(salt, B)`` and return ``(M1, session_key)``."""
        B = int.from_bytes(server_b_bytes, "big")
        if B % self.N == 0:
            raise GSAProtocolError("SRP server public value B is invalid (0 mod N)")

        u = _h_int(_pad(self.A), _pad(B))
        if u == 0:
            raise GSAProtocolError("SRP scrambling parameter u is zero")

        # GrandSlam hashes ":" + password_key with salt (empty username per Apple SRP).
        x = _h_int(salt, _h(b":" + password_key))
        v = pow(self.g, x, self.N)
        base = (B - self.k * v) % self.N
        exp = (self._a + u * x) % (self.N - 1)
        S = pow(base, exp, self.N)
        K = _h(_pad(S))

        hn = _h(_pad(self.N))
        hg = _h(_pad(self.g))
        hn_xor_hg = bytes(a ^ b for a, b in zip(hn, hg))
        hu = _h(self.username.encode("utf-8"))
        M1 = _h(hn_xor_hg, hu, salt, _pad(self.A), _pad(B), K)
        M2 = _h(_pad(self.A), M1, K)

        self.session_key = K
        self.M1 = M1
        self.M2 = M2
        return M1, K

    def verify_server_proof(self, server_m2: bytes) -> bool:
        """Verify server proof ``M2`` in constant time."""
        if self.M2 is None:
            raise GSAProtocolError("SRP challenge has not been processed yet")
        return hmac.compare_digest(self.M2, server_m2)


def _default_transport(
    url: str,
    body: bytes,
    headers: dict[str, str],
    timeout: float,
) -> tuple[int, bytes]:
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return int(resp.status), resp.read()
    except urllib.error.HTTPError as exc:
        data = exc.read() if exc.fp is not None else b""
        return int(exc.code), data
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise GSAError(f"GrandSlam request failed: {exc}") from exc


class GrandSlamClient:
    """Apple GrandSlam authentication and app-token exchange client."""

    def __init__(
        self,
        anisette_headers: dict[str, str],
        *,
        url: str = GSA_URL,
        timeout: float = 20.0,
        transport: TransportFn | None = None,
    ) -> None:
        self.url = url
        self.timeout = float(timeout)
        self.anisette_headers = dict(anisette_headers)
        self._transport = transport or _default_transport

    def _post_plist(self, body_dict: dict[str, object]) -> dict[str, object]:
        envelope = {
            "Header": {"Version": "1.0.1"},
            "Request": body_dict,
        }
        body = plistlib.dumps(envelope, fmt=plistlib.FMT_XML)
        headers = {
            "Content-Type": "text/x-xml-plist",
            "Accept": "*/*",
            "User-Agent": "akd/1.0 CFNetwork/978.0.7 Darwin/18.7.0",
            **self.anisette_headers,
        }
        status, raw = self._transport(self.url, body, headers, self.timeout)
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
    ) -> GSASession:
        """Perform SRP-6a GrandSlam login and optional 2FA check."""
        srp = SRP6aClient(apple_id)
        init_resp = self._post_plist(
            {
                "o": "init",
                "ps": ["s2k", "s2k_fo"],
                "A2k": srp.public_a_bytes(),
                "u": apple_id,
                "cpd": dict(self.anisette_headers),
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
            "cpd": dict(self.anisette_headers),
        }
        complete_resp = self._post_plist(complete_req)
        c_status = complete_resp.get("Status") or {}
        au = c_status.get("au") if isinstance(c_status, dict) else None
        ec = c_status.get("ec", 0) if isinstance(c_status, dict) else 0
        if ec != 0 and au != "secondaryAuth":
            raise GSAProtocolError(f"GrandSlam complete error: {c_status.get('em', ec)}")

        server_m2 = complete_resp.get("M2")
        if isinstance(server_m2, (bytes, bytearray)) and not srp.verify_server_proof(bytes(server_m2)):
            raise GSAProtocolError("SRP server proof M2 mismatch")

        spd_blob = complete_resp.get("spd")
        spd: dict[str, object] = {}
        if isinstance(spd_blob, (bytes, bytearray)):
            spd = decrypt_spd_aes_cbc(bytes(spd_blob), session_key)

        adsid = str(spd.get("adsid", ""))
        gsid = str(spd.get("GsIdmsToken", ""))

        if au == "secondaryAuth":
            if not two_factor_code:
                raise GSATwoFactorRequired(
                    "Apple ID requires 2FA verification code (trusted device or SMS)",
                    auth_token=gsid,
                    dsid=adsid,
                )
            self.verify_2fa(adsid, gsid, two_factor_code)

        return GSASession(
            apple_id=apple_id,
            adsid=adsid,
            gsid=gsid,
            session_key=session_key,
            spd=spd,
        )

    def verify_2fa(self, dsid: str, gsid: str, code: str) -> bool:
        """Submit a 6-digit trusted-device or SMS 2FA code."""
        cleaned = code.strip()
        if len(cleaned) != 6 or not cleaned.isdigit():
            raise GSAProtocolError("2FA verification code must be 6 digits")
        resp = self._post_plist(
            {
                "o": "verify_2fa",
                "adsid": dsid,
                "GsIdmsToken": gsid,
                "code": cleaned,
                "cpd": dict(self.anisette_headers),
            }
        )
        status = resp.get("Status") or {}
        if isinstance(status, dict) and status.get("ec", 0) != 0:
            raise GSAProtocolError(f"2FA verification failed: {status.get('em', status.get('ec'))}")
        return True

    def fetch_app_token(
        self,
        session: GSASession,
        app_name: str = XCODE_AUTH_APP_NAME,
    ) -> GSAppToken:
        """Exchange an authenticated GrandSlam session for a scoped app token."""
        checksum = hmac.new(
            session.session_key,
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
                "cpd": dict(self.anisette_headers),
            }
        )
        status = resp.get("Status") or {}
        if isinstance(status, dict) and status.get("ec", 0) != 0:
            raise GSAProtocolError(f"App token exchange failed: {status.get('em', status.get('ec'))}")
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
