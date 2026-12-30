#!/usr/bin/env python3 -I
"""Bootstrap the iNIX companion and probe from a trusted computer and a USB cable."""
from __future__ import annotations

import argparse
import asyncio
import errno
import getpass
import hashlib
import hmac
import inspect
import ipaddress
import logging
import os
from pathlib import Path
import plistlib
import re
import shutil
import ssl
import stat
import sys
import tempfile
import warnings

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    __package__ = "personal_team"

from .anisette_v3 import AnisetteV3, server_base
from .bootstrap import BootstrapError, validate_udid
from .devservices import DevServicesClient, PERSONAL_TEAM_MAX_ACTIVE_APPS
from .gsa import GrandSlamClient, GSATwoFactorRequired
from .ipa import PRODUCTS, apple_roots, apple_ssl_context, new_identity, read_product, sign_product

MAGIC = b"INIXUSB1"
# Version 1 fixes the OWASP PBKDF2-HMAC-SHA256 work factor for both readers.
KDF_ITERATIONS = 600_000
MAX_PAIRING_BYTES = 1 * 1024 * 1024
PAIRING_FIELDS = (
    "HostID",
    "SystemBUID",
    "DeviceCertificate",
    "HostCertificate",
    "HostPrivateKey",
)
_HOSTNAME_LABEL_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")


def validate_host(host: str) -> str:
    """Validate an IPv4/IPv6 address or RFC 1035 hostname."""
    cleaned = host.strip()
    if not cleaned or len(cleaned) > 253:
        raise BootstrapError(f"Invalid device host: {host!r}")
    if any(ch in cleaned for ch in ("/", "\\", "@", " ", "\t", "\r", "\n", "\x00")):
        raise BootstrapError(f"Invalid device host: {host!r}")
    bare = cleaned[1:-1] if cleaned.startswith("[") and cleaned.endswith("]") else cleaned
    try:
        ipaddress.ip_address(bare)
        return bare
    except ValueError:
        pass
    labels = bare.rstrip(".").split(".")
    if not labels or any(not _HOSTNAME_LABEL_RE.match(label) for label in labels):
        raise BootstrapError(f"Invalid device host: {host!r}")
    return bare


def validate_wireless_args(host: str | None, pairing: Path | None) -> tuple[str, Path] | None:
    """Validate that --host and --pairing are supplied together and well-formed."""
    if host is None and pairing is None:
        return None
    if not host or pairing is None:
        raise BootstrapError("Supply both --host and --pairing together for wireless bootstrap")
    return validate_host(host), pairing


def load_pairing_record(path: Path) -> dict:
    """Load and validate a private pairing plist without leaking secret contents."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise BootstrapError(f"Pairing record must not be a symbolic link: {path}") from exc
        raise BootstrapError(f"Pairing record cannot be accessed: {path}") from exc
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise BootstrapError(f"Pairing record must be a regular file: {path}")
        if hasattr(os, "getuid") and st.st_uid != os.getuid():
            raise BootstrapError(f"Pairing record must be owned by the current user: {path}")
        if os.name != "nt" and (stat.S_IMODE(st.st_mode) & 0o077):
            raise BootstrapError(f"Pairing record must not be group or world accessible (chmod 600): {path}")
        with os.fdopen(fd, "rb") as stream:
            fd = -1
            raw = stream.read(MAX_PAIRING_BYTES + 1)
    finally:
        if fd >= 0:
            os.close(fd)
    if len(raw) > MAX_PAIRING_BYTES:
        raise BootstrapError(f"Pairing record exceeds size limit ({MAX_PAIRING_BYTES} bytes): {path}")
    try:
        data = plistlib.loads(raw)
    except Exception:
        raise BootstrapError(f"Failed to parse pairing plist: {path}") from None
    if not isinstance(data, dict):
        raise BootstrapError(f"Pairing plist must be a dictionary: {path}")
    missing = [key for key in PAIRING_FIELDS if not data.get(key)]
    if missing:
        raise BootstrapError(
            "Pairing record is missing required field(s): " + ", ".join(missing)
        )
    return data


def _parse_ios_major(version: object) -> int | None:
    if not isinstance(version, str):
        return None
    major = version.strip().split(".", 1)[0]
    return int(major) if major.isdigit() else None


def _cert_to_der(cert_bytes: bytes) -> bytes:
    if cert_bytes.startswith(b"-----BEGIN"):
        return ssl.PEM_cert_to_DER_cert(cert_bytes.decode("ascii"))
    return cert_bytes


def _get_peer_der_cert(device: object) -> bytes | None:
    candidates = []
    service = getattr(device, "service", None)
    if service is not None:
        candidates.append(getattr(service, "socket", None))
        writer = getattr(service, "writer", None) or getattr(service, "_writer", None)
        if writer is not None and hasattr(writer, "get_extra_info"):
            candidates.append(writer.get_extra_info("ssl_object"))
    candidates.append(getattr(device, "socket", None))
    for sock in candidates:
        if isinstance(sock, (ssl.SSLSocket, ssl.SSLObject)):
            der = sock.getpeercert(binary_form=True)
            if isinstance(der, (bytes, bytearray)) and der:
                return bytes(der)
    return None


def _verify_peer_tls_cert(device: object, expected_cert: object) -> None:
    if not isinstance(expected_cert, (bytes, bytearray)) or not expected_cert:
        raise BootstrapError("Pairing record is missing a valid DeviceCertificate")
    try:
        expected_der = _cert_to_der(bytes(expected_cert))
    except Exception as exc:
        raise BootstrapError("Pairing record DeviceCertificate is invalid") from exc
    peer_der = _get_peer_der_cert(device)
    if peer_der is None:
        raise BootstrapError("Wireless lockdown session is not TLS-wrapped with a peer certificate")
    if not hmac.compare_digest(peer_der, expected_der):
        raise BootstrapError("Wireless lockdown peer certificate does not match pairing record")


async def _maybe_await(value):
    if inspect.isawaitable(value):
        return await value
    return value


async def _establish_wireless_pairing(device, pair_record: dict, expected_udid: str) -> dict:
    if getattr(device, "udid", None) != expected_udid:
        raise BootstrapError("Connected wireless device UDID does not match requested --udid")
    major = _parse_ios_major(getattr(device, "product_version", None))
    if major is None or major < 7:
        raise BootstrapError("Refusing wireless pairing on iOS < 7.0 or unknown iOS version")
    sanitized = {k: pair_record[k] for k in PAIRING_FIELDS}
    device_cert_pem = sanitized["DeviceCertificate"]
    device.pair_record = sanitized
    raw_validate = getattr(device, "validate_pairing", None)
    if raw_validate is None:
        raise BootstrapError("Lockdown client does not support validate_pairing()")

    raw_request = getattr(device, "_request", None)
    if callable(raw_request):
        async def _guarded_request(request, options=None, verify_request=True):
            if request == "ValidatePair":
                raise BootstrapError("refused: ValidatePair would send pairing keys")
            return await _maybe_await(raw_request(request, options, verify_request))
        device._request = _guarded_request

    async def _guarded_validate_pairing():
        try:
            ok = await _maybe_await(raw_validate())
            if ok is not True:
                raise BootstrapError("Wireless device rejected the pairing record")
            _verify_peer_tls_cert(device, device_cert_pem)
            return ok
        except Exception as exc:
            try:
                device.paired = False
            except Exception:
                pass
            for target in (device, getattr(device, "service", None)):
                close_fn = getattr(target, "close", None)
                if callable(close_fn):
                    try:
                        await _maybe_await(close_fn())
                    except Exception:
                        pass
            if isinstance(exc, BootstrapError):
                raise
            raise BootstrapError(f"wireless pairing validation failed: {exc}") from exc
    device.validate_pairing = _guarded_validate_pairing

    raw_create_service = getattr(device, "create_service_connection", None)
    if callable(raw_create_service):
        async def _guarded_create_service_connection(port, ssl_context=None, strip_ssl=False):
            conn = await _maybe_await(raw_create_service(port, ssl_context=ssl_context, strip_ssl=strip_ssl))
            if ssl_context is not None:
                try:
                    _verify_peer_tls_cert(type("_SvcProxy", (), {"service": conn})(), device_cert_pem)
                except BaseException:
                    close_fn = getattr(conn, "close", None)
                    if callable(close_fn):
                        await _maybe_await(close_fn())
                    raise
            return conn
        device.create_service_connection = _guarded_create_service_connection

    result = await device.validate_pairing()
    if result is not True:
        raise BootstrapError("Wireless device rejected the pairing record")
    return sanitized


def seal(setup: dict, passphrase: str) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    salt, nonce = os.urandom(16), os.urandom(12)
    key = hashlib.pbkdf2_hmac("sha256", passphrase.encode(), salt, KDF_ITERATIONS)
    content = plistlib.dumps(setup, fmt=plistlib.FMT_BINARY)
    return MAGIC + salt + nonce + AESGCM(key).encrypt(nonce, content, MAGIC)


def write_new(path: Path, data: bytes) -> None:
    # Never follow a symbolic link or replace an existing pairing identity.
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def request_services(url: str, account: str, *, ssl_context=None) -> DevServicesClient:
    provider = AnisetteV3(url, ssl_context=ssl_context)
    gsa = GrandSlamClient(
        anisette_headers={}, header_provider=provider.headers, url=provider.endpoint("gsService"),
        trusted_device_url=provider.endpoint("trustedDeviceSecondaryAuth"),
        validate_url=provider.endpoint("validateCode"),
        ssl_context=ssl_context,
    )
    password = getpass.getpass("Apple ID password: ")
    if not account or not password:
        raise BootstrapError("Apple ID and password are required")
    try:
        session = gsa.authenticate(account, password)
    except GSATwoFactorRequired as challenge:
        code = getpass.getpass("Code shown on your trusted Apple device: ")
        gsa.submit_2fa_code(challenge.dsid, challenge.auth_token, code)
        session = gsa.authenticate(account, password, _is_retry=True)
    token = gsa.fetch_app_token(session)
    return DevServicesClient(adsid=session.adsid, xcode_token=token.token, anisette_headers={},
                             header_provider=provider.headers)


def personal_team(teams: list[dict], requested: str | None) -> str:
    matches = []
    for team in teams:
        key = team.get("teamId", "")
        if not re.fullmatch("[A-Z0-9]{10}", key) or (requested and requested != key):
            continue
        memberships = team.get("memberships", [])
        if (team.get("status") == "active" and team.get("type") == "Individual"
                and len(memberships) == 1 and "free" in memberships[0].get("name", "").lower()):
            matches.append(key)
    if len(matches) != 1:
        raise BootstrapError("Select one active free Personal Team with --team-id")
    return matches[0]


def prepare(services, setup: dict, installed: dict, products: list[dict]) -> None:
    udid, team = setup["udid"], setup["team"]
    # Apple requires globally unique App IDs. The same team always gets the same IDs.
    identifiers = {name: f"{bundle}.{team.lower()}" for name, bundle in PRODUCTS.items()}
    active = {bid for bid, app in installed.items() if app.get("SignerIdentity", "").startswith(
                  ("Apple Development:", "iPhone Developer:"))}
    if len(active | set(identifiers.values())) > PERSONAL_TEAM_MAX_ACTIVE_APPS:
        raise BootstrapError("There are not enough free Personal Team slots for both apps")
    device = next((d for d in services.list_devices(team) if d.get("deviceNumber") == udid), None)
    if not device:
        device = services.add_device(team, udid, "iNIX Companion")
    if device.get("deviceNumber") != udid or not device.get("deviceId"):
        raise BootstrapError("Apple did not confirm the requested device")

    registered = {item["identifier"]: item for item in services.list_app_ids(team)}
    for product in products:
        name = product["name"]
        identifier = identifiers[name]
        entry = registered.get(identifier) or services.add_app_id(team, identifier, name)
        if entry.get("identifier") != identifier or not entry.get("appIdId"):
            raise BootstrapError("Apple did not confirm the requested App ID")
        product["identifier"] = identifier
        product["info"]["CFBundleIdentifier"] = identifier
        product["info"] = plistlib.dumps(product["info"], fmt=plistlib.FMT_BINARY)
        product["appId"] = entry["appIdId"]
    # Reserve the two identifiers before requesting a certificate. App ID quota
    # failures must not consume an additional development identity.
    setup["privateKey"], setup["certificate"] = new_identity(services, team)
    for product in products:
        product["profile"] = services.download_team_provisioning_profile(team, product["appId"],
                                                                         device_ids=[device["deviceId"]])
    setup["apps"] = products
    setup["deviceId"] = device["deviceId"]


async def bootstrap(args) -> None:
    from pymobiledevice3.lockdown import create_using_tcp, create_using_usbmux
    from pymobiledevice3.services.installation_proxy import InstallationProxyService

    if not shutil.which(args.rcodesign) or not shutil.which("openssl"):
        raise BootstrapError("Install rcodesign and OpenSSL 3 before bootstrap")
    if args.output.exists() or args.output.is_symlink():
        raise BootstrapError("Choose a new private directory with --output")
    wireless = validate_wireless_args(getattr(args, "host", None), getattr(args, "pairing", None))
    pair_record = load_pairing_record(wireless[1]) if wireless else None
    products = [read_product(args.assets / (name + ".ipa"), name) for name in PRODUCTS]
    account = input("Apple ID: ").strip()
    passphrase = getpass.getpass("New passphrase for the encrypted transfer file: ")
    if not passphrase or passphrase != getpass.getpass("Repeat the transfer passphrase: "):
        raise BootstrapError("Enter the same non-empty transfer passphrase twice")
    roots = apple_roots()
    gsa_ssl_context = apple_ssl_context(roots)
    if wireless:
        print(f"Connecting to {wireless[0]} over wireless TCP lockdown.")
        lockdown_ctx = await create_using_tcp(
            hostname=wireless[0],
            autopair=False,
        )
        transport_label = "wireless TCP"
    else:
        print("Unlock the selected USB device and accept the trust request if prompted.")
        lockdown_ctx = await create_using_usbmux(serial=args.udid, connection_type="USB")
        transport_label = "USB"
    async with lockdown_ctx as device:
        if wireless:
            pair = await _establish_wireless_pairing(device, pair_record, args.udid)
        else:
            pair = device.pair_record
            if device.udid != args.udid or not pair or not all(pair.get(k) for k in PAIRING_FIELDS):
                raise BootstrapError(f"No valid pairing record for the selected {transport_label} device")
        # The companion does not need the computer's root key or escrow bag.
        pairing = plistlib.dumps({k: pair[k] for k in PAIRING_FIELDS})
        setup = {"pairing": pairing, "udid": args.udid, "anisette": args.anisette, "roots": roots}
        async with InstallationProxyService(device) as proxy:
            installed = await proxy.get_apps(application_type="User")
        services = request_services(args.anisette, account, ssl_context=gsa_ssl_context)
        setup["team"] = personal_team(services.list_teams(), args.team_id)
        print("Registering the device and apps, then requesting Personal Team profiles.")
        prepare(services, setup, installed, products)
        with tempfile.TemporaryDirectory() as folder:
            signed = [(app, sign_product(Path(folder), args.rcodesign, setup, app)) for app in products]
            # Export before installing. A disconnected device must not strand a signing identity.
            args.output.mkdir(mode=0o700)
            write_new(args.output / "iNIX.inixsetup", seal(setup, passphrase))
            write_new(args.output / "device.mobiledevicepairing", pairing)
            print("Saved the encrypted setup and a separate private pairing record. Transfer only iNIX.inixsetup.")
            if wireless:
                wifi_enabled = False
                try:
                    wifi_enabled = await device.get_value(
                        domain="com.apple.mobile.wireless_lockdown",
                        key="EnableWifiConnections",
                    )
                except BootstrapError:
                    raise
                except Exception:
                    pass
                if wifi_enabled is not True:
                    try:
                        await device.set_value(True, "com.apple.mobile.wireless_lockdown", "EnableWifiConnections")
                    except BootstrapError:
                        raise
                    except Exception:
                        pass
            else:
                await device.set_value(True, "com.apple.mobile.wireless_lockdown", "EnableWifiConnections")
            for app, asset in signed:
                print("Installing", app["name"], f"over {transport_label}.")
                async with InstallationProxyService(device) as proxy:
                    await proxy.install_from_local(asset)
                async with InstallationProxyService(device) as proxy:
                    found = await proxy.get_apps(bundle_identifiers=[app["identifier"]])
                    info = found.get(app["identifier"], {})
                    if (info.get("CFBundleIdentifier") != app["identifier"]
                            or info.get("CFBundleVersion") != plistlib.loads(app["info"])["CFBundleVersion"]):
                        raise BootstrapError("Could not confirm installation of " + app["name"])
    print("Both apps installed. In Companion Settings import iNIX.inixsetup and configure your local tunnel.")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--udid", required=True, help="UDID of the connected iPhone or iPad")
    parser.add_argument("--anisette", required=True, help="Your trusted Anisette v3 HTTPS base URL")
    parser.add_argument("--assets", type=Path, default=Path.cwd(), help="Directory containing both unsigned IPAs")
    parser.add_argument("--output", type=Path, default=Path("iNIX-USB"), help="New private export directory")
    parser.add_argument("--rcodesign", default="rcodesign", help="Path to apple-codesign's rcodesign")
    parser.add_argument("--team-id", help="Select one free Personal Team when several are available")
    parser.add_argument("--host", help="IPv4, IPv6, or hostname of the iPhone for wireless TCP lockdown")
    parser.add_argument("--pairing", type=Path, help="Path to a private .mobiledevicepairing plist for wireless TCP lockdown")
    args = parser.parse_args(argv)
    os.umask(0o077)
    # Never fall back to an echoed password when there is no terminal.
    warnings.simplefilter("error", getpass.GetPassWarning)
    logging.disable(logging.CRITICAL)
    try:
        args.udid = validate_udid(args.udid)
        args.anisette = server_base(args.anisette)
        validate_wireless_args(args.host, args.pairing)
        asyncio.run(bootstrap(args))
        return 0
    except BootstrapError as error:
        print(error, file=sys.stderr)
    except ModuleNotFoundError:
        print("Install the pinned Personal Team requirements in your Python environment.", file=sys.stderr)
    except (Exception, KeyboardInterrupt) as error:
        # Third-party exceptions can include HTTP headers, UDIDs, keys or a full plist.
        print(f"USB bootstrap stopped ({type(error).__name__}). No certificates were revoked.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
