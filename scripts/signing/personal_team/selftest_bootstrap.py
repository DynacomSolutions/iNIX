#!/usr/bin/env python3
"""Offline Personal Team bootstrap checks. No Apple account or physical device is used."""
import argparse
import os
from pathlib import Path
import stat
import sys
import tempfile
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from personal_team import cli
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
    print("Personal Team selection, slot limits, registration order and private export checks passed")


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
