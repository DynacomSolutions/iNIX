"""Sign only the two flat, arm64 application bundles produced by the manual build."""
from __future__ import annotations

import datetime as dt
import hashlib
import pathlib
import plistlib
import ssl
import stat
import struct
import subprocess
import urllib.request
import zipfile

from .bootstrap import BootstrapError

PRODUCTS = {"InixCompanionApp": "dev.dynacom.inix.companion", "InixRefreshProbe": "dev.dynacom.inix.probe"}

# Published by Apple at https://www.apple.com/certificateauthority/.
APPLE_ROOTS = {
    "appleca/AppleIncRootCertificate.cer": "b0b1730ecbc7ff4505142c49f1295e6eda6bcaed7e2c68c5be91b5a11001f024",
    "certificateauthority/AppleRootCA-G2.cer": "c2b9b042dd57830e7d117dac55ac8ae19407d38e41d88f3215bc3a890444a050",
    "certificateauthority/AppleRootCA-G3.cer": "63343abfb89a6a03ebb57e9b3f5fa7be7c4f5c756f3017b3a8c488c3653e9179",
}


def apple_roots() -> list[bytes]:
    roots = []
    for path, digest in APPLE_ROOTS.items():
        with urllib.request.urlopen("https://www.apple.com/" + path, timeout=30) as response:
            raw = response.read()
        if hashlib.sha256(raw).hexdigest() != digest:
            raise BootstrapError("Apple root fingerprint mismatch")
        roots.append(raw)
    return roots


def apple_ssl_context(roots: list[bytes]) -> ssl.SSLContext:
    """Build a verifying TLS context augmented with hash-checked Apple root certs."""
    context = ssl.create_default_context()
    for root in roots:
        context.load_verify_locations(cadata=root)
    return context


def unsigned_device_binary(data: bytes) -> None:
    """Accept only a thin unsigned arm64 executable built for an iOS device."""
    if len(data) < 32:
        raise BootstrapError("Truncated Mach-O header")
    magic, arch, _, kind, count, size = struct.unpack_from("<6I", data)
    end = 32 + size
    if (magic, arch, kind) != (0xfeedfacf, 0x0100000c, 2) or end > len(data):
        raise BootstrapError("Expected a thin arm64 executable")
    offset, ios = 32, False
    for _ in range(count):
        if offset + 8 > end:
            raise BootstrapError("Truncated Mach-O load command")
        cmd, length = struct.unpack_from("<II", data, offset)
        if length < 8 or length % 8 or offset + length > end or cmd == 0x1d:  # LC_CODE_SIGNATURE
            raise BootstrapError("Signed or malformed Mach-O")
        if cmd == 0x32:  # LC_BUILD_VERSION
            if ios or length < 24 or struct.unpack_from("<I", data, offset + 8)[0] != 2:
                raise BootstrapError("Expected one iOS device build command")
            ios = True
        offset += length
    if offset != end or not ios:
        raise BootstrapError("Expected an iOS device build")


APP_ICON_FILES = (
    "AppIcon60x60@2x.png",
    "AppIcon60x60@3x.png",
    "AppIcon76x76@2x~ipad.png",
)


def read_product(path: pathlib.Path, name: str) -> dict:
    """Never extract a caller-supplied archive to the filesystem."""
    prefix = f"Payload/{name}.app/"
    required = {prefix + "Info.plist", prefix + name}
    allowed_icons = {prefix + icon for icon in APP_ICON_FILES}
    with zipfile.ZipFile(path) as archive:
        entries = archive.infolist()
        file_names = [entry.filename for entry in entries if not entry.is_dir()]
        members = set(file_names)
        if len(file_names) != len(members):
            raise BootstrapError(f"Duplicate ZIP entries are not allowed in {name}")
        if not required.issubset(members) or not members.issubset(required | allowed_icons):
            raise BootstrapError(f"Expected the unsigned {name} release asset")
        for entry in entries:
            if stat.S_ISLNK(entry.external_attr >> 16):
                raise BootstrapError("Links are not allowed in a bootstrap IPA")
        info = plistlib.loads(archive.read(prefix + "Info.plist"))
        binary = archive.read(prefix + name)
        icons = {}
        for icon in APP_ICON_FILES:
            member = prefix + icon
            if member in members:
                data = archive.read(member)
                if not data.startswith(b"\x89PNG\r\n\x1a\n"):
                    raise BootstrapError(f"Invalid PNG icon {icon} in {name}")
                icons[icon] = data
    unsigned_device_binary(binary)
    if (info.get("CFBundleExecutable") != name or info.get("CFBundleIdentifier") != PRODUCTS[name]
            or info.get("CFBundlePackageType") != "APPL" or info.get("CFBundleSupportedPlatforms") != ["iPhoneOS"]):
        raise BootstrapError(f"Invalid arm64 application {name}")
    return {"name": name, "info": info, "executable": binary, "icons": icons}


def new_identity(services, team: str) -> tuple[bytes, bytes]:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "iNIX Companion")])
    csr = x509.CertificateSigningRequestBuilder().subject_name(subject).sign(key, hashes.SHA256())
    reply = services.submit_development_csr(team, csr.public_bytes(serialization.Encoding.PEM).decode("ascii"))
    cert = reply.get("certContent")
    if not isinstance(cert, bytes):
        raise BootstrapError("Developer Services did not return the development certificate")
    parsed = x509.load_der_x509_certificate(cert)
    units = parsed.subject.get_attributes_for_oid(x509.NameOID.ORGANIZATIONAL_UNIT_NAME)
    if (parsed.public_key() != key.public_key() or [a.value for a in units] != [team]
            or not parsed.not_valid_before_utc <= dt.datetime.now(dt.timezone.utc) < parsed.not_valid_after_utc):
        raise BootstrapError("Development identity does not match the key or team")
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption()), cert


def verified_entitlements(work: pathlib.Path, raw: bytes, setup: dict, identifier: str) -> bytes:
    from cryptography import x509
    from cryptography.hazmat.primitives import serialization

    anchors = work / "roots.pem"
    anchors.write_bytes(b"".join(x509.load_der_x509_certificate(root).public_bytes(serialization.Encoding.PEM)
                                 for root in setup["roots"]))
    signer = work / "signer.pem"
    # Parse only the authenticated CMS content. Do not search the envelope for an XML substring.
    verified = subprocess.run(
        ["openssl", "cms", "-verify", "-binary", "-inform", "DER", "-purpose", "any",
         "-CAfile", str(anchors), "-no-CApath", "-no-CAstore", "-signer", str(signer)],
        input=raw, capture_output=True, check=True,
    )
    signers = x509.load_pem_x509_certificates(signer.read_bytes())
    common_names = (
        [item.value for item in signers[0].subject.get_attributes_for_oid(x509.NameOID.COMMON_NAME)]
        if len(signers) == 1 else []
    )
    if common_names != ["Apple iPhone OS Provisioning Profile Signing"]:
        raise BootstrapError("Unexpected provisioning profile signer")
    profile = plistlib.loads(verified.stdout)
    team = setup["team"]
    ent = profile["Entitlements"]
    app_id = f"{team}.{identifier}"
    now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    if (not profile["UUID"] or profile["TeamIdentifier"] != [team] or setup["udid"] not in profile["ProvisionedDevices"]
            or setup["certificate"] not in profile["DeveloperCertificates"]
            or not profile["CreationDate"] <= now < profile["ExpirationDate"]
            or profile["ExpirationDate"] - profile["CreationDate"] > dt.timedelta(days=7)
            or ent["application-identifier"] != app_id or ent["com.apple.developer.team-identifier"] != team
            or ent.get("get-task-allow") is not True
            or not {app_id, team + ".*"}.intersection(ent["keychain-access-groups"])):
        raise BootstrapError("Personal Team profile does not authorise the requested installation")
    return plistlib.dumps({"application-identifier": app_id, "get-task-allow": True,
                           "com.apple.developer.team-identifier": team, "keychain-access-groups": [app_id]})


def sign_product(work: pathlib.Path, rcodesign: str, setup: dict, product: dict) -> pathlib.Path:
    from cryptography import x509
    from cryptography.hazmat.primitives import serialization

    name = product["name"]
    app = work / "Payload" / (name + ".app")
    app.mkdir(parents=True)
    (app / "Info.plist").write_bytes(product["info"])
    (app / name).write_bytes(product["executable"])
    (app / name).chmod(0o755)
    for icon_name, icon_data in product.get("icons", {}).items():
        (app / icon_name).write_bytes(icon_data)
        (app / icon_name).chmod(0o644)
    (app / "embedded.mobileprovision").write_bytes(product["profile"])
    entitlements = work / "entitlements.plist"
    entitlements.write_bytes(verified_entitlements(work, product["profile"], setup, product["identifier"]))
    identity = work / "identity.pem"
    cert = x509.load_der_x509_certificate(setup["certificate"])
    identity.touch(mode=0o600, exist_ok=False)
    try:
        identity.write_bytes(setup["privateKey"] + cert.public_bytes(serialization.Encoding.PEM))
        subprocess.run([rcodesign, "sign", "--timestamp-url", "none", "--pem-file", str(identity),
                        "--team-name", setup["team"], "--entitlements-xml-file", str(entitlements), str(app)],
                       check=True, capture_output=True)
    finally:
        identity.unlink()
    subprocess.run([rcodesign, "verify", str(app / name)], check=True, capture_output=True)
    if ((app / "embedded.mobileprovision").read_bytes() != product["profile"]
            or (app / "Info.plist").read_bytes() != product["info"] or not (app / "_CodeSignature/CodeResources").is_file()):
        raise BootstrapError("Bundle changed during signing")
    target = work / (name + ".ipa")
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for file in sorted(app.rglob("*")):
            if file.is_file():
                archive.write(file, file.relative_to(work))
    return target
