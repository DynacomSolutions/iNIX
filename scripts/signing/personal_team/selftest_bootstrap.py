#!/usr/bin/env python3
"""Offline USB bootstrap, real Mach-O signing and cross-language test data.

Supply --assets from build_companion_ipas.py. All keys and certificates are
generated locally for this run. No Apple account or USB device is used.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
from contextlib import ExitStack, nullcontext
import datetime as dt
import hashlib
import hmac
import json
import os
from pathlib import Path
import plistlib
import secrets
import stat
import sys
import tempfile
from unittest.mock import patch
from zipfile import ZipFile

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.serialization import pkcs7

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from personal_team import cli, devservices, gsa, ipa
from personal_team.anisette import AnisetteError
from personal_team.anisette_v3 import AnisetteV3, LOOKUP, server_base
from personal_team.bootstrap import BootstrapError
from personal_team.gsa import SRP6aClient, XCODE_AUTH_APP_NAME, derive_s2k_password

TEAM = "A123BC456D"
UDID = "12345678-0123456789ABCDEF"
BASE = "https://anisette.example.org/prefix"
TEAM_INFO = {"teamId": TEAM, "status": "active", "type": "Individual", "memberships": [{"name": "Free"}]}
UTC = dt.timezone.utc
DER = serialization.Encoding.DER


def key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


class DeveloperFixture:
    """Only the test caller trusts the ephemeral CA, never a production install."""

    def __init__(self):
        self.now = dt.datetime.now(UTC).replace(microsecond=0)
        self.ca_key, self.profile_key = key(), key()
        self.ca = self.issue(self.ca_key.public_key(), "Fixture root", ca=True)
        self.profile_cert = self.issue(self.profile_key.public_key(), "Apple iPhone OS Provisioning Profile Signing")
        self.ids = {}
        self.actions = []
        self.certificate = None

    def issue(self, public, name, ca=False):
        subject = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, name),
                             x509.NameAttribute(x509.NameOID.ORGANIZATIONAL_UNIT_NAME, TEAM)])
        return (x509.CertificateBuilder().subject_name(subject).issuer_name(subject if ca else self.ca.subject)
                .public_key(public).serial_number(x509.random_serial_number())
                .not_valid_before(self.now - dt.timedelta(days=1)).not_valid_after(self.now + dt.timedelta(days=30))
                .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
                .sign(self.ca_key, hashes.SHA256()))

    def profile(self, identifier, renewed=False, **changes):
        initial = self.now.replace(tzinfo=None) - dt.timedelta(days=0 if renewed else 6, minutes=1)
        fields = {
            "UUID": "after" if renewed else "before", "TeamIdentifier": [TEAM],
            "CreationDate": initial, "ExpirationDate": initial + dt.timedelta(days=7),
            "ProvisionedDevices": [UDID], "DeveloperCertificates": [self.certificate],
            "Entitlements": {"application-identifier": TEAM + "." + identifier,
                             "com.apple.developer.team-identifier": TEAM, "get-task-allow": True,
                             "keychain-access-groups": [TEAM + ".*"]},
            **changes,
        }
        return (pkcs7.PKCS7SignatureBuilder().set_data(plistlib.dumps(fields))
                .add_signer(self.profile_cert, self.profile_key, hashes.SHA256())
                .sign(DER, [pkcs7.PKCS7Options.Binary]))

    def transport(self, url, body, headers, _timeout):
        assert url.startswith("https://developerservices2.apple.com/services/QH65B2/")
        assert headers["X-Apple-I-Identity-Id"] == "fixture-account"
        assert headers["X-Apple-GS-Token"] == "fixture-token"
        assert headers["X-Apple-I-MD"] == "fixture-otp"
        request = plistlib.loads(body)
        action = url.rsplit("/", 1)[1].split(".")[0]
        self.actions.append(action)
        if action != "listTeams":
            assert request["teamId"] == TEAM and request["DTDK_Platform"] == "ios"
        if action == "listTeams":
            result = {"teams": [TEAM_INFO]}
        elif action == "listDevices":
            result = {"devices": []}
        elif action == "addDevice":
            assert request["deviceNumber"] == UDID
            result = {"device": {"deviceNumber": UDID, "deviceId": "test-phone"}}
        elif action == "submitDevelopmentCSR":
            csr = x509.load_pem_x509_csr(request["csrContent"].encode())
            assert csr.is_signature_valid
            self.certificate = self.issue(csr.public_key(), "Apple Development: Test").public_bytes(DER)
            result = {"certRequest": {"certContent": self.certificate}}
        elif action == "listAppIds":
            result = {"appIds": []}
        elif action == "addAppId":
            self.ids[request["name"]] = request["identifier"]
            result = {"appId": {"appIdId": request["name"], "identifier": request["identifier"]}}
        elif action == "downloadTeamProvisioningProfile":
            assert request["deviceIds"] == ["test-phone"]
            profile = self.profile(self.ids[request["appIdId"]])
            result = {"provisioningProfile": {"encodedProfile": profile}}
        else:
            raise AssertionError(action)
        return 200, plistlib.dumps({"resultCode": 0, **result})


class Device:
    udid = UDID
    pair_record = {"HostID": "fixture", "SystemBUID": "fixture-system", "DeviceCertificate": b"test peer",
                   "HostPrivateKey": b"test key", "HostCertificate": b"test host", "RootPrivateKey": b"exclude",
                   "EscrowBag": b"exclude"}

    def __init__(self):
        self.installed = {}
        self.enabled = False

    async def connect(self, *, serial, connection_type):
        assert serial == self.udid and connection_type == "USB"
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    async def set_value(self, value, domain, name):
        assert value is True and domain == "com.apple.mobile.wireless_lockdown" and name == "EnableWifiConnections"
        self.enabled = True

    async def get_apps(self, **kwargs):
        assert kwargs == {"application_type": "User"} or kwargs["bundle_identifiers"][0] in self.installed
        return self.installed

    async def install_from_local(self, path):
        assert self.enabled
        name = Path(path).stem
        root = f"Payload/{name}.app/"
        with ZipFile(path) as archive:
            assert archive.testzip() is None
            assert set(archive.namelist()) == {root + k for k in
                                               (name, "Info.plist", "embedded.mobileprovision", "_CodeSignature/CodeResources")}
            assert archive.getinfo(root + name).external_attr >> 16 & stat.S_IXUSR
            info = plistlib.loads(archive.read(root + "Info.plist"))
            identifier = info["CFBundleIdentifier"]
            assert identifier == ipa.PRODUCTS[name] + "." + TEAM.lower()
            self.installed[identifier] = info


def unseal(data, passphrase):
    assert data[:8] == cli.MAGIC
    derived = hashlib.pbkdf2_hmac("sha256", passphrase.encode(), data[8:24], cli.KDF_ITERATIONS)
    return plistlib.loads(AESGCM(derived).decrypt(data[24:36], data[36:], data[:8]))


def auth_fixture(protocol, challenge, password):
    """Use the Phase 1 implementation to check the Swift client's key derivation,
    SRP proof, transcript, CBC login and GCM app-token handling together.
    """
    username = "example@example.org"
    private = os.urandom(32)
    client = SRP6aClient(username, a_priv=int.from_bytes(private, "big"))
    salt, server, sk = os.urandom(16), os.urandom(255), os.urandom(32)
    passkey = derive_s2k_password(password, salt, 100, protocol)
    proof, key_material = client.process_challenge(passkey, salt, server)
    login = {"status-code": 409 if challenge else 200, "adsid": "fixture-account", "GsIdmsToken": "fixture-idms",
             "c": b"test-cookie", "sk": sk}
    padder = padding.PKCS7(128).padder()
    padded = padder.update(plistlib.dumps(login)) + padder.finalize()
    aes_key = hmac.digest(key_material, b"extra data key:", "sha256")
    iv = hmac.digest(key_material, b"extra data iv:", "sha256")[:16]
    cipher = Cipher(algorithms.AES(aes_key), modes.CBC(iv)).encryptor()
    spd = cipher.update(padded) + cipher.finalize()
    sc = os.urandom(8)
    transcript = b"s2k,s2k_fo||" + protocol.encode() + b"|"
    for data in (spd, sc):
        transcript += len(data).to_bytes(4, "little") + data + b"|"
    mac_key = hmac.digest(key_material, b"HMAC key:", "sha256")
    np = hmac.digest(mac_key, hashlib.sha256(transcript).digest(), "sha256")
    expires = int((dt.datetime.now(UTC) + dt.timedelta(hours=1)).timestamp() * 1000)
    tokens = {"t": {XCODE_AUTH_APP_NAME: {"token": "fixture-token", "expiry": expires}}}
    nonce = os.urandom(16)
    et = b"XYZ" + nonce + AESGCM(sk).encrypt(nonce, plistlib.dumps(tokens), b"XYZ")
    return {"account": username, "password": password, "secret": private, "A": client.public_a_bytes(),
            "proof": proof, "checksum": hmac.digest(sk, ("apptokensfixture-account" + XCODE_AUTH_APP_NAME).encode(), "sha256"),
            "init": {"i": 100, "sp": protocol, "s": salt, "B": server, "c": "cookie"},
            "complete": {"M2": client.M2, "spd": spd, "sc": sc, "np": np}, "apptokens": {"et": et}}


class Authentication:
    """Substitute only the wire I/O, prompts and SRP randomness."""

    def __init__(self):
        self.password = secrets.token_urlsafe()
        self.challenge = auth_fixture("s2k", True, self.password)
        self.login = auth_fixture("s2k_fo", False, self.password)
        self.current = self.challenge
        self.actions = []
        self.endpoints = {key: "https://gsa.apple.com/" + key for key in
                          ("midStartProvisioning", "midFinishProvisioning", "trustedDeviceSecondaryAuth",
                           "validateCode", "gsService")}
        self.events = iter([{"result": "GiveIdentifier"}, {"result": "Wait"},
                            {"result": "GiveStartProvisioningData"},
                            {"result": "GiveEndProvisioningData", "cpim": "request"},
                            {"result": "ProvisioningSuccess", "adi_pb": "YWRp"}])
        self.identifier = None

    def provider(self, base):
        return AnisetteV3(base, send=self.http, connect=self.connect)

    def connect(self, url):
        assert url == "wss://anisette.example.org/prefix/v3/provisioning_session"
        return nullcontext(self)

    def recv(self, timeout):
        assert timeout > 0
        return json.dumps(next(self.events))

    def send(self, message):
        data = json.loads(message)
        if "identifier" in data:
            self.identifier = data["identifier"]
            assert len(base64.b64decode(self.identifier)) == 16
        else:
            assert data in ({"spim": "start"}, {"ptm": "end", "tk": "ticket"})

    def http(self, url, headers, data):
        if url == BASE + "/v3/client_info":
            assert not data and not headers
            return json.dumps({"user_agent": "test", "client_info": "<macOS;test>"}).encode()
        if url == BASE + "/v3/get_headers":
            assert headers == {"Content-Type": "application/json"}
            assert json.loads(data) == {"identifier": self.identifier, "adi_pb": "YWRp"}
            return json.dumps({"X-Apple-I-MD": "fixture-otp", "X-Apple-I-MD-M": "fixture-machine",
                               "X-Apple-I-MD-RINFO": "123", "Authorization": "untrusted"}).encode()
        assert headers["X-Mme-Client-Info"] == "<Mac OS X;test>"
        if url == LOOKUP:
            return plistlib.dumps({"urls": self.endpoints})
        request = plistlib.loads(data)["Request"]
        if url == self.endpoints["midStartProvisioning"]:
            assert request == {}
            fields = {"spim": "start"}
        else:
            assert url == self.endpoints["midFinishProvisioning"] and request == {"cpim": "request"}
            fields = {"ptm": "end", "tk": "ticket"}
        return plistlib.dumps({"Response": fields})

    def post(self, url, data, headers, _timeout):
        assert url == self.endpoints["gsService"] and "Authorization" not in headers
        request = plistlib.loads(data)["Request"]
        assert request["cpd"]["X-Apple-I-MD"] == "fixture-otp"
        action = request["o"]
        self.actions.append(action)
        if action == "init":
            assert request["A2k"] == self.current["A"]
        elif action == "complete":
            assert request["M1"] == self.current["proof"]
        else:
            assert action == "apptokens" and request["checksum"] == self.current["checksum"]
        return 200, plistlib.dumps({"Response": {"Status": {"ec": 0}, **self.current[action]}})

    def get(self, url, headers, _timeout):
        assert headers["X-Apple-Identity-Token"] == base64.b64encode(b"fixture-account:fixture-idms").decode()
        assert "Authorization" not in headers
        if url == self.endpoints["trustedDeviceSecondaryAuth"]:
            self.actions.append("challenge")
            assert "security-code" not in headers
        else:
            assert url == self.endpoints["validateCode"] and headers["security-code"] == "123456"
            self.actions.append("verify")
            self.current = self.login
        return 200, plistlib.dumps({"ec": 0})

    def srp(self, name):
        assert name == self.current["account"]
        return SRP6aClient(name, a_priv=int.from_bytes(self.current["secret"], "big"))


def sign_and_export(assets, destination, rcodesign):
    apple, device, auth = DeveloperFixture(), Device(), Authentication()
    phrase = secrets.token_urlsafe()
    args = argparse.Namespace(assets=assets, output=destination / "export", udid=UDID, anisette=BASE,
                              rcodesign=rcodesign, team_id=None)
    with ExitStack() as overrides:
        overrides.enter_context(patch("pymobiledevice3.lockdown.create_using_usbmux", device.connect))
        overrides.enter_context(patch("pymobiledevice3.services.installation_proxy.InstallationProxyService",
                                      side_effect=lambda phone: phone))
        overrides.enter_context(patch.object(cli, "apple_roots", return_value=[apple.ca.public_bytes(DER)]))
        overrides.enter_context(patch.object(cli, "AnisetteV3", auth.provider))
        overrides.enter_context(patch.object(gsa, "SRP6aClient", auth.srp))
        overrides.enter_context(patch.object(gsa, "_default_transport", auth.post))
        overrides.enter_context(patch.object(gsa, "_default_get_transport", auth.get))
        overrides.enter_context(patch.object(devservices, "_default_transport", apple.transport))
        overrides.enter_context(patch("builtins.input", return_value=auth.login["account"]))
        overrides.enter_context(patch.object(cli.getpass, "getpass", side_effect=[phrase, phrase, auth.password, "123456"]))
        asyncio.run(cli.bootstrap(args))
    assert auth.actions == ["init", "complete", "challenge", "verify", "init", "complete", "apptokens"]
    assert set(device.installed) == set(apple.ids.values()) and len(device.installed) == 2
    assert apple.actions.count("submitDevelopmentCSR") == 1
    for path in (args.output, *args.output.iterdir()):
        assert path.stat().st_mode & 0o077 == 0
    pairing = (args.output / "device.mobiledevicepairing").read_bytes()
    assert {"RootPrivateKey", "EscrowBag"}.isdisjoint(plistlib.loads(pairing))
    encrypted = (args.output / "iNIX.inixsetup").read_bytes()
    setup = unseal(encrypted, phrase)
    assert setup["pairing"] == pairing and setup["privateKey"] not in encrypted
    assert auth.password.encode() not in plistlib.dumps(setup)
    assert setup["team"] == TEAM and setup["udid"] == UDID
    probe = next(app for app in setup["apps"] if app["name"] == "InixRefreshProbe")
    for invalid in (apple.profile(probe["identifier"], ProvisionedDevices=["wrong"]),
                    apple.profile(probe["identifier"], TeamIdentifier=["wrong"]),
                    apple.profile(probe["identifier"], DeveloperCertificates=[b"wrong"]),
                    apple.profile(probe["identifier"], ExpirationDate=apple.now.replace(tzinfo=None) + dt.timedelta(days=8))):
        try:
            ipa.verified_entitlements(destination, invalid, setup, probe["identifier"])
        except BootstrapError:
            continue
        raise AssertionError("unauthorised profile accepted")

    # Exercise the same format consumed by the Swift signing and installation tests.
    probe["profile"] = apple.profile(probe["identifier"], renewed=True)
    asset = ipa.sign_product(destination, rcodesign, setup, probe)
    with ZipFile(asset) as archive:
        root = "Payload/InixRefreshProbe.app/"
        result = {file: archive.read(root + file) for file in
                  ("InixRefreshProbe", "embedded.mobileprovision", "_CodeSignature/CodeResources")}
    result.update({"passphrase": phrase, "pin": hashlib.sha256(setup["roots"][0]).hexdigest(),
                   "challenge": auth.challenge, "login": auth.login,
                   "companion": apple.ids["InixCompanionApp"], "probe": probe["identifier"]})
    cli.write_new(destination / "fixture.plist", plistlib.dumps(result, fmt=plistlib.FMT_BINARY))
    print("PASS: both device apps signed and verified, USB install confirmed, private transfer verified")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, required=True)
    parser.add_argument("--fixtures", type=Path)
    parser.add_argument("--rcodesign", default="rcodesign")
    args = parser.parse_args()
    os.umask(0o077)
    if args.fixtures:
        args.fixtures.mkdir(mode=0o700)
        sign_and_export(args.assets, args.fixtures, args.rcodesign)
    else:
        with tempfile.TemporaryDirectory() as folder:
            sign_and_export(args.assets, Path(folder), args.rcodesign)


if __name__ == "__main__":
    main()
