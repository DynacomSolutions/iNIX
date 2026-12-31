#!/usr/bin/env python3
"""Apple's `codesign --force --sign IDENTITY` for iOS-family code (flat bundles, dylibs), byte for byte on Linux (mo-hoxru0, mo-ogshjc).

  python3 -I apple_codesign.py verify FILE.ipa|BUNDLE|MACHO...   rebuild each signature from its inputs, compare every byte, check the RSA signature
  python3 -I apple_codesign.py --self-test

rcodesign makes a valid signature in another layout: 4 KiB pages, another size of the reserved space, a CMS blob in another form and without Apple's root, and
no newline at the end of the entitlements. This module writes the layout of Apple's tool, so one identity, one signing time and one input give one file. RSA
PKCS#1 v1.5 has no random part, so the signature value is the same too. It needs no rcodesign, only openssl for the RSA operation.

Rules, each measured on the public Xcode exports of parity_oracles.json (`verify` rebuilds them):
  place         the signature starts at a multiple of 16 after the code; LC_CODE_SIGNATURE is the last load command; __LINKEDIT ends with the file, and
                its memory size grows to a full page
  reserved      16-byte multiple of (all blobs without the CMS + 18000 + 8, and 8 more with two CodeDirectories); the rest is zero, or what an older signature
                left there when place and size do not change
  CodeDirectory version 0x20400 (0x20500 with the hardened runtime), page size 2^14 since macOS 26 and 2^12 before, special slots 7 with entitlements, 3 for a
                bundle without them, 2 for a dylib; SHA-1 first and SHA-256 as the alternate before iOS/tvOS 11 or watchOS 12
  requirement   identifier "ID" and anchor apple generic and certificate leaf[subject.CN] = "CN" and certificate 1[field.1.2.840.113635.100.6.2.1]
  CMS           certificates: intermediate, root, leaf; attributes: content type, signing time, digest, 100.9.2 and 100.9.1 (the CodeDirectory hashes); no timestamp
  resources     _CodeSignature/CodeResources seals every file but the executable; `files2` also leaves out Info.plist and PkgInfo, and has SHA-1 only beside a
                SHA-1 CodeDirectory
  universal     each slice is signed alone, then placed at the next multiple of its alignment
Not covered, refused: keys that are not RSA, macOS bundles (Contents/). The macOS 26 watchOS probes in inix-268-results.json measured 2^14 pages
on arm64 and arm64_32. Standard library plus the openssl command line tool.
"""
import argparse, base64, datetime, hashlib, os, plistlib, re, stat, struct, subprocess, sys, tempfile, zipfile

LC_SEGMENT, LC_SEGMENT_64, LC_CODE_SIGNATURE, LC_BUILD_VERSION = 1, 0x19, 0x1D, 0x32
THIN = (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe")  # 64-bit and 32-bit (armv7, arm64_32) images
LC_VERSION_MIN = {0x24: 1, 0x25: 2, 0x2F: 3, 0x30: 4}  # load command -> platform number of LC_BUILD_VERSION: macOS, iOS, tvOS, watchOS
RUNTIME = 0x10000
WWDR_OID = bytes.fromhex("2a864886f763640602") + b"\1"
DEVID_CA_OID = bytes.fromhex("2a864886f763640602") + b"\6"
ADHOC = 0x2
FAT_MAGICS = (b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf")
MACOS_NESTED_EXT = (".app", ".appex", ".xpc", ".framework", ".bundle", ".systemextension")
# entitlement -> executable segment flag (CS_EXECSEG_*); 1 is "main binary"
EXEC_FLAGS = {"get-task-allow": 0x10, "run-unsigned-code": 0x10, "com.apple.private.cs.debugger": 0x20, "dynamic-codesigning": 0x40,
              "com.apple.private.skip-library-validation": 0x80, "com.apple.private.amfi.can-load-cdhash": 0x100, "com.apple.private.amfi.can-execute-cdhash": 0x200}
# Apple's public CA certificates (https://www.apple.com/certificateauthority/), which codesign takes from the system keychain: Worldwide Developer Relations G3,
# the issuer of every Apple Development and Apple Distribution certificate, and Apple Root CA. The SHA-256 values are those of scripts/signing/real_apple.py.
APPLE_CA = tuple(base64.b64decode(x) for x in ((
    "MIIEUTCCAzmgAwIBAgIQfK9pCiW3Of57m0R6wXjF7jANBgkqhkiG9w0BAQsFADBiMQswCQYDVQQGEwJVUzETMBEGA1UEChMKQXBwbGUgSW5jLjEmMCQGA1UECxMdQXBwbGUgQ2VydGlmaWNhdGlvbi"
    "BBdXRob3JpdHkxFjAUBgNVBAMTDUFwcGxlIFJvb3QgQ0EwHhcNMjAwMjE5MTgxMzQ3WhcNMzAwMjIwMDAwMDAwWjB1MUQwQgYDVQQDDDtBcHBsZSBXb3JsZHdpZGUgRGV2ZWxvcGVyIFJlbGF0aW9u"
    "cyBDZXJ0aWZpY2F0aW9uIEF1dGhvcml0eTELMAkGA1UECwwCRzMxEzARBgNVBAoMCkFwcGxlIEluYy4xCzAJBgNVBAYTAlVTMIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEA2PWJ/KhZC4"
    "fHTJEuLVaQ03gdpDDppUjvC0O/LYT7JF1FG+XrWTYSXFRknmxiLbTGl8rMPPbWBpH85QKmHGq0edVny6zpPwcR4YS8Rx1mjjmi6LRJ7TrS4RBgeo6TjMrA2gzAg9Dj+ZHWp4zIwXPirkbRYp2SqJBg"
    "N31ols2N4Pyb+ni743uvLRfdW/6AWSN1F7gSwe0b5TTO/iK1nkmw5VW/j4SiPKi6xYaVFuQAyZ8D0MyzOhZ71gVcnetHrg21LYwOaU1A0EtMOwSejSGxrC5DVDDOwYqGlJhL32oNP/77HK6XF8J4Cj"
    "DgXx9UO0m3JQAaN4LSVpelUkl8YDib7wIDAQABo4HvMIHsMBIGA1UdEwEB/wQIMAYBAf8CAQAwHwYDVR0jBBgwFoAUK9BpR5R2Cf70a40uQKb3R01/CF4wRAYIKwYBBQUHAQEEODA2MDQGCCsGAQUF"
    "BzABhihodHRwOi8vb2NzcC5hcHBsZS5jb20vb2NzcDAzLWFwcGxlcm9vdGNhMC4GA1UdHwQnMCUwI6AhoB+GHWh0dHA6Ly9jcmwuYXBwbGUuY29tL3Jvb3QuY3JsMB0GA1UdDgQWBBQJ/sAVkPmvZA"
    "qSErkmKGMMl+ynsjAOBgNVHQ8BAf8EBAMCAQYwEAYKKoZIhvdjZAYCAQQCBQAwDQYJKoZIhvcNAQELBQADggEBAK1lE+j24IF3RAJHQr5fpTkg6mKp/cWQyXMT1Z6b0KoPjY3L7QHPbChAW8dVJEH4"
    "/M/BtSPp3Ozxb8qAHXfCxGFJJWevD8o5Ja3T43rMMygNDi6hV0Bz+uZcrgZRKe3jhQxPYdwyFot30ETKXXIDMUacrptAGvr04NM++i+MZp+XxFRZ79JI9AeZSWBZGcfdlNHAwWx/eCHvDOs7bJmCS1"
    "JgOLU5gm3sUjFTvg+RTElJdI+mUcuER04ddSduvfnSXPN/wmwLCTbiZOTCNwMUGdXqapSqqdv+9poIZ4vvK7iqF0mDr8/LvOnP6pVxsLRFoszlh6oKw0E6eVzaUDSdlTs="), (
    "MIIEuzCCA6OgAwIBAgIBAjANBgkqhkiG9w0BAQUFADBiMQswCQYDVQQGEwJVUzETMBEGA1UEChMKQXBwbGUgSW5jLjEmMCQGA1UECxMdQXBwbGUgQ2VydGlmaWNhdGlvbiBBdXRob3JpdHkxFjAUBg"
    "NVBAMTDUFwcGxlIFJvb3QgQ0EwHhcNMDYwNDI1MjE0MDM2WhcNMzUwMjA5MjE0MDM2WjBiMQswCQYDVQQGEwJVUzETMBEGA1UEChMKQXBwbGUgSW5jLjEmMCQGA1UECxMdQXBwbGUgQ2VydGlmaWNh"
    "dGlvbiBBdXRob3JpdHkxFjAUBgNVBAMTDUFwcGxlIFJvb3QgQ0EwggEiMA0GCSqGSIb3DQEBAQUAA4IBDwAwggEKAoIBAQDkkakJH5HbHkdQ6wXtXnmELes2oldMVeyLGYne+Uts9QerIjAC6Bg++F"
    "AJ039BqJj50cpmnCRrEdCju+QbKsMflZ56DKRHi1vUFjczy8QPTc4UadHJGXL1XQ7Vf1+b8iUDulWPTV0N8WQ1IxVLFVkds5T39pyez1C6wVhQZ48ItCD3y6wsIG9wtj8BMIy3Q88PnT3zK0koGsj+"
    "zrW5DtleHNbLPbU6rfQPDgCSC7EhFi501TwN22IWq6NxkkdTVcGvL0Gz+PvjcM3mo0xFfh9Ma1CWQYnEdGILEINBhzOKgbEwWOxaBDKMaLOPHd5lc/9nXmW8Sdh2nzMUZaF3lMktAgMBAAGjggF6MI"
    "IBdjAOBgNVHQ8BAf8EBAMCAQYwDwYDVR0TAQH/BAUwAwEB/zAdBgNVHQ4EFgQUK9BpR5R2Cf70a40uQKb3R01/CF4wHwYDVR0jBBgwFoAUK9BpR5R2Cf70a40uQKb3R01/CF4wggERBgNVHSAEggEI"
    "MIIBBDCCAQAGCSqGSIb3Y2QFATCB8jAqBggrBgEFBQcCARYeaHR0cHM6Ly93d3cuYXBwbGUuY29tL2FwcGxlY2EvMIHDBggrBgEFBQcCAjCBthqBs1JlbGlhbmNlIG9uIHRoaXMgY2VydGlmaWNhdG"
    "UgYnkgYW55IHBhcnR5IGFzc3VtZXMgYWNjZXB0YW5jZSBvZiB0aGUgdGhlbiBhcHBsaWNhYmxlIHN0YW5kYXJkIHRlcm1zIGFuZCBjb25kaXRpb25zIG9mIHVzZSwgY2VydGlmaWNhdGUgcG9saWN5"
    "IGFuZCBjZXJ0aWZpY2F0aW9uIHByYWN0aWNlIHN0YXRlbWVudHMuMA0GCSqGSIb3DQEBBQUAA4IBAQBcNplMLXi37Yyb3PN3m/J20ncwT8EfhYOFG5k9RzfyqZtAjizUsZAS2L70c5vu0mQPy3lPNN"
    "iiPvl4/2vIB+x9OYOLUyDTOMSxv5pPCmv/K/xZpwUJfBdAVhEedNO3iyM7R6PVbyTi69G3cN8PReEnyvFteO3ntRcXqNx+IjXKJdXZD9Zr1KIkIxH3oayPc4FgxhtbCS+SsvhESPBgOJ4V9T0mZyCK"
    "M2r3DYLP3uujL/lTaltkwGMzd/c6ByxW69oPIQ7aunMZT7XZNn/Bh1XZp5m5MkL72NVxnn6hUrcbvZNCJBIqxw8dtk2cXmPIS4AXUKqK1drk/NAJBzewdXUh")))
align = lambda n, a: (n + a - 1) // a * a
be = lambda *v: struct.pack(">%dI" % len(v), *v)


class Refuse(Exception): pass


# ---------- Mach-O ----------
class Image:
    def __init__(self, data):
        if data[:4] not in THIN: raise Refuse("not a Mach-O image")
        wide = self.wide = data[:4] == THIN[0]  # the header has 32 bytes, else 28; the sizes in a segment have 8 bytes, else 4
        at = self.at = 32 if wide else 28
        if len(data) < at: raise Refuse("truncated Mach-O header")
        self.filetype, self.ncmds, self.cmdsize = struct.unpack_from("<3I", data, 12); self.sig = self.sig_at = self.linkedit = None; self.text = (0, 0)
        self.platform = self.minos = self.sdk = 0; self.first = len(data); self.info = None
        cmds_end = at + self.cmdsize
        if cmds_end > len(data): raise Refuse("truncated load commands")
        for i in range(self.ncmds):
            if at + 8 > cmds_end: raise Refuse("load command extends past sizeofcmds")
            cmd, size = struct.unpack_from("<II", data, at)
            if size < 8: raise Refuse("load command size is smaller than 8 bytes")
            if at + size > cmds_end: raise Refuse("load command extends past sizeofcmds")
            if cmd == (LC_SEGMENT_64 if wide else LC_SEGMENT):
                seg_hdr = 72 if wide else 56
                if size < seg_hdr: raise Refuse("truncated segment command")
                name = data[at + 8:at + 24].rstrip(b"\0"); vma, vms, off, fsz = struct.unpack_from("<4Q" if wide else "<4I", data, at + 24)
                if name == b"__LINKEDIT": self.linkedit = (at, vms, off, fsz)
                if name == b"__TEXT": self.text = (off, fsz)
                nsects, sect_sz = struct.unpack_from("<I", data, at + (64 if wide else 48))[0], 80 if wide else 68
                if seg_hdr + nsects * sect_sz > size: raise Refuse("segment sections extend past load command")
                for k in range(nsects):
                    s = at + seg_hdr + sect_sz * k; sz, so = struct.unpack_from("<QI", data, s + 40) if wide else struct.unpack_from("<II", data, s + 36)
                    if so: self.first = min(self.first, so)
                    if data[s:s + 16].rstrip(b"\0") == b"__info_plist":
                        if so + sz > len(data): raise Refuse("__info_plist section extends past end of file")
                        self.info = data[so:so + sz]
            elif cmd == LC_CODE_SIGNATURE:
                if size < 16: raise Refuse("truncated LC_CODE_SIGNATURE command")
                self.sig_at, self.sig = at, struct.unpack_from("<II", data, at + 8); self.sig_last = i == self.ncmds - 1
            elif cmd == LC_BUILD_VERSION:
                if size < 24: raise Refuse("truncated LC_BUILD_VERSION command")
                self.platform, self.minos, self.sdk = struct.unpack_from("<3I", data, at + 8)
            elif cmd in LC_VERSION_MIN:
                if size < 16: raise Refuse("truncated LC_VERSION_MIN command")
                self.platform = LC_VERSION_MIN[cmd]; self.minos, self.sdk = struct.unpack_from("<II", data, at + 8)
            at += size
        self.end = at
        if self.linkedit is None: raise Refuse("the image has no __LINKEDIT segment")
        if self.sig and sum(self.sig) != len(data): raise Refuse("the signature is not at the end of the file")

    def resize(self, data, memory, size):
        """Write the two sizes of __LINKEDIT."""
        at, form, step = self.linkedit[0] + 24, "<Q" if self.wide else "<I", 8 if self.wide else 4; struct.pack_into(form, data, at + step, memory); struct.pack_into(form, data, at + 3 * step, size)

    def dual(self):
        """codesign adds SHA-1 before macOS 10.11.4, iOS/tvOS 11 and watchOS 12 (INIX-268), per slice."""
        return self.minos < {1: 0x0A0B04, 2: 0x0B0000, 3: 0x0B0000, 4: 0x0C0000}.get(self.platform, 0)


def slices(data):
    """[(cputype, cpusubtype, alignment, image)] of a universal file, None for any other file."""
    if data[:4] != b"\xca\xfe\xba\xbe": return None
    return [(c, s, a, data[o:o + n]) for c, s, o, n, a in struct.iter_unpack(">5I", data[8:8 + 20 * struct.unpack_from(">I", data, 4)[0]])]


def universal(parts):
    out = bytearray(8 + 20 * len(parts)); struct.pack_into(">II", out, 0, 0xCAFEBABE, len(parts))
    for i, (cpu, sub, al, b) in enumerate(parts): out += bytes(-len(out) % (1 << al)); struct.pack_into(">5I", out, 8 + 20 * i, cpu, sub, len(out), len(b), al); out += b
    return bytes(out)


def images(data): return [Image(x[3]) for x in slices(data) or [(0, 0, 0, data)]]


# ---------- blobs ----------
def blob(magic, body): return be(magic, 8 + len(body)) + body


def requirements(identifier, cn, ca_oid=None):
    if ca_oid is None: ca_oid = DEVID_CA_OID if cn.startswith(b"Developer ID ") else WWDR_OID
    word = lambda s: be(len(s)) + s + bytes(-len(s) % 4)
    expr = be(6, 2) + word(identifier) + be(6, 15, 6, 11, 0) + word(b"subject.CN") + be(1) + word(cn) + be(14, 1) + word(ca_oid) + be(0)
    return blob(0xFADE0C01, be(1, 3, 20) + blob(0xFADE0C00, be(1) + expr))


def der(tag, *parts):
    body = b"".join(parts); n = len(body)
    if n < 0x80: return bytes([tag, n]) + body
    size = n.to_bytes((n.bit_length() + 7) // 8, "big"); return bytes([tag, 0x80 | len(size)]) + size + body


def entitlements_der(d):
    def value(v):
        if isinstance(v, bool): return der(1, b"\xff" if v else b"\0")
        if isinstance(v, int): return der(2, v.to_bytes(v.bit_length() // 8 + 1, "big", signed=True))
        if isinstance(v, str): return der(12, v.encode())
        if isinstance(v, list): return der(0x30, *map(value, v))
        if isinstance(v, dict): return pairs(v)
        raise Refuse(f"entitlement value {v!r} has no DER form")
    pairs = lambda x: der(0xB0, *(der(0x30, der(12, k.encode()), value(x[k])) for k in sorted(x)))
    return der(0x70, der(2, b"\1"), pairs(d))


def code_directory(code, algo, identifier, team, special, flags, page, text, exec_flags, runtime):
    new = {"sha1": hashlib.sha1, "sha256": hashlib.sha256}[algo]; size = new().digest_size; h = lambda b: new(b).digest() if b else bytes(size)
    head = 96 if runtime is not None else 88; names = identifier + b"\0"; team_at = head + len(names) if team else 0
    if team: names += team + b"\0"
    slots = [h(code[i:i + (1 << page)]) for i in range(0, len(code), 1 << page)]
    body = be(0x20500 if runtime is not None else 0x20400, flags, head + len(names) + size * len(special), head, len(special), len(slots), len(code))
    body += bytes([size, {"sha1": 1, "sha256": 2}[algo], 0, page]) + be(0, 0, team_at, 0) + struct.pack(">4Q", 0, *text, exec_flags)
    if runtime is not None: body += be(runtime, 0)
    return blob(0xFADE0C02, body + names + b"".join(map(h, special[::-1])) + b"".join(slots))


OID = {"data": "2a864886f70d010701", "signed": "2a864886f70d010702", "type": "2a864886f70d010903", "digest": "2a864886f70d010904", "time": "2a864886f70d010905",
       "sha256": "608648016503040201", "sha1": "2b0e03021a", "key": "2a864886f70d010101", "rsa": "2a864886f70d01010b", "cdhashes": "2a864886f763640901", "cdhashes2": "2a864886f763640902"}
oid = lambda n: der(6, bytes.fromhex(OID[n]))


def signed_attributes(directories, when):
    """The attributes in the order codesign writes them, which is also the DER order of a SET."""
    full = {a: hashlib.new(a, d).digest() for a, d in directories}
    hashes = plistlib.dumps({"cdhashes": [full[a][:20] for a, _ in directories]}, fmt=plistlib.FMT_XML)
    attr = lambda n, *v: der(0x30, oid(n), der(0x31, *v))
    return b"".join([attr("type", oid("data")), attr("time", der(23, when.strftime("%y%m%d%H%M%SZ").encode())), attr("digest", der(4, hashlib.sha256(directories[0][1]).digest())),
                     attr("cdhashes2", *(der(0x30, oid(a), der(4, full[a])) for a, _ in directories)), attr("cdhashes", der(4, hashes))])


def tlv(b, at=0):
    """(tag, first content byte, end) of the DER element at AT."""
    n = b[at + 1]; p = at + 2
    if n > 0x80: k = n & 0x7F; n = int.from_bytes(b[p:p + k], "big"); p += k
    return b[at], p, p + n


def issuer_and_serial(cert):
    _, p, _ = tlv(cert); _, p, _ = tlv(cert, p); t, _, e = tlv(cert, p)
    if t == 0xA0: p = e  # version
    serial = cert[p:tlv(cert, p)[2]]; p += len(serial); p = tlv(cert, p)[2]; return cert[p:tlv(cert, p)[2]] + serial


def names(cert):
    """(issuer, subject) of a DER certificate, as encoded."""
    _, p, _ = tlv(cert); _, p, _ = tlv(cert, p); out = []
    if cert[p] == 0xA0: p = tlv(cert, p)[2]
    for i in range(5):  # serial, algorithm, issuer, validity, subject
        e = tlv(cert, p)[2]; out.append(cert[p:e]); p = e
    return out[2], out[4]


def common_name(cert):
    """The last common name of the subject of a DER certificate (bytes)."""
    _, p, _ = tlv(cert); _, p, _ = tlv(cert, p)
    if cert[p] == 0xA0: p = tlv(cert, p)[2]
    for _ in range(4): p = tlv(cert, p)[2]  # serial, algorithm, issuer, validity
    _, a, b = tlv(cert, p); at = cert.rfind(bytes.fromhex("0603550403"), a, b)
    if at < 0: raise Refuse("the certificate has no common name")
    _, s, e = tlv(cert, at + 5); return cert[s:e]


class Signer:
    """certs: DER certificates in codesign's order (intermediate, root, leaf). rsa: bytes -> the PKCS#1 v1.5 SHA-256 signature of these bytes."""
    def __init__(self, certs, rsa): self.certs, self.rsa, self.cn = certs, rsa, common_name(certs[-1])

    def cms(self, directories, when):
        attrs = signed_attributes(directories, when); algo = lambda n: der(0x30, oid(n), b"\5\0"); value = self.rsa(der(0x31, attrs))
        info = der(0x30, der(2, b"\1"), der(0x30, issuer_and_serial(self.certs[-1])), algo("sha256"), der(0xA0, attrs), algo("rsa"), der(4, value))
        inner = der(2, b"\1") + der(0x31, algo("sha256")) + b"\x30\x80" + oid("data") + b"\0\0" + der(0xA0, *self.certs) + der(0x31, info)
        return b"\x30\x80" + oid("signed") + b"\xa0\x80\x30\x80" + inner + bytes(6)


def key_signer(key_file):
    """rsa() of a PEM key file, by openssl. Any other kind of key is refused here: openssl signs with it too, and the CMS would call the value RSA."""
    r = subprocess.run(["openssl", "pkey", "-in", key_file, "-pubout", "-outform", "DER"], capture_output=True)
    if r.returncode: raise Refuse("openssl cannot read the key: " + r.stderr.decode(errors="replace").strip()[:200])
    _, p, _ = tlv(r.stdout); _, p, _ = tlv(r.stdout, p)  # SubjectPublicKeyInfo, then its AlgorithmIdentifier
    if r.stdout[p:tlv(r.stdout, p)[2]] != oid("key"): raise Refuse("the key is not an RSA key")  # an RSA-PSS key has another ID, and other signatures

    def rsa(data):
        r = subprocess.run(["openssl", "dgst", "-sha256", "-sign", key_file], input=data, capture_output=True)
        if r.returncode: raise Refuse("openssl cannot sign: " + r.stderr.decode(errors="replace").strip()[:200])
        return r.stdout
    return rsa


# ---------- resources ----------
_LPROJ = {"^.*\\.lproj/": {"optional": True, "weight": 1000.0}, "^.*\\.lproj/locversion.plist$": {"omit": True, "weight": 1100.0}, "^Base\\.lproj/": {"weight": 1010.0}, "^.*": True}
RULES = {**_LPROJ, "^version.plist$": True}
RULES2 = {**_LPROJ, ".*\\.dSYM($|/)": {"weight": 11.0}, "^(.*/)?\\.DS_Store$": {"omit": True, "weight": 2000.0}, "^Info\\.plist$": {"omit": True, "weight": 20.0},
          "^PkgInfo$": {"omit": True, "weight": 20.0}, "^embedded\\.provisionprofile$": {"weight": 20.0}, "^version\\.plist$": {"weight": 20.0}}


MACOS_RULES = {
    "^Resources/": True,
    "^Resources/.*\\.lproj/": {"optional": True, "weight": 1000.0},
    "^Resources/.*\\.lproj/locversion.plist$": {"omit": True, "weight": 1100.0},
    "^Resources/Base\\.lproj/": {"weight": 1010.0},
    "^version.plist$": True,
}
MACOS_RULES2 = {
    ".*\\.dSYM($|/)": {"weight": 11.0},
    "^(.*/)?\\.DS_Store$": {"omit": True, "weight": 2000.0},
    "^(Frameworks|SharedFrameworks|PlugIns|Plug-ins|XPCServices|Helpers|MacOS|Library/(Automator|Spotlight|LoginItems))/": {"nested": True, "weight": 10.0},
    "^.*": True,
    "^Info\\.plist$": {"omit": True, "weight": 20.0},
    "^PkgInfo$": {"omit": True, "weight": 20.0},
    "^Resources/": {"weight": 20.0},
    "^Resources/.*\\.lproj/": {"optional": True, "weight": 1000.0},
    "^Resources/.*\\.lproj/locversion.plist$": {"omit": True, "weight": 1100.0},
    "^Resources/Base\\.lproj/": {"weight": 1010.0},
    "^[^/]+$": {"nested": True, "weight": 10.0},
    "^embedded\\.provisionprofile$": {"weight": 20.0},
    "^version\\.plist$": {"weight": 20.0},
}


def _is_macho_file(path):
    if os.path.islink(path) or not os.path.isfile(path): return False
    try:
        with open(path, "rb") as f: head = f.read(4)
    except OSError: return False
    return head in (*THIN, *FAT_MAGICS)


def _is_macos_framework(b):
    return b.endswith(".framework") and os.path.isdir(os.path.join(b, "Versions"))


def _framework_version_dir(b):
    cur = os.path.join(b, "Versions", "Current")
    if os.path.islink(cur):
        target = os.readlink(cur)
        if target in ("", ".", "..") or "/" in target: raise Refuse(f"{os.path.basename(b)}: Versions/Current -> {target} is not a version directory name")
        ver_dir = os.path.join(b, "Versions", target)
        if os.path.isdir(ver_dir): return ver_dir
    elif os.path.isdir(cur):
        return cur
    a_dir = os.path.join(b, "Versions", "A")
    if os.path.isdir(a_dir): return a_dir
    return b


def _macos_bundle_root(b):
    if _is_macos_framework(b): return _framework_version_dir(b)
    if os.path.isdir(os.path.join(b, "Contents")): return os.path.join(b, "Contents")
    return b


def _macos_bundle_exe(b):
    if _is_macos_framework(b):
        root = _framework_version_dir(b); ip = os.path.join(root, "Resources", "Info.plist"); exe_dir = root
    elif os.path.isdir(os.path.join(b, "Contents")):
        root = os.path.join(b, "Contents"); ip = os.path.join(root, "Info.plist"); exe_dir = os.path.join(root, "MacOS")
    else:
        return None
    if not os.path.isfile(ip) or os.path.islink(ip): return None
    try:
        with open(ip, "rb") as f: name = plistlib.load(f).get("CFBundleExecutable")
    except Exception: return None
    if not isinstance(name, str) or name in ("", ".", "..") or "/" in name or "\0" in name: return None
    exe = os.path.join(exe_dir, name)
    return exe if os.path.isfile(exe) and not os.path.islink(exe) else None


def _cdhashes_of_file(exe_path):
    """Per-slice SHA-256 cdhashes (first 20 bytes, lowercase hex) of a signed Mach-O (thin or universal)."""
    with open(exe_path, "rb") as f: data = f.read()
    parts = [x[3] for x in slices(data)] if slices(data) else [data]
    out = []
    for sl in parts:
        im = Image(sl)
        if not im.sig: raise Refuse(f"{os.path.basename(exe_path)}: nested code is not signed")
        s = sl[im.sig[0]:]; n = struct.unpack_from(">I", s, 8)[0]
        bl = {struct.unpack_from(">I", s, 12 + 8 * i)[0]: s[struct.unpack_from(">I", s, 16 + 8 * i)[0]:struct.unpack_from(">I", s, 16 + 8 * i)[0] + struct.unpack_from(">I", s, struct.unpack_from(">I", s, 16 + 8 * i)[0] + 4)[0]] for i in range(n)}
        cd = bl.get(0x1000) if 0x1000 in bl and bl[0x1000][37] == 2 else bl.get(0)
        if cd is None: raise Refuse(f"{os.path.basename(exe_path)}: nested code has no CodeDirectory")
        out.append(hashlib.sha256(cd).hexdigest()[:40])
    return out


def _cdhash_entry(cds):
    return {"cdhash": bytes.fromhex(cds[0]), "requirement": " or ".join(f'(cdhash H"{h}")' for h in cds)}


def macos_code_resources(root, exe_rel, dual=False):
    """Build macOS _CodeSignature/CodeResources with cdhash sealing for nested bundles and bare Mach-O binaries."""
    def rule(rules, path):
        found = [v if isinstance(v, dict) else {} for k, v in rules.items() if re.match(k, path)]
        return max(found, key=lambda v: v.get("weight", 1.0)) if found else {"omit": True}
    one, two = {}, {}
    for dp, dn, fn in os.walk(root):
        dn.sort(); fn.sort()
        skip_dirs = []
        for d in list(dn):
            full = os.path.join(dp, d); rel = os.path.relpath(full, root)
            if rel.startswith("_CodeSignature"): skip_dirs.append(d); continue
            if os.path.islink(full):
                target = os.readlink(full)
                b = rule(MACOS_RULES2, rel)
                if not b.get("omit"): two[rel] = {"symlink": target}
                skip_dirs.append(d); continue
            b = rule(MACOS_RULES2, rel)
            if b.get("nested"):
                nested_exe = _macos_bundle_exe(full)
                if nested_exe:
                    two[rel] = _cdhash_entry(_cdhashes_of_file(nested_exe))
                    skip_dirs.append(d); continue
        for d in skip_dirs: dn.remove(d)
        for n in fn:
            full = os.path.join(dp, n); rel = os.path.relpath(full, root)
            if rel == exe_rel or rel.startswith("_CodeSignature/") or rel == "CodeResources": continue
            if os.path.islink(full):
                b = rule(MACOS_RULES2, rel)
                if not b.get("omit"): two[rel] = {"symlink": os.readlink(full)}
                continue
            if _is_macho_file(full) and rule(MACOS_RULES2, rel).get("nested"):
                two[rel] = _cdhash_entry(_cdhashes_of_file(full))
                continue
            with open(full, "rb") as f: body = f.read()
            a, b = rule(MACOS_RULES, rel), rule(MACOS_RULES2, rel)
            if not a.get("omit"):
                h = hashlib.sha1(body).digest()
                one[rel] = {"hash": h, "optional": True} if a.get("optional") else h
            if not b.get("omit"):
                two[rel] = {**({"hash": hashlib.sha1(body).digest()} if dual else {}), "hash2": hashlib.sha256(body).digest()}
                if b.get("optional"): two[rel]["optional"] = True
    out = plistlib.dumps({"files": one, "files2": two, "rules": MACOS_RULES, "rules2": MACOS_RULES2}, fmt=plistlib.FMT_XML)
    return re.sub(rb"<real>(\d+)\.0</real>", rb"<real>\1</real>", out)


def code_resources(files, executable, dual=False):
    """The bytes of _CodeSignature/CodeResources of a flat bundle. files: {path in the bundle: content (bytes) or the target of a symlink (str)}."""
    def rule(rules, path):
        found = [v if isinstance(v, dict) else {} for k, v in rules.items() if re.match(k, path)]; return max(found, key=lambda v: v.get("weight", 1.0)) if found else {"omit": True}
    one, two = {}, {}
    for path, body in files.items():
        if path == executable or path.startswith("_CodeSignature/") or path == "CodeResources": continue
        a, b = rule(RULES, path), rule(RULES2, path); link = isinstance(body, str)
        if not a.get("omit") and not link: h = hashlib.sha1(body).digest(); one[path] = {"hash": h, "optional": True} if a.get("optional") else h
        if not b.get("omit"):
            two[path] = {"symlink": body} if link else {**({"hash": hashlib.sha1(body).digest()} if dual else {}), "hash2": hashlib.sha256(body).digest()}
            if b.get("optional"): two[path]["optional"] = True
    out = plistlib.dumps({"files": one, "files2": two, "rules": RULES, "rules2": RULES2}, fmt=plistlib.FMT_XML)
    return re.sub(rb"<real>(\d+)\.0</real>", rb"<real>\1</real>", out)  # CoreFoundation writes a whole number without a fraction


def bundle_files(d):
    out = {}
    for dp, dn, fn in os.walk(d):
        for n in dn + fn:
            p = os.path.join(dp, n); rel = os.path.relpath(p, d)
            if os.path.islink(p): out[rel] = os.readlink(p)
            elif n in fn:
                with open(p, "rb") as f: out[rel] = f.read()
    return out


# ---------- sign ----------
def sign(data, identifier, signer, when, team=None, info=None, resources=None, entitlements=None, flags=0, page=14, dual=None, with_der=True):
    """The signed file. info, resources, entitlements: the bytes of Info.plist, _CodeSignature/CodeResources and the entitlements plist, or None. signer=None signs ad hoc."""
    if slices(data): return universal([(*x[:3], sign(x[3], identifier, signer, when, team, info, resources, entitlements, flags, page, dual, with_der)) for x in slices(data)])
    im = Image(data); old = im.sig; data = bytearray(data)
    if old: limit = old[0]
    else:
        if im.first - im.end < 16: raise Refuse("no room for LC_CODE_SIGNATURE")
        limit = align(len(data), 16); data += bytes(limit - len(data)); im.sig_at = im.end; struct.pack_into("<II", data, im.end, LC_CODE_SIGNATURE, 16); struct.pack_into("<II", data, 16, im.ncmds + 1, im.cmdsize + 16)
    if limit % 16: raise Refuse("the old signature does not start at a multiple of 16")
    ident = identifier.encode()
    if signer is None:
        flags |= ADHOC
        reqs = blob(0xFADE0C01, be(0))
    else:
        ca_oid = DEVID_CA_OID if any(DEVID_CA_OID in c for c in signer.certs[:-1]) or signer.cn.startswith(b"Developer ID ") else WWDR_OID
        reqs = requirements(ident, signer.cn, ca_oid)
    blobs = []; special = [info if info is not None else im.info, reqs]; ents = {}
    if resources is not None or entitlements is not None: special.append(resources)
    if entitlements is not None:
        ents = plistlib.loads(entitlements); x = blob(0xFADE7171, entitlements); special += [None, x]; blobs.append((5, x))
        if with_der: d = blob(0xFADE7172, entitlements_der(ents)); special += [None, d]; blobs.append((7, d))
    exec_flags = 0
    if im.filetype == 2:
        exec_flags = 1
        for k, v in EXEC_FLAGS.items(): exec_flags |= v if ents.get(k) is True else 0
    algos = ["sha1", "sha256"] if (im.dual() if dual is None else dual) else ["sha256"]; runtime = im.sdk if flags & RUNTIME else None
    make = lambda a: code_directory(bytes(data[:limit]), a, ident, team and team.encode(), special, flags, page, im.text, exec_flags, runtime)
    def assemble(directories, cms):
        cms_part = ([(0x10000, blob(0xFADE0B01, cms))] if cms is not None else [])
        parts = [(0, directories[0])] + [(2, reqs)] + blobs + [(0x1000 + i, d) for i, d in enumerate(directories[1:])] + cms_part
        at = 12 + 8 * (len(parts) + (cms is None)); index = b""; body = b""
        for t, b in parts: index += be(t, at + len(body)); body += b
        return index, body, at
    # the header names the reserved size and is hashed itself, so the size comes first: a CodeDirectory has the same length before and after
    # (codesign measures it as version 0x20400, without the 8 bytes of the runtime fields)
    index, body, at = assemble([make(a) for a in algos], None)
    if signer is None:
        reserved = align(at + len(body) + 8, 16)
    else:
        reserved = align(at + len(body) - 8 * len(algos) * (runtime is not None) + 18008 + 8 * (len(algos) > 1), 16)
    struct.pack_into("<II", data, im.sig_at + 8, limit, reserved); _, vms, off, _ = im.linkedit; size = limit + reserved - off; im.resize(data, max(vms, align(size, 0x4000)), size)
    made = [make(a) for a in algos]
    cms_bytes = b"" if signer is None else signer.cms(list(zip(algos, made)), when)
    index, body, _ = assemble(made, cms_bytes)
    sig = be(0xFADE0CC0, 12 + len(index) + len(body), len(index) // 8) + index + body
    if len(sig) > reserved: raise Refuse("the signature does not fit the space codesign reserves")
    return bytes(data[:limit]) + sig + (bytes(data[limit + len(sig):]) if old == (limit, reserved) else bytes(reserved - len(sig)))


def own_file(folder, name):
    """The path of the file NAME in FOLDER. A bundle can come from somebody else, so a name with a folder in it and a link are refused: they lead out of the bundle."""
    if not isinstance(name, str) or name in ("", ".", "..") or "/" in name or "\0" in name: raise Refuse(f"{name!r} is not the name of a file")
    path = os.path.join(folder, name)
    if os.path.islink(path) or not os.path.isfile(path): raise Refuse(f"{name} is a link or not a file")
    return path


def put(path, data):
    """Write the file PATH through a new file beside it: nothing goes through a link, and a stop in between leaves the old file. The mode stays, a new file gets 0644."""
    mode = stat.S_IMODE(os.lstat(path).st_mode) if os.path.lexists(path) and not os.path.islink(path) else 0o644
    fd, new = tempfile.mkstemp(prefix=".inix-", dir=os.path.dirname(path) or ".")
    try:
        with os.fdopen(fd, "wb") as f: f.write(data)
        os.chmod(new, mode); os.replace(new, path)
    except BaseException: os.unlink(new); raise


def sign_path(path, signer, when, team=None, entitlements=None, identifier=None, page=14, flags=0):
    """Sign a flat bundle, a macOS deep/versioned bundle (with cdhash sealing of nested code), or a single Mach-O file in place.
    An existing signature gives the identifier and the flags, as --preserve-metadata=identifier,flags,runtime does. Returns the files that were written."""
    bundle = os.path.isdir(path); info = res = None; macos_deep = False
    if bundle:
        macos_deep = os.path.isdir(os.path.join(path, "Contents")) or _is_macos_framework(path)
        if macos_deep:
            root = _macos_bundle_root(path)
            if _is_macos_framework(path):
                info_dir, exe_dir = os.path.join(root, "Resources"), root
            else:
                info_dir, exe_dir = root, os.path.join(root, "MacOS")
            if not os.path.isdir(info_dir): raise Refuse(f"{os.path.basename(path)}: no {os.path.relpath(info_dir, path)}/Info.plist")
            if not os.path.lexists(os.path.join(info_dir, "Info.plist")): raise Refuse(f"{os.path.basename(path)}: no {os.path.relpath(os.path.join(info_dir, 'Info.plist'), path)}")
            with open(own_file(info_dir, "Info.plist"), "rb") as f: info = f.read()
            pl = plistlib.loads(info); exe = own_file(exe_dir, pl["CFBundleExecutable"]); exe_rel = os.path.relpath(exe, root)
            identifier = identifier or pl["CFBundleIdentifier"]; seal = os.path.join(root, "_CodeSignature")
        else:
            root = path
            with open(own_file(path, "Info.plist"), "rb") as f: info = f.read()
            pl = plistlib.loads(info); exe = own_file(path, pl["CFBundleExecutable"]); exe_rel = pl["CFBundleExecutable"]
            identifier = identifier or pl["CFBundleIdentifier"]; seal = os.path.join(path, "_CodeSignature")
        if os.path.islink(seal) or os.path.islink(os.path.join(seal, "CodeResources")): raise Refuse("_CodeSignature is a link or has one for CodeResources")
    else: exe = own_file(*os.path.split(path))
    with open(exe, "rb") as f: data = f.read()
    ims = images(data); im = ims[0]; data0 = (slices(data) or [(0, 0, 0, data)])[0][3]; old = None
    if im.sig: at = im.sig[0] + struct.unpack_from(">I", data0, im.sig[0] + 16)[0]; old = data0[at:at + struct.unpack_from(">I", data0, at + 4)[0]]
    if old:
        ident = struct.unpack_from(">I", old, 20)[0]; flags |= struct.unpack_from(">I", old, 12)[0] & ~0x20002  # not ad hoc, not linker-signed
        if not bundle and not struct.unpack_from(">I", old, 12)[0] & 0x20000: identifier = identifier or old[ident:old.index(b"\0", ident)].decode()
    # an unsigned library: the file name without its extension (rcodesign's choice too; no Mac output seen)
    identifier = identifier or os.path.splitext(os.path.basename(path))[0]; written = [exe]
    if bundle:
        dual = any(i.dual() for i in ims)
        res = macos_code_resources(root, exe_rel, dual) if macos_deep else code_resources(bundle_files(path), exe_rel, dual)
    out = sign(data, identifier, signer, when, team, info, res, entitlements, flags, page)  # it can refuse, so nothing is written before
    if bundle: os.makedirs(seal, exist_ok=True); written.append(os.path.join(seal, "CodeResources")); put(written[1], res)
    put(exe, out); return written


# ---------- rebuild an existing signature ----------
def parse(data):
    """The inputs of an existing signature, read from the signed image."""
    im = Image(data)
    if not im.sig: raise Refuse("not signed")
    s = data[im.sig[0]:]; u = lambda p: struct.unpack_from(">I", s, p)[0]; n = u(8)
    b = {u(12 + 8 * i): s[u(16 + 8 * i):u(16 + 8 * i) + u(u(16 + 8 * i) + 4)] for i in range(n)}; cd = b[0]; w = lambda p: struct.unpack_from(">I", cd, p)[0]
    if 0x10000 not in b or len(b[0x10000]) <= 8: raise Refuse("an ad hoc signature: no certificate to rebuild it with")
    text = lambda p: cd[p:cd.index(b"\0", p)].decode(); cms = b[0x10000][8:]
    other = Refuse("a signature in another form: an older codesign, Apple's own or a cloud-managed certificate")
    if b"\0\0\xa0\x82" not in cms[:80] or w(8) < 0x20400: raise other
    p = cms.index(bytes.fromhex(OID["data"]) + b"\0\0") + 11; _, q, e = tlv(cms, p); certs = []
    while q < e: k = tlv(cms, q)[2]; certs.append(cms[q:k]); q = k
    _, q, _ = tlv(cms, e); _, q, _ = tlv(cms, q); q = tlv(cms, q)[2]; q = tlv(cms, q)[2]; q = tlv(cms, q)[2]; _, a, q = tlv(cms, q); attrs = cms[a:q]; q = tlv(cms, q)[2]; _, a, z = tlv(cms, q)
    both = attrs[max(attrs.find(bytes.fromhex(OID["cdhashes2"])), 0):]
    if 0x1000 in b and both.find(bytes.fromhex(OID["sha256"])) < both.find(bytes.fromhex(OID["sha1"])): raise other  # macOS 10.14 named SHA-256 first
    at = attrs.index(bytes.fromhex(OID["time"])) + 9; _, t, _ = tlv(attrs, at); _, t, te = tlv(attrs, t)
    when = datetime.datetime.strptime(attrs[t:te].decode(), "%y%m%d%H%M%SZ")
    return im, {"identifier": text(w(20)), "team": text(w(48)) if w(8) >= 0x20200 and w(48) else None, "flags": w(12), "page": cd[39], "dual": 0x1000 in b, "with_der": 7 in b,
                "entitlements": b[5][8:] if 5 in b else None, "when": when}, certs, cms[a:z], u(4), im.sig


def unsigned(data, im):
    """The image as it was before codesign added the signature: command, data and __LINKEDIT size are gone. A __LINKEDIT that is larger in memory than the file needs stays."""
    d = bytearray(data[:im.sig[0]]); _, vms, off, fsz = im.linkedit; size = im.sig[0] - off
    if im.sig_last: d[im.sig_at:im.sig_at + 16] = bytes(16); struct.pack_into("<II", d, 16, im.ncmds - 1, im.cmdsize - 16)
    else: raise Refuse("LC_CODE_SIGNATURE is not the last load command")
    im.resize(d, align(size, 0x4000) if vms == align(fsz, 0x4000) else vms, size); return bytes(d)


def check_rsa(cert, data, value):
    with tempfile.TemporaryDirectory(prefix="apple-codesign-") as t:
        with open(t + "/c", "wb") as f: f.write(cert)
        with open(t + "/s", "wb") as f: f.write(value)
        with open(t + "/k", "wb") as f: f.write(subprocess.run(["openssl", "x509", "-inform", "DER", "-in", t + "/c", "-noout", "-pubkey"], capture_output=True).stdout)
        return subprocess.run(["openssl", "dgst", "-sha256", "-verify", t + "/k", "-signature", t + "/s"], input=data, capture_output=True).returncode == 0


def rebuild(data, info=None, resources=None):
    """(the image signed again from its unsigned form, {what was checked}). The private key is not here: the signature value comes from the file, and counts only if
    it is the leaf certificate's RSA signature of the attributes that this module made. So with the key, sign() would give the same value."""
    if slices(data):
        parts = [(x, *rebuild(x[3], info, resources)) for x in slices(data)]; mine = universal([(*x[:3], m) for x, m, _ in parts]); every = all(r["signature"] for _, _, r in parts)
        return mine, {**parts[0][2], "signature": every, "file": mine == data and every, "tail": any(r["tail"] for _, _, r in parts)}
    im, kw, certs, value, length, sig = parse(data); good = []
    def rsa(attrs): good.append(check_rsa(certs[-1], attrs, value)); return value
    when = kw.pop("when"); ident = kw.pop("identifier"); mine = sign(unsigned(data, im), ident, Signer(certs, rsa), when, info=info, resources=resources, **kw); end = sig[0] + length
    return mine, {"signature": mine[:end] == data[:end] and good == [True], "file": mine == data and good == [True], "tail": data[end:].strip(b"\0") != b"", "page": kw["page"], "identifier": ident}


def tree(path):
    """{path: content or symlink target} of an .ipa, a directory or one file."""
    if os.path.isdir(path): return bundle_files(path)
    with open(path, "rb") as f: head = f.read(4)
    if head != b"PK\3\4":
        with open(path, "rb") as f: return {os.path.basename(path): f.read()}
    with zipfile.ZipFile(path) as z: return {i.filename: z.read(i).decode() if stat.S_ISLNK(i.external_attr >> 16) else z.read(i) for i in z.infolist() if not i.is_dir()}


def verify(path):
    """[(name, True, False or None, note)] for each resource seal and each Mach-O file; None: not a signature that `codesign --sign` of this module's form made."""
    t = tree(path); out = []
    for name in sorted(t):
        b = t[name]; d = name.rpartition("/")[0]; pre = d + "/" if d else ""
        if isinstance(b, str) or b[:4] not in (*THIN, b"\xca\xfe\xba\xbe"): continue
        if name.startswith("SwiftSupport/"): out.append((name, None, "signed by Apple, an export copies it")); continue
        info, res = (t.get(pre + "Info.plist"), t.get(pre + "_CodeSignature/CodeResources")) if not name.endswith(".dylib") else (None, None)
        if res is not None and info is not None and plistlib.loads(info).get("CFBundleExecutable") == name[len(pre):]:
            files = {k[len(pre):]: v for k, v in t.items() if k.startswith(pre)}; dual = b"<key>hash</key>" in res.split(b"<key>files2</key>")[-1]  # so that a 32-bit image needs no reader
            out.append((pre + "_CodeSignature/CodeResources", code_resources(files, name[len(pre):], dual) == res, f"{len(res)} bytes"))
        try: mine, r = rebuild(b, info, res)
        except (Refuse, ValueError, struct.error) as e: out.append((name, None, str(e))); continue
        out.append((name, r["signature"] and (r["file"] or r["tail"]), f"{len(b)} bytes, page 2^{r['page']}" + (", rest of an older signature in the unused space" if r["tail"] and not r["file"] else "")))
    return out


# ---------- self-test ----------
def linked_image(minos=(17, 0), sdk=(27, 0), platform=2, filetype=2, seed=b"iNIX", size=40000, install_name=None, cpu=(0x100000C, 0)):
    """A small image with __TEXT and __LINKEDIT, enough for codesign's rules (no code in it runs). cpu: arm64, or (0x200000C, 1) for arm64_32, a 32-bit image."""
    wide = cpu[0] >> 24 == 1
    seg = lambda n, vma, vms, off, fs, prot, secs=b"", k=0: struct.pack("<II16s4Q4I" if wide else "<II16s8I", LC_SEGMENT_64 if wide else LC_SEGMENT, (72 if wide else 56) + len(secs), n, vma, vms, off, fs, prot, prot, k, 0) + secs
    base = (1 << 32 if wide else 0x4000) if filetype == 2 else 0; text = align(size, 0x4000); le = seed * 100
    sec = struct.pack("<16s16sQQ8I" if wide else "<16s16s9I", b"__text", b"__TEXT", base + 0x1000, 64, 0x1000, 2, 0, 0, 0x80000400, 0, 0, *([0] * wide))
    cmds = ([seg(b"__PAGEZERO", 0, base, 0, 0, 0)] if base else []) + [seg(b"__TEXT", base, text, 0, text, 5, sec, 1), seg(b"__LINKEDIT", base + text, 0x4000, text, len(le), 1),
            struct.pack("<6I", LC_BUILD_VERSION, 24, platform, minos[0] << 16 | minos[1] << 8, sdk[0] << 16 | sdk[1] << 8, 0), struct.pack("<6I", 2, 24, text, 0, text, 0)]
    if install_name: n = install_name.encode(); n += bytes(8 - len(n) % 8); cmds.append(struct.pack("<6I", 0xD, 24 + len(n), 24, 1, 0x10000, 0x10000) + n)
    head = struct.pack("<7I", 0xFEEDFACF if wide else 0xFEEDFACE, *cpu, filetype, len(cmds), sum(map(len, cmds)), 0x200085 if filetype == 2 else 0x100085) + bytes(4 * wide) + b"".join(cmds)
    body = bytearray(text); body[:len(head)] = head; h = seed
    for i in range(0x1000, text, 32): h = hashlib.sha256(h).digest(); body[i:i + 32] = h
    return bytes(body) + le


def self_test():
    bad = []
    def ok(name, cond, note=""):
        print(("ok   " if cond else "FAIL ") + name + ("" if cond else f" ({note})")); bad.extend([] if cond else [name])
    def refused(name, fn, text):
        try: fn(); ok(name, False, "accepted")
        except Refuse as e: ok(name, text in str(e), e)
    T = datetime.datetime(2026, 1, 2, 3, 4, 5); ent = plistlib.dumps({"application-identifier": "TEAM000001.dev.inix.a", "get-task-allow": True, "x": ["a", 5]}, fmt=plistlib.FMT_XML)
    # the exact form of the parts that need no key, as Apple writes them
    got = entitlements_der({"b": True, "a": ["x", 200]}).hex(); ok("DER entitlements of a known list", got == "701b020101b016" "300c0c0161" "30070c0178020200c8" "30060c01620101ff", got)
    r = requirements(b"dev.inix.a", b"Apple Distribution: A (TEAM000001)")
    ok("the designated requirement has the bytes of `csreq` for this text", r[:20] == be(0xFADE0C01, len(r), 1, 3, 20) and r[20:].startswith(be(0xFADE0C00, len(r) - 20, 1, 6, 2, 10) + b"dev.inix.a\0\0" + be(6, 15, 6, 11, 0, 10) + b"subject.CN\0\0" + be(1, 34))
       and r.endswith(be(14, 1, 10) + bytes.fromhex("2a864886f76364060201") + b"\0\0" + be(0)), r.hex())
    with tempfile.TemporaryDirectory(prefix="apple-codesign-", dir=os.environ.get("INIX_TEST_TMPDIR") or None) as d:
        P = lambda *a: os.path.join(d, *a); run = lambda *a: subprocess.run(["openssl", *a], check=True, capture_output=True).stdout
        def cert(n, cn, by=None, ext="basicConstraints=critical,CA:TRUE"):
            run("req", "-new", "-newkey", "rsa:2048", "-nodes", "-keyout", P(n + ".key"), "-out", P(n + ".csr"), "-subj", f"/O=iNIX self-test/CN={cn}")
            with open(P(n + ".ext"), "w") as f: f.write(ext + "\n")
            run("x509", "-req", "-in", P(n + ".csr"), "-days", "30", "-extfile", P(n + ".ext"), "-out", P(n + ".pem"), *(["-CA", P(by + ".pem"), "-CAkey", P(by + ".key"), "-CAcreateserial"] if by else ["-signkey", P(n + ".key")]))
            return run("x509", "-in", P(n + ".pem"), "-outform", "DER")
        root = cert("root", "Self-Test Root"); inter = cert("inter", "Self-Test Intermediate", "root"); leaf = cert("leaf", "Apple Distribution: iNIX (TEAM000001)", "inter", "extendedKeyUsage=critical,codeSigning")
        S = Signer([inter, root, leaf], key_signer(P("leaf.key"))); ok("the common name comes from the leaf", S.cn == b"Apple Distribution: iNIX (TEAM000001)", S.cn); img = linked_image(); watch = linked_image((10, 0), platform=4, cpu=(0x200000C, 1))
        for name, kw, im in (("an app", dict(info=b"I", resources=b"R", entitlements=ent), img), ("a framework", dict(info=b"I", resources=b"R"), linked_image(filetype=6)), ("a dylib", {}, linked_image(filetype=6)),
                             ("a dylib for iOS 10, with two CodeDirectories", {}, linked_image((10, 0), filetype=6)), ("an app with the hardened runtime", dict(info=b"I", resources=b"R", entitlements=ent, flags=RUNTIME), img),
                             ("an app signed on macOS 15", dict(info=b"I", resources=b"R", entitlements=ent, page=12), img), ("a 32-bit watch app", dict(info=b"I", resources=b"R", entitlements=ent), watch)):
            one = sign(im, "dev.inix.a", S, T, "TEAM000001", **kw); back, res = rebuild(one, kw.get("info"), kw.get("resources"))
            ok(f"{name}: signed twice gives the same bytes, and rebuild() reads all inputs back", one == sign(im, "dev.inix.a", S, T, "TEAM000001", **kw) and res["file"] and back == one, res)
            ok(f"{name}: signing it again changes nothing", sign(one, "dev.inix.a", S, T, "TEAM000001", **kw) == one)
            x = Image(one); need = struct.unpack_from(">I", one, x.sig[0] + 4)[0] - len(S.cms([("sha256", b"")], T)) - 8
            ok(f"{name}: the signature ends the file, at 16-byte multiples, with 18000 bytes for the CMS", sum(x.sig) == len(one) and not x.sig[0] % 16 and not x.sig[1] % 16 and 17900 < x.sig[1] - need < 18200, (x.sig, need))
        worse = bytearray(sign(img, "dev.inix.a", S, T)); worse[0x1000] ^= 1; ok("rebuild() finds one changed code byte", not rebuild(bytes(worse))[1]["signature"])
        other = sign(img, "dev.inix.a", Signer([inter, root, leaf], key_signer(P("inter.key"))), T); ok("rebuild() finds a signature of another key", not rebuild(other)[1]["signature"])
        for kind, *more in (("EC", "-pkeyopt", "ec_paramgen_curve:P-256"), ("RSA-PSS", "-pkeyopt", "rsa_keygen_bits:2048"), ("ED25519",)):
            run("genpkey", "-algorithm", kind, *more, "-out", P(kind)); refused(f"a key of the kind {kind}: openssl signs with it, the CMS would call it RSA", lambda: key_signer(P(kind)), "not an RSA key")
        refused("a file that is no key", lambda: key_signer(P("leaf.pem")), "cannot read the key")
        fat = universal([(0x200000C, 1, 14, watch), (0x100000C, 0, 14, img)]); one = sign(fat, "dev.inix.a", S, T, "TEAM000001", b"I", b"R", ent); x = slices(one)
        ok("a universal file: each slice is signed as if alone, at its alignment", [i[3] for i in x] == [sign(i[3], "dev.inix.a", S, T, "TEAM000001", b"I", b"R", ent) for i in slices(fat)] and
           not any(struct.unpack_from(">I", one, 16 + 20 * i)[0] % 0x4000 for i in range(2)) and rebuild(one, b"I", b"R")[1]["file"])
        refused("another file", lambda: sign(bytes(100), "a", S, T), "not a Mach-O"); refused("an unsigned file has nothing to rebuild", lambda: rebuild(img), "not signed")
        # malformed Mach-O headers and load commands must refuse cleanly instead of looping or reading out of bounds
        def bad_macho(magic, cmds, ncmds=None, sizeofcmds=None, pad=b""):
            hdr = struct.pack("<7I", magic, 0x100000C, 0, 2, len(cmds) if ncmds is None else ncmds, sum(map(len, cmds)) if sizeofcmds is None else sizeofcmds, 0) + (bytes(4) if magic == 0xFEEDFACF else b"")
            return hdr + b"".join(cmds) + pad
        refused("truncated 64-bit Mach-O header", lambda: Image(THIN[0] + bytes(12)), "truncated Mach-O header")
        refused("truncated 32-bit Mach-O header", lambda: Image(THIN[1] + bytes(12)), "truncated Mach-O header")
        refused("load commands extending past file", lambda: Image(bad_macho(0xFEEDFACF, [], ncmds=0, sizeofcmds=64)), "truncated load commands")
        refused("cmdsize 0 load command (DoS)", lambda: Image(bad_macho(0xFEEDFACF, [struct.pack("<II", 0x99, 0)])), "smaller than 8 bytes")
        refused("cmdsize < 8 load command", lambda: Image(bad_macho(0xFEEDFACF, [struct.pack("<II", 0x99, 4)])), "smaller than 8 bytes")
        refused("load command walking past sizeofcmds", lambda: Image(bad_macho(0xFEEDFACF, [struct.pack("<II", 0x99, 16)], sizeofcmds=8)), "past sizeofcmds")
        refused("ncmds exceeding sizeofcmds", lambda: Image(bad_macho(0xFEEDFACF, [], ncmds=0xFFFFFFFF, sizeofcmds=0)), "past sizeofcmds")
        refused("truncated LC_SEGMENT_64 command", lambda: Image(bad_macho(0xFEEDFACF, [struct.pack("<II", LC_SEGMENT_64, 16) + bytes(8)])), "truncated segment command")
        refused("truncated LC_SEGMENT command", lambda: Image(bad_macho(0xFEEDFACE, [struct.pack("<II", LC_SEGMENT, 16) + bytes(8)])), "truncated segment command")
        refused("segment sections past load command", lambda: Image(bad_macho(0xFEEDFACF, [struct.pack("<II16s4Q4I", LC_SEGMENT_64, 72, b"__LINKEDIT", 0, 0, 0, 0, 1, 1, 1, 0)])), "sections extend past load command")
        refused("truncated LC_CODE_SIGNATURE command", lambda: Image(bad_macho(0xFEEDFACF, [struct.pack("<II", LC_CODE_SIGNATURE, 12) + bytes(4)])), "truncated LC_CODE_SIGNATURE")
        refused("truncated LC_BUILD_VERSION command", lambda: Image(bad_macho(0xFEEDFACF, [struct.pack("<II", LC_BUILD_VERSION, 16) + bytes(8)])), "truncated LC_BUILD_VERSION")
        refused("truncated LC_VERSION_MIN command", lambda: Image(bad_macho(0xFEEDFACF, [struct.pack("<II", 0x25, 12) + bytes(4)])), "truncated LC_VERSION_MIN")
        b = P("A.app"); os.makedirs(P("A.app/en.lproj")); os.makedirs(P("A.app/Frameworks/F.framework"))
        for n, v in (("Info.plist", plistlib.dumps({"CFBundleExecutable": "A", "CFBundleIdentifier": "dev.inix.a"})), ("A", img), ("PkgInfo", b"APPL????"), ("en.lproj/a.strings", b"s"), (".DS_Store", b"d"),
                     ("Frameworks/F.framework/F", linked_image(filetype=6)), ("Frameworks/F.framework/Info.plist", plistlib.dumps({"CFBundleExecutable": "F", "CFBundleIdentifier": "dev.inix.f"}))):
            with open(P("A.app", n), "wb") as f: f.write(v)
        sign_path(P("A.app/Frameworks/F.framework"), S, T, "TEAM000001"); sign_path(b, S, T, "TEAM000001", ent); v = verify(b)
        ok("a bundle with a framework: every seal and signature is rebuilt", len(v) == 4 and all(x[1] for x in v), v)
        with open(P("A.app/_CodeSignature/CodeResources"), "rb") as f: seal = plistlib.load(f)
        ok("the seal: `files` holds Info.plist, `files2` does not; the framework's files are in both", "Info.plist" in seal["files"] and not {"Info.plist", "PkgInfo", ".DS_Store", "A"} & set(seal["files2"]) and
           "Frameworks/F.framework/F" in seal["files2"] and seal["files2"]["en.lproj/a.strings"].get("optional") is True and "hash" not in seal["files2"]["en.lproj/a.strings"], sorted(seal["files2"]))
        with open(P("A.app/en.lproj/a.strings"), "wb") as f: f.write(b"t")
        ok("verify finds a changed resource", [x[1] for x in verify(b) if x[0] == "_CodeSignature/CodeResources"] == [False])
        os.makedirs(P("M.app/Contents")); refused("a macOS bundle without Info.plist", lambda: sign_path(P("M.app"), S, T), "Info.plist")
        r_devid = requirements(b"dev.inix.mac", b"Developer ID Application: A (TEAM000001)")
        ok("Developer ID designated requirement uses OID_DEVID_CA (1.2.840.113635.100.6.2.6)", DEVID_CA_OID in r_devid and WWDR_OID not in r_devid, r_devid.hex())
        mac = P("MacSeal.app"); mac_fw = P("MacSeal.app/Contents/Frameworks/F.framework/Versions/A")
        os.makedirs(P("MacSeal.app/Contents/MacOS")); os.makedirs(P("MacSeal.app/Contents/Resources")); os.makedirs(mac_fw + "/Resources"); os.makedirs(mac_fw + "/Libraries")
        os.symlink("A", P("MacSeal.app/Contents/Frameworks/F.framework/Versions/Current"))
        os.symlink("Versions/Current/F", P("MacSeal.app/Contents/Frameworks/F.framework/F"))
        os.symlink("Versions/Current/Resources", P("MacSeal.app/Contents/Frameworks/F.framework/Resources"))
        for p_, v in ((P("MacSeal.app/Contents/Info.plist"), plistlib.dumps({"CFBundleExecutable": "MacSeal", "CFBundleIdentifier": "dev.inix.macseal"})),
                      (P("MacSeal.app/Contents/MacOS/MacSeal"), linked_image(minos=(14, 0), platform=1)),
                      (P("MacSeal.app/Contents/Resources/data.txt"), b"hello"),
                      (mac_fw + "/Resources/Info.plist", plistlib.dumps({"CFBundleExecutable": "F", "CFBundleIdentifier": "dev.inix.f"})),
                      (mac_fw + "/F", linked_image(minos=(14, 0), platform=1, filetype=6)),
                      (mac_fw + "/Libraries/libnested.dylib", linked_image(minos=(14, 0), platform=1, filetype=6))):
            with open(p_, "wb") as f: f.write(v)
        sign_path(mac_fw + "/Libraries/libnested.dylib", S, T, "TEAM000001")
        sign_path(P("MacSeal.app/Contents/Frameworks/F.framework"), S, T, "TEAM000001")
        sign_path(mac, S, T, "TEAM000001")
        with open(P("MacSeal.app/Contents/_CodeSignature/CodeResources"), "rb") as f: mac_cr = plistlib.load(f)
        with open(mac_fw + "/_CodeSignature/CodeResources", "rb") as f: fw_cr = plistlib.load(f)
        ok("macOS CodeResources seals nested framework by cdhash and nested dylib by hash2",
           "cdhash" in mac_cr["files2"].get("Frameworks/F.framework", {})
           and "hash2" in fw_cr["files2"].get("Libraries/libnested.dylib", {})
           and "cdhash" not in fw_cr["files2"].get("Libraries/libnested.dylib", {})
           and mac_cr["files2"].get("Resources/data.txt", {}).get("hash2") == hashlib.sha256(b"hello").digest()
           and mac_cr["rules"] == MACOS_RULES and mac_cr["rules2"] == MACOS_RULES2,
           (mac_cr["files2"], fw_cr["files2"]))
        mac_adhoc = P("MacAdhoc.app"); os.makedirs(mac_adhoc + "/Contents/MacOS")
        with open(mac_adhoc + "/Contents/Info.plist", "wb") as f: f.write(plistlib.dumps({"CFBundleExecutable": "MacAdhoc", "CFBundleIdentifier": "dev.inix.macadhoc"}))
        with open(mac_adhoc + "/Contents/MacOS/MacAdhoc", "wb") as f: f.write(linked_image(minos=(14, 0), platform=1))
        sign_path(mac_adhoc, None, T)
        adhoc_bytes = open(mac_adhoc + "/Contents/MacOS/MacAdhoc", "rb").read()
        adhoc_im = Image(adhoc_bytes)
        adhoc_sb = adhoc_bytes[adhoc_im.sig[0]:]
        adhoc_cd_off = struct.unpack_from(">I", adhoc_sb, 16)[0]
        ok("macOS ad hoc sign_path sets CS_ADHOC", struct.unpack_from(">I", adhoc_sb, adhoc_cd_off + 12)[0] & ADHOC != 0)
        # a bundle of somebody else: no name and no link in it may lead the signer to a file outside
        def write(path, data):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f: f.write(data)
        def everything(folder): return {os.path.relpath(os.path.join(dp, n), folder): open(os.path.join(dp, n), "rb").read() for dp, _, fn in os.walk(folder) for n in fn}
        victim = P("outside/V"); write(victim, img); write(P("outside/Info.plist"), plistlib.dumps({"CFBundleExecutable": "V", "CFBundleIdentifier": "dev.inix.v"})); os.makedirs(P("outside/seal")); write(P("outside/seal/CodeResources"), b"old"); before = everything(P("outside"))
        def bundle(name, executable="V"): write(P(name, "V"), img); write(P(name, "Info.plist"), plistlib.dumps({"CFBundleExecutable": executable, "CFBundleIdentifier": "dev.inix.v"})); return P(name)
        def link(target, path): os.path.lexists(path) and os.unlink(path); os.symlink(target, path)
        for n, (what, executable, place, target, why) in enumerate((("an executable named with ..", "../outside/V", None, None, "not the name of a file"), ("an executable with an absolute name", victim, None, None, "not the name of a file"),
                ("no name of an executable", "", None, None, "not the name of a file"), ("a list for the name", ["V"], None, None, "not the name of a file"), ("a link for the executable", "V", "V", victim, "a link"),
                ("a link for Info.plist", "V", "Info.plist", P("outside/Info.plist"), "a link"), ("a link for _CodeSignature", "V", "_CodeSignature", P("outside/seal"), "a link"),
                ("a link for CodeResources", "V", "_CodeSignature/CodeResources", P("outside/seal/CodeResources"), "a link"))):
            b = bundle(f"bad{n}.app", executable)
            if place: os.makedirs(os.path.dirname(os.path.join(b, place)), exist_ok=True); link(target, os.path.join(b, place))
            refused(f"{what} is refused", lambda: sign_path(b, S, T), why); ok(f"{what}: no file outside the bundle has changed", everything(P("outside")) == before)
        b = bundle("plain.app"); os.symlink(victim, b + "/V.signing"); os.makedirs(b + "/_CodeSignature"); os.link(P("outside/seal/CodeResources"), b + "/_CodeSignature/CodeResources"); made = sign_path(b, S, T)
        ok("a link with the name of an old temporary file, and a hard link: the bundle is signed and nothing outside it is written", everything(P("outside")) == before and all(x[1] for x in verify(b)) and len(made) == 2 and
           sorted(os.listdir(b)) == ["Info.plist", "V", "V.signing", "_CodeSignature"] and os.listdir(b + "/_CodeSignature") == ["CodeResources"], (sorted(os.listdir(b)), verify(b)))
        ok("the seal has the mode of codesign's, whatever the umask of the host", stat.S_IMODE(os.stat(sign_path(bundle("umask.app"), S, T)[1]).st_mode) == 0o644)
        link(victim, P("lib.dylib")); refused("a link for a single file is refused", lambda: sign_path(P("lib.dylib"), S, T), "a link"); ok("and its target has not changed", everything(P("outside")) == before)
        b = bundle("late.app"); write(b + "/V", b"no code"); names = sorted(os.listdir(b)); refused("a file that cannot be signed", lambda: sign_path(b, S, T), "not a Mach-O"); ok("a refusal writes nothing", sorted(os.listdir(b)) == names)
    print("apple_codesign self-test:", "FAILED " + ", ".join(bad) if bad else "passed"); return bool(bad)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Apple's code signature layout, byte for byte"); ap.add_argument("--self-test", action="store_true"); sub = ap.add_subparsers(dest="cmd")
    v = sub.add_parser("verify"); v.add_argument("path", nargs="+"); a = ap.parse_args(argv)
    if a.self_test: return self_test()
    if a.cmd != "verify": ap.error("give a command: verify or --self-test")
    bad = 0
    for p in a.path:
        for name, same, note in verify(p): print({True: "same ", False: "DIFF ", None: "skip "}[same] + f"{p}: {name}: {note}"); bad += same is False
    return bool(bad)


if __name__ == "__main__": sys.exit(main())
