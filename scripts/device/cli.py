#!/usr/bin/env python3 -I
"""Cross-platform iOS device CLI helper for iNIX (Linux usbmuxd + TCP/Wi-Fi/Tailscale, macOS).

Manages a private isolated virtualenv under ``${XDG_CACHE_HOME:-~/.cache}/inix/device-venv``
so it never touches system Python or hits PEP 668 externally-managed-environment errors.
"""
from __future__ import annotations

import argparse
import asyncio
import errno
import hashlib
import hmac
import importlib.util
import inspect
import ipaddress
import json
import logging
import os
from pathlib import Path
import plistlib
import re
import socket
import ssl
import stat
import subprocess
import sys
import tempfile
from typing import Any, Callable

DEFAULT_LOCKDOWN_PORT = 62078
DEFAULT_USBMUXD_SOCKET = Path("/var/run/usbmuxd")
MAX_PAIRING_BYTES = 1 * 1024 * 1024
PAIRING_FIELDS = (
    "HostID",
    "SystemBUID",
    "DeviceCertificate",
    "HostCertificate",
    "HostPrivateKey",
)
_UDID_RE = re.compile(r"^(?:[0-9A-Fa-f]{8}-[0-9A-Fa-f]{16}|[0-9A-Fa-f]{40})$")
_HOSTNAME_LABEL_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")
_REEXEC_ENV = "INIX_DEVICE_IN_VENV"
_NO_VENV_ENV = "INIX_DEVICE_NO_VENV"


class DeviceError(RuntimeError):
    """User-facing error raised by ``inix device``."""


# ---------------------------------------------------------------------------
# Input validation & safe file I/O
# ---------------------------------------------------------------------------

def validate_udid(udid: str) -> str:
    """Strictly validate an Apple device UDID, rejecting path traversal or junk."""
    cleaned = udid.strip()
    if not _UDID_RE.match(cleaned):
        raise DeviceError(f"Invalid Apple device UDID format: {udid!r}")
    return cleaned


def validate_host(host: str) -> str:
    """Validate an IPv4/IPv6 address or RFC 1035 hostname."""
    cleaned = host.strip()
    if not cleaned or len(cleaned) > 253:
        raise DeviceError(f"Invalid device host: {host!r}")
    if any(ch in cleaned for ch in ("/", "\\", "@", " ", "\t", "\r", "\n", "\x00")):
        raise DeviceError(f"Invalid device host: {host!r}")
    # Strip IPv6 brackets if supplied.
    bare = cleaned[1:-1] if cleaned.startswith("[") and cleaned.endswith("]") else cleaned
    try:
        ipaddress.ip_address(bare)
        return bare
    except ValueError:
        pass
    labels = bare.rstrip(".").split(".")
    if not labels or any(not _HOSTNAME_LABEL_RE.match(label) for label in labels):
        raise DeviceError(f"Invalid device host: {host!r}")
    return bare


def validate_port(port: int) -> int:
    if not isinstance(port, int) or isinstance(port, bool) or not (1 <= port <= 65535):
        raise DeviceError(f"Invalid TCP port: {port!r} (expected 1..65535)")
    return port


def validate_existing_file(path: Path, label: str) -> Path:
    """Verify a user-supplied input file exists and is a regular file."""
    if path.is_symlink():
        raise DeviceError(f"{label} must not be a symbolic link: {path}")
    if not path.exists():
        raise DeviceError(f"{label} does not exist: {path}")
    if not path.is_file():
        raise DeviceError(f"{label} must be a regular file: {path}")
    return path


def load_pairing_record(path: Path) -> dict[str, Any]:
    """Load and validate a pairing plist without printing any secret contents."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise DeviceError(f"Pairing record must not be a symbolic link: {path}") from exc
        raise DeviceError(f"Pairing record does not exist or cannot be accessed: {path}") from exc
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise DeviceError(f"Pairing record must be a regular file: {path}")
        if hasattr(os, "getuid") and st.st_uid != os.getuid():
            raise DeviceError(f"Pairing record must be owned by the current user: {path}")
        if os.name != "nt" and (stat.S_IMODE(st.st_mode) & 0o077):
            raise DeviceError(f"Pairing record must not be group or world accessible (chmod 600): {path}")
        with os.fdopen(fd, "rb") as stream:
            fd = -1
            raw = stream.read(MAX_PAIRING_BYTES + 1)
    finally:
        if fd >= 0:
            os.close(fd)
    if len(raw) > MAX_PAIRING_BYTES:
        raise DeviceError(f"Pairing record exceeds size limit ({MAX_PAIRING_BYTES} bytes): {path}")
    try:
        data = plistlib.loads(raw)
    except Exception:
        raise DeviceError(f"Failed to parse pairing plist: {path}") from None
    if not isinstance(data, dict):
        raise DeviceError(f"Pairing plist must be a dictionary: {path}")
    missing = [key for key in PAIRING_FIELDS if not data.get(key)]
    if missing:
        raise DeviceError(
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
        raise DeviceError("Pairing record is missing a valid DeviceCertificate")
    try:
        expected_der = _cert_to_der(bytes(expected_cert))
    except Exception as exc:
        raise DeviceError("Pairing record DeviceCertificate is invalid") from exc
    peer_der = _get_peer_der_cert(device)
    if peer_der is None:
        raise DeviceError("Wireless lockdown session is not TLS-wrapped with a peer certificate")
    if not hmac.compare_digest(peer_der, expected_der):
        raise DeviceError("Wireless lockdown peer certificate does not match pairing record")


async def _maybe_await(value: Any) -> Any:
    if inspect.isawaitable(value):
        return await value
    return value


async def _establish_wireless_pairing(device: Any, pair_record: dict[str, Any]) -> None:
    major = _parse_ios_major(getattr(device, "product_version", None))
    if major is None or major < 7:
        raise DeviceError("Refusing wireless pairing on iOS < 7.0 or unknown iOS version")
    sanitized = sanitize_pair_record(pair_record)
    device_cert_pem = sanitized["DeviceCertificate"]
    device.pair_record = sanitized
    raw_validate = getattr(device, "validate_pairing", None)
    if raw_validate is None:
        raise DeviceError("Lockdown client does not support validate_pairing()")

    raw_request = getattr(device, "_request", None)
    if callable(raw_request):
        async def _guarded_request(request, options=None, verify_request=True):
            if request == "ValidatePair":
                raise DeviceError("refused: ValidatePair would send pairing keys")
            return await _maybe_await(raw_request(request, options, verify_request))
        device._request = _guarded_request

    async def _guarded_validate_pairing():
        try:
            ok = await _maybe_await(raw_validate())
            if ok is not True:
                raise DeviceError(
                    "Device rejected the pairing record or is not paired over TCP. "
                    "Re-pair over USB with `inix device pair --enable-wifi` and retry."
                )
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
            if isinstance(exc, DeviceError):
                raise
            raise DeviceError(f"wireless pairing validation failed: {exc}") from exc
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
        raise DeviceError(
            "Device rejected the pairing record or is not paired over TCP. "
            "Re-pair over USB with `inix device pair --enable-wifi` and retry."
        )


class _WirelessLockdownContext:
    """Enter a TCP lockdown client without sending pairing keys before TLS."""

    def __init__(self, inner: Any, pair_record: dict[str, Any]):
        self._inner = inner
        self._pair_record = pair_record

    async def __aenter__(self):
        device = await self._inner.__aenter__()
        try:
            await _establish_wireless_pairing(device, self._pair_record)
        except BaseException:
            await self._inner.__aexit__(*sys.exc_info())
            raise
        return device

    async def __aexit__(self, exc_type, exc, tb):
        return await self._inner.__aexit__(exc_type, exc, tb)


def sanitize_pair_record(pair_record: dict[str, Any]) -> dict[str, Any]:
    """Keep only the minimal pairing fields needed for lockdown/wireless use."""
    missing = [key for key in PAIRING_FIELDS if not pair_record.get(key)]
    if missing:
        raise DeviceError(
            "No valid pairing record for the selected device (missing: "
            + ", ".join(missing)
            + ")"
        )
    return {key: pair_record[key] for key in PAIRING_FIELDS}


def write_pairing_file(path: Path, data: bytes, *, force: bool = False) -> None:
    """Write a pairing plist with mode 0o600, refusing symlinks and accidental overwrites."""
    if path.is_symlink():
        raise DeviceError(f"Refusing to follow symbolic link: {path}")
    if path.exists() and not force:
        raise DeviceError(
            f"Refusing to overwrite existing pairing file {path} (pass --force to replace)"
        )
    parent = path.parent
    if not parent.exists():
        parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    if parent.is_symlink():
        raise DeviceError(f"Refusing to write inside symlinked directory: {parent}")

    flags = os.O_WRONLY | os.O_CREAT
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    if not force:
        flags |= os.O_EXCL
        with os.fdopen(os.open(path, flags, 0o600), "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(path, 0o600)
        return

    # Atomic replace when --force is specified, still refusing symlinks at target.
    fd, tmp_name = tempfile.mkstemp(prefix=".inix-pair-", dir=parent)
    tmp_path = Path(tmp_name)
    try:
        os.chmod(tmp_path, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if path.is_symlink():
            raise DeviceError(f"Refusing to overwrite symbolic link: {path}")
        os.replace(tmp_path, path)
        os.chmod(path, 0o600)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def redact_error_message(exc: BaseException) -> str:
    """Return a short error description that never leaks pairing keys or certificates."""
    return f"{type(exc).__name__}"


# ---------------------------------------------------------------------------
# Isolated virtualenv bootstrap (zero PEP 668 errors)
# ---------------------------------------------------------------------------

def default_venv_dir(env: dict[str, str] | None = None) -> Path:
    mapping = os.environ if env is None else env
    xdg = mapping.get("XDG_CACHE_HOME", "").strip()
    base = Path(xdg) if xdg and os.path.isabs(xdg) else Path.home() / ".cache"
    return base / "inix" / "device-venv"


def requirements_file() -> Path:
    here = Path(__file__).resolve().parent
    local = here / "requirements.txt"
    if local.is_file():
        return local
    return here.parent / "signing" / "personal_team" / "requirements.txt"


def venv_python_path(venv_dir: Path) -> Path:
    if os.name == "nt":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python3"


def _requirements_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def ensure_device_venv(
    *,
    venv_dir: Path | None = None,
    req_path: Path | None = None,
    runner: Callable[..., subprocess.CompletedProcess[Any]] = subprocess.run,
    stderr: Any = sys.stderr,
) -> Path:
    """Ensure the isolated device virtualenv exists with pinned requirements installed."""
    target = default_venv_dir() if venv_dir is None else venv_dir
    requirements = requirements_file() if req_path is None else req_path
    vpy = venv_python_path(target)
    stamp_path = target / ".requirements.sha256"

    if not requirements.is_file():
        raise DeviceError(f"Pinned requirements file not found: {requirements}")
    expected_hash = _requirements_sha256(requirements)

    if not vpy.exists():
        print(
            f"Creating isolated device Python environment at {target} ...",
            file=stderr,
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        res = runner([sys.executable, "-I", "-m", "venv", str(target)], check=False)
        if res.returncode != 0:
            raise DeviceError(
                f"Failed to create virtualenv at {target} "
                "(on Debian/Ubuntu, install python3-venv)."
            )

    stamp_matches = (
        stamp_path.is_file()
        and stamp_path.read_text(encoding="utf-8").strip() == expected_hash
    )
    probe = runner(
        [str(vpy), "-I", "-c", "import pymobiledevice3"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if probe.returncode != 0 or not stamp_matches:
        print(
            f"Installing pinned device dependencies from {requirements} into {target} ...",
            file=stderr,
        )
        res = runner(
            [
                str(vpy),
                "-I",
                "-m",
                "pip",
                "install",
                "--disable-pip-version-check",
                "-r",
                str(requirements),
            ],
            check=False,
        )
        if res.returncode != 0:
            raise DeviceError(
                f"Failed to install pinned dependencies into {target}. "
                "Check network access and Python build tools."
            )
        stamp_path.write_text(expected_hash + "\n", encoding="utf-8")
    return vpy


def maybe_reexec_into_venv(argv: list[str]) -> int | None:
    """Re-execute inside the private venv if ``pymobiledevice3`` is not importable."""
    if os.environ.get(_NO_VENV_ENV) == "1" or os.environ.get(_REEXEC_ENV) == "1":
        return None
    if importlib.util.find_spec("pymobiledevice3") is not None:
        return None
    vpy = ensure_device_venv()
    env = dict(os.environ)
    env[_REEXEC_ENV] = "1"
    script_path = str(Path(__file__).resolve())
    proc = subprocess.run([str(vpy), "-I", script_path, *argv], env=env, check=False)
    return proc.returncode


# ---------------------------------------------------------------------------
# Platform checks (Linux usbmuxd)
# ---------------------------------------------------------------------------

def check_usbmuxd(
    *,
    platform: str | None = None,
    socket_path: Path | None = None,
) -> None:
    """On Linux, verify the usbmuxd socket exists and give an actionable hint if missing."""
    current = sys.platform if platform is None else platform
    if not current.startswith("linux"):
        return
    resolved_socket = DEFAULT_USBMUXD_SOCKET if socket_path is None else socket_path
    if resolved_socket.exists():
        return
    raise DeviceError(
        f"Linux usbmuxd socket not found at {resolved_socket}.\n"
        "Install and start usbmuxd to communicate with USB-connected iOS devices:\n"
        "  Debian/Ubuntu: sudo apt install usbmuxd libimobiledevice-utils && sudo systemctl start usbmuxd\n"
        "  Fedora:        sudo dnf install usbmuxd libimobiledevice-utils && sudo systemctl start usbmuxd\n"
        "  Arch:          sudo pacman -S usbmuxd libimobiledevice && sudo systemctl start usbmuxd\n"
        "Also verify your user has udev access to the USB device, or pass --host and --pairing\n"
        "to connect over Wi-Fi or Tailscale instead."
    )


def apple_trust_rule_message(action: str) -> str:
    return (
        f"Cannot {action} over Wi-Fi/TCP without an existing pairing record.\n"
        "Apple's iOS security model requires a one-time physical USB connection so you can\n"
        "tap 'Trust This Computer' and mint a device.mobiledevicepairing file:\n"
        "  1. Connect the iPhone over USB and run: inix device pair --udid <UDID> --enable-wifi\n"
        "  2. Retry over Wi-Fi or Tailscale with: --host <IP> --pairing <device.mobiledevicepairing>"
    )


# ---------------------------------------------------------------------------
# Connection helpers (USB or TCP/Wi-Fi/Tailscale)
# ---------------------------------------------------------------------------

def resolve_connection_mode(args: argparse.Namespace) -> str:
    has_host = bool(getattr(args, "host", None))
    has_pairing = bool(getattr(args, "pairing", None))
    if has_host and has_pairing:
        return "tcp"
    if has_host and not has_pairing:
        raise DeviceError(apple_trust_rule_message(args.command))
    if has_pairing and not has_host:
        raise DeviceError("--pairing requires --host <IP-or-hostname>.")
    return "usb"


async def open_lockdown_client(args: argparse.Namespace):
    """Open an async lockdown client over USB (usbmuxd) or TCP (Wi-Fi/Tailscale)."""
    mode = resolve_connection_mode(args)
    if mode == "tcp":
        host = validate_host(args.host)
        port = validate_port(args.port)
        pair_record = load_pairing_record(args.pairing)
        from pymobiledevice3.lockdown import create_using_tcp

        client = await create_using_tcp(
            hostname=host,
            port=port,
            autopair=False,
        )
        return mode, _WirelessLockdownContext(client, pair_record)

    check_usbmuxd()
    from pymobiledevice3.lockdown import create_using_usbmux

    kwargs: dict[str, Any] = {"connection_type": "USB"}
    if getattr(args, "udid", None):
        kwargs["serial"] = validate_udid(args.udid)
    return mode, await create_using_usbmux(**kwargs)


async def query_developer_mode_state(device: Any) -> bool | None:
    try:
        value = await device.get_value(
            domain="com.apple.security.mac.amfi",
            key="DeveloperModeStatus",
        )
        if isinstance(value, bool):
            return value
    except DeviceError:
        raise
    except Exception:
        pass
    try:
        value = await device.get_developer_mode_status()
        if isinstance(value, bool):
            return value
    except DeviceError:
        raise
    except Exception:
        pass
    return None


async def query_wifi_lockdown_state(device: Any) -> bool | None:
    try:
        value = await device.get_value(
            domain="com.apple.mobile.wireless_lockdown",
            key="EnableWifiConnections",
        )
        if isinstance(value, bool):
            return value
    except DeviceError:
        raise
    except Exception:
        pass
    return None


def probe_tcp_port(host: str, port: int, timeout: float = 2.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


# ---------------------------------------------------------------------------
# Subcommand implementations
# ---------------------------------------------------------------------------

def _device_name(device: Any) -> str | None:
    all_values = getattr(device, "all_values", None)
    if isinstance(all_values, dict):
        value = all_values.get("DeviceName")
        if isinstance(value, str) and value:
            return value
    fallback = getattr(device, "device_name", None)
    return fallback if isinstance(fallback, str) and fallback else None


def _require_paired(device: Any, mode: str) -> None:
    if getattr(device, "paired", False) is not True:
        if mode == "tcp":
            raise DeviceError(
                "Device rejected the pairing record or is not paired over TCP. "
                "Re-pair over USB with `inix device pair --enable-wifi` and retry."
            )
        raise DeviceError(
            "Device is not paired yet. Unlock the device, trust this computer, "
            "or run `inix device pair` over USB."
        )


async def cmd_list(args: argparse.Namespace) -> dict[str, Any]:
    check_usbmuxd()
    from pymobiledevice3.lockdown import create_using_usbmux
    from pymobiledevice3.usbmux import list_devices

    raw_devices = await list_devices()
    entries: list[dict[str, Any]] = []
    for item in raw_devices:
        serial = getattr(item, "serial", "")
        conn_type = getattr(item, "connection_type", "unknown")
        entry: dict[str, Any] = {
            "udid": serial,
            "connection_type": conn_type,
            "name": None,
            "ios_version": None,
            "product_type": None,
            "developer_mode": None,
        }
        try:
            async with await create_using_usbmux(
                serial=serial,
                connection_type=conn_type,
                autopair=False,
            ) as device:
                entry["name"] = _device_name(device)
                entry["ios_version"] = getattr(device, "product_version", None)
                entry["product_type"] = getattr(device, "product_type", None)
                entry["developer_mode"] = await query_developer_mode_state(device)
        except Exception as exc:
            entry["error"] = redact_error_message(exc)
        entries.append(entry)
    return {"devices": entries}


async def cmd_status(args: argparse.Namespace) -> dict[str, Any]:
    mode, client_or_ctx = await open_lockdown_client(args)
    async with client_or_ctx as device:
        _require_paired(device, mode)
        dev_mode = await query_developer_mode_state(device)
        wifi_enabled = await query_wifi_lockdown_state(device)
        result: dict[str, Any] = {
            "ok": True,
            "connection_mode": mode,
            "udid": getattr(device, "udid", None),
            "name": _device_name(device),
            "ios_version": getattr(device, "product_version", None),
            "product_type": getattr(device, "product_type", None),
            "developer_mode": dev_mode,
            "wifi_lockdown_enabled": wifi_enabled,
        }
        if mode == "tcp":
            result["host"] = validate_host(args.host)
            result["port"] = validate_port(args.port)
        return result


async def cmd_pair(args: argparse.Namespace) -> dict[str, Any]:
    check_usbmuxd()
    from pymobiledevice3.lockdown import create_using_usbmux

    udid = validate_udid(args.udid) if args.udid else None
    output_path = Path(args.output) if args.output else None
    if output_path is not None and output_path.is_symlink():
        raise DeviceError(f"Refusing to follow symbolic link: {output_path}")
    if output_path is not None and output_path.exists() and not args.force:
        raise DeviceError(
            f"Refusing to overwrite existing pairing file {output_path} (pass --force to replace)"
        )

    kwargs: dict[str, Any] = {"connection_type": "USB"}
    if udid:
        kwargs["serial"] = udid

    async with await create_using_usbmux(**kwargs) as device:
        resolved_udid = getattr(device, "udid", udid)
        if udid and resolved_udid != udid:
            raise DeviceError("Connected device UDID does not match requested --udid.")
        clean_pair = sanitize_pair_record(getattr(device, "pair_record", None) or {})
        wifi_enabled: bool | None = None
        if args.enable_wifi:
            await device.set_value(
                True, "com.apple.mobile.wireless_lockdown", "EnableWifiConnections"
            )
            wifi_enabled = True
        else:
            wifi_enabled = await query_wifi_lockdown_state(device)

        exported: str | None = None
        if output_path is not None:
            payload = plistlib.dumps(clean_pair)
            write_pairing_file(output_path, payload, force=args.force)
            exported = str(output_path)

        return {
            "ok": True,
            "udid": resolved_udid,
            "paired": True,
            "wifi_lockdown_enabled": wifi_enabled,
            "pairing_output": exported,
        }


async def cmd_enable_wifi(args: argparse.Namespace) -> dict[str, Any]:
    check_usbmuxd()
    from pymobiledevice3.lockdown import create_using_usbmux

    kwargs: dict[str, Any] = {"connection_type": "USB"}
    if args.udid:
        kwargs["serial"] = validate_udid(args.udid)

    async with await create_using_usbmux(**kwargs) as device:
        await device.set_value(
            True, "com.apple.mobile.wireless_lockdown", "EnableWifiConnections"
        )
        return {
            "ok": True,
            "udid": getattr(device, "udid", None),
            "wifi_lockdown_enabled": True,
        }


async def cmd_reveal_developer_mode(args: argparse.Namespace) -> dict[str, Any]:
    mode, client_or_ctx = await open_lockdown_client(args)
    from pymobiledevice3.services.amfi import AmfiService

    async with client_or_ctx as device:
        amfi = AmfiService(device)
        await amfi.reveal_developer_mode_option_in_ui()
        enabled_requested = False
        if args.enable:
            if mode == "tcp":
                await amfi.enable_developer_mode(enable_post_restart=False)
            else:
                await amfi.enable_developer_mode()
            enabled_requested = True
        return {
            "ok": True,
            "connection_mode": mode,
            "udid": getattr(device, "udid", None),
            "revealed": True,
            "enable_requested": enabled_requested,
        }


async def cmd_install(args: argparse.Namespace) -> dict[str, Any]:
    ipa_path = validate_existing_file(Path(args.ipa), "IPA file")
    if ipa_path.suffix.lower() != ".ipa":
        raise DeviceError(f"Expected an .ipa file: {ipa_path}")

    mode, client_or_ctx = await open_lockdown_client(args)
    from pymobiledevice3.services.installation_proxy import InstallationProxyService

    async with client_or_ctx as device:
        async with InstallationProxyService(device) as proxy:
            await proxy.install_from_local(ipa_path)
        return {
            "ok": True,
            "connection_mode": mode,
            "udid": getattr(device, "udid", None),
            "installed": str(ipa_path),
        }


# ---------------------------------------------------------------------------
# Output formatting & CLI parser
# ---------------------------------------------------------------------------

def _fmt_bool(value: bool | None) -> str:
    if value is True:
        return "enabled"
    if value is False:
        return "disabled"
    return "unknown"


def print_result(command: str, data: dict[str, Any], *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(data, indent=2, sort_keys=True))
        return

    if command == "list":
        devices = data.get("devices", [])
        if not devices:
            print("No iOS devices found.")
            return
        for dev in devices:
            name = dev.get("name") or "(unnamed)"
            ios = dev.get("ios_version") or "unknown iOS"
            conn = dev.get("connection_type") or "unknown"
            dm = _fmt_bool(dev.get("developer_mode"))
            extra = f" [error: {dev['error']}]" if dev.get("error") else ""
            print(f"{dev['udid']}  {conn}  {name}  iOS {ios}  developer-mode={dm}{extra}")
        return

    if command == "status":
        print(f"Device:         {data.get('name') or '(unnamed)'}")
        print(f"UDID:           {data.get('udid') or 'unknown'}")
        print(f"iOS:            {data.get('ios_version') or 'unknown'}")
        print(f"Model:          {data.get('product_type') or 'unknown'}")
        print(f"Connection:     {data.get('connection_mode')}")
        if data.get("host"):
            print(f"Endpoint:       {data['host']}:{data.get('port', DEFAULT_LOCKDOWN_PORT)}")
        print(f"Developer Mode: {_fmt_bool(data.get('developer_mode'))}")
        print(f"Wi-Fi Lockdown: {_fmt_bool(data.get('wifi_lockdown_enabled'))}")
        return

    if command == "pair":
        print(f"Paired device: {data.get('udid')}")
        print(f"Wi-Fi Lockdown: {_fmt_bool(data.get('wifi_lockdown_enabled'))}")
        if data.get("pairing_output"):
            print(f"Saved pairing record (0600): {data['pairing_output']}")
        return

    if command == "enable-wifi":
        print(f"Enabled Wi-Fi lockdown connections for {data.get('udid') or 'device'}.")
        return

    if command == "reveal-developer-mode":
        msg = f"Revealed Developer Mode toggle on {data.get('udid') or 'device'} ({data.get('connection_mode')})."
        print(msg)
        if data.get("enable_requested"):
            print("Requested Developer Mode activation. Confirm on the device if prompted after reboot.")
        else:
            print("Open Settings -> Privacy & Security -> Developer Mode on the iPhone to enable it.")
        return

    if command == "install":
        print(f"Installed {data.get('installed')} on {data.get('udid') or 'device'} ({data.get('connection_mode')}).")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="inix device",
        description="Manage physical iOS devices over USB (Linux usbmuxd / macOS) or Wi-Fi/Tailscale TCP.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("list", help="List USB and Wi-Fi/mDNS discovered iOS devices")
    p_list.add_argument("--json", action="store_true", help="Emit JSON output")

    p_reveal = sub.add_parser(
        "reveal-developer-mode",
        help="Reveal the hidden iOS Developer Mode toggle via AMFI (USB or wireless with --host/--pairing)",
    )
    p_reveal.add_argument("--udid", help="Target device UDID (USB)")
    p_reveal.add_argument("--host", help="Device IP or hostname for Wi-Fi/Tailscale TCP")
    p_reveal.add_argument("--pairing", type=Path, help="Path to device.mobiledevicepairing plist")
    p_reveal.add_argument("--port", type=int, default=DEFAULT_LOCKDOWN_PORT, help="Lockdown TCP port (default 62078)")
    p_reveal.add_argument("--enable", action="store_true", help="Also request enabling Developer Mode (may reboot)")
    p_reveal.add_argument("--json", action="store_true", help="Emit JSON output")

    p_pair = sub.add_parser(
        "pair",
        help="Pair a USB-connected device and optionally export device.mobiledevicepairing (0600)",
    )
    p_pair.add_argument("--udid", help="Target device UDID")
    p_pair.add_argument("--output", help="Output path for device.mobiledevicepairing plist")
    p_pair.add_argument("--enable-wifi", action="store_true", help="Enable EnableWifiConnections after pairing")
    p_pair.add_argument("--force", action="store_true", help="Overwrite an existing regular pairing file")
    p_pair.add_argument("--json", action="store_true", help="Emit JSON output")

    p_wifi = sub.add_parser(
        "enable-wifi",
        help="Enable com.apple.mobile.wireless_lockdown EnableWifiConnections on a paired USB device",
    )
    p_wifi.add_argument("--udid", help="Target device UDID")
    p_wifi.add_argument("--json", action="store_true", help="Emit JSON output")

    p_install = sub.add_parser(
        "install",
        help="Install a signed .ipa over USB or Wi-Fi/Tailscale TCP (--host + --pairing)",
    )
    p_install.add_argument("--ipa", required=True, help="Path to signed .ipa file")
    p_install.add_argument("--udid", help="Target device UDID (USB)")
    p_install.add_argument("--host", help="Device IP or hostname for Wi-Fi/Tailscale TCP")
    p_install.add_argument("--pairing", type=Path, help="Path to device.mobiledevicepairing plist")
    p_install.add_argument("--port", type=int, default=DEFAULT_LOCKDOWN_PORT, help="Lockdown TCP port (default 62078)")
    p_install.add_argument("--json", action="store_true", help="Emit JSON output")

    p_status = sub.add_parser(
        "status",
        help="Show device info, Developer Mode state, Wi-Fi lockdown state, and connectivity check",
    )
    p_status.add_argument("--udid", help="Target device UDID (USB)")
    p_status.add_argument("--host", help="Device IP or hostname for Wi-Fi/Tailscale TCP")
    p_status.add_argument("--pairing", type=Path, help="Path to device.mobiledevicepairing plist")
    p_status.add_argument("--port", type=int, default=DEFAULT_LOCKDOWN_PORT, help="Lockdown TCP port (default 62078)")
    p_status.add_argument("--json", action="store_true", help="Emit JSON output")

    return parser


_DISPATCH = {
    "list": cmd_list,
    "status": cmd_status,
    "pair": cmd_pair,
    "enable-wifi": cmd_enable_wifi,
    "reveal-developer-mode": cmd_reveal_developer_mode,
    "install": cmd_install,
}


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    args = parser.parse_args(raw_argv)

    os.umask(0o077)
    logging.disable(logging.CRITICAL)

    try:
        reexec_rc = maybe_reexec_into_venv(raw_argv)
        if reexec_rc is not None:
            return reexec_rc
        handler = _DISPATCH[args.command]
        data = asyncio.run(handler(args))
        print_result(args.command, data, as_json=bool(getattr(args, "json", False)))
        return 0
    except DeviceError as exc:
        print(f"inix device: {exc}", file=sys.stderr)
        return 1
    except ModuleNotFoundError:
        print(
            "inix device: pymobiledevice3 is not available. "
            "Allow automatic venv creation or install scripts/device/requirements.txt.",
            file=sys.stderr,
        )
        return 1
    except KeyboardInterrupt:
        print("inix device: cancelled.", file=sys.stderr)
        return 130
    except Exception as exc:
        # Never leak raw third-party exception messages that could contain keys/plists.
        print(f"inix device: command failed ({redact_error_message(exc)}).", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
