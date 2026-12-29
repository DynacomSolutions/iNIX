"""Linux-native productsign and .pkg signature verifier for flat XAR packages (mo-df629g).

Signs flat macOS installer packages (.pkg / XAR) with:
  - <signature style="RSA"> (raw PKCS#1 v1.5 signature over the TOC digest)
  - <x-signature style="CMS"> (DER-encoded CMS SignedData over the TOC digest)
  - <X509Certificate> chain embedded in XAR TOC XML (leaf first, then intermediates/root)
  - SHA-256 (default), SHA-512, or SHA-1 XAR TOC checksum and exact heap offset recalculation
  - Preserves <ea> (extended attribute) heap blobs and shifts their offsets
  - Optional RFC 3161 timestamping embedded as id-aa-timeStampToken unsigned attribute in CMS

Also verifies signed .pkg archives completely offline on Linux using the Python standard
library plus the openssl CLI.
"""
import argparse
import base64
import binascii
import datetime
import hashlib
import os
import re
import secrets
import shutil
import struct
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zlib

XAR_MAGIC = b"xar!"
XAR_HEADER_SIZE = 28
XAR_VERSION = 1

# Apple xar.h: XAR_CKSUM_NONE=0, XAR_CKSUM_SHA1=1, XAR_CKSUM_MD5=2, XAR_CKSUM_SHA256=3, XAR_CKSUM_SHA512=4
CKSUM_ALGS = {
    1: ("sha1", 20),
    3: ("sha256", 32),
    4: ("sha512", 64),
}
CKSUM_NAME_TO_ID = {name: cid for cid, (name, _) in CKSUM_ALGS.items()}

HASH_OID_TO_NAME = {
    "1.3.14.3.2.26": "sha1",
    "2.16.840.1.101.3.4.2.1": "sha256",
    "2.16.840.1.101.3.4.2.3": "sha512",
}

MAX_TOC_BYTES = 64 * 1024 * 1024  # 64 MiB
MAX_TSA_RESPONSE_BYTES = 1024 * 1024  # 1 MiB
MAX_ASN1_DEPTH = 64
MIN_TS_EPOCH = 946684800  # 2000-01-01T00:00:00Z
ALLOWED_MEMBER_CKSUM_ALGS = frozenset({"sha1", "sha256", "sha512", "md5"})

XMLDSIG_NS = "http://www.w3.org/2000/09/xmldsig#"

# Apple Developer ID Installer OIDs
OID_DEV_ID_INSTALLER_EXT = "1.2.840.113635.100.6.1.14"
OID_DEV_ID_INSTALLER_EKU = "1.2.840.113635.100.4.13"
OID_CODE_SIGNING_EKU = "1.3.6.1.5.5.7.3.3"
OID_EXT_KEY_USAGE = "2.5.29.37"
OID_TIME_STAMP_TOKEN_BYTES = bytes.fromhex("2a864886f70d010910020e")  # 1.2.840.113549.1.9.16.2.14
OID_CONTENT_TYPE_SIGNED_DATA = bytes.fromhex("2a864886f70d010702")
OID_CT_TST_INFO = bytes.fromhex("2a864886f70d0109100104")  # 1.2.840.113549.1.9.16.1.4
OID_UNSIGNED_ATTRS_TAG = 0xA1

# Standard X.509 critical extensions
STANDARD_CRITICAL_OIDS = frozenset({
    "2.5.29.19",  # basicConstraints
    "2.5.29.15",  # keyUsage
    "2.5.29.37",  # extKeyUsage
    "2.5.29.32",  # certificatePolicies
    "2.5.29.30",  # nameConstraints
    "2.5.29.36",  # policyConstraints
    "2.5.29.54",  # inhibitAnyPolicy
})

# Explicitly allow-listed Apple Developer ID critical extensions
APPLE_CRITICAL_OIDS = frozenset({
    "1.2.840.113635.100.6.1.14",
    "1.2.840.113635.100.6.1.13",
    "1.2.840.113635.100.6.2.6",
    "1.2.840.113635.100.6.1.2",
    "1.2.840.113635.100.6.1.4",
    "1.2.840.113635.100.6.1.7",
    "1.2.840.113635.100.6.1.12",
})

ALLOWED_CRITICAL_OIDS = STANDARD_CRITICAL_OIDS | APPLE_CRITICAL_OIDS


class SigningError(RuntimeError):
    """Raised when signing, timestamping, or XAR manipulation fails."""


# ---------- Minimal DER/BER helpers ----------
def _der_len(n):
    if n < 0x80:
        return bytes([n])
    b = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(b)]) + b


def _der(tag, *parts):
    body = b"".join(parts)
    return bytes([tag]) + _der_len(len(body)) + body


def _der_read_tlv_full(data, offset=0, _depth=0, max_depth=MAX_ASN1_DEPTH):
    """Read a DER or BER (including indefinite-length constructed) TLV.

    Returns (tag, content_start, content_end, next_offset).
    """
    if _depth > max_depth:
        raise SigningError(f"ASN.1 nesting depth exceeds maximum ({max_depth})")
    if offset >= len(data):
        raise SigningError("DER truncated at offset %d" % offset)
    tag = data[offset]
    if offset + 1 >= len(data):
        raise SigningError("DER missing length at offset %d" % offset)
    first = data[offset + 1]
    pos = offset + 2
    if first < 0x80:
        length = first
        end = pos + length
        if end > len(data):
            raise SigningError("DER element overflows buffer at offset %d" % offset)
        return tag, pos, end, end
    if first == 0x80:
        if not (tag & 0x20):
            raise SigningError("indefinite-length BER not permitted for primitive tag at offset %d" % offset)
        scan = pos
        while True:
            if scan + 2 > len(data):
                raise SigningError("unterminated indefinite-length BER at offset %d" % offset)
            if data[scan] == 0x00 and data[scan + 1] == 0x00:
                return tag, pos, scan, scan + 2
            _, _, _, scan = _der_read_tlv_full(data, scan, _depth=_depth + 1, max_depth=max_depth)
    nbytes = first & 0x7F
    if pos + nbytes > len(data):
        raise SigningError("DER length overflows buffer at offset %d" % offset)
    length = int.from_bytes(data[pos:pos + nbytes], "big")
    pos += nbytes
    end = pos + length
    if end > len(data):
        raise SigningError("DER element overflows buffer at offset %d" % offset)
    return tag, pos, end, end


def _der_read_tlv(data, offset=0):
    tag, cs, ce, _ = _der_read_tlv_full(data, offset)
    return tag, cs, ce


def _der_children(data, start, end):
    out = []
    pos = start
    while pos < end:
        t, cs, ce, nxt = _der_read_tlv_full(data, pos)
        out.append((t, pos, cs, ce))
        pos = nxt
    return out


def _decode_oid(oid_bytes):
    if not oid_bytes:
        raise SigningError("empty OID bytes")
    first = oid_bytes[0]
    if first < 40:
        parts = [0, first]
    elif first < 80:
        parts = [1, first - 40]
    else:
        parts = [2, first - 80]
    val = 0
    in_arc = False
    for b in oid_bytes[1:]:
        val = (val << 7) | (b & 0x7F)
        if val.bit_length() > 128:
            raise SigningError("OID arc exceeds maximum bit length (128)")
        if b & 0x80:
            in_arc = True
        else:
            parts.append(val)
            val = 0
            in_arc = False
    if in_arc:
        raise SigningError("truncated OID encoding")
    return ".".join(str(p) for p in parts)


def _oid_bytes(dotted):
    parts = [int(p) for p in dotted.split(".")]
    out = bytearray([40 * parts[0] + parts[1]])
    for p in parts[2:]:
        if p == 0:
            out.append(0)
            continue
        enc = []
        while p > 0:
            enc.append(p & 0x7F)
            p >>= 7
        enc.reverse()
        for i in range(len(enc) - 1):
            enc[i] |= 0x80
        out.extend(enc)
    return bytes(out)


def _normalize_cms_to_der(cms_bytes):
    """Convert BER indefinite-length CMS to canonical DER via OpenSSL when needed."""
    if not cms_bytes:
        raise SigningError("empty CMS signature")
    # Fast path: strict DER top-level length (not 0x80) and no nested indefinite length
    if len(cms_bytes) >= 2 and cms_bytes[1] != 0x80:
        try:
            _, cs, ce, nxt = _der_read_tlv_full(cms_bytes, 0)
            if nxt == len(cms_bytes):
                # Check if there's any indefinite length inside
                if b"\x80" not in cms_bytes[:2]:
                    return cms_bytes
        except SigningError:
            pass
    try:
        return _run_openssl(["cms", "-cmsout", "-inform", "DER", "-outform", "DER"], cms_bytes)
    except SigningError:
        return cms_bytes


def _sanitized_openssl_env():
    env = dict(os.environ)
    env.pop("SSL_CERT_DIR", None)
    env.pop("SSL_CERT_FILE", None)
    return env


# ---------- Certificate helpers ----------
def _run_openssl(args, input_bytes=None, env=None):
    r = subprocess.run(["openssl", *args], input=input_bytes, capture_output=True, env=env)
    if r.returncode != 0:
        msg = (r.stderr or r.stdout).decode("utf-8", errors="replace").strip()
        raise SigningError(f"openssl {' '.join(args[:3])} failed: {msg}")
    return r.stdout


def load_cert_chain_der(cert_path, chain_path=None):
    """Return list of DER-encoded X.509 certificates [leaf, ...intermediates/root]."""
    raw = open(cert_path, "rb").read()
    if chain_path:
        raw += b"\n" + open(chain_path, "rb").read()

    if b"-----BEGIN CERTIFICATE-----" in raw:
        pems = re.findall(
            rb"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----",
            raw,
            re.DOTALL,
        )
        if not pems:
            raise SigningError(f"no PEM certificates found in {cert_path}")
        return [_run_openssl(["x509", "-inform", "PEM", "-outform", "DER"], p) for p in pems]

    # Single DER certificate fallback
    der = _run_openssl(["x509", "-inform", "DER", "-outform", "DER"], raw)
    chain = [der]
    if chain_path:
        craw = open(chain_path, "rb").read()
        if b"-----BEGIN CERTIFICATE-----" in craw:
            pems = re.findall(
                rb"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----",
                craw,
                re.DOTALL,
            )
            chain.extend(_run_openssl(["x509", "-inform", "PEM", "-outform", "DER"], p) for p in pems)
        else:
            chain.append(_run_openssl(["x509", "-inform", "DER", "-outform", "DER"], craw))
    return chain


def _key_type(key_path):
    """Return 'rsa', 'ec', or other algorithm name for a PEM/DER private key."""
    pub_der = _run_openssl(["pkey", "-in", key_path, "-pubout", "-outform", "DER"])
    # SubjectPublicKeyInfo ::= SEQUENCE { algorithm AlgorithmIdentifier, ... }
    _, spki_s, spki_e = _der_read_tlv(pub_der, 0)
    _, alg_s, alg_e = _der_read_tlv(pub_der, spki_s)
    _, oid_s, oid_e = _der_read_tlv(pub_der, alg_s)
    oid_bytes = pub_der[oid_s:oid_e]
    if oid_bytes == bytes.fromhex("2a864886f70d010101"):
        return "rsa"
    if oid_bytes == bytes.fromhex("2a8648ce3d0201"):
        return "ec"
    return "other"


def _cert_subject_issuer(cert_der):
    out = _run_openssl(
        ["x509", "-inform", "DER", "-noout", "-subject", "-issuer", "-nameopt", "RFC2253"],
        cert_der,
    ).decode("utf-8", errors="replace")
    subj = issuer = ""
    for line in out.splitlines():
        if line.startswith("subject="):
            subj = line[len("subject="):].strip()
        elif line.startswith("issuer="):
            issuer = line[len("issuer="):].strip()
    return subj, issuer


def _parse_x509_extensions(cert_der):
    """Parse X.509 DER certificate extensions into [(oid_str, critical_bool, extn_value_bytes)]."""
    c_tag, c_s, c_e = _der_read_tlv(cert_der, 0)
    if c_tag != 0x30:
        raise SigningError("X.509 certificate is not a SEQUENCE")
    c_kids = _der_children(cert_der, c_s, c_e)
    if not c_kids or c_kids[0][0] != 0x30:
        raise SigningError("X.509 certificate missing TBSCertificate")
    _, _, tbs_s, tbs_e = c_kids[0]
    tbs_kids = _der_children(cert_der, tbs_s, tbs_e)

    # Extensions are tagged [3] EXPLICIT (0xA3) in TBSCertificate
    ext_wrapper = None
    for tag, _, s, e in tbs_kids:
        if tag == 0xA3:
            ext_wrapper = (s, e)
            break
    if ext_wrapper is None:
        return []

    ex_tag, ex_s, ex_e = _der_read_tlv(cert_der, ext_wrapper[0])
    if ex_tag != 0x30:
        raise SigningError("X.509 extensions is not a SEQUENCE")

    out = []
    for e_tag, _, e_s, e_e in _der_children(cert_der, ex_s, ex_e):
        if e_tag != 0x30:
            raise SigningError("X.509 Extension is not a SEQUENCE")
        ek = _der_children(cert_der, e_s, e_e)
        if len(ek) < 2 or ek[0][0] != 0x06:
            raise SigningError("X.509 Extension missing OID")
        oid_str = _decode_oid(cert_der[ek[0][2]:ek[0][3]])
        critical = False
        val_idx = 1
        if ek[1][0] == 0x01:  # BOOLEAN
            critical = any(b != 0 for b in cert_der[ek[1][2]:ek[1][3]])
            val_idx = 2
        if val_idx >= len(ek) or ek[val_idx][0] != 0x04:
            raise SigningError(f"X.509 Extension {oid_str} missing extnValue OCTET STRING")
        ext_val = cert_der[ek[val_idx][2]:ek[val_idx][3]]
        out.append((oid_str, critical, ext_val))
    return out


def _check_critical_extensions(certs_der):
    """Verify every critical extension OID in certs_der is standard or allow-listed Apple Developer ID."""
    for cert_der in certs_der:
        try:
            exts = _parse_x509_extensions(cert_der)
        except SigningError as e:
            return False, f"failed to parse certificate extensions: {e}"
        for oid_str, critical, _ in exts:
            if critical and oid_str not in ALLOWED_CRITICAL_OIDS:
                return False, f"unknown critical extension OID {oid_str}"
    return True, ""


def _cert_has_dev_id_installer_oids(cert_der):
    """Return (has_dev_id_oid, has_code_signing_eku) via exact ASN.1 DER extension parsing."""
    exts = _parse_x509_extensions(cert_der)
    has_dev_id_ext = False
    eku_oids = set()
    for oid_str, _, ext_val in exts:
        if oid_str == OID_DEV_ID_INSTALLER_EXT:
            has_dev_id_ext = True
        elif oid_str == OID_EXT_KEY_USAGE:
            s_tag, s_s, s_e = _der_read_tlv(ext_val, 0)
            if s_tag != 0x30:
                raise SigningError("extKeyUsage extension is not a SEQUENCE")
            for k_tag, _, k_s, k_e in _der_children(ext_val, s_s, s_e):
                if k_tag == 0x06:
                    eku_oids.add(_decode_oid(ext_val[k_s:k_e]))
    has_dev_id = has_dev_id_ext or (OID_DEV_ID_INSTALLER_EKU in eku_oids)
    has_cs_eku = OID_CODE_SIGNING_EKU in eku_oids
    return has_dev_id, has_cs_eku


def _format_b64_cert(cert_der):
    return base64.b64encode(cert_der).decode("ascii")


def _signature_xml_block(tag, style, offset, size, certs_der):
    lines = [
        f'  <{tag} style="{style}">',
        f"   <offset>{offset}</offset>",
        f"   <size>{size}</size>",
        f'   <KeyInfo xmlns="{XMLDSIG_NS}">',
        "    <X509Data>",
    ]
    for c in certs_der:
        lines.append(f"     <X509Certificate>{_format_b64_cert(c)}</X509Certificate>")
    lines.extend([
        "    </X509Data>",
        "   </KeyInfo>",
        f"  </{tag}>",
    ])
    return "\n".join(lines) + "\n"


# ---------- RFC 3161 Timestamping ----------
def _extract_ts_token_from_resp(ts_resp_der):
    """Extract the TimeStampToken (ContentInfo DER) from an RFC 3161 TimeStampResp."""
    t, s, e = _der_read_tlv(ts_resp_der, 0)
    if t != 0x30:
        raise SigningError("TimeStampResp is not a DER SEQUENCE")
    kids = _der_children(ts_resp_der, s, e)
    if len(kids) < 2:
        raise SigningError("TimeStampResp does not contain a TimeStampToken")
    status_tag, _, st_s, st_e = kids[0]
    if status_tag != 0x30:
        raise SigningError("TimeStampResp missing PKIStatusInfo")
    st_kids = _der_children(ts_resp_der, st_s, st_e)
    if not st_kids:
        raise SigningError("TimeStampResp PKIStatusInfo is empty")
    status_val = int.from_bytes(ts_resp_der[st_kids[0][2]:st_kids[0][3]], "big")
    if status_val not in (0, 1):
        raise SigningError(f"TSA returned non-success status {status_val}")
    _, tok_start, _, tok_end = kids[1]
    return ts_resp_der[tok_start:tok_end]


def _parse_generalized_time(gt_bytes):
    try:
        s = gt_bytes.decode("ascii")
    except UnicodeDecodeError as e:
        raise SigningError(f"GeneralizedTime is not valid ASCII: {e}") from e
    m = re.match(r"^(\d{4})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})(?:\.\d+)?Z$", s)
    if not m:
        raise SigningError(f"unsupported GeneralizedTime format: {s}")
    year, month, day, hour, minute, second = (int(g) for g in m.groups())
    try:
        dt = datetime.datetime(year, month, day, hour, minute, second, tzinfo=datetime.timezone.utc)
        return int(dt.timestamp())
    except (ValueError, OverflowError) as e:
        raise SigningError(f"invalid GeneralizedTime calendar value '{s}': {e}") from e


def _parse_tst_info(ts_token_der):
    """Parse RFC 3161 TimeStampToken (ContentInfo DER) and return dict with digest_alg, hashed_message, gen_time, nonce."""
    norm = _normalize_cms_to_der(ts_token_der)
    ci_tag, ci_s, ci_e = _der_read_tlv(norm, 0)
    if ci_tag != 0x30:
        raise SigningError("TimeStampToken is not a SEQUENCE")
    ci_kids = _der_children(norm, ci_s, ci_e)
    if len(ci_kids) < 2 or norm[ci_kids[0][2]:ci_kids[0][3]] != OID_CONTENT_TYPE_SIGNED_DATA:
        raise SigningError("TimeStampToken is not ContentInfo(SignedData)")
    _, _, ct_s, _ = ci_kids[1]
    sd_tag, sd_s, sd_e = _der_read_tlv(norm, ct_s)
    if sd_tag != 0x30:
        raise SigningError("TimeStampToken SignedData is not a SEQUENCE")
    sd_kids = _der_children(norm, sd_s, sd_e)
    if len(sd_kids) < 3:
        raise SigningError("TimeStampToken SignedData missing encapContentInfo")
    eci_tag, _, eci_s, eci_e = sd_kids[2]
    if eci_tag != 0x30:
        raise SigningError("TimeStampToken encapContentInfo is not a SEQUENCE")
    eci_kids = _der_children(norm, eci_s, eci_e)
    if len(eci_kids) < 2 or norm[eci_kids[0][2]:eci_kids[0][3]] != OID_CT_TST_INFO:
        raise SigningError("TimeStampToken encapContentInfo is not id-ct-TSTInfo")
    _, _, ew_s, _ = eci_kids[1]
    os_tag, os_s, os_e = _der_read_tlv(norm, ew_s)
    if os_tag != 0x04:
        raise SigningError("TSTInfo wrapper is not an OCTET STRING")
    # Handle BER constructed octet string if any
    tst_bytes = norm[os_s:os_e]
    tst_tag, tst_s, tst_e = _der_read_tlv(tst_bytes, 0)
    if tst_tag != 0x30:
        raise SigningError("TSTInfo is not a SEQUENCE")
    tst_kids = _der_children(tst_bytes, tst_s, tst_e)
    if len(tst_kids) < 5:
        raise SigningError("TSTInfo truncated")

    # messageImprint ::= SEQUENCE { hashAlgorithm AlgorithmIdentifier, hashedMessage OCTET STRING }
    mi_tag, _, mi_s, mi_e = tst_kids[2]
    if mi_tag != 0x30:
        raise SigningError("TSTInfo messageImprint is not a SEQUENCE")
    mi_kids = _der_children(tst_bytes, mi_s, mi_e)
    if len(mi_kids) < 2:
        raise SigningError("TSTInfo messageImprint truncated")
    alg_kids = _der_children(tst_bytes, mi_kids[0][2], mi_kids[0][3])
    if not alg_kids or alg_kids[0][0] != 0x06:
        raise SigningError("TSTInfo messageImprint missing hash OID")
    alg_oid = _decode_oid(tst_bytes[alg_kids[0][2]:alg_kids[0][3]])
    hashed_msg = tst_bytes[mi_kids[1][2]:mi_kids[1][3]]

    # genTime GeneralizedTime (tag 0x18)
    gt_tag, _, gt_s, gt_e = tst_kids[4]
    if gt_tag != 0x18:
        raise SigningError("TSTInfo genTime is not GeneralizedTime")
    gen_time = _parse_generalized_time(tst_bytes[gt_s:gt_e])

    # Optional nonce INTEGER (after accuracy/ordering, before tsa [0]/extensions [1])
    nonce = None
    for tag, _, s, e in tst_kids[5:]:
        if tag == 0x02:
            nonce = int.from_bytes(tst_bytes[s:e], "big", signed=False)
            break

    return {
        "digest_alg": HASH_OID_TO_NAME.get(alg_oid, alg_oid),
        "hashed_message": hashed_msg,
        "gen_time": gen_time,
        "nonce": nonce,
    }


def _make_offline_tsa_config(work_dir):
    cfg = os.path.join(work_dir, "tsa.cnf")
    serial = os.path.join(work_dir, "tsa.srl")
    with open(serial, "w", encoding="ascii") as f:
        f.write("01\n")
    with open(cfg, "w", encoding="ascii") as f:
        f.write(f"""
[ tsa ]
default_tsa = tsa_config1

[ tsa_config1 ]
dir = {work_dir}
serial = {serial}
crypto_device = builtin
signer_digest = sha256
digests = sha256, sha1, sha512
default_policy = 1.2.3.4.1
other_policies = 1.2.3.4.5.6
accuracy = secs:1
clock_precision_digits = 0
ordering = yes
tsa_name = yes
ess_cert_id_chain = no
""")
    return cfg


def _validate_tsa_url(tsa_url):
    parsed = urllib.parse.urlparse(tsa_url)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise SigningError(f"unsupported TSA URL scheme or host: {tsa_url!r} (only http/https allowed)")


def _extract_tsq_nonce(req_bytes):
    """Extract the integer nonce from an RFC 3161 TimeStampReq DER blob, or None."""
    tag, s, e = _der_read_tlv(req_bytes, 0)
    if tag != 0x30:
        raise SigningError("TimeStampReq is not a SEQUENCE")
    kids = _der_children(req_bytes, s, e)
    for k_tag, _, k_s, k_e in kids[2:]:
        if k_tag == 0x02:
            return int.from_bytes(req_bytes[k_s:k_e], "big", signed=False)
    return None


def _build_tsq_with_nonce(req_bytes, nonce_bytes):
    """Inject a cryptographic nonce INTEGER into an RFC 3161 TimeStampReq if missing."""
    existing = _extract_tsq_nonce(req_bytes)
    if existing is not None:
        return req_bytes, existing
    # Rebuild TimeStampReq SEQUENCE inserting nonce before certReq BOOLEAN if present
    _, s, e = _der_read_tlv(req_bytes, 0)
    kids = _der_children(req_bytes, s, e)
    nonce_int = int.from_bytes(nonce_bytes, "big")
    # Ensure positive DER INTEGER encoding
    nb = nonce_bytes
    if nb[0] & 0x80:
        nb = b"\x00" + nb
    nonce_tlv = _der(0x02, nb)
    parts = [req_bytes[kids[0][1]:kids[0][3]], req_bytes[kids[1][1]:kids[1][3]]]
    inserted = False
    for k_tag, kp, _, ke in kids[2:]:
        if not inserted and k_tag in (0x01, 0xA0):
            parts.append(nonce_tlv)
            inserted = True
        parts.append(req_bytes[kp:ke])
    if not inserted:
        parts.append(nonce_tlv)
    return _der(0x30, *parts), nonce_int


def request_timestamp_token(
    digest_bytes,
    algo="sha256",
    tsa_url=None,
    tsa_cert=None,
    tsa_key=None,
    timeout=15,
):
    """Build an RFC 3161 TimeStampReq for digest_bytes and return validated TimeStampToken DER.

    Either tsa_url (http/https POST) or local offline (tsa_cert, tsa_key) must be supplied.
    """
    if not tsa_url and not (tsa_cert and tsa_key):
        raise SigningError("either tsa_url or (tsa_cert, tsa_key) is required for timestamping")
    if tsa_url:
        _validate_tsa_url(tsa_url)

    work = tempfile.mkdtemp(prefix="inix-tsa-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
    try:
        req_path = os.path.join(work, "ts.req")
        _run_openssl([
            "ts", "-query",
            "-digest", digest_bytes.hex(),
            f"-{algo}",
            "-cert",
            "-out", req_path,
        ])
        req_bytes = open(req_path, "rb").read()
        req_bytes, req_nonce = _build_tsq_with_nonce(req_bytes, secrets.token_bytes(8))
        with open(req_path, "wb") as f:
            f.write(req_bytes)

        if tsa_url:
            req = urllib.request.Request(
                tsa_url,
                data=req_bytes,
                headers={"Content-Type": "application/timestamp-query"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                ts_resp_der = resp.read(MAX_TSA_RESPONSE_BYTES + 1)
            if len(ts_resp_der) > MAX_TSA_RESPONSE_BYTES:
                raise SigningError(f"TSA response exceeded maximum size ({MAX_TSA_RESPONSE_BYTES} bytes)")
        else:
            cfg = _make_offline_tsa_config(work)
            resp_path = os.path.join(work, "ts.resp")
            _run_openssl([
                "ts", "-reply",
                "-queryfile", req_path,
                "-signer", tsa_cert,
                "-inkey", tsa_key,
                "-config", cfg,
                "-out", resp_path,
            ])
            ts_resp_der = open(resp_path, "rb").read()

        ts_tok = _extract_ts_token_from_resp(ts_resp_der)
        # Validate returned TSR structure, digest imprint, hash algorithm, and nonce
        info = _parse_tst_info(ts_tok)
        if info["digest_alg"] != algo:
            raise SigningError(f"TSA response digest algorithm mismatch: expected {algo}, got {info['digest_alg']}")
        if info["hashed_message"] != digest_bytes:
            raise SigningError("TSA response messageImprint digest mismatch")
        if info["nonce"] is None or info["nonce"] != req_nonce:
            raise SigningError("TSA response nonce missing or mismatch")
        return ts_tok
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _embed_timestamp_in_cms(cms_der, ts_token_der):
    """Attach an RFC 3161 TimeStampToken as unsignedAttr in the first SignerInfo of CMS SignedData."""
    _, ci_s, ci_e = _der_read_tlv(cms_der, 0)
    ci_kids = _der_children(cms_der, ci_s, ci_e)
    if len(ci_kids) != 2 or cms_der[ci_kids[0][2]:ci_kids[0][3]] != OID_CONTENT_TYPE_SIGNED_DATA:
        raise SigningError("CMS blob is not ContentInfo(SignedData)")
    ct_tag, _, ct_s, _ = ci_kids[1]
    if ct_tag != 0xA0:
        raise SigningError("CMS SignedData wrapper missing [0] tag")

    sd_tag, sd_s, sd_e = _der_read_tlv(cms_der, ct_s)
    if sd_tag != 0x30:
        raise SigningError("CMS SignedData is not a SEQUENCE")
    sd_kids = _der_children(cms_der, sd_s, sd_e)
    sis_tag, _, sis_s, sis_e = sd_kids[-1]
    if sis_tag != 0x31:
        raise SigningError("CMS SignedData missing signerInfos SET")
    sis_kids = _der_children(cms_der, sis_s, sis_e)
    if not sis_kids:
        raise SigningError("CMS SignedData has empty signerInfos")

    si_tag, _, si_s, si_e = sis_kids[0]
    if si_tag != 0x30:
        raise SigningError("SignerInfo is not a SEQUENCE")
    si_kids = _der_children(cms_der, si_s, si_e)

    ts_attr = _der(0x30, _der(0x06, OID_TIME_STAMP_TOKEN_BYTES), _der(0x31, ts_token_der))
    if si_kids and si_kids[-1][0] == OID_UNSIGNED_ATTRS_TAG:
        existing = cms_der[si_kids[-1][2]:si_kids[-1][3]]
        si_body = b"".join(cms_der[p:ce] for _, p, _, ce in si_kids[:-1])
        new_ua = _der(OID_UNSIGNED_ATTRS_TAG, existing, ts_attr)
    else:
        si_body = cms_der[si_s:si_e]
        new_ua = _der(OID_UNSIGNED_ATTRS_TAG, ts_attr)

    new_si = _der(0x30, si_body, new_ua)
    other_sis = b"".join(cms_der[p:ce] for _, p, _, ce in sis_kids[1:])
    new_sis = _der(0x31, new_si, other_sis)
    sd_prefix = b"".join(cms_der[p:ce] for _, p, _, ce in sd_kids[:-1])
    new_sd = _der(0x30, sd_prefix, new_sis)
    return _der(0x30, cms_der[ci_kids[0][1]:ci_kids[0][3]], _der(0xA0, new_sd))


def _extract_timestamp_from_cms(cms_der):
    """Return embedded RFC 3161 TimeStampToken DER from the first SignerInfo, or None."""
    try:
        norm = _normalize_cms_to_der(cms_der)
        _, ci_s, ci_e = _der_read_tlv(norm, 0)
        ci_kids = _der_children(norm, ci_s, ci_e)
        _, _, ct_s, _ = ci_kids[1]
        _, sd_s, sd_e = _der_read_tlv(norm, ct_s)
        sd_kids = _der_children(norm, sd_s, sd_e)
        _, _, sis_s, sis_e = sd_kids[-1]
        sis_kids = _der_children(norm, sis_s, sis_e)
        _, _, si_s, si_e = sis_kids[0]
        si_kids = _der_children(norm, si_s, si_e)
        if not si_kids or si_kids[-1][0] != OID_UNSIGNED_ATTRS_TAG:
            return None
        _, _, ua_s, ua_e = si_kids[-1]
        for a_tag, _, a_s, a_e in _der_children(norm, ua_s, ua_e):
            if a_tag != 0x30:
                continue
            ak = _der_children(norm, a_s, a_e)
            if len(ak) >= 2 and norm[ak[0][2]:ak[0][3]] == OID_TIME_STAMP_TOKEN_BYTES:
                _, _, vs_s, vs_e = ak[1]
                vk = _der_children(norm, vs_s, vs_e)
                if vk:
                    return norm[vk[0][1]:vk[0][3]]
    except (SigningError, IndexError):
        return None
    return None


def _extract_signer_signature_from_cms(cms_der):
    """Return the raw signature octet string bytes from the first SignerInfo of CMS SignedData."""
    norm = _normalize_cms_to_der(cms_der)
    _, ci_s, ci_e = _der_read_tlv(norm, 0)
    ci_kids = _der_children(norm, ci_s, ci_e)
    if len(ci_kids) < 2:
        raise SigningError("CMS ContentInfo truncated")
    _, _, ct_s, _ = ci_kids[1]
    _, sd_s, sd_e = _der_read_tlv(norm, ct_s)
    sd_kids = _der_children(norm, sd_s, sd_e)
    if not sd_kids:
        raise SigningError("CMS SignedData empty")
    _, _, sis_s, sis_e = sd_kids[-1]
    sis_kids = _der_children(norm, sis_s, sis_e)
    if not sis_kids:
        raise SigningError("CMS SignedData has empty signerInfos")
    _, _, si_s, si_e = sis_kids[0]
    for tag, _, s, e in _der_children(norm, si_s, si_e):
        if tag == 0x04:  # signature OCTET STRING
            return norm[s:e]
    raise SigningError("CMS SignerInfo missing signature OCTET STRING")


def _extract_certs_from_cms(cms_der):
    """Return list of DER-encoded X.509 certificates embedded in CMS SignedData [0] certificates."""
    certs = []
    try:
        norm = _normalize_cms_to_der(cms_der)
        _, ci_s, ci_e = _der_read_tlv(norm, 0)
        ci_kids = _der_children(norm, ci_s, ci_e)
        _, _, ct_s, _ = ci_kids[1]
        _, sd_s, sd_e = _der_read_tlv(norm, ct_s)
        sd_kids = _der_children(norm, sd_s, sd_e)
        for tag, _, cs, ce in sd_kids:
            if tag == 0xA0:  # [0] IMPLICIT CertificateSet
                for c_tag, cp, _, c_end in _der_children(norm, cs, ce):
                    if c_tag == 0x30:
                        certs.append(norm[cp:c_end])
                break
    except (SigningError, IndexError):
        return []
    return certs


# ---------- Signing primitives ----------
def _sign_rsa_digest(digest_bytes, key_path, algo="sha256"):
    """Return raw PKCS#1 v1.5 signature over an already-computed digest."""
    work = tempfile.mkdtemp(prefix="inix-rsa-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
    try:
        dig_path = os.path.join(work, "digest.bin")
        with open(dig_path, "wb") as f:
            f.write(digest_bytes)
        return _run_openssl([
            "pkeyutl", "-sign",
            "-inkey", key_path,
            "-pkeyopt", f"digest:{algo}",
            "-in", dig_path,
        ])
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _sign_cms_digest(digest_bytes, cert_path, key_path, chain_path=None, algo="sha256"):
    """Return detached DER-encoded CMS SignedData over digest_bytes."""
    work = tempfile.mkdtemp(prefix="inix-cms-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
    try:
        dig_path = os.path.join(work, "digest.bin")
        out_path = os.path.join(work, "sig.cms")
        with open(dig_path, "wb") as f:
            f.write(digest_bytes)
        cmd = [
            "cms", "-sign",
            "-binary",
            "-md", algo,
            "-signer", cert_path,
            "-inkey", key_path,
            "-in", dig_path,
            "-outform", "DER",
            "-out", out_path,
            "-nosmimecap",
        ]
        if chain_path:
            cmd.extend(["-certfile", chain_path])
        _run_openssl(cmd)
        return open(out_path, "rb").read()
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ---------- XAR parsing / rewriting ----------
def _parse_xar(data):
    if len(data) < XAR_HEADER_SIZE:
        raise SigningError("file too small to be a XAR archive")
    magic, hs, ver, clen, ulen, alg = struct.unpack(">4sHHQQI", data[:XAR_HEADER_SIZE])
    if magic != XAR_MAGIC or hs != XAR_HEADER_SIZE or ver != XAR_VERSION:
        raise SigningError(f"bad XAR header (magic={magic!r}, hs={hs}, ver={ver})")
    if alg not in CKSUM_ALGS:
        raise SigningError(f"unsupported XAR checksum algorithm id {alg}")
    if ulen > MAX_TOC_BYTES:
        raise SigningError(f"XAR uncompressed TOC length {ulen} exceeds maximum {MAX_TOC_BYTES}")
    if hs + clen > len(data):
        raise SigningError("XAR compressed TOC overflows file")
    ct = data[hs:hs + clen]
    try:
        decomp = zlib.decompressobj()
        toc_bytes = decomp.decompress(ct, MAX_TOC_BYTES + 1)
        if len(toc_bytes) > MAX_TOC_BYTES or decomp.unconsumed_tail:
            raise SigningError(f"XAR decompressed TOC exceeds maximum allowed size ({MAX_TOC_BYTES} bytes)")
        tail = decomp.flush()
    except zlib.error as e:
        raise SigningError(f"XAR TOC decompression failed: {e}") from e
    if len(toc_bytes) + len(tail) > MAX_TOC_BYTES:
        raise SigningError(f"XAR decompressed TOC exceeds maximum allowed size ({MAX_TOC_BYTES} bytes)")
    toc_bytes += tail
    if not decomp.eof:
        raise SigningError("XAR compressed TOC is truncated or corrupt")
    if len(toc_bytes) != ulen:
        raise SigningError("XAR uncompressed TOC length differs from header")
    heap = data[hs + clen:]
    return alg, ct, toc_bytes, heap


def _verify_toc_checksum(alg_id, ct, toc_bytes, heap):
    """Verify XAR TOC checksum and return (alg_name, actual_digest, toc_el)."""
    alg_name, ck_size = CKSUM_ALGS[alg_id]
    try:
        toc_text = toc_bytes.decode("utf-8")
    except UnicodeDecodeError as e:
        raise SigningError(f"XAR TOC is not valid UTF-8: {e}") from e
    try:
        root = ET.fromstring(toc_text)
    except ET.ParseError as e:
        raise SigningError(f"XAR TOC is malformed XML: {e}") from e
    toc_el = root.find("toc")
    if toc_el is None:
        raise SigningError("XAR XML missing <toc>")
    ck_el = toc_el.find("checksum")
    if ck_el is None:
        raise SigningError("XAR XML missing <checksum>")
    try:
        ck_off = int(ck_el.findtext("offset", "0"))
        ck_len = int(ck_el.findtext("size", str(ck_size)))
    except ValueError as e:
        raise SigningError(f"invalid XAR checksum offset/size: {e}") from e
    if ck_off < 0 or ck_len != ck_size or ck_off + ck_len > len(heap):
        raise SigningError("XAR TOC checksum mismatch")
    expected_digest = hashlib.new(alg_name, ct).digest()
    actual_digest = heap[ck_off:ck_off + ck_len]
    if actual_digest != expected_digest:
        raise SigningError("XAR TOC checksum mismatch")
    return alg_name, actual_digest, toc_el


def _shift_toc_and_rebuild_xml(toc_bytes, alg_name, ck_size, offset_delta, sig_xml):
    """Update <checksum>, remove prior signatures, shift all <data>/<ea><offset>, and insert sig_xml."""
    toc_text = toc_bytes.decode("utf-8")
    root = ET.fromstring(toc_text)
    toc_el = root.find("toc")
    if toc_el is None:
        raise SigningError("XAR XML missing <toc>")

    # Remove any previous signature elements
    for tag in ("signature", "x-signature"):
        for old in list(toc_el.findall(tag)):
            toc_el.remove(old)

    # Update or create <checksum>
    ck_el = toc_el.find("checksum")
    if ck_el is None:
        ck_el = ET.Element("checksum", {"style": alg_name})
        toc_el.insert(0, ck_el)
    else:
        ck_el.set("style", alg_name)
    off_el = ck_el.find("offset")
    if off_el is None:
        off_el = ET.SubElement(ck_el, "offset")
    off_el.text = "0"
    sz_el = ck_el.find("size")
    if sz_el is None:
        sz_el = ET.SubElement(ck_el, "size")
    sz_el.text = str(ck_size)

    # Shift every <file><data><offset> and <file><ea><offset> by offset_delta
    for f_el in toc_el.iter("file"):
        for sub_tag in ("data", "ea"):
            for sub_el in f_el.findall(sub_tag):
                o_el = sub_el.find("offset")
                if o_el is not None and o_el.text is not None:
                    o_el.text = str(int(o_el.text) + offset_delta)

    # Serialize TOC XML and splice sig_xml right after </checksum>
    xml_body = ET.tostring(root, encoding="unicode")
    close_tag = "</checksum>"
    idx = xml_body.find(close_tag)
    if idx < 0:
        raise SigningError("serialized TOC missing </checksum>")
    insert_at = idx + len(close_tag)
    new_text = '<?xml version="1.0" encoding="UTF-8"?>\n' + xml_body[:insert_at] + "\n" + sig_xml + xml_body[insert_at:]
    return new_text.encode("utf-8")


def _min_data_offset(toc_bytes):
    root = ET.fromstring(toc_bytes.decode("utf-8"))
    toc_el = root.find("toc")
    if toc_el is None:
        raise SigningError("XAR XML missing <toc>")
    offs = []
    for f_el in toc_el.iter("file"):
        for sub_tag in ("data", "ea"):
            for sub_el in f_el.findall(sub_tag):
                o_el = sub_el.find("offset")
                if o_el is not None and o_el.text is not None:
                    offs.append(int(o_el.text))
    if not offs:
        ck_el = toc_el.find("checksum")
        if ck_el is not None and ck_el.findtext("size"):
            return int(ck_el.findtext("size"))
        return 0
    return min(offs)


def sign_pkg(
    in_pkg,
    out_pkg,
    cert_path,
    key_path,
    chain_path=None,
    checksum="sha256",
    tsa_url=None,
    tsa_cert=None,
    tsa_key=None,
    include_rsa=None,
):
    """Sign a flat XAR installer package (.pkg) and write the signed archive to out_pkg.

    Returns a dict summarizing the signature written (algorithm, sizes, timestamped).
    """
    if checksum not in CKSUM_NAME_TO_ID:
        raise SigningError(f"unsupported checksum algorithm: {checksum}")
    alg_id = CKSUM_NAME_TO_ID[checksum]
    _, ck_size = CKSUM_ALGS[alg_id]

    raw = open(in_pkg, "rb").read()
    in_alg_id, in_ct, toc_bytes, heap = _parse_xar(raw)
    # Reject damaged input packages before signing
    _verify_toc_checksum(in_alg_id, in_ct, toc_bytes, heap)

    certs_der = load_cert_chain_der(cert_path, chain_path)
    ktype = _key_type(key_path)
    if include_rsa is None:
        include_rsa = (ktype == "rsa")
    if include_rsa and ktype != "rsa":
        raise SigningError(f"cannot write <signature style=\"RSA\"> with key type {ktype}")

    old_data_start = _min_data_offset(toc_bytes)
    member_heap = heap[old_data_start:]

    # Build a placeholder digest to size the signature slots accurately.
    dummy_digest = hashlib.new(checksum, b"inix-size-probe").digest()
    rsa_len = len(_sign_rsa_digest(dummy_digest, key_path, checksum)) if include_rsa else 0
    cms_probe = _sign_cms_digest(dummy_digest, cert_path, key_path, chain_path, checksum)
    if tsa_url or (tsa_cert and tsa_key):
        sig_probe = _extract_signer_signature_from_cms(cms_probe)
        ts_imprint_probe = hashlib.new(checksum, sig_probe).digest()
        ts_probe = request_timestamp_token(ts_imprint_probe, algo=checksum, tsa_url=tsa_url, tsa_cert=tsa_cert, tsa_key=tsa_key)
        cms_probe = _embed_timestamp_in_cms(cms_probe, ts_probe)
    cms_len = len(cms_probe)

    # Fixpoint loop: handles slight DER length variation (e.g. ECDSA signatures or TSA serials).
    for attempt in range(32):
        rsa_off = ck_size
        cms_off = rsa_off + rsa_len
        new_data_start = cms_off + cms_len
        offset_delta = new_data_start - old_data_start

        sig_parts = []
        if include_rsa:
            sig_parts.append(_signature_xml_block("signature", "RSA", rsa_off, rsa_len, certs_der))
        sig_parts.append(_signature_xml_block("x-signature", "CMS", cms_off, cms_len, certs_der))
        sig_xml = "".join(sig_parts)

        new_toc = _shift_toc_and_rebuild_xml(toc_bytes, checksum, ck_size, offset_delta, sig_xml)
        ct = zlib.compress(new_toc, 9)
        digest = hashlib.new(checksum, ct).digest()

        rsa_sig = _sign_rsa_digest(digest, key_path, checksum) if include_rsa else b""
        cms_sig = _sign_cms_digest(digest, cert_path, key_path, chain_path, checksum)
        timestamped = False
        if tsa_url or (tsa_cert and tsa_key):
            signer_sig_bytes = _extract_signer_signature_from_cms(cms_sig)
            ts_imprint = hashlib.new(checksum, signer_sig_bytes).digest()
            ts_tok = request_timestamp_token(ts_imprint, algo=checksum, tsa_url=tsa_url, tsa_cert=tsa_cert, tsa_key=tsa_key)
            cms_sig = _embed_timestamp_in_cms(cms_sig, ts_tok)
            timestamped = True

        if len(rsa_sig) == rsa_len and len(cms_sig) == cms_len:
            new_heap = digest + rsa_sig + cms_sig + member_heap
            header = struct.pack(">4sHHQQI", XAR_MAGIC, XAR_HEADER_SIZE, XAR_VERSION, len(ct), len(new_toc), alg_id)
            out_dir = os.path.dirname(os.path.abspath(out_pkg))
            if out_dir:
                os.makedirs(out_dir, exist_ok=True)
            with open(out_pkg, "wb") as f:
                f.write(header + ct + new_heap)
            return {
                "algorithm": checksum,
                "key_type": ktype,
                "rsa_size": len(rsa_sig),
                "cms_size": len(cms_sig),
                "cert_count": len(certs_der),
                "timestamped": timestamped,
                "total_size": len(header) + len(ct) + len(new_heap),
            }

        rsa_len = len(rsa_sig)
        cms_len = len(cms_sig)

    raise SigningError("signature size did not converge after 32 attempts")


# ---------- Verification ----------
def _extract_certs_from_sig_el(sig_el):
    certs = []
    for x509_el in sig_el.iter():
        if x509_el.tag.endswith("X509Certificate") and x509_el.text:
            raw_b64 = "".join(x509_el.text.split())
            certs.append(base64.b64decode(raw_b64, validate=True))
    return certs


def _verify_chain_with_ca(certs_der, ca_file, attime=None):
    """Verify leaf cert against ca_file using remaining certs as untrusted intermediates."""
    if not certs_der:
        return False, "empty certificate chain"
    crit_ok, crit_err = _check_critical_extensions(certs_der)
    if not crit_ok:
        return False, crit_err
    work = tempfile.mkdtemp(prefix="inix-chain-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
    try:
        leaf_pem = os.path.join(work, "leaf.pem")
        with open(leaf_pem, "wb") as f:
            f.write(_run_openssl(["x509", "-inform", "DER", "-outform", "PEM"], certs_der[0]))
        cmd = [
            "verify",
            "-CAfile", ca_file,
            "-no-CApath",
            "-no-CAstore",
            "-ignore_critical",
        ]
        if attime is not None:
            cmd.extend(["-attime", str(int(attime))])
        if len(certs_der) > 1:
            inter_pem = os.path.join(work, "inter.pem")
            with open(inter_pem, "wb") as f:
                for c in certs_der[1:]:
                    f.write(_run_openssl(["x509", "-inform", "DER", "-outform", "PEM"], c))
            cmd.extend(["-untrusted", inter_pem])
        cmd.append(leaf_pem)
        r = subprocess.run(["openssl", *cmd], capture_output=True, env=_sanitized_openssl_env())
        if r.returncode != 0:
            msg = (r.stderr or r.stdout).decode("utf-8", errors="replace").strip()
            return False, msg
        return True, ""
    except (SigningError, OSError) as e:
        return False, str(e)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _verify_rsa_sig(digest_bytes, sig_bytes, leaf_der, algo):
    work = tempfile.mkdtemp(prefix="inix-vrsa-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
    try:
        dig_path = os.path.join(work, "digest.bin")
        sig_path = os.path.join(work, "sig.bin")
        pub_path = os.path.join(work, "pub.pem")
        with open(dig_path, "wb") as f:
            f.write(digest_bytes)
        with open(sig_path, "wb") as f:
            f.write(sig_bytes)
        pub_pem = _run_openssl(["x509", "-inform", "DER", "-noout", "-pubkey"], leaf_der)
        with open(pub_path, "wb") as f:
            f.write(pub_pem)
        r = subprocess.run(
            ["openssl", "pkeyutl", "-verify", "-pubin", "-inkey", pub_path, "-pkeyopt", f"digest:{algo}", "-in", dig_path, "-sigfile", sig_path],
            capture_output=True,
        )
        return r.returncode == 0
    except (SigningError, OSError):
        return False
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _verify_cms_sig(digest_bytes, cms_der, ca_file=None, attime=None):
    """Verify CMS SignedData and return (ok, err_msg, signer_cert_der_or_none)."""
    try:
        norm_cms = _normalize_cms_to_der(cms_der)
        cms_certs = _extract_certs_from_cms(norm_cms)
    except SigningError as e:
        return False, str(e), None
    if cms_certs:
        crit_ok, crit_err = _check_critical_extensions(cms_certs)
        if not crit_ok:
            return False, crit_err, None

    work = tempfile.mkdtemp(prefix="inix-vcms-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
    try:
        dig_path = os.path.join(work, "digest.bin")
        cms_path = os.path.join(work, "sig.cms")
        signer_path = os.path.join(work, "signer.pem")
        with open(dig_path, "wb") as f:
            f.write(digest_bytes)
        with open(cms_path, "wb") as f:
            f.write(norm_cms)
        cmd = [
            "cms", "-verify",
            "-binary",
            "-purpose", "any",
            "-inform", "DER",
            "-in", cms_path,
            "-content", dig_path,
            "-signer", signer_path,
            "-out", os.devnull,
        ]
        if ca_file:
            cmd.extend(["-CAfile", ca_file, "-no-CApath", "-no-CAstore", "-ignore_critical"])
            if attime is not None:
                cmd.extend(["-attime", str(int(attime))])
        else:
            cmd.append("-noverify")
        r = subprocess.run(["openssl", *cmd], capture_output=True, env=_sanitized_openssl_env())
        if r.returncode != 0:
            msg = (r.stderr or r.stdout).decode("utf-8", errors="replace").strip()
            return False, msg, None
        signer_pem = open(signer_path, "rb").read()
        signer_der = _run_openssl(["x509", "-inform", "PEM", "-outform", "DER"], signer_pem)
        return True, "", signer_der
    except (SigningError, OSError) as e:
        return False, str(e), None
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _verify_timestamp_token_against_data(ts_token_der, data_bytes, ca_file):
    try:
        tst_info = _parse_tst_info(ts_token_der)
    except SigningError as e:
        return False, f"invalid TSTInfo: {e}"
    gen_time = tst_info["gen_time"]
    now_epoch = int(time.time())
    if gen_time < MIN_TS_EPOCH or gen_time > now_epoch + 86400:
        return False, f"timestamp genTime out of sane range ({gen_time})"

    work = tempfile.mkdtemp(prefix="inix-vts2-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
    try:
        data_path = os.path.join(work, "data.bin")
        tok_path = os.path.join(work, "ts.tok")
        empty_capath = os.path.join(work, "empty-ca")
        os.makedirs(empty_capath, exist_ok=True)
        with open(data_path, "wb") as f:
            f.write(data_bytes)
        with open(tok_path, "wb") as f:
            f.write(_normalize_cms_to_der(ts_token_der))
        # openssl ts -verify does not accept -no-CApath/-no-CAstore; pin with empty -CApath and sanitized env.
        # Pass -attime <genTime> so real packages signed before TSA cert expiry still verify.
        r = subprocess.run(
            [
                "openssl", "ts", "-verify",
                "-in", tok_path,
                "-token_in",
                "-data", data_path,
                "-CAfile", ca_file,
                "-CApath", empty_capath,
                "-attime", str(int(gen_time)),
            ],
            capture_output=True,
            env=_sanitized_openssl_env(),
        )
        if r.returncode != 0:
            return False, (r.stderr or r.stdout).decode("utf-8", errors="replace").strip()
        return True, ""
    except (SigningError, OSError) as e:
        return False, str(e)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _verify_blob_checksums(el, label, heap, errors):
    """Verify offset/length/checksums for a XAR <data> or <ea> element. Returns True if valid."""
    try:
        off = int(el.findtext("offset", "0"))
        ln = int(el.findtext("length", "0"))
    except ValueError:
        errors.append(f"invalid offset/length: {label}")
        return False
    if off < 0 or ln < 0 or off + ln > len(heap):
        errors.append(f"blob out of bounds: {label}")
        return False
    archived = heap[off:off + ln]
    arch_ck_el = el.find("archived-checksum")
    ext_ck_el = el.find("extracted-checksum")
    has_arch_ck = arch_ck_el is not None and bool((arch_ck_el.text or "").strip())
    has_ext_ck = ext_ck_el is not None and bool((ext_ck_el.text or "").strip())
    if not has_arch_ck and not has_ext_ck:
        errors.append(f"missing checksum: {label}")
        return False
    if has_arch_ck:
        a_alg = arch_ck_el.get("style", "sha1").lower()
        if a_alg not in ALLOWED_MEMBER_CKSUM_ALGS:
            errors.append(f"disallowed archived checksum algorithm '{a_alg}': {label}")
            return False
        actual_arch = hashlib.new(a_alg, archived).hexdigest()
        if actual_arch != arch_ck_el.text.strip().lower():
            errors.append(f"archived checksum mismatch: {label}")
            return False
    enc_el = el.find("encoding")
    if enc_el is not None and enc_el.get("style") == "application/x-gzip":
        try:
            extracted = zlib.decompress(archived)
        except zlib.error as e:
            errors.append(f"decompress failed ({label}): {e}")
            return False
    else:
        extracted = archived
    if has_ext_ck:
        e_alg = ext_ck_el.get("style", "sha1").lower()
        if e_alg not in ALLOWED_MEMBER_CKSUM_ALGS:
            errors.append(f"disallowed extracted checksum algorithm '{e_alg}': {label}")
            return False
        actual_ext = hashlib.new(e_alg, extracted).hexdigest()
        if actual_ext != ext_ck_el.text.strip().lower():
            errors.append(f"extracted checksum mismatch: {label}")
            return False
    return True


def verify_pkg_signature(
    path,
    ca_file=None,
    check_dev_id=False,
    require_signature=True,
    allow_untrusted=False,
):
    """Parse and verify a flat XAR (.pkg) archive's TOC checksum, members, signatures, and trust chain."""
    res = {
        "ok": False,
        "algorithm": None,
        "checksum_valid": False,
        "members_valid": False,
        "has_signature": False,
        "has_x_signature": False,
        "rsa_valid": None,
        "cms_valid": None,
        "has_timestamp": False,
        "timestamp_valid": None,
        "trusted": False,
        "cert_count": 0,
        "leaf_subject": "",
        "leaf_issuer": "",
        "chain_valid": None,
        "dev_id_eku_valid": None,
        "errors": [],
        "warnings": [],
    }
    try:
        data = open(path, "rb").read()
        alg_id, ct, toc_bytes, heap = _parse_xar(data)
    except (OSError, SigningError, zlib.error, struct.error) as e:
        res["errors"].append(str(e))
        return res

    res["algorithm"] = CKSUM_ALGS[alg_id][0]

    # Verify TOC checksum
    try:
        alg_name, actual_digest, toc_el = _verify_toc_checksum(alg_id, ct, toc_bytes, heap)
    except SigningError as e:
        res["errors"].append(str(e))
        return res
    res["checksum_valid"] = True

    # Verify all member <data> and <ea> archived/extracted checksums (require at least one checksum each)
    members_ok = True
    for f_el in toc_el.iter("file"):
        name = f_el.findtext("name") or "<unnamed>"
        d_el = f_el.find("data")
        if d_el is not None:
            if not _verify_blob_checksums(d_el, name, heap, res["errors"]):
                members_ok = False
        for ea_el in f_el.findall("ea"):
            ea_name = ea_el.findtext("name") or "<ea>"
            if ea_el.find("offset") is not None or ea_el.find("length") is not None or ea_el.find("archived-checksum") is not None or ea_el.find("extracted-checksum") is not None:
                if not _verify_blob_checksums(ea_el, f"{name} [ea:{ea_name}]", heap, res["errors"]):
                    members_ok = False
    res["members_valid"] = members_ok

    # Extract and verify <signature style="RSA">
    sig_el = toc_el.find("signature")
    xml_rsa_certs = []
    certs_der = []
    if sig_el is not None:
        res["has_signature"] = True
        style = sig_el.get("style", "")
        try:
            s_off = int(sig_el.findtext("offset", "0"))
            s_sz = int(sig_el.findtext("size", "0"))
        except ValueError:
            res["errors"].append("invalid RSA signature offset/size")
            res["rsa_valid"] = False
            s_off, s_sz = -1, -1
        if s_off < 0 or s_sz <= 0 or s_off + s_sz > len(heap):
            if res["rsa_valid"] is None:
                res["errors"].append("RSA signature offset/size out of bounds")
                res["rsa_valid"] = False
        else:
            try:
                xml_rsa_certs = _extract_certs_from_sig_el(sig_el)
            except (binascii.Error, ValueError) as e:
                res["errors"].append(f"invalid base64 certificate in <signature>: {e}")
                res["rsa_valid"] = False
                xml_rsa_certs = []
            certs_der = list(xml_rsa_certs) if xml_rsa_certs else certs_der
            if res["rsa_valid"] is False:
                pass
            elif style != "RSA":
                res["errors"].append(f"unsupported <signature> style: {style}")
                res["rsa_valid"] = False
            elif not xml_rsa_certs:
                res["errors"].append("<signature> contains no X509Certificate")
                res["rsa_valid"] = False
            else:
                ok_rsa = _verify_rsa_sig(actual_digest, heap[s_off:s_off + s_sz], xml_rsa_certs[0], alg_name)
                res["rsa_valid"] = ok_rsa
                if not ok_rsa:
                    res["errors"].append("RSA signature verification failed")

    # Extract and verify <x-signature style="CMS">
    xsig_el = toc_el.find("x-signature")
    cms_signer_der = None
    ts_attime = None
    if xsig_el is not None:
        res["has_x_signature"] = True
        xstyle = xsig_el.get("style", "")
        try:
            x_off = int(xsig_el.findtext("offset", "0"))
            x_sz = int(xsig_el.findtext("size", "0"))
        except ValueError:
            res["errors"].append("invalid CMS x-signature offset/size")
            res["cms_valid"] = False
            x_off, x_sz = -1, -1
        if x_off < 0 or x_sz <= 0 or x_off + x_sz > len(heap):
            if res["cms_valid"] is None:
                res["errors"].append("CMS x-signature offset/size out of bounds")
                res["cms_valid"] = False
        elif xstyle != "CMS":
            res["errors"].append(f"unsupported <x-signature> style: {xstyle}")
            res["cms_valid"] = False
        else:
            cms_der = heap[x_off:x_off + x_sz]
            try:
                xsig_certs = _extract_certs_from_sig_el(xsig_el)
            except (binascii.Error, ValueError) as e:
                res["errors"].append(f"invalid base64 certificate in <x-signature>: {e}")
                xsig_certs = []
            if not certs_der:
                certs_der = list(xsig_certs)

            # Extract and verify RFC 3161 timestamp first so we can use -attime for expired certs
            ts_tok = _extract_timestamp_from_cms(cms_der)
            if ts_tok is not None:
                res["has_timestamp"] = True
                if ca_file:
                    try:
                        signer_sig_bytes = _extract_signer_signature_from_cms(cms_der)
                        ts_ok, ts_err = _verify_timestamp_token_against_data(ts_tok, signer_sig_bytes, ca_file)
                    except SigningError as e:
                        ts_ok, ts_err = False, str(e)
                    res["timestamp_valid"] = ts_ok
                    if not ts_ok:
                        res["errors"].append(f"RFC 3161 timestamp verification failed: {ts_err}")
                    else:
                        try:
                            ts_attime = _parse_tst_info(ts_tok)["gen_time"]
                        except SigningError as e:
                            res["warnings"].append(f"could not parse timestamp genTime: {e}")

            ok_cms, cms_err, cms_signer_der = _verify_cms_sig(
                actual_digest, cms_der, ca_file=ca_file, attime=ts_attime,
            )
            res["cms_valid"] = ok_cms
            if not ok_cms:
                res["errors"].append(f"CMS signature verification failed: {cms_err}")
            elif cms_signer_der is not None:
                # Tie displayed cert & checks to actual CMS signer certificate
                if xml_rsa_certs and xml_rsa_certs[0] != cms_signer_der:
                    res["errors"].append("CMS signer certificate does not match XML <signature> X509Certificate leaf")
                if xsig_certs and xsig_certs[0] != cms_signer_der:
                    res["errors"].append("CMS signer certificate does not match XML <x-signature> X509Certificate leaf")
                # Use actual CMS signer cert as the authoritative leaf for all subsequent checks
                other_certs = [c for c in certs_der[1:] if c != cms_signer_der]
                certs_der = [cms_signer_der] + other_certs

    if require_signature and not (res["has_signature"] or res["has_x_signature"]):
        res["errors"].append("package is unsigned")

    if not ca_file:
        res["trusted"] = False
        if res["has_signature"] or res["has_x_signature"]:
            res["warnings"].append("untrusted: no --ca root provided")
        if check_dev_id and not allow_untrusted:
            res["errors"].append("cannot pass --check-dev-id without --ca trust root (pass --allow-untrusted to override)")

    authoritative_leaf = cms_signer_der if cms_signer_der is not None else (certs_der[0] if certs_der else None)
    if authoritative_leaf is not None:
        res["cert_count"] = len(certs_der)
        try:
            subj, issuer = _cert_subject_issuer(authoritative_leaf)
            res["leaf_subject"] = subj
            res["leaf_issuer"] = issuer
        except SigningError as e:
            res["errors"].append(f"failed to read leaf certificate metadata: {e}")
        if ca_file:
            ch_ok, ch_err = _verify_chain_with_ca(certs_der, ca_file, attime=ts_attime)
            res["chain_valid"] = ch_ok
            if not ch_ok:
                res["errors"].append(f"certificate chain verification failed: {ch_err}")
            elif (not res["has_x_signature"] or res["cms_valid"] is True):
                res["trusted"] = True
        if check_dev_id:
            try:
                has_dev_id, has_cs_eku = _cert_has_dev_id_installer_oids(authoritative_leaf)
            except SigningError as e:
                res["dev_id_eku_valid"] = False
                res["errors"].append(f"failed to parse certificate extensions for Developer ID check: {e}")
            else:
                res["dev_id_eku_valid"] = has_dev_id
                if not has_dev_id:
                    res["errors"].append(
                        f"leaf certificate missing Developer ID Installer OID ({OID_DEV_ID_INSTALLER_EKU} / {OID_DEV_ID_INSTALLER_EXT})"
                    )
                elif not has_cs_eku:
                    res["warnings"].append("leaf certificate lacks generic Code Signing EKU")
    elif check_dev_id:
        res["dev_id_eku_valid"] = False
        res["errors"].append("no leaf certificate present for Developer ID Installer check")

    res["ok"] = (
        res["checksum_valid"]
        and res["members_valid"]
        and not res["errors"]
        and (not require_signature or res["has_signature"] or res["has_x_signature"])
    )
    return res


# ---------- Offline self-test ----------
def _generate_test_pki(work_dir):
    """Generate ephemeral Root CA -> Developer ID CA -> Developer ID Installer (RSA + EC) certs and TSA cert."""
    def gen(args):
        _run_openssl(args)

    # Root CA
    root_key = os.path.join(work_dir, "root.key")
    root_cert = os.path.join(work_dir, "root.pem")
    gen(["genrsa", "-out", root_key, "2048"])
    gen([
        "req", "-x509", "-new", "-nodes",
        "-key", root_key,
        "-sha256", "-days", "365",
        "-subj", "/CN=iNIX Test Root CA/O=iNIX Test/C=US",
        "-addext", "basicConstraints=critical,CA:TRUE",
        "-addext", "keyUsage=critical,keyCertSign,cRLSign",
        "-out", root_cert,
    ])

    # Intermediate CA mimicking Developer ID Certification Authority
    inter_key = os.path.join(work_dir, "inter.key")
    inter_csr = os.path.join(work_dir, "inter.csr")
    inter_cert = os.path.join(work_dir, "inter.pem")
    inter_ext = os.path.join(work_dir, "inter.ext")
    with open(inter_ext, "w", encoding="ascii") as f:
        f.write("basicConstraints=critical,CA:TRUE,pathlen:0\nkeyUsage=critical,keyCertSign,cRLSign\n")
    gen(["genrsa", "-out", inter_key, "2048"])
    gen(["req", "-new", "-key", inter_key, "-subj", "/CN=Developer ID Certification Authority/O=iNIX Test/C=US", "-out", inter_csr])
    gen(["x509", "-req", "-in", inter_csr, "-CA", root_cert, "-CAkey", root_key, "-CAcreateserial", "-days", "365", "-sha256", "-extfile", inter_ext, "-out", inter_cert])

    # Developer ID Installer leaf (RSA-2048) with Apple OID 1.2.840.113635.100.4.13
    leaf_key = os.path.join(work_dir, "leaf.key")
    leaf_csr = os.path.join(work_dir, "leaf.csr")
    leaf_cert = os.path.join(work_dir, "leaf.pem")
    leaf_ext = os.path.join(work_dir, "leaf.ext")
    with open(leaf_ext, "w", encoding="ascii") as f:
        f.write(
            "basicConstraints=CA:FALSE\n"
            "keyUsage=critical,digitalSignature\n"
            f"extendedKeyUsage=codeSigning,{OID_DEV_ID_INSTALLER_EKU}\n"
        )
    gen(["genrsa", "-out", leaf_key, "2048"])
    gen(["req", "-new", "-key", leaf_key, "-subj", "/CN=Developer ID Installer: iNIX Test (TEAM123456)/OU=TEAM123456/O=iNIX Test/C=US", "-out", leaf_csr])
    gen(["x509", "-req", "-in", leaf_csr, "-CA", inter_cert, "-CAkey", inter_key, "-CAcreateserial", "-days", "365", "-sha256", "-extfile", leaf_ext, "-out", leaf_cert])

    # Real-style Developer ID Installer leaf with CRITICAL Apple extension 1.2.840.113635.100.6.1.14
    crit_leaf_key = os.path.join(work_dir, "crit-leaf.key")
    crit_leaf_csr = os.path.join(work_dir, "crit-leaf.csr")
    crit_leaf_cert = os.path.join(work_dir, "crit-leaf.pem")
    crit_leaf_ext = os.path.join(work_dir, "crit-leaf.ext")
    with open(crit_leaf_ext, "w", encoding="ascii") as f:
        f.write(
            "basicConstraints=critical,CA:FALSE\n"
            "keyUsage=critical,digitalSignature\n"
            f"extendedKeyUsage=critical,{OID_DEV_ID_INSTALLER_EKU}\n"
            f"{OID_DEV_ID_INSTALLER_EXT}=critical,ASN1:NULL\n"
        )
    gen(["genrsa", "-out", crit_leaf_key, "2048"])
    gen(["req", "-new", "-key", crit_leaf_key, "-subj", "/CN=Developer ID Installer: iNIX Critical (TEAM123456)/OU=TEAM123456/O=iNIX Test/C=US", "-out", crit_leaf_csr])
    gen(["x509", "-req", "-in", crit_leaf_csr, "-CA", inter_cert, "-CAkey", inter_key, "-CAcreateserial", "-days", "365", "-sha256", "-extfile", crit_leaf_ext, "-out", crit_leaf_cert])

    # Leaf with UNKNOWN critical extension (must be rejected)
    unk_crit_key = os.path.join(work_dir, "unk-crit.key")
    unk_crit_csr = os.path.join(work_dir, "unk-crit.csr")
    unk_crit_cert = os.path.join(work_dir, "unk-crit.pem")
    unk_crit_ext = os.path.join(work_dir, "unk-crit.ext")
    with open(unk_crit_ext, "w", encoding="ascii") as f:
        f.write(
            "basicConstraints=CA:FALSE\n"
            "keyUsage=critical,digitalSignature\n"
            f"extendedKeyUsage=codeSigning,{OID_DEV_ID_INSTALLER_EKU}\n"
            "1.2.3.4.5.6.7.8.9=critical,ASN1:NULL\n"
        )
    gen(["genrsa", "-out", unk_crit_key, "2048"])
    gen(["req", "-new", "-key", unk_crit_key, "-subj", "/CN=Unknown Crit/O=iNIX Test/C=US", "-out", unk_crit_csr])
    gen(["x509", "-req", "-in", unk_crit_csr, "-CA", inter_cert, "-CAkey", inter_key, "-CAcreateserial", "-days", "365", "-sha256", "-extfile", unk_crit_ext, "-out", unk_crit_cert])

    # Developer ID Installer leaf (ECDSA P-256)
    ec_key = os.path.join(work_dir, "ec.key")
    ec_csr = os.path.join(work_dir, "ec.csr")
    ec_cert = os.path.join(work_dir, "ec.pem")
    gen(["ecparam", "-genkey", "-name", "prime256v1", "-noout", "-out", ec_key])
    gen(["req", "-new", "-key", ec_key, "-subj", "/CN=Developer ID Installer: iNIX EC (TEAM123456)/OU=TEAM123456/O=iNIX Test/C=US", "-out", ec_csr])
    gen(["x509", "-req", "-in", ec_csr, "-CA", inter_cert, "-CAkey", inter_key, "-CAcreateserial", "-days", "365", "-sha256", "-extfile", leaf_ext, "-out", ec_cert])

    # Non-Dev-ID leaf with spoofed CN containing the OID string (negative test for exact OID parsing)
    plain_key = os.path.join(work_dir, "plain.key")
    plain_csr = os.path.join(work_dir, "plain.csr")
    plain_cert = os.path.join(work_dir, "plain.pem")
    plain_ext = os.path.join(work_dir, "plain.ext")
    with open(plain_ext, "w", encoding="ascii") as f:
        f.write(
            "basicConstraints=CA:FALSE\n"
            "keyUsage=critical,digitalSignature\n"
            f"extendedKeyUsage=emailProtection,{OID_DEV_ID_INSTALLER_EKU}0\n"
        )
    gen(["genrsa", "-out", plain_key, "2048"])
    gen(["req", "-new", "-key", plain_key, "-subj", f"/CN=Plain {OID_DEV_ID_INSTALLER_EXT}/O=iNIX Test/C=US", "-out", plain_csr])
    gen(["x509", "-req", "-in", plain_csr, "-CA", inter_cert, "-CAkey", inter_key, "-CAcreateserial", "-days", "365", "-sha256", "-extfile", plain_ext, "-out", plain_cert])

    # TSA cert (for offline RFC 3161 test)
    tsa_key = os.path.join(work_dir, "tsa.key")
    tsa_csr = os.path.join(work_dir, "tsa.csr")
    tsa_cert = os.path.join(work_dir, "tsa.pem")
    tsa_ext = os.path.join(work_dir, "tsa.ext")
    with open(tsa_ext, "w", encoding="ascii") as f:
        f.write("basicConstraints=CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=critical,timeStamping\n")
    gen(["genrsa", "-out", tsa_key, "2048"])
    gen(["req", "-new", "-key", tsa_key, "-subj", "/CN=iNIX Test TSA/O=iNIX Test/C=US", "-out", tsa_csr])
    gen(["x509", "-req", "-in", tsa_csr, "-CA", root_cert, "-CAkey", root_key, "-CAcreateserial", "-days", "365", "-sha256", "-extfile", tsa_ext, "-out", tsa_cert])

    chain_file = os.path.join(work_dir, "chain.pem")
    with open(chain_file, "wb") as f:
        f.write(open(inter_cert, "rb").read() + b"\n" + open(root_cert, "rb").read())

    return {
        "root_cert": root_cert,
        "inter_cert": inter_cert,
        "chain_file": chain_file,
        "leaf_key": leaf_key,
        "leaf_cert": leaf_cert,
        "crit_leaf_key": crit_leaf_key,
        "crit_leaf_cert": crit_leaf_cert,
        "unk_crit_key": unk_crit_key,
        "unk_crit_cert": unk_crit_cert,
        "ec_key": ec_key,
        "ec_cert": ec_cert,
        "plain_key": plain_key,
        "plain_cert": plain_cert,
        "tsa_key": tsa_key,
        "tsa_cert": tsa_cert,
    }


def _make_unsigned_pkg(path):
    import sys
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    import archive
    import apple_pkg

    work = os.path.dirname(path)
    app = apple_pkg.fixture(work)
    apple_pkg.write(app, path, product=True, when=1700000001)
    # Sanity-check our unsigned fixture is readable by archive.xar_read
    archive.xar_read(open(path, "rb").read())


def _build_synthetic_xar(toc_xml_bytes, heap_bytes, alg_id=3):
    ct = zlib.compress(toc_xml_bytes, 9)
    header = struct.pack(">4sHHQQI", XAR_MAGIC, XAR_HEADER_SIZE, XAR_VERSION, len(ct), len(toc_xml_bytes), alg_id)
    return header + ct + heap_bytes


def self_test():
    fails = []
    count = 0

    def ok(cond, msg):
        nonlocal count
        count += 1
        print(("ok   " if cond else "FAIL ") + msg)
        if not cond:
            fails.append(msg)

    work = tempfile.mkdtemp(prefix="inix-productsign-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
    try:
        pki = _generate_test_pki(work)
        unsigned = os.path.join(work, "unsigned.pkg")
        _make_unsigned_pkg(unsigned)

        # 1. Unsigned pkg fails require_signature=True, passes require_signature=False
        v_uns = verify_pkg_signature(unsigned, require_signature=True)
        ok(not v_uns["ok"] and v_uns["checksum_valid"] and v_uns["members_valid"], "unsigned package rejected when signature required")
        v_uns_opt = verify_pkg_signature(unsigned, require_signature=False)
        ok(v_uns_opt["ok"] and not v_uns_opt["has_signature"], "unsigned package accepted when signature optional")

        # 2. Sign with RSA + SHA-256 (dual <signature style="RSA"> + <x-signature style="CMS">)
        signed_rsa = os.path.join(work, "signed-rsa.pkg")
        info = sign_pkg(
            unsigned, signed_rsa,
            cert_path=pki["leaf_cert"],
            key_path=pki["leaf_key"],
            chain_path=pki["inter_cert"],
            checksum="sha256",
        )
        ok(info["algorithm"] == "sha256" and info["rsa_size"] > 0 and info["cms_size"] > 0 and info["cert_count"] == 2,
           "RSA SHA-256 signing writes both RSA and CMS signatures with cert chain")

        # Verify Apple xar.h checksum algorithm ID for SHA-256 is 3 (not 2/MD5)
        raw_rsa = open(signed_rsa, "rb").read()
        _, _, _, _, _, hdr_alg = struct.unpack(">4sHHQQI", raw_rsa[:XAR_HEADER_SIZE])
        ok(hdr_alg == 3, f"SHA-256 XAR header algorithm id is 3 (got {hdr_alg})")

        v_rsa = verify_pkg_signature(signed_rsa, ca_file=pki["root_cert"], check_dev_id=True)
        ok(
            v_rsa["ok"]
            and v_rsa["trusted"] is True
            and v_rsa["algorithm"] == "sha256"
            and v_rsa["checksum_valid"]
            and v_rsa["members_valid"]
            and v_rsa["rsa_valid"] is True
            and v_rsa["cms_valid"] is True
            and v_rsa["chain_valid"] is True
            and v_rsa["dev_id_eku_valid"] is True
            and v_rsa["cert_count"] == 2,
            f"RSA SHA-256 signed pkg verifies (errors={v_rsa['errors']})",
        )

        # 3. Verify --check-dev-id fails without --ca unless --allow-untrusted is set
        v_no_ca = verify_pkg_signature(signed_rsa, ca_file=None, check_dev_id=True)
        ok(not v_no_ca["ok"] and v_no_ca["trusted"] is False,
           "--check-dev-id without --ca fails and marks trusted=False")
        v_no_ca_allow = verify_pkg_signature(signed_rsa, ca_file=None, check_dev_id=True, allow_untrusted=True)
        ok(v_no_ca_allow["ok"] and v_no_ca_allow["trusted"] is False and any("untrusted" in w for w in v_no_ca_allow["warnings"]),
           "--check-dev-id without --ca succeeds with allow_untrusted=True and warning")

        # 4. Verify XAR TOC structure contains <signature style="RSA"> and <x-signature style="CMS">
        _, _, toc_bytes, _ = _parse_xar(raw_rsa)
        toc_txt = toc_bytes.decode("utf-8")
        ok('<signature style="RSA">' in toc_txt and '<x-signature style="CMS">' in toc_txt and "<X509Certificate>" in toc_txt,
           "XAR TOC XML contains RSA signature, CMS x-signature, and X509Certificate elements")

        # 5. Sign with RSA + SHA-1 legacy checksum mode (alg id 1) and SHA-512 (alg id 4)
        signed_sha1 = os.path.join(work, "signed-sha1.pkg")
        sign_pkg(
            unsigned, signed_sha1,
            cert_path=pki["leaf_cert"],
            key_path=pki["leaf_key"],
            chain_path=pki["inter_cert"],
            checksum="sha1",
        )
        v_sha1 = verify_pkg_signature(signed_sha1, ca_file=pki["root_cert"], check_dev_id=True)
        ok(v_sha1["ok"] and v_sha1["algorithm"] == "sha1" and v_sha1["rsa_valid"] and v_sha1["cms_valid"],
           f"RSA SHA-1 signed pkg verifies (errors={v_sha1['errors']})")

        signed_sha512 = os.path.join(work, "signed-sha512.pkg")
        sign_pkg(
            unsigned, signed_sha512,
            cert_path=pki["leaf_cert"],
            key_path=pki["leaf_key"],
            chain_path=pki["inter_cert"],
            checksum="sha512",
        )
        _, _, _, _, _, hdr_alg_512 = struct.unpack(">4sHHQQI", open(signed_sha512, "rb").read()[:XAR_HEADER_SIZE])
        v_sha512 = verify_pkg_signature(signed_sha512, ca_file=pki["root_cert"], check_dev_id=True)
        ok(hdr_alg_512 == 4 and v_sha512["ok"] and v_sha512["algorithm"] == "sha512",
           f"RSA SHA-512 signed pkg verifies with alg id 4 (errors={v_sha512['errors']})")

        # 6. Sign with ECDSA P-256 (CMS-only)
        signed_ec = os.path.join(work, "signed-ec.pkg")
        info_ec = sign_pkg(
            unsigned, signed_ec,
            cert_path=pki["ec_cert"],
            key_path=pki["ec_key"],
            chain_path=pki["inter_cert"],
            checksum="sha256",
        )
        v_ec = verify_pkg_signature(signed_ec, ca_file=pki["root_cert"], check_dev_id=True)
        ok(
            info_ec["key_type"] == "ec"
            and info_ec["rsa_size"] == 0
            and v_ec["ok"]
            and v_ec["cms_valid"] is True
            and not v_ec["has_signature"]
            and v_ec["dev_id_eku_valid"] is True,
            f"ECDSA P-256 CMS signed pkg verifies (errors={v_ec['errors']})",
        )

        # 7. Real-style Apple critical extension 1.2.840.113635.100.6.1.14 accepted; unknown critical rejected
        signed_crit = os.path.join(work, "signed-crit.pkg")
        sign_pkg(
            unsigned, signed_crit,
            cert_path=pki["crit_leaf_cert"],
            key_path=pki["crit_leaf_key"],
            chain_path=pki["inter_cert"],
            checksum="sha256",
        )
        v_crit = verify_pkg_signature(signed_crit, ca_file=pki["root_cert"], check_dev_id=True)
        ok(v_crit["ok"] and v_crit["dev_id_eku_valid"] is True and v_crit["chain_valid"] is True,
           f"allow-listed Apple critical extension 1.2.840.113635.100.6.1.14 verifies (errors={v_crit['errors']})")

        signed_unk_crit = os.path.join(work, "signed-unk-crit.pkg")
        sign_pkg(
            unsigned, signed_unk_crit,
            cert_path=pki["unk_crit_cert"],
            key_path=pki["unk_crit_key"],
            chain_path=pki["inter_cert"],
            checksum="sha256",
        )
        v_unk_crit = verify_pkg_signature(signed_unk_crit, ca_file=pki["root_cert"], check_dev_id=True)
        ok(not v_unk_crit["ok"] and any("critical" in e.lower() for e in v_unk_crit["errors"]),
           "unknown critical extension OID rejected")

        # 8. Sign with offline RFC 3161 timestamping (tests signer_digest=sha256 in OpenSSL 3/4)
        signed_ts = os.path.join(work, "signed-ts.pkg")
        info_ts = sign_pkg(
            unsigned, signed_ts,
            cert_path=pki["leaf_cert"],
            key_path=pki["leaf_key"],
            chain_path=pki["inter_cert"],
            checksum="sha256",
            tsa_cert=pki["tsa_cert"],
            tsa_key=pki["tsa_key"],
        )
        v_ts = verify_pkg_signature(signed_ts, ca_file=pki["root_cert"], check_dev_id=True)
        ok(
            info_ts["timestamped"]
            and v_ts["ok"]
            and v_ts["has_timestamp"]
            and v_ts["timestamp_valid"] is True,
            f"RFC 3161 timestamped signed pkg verifies (errors={v_ts['errors']})",
        )

        # 9. Non-Developer-ID leaf with spoofed CN + prefix OID fails exact OID check
        signed_plain = os.path.join(work, "signed-plain.pkg")
        sign_pkg(
            unsigned, signed_plain,
            cert_path=pki["plain_cert"],
            key_path=pki["plain_key"],
            chain_path=pki["inter_cert"],
            checksum="sha256",
        )
        v_plain_ok = verify_pkg_signature(signed_plain, ca_file=pki["root_cert"], check_dev_id=False)
        v_plain_bad = verify_pkg_signature(signed_plain, ca_file=pki["root_cert"], check_dev_id=True)
        ok(v_plain_ok["ok"] and not v_plain_bad["ok"] and v_plain_bad["dev_id_eku_valid"] is False,
           "exact OID check rejects spoofed CN and prefix OID (.4.130)")

        # 10. XML X509Certificate swap attack (CMS signed by plain_cert, XML claims leaf_cert) must fail
        _, _, plain_toc, plain_heap = _parse_xar(open(signed_plain, "rb").read())
        leaf_b64 = _format_b64_cert(load_cert_chain_der(pki["leaf_cert"])[0])
        plain_b64 = _format_b64_cert(load_cert_chain_der(pki["plain_cert"])[0])
        swapped_toc = plain_toc.decode("utf-8").replace(plain_b64, leaf_b64).encode("utf-8")
        # Rebuild XAR with updated TOC checksum matching swapped TOC (attacker controls XML)
        swapped_ct = zlib.compress(swapped_toc, 9)
        swapped_dig = hashlib.sha256(swapped_ct).digest()
        swapped_heap = swapped_dig + plain_heap[32:]
        swapped_pkg = os.path.join(work, "swapped-xml-cert.pkg")
        with open(swapped_pkg, "wb") as f:
            f.write(struct.pack(">4sHHQQI", XAR_MAGIC, XAR_HEADER_SIZE, XAR_VERSION, len(swapped_ct), len(swapped_toc), 3) + swapped_ct + swapped_heap)
        v_swap = verify_pkg_signature(swapped_pkg, ca_file=pki["root_cert"], check_dev_id=True)
        ok(not v_swap["ok"], "XML X509Certificate swap attack rejected")

        # 11. Tamper tests: flip 1 byte in TOC, payload, RSA sig, and CMS sig
        base = bytearray(raw_rsa)
        _, hs, _, clen, _, _ = struct.unpack(">4sHHQQI", base[:XAR_HEADER_SIZE])

        tamper_toc = bytearray(base)
        tamper_toc[hs + clen // 2] ^= 0x01
        p_toc = os.path.join(work, "tamper-toc.pkg")
        open(p_toc, "wb").write(tamper_toc)
        ok(not verify_pkg_signature(p_toc, ca_file=pki["root_cert"])["ok"], "tampered TOC byte detected")

        tamper_pay = bytearray(base)
        tamper_pay[-10] ^= 0x01
        p_pay = os.path.join(work, "tamper-pay.pkg")
        open(p_pay, "wb").write(tamper_pay)
        ok(not verify_pkg_signature(p_pay, ca_file=pki["root_cert"])["ok"], "tampered payload byte detected")

        tamper_rsa = bytearray(base)
        tamper_rsa[hs + clen + 32 + 5] ^= 0x01
        p_rsa = os.path.join(work, "tamper-rsa.pkg")
        open(p_rsa, "wb").write(tamper_rsa)
        v_trsa = verify_pkg_signature(p_rsa, ca_file=pki["root_cert"])
        ok(not v_trsa["ok"] and v_trsa["rsa_valid"] is False, "tampered RSA signature byte detected")

        tamper_cms = bytearray(base)
        tamper_cms[hs + clen + 32 + 256 + 20] ^= 0x01
        p_cms = os.path.join(work, "tamper-cms.pkg")
        open(p_cms, "wb").write(tamper_cms)
        v_tcms = verify_pkg_signature(p_cms, ca_file=pki["root_cert"])
        ok(not v_tcms["ok"] and v_tcms["cms_valid"] is False, "tampered CMS signature byte detected")

        # 12. Checksumless member must be rejected
        nock_data = b"hello payload"
        nock_toc = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<xar><toc>'
            '<checksum style="sha256"><offset>0</offset><size>32</size></checksum>'
            f'<file id="1"><name>foo</name><type>file</type><data><length>{len(nock_data)}</length><offset>32</offset><size>{len(nock_data)}</size></data></file>'
            '</toc></xar>'
        ).encode("utf-8")
        nock_ct = zlib.compress(nock_toc, 9)
        nock_dig = hashlib.sha256(nock_ct).digest()
        nock_pkg = os.path.join(work, "nock.pkg")
        open(nock_pkg, "wb").write(
            struct.pack(">4sHHQQI", XAR_MAGIC, XAR_HEADER_SIZE, XAR_VERSION, len(nock_ct), len(nock_toc), 3)
            + nock_ct + nock_dig + nock_data
        )
        v_nock = verify_pkg_signature(nock_pkg, require_signature=False)
        ok(not v_nock["ok"] and not v_nock["members_valid"], "checksumless member rejected")

        # 13. Preserve <ea> blob, verify <ea> checksums, and detect 1-byte <ea> tamper
        ea_data = b"extended-attr-blob"
        file_data = b"file-body-bytes"
        ea_toc = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<xar><toc>'
            '<checksum style="sha256"><offset>0</offset><size>32</size></checksum>'
            '<file id="1"><name>with-ea</name><type>file</type>'
            f'<ea id="1"><name>com.apple.test</name><length>{len(ea_data)}</length><offset>32</offset><size>{len(ea_data)}</size>'
            f'<extracted-checksum style="sha256">{hashlib.sha256(ea_data).hexdigest()}</extracted-checksum>'
            f'<archived-checksum style="sha256">{hashlib.sha256(ea_data).hexdigest()}</archived-checksum>'
            '</ea>'
            f'<data><length>{len(file_data)}</length><offset>{32 + len(ea_data)}</offset><size>{len(file_data)}</size>'
            f'<extracted-checksum style="sha256">{hashlib.sha256(file_data).hexdigest()}</extracted-checksum>'
            f'<archived-checksum style="sha256">{hashlib.sha256(file_data).hexdigest()}</archived-checksum>'
            '</data></file></toc></xar>'
        ).encode("utf-8")
        ea_ct = zlib.compress(ea_toc, 9)
        ea_pkg = os.path.join(work, "ea-in.pkg")
        open(ea_pkg, "wb").write(
            struct.pack(">4sHHQQI", XAR_MAGIC, XAR_HEADER_SIZE, XAR_VERSION, len(ea_ct), len(ea_toc), 3)
            + ea_ct + hashlib.sha256(ea_ct).digest() + ea_data + file_data
        )
        ea_signed = os.path.join(work, "ea-signed.pkg")
        sign_pkg(ea_pkg, ea_signed, cert_path=pki["leaf_cert"], key_path=pki["leaf_key"], chain_path=pki["inter_cert"])
        ea_raw = open(ea_signed, "rb").read()
        _, _, ea_s_toc, ea_s_heap = _parse_xar(ea_raw)
        ea_root = ET.fromstring(ea_s_toc.decode("utf-8"))
        ea_el = ea_root.find(".//ea")
        ea_off = int(ea_el.findtext("offset"))
        ea_len = int(ea_el.findtext("length"))
        v_ea_ok = verify_pkg_signature(ea_signed, ca_file=pki["root_cert"], check_dev_id=True)
        ok(ea_s_heap[ea_off:ea_off + ea_len] == ea_data and v_ea_ok["ok"],
           f"<ea> heap blob preserved, offset shifted, and verified (errors={v_ea_ok['errors']})")

        # B3: 1-byte tamper in <ea> blob must fail verification
        _, ea_hs, _, ea_clen, _, _ = struct.unpack(">4sHHQQI", ea_raw[:XAR_HEADER_SIZE])
        ea_tamper = bytearray(ea_raw)
        ea_tamper[ea_hs + ea_clen + ea_off + 2] ^= 0x01
        ea_tamper_pkg = os.path.join(work, "ea-tamper.pkg")
        open(ea_tamper_pkg, "wb").write(ea_tamper)
        v_ea_bad = verify_pkg_signature(ea_tamper_pkg, ca_file=pki["root_cert"], check_dev_id=True)
        ok(not v_ea_bad["ok"] and not v_ea_bad["members_valid"], "1-byte <ea> tamper rejected")

        # Damaged input XAR rejected by sign_pkg
        damaged_ok = False
        try:
            sign_pkg(p_toc, os.path.join(work, "should-fail.pkg"), cert_path=pki["leaf_cert"], key_path=pki["leaf_key"])
        except SigningError:
            damaged_ok = True
        ok(damaged_ok, "sign_pkg rejects damaged input XAR with bad TOC checksum")

        # 14. TSA URL scheme validation rejects file://
        bad_tsa_ok = False
        try:
            request_timestamp_token(hashlib.sha256(b"x").digest(), algo="sha256", tsa_url="file:///etc/passwd")
        except SigningError:
            bad_tsa_ok = True
        ok(bad_tsa_ok, "request_timestamp_token rejects file:// TSA URL")

        # 15. Bounded TOC decompression rejects oversized ulen header
        bomb_hdr = struct.pack(">4sHHQQI", XAR_MAGIC, XAR_HEADER_SIZE, XAR_VERSION, 8, MAX_TOC_BYTES + 1, 3) + b"\x00" * 8
        bomb_pkg = os.path.join(work, "bomb.pkg")
        open(bomb_pkg, "wb").write(bomb_hdr)
        v_bomb = verify_pkg_signature(bomb_pkg, require_signature=False)
        ok(not v_bomb["ok"] and v_bomb["errors"], "oversized TOC header rejected before decompression")

        # 16. Malformed XML, invalid UTF-8, and unknown hash name return structured ok=False (no traceback)
        bad_xml_pkg = os.path.join(work, "bad-xml.pkg")
        bad_xml = b"<not-closed"
        open(bad_xml_pkg, "wb").write(_build_synthetic_xar(bad_xml, hashlib.sha256(zlib.compress(bad_xml, 9)).digest()))
        v_bad_xml = verify_pkg_signature(bad_xml_pkg, require_signature=False)
        ok(not v_bad_xml["ok"] and v_bad_xml["errors"], "malformed XML TOC returns structured ok=False")

        bad_utf8_pkg = os.path.join(work, "bad-utf8.pkg")
        bad_utf8 = b"\xff\xfe\xfd"
        open(bad_utf8_pkg, "wb").write(_build_synthetic_xar(bad_utf8, hashlib.sha256(zlib.compress(bad_utf8, 9)).digest()))
        v_bad_utf8 = verify_pkg_signature(bad_utf8_pkg, require_signature=False)
        ok(not v_bad_utf8["ok"] and v_bad_utf8["errors"], "invalid UTF-8 TOC returns structured ok=False")

        bad_alg_toc = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<xar><toc><checksum style="sha256"><offset>0</offset><size>32</size></checksum>'
            '<file id="1"><name>x</name><type>file</type><data><length>1</length><offset>32</offset><size>1</size>'
            '<extracted-checksum style="bogus-hash">00</extracted-checksum>'
            '</data></file></toc></xar>'
        ).encode("utf-8")
        bad_alg_ct = zlib.compress(bad_alg_toc, 9)
        bad_alg_pkg = os.path.join(work, "bad-alg.pkg")
        open(bad_alg_pkg, "wb").write(
            struct.pack(">4sHHQQI", XAR_MAGIC, XAR_HEADER_SIZE, XAR_VERSION, len(bad_alg_ct), len(bad_alg_toc), 3)
            + bad_alg_ct + hashlib.sha256(bad_alg_ct).digest() + b"x"
        )
        v_bad_alg = verify_pkg_signature(bad_alg_pkg, require_signature=False)
        ok(not v_bad_alg["ok"] and not v_bad_alg["members_valid"], "unknown member hash name returns structured ok=False")

        # 17. BER indefinite-length CMS TLV parsing sanity check
        inner = _der(0x02, b"\x01")
        ber_seq = b"\x30\x80" + inner + b"\x00\x00"
        bt, bs, be, bnxt = _der_read_tlv_full(ber_seq, 0)
        ok(bt == 0x30 and ber_seq[bs:be] == inner and bnxt == len(ber_seq), "BER indefinite-length SEQUENCE parsed cleanly")

        # 18. B2: shake_128 checksum style rejected cleanly with structured ok=False
        shake_toc = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<xar><toc><checksum style="sha256"><offset>0</offset><size>32</size></checksum>'
            '<file id="1"><name>x</name><type>file</type><data><length>1</length><offset>32</offset><size>1</size>'
            '<extracted-checksum style="shake_128">00</extracted-checksum>'
            '</data></file></toc></xar>'
        ).encode("utf-8")
        shake_ct = zlib.compress(shake_toc, 9)
        shake_pkg = os.path.join(work, "shake.pkg")
        open(shake_pkg, "wb").write(
            struct.pack(">4sHHQQI", XAR_MAGIC, XAR_HEADER_SIZE, XAR_VERSION, len(shake_ct), len(shake_toc), 3)
            + shake_ct + hashlib.sha256(shake_ct).digest() + b"x"
        )
        v_shake = verify_pkg_signature(shake_pkg, require_signature=False)
        ok(not v_shake["ok"] and not v_shake["members_valid"] and any("shake_128" in e for e in v_shake["errors"]),
           "shake_128 checksum style rejected cleanly")

        # 19. B2: deeply nested BER triggers depth guard (SigningError, not RecursionError)
        deep_ber = b"\x30\x80" * (MAX_ASN1_DEPTH + 10) + b"\x02\x01\x01" + b"\x00\x00" * (MAX_ASN1_DEPTH + 10)
        depth_caught = False
        try:
            _der_read_tlv_full(deep_ber, 0)
        except SigningError:
            depth_caught = True
        ok(depth_caught, "deeply nested BER raises SigningError instead of RecursionError")

        deep_toc = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<xar><toc><checksum style="sha256"><offset>0</offset><size>32</size></checksum>'
            f'<x-signature style="CMS"><offset>32</offset><size>{len(deep_ber)}</size></x-signature>'
            '</toc></xar>'
        ).encode("utf-8")
        deep_ct = zlib.compress(deep_toc, 9)
        deep_pkg = os.path.join(work, "deep-ber.pkg")
        open(deep_pkg, "wb").write(
            struct.pack(">4sHHQQI", XAR_MAGIC, XAR_HEADER_SIZE, XAR_VERSION, len(deep_ct), len(deep_toc), 3)
            + deep_ct + hashlib.sha256(deep_ct).digest() + deep_ber
        )
        v_deep = verify_pkg_signature(deep_pkg, ca_file=pki["root_cert"])
        ok(not v_deep["ok"] and v_deep["cms_valid"] is False, "deeply nested BER in CMS returns structured ok=False")

        # 20. B1: expired TSA cert verifies when TSTInfo genTime is within TSA validity window
        exp_root_key = os.path.join(work, "exp-root.key")
        exp_root_cert = os.path.join(work, "exp-root.pem")
        _run_openssl(["genrsa", "-out", exp_root_key, "2048"])
        _run_openssl([
            "req", "-x509", "-new", "-nodes",
            "-key", exp_root_key, "-sha256",
            "-not_before", "20190101000000Z", "-not_after", "20350101000000Z",
            "-subj", "/CN=iNIX Exp Test Root CA/O=iNIX Test/C=US",
            "-addext", "basicConstraints=critical,CA:TRUE",
            "-addext", "keyUsage=critical,keyCertSign,cRLSign",
            "-out", exp_root_cert,
        ])
        exp_tsa_key = os.path.join(work, "exp-tsa.key")
        exp_tsa_csr = os.path.join(work, "exp-tsa.csr")
        exp_tsa_cert = os.path.join(work, "exp-tsa.pem")
        exp_tsa_ext = os.path.join(work, "exp-tsa.ext")
        with open(exp_tsa_ext, "w", encoding="ascii") as f:
            f.write("basicConstraints=CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=critical,timeStamping\n")
        _run_openssl(["genrsa", "-out", exp_tsa_key, "2048"])
        _run_openssl(["req", "-new", "-key", exp_tsa_key, "-subj", "/CN=iNIX Expired TSA/O=iNIX Test/C=US", "-out", exp_tsa_csr])
        _run_openssl([
            "x509", "-req", "-in", exp_tsa_csr,
            "-CA", exp_root_cert, "-CAkey", exp_root_key, "-CAcreateserial",
            "-not_before", "20200101000000Z", "-not_after", "20210101000000Z",
            "-sha256", "-extfile", exp_tsa_ext, "-out", exp_tsa_cert,
        ])
        sample_data = b"inix-expired-tsa-test"
        sample_dig = hashlib.sha256(sample_data).digest()
        sha256_alg_id = _der(0x30, _der(0x06, _oid_bytes("2.16.840.1.101.3.4.2.1")), b"\x05\x00")
        msg_imprint = _der(0x30, sha256_alg_id, _der(0x04, sample_dig))
        tst_info_der = _der(
            0x30,
            _der(0x02, b"\x01"),                       # version 1
            _der(0x06, _oid_bytes("1.2.3.4.1")),       # policy
            msg_imprint,                               # messageImprint
            _der(0x02, b"\x01"),                       # serialNumber
            _der(0x18, b"20200601000000Z"),            # genTime inside 2020-2021 window
        )
        # Build a valid RFC 3161 TimeStampToken with id-aa-signingCertificateV2 signed by exp_tsa_key
        exp_tsa_der = _run_openssl(["x509", "-in", exp_tsa_cert, "-outform", "DER"])
        ess_cert_id_v2 = _der(0x30, _der(0x04, hashlib.sha256(exp_tsa_der).digest()))
        signing_cert_v2 = _der(0x30, _der(0x30, ess_cert_id_v2))
        signed_attrs_set = _der(
            0x31,
            _der(0x30, _der(0x06, _oid_bytes("1.2.840.113549.1.9.3")), _der(0x31, _der(0x06, OID_CT_TST_INFO))),
            _der(0x30, _der(0x06, _oid_bytes("1.2.840.113549.1.9.4")), _der(0x31, _der(0x04, hashlib.sha256(tst_info_der).digest()))),
            _der(0x30, _der(0x06, _oid_bytes("1.2.840.113549.1.9.16.2.47")), _der(0x31, signing_cert_v2)),
        )
        # Sign the DER SET of signedAttrs with exp_tsa_key (SHA-256)
        sa_path = os.path.join(work, "sa.der")
        with open(sa_path, "wb") as f:
            f.write(signed_attrs_set)
        sa_sig = _run_openssl(["dgst", "-sha256", "-sign", exp_tsa_key, sa_path])
        # Extract issuer and serialNumber from exp_tsa_der TBSCertificate
        _, t_s, t_e = _der_read_tlv(exp_tsa_der, 0)
        t_kids = _der_children(exp_tsa_der, t_s, t_e)
        _, tbs_s, tbs_e = t_kids[0][0], t_kids[0][2], t_kids[0][3]
        tbs_kids = _der_children(exp_tsa_der, tbs_s, tbs_e)
        serial_tlv = exp_tsa_der[tbs_kids[1][1]:tbs_kids[1][3]]
        issuer_tlv = exp_tsa_der[tbs_kids[3][1]:tbs_kids[3][3]]
        sid_tlv = _der(0x30, issuer_tlv, serial_tlv)
        signed_attrs_implicit = bytes([0xA0]) + signed_attrs_set[1:]
        rsa_alg_id = _der(0x30, _der(0x06, _oid_bytes("1.2.840.113549.1.1.1")), b"\x05\x00")
        signer_info = _der(
            0x30,
            _der(0x02, b"\x01"),
            sid_tlv,
            sha256_alg_id,
            signed_attrs_implicit,
            rsa_alg_id,
            _der(0x04, sa_sig),
        )
        signed_data = _der(
            0x30,
            _der(0x02, b"\x03"),
            _der(0x31, sha256_alg_id),
            _der(0x30, _der(0x06, OID_CT_TST_INFO), _der(0xA0, _der(0x04, tst_info_der))),
            _der(0xA0, exp_tsa_der),
            _der(0x31, signer_info),
        )
        exp_tok_der = _der(0x30, _der(0x06, OID_CONTENT_TYPE_SIGNED_DATA), _der(0xA0, signed_data))
        exp_ok, exp_err = _verify_timestamp_token_against_data(exp_tok_der, sample_data, exp_root_cert)
        ok(exp_ok, f"expired TSA cert verifies at TSTInfo genTime via -attime (err={exp_err})")

        # Verify negative: without -attime, openssl ts -verify MUST reject the expired TSA cert
        exp_tok_path = os.path.join(work, "exp-ts.tok")
        exp_data_path = os.path.join(work, "exp-data.bin")
        exp_empty_ca = os.path.join(work, "exp-empty-ca")
        os.makedirs(exp_empty_ca, exist_ok=True)
        open(exp_tok_path, "wb").write(exp_tok_der)
        open(exp_data_path, "wb").write(sample_data)
        r_no_attime = subprocess.run(
            ["openssl", "ts", "-verify", "-in", exp_tok_path, "-token_in", "-data", exp_data_path, "-CAfile", exp_root_cert, "-CApath", exp_empty_ca],
            capture_output=True,
            env=_sanitized_openssl_env(),
        )
        ok(r_no_attime.returncode != 0, "expired TSA cert is rejected without -attime (confirms test validity)")

        # Out-of-range genTime (year 1999) rejected before calling openssl ts -verify
        bad_tst_der = _der(
            0x30,
            _der(0x02, b"\x01"),
            _der(0x06, _oid_bytes("1.2.3.4.1")),
            msg_imprint,
            _der(0x02, b"\x01"),
            _der(0x18, b"19990101000000Z"),
        )
        bad_tst_path = os.path.join(work, "bad-tst.der")
        bad_tok_path = os.path.join(work, "bad-ts.tok")
        with open(bad_tst_path, "wb") as f:
            f.write(bad_tst_der)
        _run_openssl([
            "cms", "-sign", "-binary", "-nodetach", "-md", "sha256",
            "-econtent_type", "1.2.840.113549.1.9.16.1.4",
            "-signer", exp_tsa_cert, "-inkey", exp_tsa_key,
            "-in", bad_tst_path, "-outform", "DER", "-out", bad_tok_path,
            "-nosmimecap",
        ])
        bad_ts_ok, bad_ts_err = _verify_timestamp_token_against_data(open(bad_tok_path, "rb").read(), sample_data, exp_root_cert)
        ok(not bad_ts_ok and "range" in bad_ts_err, "out-of-range TSTInfo genTime rejected")

        # 21. R3-1: malformed genTime (bad month, non-ASCII byte) and huge OID arc rejected cleanly
        def _wrap_tst_token(tst_bytes):
            sd = _der(
                0x30,
                _der(0x02, b"\x03"),
                _der(0x31, sha256_alg_id),
                _der(0x30, _der(0x06, OID_CT_TST_INFO), _der(0xA0, _der(0x04, tst_bytes))),
                _der(0x31),
            )
            return _der(0x30, _der(0x06, OID_CONTENT_TYPE_SIGNED_DATA), _der(0xA0, sd))

        bad_month_tst = _der(
            0x30, _der(0x02, b"\x01"), _der(0x06, _oid_bytes("1.2.3.4.1")),
            msg_imprint, _der(0x02, b"\x01"), _der(0x18, b"20201301000000Z"),
        )
        bm_ok, bm_err = _verify_timestamp_token_against_data(_wrap_tst_token(bad_month_tst), sample_data, exp_root_cert)
        ok(not bm_ok and "invalid TSTInfo" in bm_err, "bad month in TSTInfo genTime returns clean failure")

        non_ascii_tst = _der(
            0x30, _der(0x02, b"\x01"), _der(0x06, _oid_bytes("1.2.3.4.1")),
            msg_imprint, _der(0x02, b"\x01"), _der(0x18, b"2020060100000\xffZ"),
        )
        na_ok, na_err = _verify_timestamp_token_against_data(_wrap_tst_token(non_ascii_tst), sample_data, exp_root_cert)
        ok(not na_ok and "invalid TSTInfo" in na_err, "non-ASCII byte in TSTInfo genTime returns clean failure")

        huge_oid_bytes = b"\x2a" + b"\x81" * 2000 + b"\x01"
        huge_oid_caught = False
        try:
            _decode_oid(huge_oid_bytes)
        except SigningError:
            huge_oid_caught = True
        ok(huge_oid_caught, "_decode_oid rejects huge OID arc with SigningError")

        huge_alg_id = _der(0x30, _der(0x06, huge_oid_bytes), b"\x05\x00")
        huge_imprint = _der(0x30, huge_alg_id, _der(0x04, sample_dig))
        huge_oid_tst = _der(
            0x30, _der(0x02, b"\x01"), _der(0x06, _oid_bytes("1.2.3.4.1")),
            huge_imprint, _der(0x02, b"\x01"), _der(0x18, b"20200601000000Z"),
        )
        ho_ok, ho_err = _verify_timestamp_token_against_data(_wrap_tst_token(huge_oid_tst), sample_data, exp_root_cert)
        ok(not ho_ok and "invalid TSTInfo" in ho_err, "huge OID arc in TSTInfo returns clean failure")

    finally:
        shutil.rmtree(work, ignore_errors=True)

    print(f"{count - len(fails)} of {count} checks hold")
    return 1 if fails else 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--self-test", action="store_true")
    sub = p.add_subparsers(dest="cmd")

    s = sub.add_parser("sign", help="Sign a flat .pkg (XAR) archive")
    s.add_argument("input")
    s.add_argument("output")
    s.add_argument("--cert", required=True, help="Leaf signing certificate (PEM or DER)")
    s.add_argument("--key", required=True, help="Private key matching --cert (PEM)")
    s.add_argument("--chain", help="Intermediate/root certificate chain file (PEM or DER)")
    s.add_argument("--checksum", choices=("sha256", "sha512", "sha1"), default="sha256")
    s.add_argument("--tsa-url", help="RFC 3161 Timestamp Authority URL (http/https only)")

    v = sub.add_parser("verify", help="Verify a flat .pkg (XAR) signature and trust chain")
    v.add_argument("pkg")
    v.add_argument("--ca", help="Trusted root CA bundle (PEM)")
    v.add_argument("--check-dev-id", action="store_true", help="Require Developer ID Installer OID")
    v.add_argument("--allow-unsigned", action="store_true", help="Do not fail if package has no signature")
    v.add_argument("--allow-untrusted", action="store_true", help="Allow --check-dev-id without --ca trust root")

    args = p.parse_args(argv)
    if args.self_test:
        return self_test()
    if args.cmd == "sign":
        info = sign_pkg(
            args.input,
            args.output,
            cert_path=args.cert,
            key_path=args.key,
            chain_path=args.chain,
            checksum=args.checksum,
            tsa_url=args.tsa_url,
        )
        print(
            f"signed {args.output}: alg={info['algorithm']} key={info['key_type']} "
            f"rsa={info['rsa_size']}B cms={info['cms_size']}B certs={info['cert_count']} "
            f"timestamped={info['timestamped']}"
        )
        return 0
    if args.cmd == "verify":
        r = verify_pkg_signature(
            args.pkg,
            ca_file=args.ca,
            check_dev_id=args.check_dev_id,
            require_signature=not args.allow_unsigned,
            allow_untrusted=args.allow_untrusted,
        )
        status = "OK" if r["ok"] else "FAIL"
        print(
            f"{status} {args.pkg}: alg={r['algorithm']} cksum={r['checksum_valid']} "
            f"members={r['members_valid']} rsa={r['rsa_valid']} cms={r['cms_valid']} "
            f"ts={r['has_timestamp']}/{r['timestamp_valid']} trusted={r['trusted']} "
            f"chain={r['chain_valid']} dev_id={r['dev_id_eku_valid']}"
        )
        for e in r["errors"]:
            print("  error: " + e)
        for w in r["warnings"]:
            print("  warn:  " + w)
        return 0 if r["ok"] else 1
    p.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
