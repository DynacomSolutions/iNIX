#!/usr/bin/env python3
"""11.INIX-573: redo the CMS signature of an identity-signed Mach-O after its CodeDirectory was patched (standard library plus the openssl command line).

  cmsresign.py P12 PASSWORD_FILE FILE...     redo the CMS of every slice of each file
  cmsresign.py --self-test

rcodesign writes the DER entitlements only for MH_EXECUTE and the main-binary flag only for a program, so the codesign stand-in signs a plug-in (MH_BUNDLE) as a program and then retypes it
and fixes the CodeDirectory (reseal_bundle: exec-segment flag, hash of page 0). An ad hoc signature has no CMS, so that is enough; an identity signature covers the CodeDirectory and breaks.
The CMS rcodesign writes has a fixed shape, a SignerInfo with the signed attributes contentType, signingTime, messageDigest, Apple's cdhashes (1.2.840.113635.100.9.2: SHA-256 of the
CodeDirectory; 100.9.1: a plist with its first 20 bytes) and a SHA-256 RSA signature. Every value that depends on the CodeDirectory has a fixed length, so this replaces them in place,
signs the DER of the attribute set (tag SET) with the private key of the p12 (openssl, a 0600 temporary file removed at once) and writes the 256 byte signature back: the slice keeps its size.
shortcut: RSA keys and either a single SHA-256 CodeDirectory or a SHA-1 primary with one SHA-256 alternate (10.INIX-578); an ECDSA key is refused. Upgrade when watchOS device code is identity-signed.
"""
import base64, hashlib, os, re, struct, subprocess, sys, tempfile

OID_CT = bytes.fromhex("06092a864886f70d010903")           # contentType
OID_MD = bytes.fromhex("06092a864886f70d010904")           # messageDigest
OID_CDH2 = bytes.fromhex("06092a864886f76364" + "0902")   # 1.2.840.113635.100.9.2
SHA256_OID = bytes.fromhex("0609608648016503040201")


class Error(Exception): pass


def patch_cms(cms, cd, key_pem, alt=None):
    """The CMS DER `cms` with the CodeDirectory-dependent attributes replaced for `cd` and the signature redone with the private key at `key_pem`; same length."""
    cms = bytearray(cms); h = hashlib.sha256(cd).digest()
    ct = cms.find(b"\x30\x18" + OID_CT)
    if ct < 0: raise Error("no signed attributes in the CMS (an ad hoc signature has none)")
    for hl in (2, 3, 4):   # A0 + length bytes before the first attribute
        a0 = ct - hl
        if a0 >= 0 and cms[a0] == 0xA0:
            n = (cms[a0 + 1] if hl == 2 else int.from_bytes(cms[a0 + 2:a0 + hl], "big"))
            if hl == 2 and cms[a0 + 1] >= 0x80: continue
            if hl > 2 and cms[a0 + 1] != 0x80 + hl - 2: continue
            end = ct + n
            if end + 15 + 4 + 256 == len(cms) and cms[end:end + 2] == b"\x30\x0d": break
    else: raise Error("the SignerInfo is not the shape rcodesign writes")
    attrs = cms[ct:end]
    old_md = attrs.find(OID_MD + b"\x31\x22\x04\x20"); old_c2 = attrs.find(OID_CDH2 + b"\x31\x2f\x30\x2d" + SHA256_OID + b"\x04\x20")
    pl = re.search(rb"<data>\s*([A-Za-z0-9+/=]{28})\s*</data>", attrs)
    if min(old_md, old_c2 if alt is None else 0) < 0 or not pl: raise Error("a signed attribute is missing: messageDigest, cdhash (9.2) or the cdhash plist (9.1)")
    attrs[old_md + 15:old_md + 15 + 32] = h
    if alt is None:
        attrs[old_c2 + len(OID_CDH2) + 4 + len(SHA256_OID) + 2:old_c2 + len(OID_CDH2) + 4 + len(SHA256_OID) + 2 + 32] = h
        attrs[pl.start(1):pl.end(1)] = base64.b64encode(h[:20])
    else:   # 10.INIX-578: SHA-1 primary plus SHA-256 alternate (watchOS device code): 9.2 holds the SHA-1 of the primary and the SHA-256 of the alternate, the plist their first 20 bytes in that order
        OID_SHA1 = bytes.fromhex("06052b0e03021a0414"); h1, h2 = hashlib.sha1(cd).digest(), hashlib.sha256(alt).digest()
        base = attrs.find(OID_CDH2); s1 = attrs.find(OID_SHA1, base); s2 = attrs.find(SHA256_OID + b"\x04\x20", base)
        pls = list(re.finditer(rb"<data>\s*([A-Za-z0-9+/=]{28})\s*</data>", attrs))
        if min(base, s1, s2) < 0 or len(pls) != 2: raise Error("the SHA-1 plus SHA-256 cdhash attributes are not the shape rcodesign writes")
        attrs[s1 + len(OID_SHA1):s1 + len(OID_SHA1) + 20] = h1; attrs[s2 + len(SHA256_OID) + 2:s2 + len(SHA256_OID) + 2 + 32] = h2
        for m, v in zip(reversed(pls), (h2[:20], h1[:20])): attrs[m.start(1):m.end(1)] = base64.b64encode(v)
    cms[ct:end] = attrs
    to_sign = b"\x31" + bytes(cms[a0 + 1:end])   # the DER of the attribute set: tag SET instead of [0]
    p = subprocess.run(["openssl", "dgst", "-sha256", "-sign", key_pem], input=to_sign, capture_output=True)
    if p.returncode or len(p.stdout) != 256: raise Error("openssl could not sign with the key (RSA 2048 expected)")
    cms[-256:] = p.stdout
    return bytes(cms)


def slices(d):
    if d[:4] in (b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"):
        wide = d[:4] == b"\xca\xfe\xba\xbf"; n = struct.unpack(">I", d[4:8])[0]; sz = 32 if wide else 20
        for i in range(n):
            e = struct.unpack(">IIQQII" if wide else ">IIIII", d[8 + sz * i:8 + sz * (i + 1)]); yield e[2], e[3]
    else: yield 0, len(d)


def resign_file(path, p12, pwfile):
    d = bytearray(open(path, "rb").read()); done = 0
    key = subprocess.run(["openssl", "pkcs12", "-in", p12, "-nocerts", "-nodes", "-passin", f"file:{pwfile}"], capture_output=True)
    if key.returncode: raise Error("openssl could not read the p12")
    with tempfile.TemporaryDirectory(prefix="inix-cms-") as t:
        k = os.path.join(t, "k.pem"); fd = os.open(k, os.O_WRONLY | os.O_CREAT, 0o600)
        with os.fdopen(fd, "wb") as f: f.write(key.stdout)
        for off, size in slices(d):
            if d[off:off + 4] not in (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe"): continue   # 10.INIX-578: arm64_32 is a 32-bit Mach-O with a 28 byte header
            cmd = off + (32 if d[off:off + 4] == b"\xcf\xfa\xed\xfe" else 28); sig = None
            for _ in range(struct.unpack("<I", d[off + 16:off + 20])[0]):
                c, s = struct.unpack("<II", d[cmd:cmd + 8])
                if c == 0x1d: sig = off + struct.unpack("<I", d[cmd + 8:cmd + 12])[0]; break
                cmd += s
            if sig is None or d[sig:sig + 4] != b"\xfa\xde\x0c\xc0": continue
            blobs = {}
            for i in range(struct.unpack(">I", d[sig + 8:sig + 12])[0]):
                t_, o = struct.unpack(">II", d[sig + 12 + 8 * i:sig + 20 + 8 * i]); blobs[t_] = (sig + o, struct.unpack(">I", d[sig + o + 4:sig + o + 8])[0])
            alts = [x for x in blobs if 0x1000 <= x < 0x1005]
            if len(alts) > 1: raise Error("more than one alternate CodeDirectory is not handled")
            if 0x10000 not in blobs or blobs[0x10000][1] <= 8: continue   # ad hoc: nothing to redo
            cd = bytes(d[blobs[0][0]:blobs[0][0] + blobs[0][1]]); co, cl = blobs[0x10000]
            alt = bytes(d[blobs[alts[0]][0]:blobs[alts[0]][0] + blobs[alts[0]][1]]) if alts else None
            new = patch_cms(bytes(d[co + 8:co + cl]), cd, k, alt)
            d[co + 8:co + cl] = new; done += 1
    open(path, "wb").write(d)
    return done


def verify_file(path):
    """Problems (empty when none) found in the CMS signature of every slice of `path`: the detached signature over the CodeDirectory must verify (openssl cms -verify, chain not checked)."""
    d = open(path, "rb").read(); bad = []
    with tempfile.TemporaryDirectory(prefix="inix-cmsv-") as t:
        for n, (off, size) in enumerate(slices(d)):
            if d[off:off + 4] not in (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe"): continue   # 10.INIX-578: arm64_32 is a 32-bit Mach-O with a 28 byte header
            cmd = off + (32 if d[off:off + 4] == b"\xcf\xfa\xed\xfe" else 28); sig = None
            for _ in range(struct.unpack("<I", d[off + 16:off + 20])[0]):
                c, s = struct.unpack("<II", d[cmd:cmd + 8])
                if c == 0x1d: sig = off + struct.unpack("<I", d[cmd + 8:cmd + 12])[0]; break
                cmd += s
            if sig is None: continue
            blobs = {}
            for i in range(struct.unpack(">I", d[sig + 8:sig + 12])[0]):
                t_, o = struct.unpack(">II", d[sig + 12 + 8 * i:sig + 20 + 8 * i]); blobs[t_] = (sig + o, struct.unpack(">I", d[sig + o + 4:sig + o + 8])[0])
            if 0x10000 not in blobs or blobs[0x10000][1] <= 8: bad.append(f"slice {n}: no CMS signature"); continue
            open(f"{t}/cd", "wb").write(d[blobs[0][0]:blobs[0][0] + blobs[0][1]]); co, cl = blobs[0x10000]; open(f"{t}/cms", "wb").write(d[co + 8:co + cl])
            r = subprocess.run(["openssl", "cms", "-verify", "-inform", "DER", "-in", f"{t}/cms", "-content", f"{t}/cd", "-binary", "-noverify", "-out", os.devnull], capture_output=True, text=True)
            if r.returncode: bad.append(f"slice {n}: {r.stderr.strip().splitlines()[-1] if r.stderr.strip() else 'CMS does not verify'}")
    return bad


def self_test():
    with tempfile.TemporaryDirectory() as t:
        os.system(f"openssl req -x509 -newkey rsa:2048 -nodes -keyout {t}/k.pem -out {t}/c.pem -subj /CN=t -days 2 >/dev/null 2>&1")
        cd1 = b"\xfa\xde\x0c\x02" + b"\0" * 60; cd2 = b"\xfa\xde\x0c\x02" + b"\1" * 60
        def der(tag, b): n = len(b); return bytes([tag]) + (bytes([n]) if n < 128 else b"\x82" + n.to_bytes(2, "big")) + b
        def build(cd):
            h = hashlib.sha256(cd).digest()
            plist = b'<?xml version="1.0"?>\n<plist><dict><key>cdhashes</key><array>\n\t<data>\n\t' + base64.b64encode(h[:20]) + b'\n\t</data>\n</array></dict></plist>\n'
            attrs = (der(0x30, OID_CT + der(0x31, bytes.fromhex("06092a864886f70d010701"))) + der(0x30, bytes.fromhex("06092a864886f70d010905") + der(0x31, b"\x17\x0d261030082642Z"))
                     + der(0x30, OID_MD + der(0x31, der(4, h))) + der(0x30, OID_CDH2 + der(0x31, der(0x30, SHA256_OID + der(4, h)))) + der(0x30, bytes.fromhex("062a864886f763640901") + der(0x31, der(4, plist))))
            return attrs
        attrs = build(cd1)
        sigalg = der(0x30, bytes.fromhex("06092a864886f70d01010b") + b"\x05\x00")
        sig = subprocess.run(["openssl", "dgst", "-sha256", "-sign", f"{t}/k.pem"], input=der(0x31, attrs), capture_output=True).stdout
        si = der(0x30, b"\x02\x01\x01" + der(0x30, b"\x30\x03\x31\x01\x00" + b"\x02\x01\x01") + der(0x30, SHA256_OID + b"\x05\x00") + der(0xA0, attrs) + sigalg + der(4, sig))
        cms = der(0x30, bytes.fromhex("06092a864886f70d010702") + der(0xA0, der(0x30, b"\x02\x01\x01" + der(0x31, der(0x30, SHA256_OID + b"\x05\x00")) + der(0x30, bytes.fromhex("06092a864886f70d010701")) + der(0x31, si))))
        new = patch_cms(cms, cd2, f"{t}/k.pem")
        assert len(new) == len(cms) and new != cms
        # the replaced values equal a CMS built for cd2 from scratch, and the signature verifies over the attribute set
        attrs2 = build(cd2); assert attrs2 in new and attrs not in new
        pub = subprocess.run(["openssl", "x509", "-in", f"{t}/c.pem", "-pubkey", "-noout"], capture_output=True).stdout; open(f"{t}/pub.pem", "wb").write(pub)
        open(f"{t}/sig", "wb").write(new[-256:]); open(f"{t}/msg", "wb").write(der(0x31, attrs2))
        v = subprocess.run(["openssl", "dgst", "-sha256", "-verify", f"{t}/pub.pem", "-signature", f"{t}/sig", f"{t}/msg"], capture_output=True, text=True)
        assert v.returncode == 0, v.stdout + v.stderr
        # 10.INIX-578: SHA-1 primary plus SHA-256 alternate (watchOS device code)
        a1, a2 = b"\xfa\xde\x0c\x02" + b"\2" * 60, b"\xfa\xde\x0c\x02" + b"\3" * 60
        def build2(cd, alt):
            h, h1, h2 = hashlib.sha256(cd).digest(), hashlib.sha1(cd).digest(), hashlib.sha256(alt).digest()
            pl = lambda x: base64.b64encode(x[:20])
            plist = b'<?xml version="1.0"?>\n<plist><dict><key>cdhashes</key><array>\n\t<data>\n\t' + pl(h1) + b'\n\t</data>\n\t<data>\n\t' + pl(h2) + b'\n\t</data>\n</array></dict></plist>\n'
            return (der(0x30, OID_CT + der(0x31, bytes.fromhex("06092a864886f70d010701"))) + der(0x30, bytes.fromhex("06092a864886f70d010905") + der(0x31, b"\x17\x0d261030082642Z"))
                    + der(0x30, OID_MD + der(0x31, der(4, h))) + der(0x30, OID_CDH2 + der(0x31, der(0x30, bytes.fromhex("06052b0e03021a") + der(4, h1)) + der(0x30, SHA256_OID + der(4, h2)))) + der(0x30, bytes.fromhex("062a864886f763640901") + der(0x31, der(4, plist))))
        at1 = build2(a1, a2)
        si2 = der(0x30, b"\x02\x01\x01" + der(0x30, b"\x30\x03\x31\x01\x00" + b"\x02\x01\x01") + der(0x30, SHA256_OID + b"\x05\x00") + der(0xA0, at1) + sigalg + der(4, sig))
        cms2 = der(0x30, bytes.fromhex("06092a864886f70d010702") + der(0xA0, der(0x30, b"\x02\x01\x01" + der(0x31, der(0x30, SHA256_OID + b"\x05\x00")) + der(0x30, bytes.fromhex("06092a864886f70d010701")) + der(0x31, si2))))
        b1, b2 = b"\xfa\xde\x0c\x02" + b"\4" * 60, b"\xfa\xde\x0c\x02" + b"\5" * 60
        new2 = patch_cms(cms2, b1, f"{t}/k.pem", b2); assert len(new2) == len(cms2) and build2(b1, b2) in new2 and at1 not in new2
        for bad in (cms[:-1], b"\x30\x03\x02\x01\x00"):
            try: patch_cms(bad, cd2, f"{t}/k.pem"); raise AssertionError("accepted")
            except Error: pass
    e2e()
    print("cmsresign self-test ok")


def e2e():
    """With INIX_RCODESIGN: the committed lab plug-in (MH_BUNDLE with entitlements, docs/research/artifacts/inix-357-MacLab.app.zip) signed with a throwaway self-signed identity by the stand-in must
    carry DER entitlements and a CMS that verifies; before this module the stand-in's page-0 and exec-segment fixes broke it. Skipped without rcodesign."""
    rcs = os.environ.get("INIX_RCODESIGN")
    here = os.path.dirname(os.path.abspath(__file__)); repo = os.path.abspath(os.path.join(here, "..", "..", ".."))
    zp = os.path.join(repo, "docs/research/artifacts/inix-357-MacLab.app.zip")
    if not (rcs and os.access(rcs, os.X_OK) and os.path.isfile(zp)): print("cmsresign e2e skipped: no INIX_RCODESIGN"); return
    import zipfile
    with tempfile.TemporaryDirectory() as t:
        os.system(f"openssl req -x509 -newkey rsa:2048 -nodes -keyout {t}/k.pem -out {t}/c.pem -subj /CN=inix-test -days 2 -addext keyUsage=digitalSignature -addext extendedKeyUsage=codeSigning >/dev/null 2>&1")
        os.system(f"openssl pkcs12 -export -inkey {t}/k.pem -in {t}/c.pem -out {t}/id.p12 -passout pass:x -keypbe PBE-SHA1-3DES -certpbe PBE-SHA1-3DES -macalg sha1 -legacy >/dev/null 2>&1"); open(f"{t}/pw", "w").write("x")
        zipfile.ZipFile(zp).extractall(t); plug = f"{t}/MacLab.app/Contents/PlugIns/LabPlugIn.bundle"
        sha1 = subprocess.run(f"openssl x509 -in {t}/c.pem -outform DER | openssl dgst -sha1 -hex | sed 's/.* //'", shell=True, capture_output=True, text=True).stdout.strip().upper()
        env = {**os.environ, "INIX_CODESIGN_P12": f"{t}/id.p12", "INIX_CODESIGN_P12_PASSWORD_FILE": f"{t}/pw"}
        r = subprocess.run([sys.executable, "-I", os.path.join(here, "codesign.py"), "--force", "--sign", sha1, "--timestamp=none", "--generate-entitlement-der", "--options", "runtime",
                            "--preserve-metadata=entitlements", "--identifier", "uk.co.dynacom.inix.macoslab.plugin", plug], env=env, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr[-400:]
        exe = f"{plug}/Contents/MacOS/LabPlugIn"; info = subprocess.run([rcs, "print-signature-info", exe], capture_output=True, text=True).stdout
        assert "DER Entitlements (7)" in info and "CMS Signature" in info, "the plug-in lost its DER entitlements or its CMS"
        assert verify_file(exe) == [], verify_file(exe)
        d = bytearray(open(exe, "rb").read()); i = d.find(b"\xfa\xde\x0c\x02") + 70; d[i] ^= 1; open(exe, "wb").write(d)
        assert verify_file(exe), "a changed CodeDirectory must fail the check"
    print("cmsresign e2e ok: plug-in with entitlements, identity-signed, CMS verifies")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: self_test()
    elif len(sys.argv) >= 4: print(sum(resign_file(f, sys.argv[1], sys.argv[2]) for f in sys.argv[3:]), "CMS signatures redone")
    else: sys.exit(__doc__)
