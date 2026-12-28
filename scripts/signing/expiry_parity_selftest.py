#!/usr/bin/env python3 -I
"""Exercise the signing entry points on both sides of the same instant.

The fixture starts at the verified profile payload. Fresh CMS signing times,
certificates, signatures and key material are deliberately absent from this
byte comparison. The real CMS tests live in provisioning_inputs and selftest.
"""
import datetime as dt
import hashlib
import plistlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "bundle")]
import export_archive as export
import provisioning_inputs
import signlib as signing
from personal_team.refresh_engine import RefreshError, verify_provisioning_profile

BOUNDARY = dt.datetime(2042, 6, 7, 8, 9, 10, tzinfo=dt.timezone.utc)
TICK = dt.timedelta(microseconds=1)
CERT = b"offline test identity"
CERT_INFO = dict(sha1=hashlib.sha1(CERT).hexdigest().upper(), team="TEAM", cn="Test",
                 not_before=BOUNDARY - dt.timedelta(days=1), not_after=BOUNDARY + dt.timedelta(days=1))
APP = "com.example.app"


def profile():
    return dict(ExpirationDate=BOUNDARY.replace(tzinfo=None), TeamIdentifier=["TEAM"],
                Entitlements={"application-identifier": "TEAM." + APP, "get-task-allow": True}, Name="Test", UUID="TestUUID",
                DeveloperCertificates=[CERT], Platform=["iOS"], ProvisionedDevices=["test-device"])


class Expiry(unittest.TestCase):
    def test_profile(self):
        payload = plistlib.dumps(profile())
        with (tempfile.TemporaryDirectory() as tmp, patch.object(signing, "cert_info", return_value=CERT_INFO),
              patch.object(signing, "sh", side_effect=lambda argv, data: data)):
            source = Path(tmp) / "profile.mobileprovision"
            source.write_bytes(payload)
            with patch.object(signing, "decode_profile", side_effect=lambda path, root=None: plistlib.loads(Path(path).read_bytes())):
                installed = export.Profile(str(source), None)
                for delta, valid in ((-TICK, True), (dt.timedelta(), False), (TICK, False)):
                    with self.subTest(delta=delta):
                        now = BOUNDARY + delta
                        out = Path(tmp) / str(delta.total_seconds())
                        self.assertEqual(installed.covers(APP, "TEAM", "iOS", "App Development", now), valid)
                        if valid:
                            result = provisioning_inputs.build(str(source), CERT, str(out), now=now)
                            self.assertEqual(result["teamID"], "TEAM")
                            self.assertEqual((out / "profile.mobileprovision").read_bytes(), payload)
                            self.assertEqual(signing.validate(profile(), CERT, APP, {}, now)["team"], "TEAM")
                            verify_provisioning_profile(payload, now=now, allow_metadata_only=True, expected_bundle_id=APP)
                        else:
                            with self.assertRaisesRegex(signing.Reject, "expired"):
                                provisioning_inputs.build(str(source), CERT, str(out), now=now)
                            self.assertFalse(out.exists())
                            with self.assertRaisesRegex(signing.Reject, "expired"):
                                signing.validate(profile(), CERT, APP, {}, now)
                            with self.assertRaisesRegex(RefreshError, "ERR_PROFILE_EXPIRED"):
                                verify_provisioning_profile(payload, now=now, allow_metadata_only=True, expected_bundle_id=APP)

    def test_missing_expiry(self):
        incomplete = profile()
        del incomplete["ExpirationDate"]
        with (tempfile.TemporaryDirectory() as tmp,
              patch.object(signing, "decode_profile", return_value=incomplete),
              patch.object(signing, "cert_info", return_value=CERT_INFO),
              patch.object(signing, "sh", side_effect=lambda argv, data: data)):
            with self.assertRaisesRegex(signing.Reject, "ExpirationDate"):
                provisioning_inputs.build("profile", CERT, tmp, now=BOUNDARY)
            self.assertFalse(list(Path(tmp).iterdir()))
            with self.assertRaisesRegex(signing.Reject, "ExpirationDate"):
                signing.validate(incomplete, CERT, APP, {}, BOUNDARY)
            self.assertFalse(export.Profile("profile", None).covers(APP, "TEAM", "iOS", "App Development", BOUNDARY))

    def test_malformed_profiles(self):
        cases = (
            ("non-dict root", ["not", "a", "dict"], "dictionary"),
            ("missing TeamIdentifier", {k: v for k, v in profile().items() if k != "TeamIdentifier"}, "TeamIdentifier"),
            ("missing Name", {k: v for k, v in profile().items() if k != "Name"}, "Name"),
            ("non-date ExpirationDate", dict(profile(), ExpirationDate="2099-01-01"), "expired"),
        )
        with (tempfile.TemporaryDirectory() as tmp,
              patch.object(signing, "cert_info", return_value=CERT_INFO),
              patch.object(signing, "sh", side_effect=lambda argv, data: data)):
            for label, payload, pattern in cases:
                with self.subTest(case=label):
                    out = Path(tmp) / label.replace(" ", "_")
                    with patch.object(signing, "decode_profile", return_value=payload):
                        with self.assertRaisesRegex(signing.Reject, pattern):
                            provisioning_inputs.build("profile", CERT, str(out), now=BOUNDARY)
                    self.assertFalse(out.exists())

    def test_timezone_and_certificate_endpoints(self):
        local = BOUNDARY.astimezone(dt.timezone(dt.timedelta(hours=5, minutes=30)))
        for expiry in (BOUNDARY, local, BOUNDARY.replace(tzinfo=None)):
            with self.subTest(expiry=expiry):
                self.assertTrue(signing.profile_valid_at(expiry, local - TICK))
                self.assertFalse(signing.profile_valid_at(expiry, local))
                self.assertFalse(signing.profile_valid_at(expiry, local + TICK))
        # X.509 includes both endpoints, unlike a provisioning profile.
        start = BOUNDARY - dt.timedelta(days=1)
        identity = export.Identity.__new__(export.Identity)
        identity.has_key, identity.team, identity.cn = True, "TEAM", "Test"
        identity.info = dict(CERT_INFO, not_before=start, not_after=local)
        identity.sha1 = CERT_INFO["sha1"]
        for now, valid in ((start - TICK, False), (start, True), (BOUNDARY, True), (local + TICK, False)):
            self.assertEqual(identity.matches("Test", "TEAM", now), valid)


if __name__ == "__main__":
    unittest.main()
