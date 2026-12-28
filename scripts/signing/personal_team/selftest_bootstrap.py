#!/usr/bin/env python3
"""Offline Personal Team bootstrap checks. No Apple account or physical device is used."""
import argparse
import os
from pathlib import Path
import plistlib
import ssl
import stat
import sys
import tempfile
from unittest.mock import Mock, patch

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

    print("Personal Team selection, slot limits, registration order, TLS scoping, bounds and private export checks passed")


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
