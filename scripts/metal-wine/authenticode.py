#!/usr/bin/env python3
"""Authenticode check for a PE file without Windows or osslsigncode (needs openssl):
python3 -I scripts/metal-wine/authenticode.py <file.exe> <workdir>
Extracts the PKCS#7 blob, recomputes the PE Authenticode SHA-256, compares it with the digest signed in SpcIndirectDataContent,
verifies the CMS signature (-noverify) and prints signer subjects. Chain trust to Apple Root CA is reported, not assumed."""
import hashlib, json, os, re, struct, subprocess, sys


def pe_hash_and_blob(d):
    pe = struct.unpack_from("<I", d, 0x3C)[0]
    assert d[pe:pe + 4] == b"PE\0\0", "not a PE file"
    opt = pe + 24
    magic = struct.unpack_from("<H", d, opt)[0]
    ddir = opt + (96 if magic == 0x10B else 112)
    sec_off, sec_len = struct.unpack_from("<II", d, ddir + 4 * 8)
    if not sec_off: raise SystemExit("unsigned: no certificate table")
    cks = opt + 64
    h = hashlib.sha256(d[:cks] + d[cks + 4:ddir + 32] + d[ddir + 40:sec_off]).hexdigest()  # file minus checksum, cert dir entry, cert table
    wl = struct.unpack_from("<I", d, sec_off)[0]
    return h, d[sec_off + 8:sec_off + wl], sec_off, sec_len, len(d)


def sh(argv, inp=None):
    return subprocess.run(argv, input=inp, capture_output=True)


def tlv(d, i):
    """Return (tag, header_len, content_len) of the DER element at i."""
    t, l = d[i], d[i + 1]
    if l < 0x80: return t, 2, l
    n = l & 0x7F
    return t, 2 + n, int.from_bytes(d[i + 2:i + 2 + n], "big")


def kids(d, i):
    t, h, l = tlv(d, i)
    j, end, out = i + h, i + h + l, []
    while j < end:
        _, hh, ll = tlv(d, j)
        out.append(j); j += hh + ll
    return out


def el(d, i):
    _, h, l = tlv(d, i)
    return d[i:i + h + l]


def body(d, i):
    _, h, l = tlv(d, i)
    return d[i + h:i + h + l]


def cms_check(blob, work):
    """Verify the SignerInfo by hand: openssl cms rejects the Authenticode eContent (a SEQUENCE, not an OCTET STRING)."""
    sd = kids(blob, kids(blob, 0)[1])[0]  # ContentInfo -> [0] -> SignedData
    k = kids(blob, sd)
    encap, certs, signers = k[2], next(x for x in k if blob[x] == 0xA0), k[-1]
    content = body(blob, kids(blob, kids(blob, encap)[1])[0])
    si = kids(blob, kids(blob, signers)[0])
    alg_oid = el(blob, kids(blob, si[2])[0])
    hname = {bytes.fromhex("0609608648016503040201"): "sha256", bytes.fromhex("0609608648016503040202"): "sha384", bytes.fromhex("06052b0e03021a"): "sha1"}[alg_oid]
    attrs = next(x for x in si if blob[x] == 0xA0)
    sig = body(blob, si[si.index(attrs) + 2])
    md = None
    for a in kids(blob, attrs):
        if el(blob, kids(blob, a)[0]) == bytes.fromhex("06092a864886f70d010904"):
            md = body(blob, kids(blob, kids(blob, a)[1])[0])
    ders = [el(blob, c) for c in kids(blob, certs)]
    res = {"signer_hash": hname, "message_digest_matches_content": md == hashlib.new(hname, content).digest()}
    sattr = b"\x31" + el(blob, attrs)[1:]  # signed attributes are hashed with the SET tag
    ok, signer = False, None
    for i, c in enumerate(ders):
        cp = os.path.join(work, f"c{i}.der")
        open(cp, "wb").write(c)
        pub = sh(["openssl", "x509", "-inform", "DER", "-in", cp, "-pubkey", "-noout"]).stdout
        pp, sp = os.path.join(work, "pub.pem"), os.path.join(work, "sig.bin")
        open(pp, "wb").write(pub); open(sp, "wb").write(sig)
        r = sh(["openssl", "dgst", f"-{hname}", "-verify", pp, "-signature", sp], sattr)
        if r.returncode == 0:
            ok, signer = True, sh(["openssl", "x509", "-inform", "DER", "-in", cp, "-noout", "-subject", "-issuer", "-dates"]).stdout.decode().strip().splitlines()
            lp = cp
            break
    res.update(signature_valid=ok, signer=signer)
    if ok:  # chain: every other embedded cert is untrusted intermediate, trust anchor is the system store
        ip = os.path.join(work, "chain.pem")
        open(ip, "wb").write(b"".join(sh(["openssl", "x509", "-inform", "DER", "-in", os.path.join(work, f"c{i}.der")]).stdout for i in range(len(ders))))
        v = sh(["openssl", "verify", "-no_check_time", "-untrusted", ip, lp])  # signing time is in the timestamp, so expiry is not judged
        res["chain_to_system_roots"] = v.stdout.decode().strip().endswith("OK")
    return res


def main(path, work):
    os.makedirs(work, exist_ok=True)
    d = open(path, "rb").read()
    h, blob, off, ln, size = pe_hash_and_blob(d)
    der = os.path.join(work, "sig.p7")
    open(der, "wb").write(blob)
    p7 = sh(["openssl", "pkcs7", "-inform", "DER", "-in", der, "-print_certs", "-noout"])
    subj = re.findall(rb"subject=(.*)", p7.stdout)
    asn = sh(["openssl", "asn1parse", "-inform", "DER", "-in", der]).stdout.decode()
    signed_digests = set(re.findall(r"OCTET STRING\s+\[HEX DUMP\]:([0-9A-F]{64})\s", asn))
    c = cms_check(blob, work)
    res = {"file": os.path.basename(path), "size": size, "pe_authenticode_sha256": h,
           "digest_matches_signed_content": h.upper() in signed_digests, **c,
           "certificates": [s.decode().strip() for s in subj]}
    res["apple_signed"] = bool(c.get("signer")) and "O=Apple Inc." in c["signer"][0] or "O = Apple Inc." in " ".join(c.get("signer") or [])
    print(json.dumps(res, indent=1))
    return 0 if res["digest_matches_signed_content"] and res["signature_valid"] and res["message_digest_matches_content"] and res["apple_signed"] else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
