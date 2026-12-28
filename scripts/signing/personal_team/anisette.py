#!/usr/bin/env python3 -I
"""Anisette v3 HTTP client for Apple GrandSlam authentication (mo-0qpeay, R7).

Requires an explicit, user-configured self-hosted or cluster Anisette v3 endpoint
via ``url`` or the ``INIX_ANISETTE_URL`` environment variable. Zero third-party
SaaS endpoints are hardcoded.

Stdlib only.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
from typing import Callable
import urllib.error
import urllib.parse
import urllib.request


DEFAULT_TIMEOUT_SECONDS = 15.0

REQUIRED_HEADERS = (
    "X-Apple-I-MD",
    "X-Apple-I-MD-M",
)

OPTIONAL_HEADERS = (
    "X-Apple-I-MD-LU",
    "X-Apple-I-MD-RINFO",
    "X-Apple-I-SRL-NO",
    "X-Apple-I-Client-Time",
    "X-Apple-I-TimeZone",
    "X-Apple-Locale",
    "X-MMe-Client-Info",
    "X-Mme-Device-Id",
)


class AnisetteError(RuntimeError):
    """Base error for Anisette v3 client failures."""


class AnisetteConfigError(AnisetteError):
    """Raised when no valid Anisette v3 URL is configured."""


class AnisetteHTTPError(AnisetteError):
    """Raised when the Anisette v3 server returns a non-200 HTTP status."""

    def __init__(self, status: int, body: str = "") -> None:
        self.status = status
        self.body = body
        detail = f"HTTP {status}"
        if body:
            detail += f": {body[:200]}"
        super().__init__(f"Anisette server returned {detail}")


REDACTED_HEADERS = frozenset(
    {
        "x-apple-i-md",
        "x-apple-i-md-m",
        "x-apple-i-md-lu",
        "x-apple-i-srl-no",
        "x-mme-device-id",
    }
)


@dataclass(frozen=True)
class AnisetteHeaders:
    """Validated Anisette v3 header bundle returned by the configured server."""

    headers: dict[str, str]

    def as_dict(self) -> dict[str, str]:
        return dict(self.headers)

    def __repr__(self) -> str:
        redacted = {
            k: ("<REDACTED>" if k.lower() in REDACTED_HEADERS else v)
            for k, v in self.headers.items()
        }
        return f"AnisetteHeaders(headers={redacted!r})"


TransportFn = Callable[[str, dict[str, str], float], tuple[int, bytes]]


LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse all HTTP 3xx redirects so credentials are never forwarded or downgraded."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        raise AnisetteError(f"Refusing HTTP {code} redirect from Anisette server")


_NO_REDIRECT_OPENER = urllib.request.build_opener(_NoRedirectHandler)


def _default_transport(url: str, headers: dict[str, str], timeout: float) -> tuple[int, bytes]:
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with _NO_REDIRECT_OPENER.open(req, timeout=timeout) as resp:
            return int(resp.status), resp.read()
    except urllib.error.HTTPError as exc:
        body = exc.read() if exc.fp is not None else b""
        return int(exc.code), body
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise AnisetteError(f"Anisette request failed: {exc}") from exc


def validate_anisette_url(raw_url: str | None, *, allow_insecure_http: bool = False) -> str:
    """Validate and normalize a user-supplied Anisette v3 URL.

    Plain ``http://`` is restricted to loopback addresses unless
    ``allow_insecure_http=True`` is explicitly set.
    """
    url = (raw_url or "").strip()
    if not url:
        raise AnisetteConfigError(
            "INIX_ANISETTE_URL is not set; configure a self-hosted Anisette v3 endpoint"
        )
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise AnisetteConfigError(f"Invalid Anisette URL (expected http/https): {url!r}")
    if parsed.scheme == "http" and not allow_insecure_http:
        host = (parsed.hostname or "").lower()
        if host not in LOOPBACK_HOSTS:
            raise AnisetteConfigError(
                f"Plain http:// Anisette URL restricted to loopback ({host!r}); "
                "use https:// or pass allow_insecure_http=True"
            )
    return url.rstrip("/")


class AnisetteClient:
    """Minimal HTTP client for Anisette v3 compatible servers."""

    def __init__(
        self,
        base_url: str | None = None,
        *,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        allow_insecure_http: bool = False,
        transport: TransportFn | None = None,
    ) -> None:
        raw = base_url if base_url is not None else os.environ.get("INIX_ANISETTE_URL")
        self.base_url = validate_anisette_url(raw, allow_insecure_http=allow_insecure_http)
        if timeout <= 0:
            raise AnisetteConfigError("Anisette timeout must be positive")
        self.timeout = float(timeout)
        self._transport = transport or _default_transport

    def fetch_headers(self) -> AnisetteHeaders:
        """Fetch and validate Anisette v3 machine-identification headers."""
        req_headers = {"Accept": "application/json", "User-Agent": "iNIX-PersonalTeam/1.0"}
        status, body = self._transport(self.base_url, req_headers, self.timeout)
        if status != 200:
            raise AnisetteHTTPError(status, body.decode("utf-8", errors="replace").strip())

        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AnisetteError(f"Invalid JSON from Anisette server: {exc}") from exc

        if not isinstance(payload, dict):
            raise AnisetteError("Anisette response must be a JSON object")

        missing = [k for k in REQUIRED_HEADERS if not isinstance(payload.get(k), str) or not payload[k].strip()]
        if missing:
            raise AnisetteError(f"Anisette response missing required header(s): {', '.join(missing)}")

        out: dict[str, str] = {}
        for key in REQUIRED_HEADERS + OPTIONAL_HEADERS:
            val = payload.get(key)
            if isinstance(val, str) and val.strip():
                out[key] = val.strip()
        return AnisetteHeaders(headers=out)
