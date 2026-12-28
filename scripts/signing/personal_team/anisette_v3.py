"""One-device Omnisette v3 provisioning. Only Apple receives the Apple ID exchanges."""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import json
import plistlib
import urllib.parse
import urllib.request
import uuid

from .anisette import AnisetteError, DEFAULT_TIMEOUT_SECONDS, _NO_REDIRECT_OPENER, validate_anisette_url

LOOKUP = "https://gsa.apple.com/grandslam/GsService2/lookup"


def _field(obj: dict, name: str) -> str:
    value = obj.get(name)
    if not isinstance(value, str) or not value or not value.isascii() or not value.isprintable():
        raise AnisetteError(f"Invalid v3 field {name}")
    return value


def _send(url: str, headers: dict, data: bytes | None) -> bytes:
    request = urllib.request.Request(url, data=data, headers=headers)
    with _NO_REDIRECT_OPENER.open(request, timeout=DEFAULT_TIMEOUT_SECONDS) as response:
        if response.status != 200:
            raise AnisetteError("Provisioning request failed")
        return response.read()


def _connect(url: str):
    # sync.client.connect propagates redirects as InvalidStatus. Never forward ADI state.
    from websockets.sync.client import connect
    return connect(url, proxy=None, open_timeout=DEFAULT_TIMEOUT_SECONDS)


def server_base(raw: str) -> str:
    try:
        base = validate_anisette_url(raw)
        url = urllib.parse.urlsplit(base)
        port = url.port
    except (ValueError, AnisetteError) as exc:
        raise AnisetteError("Invalid Anisette v3 server address") from exc
    if (port == 0 or not url.hostname
            or url.hostname == "invalid" or url.hostname.endswith(".invalid")
            or url.username is not None or url.password is not None or url.query or url.fragment
            or "\\" in base or any(c.isspace() for c in base)):
        raise AnisetteError("Use a server base URL without credentials, query or fragment")
    return base


class AnisetteV3:
    """Separate ADI state per bootstrap. The server gets no password, token or pairing data."""

    def __init__(self, base: str, *, send=_send, connect=_connect):
        self.base = server_base(base)
        self.send = send
        self.connect = connect
        self.device = uuid.uuid4()
        self.identifier = base64.b64encode(self.device.bytes).decode("ascii")
        self.client = json.loads(send(self.base + "/v3/client_info", {}, None))
        self.agent = _field(self.client, "user_agent")
        self.urls = plistlib.loads(send(LOOKUP, self._common(), None))["urls"]
        self.adi = self._provision()

    def endpoint(self, key: str) -> str:
        value = _field(self.urls, key)
        url = urllib.parse.urlsplit(value)
        if (url.scheme != "https" or not (url.hostname or "").endswith(".apple.com")
                or url.port not in (443, None) or url.username is not None or url.fragment):
            raise AnisetteError("Unexpected Apple endpoint")
        return value

    def _common(self) -> dict[str, str]:
        device = str(self.device).upper()
        return {
            "X-Mme-Client-Info": _field(self.client, "client_info").replace("<macOS;", "<Mac OS X;"),
            "X-Mme-Device-Id": device,
            "X-Apple-I-MD-LU": hashlib.sha256(device.encode()).hexdigest().upper(),
            "X-Apple-I-Client-Time": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "X-Apple-I-TimeZone": "UTC", "X-Apple-Locale": "en_US", "X-Apple-I-Locale": "en_US",
            "X-Apple-I-SRL-NO": "0", "X-Apple-Client-App-Name": "Xcode",
            "User-Agent": self.agent,
        }

    def _provision(self) -> str:
        def exchange(name, payload):
            headers = {**self._common(), "X-Apple-I-MD-RINFO": "17106176",
                       "Content-Type": "text/x-xml-plist"}
            data = plistlib.dumps({"Header": {}, "Request": payload})
            result = plistlib.loads(self.send(self.endpoint(name), headers, data))["Response"]
            if result.get("Status", {}).get("ec", 0) != 0:
                raise AnisetteError("Apple rejected ADI provisioning")
            return result

        url = self.base.replace("http", "ws", 1) + "/v3/provisioning_session"
        with self.connect(url) as socket:
            def expect(step):
                while True:
                    event = json.loads(socket.recv(timeout=DEFAULT_TIMEOUT_SECONDS))
                    state = event.get("result")
                    if state == step:
                        return event
                    if state not in ("Wait", "CurrentlyStartingProvisioning", "CurrentlyEndingProvisioning"):
                        raise AnisetteError(f"V3 provisioning failed at {step}")

            expect("GiveIdentifier")
            socket.send(json.dumps({"identifier": self.identifier}))
            expect("GiveStartProvisioningData")
            start = exchange("midStartProvisioning", {})
            socket.send(json.dumps({"spim": _field(start, "spim")}))
            data = expect("GiveEndProvisioningData")
            end = exchange("midFinishProvisioning", {"cpim": _field(data, "cpim")})
            socket.send(json.dumps({"ptm": _field(end, "ptm"), "tk": _field(end, "tk")}))
            adi = _field(expect("ProvisioningSuccess"), "adi_pb")
            if not base64.b64decode(adi, validate=True):
                raise AnisetteError("Empty provisioning data")
            return adi

    def headers(self) -> dict[str, str]:
        data = json.dumps({"identifier": self.identifier, "adi_pb": self.adi}).encode()
        reply = json.loads(self.send(self.base + "/v3/get_headers", {"Content-Type": "application/json"}, data))
        # Whitelist, never feed arbitrary remote header names to Apple.
        return {**self._common(), **{name: _field(reply, name) for name in
                                     ("X-Apple-I-MD", "X-Apple-I-MD-M", "X-Apple-I-MD-RINFO")}}
