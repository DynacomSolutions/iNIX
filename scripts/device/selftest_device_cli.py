#!/usr/bin/env python3 -I
"""Offline deterministic self-tests for scripts/device/cli.py."""
from __future__ import annotations

import asyncio
import contextlib
import io
import json
import os
from pathlib import Path
import plistlib
import ssl
import stat
import subprocess
import sys
import tempfile
import types
from unittest.mock import MagicMock, patch

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import cli  # noqa: E402


def sample_pair_record(extra: bool = False) -> dict[str, object]:
    record: dict[str, object] = {
        "HostID": "11111111-2222-3333-4444-555555555555",
        "SystemBUID": "AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE",
        "DeviceCertificate": b"device-cert-bytes",
        "HostCertificate": b"host-cert-bytes",
        "HostPrivateKey": b"host-private-key-secret",
    }
    if extra:
        record["RootPrivateKey"] = b"root-private-key-must-be-dropped"
        record["EscrowBag"] = b"escrow-bag-must-be-dropped"
    return record


def expect_error(fn, substr: str = "") -> None:
    try:
        fn()
    except cli.DeviceError as exc:
        if substr and substr not in str(exc):
            raise AssertionError(f"expected {substr!r} in {str(exc)!r}") from exc
        return
    raise AssertionError(f"expected DeviceError({substr!r}) was not raised")


def test_validation() -> None:
    assert cli.validate_udid("00008110-00123456789ABCDE") == "00008110-00123456789ABCDE"
    assert cli.validate_udid("a" * 40) == "a" * 40
    for bad in ("", "../etc/passwd", "not-a-udid", "00008110-00123456789ABCD"):
        expect_error(lambda b=bad: cli.validate_udid(b), "Invalid Apple device UDID")

    assert cli.validate_host("192.168.1.42") == "192.168.1.42"
    assert cli.validate_host("192.0.2.10") == "192.0.2.10"
    assert cli.validate_host("[fd7a:115c:a1e0::1]") == "fd7a:115c:a1e0::1"
    assert cli.validate_host("iphone.local") == "iphone.local"
    for bad in ("", "bad host", "192.168.1.1/24", "host@evil", "a\nb", "-bad.local"):
        expect_error(lambda b=bad: cli.validate_host(b), "Invalid device host")

    assert cli.validate_port(62078) == 62078
    for bad in (0, -1, 65536, True):
        expect_error(lambda b=bad: cli.validate_port(b), "Invalid TCP port")

    assert "secret" not in cli.redact_error_message(RuntimeError("HostPrivateKey=secret"))


def test_pairing_io_and_sanitization() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        raw_full = sample_pair_record(extra=True)
        clean = cli.sanitize_pair_record(raw_full)
        assert set(clean.keys()) == set(cli.PAIRING_FIELDS)
        assert "RootPrivateKey" not in clean
        assert "EscrowBag" not in clean

        target = root / "device.mobiledevicepairing"
        payload = plistlib.dumps(clean)
        cli.write_pairing_file(target, payload)
        mode = stat.S_IMODE(target.stat().st_mode)
        assert mode == 0o600, f"expected 0600, got {oct(mode)}"

        loaded = cli.load_pairing_record(target)
        assert loaded["HostID"] == clean["HostID"]

        expect_error(lambda: cli.write_pairing_file(target, payload), "--force")
        cli.write_pairing_file(target, payload, force=True)
        assert stat.S_IMODE(target.stat().st_mode) == 0o600

        link = root / "link.mobiledevicepairing"
        link.symlink_to(target)
        expect_error(lambda: cli.write_pairing_file(link, payload, force=True), "symbolic link")
        expect_error(lambda: cli.load_pairing_record(link), "symbolic link")

        bad_plist = root / "bad.mobiledevicepairing"
        bad_plist.write_bytes(b"not-a-plist")
        os.chmod(bad_plist, 0o600)
        expect_error(lambda: cli.load_pairing_record(bad_plist), "Failed to parse")

        incomplete = root / "incomplete.mobiledevicepairing"
        incomplete.write_bytes(plistlib.dumps({"HostID": "only-one"}))
        os.chmod(incomplete, 0o600)
        expect_error(lambda: cli.load_pairing_record(incomplete), "missing required field")

        oversized = root / "oversized.mobiledevicepairing"
        oversized.write_bytes(b"A" * (cli.MAX_PAIRING_BYTES + 1))
        os.chmod(oversized, 0o600)
        expect_error(lambda: cli.load_pairing_record(oversized), "size limit")

        real_dir = root / "real"
        real_dir.mkdir()
        link_dir = root / "linkdir"
        link_dir.symlink_to(real_dir)
        expect_error(
            lambda: cli.write_pairing_file(link_dir / "p.mobiledevicepairing", payload),
            "symlinked directory",
        )


def test_venv_and_usbmuxd() -> None:
    assert cli.default_venv_dir({"XDG_CACHE_HOME": "/custom/cache"}) == Path(
        "/custom/cache/inix/device-venv"
    )
    assert cli.default_venv_dir({}) == Path.home() / ".cache" / "inix" / "device-venv"
    for rel in ("-c", "rel/cache", "./cache"):
        assert cli.default_venv_dir({"XDG_CACHE_HOME": rel}) == (
            Path.home() / ".cache" / "inix" / "device-venv"
        ), f"relative XDG_CACHE_HOME={rel!r} must be ignored"

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        venv = root / "device-venv"
        req = root / "requirements.txt"
        req.write_text("pymobiledevice3==11.84.0\n", encoding="utf-8")
        calls: list[list[str]] = []

        def fake_run(cmd, **kwargs):
            calls.append(list(cmd))
            if "-m" in cmd and "venv" in cmd:
                vpy = cli.venv_python_path(venv)
                vpy.parent.mkdir(parents=True, exist_ok=True)
                vpy.write_text("#!/bin/sh\n", encoding="utf-8")
                return subprocess.CompletedProcess(cmd, 0)
            if "-c" in cmd:
                # First probe fails so pip install runs.
                return subprocess.CompletedProcess(cmd, 1)
            return subprocess.CompletedProcess(cmd, 0)

        err = io.StringIO()
        vpy = cli.ensure_device_venv(venv_dir=venv, req_path=req, runner=fake_run, stderr=err)
        assert vpy == cli.venv_python_path(venv)
        venv_calls = [c for c in calls if "venv" in c]
        pip_calls = [c for c in calls if "pip" in c and "install" in c]
        assert venv_calls and "-I" in venv_calls[0], f"expected -I in venv call: {venv_calls}"
        assert pip_calls and "-I" in pip_calls[0], f"expected -I in pip call: {pip_calls}"
        stamp_file = venv / ".requirements.sha256"
        assert stamp_file.is_file()

        # Second run with import succeeding and matching stamp skips venv creation and pip install.
        calls.clear()

        def fake_run_warm(cmd, **kwargs):
            calls.append(list(cmd))
            return subprocess.CompletedProcess(cmd, 0)

        cli.ensure_device_venv(venv_dir=venv, req_path=req, runner=fake_run_warm, stderr=err)
        assert len(calls) == 1 and "-c" in calls[0]

        # Changing requirements.txt invalidates the stamp and triggers pip -I install.
        req.write_text("pymobiledevice3==11.84.1\n", encoding="utf-8")
        calls.clear()
        cli.ensure_device_venv(venv_dir=venv, req_path=req, runner=fake_run_warm, stderr=err)
        pip_calls = [c for c in calls if "pip" in c and "install" in c]
        assert pip_calls and "-I" in pip_calls[0], f"expected -I pip resync: {calls}"

        missing_sock = root / "no-usbmuxd"
        expect_error(
            lambda: cli.check_usbmuxd(platform="linux", socket_path=missing_sock),
            "systemctl start usbmuxd",
        )
        # No error on macOS even when socket is absent.
        cli.check_usbmuxd(platform="darwin", socket_path=missing_sock)
        # No error on Linux when socket exists.
        present_sock = root / "usbmuxd"
        present_sock.write_text("", encoding="utf-8")
        cli.check_usbmuxd(platform="linux", socket_path=present_sock)


def test_connection_mode_rules() -> None:
    parser = cli.build_parser()
    args_usb = parser.parse_args(["status"])
    assert cli.resolve_connection_mode(args_usb) == "usb"

    args_host_only = parser.parse_args(["reveal-developer-mode", "--host", "192.0.2.10"])
    expect_error(lambda: cli.resolve_connection_mode(args_host_only), "Trust This Computer")

    args_pair_only = parser.parse_args(["install", "--ipa", "app.ipa", "--pairing", "p.plist"])
    expect_error(lambda: cli.resolve_connection_mode(args_pair_only), "requires --host")

    args_tcp = parser.parse_args(
        ["install", "--ipa", "app.ipa", "--host", "192.0.2.10", "--pairing", "p.plist"]
    )
    assert cli.resolve_connection_mode(args_tcp) == "tcp"


class _FakeDevice:
    def __init__(self, udid: str, *, dev_mode: bool = True, wifi: bool = False, paired: bool = True,
                 product_version: str = "18.2", peer_der: bytes | None = b"device-cert-bytes"):
        self.udid = udid
        self.all_values = {
            "DeviceName": "Test iPhone",
            "ProductVersion": product_version,
            "ProductType": "iPhone16,1",
        }
        self.product_version = product_version
        self.product_type = "iPhone16,1"
        self.paired = paired
        self.pair_record = sample_pair_record(extra=True)
        self._dev_mode = dev_mode
        self._wifi = wifi
        self.set_values: list[tuple[object, str, str]] = []
        if peer_der is not None:
            sock = MagicMock(spec=ssl.SSLSocket)
            sock.getpeercert.return_value = peer_der
            self.service = types.SimpleNamespace(socket=sock)
        else:
            self.service = types.SimpleNamespace(socket=None)

    async def validate_pairing(self) -> bool:
        return self.paired

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def get_value(self, domain: str, key: str):
        if domain == "com.apple.security.mac.amfi" and key == "DeveloperModeStatus":
            return self._dev_mode
        if domain == "com.apple.mobile.wireless_lockdown" and key == "EnableWifiConnections":
            return self._wifi
        return None

    async def set_value(self, value, domain: str, key: str):
        self.set_values.append((value, domain, key))
        if domain == "com.apple.mobile.wireless_lockdown" and key == "EnableWifiConnections":
            self._wifi = bool(value)


def _install_fake_pymobiledevice3(recorder: dict[str, object]):
    pmd = types.ModuleType("pymobiledevice3")
    lockdown = types.ModuleType("pymobiledevice3.lockdown")
    usbmux = types.ModuleType("pymobiledevice3.usbmux")
    services = types.ModuleType("pymobiledevice3.services")
    amfi_mod = types.ModuleType("pymobiledevice3.services.amfi")
    inst_mod = types.ModuleType("pymobiledevice3.services.installation_proxy")

    udid = "00008110-00123456789ABCDE"
    device = _FakeDevice(udid)
    recorder["device"] = device

    async def fake_list_devices():
        item = types.SimpleNamespace(serial=udid, connection_type="USB")
        return [item]

    async def fake_create_usbmux(**kwargs):
        recorder["usbmux_kwargs"] = kwargs
        return device

    async def fake_create_tcp(**kwargs):
        recorder["tcp_kwargs"] = kwargs
        return device

    class FakeAmfiService:
        def __init__(self, dev):
            self.dev = dev

        async def reveal_developer_mode_option_in_ui(self):
            recorder["revealed"] = True

        async def enable_developer_mode(self, **kwargs):
            recorder["enabled_dm"] = True
            recorder["enable_dm_kwargs"] = kwargs

    class FakeInstallationProxyService:
        def __init__(self, dev):
            self.dev = dev

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def install_from_local(self, ipa_path):
            recorder["installed_ipa"] = str(ipa_path)

    usbmux.list_devices = fake_list_devices
    lockdown.create_using_usbmux = fake_create_usbmux
    lockdown.create_using_tcp = fake_create_tcp
    amfi_mod.AmfiService = FakeAmfiService
    inst_mod.InstallationProxyService = FakeInstallationProxyService

    return {
        "pymobiledevice3": pmd,
        "pymobiledevice3.lockdown": lockdown,
        "pymobiledevice3.usbmux": usbmux,
        "pymobiledevice3.services": services,
        "pymobiledevice3.services.amfi": amfi_mod,
        "pymobiledevice3.services.installation_proxy": inst_mod,
    }


def test_subcommands_with_mocked_pymobiledevice3() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        pairing_path = root / "device.mobiledevicepairing"
        ipa_path = root / "Sample.ipa"
        ipa_path.write_bytes(b"fake-ipa")
        bad_ipa = root / "Sample.txt"
        bad_ipa.write_bytes(b"not-an-ipa")
        sock = root / "usbmuxd"
        sock.write_text("", encoding="utf-8")

        recorder: dict[str, object] = {}
        fake_mods = _install_fake_pymobiledevice3(recorder)
        parser = cli.build_parser()

        with (
            patch.dict(sys.modules, fake_mods),
            patch.dict(os.environ, {"INIX_DEVICE_NO_VENV": "1"}),
            patch.object(cli, "DEFAULT_USBMUXD_SOCKET", sock),
        ):
            # list --json via main()
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli.main(["list", "--json"])
            assert rc == 0
            listed = json.loads(buf.getvalue())
            assert len(listed["devices"]) == 1
            assert listed["devices"][0]["name"] == "Test iPhone"
            assert listed["devices"][0]["developer_mode"] is True

            # pair with --enable-wifi and export 0600 clean plist
            pair_args = parser.parse_args(
                [
                    "pair",
                    "--udid",
                    "00008110-00123456789ABCDE",
                    "--output",
                    str(pairing_path),
                    "--enable-wifi",
                ]
            )
            pair_res = asyncio.run(cli.cmd_pair(pair_args))
            assert pair_res["wifi_lockdown_enabled"] is True
            assert stat.S_IMODE(pairing_path.stat().st_mode) == 0o600
            exported = plistlib.loads(pairing_path.read_bytes())
            assert "RootPrivateKey" not in exported

            # enable-wifi
            wifi_args = parser.parse_args(["enable-wifi", "--udid", "00008110-00123456789ABCDE"])
            wifi_res = asyncio.run(cli.cmd_enable_wifi(wifi_args))
            assert wifi_res["wifi_lockdown_enabled"] is True

            # status over TCP (RFC 5737 doc IP)
            status_args = parser.parse_args(
                ["status", "--host", "192.0.2.10", "--pairing", str(pairing_path)]
            )
            status_res = asyncio.run(cli.cmd_status(status_args))
            assert status_res["connection_mode"] == "tcp"
            assert status_res["name"] == "Test iPhone"
            assert status_res["port"] == 62078
            assert recorder["tcp_kwargs"]["hostname"] == "192.0.2.10"
            assert recorder["tcp_kwargs"]["autopair"] is False
            assert "pair_record" not in recorder["tcp_kwargs"]

            # status fails closed when device is not paired
            recorder["device"].paired = False
            expect_error(lambda: asyncio.run(cli.cmd_status(status_args)), "not paired")
            recorder["device"].paired = True

            # status fails closed on iOS < 7.0
            recorder["device"].product_version = "6.1"
            expect_error(lambda: asyncio.run(cli.cmd_status(status_args)), "iOS < 7.0")
            recorder["device"].product_version = "18.2"

            # status fails closed on missing TLS or peer cert mismatch
            orig_service = recorder["device"].service
            recorder["device"].service = types.SimpleNamespace(socket=None)
            expect_error(lambda: asyncio.run(cli.cmd_status(status_args)), "TLS-wrapped")
            assert recorder["device"].paired is False
            recorder["device"].paired = True
            bad_sock = MagicMock(spec=ssl.SSLSocket)
            bad_sock.getpeercert.return_value = b"wrong-cert"
            recorder["device"].service = types.SimpleNamespace(socket=bad_sock)
            expect_error(lambda: asyncio.run(cli.cmd_status(status_args)), "certificate does not match")
            assert recorder["device"].paired is False
            recorder["device"].paired = True
            recorder["device"].service = orig_service

            # Reconnect and service connection guards on _establish_wireless_pairing.
            raw_req_called: list[str] = []
            closed_conns: list[bool] = []
            closed_devices: list[bool] = []
            good_sock = MagicMock(spec=ssl.SSLSocket)
            good_sock.getpeercert.return_value = b"device-cert-bytes"
            attacker_sock = MagicMock(spec=ssl.SSLSocket)
            attacker_sock.getpeercert.return_value = b"attacker-cert"

            class _GuardedFakeDevice(_FakeDevice):
                def __init__(self, udid: str):
                    super().__init__(udid, peer_der=b"device-cert-bytes")
                    self.next_service_sock = good_sock
                    self.raise_on_validate = False

                async def validate_pairing(self) -> bool:
                    if self.raise_on_validate:
                        raise RuntimeError("boom")
                    return self.paired

                async def close(self):
                    closed_devices.append(True)

                async def _request(self, request, options=None, verify_request=True):
                    raw_req_called.append(request)
                    return {"ok": True}

                async def create_service_connection(self, port, ssl_context=None, strip_ssl=False):
                    sock = self.next_service_sock

                    class _FakeConn:
                        def __init__(self, s):
                            self.socket = s

                        async def close(self):
                            closed_conns.append(True)

                    return _FakeConn(sock)

            guarded = _GuardedFakeDevice("00008110-00123456789ABCDE")
            asyncio.run(cli._establish_wireless_pairing(guarded, sample_pair_record()))

            # 1. ValidatePair via _request is refused and never reaches underlying _request.
            expect_error(lambda: asyncio.run(guarded._request("ValidatePair", {})), "ValidatePair")
            assert raw_req_called == []
            assert asyncio.run(guarded._request("GetValue")) == {"ok": True}
            assert raw_req_called == ["GetValue"]

            # 2. Calling validate_pairing() again re-runs TLS cert check, resets paired=False, closes device.
            guarded.paired = True
            guarded.service.socket = attacker_sock
            expect_error(lambda: asyncio.run(guarded.validate_pairing()), "certificate does not match")
            assert guarded.paired is False
            assert len(closed_devices) == 1

            guarded.paired = True
            guarded.service.socket = good_sock
            guarded.paired = False
            expect_error(lambda: asyncio.run(guarded.validate_pairing()), "rejected")
            assert guarded.paired is False
            assert len(closed_devices) == 2

            guarded.paired = True
            guarded.raise_on_validate = True
            expect_error(lambda: asyncio.run(guarded.validate_pairing()), "wireless pairing validation failed")
            assert guarded.paired is False
            assert len(closed_devices) == 3
            guarded.raise_on_validate = False
            guarded.paired = True

            # 3. create_service_connection() verifies peer cert and closes + raises on mismatch.
            guarded.next_service_sock = good_sock
            conn_ok = asyncio.run(guarded.create_service_connection(1234, ssl_context=object()))
            assert conn_ok is not None
            assert closed_conns == []

            guarded.next_service_sock = attacker_sock
            expect_error(
                lambda: asyncio.run(guarded.create_service_connection(1234, ssl_context=object())),
                "certificate does not match",
            )
            assert closed_conns == [True]

            # 4. query_* helpers must propagate DeviceError instead of swallowing it.
            class _CertFailDevice:
                async def get_value(self, domain, key):
                    raise cli.DeviceError("Wireless lockdown peer certificate does not match pairing record")

                async def get_developer_mode_status(self):
                    raise cli.DeviceError("Wireless lockdown peer certificate does not match pairing record")

            expect_error(lambda: asyncio.run(cli.query_developer_mode_state(_CertFailDevice())), "certificate does not match")
            expect_error(lambda: asyncio.run(cli.query_wifi_lockdown_state(_CertFailDevice())), "certificate does not match")

            # reveal-developer-mode over TCP with --enable passes enable_post_restart=False
            reveal_args = parser.parse_args(
                [
                    "reveal-developer-mode",
                    "--host",
                    "192.0.2.10",
                    "--pairing",
                    str(pairing_path),
                    "--enable",
                ]
            )
            reveal_res = asyncio.run(cli.cmd_reveal_developer_mode(reveal_args))
            assert reveal_res["revealed"] is True
            assert reveal_res["enable_requested"] is True
            assert recorder.get("revealed") is True
            assert recorder.get("enabled_dm") is True
            assert recorder.get("enable_dm_kwargs") == {"enable_post_restart": False}

            # install over TCP
            install_args = parser.parse_args(
                [
                    "install",
                    "--ipa",
                    str(ipa_path),
                    "--host",
                    "192.0.2.10",
                    "--pairing",
                    str(pairing_path),
                ]
            )
            install_res = asyncio.run(cli.cmd_install(install_args))
            assert install_res["connection_mode"] == "tcp"
            assert recorder["installed_ipa"] == str(ipa_path)

            # reject non-.ipa
            bad_install_args = parser.parse_args(
                ["install", "--ipa", str(bad_ipa), "--udid", "00008110-00123456789ABCDE"]
            )
            expect_error(lambda: asyncio.run(cli.cmd_install(bad_install_args)), ".ipa")

            # pair refuses UDID mismatch
            mismatch_args = parser.parse_args(["pair", "--udid", "00008110-FFFFFFFFFFFFFFFF"])
            expect_error(lambda: asyncio.run(cli.cmd_pair(mismatch_args)), "does not match")


def main() -> int:
    test_validation()
    test_pairing_io_and_sanitization()
    test_venv_and_usbmuxd()
    test_connection_mode_rules()
    test_subcommands_with_mocked_pymobiledevice3()
    print("device cli selftest: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
