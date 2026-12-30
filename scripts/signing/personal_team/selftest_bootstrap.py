#!/usr/bin/env python3
"""Offline Personal Team bootstrap checks. No Apple account or physical device is used."""
import argparse
import asyncio
import os
from pathlib import Path
import plistlib
import ssl
import stat
import sys
import tempfile
import types
from unittest.mock import MagicMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from personal_team import anisette_v3, cli, gsa, ipa
from personal_team.anisette import AnisetteError
from personal_team.anisette_v3 import server_base
from personal_team.bootstrap import BootstrapError


def offline_checks():
    from unittest import TestCase

    check = TestCase()
    base = "https://anisette.example.org/prefix"
    check.assertEqual(server_base(base + "/"), base)
    for url in ("http://anisette.example.org", "https://example.invalid", base + "?q",
                base + "#frag", "https://name@example.org", "https://example.org:bogus"):
        with check.assertRaises(AnisetteError):
            server_base(url)

    team = {"teamId": "ABCD123456", "status": "active", "type": "Individual",
            "memberships": [{"name": "Free"}]}
    other = dict(team, teamId="BBBB123456")
    paid = dict(other, memberships=[{"name": "Apple Developer Program"}])
    check.assertEqual(cli.personal_team([team, paid], None), team["teamId"])
    check.assertEqual(cli.personal_team([team, other], other["teamId"]), other["teamId"])
    for teams in ([], [paid], [team, other], [dict(team, status="expired")]):
        with check.assertRaises(BootstrapError):
            cli.personal_team(teams, None)

    setup = {"team": team["teamId"], "udid": "12345678-0123456789ABCDEF"}
    services = Mock()
    full = {str(i): {"SignerIdentity": "Apple Development: Example"} for i in range(2)}
    with check.assertRaisesRegex(BootstrapError, "slots"):
        cli.prepare(services, setup, full, [])
    check.assertEqual(services.mock_calls, [])

    # The second registration must fail before a development identity is requested.
    services.list_devices.return_value = [{"deviceId": "DEVICE", "deviceNumber": setup["udid"]}]
    services.list_app_ids.return_value = []
    services.add_app_id.side_effect = [
        {"appIdId": "APP", "identifier": next(iter(cli.PRODUCTS.values())) + ".abcd123456"},
        {"appIdId": "WRONG", "identifier": "wrong"},
    ]
    products = [{"name": name, "info": {}} for name in cli.PRODUCTS]
    with patch.object(cli, "new_identity") as identity:
        with check.assertRaisesRegex(BootstrapError, "App ID"):
            cli.prepare(services, setup, {}, products)
        identity.assert_not_called()
    services.add_device.assert_not_called()
    check.assertEqual(services.add_app_id.call_count, 2)

    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "export"
        cli.write_new(path, b"original")
        check.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        alias = path.with_suffix(".alias")
        alias.symlink_to(path)
        for target in (path, alias):
            with check.assertRaises(FileExistsError):
                cli.write_new(target, b"replacement")
        check.assertEqual(path.read_bytes(), b"original")

    # Apple SSL context keeps strict TLS verification and hostname checks enabled.
    ctx = ipa.apple_ssl_context([])
    check.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
    check.assertTrue(ctx.check_hostname)

    # AnisetteV3 passes ssl_context ONLY for gsa.apple.com requests.
    seen_calls = []

    class FakeSocket:
        def __init__(self, messages):
            self._messages = iter(messages)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def recv(self, timeout=None):
            return next(self._messages)

        def send(self, data):
            pass

    def fake_send(url, headers, data, *, ssl_context=None):
        seen_calls.append((url, ssl_context))
        if url.endswith("/v3/client_info"):
            return b'{"client_info":"<macOS;14>","user_agent":"test"}'
        if url == anisette_v3.LOOKUP:
            return plistlib.dumps({"urls": {
                "midStartProvisioning": "https://gsa.apple.com/start",
                "midFinishProvisioning": "https://gsa.apple.com/finish",
            }})
        if url.endswith("/start"):
            return plistlib.dumps({"Response": {"Status": {"ec": 0}, "spim": "c3BpbQ=="}})
        if url.endswith("/finish"):
            return plistlib.dumps({"Response": {"Status": {"ec": 0}, "ptm": "cHRt", "tk": "dGs="}})
        if url.endswith("/v3/get_headers"):
            return b'{"X-Apple-I-MD":"md","X-Apple-I-MD-M":"mdm","X-Apple-I-MD-RINFO":"17106176"}'
        raise AssertionError(url)

    messages = [
        '{"result":"GiveIdentifier"}',
        '{"result":"GiveStartProvisioningData"}',
        '{"result":"GiveEndProvisioningData","cpim":"Y3BpbQ=="}',
        '{"result":"ProvisioningSuccess","adi_pb":"YWRp"}',
    ]
    provider = anisette_v3.AnisetteV3(
        base, send=fake_send, connect=lambda _url: FakeSocket(messages), ssl_context=ctx
    )
    provider.headers()
    for url, passed_ctx in seen_calls:
        if url.startswith("https://gsa.apple.com/"):
            check.assertIs(passed_ctx, ctx)
        else:
            check.assertIsNone(passed_ctx)

    # GrandSlamClient passes ssl_context to default transports only for gsa.apple.com.
    gsa_calls = []
    with patch.object(gsa, "_default_transport", side_effect=lambda u, b, h, t, ssl_context=None: (gsa_calls.append((u, ssl_context)), (200, b""))[1]), \
         patch.object(gsa, "_default_get_transport", side_effect=lambda u, h, t, ssl_context=None: (gsa_calls.append((u, ssl_context)), (200, b""))[1]):
        client = gsa.GrandSlamClient({}, url="https://gsa.apple.com/grandslam/GsService2",
                                     trusted_device_url="https://example.org/td",
                                     validate_url="https://gsa.apple.com/grandslam/GsService2/validate",
                                     ssl_context=ctx)
        client._transport(client.url, b"", {}, 1.0)
        client._get_transport(client.trusted_device_url, {}, 1.0)
        client._get_transport(client.validate_url, {}, 1.0)
    check.assertEqual(gsa_calls, [
        ("https://gsa.apple.com/grandslam/GsService2", ctx),
        ("https://example.org/td", None),
        ("https://gsa.apple.com/grandslam/GsService2/validate", ctx),
    ])

    # Provisioning Wait loop stops after MAX_WAIT_MESSAGES.
    too_many_waits = ['{"result":"Wait"}'] * (anisette_v3.MAX_WAIT_MESSAGES + 1)
    with check.assertRaisesRegex(AnisetteError, "wait limit"):
        anisette_v3.AnisetteV3(
            base, send=fake_send, connect=lambda _url: FakeSocket(too_many_waits), ssl_context=ctx
        )

    # Provisioning message size limit is enforced.
    oversized = ["x" * (anisette_v3.MAX_RESPONSE_BYTES + 1)]
    with check.assertRaisesRegex(AnisetteError, "size limit"):
        anisette_v3.AnisetteV3(
            base, send=fake_send, connect=lambda _url: FakeSocket(oversized), ssl_context=ctx
        )

    # _send enforces MAX_RESPONSE_BYTES.
    class FakeResponse:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self, n=-1): return b"a" * (anisette_v3.MAX_RESPONSE_BYTES + 1)
    with patch.object(anisette_v3._NO_REDIRECT_OPENER, "open", return_value=FakeResponse()):
        with check.assertRaisesRegex(AnisetteError, "size limit"):
            anisette_v3._send(base + "/v3/client_info", {}, None)

    # _is_gsa_url accepts any *.apple.com HTTPS host and rejects non-Apple/non-HTTPS URLs.
    check.assertTrue(anisette_v3._is_gsa_url("https://gsa.apple.com/grandslam/GsService2/lookup"))
    check.assertTrue(anisette_v3._is_gsa_url("https://gsa-ws.apple.com/grandslam/GsService2"))
    check.assertTrue(anisette_v3._is_gsa_url("https://sub.apple.com/grandslam/GsService2"))
    check.assertFalse(anisette_v3._is_gsa_url("http://gsa.apple.com/grandslam/GsService2/lookup"))
    check.assertFalse(anisette_v3._is_gsa_url("https://evil.example.org/apple.com"))
    check.assertFalse(anisette_v3._is_gsa_url("https://evilapple.com/grandslam/GsService2"))

    # Windows client_info is passed verbatim without X-Apple-Client-App-Name.
    win_info = "<PC> <Windows;6.2(0,0);9200> <com.apple.AuthKitWin/1 (com.apple.iCloud/7.21)>"
    win_headers = {}

    def fake_send_win(url, headers, data, *, ssl_context=None):
        if url.endswith("/v3/client_info"):
            return f'{{"client_info":"{win_info}","user_agent":"test-win"}}'.encode()
        if url == anisette_v3.LOOKUP:
            win_headers.update(headers)
            return plistlib.dumps({"urls": {
                "midStartProvisioning": "https://gsa-ws.apple.com/start",
                "midFinishProvisioning": "https://gsa-ws.apple.com/finish",
            }})
        if url.endswith("/start"):
            check.assertIs(ssl_context, ctx)
            return plistlib.dumps({"Response": {"Status": {"ec": 0}, "spim": "c3BpbQ=="}})
        if url.endswith("/finish"):
            check.assertIs(ssl_context, ctx)
            return plistlib.dumps({"Response": {"Status": {"ec": 0}, "ptm": "cHRt", "tk": "dGs="}})
        raise AssertionError(url)

    win_provider = anisette_v3.AnisetteV3(
        base, send=fake_send_win, connect=lambda _url: FakeSocket(messages), ssl_context=ctx
    )
    check.assertEqual(win_headers["X-Mme-Client-Info"], win_info)
    check.assertNotIn("X-Apple-Client-App-Name", win_headers)
    win_common = win_provider._common()
    check.assertEqual(win_common["X-Mme-Client-Info"], win_info)
    check.assertNotIn("X-Apple-Client-App-Name", win_common)

    # macOS client_info keeps <Mac OS X; normalization and X-Apple-Client-App-Name: Xcode.
    mac_common = provider._common()
    check.assertEqual(mac_common["X-Mme-Client-Info"], "<Mac OS X;14>")
    check.assertEqual(mac_common["X-Apple-Client-App-Name"], "Xcode")

    # Wireless --host / --pairing mutual validation and pairing file safety checks.
    check.assertIsNone(cli.validate_wireless_args(None, None))
    with check.assertRaises(BootstrapError):
        cli.validate_wireless_args("192.0.2.10", None)
    with check.assertRaises(BootstrapError):
        cli.validate_wireless_args(None, Path("device.mobiledevicepairing"))
    check.assertEqual(
        cli.validate_wireless_args("192.0.2.10", Path("device.mobiledevicepairing")),
        ("192.0.2.10", Path("device.mobiledevicepairing")),
    )
    with tempfile.TemporaryDirectory() as folder:
        valid_pair = Path(folder) / "device.mobiledevicepairing"
        cli.write_new(valid_pair, plistlib.dumps({k: b"v" for k in cli.PAIRING_FIELDS}))
        loaded = cli.load_pairing_record(valid_pair)
        check.assertEqual(set(loaded.keys()), set(cli.PAIRING_FIELDS))

        symlink_pair = Path(folder) / "link.mobiledevicepairing"
        symlink_pair.symlink_to(valid_pair)
        with check.assertRaisesRegex(BootstrapError, "symbolic link"):
            cli.load_pairing_record(symlink_pair)

        loose_pair = Path(folder) / "loose.mobiledevicepairing"
        loose_pair.write_bytes(plistlib.dumps({k: b"v" for k in cli.PAIRING_FIELDS}))
        os.chmod(loose_pair, 0o644)
        if os.name != "nt":
            with check.assertRaisesRegex(BootstrapError, "600"):
                cli.load_pairing_record(loose_pair)

        incomplete_pair = Path(folder) / "incomplete.mobiledevicepairing"
        cli.write_new(incomplete_pair, plistlib.dumps({"HostID": "only-one"}))
        with check.assertRaisesRegex(BootstrapError, "missing required"):
            cli.load_pairing_record(incomplete_pair)

        oversized_pair = Path(folder) / "oversized.mobiledevicepairing"
        cli.write_new(oversized_pair, b"A" * (cli.MAX_PAIRING_BYTES + 1))
        with check.assertRaisesRegex(BootstrapError, "size limit"):
            cli.load_pairing_record(oversized_pair)

        # Wireless bootstrap end-to-end checks with mocked create_using_tcp.
        extra_pair = {k: b"v" for k in cli.PAIRING_FIELDS}
        extra_pair["DeviceCertificate"] = b"expected-device-der"
        extra_pair["RootPrivateKey"] = b"must-not-be-assigned"
        cli.write_new(Path(folder) / "wireless.mobiledevicepairing", plistlib.dumps(extra_pair))
        wireless_pair_path = Path(folder) / "wireless.mobiledevicepairing"

        def _make_ssl_socket(der: bytes):
            sock = MagicMock(spec=ssl.SSLSocket)
            sock.getpeercert.return_value = der
            return sock

        class FakeTcpDevice:
            def __init__(self, udid, version="18.2", valid=True, sock=None):
                self.udid = udid
                self.product_version = version
                self.pair_record = None
                self._valid = valid
                self.service = types.SimpleNamespace(socket=sock)

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def validate_pairing(self):
                return self._valid

            async def get_value(self, domain, key):
                return True

            async def set_value(self, value, domain, key):
                raise AssertionError("set_value should not be called when already enabled")

        class FakeProxy:
            def __init__(self, device):
                self.device = device

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def get_apps(self, **kwargs):
                if "bundle_identifiers" in kwargs:
                    bid = kwargs["bundle_identifiers"][0]
                    return {bid: {"CFBundleIdentifier": bid, "CFBundleVersion": "1"}}
                return {}

            async def install_from_local(self, asset):
                pass

        async def _run_wireless(device):
            tcp_calls = []
            lockdown_mod = types.ModuleType("pymobiledevice3.lockdown")
            inst_mod = types.ModuleType("pymobiledevice3.services.installation_proxy")
            pmd_mod = types.ModuleType("pymobiledevice3")
            svc_mod = types.ModuleType("pymobiledevice3.services")

            async def fake_create_tcp(**kwargs):
                tcp_calls.append(kwargs)
                return device

            lockdown_mod.create_using_tcp = fake_create_tcp
            lockdown_mod.create_using_usbmux = Mock(side_effect=AssertionError("USB must not be used"))
            inst_mod.InstallationProxyService = FakeProxy

            out_dir = Path(folder) / f"out-{len(tcp_calls)}-{id(device)}"
            args = argparse.Namespace(
                udid=setup["udid"],
                anisette=base,
                assets=Path(folder),
                output=out_dir,
                rcodesign="rcodesign",
                team_id=team["teamId"],
                host="192.0.2.10",
                pairing=wireless_pair_path,
            )
            fake_services = Mock()
            fake_services.list_teams.return_value = [team]
            fake_products = [{"name": n, "info": {"CFBundleVersion": "1"}} for n in cli.PRODUCTS]
            with patch.dict(sys.modules, {
                "pymobiledevice3": pmd_mod,
                "pymobiledevice3.lockdown": lockdown_mod,
                "pymobiledevice3.services": svc_mod,
                "pymobiledevice3.services.installation_proxy": inst_mod,
            }), patch.object(cli.shutil, "which", return_value="/usr/bin/fake"), \
                patch.object(cli, "read_product", side_effect=fake_products), \
                patch("builtins.input", return_value="user@example.org"), \
                patch.object(cli.getpass, "getpass", return_value="passphrase"), \
                patch.object(cli, "apple_roots", return_value=[]), \
                patch.object(cli, "apple_ssl_context", return_value=ctx), \
                patch.object(cli, "request_services", return_value=fake_services), \
                patch.object(cli, "prepare", side_effect=lambda s, st, i, p: [
                    a.update({
                        "identifier": f"{cli.PRODUCTS[a['name']]}.{team['teamId'].lower()}",
                        "info": plistlib.dumps(a["info"]),
                    }) for a in p
                ] and st.update({"privateKey": b"k", "certificate": b"c", "apps": p})), \
                patch.object(cli, "sign_product", return_value=Path(folder) / "signed.ipa"), \
                patch.object(cli, "seal", return_value=b"sealed"):
                await cli.bootstrap(args)
            return tcp_calls

        # Happy path: no pair_record in create_using_tcp kwargs, autopair=False, sanitized 5 fields assigned.
        ok_device = FakeTcpDevice(setup["udid"], "18.2", True, _make_ssl_socket(b"expected-device-der"))
        calls = asyncio.run(_run_wireless(ok_device))
        check.assertEqual(calls, [{"hostname": "192.0.2.10", "autopair": False}])
        check.assertEqual(set(ok_device.pair_record.keys()), set(cli.PAIRING_FIELDS))
        check.assertNotIn("RootPrivateKey", ok_device.pair_record)

        # UDID mismatch raises BootstrapError.
        with check.assertRaisesRegex(BootstrapError, "UDID"):
            asyncio.run(_run_wireless(FakeTcpDevice("FFFFFFFF-FFFFFFFFFFFFFFFF", "18.2", True, _make_ssl_socket(b"expected-device-der"))))

        # iOS < 7.0 raises BootstrapError.
        with check.assertRaisesRegex(BootstrapError, "iOS < 7.0"):
            asyncio.run(_run_wireless(FakeTcpDevice(setup["udid"], "6.1", True, _make_ssl_socket(b"expected-device-der"))))

        # validate_pairing() returning False raises BootstrapError.
        with check.assertRaisesRegex(BootstrapError, "rejected"):
            asyncio.run(_run_wireless(FakeTcpDevice(setup["udid"], "18.2", False, _make_ssl_socket(b"expected-device-der"))))

        # Missing TLS socket raises BootstrapError.
        with check.assertRaisesRegex(BootstrapError, "TLS-wrapped"):
            asyncio.run(_run_wireless(FakeTcpDevice(setup["udid"], "18.2", True, None)))

        # Peer TLS cert mismatch raises BootstrapError.
        with check.assertRaisesRegex(BootstrapError, "certificate does not match"):
            asyncio.run(_run_wireless(FakeTcpDevice(setup["udid"], "18.2", True, _make_ssl_socket(b"wrong-der"))))

        # Reconnect and service connection guards.
        raw_req_called = []
        closed_conns = []
        closed_devices = []

        class GuardedFakeDevice(FakeTcpDevice):
            def __init__(self, udid, sock):
                super().__init__(udid, "18.2", True, sock)
                self.paired = True
                self.raise_on_validate = False
                self.next_service_sock = sock

            async def validate_pairing(self):
                if self.raise_on_validate:
                    raise RuntimeError("boom")
                return self._valid

            async def close(self):
                closed_devices.append(True)

            async def _request(self, request, options=None, verify_request=True):
                raw_req_called.append(request)
                return {"ok": True}

            async def create_service_connection(self, port, ssl_context=None, strip_ssl=False):
                sock = self.next_service_sock

                class FakeConn:
                    def __init__(self, s):
                        self.socket = s

                    async def close(self):
                        closed_conns.append(True)

                return FakeConn(sock)

        guarded = GuardedFakeDevice(setup["udid"], _make_ssl_socket(b"expected-device-der"))
        asyncio.run(cli._establish_wireless_pairing(guarded, extra_pair, setup["udid"]))

        # 1. ValidatePair via _request is refused and never reaches underlying _request.
        with check.assertRaisesRegex(BootstrapError, "ValidatePair"):
            asyncio.run(guarded._request("ValidatePair", {"PairRecord": extra_pair}))
        check.assertEqual(raw_req_called, [])
        check.assertEqual(asyncio.run(guarded._request("GetValue")), {"ok": True})
        check.assertEqual(raw_req_called, ["GetValue"])

        # 2. Calling validate_pairing() again re-runs TLS cert check and rejects attacker cert,
        #    resets device.paired=False, and closes the connection.
        guarded.paired = True
        guarded.service.socket = _make_ssl_socket(b"attacker-der")
        with check.assertRaisesRegex(BootstrapError, "certificate does not match"):
            asyncio.run(guarded.validate_pairing())
        check.assertFalse(guarded.paired)
        check.assertEqual(len(closed_devices), 1)

        # 2b. raw validate_pairing() returning False resets paired, closes device, raises BootstrapError.
        guarded.paired = True
        guarded.service.socket = _make_ssl_socket(b"expected-device-der")
        guarded._valid = False
        with check.assertRaisesRegex(BootstrapError, "rejected"):
            asyncio.run(guarded.validate_pairing())
        check.assertFalse(guarded.paired)
        check.assertEqual(len(closed_devices), 2)
        guarded._valid = True

        # 2c. raw validate_pairing() raising resets paired, closes device, wraps in BootstrapError.
        guarded.paired = True
        guarded.raise_on_validate = True
        with check.assertRaisesRegex(BootstrapError, "wireless pairing validation failed"):
            asyncio.run(guarded.validate_pairing())
        check.assertFalse(guarded.paired)
        check.assertEqual(len(closed_devices), 3)
        guarded.raise_on_validate = False

        # 3. create_service_connection() verifies peer cert and closes + raises on mismatch.
        guarded.next_service_sock = _make_ssl_socket(b"expected-device-der")
        conn_ok = asyncio.run(guarded.create_service_connection(1234, ssl_context=ctx))
        check.assertIsNotNone(conn_ok)
        check.assertEqual(closed_conns, [])

        guarded.next_service_sock = _make_ssl_socket(b"attacker-der")
        with check.assertRaisesRegex(BootstrapError, "certificate does not match"):
            asyncio.run(guarded.create_service_connection(1234, ssl_context=ctx))
        check.assertEqual(closed_conns, [True])

        # 4. bootstrap() must propagate BootstrapError (e.g. cert mismatch) instead of swallowing it.
        class CertFailOnWifiDevice(FakeTcpDevice):
            async def get_value(self, domain, key):
                raise BootstrapError("Wireless lockdown peer certificate does not match pairing record")

        with check.assertRaisesRegex(BootstrapError, "certificate does not match"):
            asyncio.run(_run_wireless(CertFailOnWifiDevice(setup["udid"], "18.2", True, _make_ssl_socket(b"expected-device-der"))))

    print("Personal Team selection, slot limits, registration order, TLS scoping, Windows CoreADI, wireless validation, bounds and private export checks passed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, help="Also test full signing with the two unsigned release IPAs")
    parser.add_argument("--fixtures", type=Path)
    parser.add_argument("--rcodesign", default="rcodesign")
    args = parser.parse_args()
    if args.fixtures and not args.assets:
        parser.error("--fixtures requires --assets")
    os.umask(0o077)
    offline_checks()
    if not args.assets:
        return

    # Only this mode requires the signing and USB dependencies.
    from personal_team.bootstrap_fixture import sign_and_export
    if args.fixtures:
        args.fixtures.mkdir(mode=0o700)
        sign_and_export(args.assets, args.fixtures, args.rcodesign)
    else:
        with tempfile.TemporaryDirectory() as folder:
            sign_and_export(args.assets, Path(folder), args.rcodesign)


if __name__ == "__main__":
    main()
