"""Linux-native productsign and .pkg signature verifier for flat XAR packages (mo-df629g).

Signs flat macOS installer packages (.pkg / XAR) with:
  - <signature style="RSA"> (raw PKCS#1 v1.5 signature over the TOC digest)
  - <x-signature style="CMS"> (DER-encoded CMS SignedData over the TOC digest)
  - <X509Certificate> chain embedded in XAR TOC XML (leaf first, then intermediates/root)
  - SHA-256 (default) or SHA-1 XAR TOC checksum and exact heap offset recalculation
  - Optional RFC 3161 timestamping embedded as id-aa-timeStampToken unsigned attribute in CMS

Also verifies signed .pkg archives completely offline on Linux using the Python standard
library plus the openssl CLI.
"""
import argparse
import base64
import hashlib
import os
import re
import shutil
import struct
import subprocess
import tempfile
import urllib.request
import xml.etree.ElementTree as ET
import zlib

XAR_MAGIC = b"xar!"
XAR_HEADER_SIZE = 28
XAR_VERSION = 1

CKSUM_ALGS = {
    1: ("sha1", 20),
    2: ("sha256", 32),
}
CKSUM_NAME_TO_ID = {name: cid for cid, (name, _) in CKSUM_ALGS.items()}

XMLDSIG_NS = "http://www.w3.org/2000/09/xmldsig#"

# Apple Developer ID Installer OIDs
OID_DEV_ID_INSTALLER_EXT = "1.2.840.113635.100.6.1.14"
OID_DEV_ID_INSTALLER_EKU = "1.2.840.113635.100.4.14"
OID_CODE_SIGNING_EKU = "1.3.6.1.5.5.7.3.3"
OID_TIME_STAMP_TOKEN_BYTES = bytes.fromhex("2a864886f70d010910020e")  # 1.2.840.113549.1.9.16.2.14
OID_CONTENT_TYPE_SIGNED_DATA = bytes.fromhex("2a864886f70d010702")
OID_UNSIGNED_ATTRS_TAG = 0xA1


class SigningError(RuntimeError):
    """Raised when signing, timestamping, or XAR manipulation fails."""


# ---------- Minimal DER helpers ----------
def _der_len(n):
    if n < 0x80:
        return bytes([n])
    b = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(b)]) + b


def _der(tag, *parts):
    body = b"".join(parts)
    return bytes([tag]) + _der_len(len(body)) + body


def _der_read_tlv(data, offset=0):
    if offset >= len(data):
        raise SigningError("DER truncated at offset %d" % offset)
    tag = data[offset]
    if offset + 1 >= len(data):
        raise SigningError("DER missing length at offset %d" % offset)
    first = data[offset + 1]
    pos = offset + 2
    if first < 0x80:
        length = first
    elif first == 0x80:
        raise SigningError("indefinite-length DER not supported at offset %d" % offset)
    else:
        nbytes = first & 0x7F
        if pos + nbytes > len(data):
            raise SigningError("DER length overflows buffer at offset %d" % offset)
        length = int.from_bytes(data[pos:pos + nbytes], "big")
        pos += nbytes
    end = pos + length
    if end > len(data):
        raise SigningError("DER element overflows buffer at offset %d" % offset)
    return tag, pos, end


def _der_children(data, start, end):
    out = []
    pos = start
    while pos < end:
        t, cs, ce = _der_read_tlv(data, pos)
        out.append((t, pos, cs, ce))
        pos = ce
    return out


# ---------- Certificate helpers ----------
def _run_openssl(args, input_bytes=None):
    r = subprocess.run(["openssl", *args], input=input_bytes, capture_output=True)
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


def _cert_text(cert_der):
    return _run_openssl(["x509", "-inform", "DER", "-noout", "-text"], cert_der).decode("utf-8", errors="replace")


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


def _cert_has_dev_id_installer_oids(cert_der):
    """Return (has_dev_id_oid, has_code_signing_eku)."""
    text = _cert_text(cert_der)
    has_dev_id = (
        OID_DEV_ID_INSTALLER_EXT in text
        or OID_DEV_ID_INSTALLER_EKU in text
        or _oid_bytes(OID_DEV_ID_INSTALLER_EXT) in cert_der
        or _oid_bytes(OID_DEV_ID_INSTALLER_EKU) in cert_der
    )
    has_cs_eku = (
        "Code Signing" in text
        or OID_CODE_SIGNING_EKU in text
        or _oid_bytes(OID_CODE_SIGNING_EKU) in cert_der
    )
    return has_dev_id, has_cs_eku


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
    status_val = int.from_bytes(ts_resp_der[st_kids[0][2]:st_kids[0][3]], "big")
    if status_val not in (0, 1):
        raise SigningError(f"TSA returned non-success status {status_val}")
    _, tok_start, _, tok_end = kids[1]
    return ts_resp_der[tok_start:tok_end]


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
digests = sha256, sha1
default_policy = 1.2.3.4.1
other_policies = 1.2.3.4.5.6
accuracy = secs:1
clock_precision_digits = 0
ordering = yes
tsa_name = yes
ess_cert_id_chain = no
""")
    return cfg


def request_timestamp_token(
    digest_bytes,
    algo="sha256",
    tsa_url=None,
    tsa_cert=None,
    tsa_key=None,
    timeout=15,
):
    """Build an RFC 3161 TimeStampReq for digest_bytes and return TimeStampToken DER.

    Either tsa_url (HTTP POST) or local offline (tsa_cert, tsa_key) must be supplied.
    """
    if not tsa_url and not (tsa_cert and tsa_key):
        raise SigningError("either tsa_url or (tsa_cert, tsa_key) is required for timestamping")

    work = tempfile.mkdtemp(prefix="inix-tsa-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
    try:
        req_path = os.path.join(work, "ts.req")
        _run_openssl([
            "ts", "-query",
            "-digest", digest_bytes.hex(),
            f"-{algo}",
            "-cert",
            "-no_nonce",
            "-out", req_path,
        ])
        if tsa_url:
            req_bytes = open(req_path, "rb").read()
            req = urllib.request.Request(
                tsa_url,
                data=req_bytes,
                headers={"Content-Type": "application/timestamp-query"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                ts_resp_der = resp.read()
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
        return _extract_ts_token_from_resp(ts_resp_der)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _embed_timestamp_in_cms(cms_der, ts_token_der):
    """Attach an RFC 3161 TimeStampToken as unsignedAttr in the first SignerInfo of CMS SignedData."""
    # ContentInfo ::= SEQUENCE { contentType OID, [0] EXPLICIT SignedData }
    _, ci_s, ci_e = _der_read_tlv(cms_der, 0)
    ci_kids = _der_children(cms_der, ci_s, ci_e)
    if len(ci_kids) != 2 or cms_der[ci_kids[0][2]:ci_kids[0][3]] != OID_CONTENT_TYPE_SIGNED_DATA:
        raise SigningError("CMS blob is not ContentInfo(SignedData)")
    ct_tag, _, ct_s, ct_e = ci_kids[1]
    if ct_tag != 0xA0:
        raise SigningError("CMS SignedData wrapper missing [0] tag")

    # SignedData ::= SEQUENCE { version, digestAlgorithms, encapContentInfo, [0] certs?, [1] crls?, signerInfos }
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

    # First SignerInfo ::= SEQUENCE { ... [1] IMPLICIT unsignedAttrs OPTIONAL }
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
        _, ci_s, ci_e = _der_read_tlv(cms_der, 0)
        ci_kids = _der_children(cms_der, ci_s, ci_e)
        _, _, ct_s, _ = ci_kids[1]
        _, sd_s, sd_e = _der_read_tlv(cms_der, ct_s)
        sd_kids = _der_children(cms_der, sd_s, sd_e)
        _, _, sis_s, sis_e = sd_kids[-1]
        sis_kids = _der_children(cms_der, sis_s, sis_e)
        _, _, si_s, si_e = sis_kids[0]
        si_kids = _der_children(cms_der, si_s, si_e)
        if not si_kids or si_kids[-1][0] != OID_UNSIGNED_ATTRS_TAG:
            return None
        _, _, ua_s, ua_e = si_kids[-1]
        for a_tag, _, a_s, a_e in _der_children(cms_der, ua_s, ua_e):
            if a_tag != 0x30:
                continue
            ak = _der_children(cms_der, a_s, a_e)
            if len(ak) >= 2 and cms_der[ak[0][2]:ak[0][3]] == OID_TIME_STAMP_TOKEN_BYTES:
                _, _, vs_s, vs_e = ak[1]
                vk = _der_children(cms_der, vs_s, vs_e)
                if vk:
                    return cms_der[vk[0][1]:vk[0][3]]
    except SigningError:
        return None
    return None


def _extract_signer_signature_from_cms(cms_der):
    """Return the raw signature octet string bytes from the first SignerInfo of CMS SignedData."""
    _, ci_s, ci_e = _der_read_tlv(cms_der, 0)
    ci_kids = _der_children(cms_der, ci_s, ci_e)
    _, _, ct_s, _ = ci_kids[1]
    _, sd_s, sd_e = _der_read_tlv(cms_der, ct_s)
    sd_kids = _der_children(cms_der, sd_s, sd_e)
    _, _, sis_s, sis_e = sd_kids[-1]
    sis_kids = _der_children(cms_der, sis_s, sis_e)
    _, _, si_s, si_e = sis_kids[0]
    for tag, _, s, e in _der_children(cms_der, si_s, si_e):
        if tag == 0x04:  # signature OCTET STRING
            return cms_der[s:e]
    raise SigningError("CMS SignerInfo missing signature OCTET STRING")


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
    if hs + clen > len(data):
        raise SigningError("XAR compressed TOC overflows file")
    ct = data[hs:hs + clen]
    toc_bytes = zlib.decompress(ct)
    if len(toc_bytes) != ulen:
        raise SigningError("XAR uncompressed TOC length differs from header")
    heap = data[hs + clen:]
    return alg, ct, toc_bytes, heap


def _shift_toc_and_rebuild_xml(toc_bytes, alg_name, ck_size, offset_delta, sig_xml):
    """Update <checksum>, remove prior signatures, shift all <data><offset>, and insert sig_xml."""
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

    # Shift every <file><data><offset> by offset_delta
    for f_el in toc_el.iter("file"):
        d_el = f_el.find("data")
        if d_el is not None:
            o_el = d_el.find("offset")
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
        d_el = f_el.find("data")
        if d_el is not None:
            o_el = d_el.find("offset")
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
    _, _, toc_bytes, heap = _parse_xar(raw)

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
            certs.append(base64.b64decode("".join(x509_el.text.split())))
    return certs


def _verify_chain_with_ca(certs_der, ca_file):
    """Verify leaf cert against ca_file using remaining certs as untrusted intermediates."""
    if not certs_der:
        return False, "empty certificate chain"
    work = tempfile.mkdtemp(prefix="inix-chain-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
    try:
        leaf_pem = os.path.join(work, "leaf.pem")
        with open(leaf_pem, "wb") as f:
            f.write(_run_openssl(["x509", "-inform", "DER", "-outform", "PEM"], certs_der[0]))
        cmd = ["verify", "-CAfile", ca_file]
        if len(certs_der) > 1:
            inter_pem = os.path.join(work, "inter.pem")
            with open(inter_pem, "wb") as f:
                for c in certs_der[1:]:
                    f.write(_run_openssl(["x509", "-inform", "DER", "-outform", "PEM"], c))
            cmd.extend(["-untrusted", inter_pem])
        cmd.append(leaf_pem)
        r = subprocess.run(["openssl", *cmd], capture_output=True)
        if r.returncode != 0:
            msg = (r.stderr or r.stdout).decode("utf-8", errors="replace").strip()
            return False, msg
        return True, ""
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
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _verify_cms_sig(digest_bytes, cms_der, ca_file=None):
    work = tempfile.mkdtemp(prefix="inix-vcms-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
    try:
        dig_path = os.path.join(work, "digest.bin")
        cms_path = os.path.join(work, "sig.cms")
        with open(dig_path, "wb") as f:
            f.write(digest_bytes)
        with open(cms_path, "wb") as f:
            f.write(cms_der)
        cmd = ["cms", "-verify", "-binary", "-purpose", "any", "-inform", "DER", "-in", cms_path, "-content", dig_path, "-out", os.devnull]
        if ca_file:
            cmd.extend(["-CAfile", ca_file])
        else:
            cmd.append("-noverify")
        r = subprocess.run(["openssl", *cmd], capture_output=True)
        if r.returncode != 0:
            msg = (r.stderr or r.stdout).decode("utf-8", errors="replace").strip()
            return False, msg
        return True, ""
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _verify_timestamp_token_against_data(ts_token_der, data_bytes, ca_file):
    work = tempfile.mkdtemp(prefix="inix-vts2-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
    try:
        data_path = os.path.join(work, "data.bin")
        tok_path = os.path.join(work, "ts.tok")
        with open(data_path, "wb") as f:
            f.write(data_bytes)
        with open(tok_path, "wb") as f:
            f.write(ts_token_der)
        r = subprocess.run(
            ["openssl", "ts", "-verify", "-in", tok_path, "-token_in", "-data", data_path, "-CAfile", ca_file],
            capture_output=True,
        )
        if r.returncode != 0:
            return False, (r.stderr or r.stdout).decode("utf-8", errors="replace").strip()
        return True, ""
    finally:
        shutil.rmtree(work, ignore_errors=True)


def verify_pkg_signature(
    path,
    ca_file=None,
    check_dev_id=False,
    require_signature=True,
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

    alg_name, ck_size = CKSUM_ALGS[alg_id]
    res["algorithm"] = alg_name

    # Verify TOC checksum
    root = ET.fromstring(toc_bytes.decode("utf-8"))
    toc_el = root.find("toc")
    if toc_el is None:
        res["errors"].append("XAR XML missing <toc>")
        return res
    ck_el = toc_el.find("checksum")
    if ck_el is None:
        res["errors"].append("XAR XML missing <checksum>")
        return res
    ck_off = int(ck_el.findtext("offset", "0"))
    ck_len = int(ck_el.findtext("size", str(ck_size)))
    expected_digest = hashlib.new(alg_name, ct).digest()
    actual_digest = heap[ck_off:ck_off + ck_len]
    if ck_len != ck_size or actual_digest != expected_digest:
        res["errors"].append("XAR TOC checksum mismatch")
        return res
    res["checksum_valid"] = True

    # Verify all member archived/extracted checksums
    members_ok = True
    for f_el in toc_el.iter("file"):
        name = f_el.findtext("name") or "<unnamed>"
        d_el = f_el.find("data")
        if d_el is None:
            continue
        off = int(d_el.findtext("offset", "0"))
        ln = int(d_el.findtext("length", "0"))
        if off < 0 or ln < 0 or off + ln > len(heap):
            res["errors"].append(f"member out of bounds: {name}")
            members_ok = False
            continue
        archived = heap[off:off + ln]
        arch_ck_el = d_el.find("archived-checksum")
        if arch_ck_el is not None and arch_ck_el.text:
            a_alg = arch_ck_el.get("style", "sha1").lower()
            if hashlib.new(a_alg, archived).hexdigest() != arch_ck_el.text.strip().lower():
                res["errors"].append(f"archived checksum mismatch: {name}")
                members_ok = False
                continue
        enc_el = d_el.find("encoding")
        if enc_el is not None and enc_el.get("style") == "application/x-gzip":
            try:
                extracted = zlib.decompress(archived)
            except zlib.error as e:
                res["errors"].append(f"member decompress failed ({name}): {e}")
                members_ok = False
                continue
        else:
            extracted = archived
        ext_ck_el = d_el.find("extracted-checksum")
        if ext_ck_el is not None and ext_ck_el.text:
            e_alg = ext_ck_el.get("style", "sha1").lower()
            if hashlib.new(e_alg, extracted).hexdigest() != ext_ck_el.text.strip().lower():
                res["errors"].append(f"extracted checksum mismatch: {name}")
                members_ok = False
    res["members_valid"] = members_ok

    # Extract and verify <signature style="RSA">
    sig_el = toc_el.find("signature")
    certs_der = []
    if sig_el is not None:
        res["has_signature"] = True
        style = sig_el.get("style", "")
        s_off = int(sig_el.findtext("offset", "0"))
        s_sz = int(sig_el.findtext("size", "0"))
        if s_off < 0 or s_sz <= 0 or s_off + s_sz > len(heap):
            res["errors"].append("RSA signature offset/size out of bounds")
            res["rsa_valid"] = False
        else:
            sig_certs = _extract_certs_from_sig_el(sig_el)
            certs_der = sig_certs or certs_der
            if style != "RSA":
                res["errors"].append(f"unsupported <signature> style: {style}")
                res["rsa_valid"] = False
            elif not sig_certs:
                res["errors"].append("<signature> contains no X509Certificate")
                res["rsa_valid"] = False
            else:
                ok_rsa = _verify_rsa_sig(actual_digest, heap[s_off:s_off + s_sz], sig_certs[0], alg_name)
                res["rsa_valid"] = ok_rsa
                if not ok_rsa:
                    res["errors"].append("RSA signature verification failed")

    # Extract and verify <x-signature style="CMS">
    xsig_el = toc_el.find("x-signature")
    if xsig_el is not None:
        res["has_x_signature"] = True
        xstyle = xsig_el.get("style", "")
        x_off = int(xsig_el.findtext("offset", "0"))
        x_sz = int(xsig_el.findtext("size", "0"))
        if x_off < 0 or x_sz <= 0 or x_off + x_sz > len(heap):
            res["errors"].append("CMS x-signature offset/size out of bounds")
            res["cms_valid"] = False
        elif xstyle != "CMS":
            res["errors"].append(f"unsupported <x-signature> style: {xstyle}")
            res["cms_valid"] = False
        else:
            cms_der = heap[x_off:x_off + x_sz]
            xsig_certs = _extract_certs_from_sig_el(xsig_el)
            if not certs_der:
                certs_der = xsig_certs
            ok_cms, cms_err = _verify_cms_sig(actual_digest, cms_der, ca_file=ca_file)
            res["cms_valid"] = ok_cms
            if not ok_cms:
                res["errors"].append(f"CMS signature verification failed: {cms_err}")
            ts_tok = _extract_timestamp_from_cms(cms_der)
            if ts_tok is not None:
                res["has_timestamp"] = True
                if ca_file:
                    signer_sig_bytes = _extract_signer_signature_from_cms(cms_der)
                    ts_ok, ts_err = _verify_timestamp_token_against_data(ts_tok, signer_sig_bytes, ca_file)
                    res["timestamp_valid"] = ts_ok
                    if not ts_ok:
                        res["errors"].append(f"RFC 3161 timestamp verification failed: {ts_err}")

    if require_signature and not (res["has_signature"] or res["has_x_signature"]):
        res["errors"].append("package is unsigned")

    if certs_der:
        res["cert_count"] = len(certs_der)
        subj, issuer = _cert_subject_issuer(certs_der[0])
        res["leaf_subject"] = subj
        res["leaf_issuer"] = issuer
        if ca_file:
            ch_ok, ch_err = _verify_chain_with_ca(certs_der, ca_file)
            res["chain_valid"] = ch_ok
            if not ch_ok:
                res["errors"].append(f"certificate chain verification failed: {ch_err}")
        if check_dev_id:
            has_dev_id, has_cs_eku = _cert_has_dev_id_installer_oids(certs_der[0])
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

    # Developer ID Installer leaf (RSA-2048) with Apple OID 1.2.840.113635.100.4.14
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

    # Developer ID Installer leaf (ECDSA P-256)
    ec_key = os.path.join(work_dir, "ec.key")
    ec_csr = os.path.join(work_dir, "ec.csr")
    ec_cert = os.path.join(work_dir, "ec.pem")
    gen(["ecparam", "-genkey", "-name", "prime256v1", "-noout", "-out", ec_key])
    gen(["req", "-new", "-key", ec_key, "-subj", "/CN=Developer ID Installer: iNIX EC (TEAM123456)/OU=TEAM123456/O=iNIX Test/C=US", "-out", ec_csr])
    gen(["x509", "-req", "-in", ec_csr, "-CA", inter_cert, "-CAkey", inter_key, "-CAcreateserial", "-days", "365", "-sha256", "-extfile", leaf_ext, "-out", ec_cert])

    # Non-Dev-ID leaf (for negative EKU test)
    plain_key = os.path.join(work_dir, "plain.key")
    plain_csr = os.path.join(work_dir, "plain.csr")
    plain_cert = os.path.join(work_dir, "plain.pem")
    plain_ext = os.path.join(work_dir, "plain.ext")
    with open(plain_ext, "w", encoding="ascii") as f:
        f.write("basicConstraints=CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=emailProtection\n")
    gen(["genrsa", "-out", plain_key, "2048"])
    gen(["req", "-new", "-key", plain_key, "-subj", "/CN=Plain User/O=iNIX Test/C=US", "-out", plain_csr])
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

        v_rsa = verify_pkg_signature(signed_rsa, ca_file=pki["root_cert"], check_dev_id=True)
        ok(
            v_rsa["ok"]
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

        # 3. Verify XAR TOC structure contains <signature style="RSA"> and <x-signature style="CMS">
        _, _, toc_bytes, _ = _parse_xar(open(signed_rsa, "rb").read())
        toc_txt = toc_bytes.decode("utf-8")
        ok('<signature style="RSA">' in toc_txt and '<x-signature style="CMS">' in toc_txt and "<X509Certificate>" in toc_txt,
           "XAR TOC XML contains RSA signature, CMS x-signature, and X509Certificate elements")

        # 4. Sign with RSA + SHA-1 legacy checksum mode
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

        # 5. Sign with ECDSA P-256 (CMS-only)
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

        # 6. Sign with offline RFC 3161 timestamping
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

        # 7. Non-Developer-ID leaf fails check_dev_id=True, passes check_dev_id=False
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
           "Developer ID Installer EKU check rejects non-Dev-ID certificate")

        # 8. Tamper tests: flip 1 byte in TOC, payload, RSA sig, and CMS sig
        base = bytearray(open(signed_rsa, "rb").read())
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
    s.add_argument("--checksum", choices=("sha256", "sha1"), default="sha256")
    s.add_argument("--tsa-url", help="RFC 3161 Timestamp Authority URL")

    v = sub.add_parser("verify", help="Verify a flat .pkg (XAR) signature and trust chain")
    v.add_argument("pkg")
    v.add_argument("--ca", help="Trusted root CA bundle (PEM)")
    v.add_argument("--check-dev-id", action="store_true", help="Require Developer ID Installer OID")
    v.add_argument("--allow-unsigned", action="store_true", help="Do not fail if package has no signature")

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
        )
        status = "OK" if r["ok"] else "FAIL"
        print(
            f"{status} {args.pkg}: alg={r['algorithm']} cksum={r['checksum_valid']} "
            f"members={r['members_valid']} rsa={r['rsa_valid']} cms={r['cms_valid']} "
            f"ts={r['has_timestamp']}/{r['timestamp_valid']} chain={r['chain_valid']} "
            f"dev_id={r['dev_id_eku_valid']}"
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
