#!/usr/bin/env python3 -I
"""Apple developerservices2 client, Personal Team quota tracker & entitlement validator (mo-0qpeay, R1/R3/R6).

Stdlib only.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import datetime
import plistlib
from typing import Callable, Mapping
import urllib.error
import urllib.request
import uuid


DEVSERVICES_BASE_URL = "https://developerservices2.apple.com/services/QH65B2"
PROTOCOL_VERSION = "QH65B2"

# Apple Free Personal Team hard ceilings (R6).
PERSONAL_TEAM_MAX_ACTIVE_APPS = 3
PERSONAL_TEAM_MAX_APP_IDS_PER_WEEK = 10

# Entitlements blocked by Apple on free Personal Teams (R3).
PAID_ONLY_ENTITLEMENTS: dict[str, str] = {
    "aps-environment": "Push Notifications require a paid Apple Developer account",
    "com.apple.developer.aps-environment": "Push Notifications require a paid Apple Developer account",
    "com.apple.security.application-groups": "App Groups require a paid Apple Developer account",
    "com.apple.developer.icloud-container-identifiers": "iCloud requires a paid Apple Developer account",
    "com.apple.developer.icloud-services": "iCloud requires a paid Apple Developer account",
    "com.apple.developer.associated-domains": "Associated Domains require a paid Apple Developer account",
    "com.apple.developer.in-app-payments": "Apple Pay requires a paid Apple Developer account",
    "com.apple.developer.applesignin": "Sign in with Apple requires a paid Apple Developer account",
    "com.apple.developer.healthkit": "HealthKit requires a paid Apple Developer account",
    "com.apple.developer.homekit": "HomeKit requires a paid Apple Developer account",
    "com.apple.developer.networking.networkextension": "Network Extensions require a paid Apple Developer account",
    "com.apple.developer.networking.wifi-info": "Access WiFi Information requires a paid Apple Developer account",
    "com.apple.developer.nfc.readersession.formats": "NFC Tag Reading requires a paid Apple Developer account",
    "com.apple.developer.siri": "SiriKit requires a paid Apple Developer account",
    "com.apple.developer.game-center": "Game Center requires a paid Apple Developer account",
    "com.apple.developer.push-to-talk": "Push to Talk requires a paid Apple Developer account",
    "com.apple.developer.usernotifications.time-sensitive": "Time Sensitive Notifications require a paid Apple Developer account",
}

# Free-tier native entitlements and self-asserted keys allowed on Personal Teams (R3).
FREE_TIER_ALLOWED_ENTITLEMENTS: frozenset[str] = frozenset(
    {
        "application-identifier",
        "com.apple.developer.team-identifier",
        "get-task-allow",
        "keychain-access-groups",
        "com.apple.security.app-sandbox",
    }
)

# Info.plist usage descriptions / native capabilities permitted on free Personal Teams (R3).
FREE_TIER_NATIVE_APIS: frozenset[str] = frozenset(
    {
        "NSBluetoothAlwaysUsageDescription",
        "NSBluetoothPeripheralUsageDescription",
        "NSCameraUsageDescription",
        "NSMicrophoneUsageDescription",
        "NSLocationWhenInUseUsageDescription",
        "NSMotionUsageDescription",
        "NSLocalNetworkUsageDescription",
        "NSSupportsLiveActivities",
        "UIBackgroundModes",
    }
)


class DevServicesError(RuntimeError):
    """Base error for developerservices2 API failures."""


class QuotaExceededError(DevServicesError):
    """Raised when a Personal Team slot or App ID ceiling would be exceeded (R6)."""


@dataclass(frozen=True)
class EntitlementReport:
    """Result of validating entitlements against free Personal Team restrictions (R3)."""

    allowed: list[str] = field(default_factory=list)
    blocked: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.blocked


def validate_personal_team_entitlements(
    entitlements: Mapping[str, object],
    info_plist: Mapping[str, object] | None = None,
) -> EntitlementReport:
    """Validate app entitlements (and optional Info.plist keys) for a free Personal Team.

    Flags paid-only entitlements (Push Notifications, iCloud, App Groups, etc.)
    while permitting free-tier native iOS capabilities (CoreBluetooth, Camera, Mic,
    Local Notifications, Offline storage, Live Activities).
    """
    allowed: list[str] = []
    blocked: dict[str, str] = {}
    warnings: list[str] = []

    for key, value in entitlements.items():
        if key in PAID_ONLY_ENTITLEMENTS:
            if value not in (False, None, [], ""):
                blocked[key] = PAID_ONLY_ENTITLEMENTS[key]
            else:
                warnings.append(f"{key} is present but empty/false; remove it for clean Personal Team signing")
        elif key in FREE_TIER_ALLOWED_ENTITLEMENTS or (
            key.startswith("com.apple.security.") and key != "com.apple.security.application-groups"
        ):
            allowed.append(key)
        else:
            warnings.append(f"Unclassified entitlement {key!r}: verify free Personal Team support before install")
            allowed.append(key)

    if info_plist:
        for key in info_plist:
            if key in FREE_TIER_NATIVE_APIS:
                allowed.append(f"Info.plist:{key}")

    return EntitlementReport(allowed=allowed, blocked=blocked, warnings=warnings)


class PersonalTeamQuotaTracker:
    """Tracks Apple's free Personal Team limits: 3 active apps and 10 App IDs per 7 days (R6)."""

    def __init__(
        self,
        *,
        max_active_apps: int = PERSONAL_TEAM_MAX_ACTIVE_APPS,
        max_app_ids_per_week: int = PERSONAL_TEAM_MAX_APP_IDS_PER_WEEK,
    ) -> None:
        self.max_active_apps = max_active_apps
        self.max_app_ids_per_week = max_app_ids_per_week
        self._active_apps: set[str] = set()
        self._app_id_events: list[tuple[datetime.datetime, str]] = []

    @property
    def active_apps(self) -> frozenset[str]:
        return frozenset(self._active_apps)

    def remaining_active_slots(self) -> int:
        return max(0, self.max_active_apps - len(self._active_apps))

    def prune_app_id_window(self, now: datetime.datetime) -> None:
        cutoff = now - datetime.timedelta(days=7)
        self._app_id_events = [(ts, bid) for ts, bid in self._app_id_events if ts > cutoff]

    def remaining_app_id_slots(self, now: datetime.datetime) -> int:
        self.prune_app_id_window(now)
        return max(0, self.max_app_ids_per_week - len(self._app_id_events))

    def register_app_id(self, bundle_id: str, now: datetime.datetime) -> None:
        """Reserve one weekly App ID slot (rolling 7-day window)."""
        self.prune_app_id_window(now)
        if any(bid == bundle_id for _, bid in self._app_id_events):
            return
        if len(self._app_id_events) >= self.max_app_ids_per_week:
            raise QuotaExceededError(
                f"Personal Team weekly App ID ceiling reached ({self.max_app_ids_per_week}/7d). "
                "Wait for an older App ID to expire or consolidate apps in a LiveContainer-compatible host."
            )
        self._app_id_events.append((now, bundle_id))

    def activate_app(self, bundle_id: str) -> None:
        """Reserve one active installed-app slot on the device (max 3 total)."""
        if bundle_id in self._active_apps:
            return
        if len(self._active_apps) >= self.max_active_apps:
            raise QuotaExceededError(
                f"Personal Team active app ceiling reached ({self.max_active_apps} apps max). "
                "Deactivate an app or use LiveContainer-compatible multi-app container mode."
            )
        self._active_apps.add(bundle_id)

    def deactivate_app(self, bundle_id: str) -> None:
        self._active_apps.discard(bundle_id)


TransportFn = Callable[[str, bytes, dict[str, str], float], tuple[int, bytes]]


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse all HTTP 3xx redirects so X-Apple-GS-Token is never forwarded or downgraded."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        raise DevServicesError(f"Refusing HTTP {code} redirect from developerservices2")


_NO_REDIRECT_OPENER = urllib.request.build_opener(_NoRedirectHandler)


def _default_transport(
    url: str,
    body: bytes,
    headers: dict[str, str],
    timeout: float,
) -> tuple[int, bytes]:
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with _NO_REDIRECT_OPENER.open(req, timeout=timeout) as resp:
            return int(resp.status), resp.read()
    except urllib.error.HTTPError as exc:
        data = exc.read() if exc.fp is not None else b""
        return int(exc.code), data
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise DevServicesError(f"developerservices2 request failed: {exc}") from exc


class DevServicesClient:
    """Client for Apple's ``developerservices2`` plist-over-HTTP endpoints."""

    def __init__(
        self,
        *,
        adsid: str,
        xcode_token: str,
        anisette_headers: Mapping[str, str] | None = None,
        base_url: str = DEVSERVICES_BASE_URL,
        timeout: float = 20.0,
        transport: TransportFn | None = None,
        header_provider: Callable[[], dict[str, str]] | None = None,
    ) -> None:
        self.adsid = adsid
        self.xcode_token = xcode_token
        self.anisette_headers = dict(anisette_headers or {})
        self.base_url = base_url.rstrip("/")
        self.timeout = float(timeout)
        self._transport = transport or _default_transport
        self._header_provider = header_provider

    def _call(self, path: str, payload: dict[str, object]) -> dict[str, object]:
        body_dict = {
            "clientId": "XABBG36SBA",
            "protocolVersion": PROTOCOL_VERSION,
            "requestId": str(uuid.uuid4()).upper(),
            "userLocale": ["en_US"],
            **payload,
        }
        if path.startswith("ios/"):
            body_dict["DTDK_Platform"] = "ios"
        url = f"{self.base_url}/{path.lstrip('/')}?clientId=XABBG36SBA"
        headers = {
            **(self._header_provider() if self._header_provider else self.anisette_headers),
            "Content-Type": "text/x-xml-plist",
            "Accept": "text/x-xml-plist",
            "User-Agent": "Xcode",
            "X-Xcode-Version": "16.2 (16C5032a)",
            "X-Apple-App-Info": "com.apple.gs.xcode.auth",
            "X-Apple-GS-Token": self.xcode_token,
            "X-Apple-I-Identity-Id": self.adsid,
        }
        body = plistlib.dumps(body_dict, fmt=plistlib.FMT_XML)
        status, raw = self._transport(url, body, headers, self.timeout)
        if status != 200:
            raise DevServicesError(f"developerservices2 {path} returned HTTP {status}")
        try:
            resp = plistlib.loads(raw)
        except Exception as exc:
            raise DevServicesError(f"Invalid plist response from {path}: {exc}") from exc
        if not isinstance(resp, dict):
            raise DevServicesError(f"Response from {path} must be a plist dict")
        rc = resp.get("resultCode")
        if str(rc) != "0":
            raise DevServicesError(f"developerservices2 {path} error {rc}: {resp.get('resultString', '')}")
        return resp

    def list_teams(self) -> list[dict[str, object]]:
        resp = self._call("listTeams.action", {})
        return list(resp.get("teams") or [])

    def list_devices(self, team_id: str) -> list[dict[str, object]]:
        resp = self._call("ios/listDevices.action", {"teamId": team_id})
        return list(resp.get("devices") or [])

    def add_device(self, team_id: str, udid: str, name: str) -> dict[str, object]:
        resp = self._call(
            "ios/addDevice.action",
            {"teamId": team_id, "deviceNumber": udid, "name": name},
        )
        return dict(resp.get("device") or {})

    def list_app_ids(self, team_id: str) -> list[dict[str, object]]:
        resp = self._call("ios/listAppIds.action", {"teamId": team_id})
        return list(resp.get("appIds") or [])

    def add_app_id(self, team_id: str, bundle_id: str, name: str) -> dict[str, object]:
        resp = self._call(
            "ios/addAppId.action",
            {"teamId": team_id, "identifier": bundle_id, "name": name},
        )
        return dict(resp.get("appId") or {})

    def list_all_development_certs(self, team_id: str) -> list[dict[str, object]]:
        resp = self._call("ios/listAllDevelopmentCerts.action", {"teamId": team_id})
        return list(resp.get("certificates") or [])

    def submit_development_csr(self, team_id: str, csr_pem: str) -> dict[str, object]:
        resp = self._call(
            "ios/submitDevelopmentCSR.action",
            {"teamId": team_id, "csrContent": csr_pem, "machineId": str(uuid.uuid4()).upper(),
             "machineName": "iNIX Companion"},
        )
        return dict(resp.get("certRequest") or resp.get("developerCertificate") or {})

    def download_team_provisioning_profile(
        self,
        team_id: str,
        app_id_id: str,
        *,
        device_ids: list[str] | None = None,
    ) -> bytes:
        payload: dict[str, object] = {"teamId": team_id, "appIdId": app_id_id}
        if device_ids:
            payload["deviceIds"] = list(device_ids)
        resp = self._call("ios/downloadTeamProvisioningProfile.action", payload)
        profile_info = resp.get("provisioningProfile") or {}
        if not isinstance(profile_info, dict) or not isinstance(profile_info.get("encodedProfile"), (bytes, bytearray)):
            raise DevServicesError("Response missing provisioningProfile.encodedProfile bytes")
        return bytes(profile_info["encodedProfile"])
