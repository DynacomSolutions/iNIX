#!/usr/bin/env python3
"""10.INIX-591: everything Gatekeeper and the notary service consume that can be read offline, checked on Linux. Standard library plus the openssl CLI. No network, no clock, no rcodesign.

  static_inputs.py ARTEFACT [--notary-results RESULTS.json] [--json]     ARTEFACT is an .app directory, a .zip holding one, or a .dmg
  exit 0 pass, 1 fail, 2 refuse; the last line (or the JSON) gives the reasons

Three outcomes, never a guess:
  pass    every input holds: spctl has accepted every committed artefact in this state ("Notarized Developer ID")
  fail    an input is wrong: Apple rejected this state, or Apple's rules say it must (each reason names which)
  refuse  the inputs are fine or unknown, but the answer is not in the bytes. A Developer ID app with no ticket is the case that matters: Apple accepted one (8.INIX-270, online ticket lookup)
          and rejected one (8.INIX-297, unnotarised) with identical offline inputs.

What is read. Per Mach-O slice of every code file: the CodeDirectory (page hashes, special slots, not ad hoc, hardened runtime), the CMS signature (over the CodeDirectory, chain to the pinned Apple Root
CA, Developer ID Application leaf and Developer ID CA markers, team), the secure timestamp (token imprint over the CMS signature, chain to the pinned root), entitlements (no get-task-allow; a
profile-gated entitlement needs a profile), the platform and SDK. Per bundle: the seal (adhoc.verify, recursive), symlinks, exec bits, load paths that leave the bundle. The stapled ticket: format,
ECDSA signature, chain to the pinned Apple Root CA - G3, cdhash of every slice listed. Per dmg: koly trailer, code pages, rep-specific slot, CMS, ticket in slot 0x10002, and the app inside (dmg_read.py).

Chains are judged at the secure timestamp (the ticket: at its own time), as Gatekeeper does for a certificate that has since expired, so the answer does not change with the clock.

Not read, because it is not in the bytes: ticket revocation, Apple's online ticket lookup, the local policy database, XProtect, the first-launch prompt, translocation and AMFI at launch.
The ticket format was read from stapled tickets (no public specification): s8ch header (magic, version 1, length of a DER certificate SEQUENCE, length of the body), the certificates, the g8tk body
(magic, u16 version, u16 hash length, u32 count, u64 zero, u64 time, then one type byte and one truncated cdhash per entry), then a DER ECDSA P-256 SHA-256 signature by the leaf certificate over
everything before it (header, certificates and body).
"""
import argparse, hashlib, json, os, plistlib, re, shutil, struct, subprocess, sys, tempfile, time, zipfile

HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(os.path.dirname(HERE), "signing"))
sys.path.append(os.path.join(os.path.dirname(HERE), "lib"))
import adhoc, apple_roots, dmg_read, safe_extract

ROOTS = {"inc": ("AppleIncRootCertificate.cer", "b0b1730ecbc7ff4505142c49f1295e6eda6bcaed7e2c68c5be91b5a11001f024"), "g3": ("AppleRootCA-G3.cer", "63343abfb89a6a03ebb57e9b3f5fa7be7c4f5c756f3017b3a8c488c3653e9179")}  # the pins of real_apple.APPLE_CA
OID_DEVID_LEAF, OID_DEVID_INSTALLER_LEAF, OID_DEVID_CA = "1.2.840.113635.100.6.1.13", "1.2.840.113635.100.6.1.14", "1.2.840.113635.100.6.2.6"
OID_TIMESTAMP = bytes.fromhex("2a864886f70d010910020e"); OID_SIGNING_TIME = bytes.fromhex("2a864886f70d010905")
RUNTIME, ADHOC, LINKER_SIGNED = 0x10000, 0x2, 0x20000
PLATFORMS = {1: "macOS", 6: "Mac Catalyst"}  # LC_BUILD_VERSION; 10 and up are Darwin simulators and devices, none runs under Gatekeeper
LOAD_CMDS = (0xC, 0x80000018, 0x8000001F, 0x80000023); WEAK = 0x80000018; LC_RPATH = 0x8000001C; LC_VERSION_MIN_MACOSX = 0x24
PROFILE_GATED = ("com.apple.developer.", "com.apple.application-identifier", "application-identifier", "keychain-access-groups")  # scripts/signing/signlib.py: these need a profile; com.apple.security.* do not
NOT_READ = ["ticket revocation", "online ticket lookup", "local policy database", "XProtect", "first-launch prompt", "translocation", "AMFI at launch"]
SEAL_CLASS = (("executable pages differ", "code"), ("slot differs from Info.plist", "info-plist"), ("Info slot differs", "info-plist"), ("Resources slot differs", "resource-dir"), ("no Contents/_CodeSignature", "no-resources"),
              ("no _CodeSignature", "no-resources"), ("sealed file", "sealed-resource"), ("not sealed by CodeResources", "sealed-resource"), ("sealed nested", "sealed-resource"), ("nested code changed", "sealed-resource"), ("legacy files", "sealed-resource"))
UNSUPPORTED_SEAL = ("alternate CodeDirectory", "SHA-1 CodeDirectory", "unexpected code-directory")  # real, but not read here: refuse rather than say Apple would reject it


class Report:
    def __init__(self, artefact, kind): self.artefact, self.kind, self.checks, self.facts = artefact, kind, [], {}
    def add(self, name, status, detail="", cls=None):
        c = {"check": name, "status": status, "detail": detail}
        if cls: c["class"] = cls
        if c not in self.checks: self.checks.append(c)
    def ok(self, name, detail=""): self.add(name, "pass", detail)
    def fail(self, name, detail, cls=None): self.add(name, "fail", detail, cls or name)
    def refuse(self, name, detail): self.add(name, "refuse", detail)
    def of(self, status): return [c for c in self.checks if c["status"] == status]
    @property
    def verdict(self): return "fail" if self.of("fail") else "refuse" if self.of("refuse") else "pass"
    @property
    def classes(self): return sorted({c.get("class", c["check"]) for c in self.of("fail")})
    def json(self):
        d = {"artefact": self.artefact, "kind": self.kind, "verdict": self.verdict, "reasons": [f'{c["check"]}: {c["detail"]}' for c in self.of("fail") + self.of("refuse")], "classes": self.classes, "checks": self.checks, "not_read": NOT_READ}
        d.update(self.facts)
        if self.verdict == "pass": d["source"] = "Notarized Developer ID"
        return d


def tlv(b, i):
    """(tag, start of value, end of value) of the DER element at i."""
    tag, ln = b[i], b[i + 1]; hdr = 2
    if ln & 0x80: n = ln & 0x7F; ln = int.from_bytes(b[i + 2:i + 2 + n], "big"); hdr += n
    return tag, i + hdr, i + hdr + ln


def kids(b, s, e):
    out = []
    while s < e:
        t, vs, ve = tlv(b, s); out.append((t, vs, ve, s)); s = ve
    return out


def der_time(b):
    """Epoch seconds of a UTCTime (YYMMDDHHMMSSZ) or GeneralizedTime (YYYYMMDDHHMMSS[.f]Z) value."""
    t = b.decode().rstrip("Z").split(".")[0]
    if len(t) == 12: t = ("19" if t[:2] >= "50" else "20") + t
    return int(__import__("calendar").timegm(time.strptime(t, "%Y%m%d%H%M%S")))


def _der_encode_len(n):
    if n < 0x80:
        return bytes([n])
    b = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(b)]) + b


def _normalize_ber_tlv(b, i, end, depth=0, max_depth=64):
    """Parse one DER/BER TLV (including constructed indefinite-length 0x80 ... 0x00 0x00) and return (der_bytes, next_offset)."""
    if depth > max_depth:
        raise ValueError("ASN.1 nesting depth exceeded")
    if i + 2 > end:
        raise ValueError("truncated ASN.1 TLV header")
    tag_start = i
    tag = b[i]
    i += 1
    if (tag & 0x1F) == 0x1F:
        while True:
            if i >= end:
                raise ValueError("truncated ASN.1 high-tag-number")
            tb = b[i]
            i += 1
            if not (tb & 0x80):
                break
    tag_bytes = b[tag_start:i]
    constructed = bool(tag & 0x20)
    if i >= end:
        raise ValueError("truncated ASN.1 length")
    first = b[i]
    i += 1
    if first < 0x80:
        ln = first
        if i + ln > end:
            raise ValueError("truncated ASN.1 value")
        val = b[i:i + ln]
        if constructed:
            out_val = bytearray()
            pos = i
            while pos < i + ln:
                child, pos = _normalize_ber_tlv(b, pos, i + ln, depth + 1, max_depth)
                out_val.extend(child)
            val = bytes(out_val)
        return tag_bytes + _der_encode_len(len(val)) + val, i + ln
    if first == 0x80:
        if not constructed:
            raise ValueError("indefinite-length BER not permitted for primitive tag")
        out_val = bytearray()
        pos = i
        while True:
            if pos + 2 > end:
                raise ValueError("unterminated indefinite-length BER element")
            if b[pos] == 0x00 and b[pos + 1] == 0x00:
                return tag_bytes + _der_encode_len(len(out_val)) + bytes(out_val), pos + 2
            child, pos = _normalize_ber_tlv(b, pos, end, depth + 1, max_depth)
            out_val.extend(child)
    nlen = first & 0x7F
    if nlen == 0 or i + nlen > end:
        raise ValueError("invalid ASN.1 long-form length")
    ln = int.from_bytes(b[i:i + nlen], "big")
    i += nlen
    if i + ln > end:
        raise ValueError("truncated ASN.1 value")
    val = b[i:i + ln]
    if constructed:
        out_val = bytearray()
        pos = i
        while pos < i + ln:
            child, pos = _normalize_ber_tlv(b, pos, i + ln, depth + 1, max_depth)
            out_val.extend(child)
        val = bytes(out_val)
    return tag_bytes + _der_encode_len(len(val)) + val, i + ln


def normalize_ber_to_der(raw, allow_trailing_zeros=False, max_depth=64):
    """Normalise BER (including indefinite-length 0x80 ... 0x00 0x00 CMS emitted by Apple tools) to definite-length DER."""
    der, nxt = _normalize_ber_tlv(raw, 0, len(raw), 0, max_depth)
    if nxt != len(raw):
        if allow_trailing_zeros and all(b == 0 for b in raw[nxt:]):
            return der
        raise ValueError("trailing bytes after ASN.1 structure")
    return der


def parse_cms(der):
    """Certificates, signature, signed-attribute time and timestamp token of a one-signer detached CMS. Raises ValueError on anything else."""
    der = normalize_ber_to_der(der)
    _, s, e = tlv(der, 0); ci = kids(der, s, e)
    if len(ci) < 2 or der[ci[0][1]:ci[0][2]] != bytes.fromhex("2a864886f70d010702"): raise ValueError("not a CMS SignedData")
    sd = kids(der, *tlv(der, ci[1][1])[1:]); certs = []; infos = None
    for t, vs, ve, _ in sd:
        if t == 0xA0: certs = [der[h:ee] for _, _, ee, h in kids(der, vs, ve)]
        if t == 0x31 and der[vs:vs + 1] == b"\x30" and sd.index((t, vs, ve, _)) > 2: infos = kids(der, vs, ve)
    if not infos or len(infos) != 1: raise ValueError("expected one signer")
    r = {"certs": certs, "token": None, "signing_time": None, "signature": None}; si = kids(der, infos[0][1], infos[0][2])
    for t, vs, ve, h in si:
        if t == 0x04: r["signature"] = der[vs:ve]
        if t == 0xA0 or t == 0xA1:
            for _, avs, ave, _h in kids(der, vs, ve):
                a = kids(der, avs, ave); oid = der[a[0][1]:a[0][2]]; val = kids(der, a[1][1], a[1][2])
                if oid == OID_SIGNING_TIME: r["signing_time"] = der_time(der[val[0][1]:val[0][2]])
                if oid == OID_TIMESTAMP: r["token"] = der[val[0][3]:val[0][2]]
    return r


def parse_token(tok):
    """(message imprint hash, genTime) of an RFC 3161 token."""
    sd = kids(tok, *tlv(tok, kids(tok, *tlv(tok, 0)[1:])[1][1])[1:]); enc = kids(tok, sd[2][1], sd[2][2])
    octet = tlv(tok, enc[1][1]); info = kids(tok, *tlv(tok, octet[1])[1:]); imprint = kids(tok, info[2][1], info[2][2])
    gen = next(k for k in info if k[0] == 0x18)
    return tok[imprint[1][1]:imprint[1][2]], der_time(tok[gen[1]:gen[2]])


def sh(args, inp=None):
    p = subprocess.run(args, input=inp, capture_output=True); return p.returncode, p.stdout, p.stderr.decode(errors="replace")


class Trust:
    """Pinned roots written to a work directory, and an openssl verdict cache: the same CMS appears once per fat slice re-check."""
    def __init__(self, work):
        self.work, self.pem, self.memo = work, {}, {}
        for k, (n, want) in ROOTS.items():
            der = apple_roots.DER[n]
            if hashlib.sha256(der).hexdigest() != want: raise SystemExit(f"{n} does not match its pin")
            self.pem[k] = os.path.join(work, k + ".pem"); open(self.pem[k], "wb").write(sh(["openssl", "x509", "-inform", "DER"], der)[1])
    def tmp(self, name, data):
        p = os.path.join(self.work, name); open(p, "wb").write(data); return p
    def verify_cms(self, cms, cd, when):
        k = (hashlib.sha256(cms + cd).digest(), when)
        if k not in self.memo:
            a = ["openssl", "cms", "-verify", "-binary", "-inform", "DER", "-in", self.tmp("c.der", cms), "-content", self.tmp("c.bin", cd), "-CAfile", self.pem["inc"], "-purpose", "any", "-ignore_critical", "-out", os.devnull]
            self.memo[k] = sh(a + (["-attime", str(when)] if when else ["-no_check_time"]))
        return self.memo[k]
    def verify_token(self, tok, digest, when):
        k = (hashlib.sha256(tok + digest).digest(),)
        if k not in self.memo:
            self.memo[k] = sh(["openssl", "ts", "-verify", "-digest", digest.hex(), "-token_in", "-in", self.tmp("t.der", tok), "-CAfile", self.pem["inc"], "-attime", str(when)])
        return self.memo[k]
    def cert_text(self, der): return sh(["openssl", "x509", "-inform", "DER", "-noout", "-text", "-nameopt", "RFC2253"], der)[1].decode(errors="replace")


def identity(r, tag, certs, trust, pkg=False):
    """The Developer ID markers on the CMS certificates. Returns the leaf's team, or None."""
    texts = [trust.cert_text(c) for c in certs]
    want_oid = OID_DEVID_INSTALLER_LEAF if pkg else OID_DEVID_LEAF
    want_name = "Developer ID Installer" if pkg else "Developer ID Application"
    leaf = [t for t in texts if want_oid + ":" in t]; ca = [t for t in texts if OID_DEVID_CA + ":" in t]
    if not leaf: r.fail("developer-id-chain", f"{tag}: no {want_name} certificate ({want_oid}) in the signature", "chain"); return None
    if not ca: r.fail("developer-id-chain", f"{tag}: no Developer ID Certification Authority certificate ({OID_DEVID_CA}) in the signature", "chain"); return None
    m = re.search(r"Subject: (.*)", leaf[0]); subj = m.group(1) if m else ""
    if pkg and "3rd Party Mac Developer Installer" in subj:
        r.fail("developer-id-chain", f"{tag}: 3rd Party Mac Developer Installer is for Mac App Store, not Gatekeeper", "chain"); return None
    team = re.search(r"OU=([A-Z0-9]{10})\b", subj); cn = re.search(r"CN=(.*?)(?:,[A-Z]+=|$)", subj)
    r.facts["origin"] = (cn.group(1).replace("\\", "") if cn else subj); return team.group(1) if team else None


def check_cms(r, tag, bl, cd, trust, need_timestamp=True):
    """CMS, chain and timestamp of one signature. Returns the team of the leaf, or None."""
    blob = bl.get(0x10000)
    if blob is None or len(blob) <= 8: r.fail("developer-id-chain", f"{tag}: no CMS signature", "chain"); return None
    try: c = parse_cms(blob[8:])
    except (ValueError, IndexError, UnicodeDecodeError, StopIteration) as e: r.fail("cms-signature", f"{tag}: CMS not readable: {e}", "code"); return None
    when = c["signing_time"]
    if c["token"]:
        try:
            imprint, gen = parse_token(c["token"]); want = hashlib.new({20: "sha1", 32: "sha256", 48: "sha384", 64: "sha512"}[len(imprint)], c["signature"]).digest()
            when = gen
            if imprint != want: r.fail("secure-timestamp", f"{tag}: the token covers other bytes than the CMS signature")
            else:
                rc, _, err = trust.verify_token(c["token"], imprint, gen)
                if rc: r.fail("secure-timestamp", f"{tag}: token not valid under the pinned Apple Root CA: {err.strip().splitlines()[-1] if err.strip() else 'openssl failed'}")
                else: r.ok("secure-timestamp", f"{tag}: {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(gen))}")
        except (ValueError, IndexError, KeyError, StopIteration, UnicodeDecodeError) as e: r.fail("secure-timestamp", f"{tag}: token not readable: {e}")
    elif need_timestamp: r.fail("secure-timestamp", f"{tag}: no secure timestamp in the CMS signature (the notary service rejects this)")
    team = identity(r, tag, c["certs"], trust)
    rc, _, err = trust.verify_cms(blob[8:], cd, when); last = err.strip().splitlines()[-1] if err.strip() else ""
    if rc:
        cls = "chain" if re.search(r"certificate verify error|unable to get|self.signed|untrusted|issuer", err) else "code"
        r.fail("developer-id-chain" if cls == "chain" else "cms-signature", f"{tag}: {last[:160]}", cls)
    else: r.ok("developer-id-chain", f"{tag}: chains to the pinned Apple Root CA")
    return team


def load_paths(sl):
    """(platform, sdk, has macOS version-min, [(cmd, path)], [rpath]) of one slice."""
    wide = sl[:4] == b"\xcf\xfa\xed\xfe"; p = 32 if wide else 28; plat = sdk = None; vmin = False; libs = []; rp = []
    for _ in range(struct.unpack_from("<I", sl, 16)[0]):
        cmd, size = struct.unpack_from("<2I", sl, p)
        if cmd == adhoc.LC_BUILD_VERSION: plat, _m, sdk = struct.unpack_from("<3I", sl, p + 8)
        if cmd == LC_VERSION_MIN_MACOSX: vmin = True; sdk = struct.unpack_from("<I", sl, p + 12)[0]
        if cmd in LOAD_CMDS: o = struct.unpack_from("<I", sl, p + 8)[0]; libs.append((cmd, sl[p + o:p + size].split(b"\0")[0].decode(errors="replace")))
        if cmd == LC_RPATH: o = struct.unpack_from("<I", sl, p + 8)[0]; rp.append(sl[p + o:p + size].split(b"\0")[0].decode(errors="replace"))
        p += size
    return plat, sdk, vmin, libs, rp


def inside(app, path, exe_dir, loader_dir):
    """Where a @-path lands, and whether that is inside the bundle."""
    p = path.replace("@executable_path", exe_dir).replace("@loader_path", loader_dir)
    return os.path.normpath(p), os.path.normpath(p).startswith(os.path.realpath(app) + os.sep)


def check_slice(r, app, f, tag, sl, exe_dir, trust, seen_team):
    """Everything about one signed slice. Returns its cdhash, or None."""
    rel = os.path.relpath(f, app)
    try: bl = adhoc.superblob(tag, sl)
    except adhoc.Reject as e: r.fail("signed", str(e), "unsigned"); return None
    cd = bl.get(0)
    if cd is None: r.fail("signed", f"{tag}: no CodeDirectory", "unsigned"); return None
    flags = struct.unpack_from(">I", cd, 12)[0]; h = hashlib.sha256(cd).hexdigest()[:40]
    plat, sdk, vmin, libs, rpaths = load_paths(sl)
    if flags & ADHOC: r.fail("developer-id-chain", f"{tag}: ad hoc signature ({'linker-signed' if flags & LINKER_SIGNED else 'no identity'})", "adhoc"); adhoc_sig = True
    else: adhoc_sig = False
    if not adhoc_sig:
        team = check_cms(r, tag, bl, cd, trust)
        if team: seen_team.add(team)
    if flags & RUNTIME: r.ok("hardened-runtime", tag)
    else: r.fail("hardened-runtime", f"{tag}: hardened runtime flag not set (the notary service rejects this)")
    if plat in PLATFORMS or vmin: r.ok("platform", f"{tag}: {PLATFORMS.get(plat, 'macOS')}")
    else: r.fail("platform", f"{tag}: platform {plat} does not run under Gatekeeper")
    if sdk is not None and sdk < 0x0A0900 and (plat in PLATFORMS or vmin): r.fail("sdk", f"{tag}: built against an SDK older than 10.9 (the notary service rejects this)")
    if 5 in bl:
        try:
            ent = plistlib.loads(bl[5][8:])
            if ent.get("com.apple.security.get-task-allow") or ent.get("get-task-allow"): r.fail("entitlements", f"{tag}: get-task-allow is set (the notary service rejects this)")
            gated = sorted(k for k in ent if k.startswith(PROFILE_GATED) or k in PROFILE_GATED)
            if gated and not os.path.isfile(os.path.join(app, "Contents/embedded.provisionprofile")): r.refuse("entitlements", f"{tag}: {gated[0]} needs a Developer ID profile and the bundle has none (AMFI decides at launch, 593)")
            else: r.ok("entitlements", f"{tag}: {len(ent)} keys")
        except Exception as e: r.fail("entitlements", f"{tag}: entitlements not readable: {e}")
    else: r.ok("entitlements", f"{tag}: none")
    for cmd, lib in libs:
        if lib.startswith(("/System/", "/usr/lib/")): continue
        if lib.startswith("@rpath/"):
            tail = lib[len("@rpath/"):]; hits = []
            for rp in rpaths:
                if rp.startswith("@"):
                    p, ok = inside(app, os.path.join(rp, tail), exe_dir, os.path.dirname(f))
                    if ok and os.path.exists(p): hits.append(p)
                elif rp.startswith(("/usr/lib/", "/System/")): hits.append(rp)
            if not hits and cmd != WEAK: r.refuse("load-paths", f"{rel}: {lib} found in no rpath that stays in the bundle or the OS")
        elif lib.startswith("@"):
            p, ok = inside(app, lib, exe_dir, os.path.dirname(f))
            if not (ok and os.path.exists(p)) and cmd != WEAK: r.refuse("load-paths", f"{rel}: {lib} does not resolve inside the bundle")
        elif cmd != WEAK: r.refuse("load-paths", f"{rel}: {lib} is outside the bundle and the OS; library validation decides at launch")
    return h


def walk_code(app):
    """Every Mach-O file of a bundle, in stable order; the main executable first."""
    out = []
    for d, ds, fs in os.walk(app):
        ds.sort()
        for n in sorted(fs):
            p = os.path.join(d, n)
            if os.path.islink(p) or not os.path.isfile(p): continue
            with open(p, "rb") as f: m = f.read(4)
            if m in (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"): out.append(p)
    return out


def check_structure(r, app):
    """What a quarantined copy depends on and the seal does not cover: symlinks and modes."""
    real = os.path.realpath(app); bad = []
    for d, ds, fs in os.walk(app):
        for n in ds + fs:
            p = os.path.join(d, n)
            if os.path.islink(p):
                t = os.readlink(p); dest = os.path.normpath(os.path.join(os.path.realpath(d), t))
                if t.startswith("/") or not (dest == real or dest.startswith(real + os.sep)): bad.append(os.path.relpath(p, app))
    if bad: r.fail("bundle-structure", f"symlink leaves the bundle: {bad[0]} (codesign --strict rejects this)", "structure")
    else: r.ok("bundle-structure", "no symlink leaves the bundle")


def read_ticket(raw):
    """Parsed s8ch ticket. ValueError on any other shape."""
    if raw[:4] != b"s8ch" or len(raw) < 16: raise ValueError("no s8ch magic")
    ver, ncert, nbody = struct.unpack_from("<3I", raw, 4)
    if ver != 1 or 16 + ncert + nbody >= len(raw): raise ValueError(f"unknown ticket layout (version {ver})")
    cert_der, body, sig = raw[16:16 + ncert], raw[16 + ncert:16 + ncert + nbody], raw[16 + ncert + nbody:]
    if sig[:1] != b"\x30": raise ValueError("no DER signature after the body")
    sig = sig[:tlv(sig, 0)[2]]  # a dmg's ticket blob carries one pad byte after the signature
    if body[:4] != b"g8tk": raise ValueError("no g8tk body")
    bver, hlen, n = struct.unpack_from("<HHI", body, 4); stamp = struct.unpack_from("<Q", body, 16)[0]
    if bver != 2 or hlen != 20 or 24 + n * 21 != len(body): raise ValueError(f"unknown body layout (version {bver}, hash length {hlen}, {n} entries in {len(body)} bytes)")
    entries = [(body[24 + 21 * i], body[25 + 21 * i:45 + 21 * i].hex()) for i in range(n)]
    certs = [cert_der[h:e] for _, _, e, h in kids(cert_der, *tlv(cert_der, 0)[1:])]
    return {"certs": certs, "body": body, "signed": raw[:16 + ncert + nbody], "signature": sig, "time": stamp, "entries": entries}


def check_ticket(r, raw, want, trust):
    """The ticket itself, then the cdhashes `want` {cdhash: tag} against it. Returns True when Apple's signature on it holds."""
    try: t = read_ticket(raw)
    except (ValueError, struct.error, IndexError) as e: r.refuse("stapled-ticket", f"not a ticket format this check reads: {e}"); return False
    leaf, chain = t["certs"][0], t["certs"][1:]
    if b"Software Ticket Signing" not in leaf: r.refuse("stapled-ticket", "ticket signer is not 'Software Ticket Signing'"); return False
    pub = sh(["openssl", "x509", "-inform", "DER", "-pubkey", "-noout"], leaf)[1]
    rc = sh(["openssl", "dgst", "-sha256", "-verify", trust.tmp("t.pub", pub), "-signature", trust.tmp("t.sig", t["signature"]), trust.tmp("t.body", t["signed"])])[0]
    if rc: r.fail("stapled-ticket", "Apple's signature on the ticket does not verify", "ticket"); return False
    pems = b"".join(sh(["openssl", "x509", "-inform", "DER"], c)[1] for c in chain)
    rc, _, err = sh(["openssl", "verify", "-ignore_critical", "-attime", str(t["time"]), "-CAfile", trust.pem["g3"], "-untrusted", trust.tmp("t.ca", pems), trust.tmp("t.leaf", sh(["openssl", "x509", "-inform", "DER"], leaf)[1])])
    if rc: r.fail("stapled-ticket", f"ticket signer does not chain to the pinned Apple Root CA - G3: {err.strip().splitlines()[-1][:120] if err.strip() else ''}", "ticket"); return False
    listed = {h for _, h in t["entries"]}; miss = sorted(tag for h, tag in want.items() if h not in listed)
    r.facts["ticket"] = {"time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t["time"])), "entries": len(t["entries"]), "signer": "Software Ticket Signing"}
    if miss: r.fail("stapled-ticket", f"ticket does not list the cdhash of {miss[0]} ({len(miss)} of {len(want)} missing)", "ticket"); return False
    r.ok("stapled-ticket", f"Apple-signed ticket lists {len(want)} of {len(t['entries'])} cdhashes"); return True


def sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()


def check_notary(r, path, results):
    """A notary log for exactly these bytes, as owner_notarise.py records it. True when it says Accepted with no issues; a fail for any other recorded status."""
    if not results or not path or not os.path.isfile(path): return False
    h = sha_file(path)
    for a in json.load(open(results)).get("artifacts", []):
        if a.get("sha256") != h: continue
        if a.get("status") == "Accepted" and not a.get("issues"): r.ok("notary-log", f"Accepted: {a.get('summary', '')}"); return True
        r.fail("notary-log", f"status {a.get('status')}, {len(a.get('issues') or [])} issues", "notary"); return False
    return False


def check_app(r, app, trust, ticket_raw=None, notary_for=None, notary_results=None, outer=None):
    """All inputs of one bundle. `ticket_raw`, `outer`: the dmg's ticket and cdhashes, which also cover the app inside it."""
    try: root, exe, info, _ = adhoc.layout(app)
    except (adhoc.Reject, plistlib.InvalidFileException, ValueError) as e: r.fail("bundle-structure", str(e), "structure"); return
    if not root.endswith("Contents"): r.fail("bundle-structure", "not a macOS bundle (no Contents/Info.plist)", "structure")
    if not os.path.isfile(exe): r.fail("bundle-structure", f"no executable {os.path.relpath(exe, app)}", "structure"); return
    if not os.access(exe, os.X_OK): r.fail("bundle-structure", f"{os.path.relpath(exe, app)} is not executable", "structure")
    check_structure(r, app)
    if os.path.exists(os.path.join(root, "_CodeSignature")) and not os.path.isdir(os.path.join(root, "_CodeSignature")): r.fail("bundle-structure", "_CodeSignature is not a directory", "structure")
    want = {}; teams = set(); exe_dir = os.path.dirname(os.path.realpath(exe)); is_adhoc = False
    code = walk_code(app)
    for f in code:
        rel = os.path.relpath(f, app)
        try: sl = adhoc.slices(f)
        except adhoc.Reject as e: r.fail("signed", str(e), "unsigned"); continue
        d = open(f, "rb").read()
        if d[:4] in (b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"):  # no signature covers the fat header's padding or the gaps between slices; Apple's verifier stops with "An internal error has occurred" (10.INIX-590 exe-code-byte)
            head = 8 + len(sl) * (32 if d[3] == 0xBF else 20); cov = sorted([(0, head)] + list(sl)); gap = []; pos = 0
            for o, n in cov: gap += [(pos, o)] if o > pos else []; pos = max(pos, o + n)
            gap += [(pos, len(d))] if len(d) > pos else []
            if any(d[x:y].strip(b"\0") for x, y in gap): r.fail("fat-file", f"{rel}: non-zero bytes outside the slices of the fat file (no signature covers them)", "code")
        for i, (o, n) in enumerate(sl):
            s = d[o:o + n]; tag = f"{rel} slice {i}" if len(sl) > 1 else rel
            h = check_slice(r, os.path.realpath(app), os.path.realpath(f), tag, s, exe_dir, trust, teams)
            if h: want[h] = tag
            try: cd = adhoc.superblob(tag, s).get(0)
            except adhoc.Reject: cd = None
            if cd is not None and struct.unpack_from(">I", cd, 12)[0] & ADHOC: is_adhoc = True
    if len(teams) > 1: r.fail("developer-id-chain", f"code signed by more than one team: {sorted(teams)}", "chain")
    if teams: r.facts["team"] = sorted(teams)[0]
    try: rep = adhoc.verify(app, None, None, not (not is_adhoc)); r.ok("seal", f"{rep['sealed_files']} sealed files, {rep['pages']} pages"); r.facts["cdhashes"] = rep["cdhashes"]
    except adhoc.Reject as e:
        m = str(e)
        if any(u in m for u in UNSUPPORTED_SEAL): r.refuse("seal", m)
        else: r.fail("seal", m, next((c for k, c in SEAL_CLASS if k in m), "seal"))
    if is_adhoc: return  # no ticket can name ad hoc code the notary service refused
    tp = os.path.join(root, "CodeResources"); own = open(tp, "rb").read() if os.path.isfile(tp) else None
    good = False
    if own is not None: good = check_ticket(r, own, want, trust)
    elif ticket_raw is not None: good = check_ticket(r, ticket_raw, want, trust)
    if not good and not r.of("fail") and not any(c["check"] == "stapled-ticket" for c in r.checks):
        if not check_notary(r, notary_for, notary_results) and not any(c["check"] == "notary-log" for c in r.checks):
            r.refuse("notarisation", "no stapled ticket and no notary log for these bytes: Apple decides by online lookup (accepted in 8.INIX-270, rejected in 8.INIX-297, same offline inputs)")


def check_dmg(r, path, trust, notary_results):
    d = open(path, "rb").read()
    if len(d) < 512 or d[-512:-508] != b"koly": r.fail("dmg-structure", "no koly trailer", "structure"); return
    k = d[-512:]; off, size = struct.unpack_from(">QQ", k, 0x128)
    if size == 0: r.fail("signed", "the disk image has no code signature", "unsigned"); return
    sb = d[off:off + size]
    if sb[:4] != b"\xfa\xde\x0c\xc0": r.fail("signed", "the signature area holds no SuperBlob", "unsigned"); return
    bl = {}
    for i in range(struct.unpack_from(">I", sb, 8)[0]):
        t, o = struct.unpack_from(">2I", sb, 12 + 8 * i); bl[t] = sb[o:o + struct.unpack_from(">I", sb, o + 4)[0]]
    cd = bl.get(0)
    if cd is None: r.fail("signed", "no CodeDirectory", "unsigned"); return
    flags, hoff, ioff, nspec, ncode, limit = struct.unpack_from(">6I", cd, 12); page = 1 << cd[39] if cd[39] else limit
    if cd[37] != 2: r.refuse("seal", "CodeDirectory is not SHA-256"); return
    if flags & ADHOC: r.fail("developer-id-chain", "ad hoc signature on the disk image", "adhoc"); return
    pages = [hashlib.sha256(d[i:i + page]).digest() for i in range(0, limit, page)]
    if pages != [cd[hoff + 32 * i:hoff + 32 * (i + 1)] for i in range(ncode)]: r.fail("seal", "disk image bytes differ from the CodeDirectory", "code")
    else: r.ok("seal", f"{ncode} pages over {limit} bytes")
    zk = bytearray(k); zk[0x130:0x138] = bytes(8)  # the rep-specific slot hashes the trailer with the signature length zeroed (offset kept), measured on Apple-notarised images
    if nspec >= 6 and cd[hoff - 32 * 6:hoff - 32 * 5] != hashlib.sha256(bytes(zk)).digest(): r.fail("seal", "koly trailer differs from its rep-specific slot", "code")
    check_cms(r, "disk image", bl, cd, trust, need_timestamp=False)
    h = hashlib.sha256(cd).hexdigest()[:40]; want = {h: "disk image"}; ticket = bl[0x10002][8:] if 0x10002 in bl else None
    tagged = dict(want)
    with tempfile.TemporaryDirectory() as w:
        try:
            apps = dmg_read.extract_apps(path, w)
        except dmg_read.Unsupported as e: r.refuse("dmg-contents", str(e)); apps = []
        if not apps and not r.of("refuse"): r.fail("dmg-contents", "no .app inside the disk image", "structure")
        if ticket is not None:
            r.facts.setdefault("dmg_cdhash", h)
            check_ticket(r, ticket, tagged, trust)
        elif not check_notary(r, path, notary_results): r.refuse("notarisation", "no ticket in slot 0x10002 and no notary log for these bytes")
        for a in apps:
            r.facts["contents"] = os.path.basename(a); check_app(r, a, trust, ticket_raw=ticket, notary_for=path, notary_results=notary_results)


def extract_zip(path, dest):
    """Unzip with modes and symlinks, refusing a path that leaves `dest`. Returns the .app found at the root or under Payload/."""
    with safe_extract.open_zip(path) as z:
        os.makedirs(dest, exist_ok=True); safe_extract.extract_zip(z, dest)
    for sub in ("", "Payload"):
        d = os.path.join(dest, sub)
        apps = sorted(x for x in os.listdir(d) if x.endswith(".app")) if os.path.isdir(d) else []
        if apps: return os.path.join(d, apps[0])
    return None


def _extract_pkg_ticket(f, file_size, heap_start, heap_size, toc_el):
    """Find a stapled s8ch notarisation ticket inside a XAR package (<ticket>/<subdoc> or trailing s8ch block)."""
    import base64
    for tag in ("ticket", "subdoc"):
        for el in toc_el.findall(tag):
            name = (el.get("name") or "").lower()
            if tag == "subdoc" and "ticket" not in name:
                continue
            off_txt, sz_txt = el.findtext("offset"), el.findtext("size")
            if off_txt and sz_txt:
                try:
                    off, sz = int(off_txt.strip()), int(sz_txt.strip())
                    if 0 <= off and sz > 0 and off + sz <= heap_size and sz <= 1024 * 1024:
                        f.seek(heap_start + off)
                        raw = f.read(sz)
                        if raw[:4] == b"s8ch":
                            return raw
                except ValueError:
                    pass
            b64_txt = (el.text or "").strip()
            if b64_txt:
                try:
                    raw = base64.b64decode(b64_txt, validate=True)
                    if raw[:4] == b"s8ch":
                        return raw
                except ValueError:
                    pass
    # Also scan trailing up to 64 KiB for an appended s8ch ticket (common flat .pkg staple layout).
    scan_len = min(file_size, 65536)
    f.seek(file_size - scan_len)
    tail = f.read(scan_len)
    pos = tail.rfind(b"s8ch")
    if pos >= 0:
        cand = tail[pos:]
        try:
            read_ticket(cand)
            return cand
        except (ValueError, struct.error, IndexError):
            pass
    return None


def check_pkg(r, path, trust, notary_results=None):
    """Offline Gatekeeper verification for a flat XAR installer package (.pkg):
    XAR integrity + TOC digest, CMS x-signature chain (Developer ID Installer / Apple Root),
    RFC 3161 secure timestamp, and stapled notarisation ticket (or accepted notary log)."""
    import zlib, xml.etree.ElementTree as ET
    bundle_dir = os.path.join(os.path.dirname(HERE), "bundle")
    if bundle_dir not in sys.path:
        sys.path.append(bundle_dir)
    import apple_pkg as AP

    xok, xinfo = AP.validate_xar(path)
    if not xok:
        r.fail("pkg-structure", xinfo.get("error", "invalid XAR archive"), "structure")
        return
    r.ok("pkg-structure", f"XAR valid ({xinfo.get('checksum_algo', '?')})")

    with open(path, "rb") as f:
        f.seek(0, os.SEEK_END)
        file_size = f.tell()
        f.seek(0)
        magic, hlen, ver, clen, ulen, cksum_alg = struct.unpack(">4sHHQQI", f.read(28))
        algo_name, digest_len = AP.XAR_CKSUM_ALGOS[cksum_alg]
        heap_start = hlen + clen
        heap_size = file_size - heap_start
        f.seek(hlen)
        packed = f.read(clen)
        f.seek(heap_start)
        digest_bytes = f.read(digest_len)
        toc_bytes = zlib.decompress(packed)
        root = ET.fromstring(toc_bytes.decode("utf-8"))
        toc_el = root.find("toc")
        if toc_el is None:
            r.fail("pkg-structure", "missing <toc> element", "structure")
            return

        # B2a: verify archived-checksum digests for every <data> and <ea> blob in the XAR TOC.
        allowed_algs = {"sha1", "sha256", "sha512"}
        blob_count = 0
        payload_ok = True
        for tag_name in ("data", "ea"):
            for blob_el in toc_el.iter(tag_name):
                off_txt = blob_el.findtext("offset")
                len_txt = blob_el.findtext("length")
                ck_el = blob_el.find("archived-checksum")
                if off_txt is None or len_txt is None:
                    r.fail("pkg-payload", f"XAR <{tag_name}> entry missing <offset> or <length>", "code")
                    payload_ok = False
                    continue
                if ck_el is None or not (ck_el.text or "").strip():
                    r.fail("pkg-payload", f"XAR <{tag_name}> entry missing <archived-checksum>", "code")
                    payload_ok = False
                    continue
                alg = (ck_el.get("style") or "").strip().lower()
                if alg not in allowed_algs:
                    r.fail("pkg-payload", f"XAR <{tag_name}> entry has unsupported checksum algorithm: {alg or '(missing)'}", "code")
                    payload_ok = False
                    continue
                try:
                    b_off = int(off_txt.strip())
                    b_len = int(len_txt.strip())
                except ValueError:
                    r.fail("pkg-payload", f"XAR <{tag_name}> entry has invalid integer offset/length", "code")
                    payload_ok = False
                    continue
                if b_off < 0 or b_len < 0 or heap_start + b_off + b_len > file_size:
                    r.fail("pkg-payload", f"XAR <{tag_name}> entry out of heap bounds (offset={b_off}, length={b_len})", "code")
                    payload_ok = False
                    continue
                h = hashlib.new(alg)
                f.seek(heap_start + b_off)
                rem = b_len
                while rem > 0:
                    chunk = f.read(min(rem, 1 << 20))
                    if not chunk:
                        break
                    h.update(chunk)
                    rem -= len(chunk)
                if rem != 0:
                    r.fail("pkg-payload", f"short read verifying XAR <{tag_name}> blob", "code")
                    payload_ok = False
                    continue
                want_hex = ck_el.text.strip().lower()
                got_hex = h.hexdigest().lower()
                if got_hex != want_hex:
                    r.fail("pkg-payload", f"XAR <{tag_name}> {alg.upper()} archived-checksum mismatch (got {got_hex[:12]}..., expected {want_hex[:12]}...)", "code")
                    payload_ok = False
                    continue
                blob_count += 1
        if payload_ok:
            r.ok("pkg-payload", f"verified {blob_count} XAR payload/ea checksum(s)")

        cms_el = toc_el.find("x-signature")
        if cms_el is None:
            for sig in toc_el.findall("signature"):
                if (sig.get("style") or "").upper() == "CMS":
                    cms_el = sig
                    break
        if cms_el is None:
            r.fail("signed", "the installer package has no CMS signature", "unsigned")
            return

        try:
            cms_off = int((cms_el.findtext("offset") or "-1").strip())
            cms_sz = int((cms_el.findtext("size") or "0").strip())
        except ValueError:
            r.fail("cms-signature", "invalid CMS signature offset/size in XAR TOC", "code")
            return
        if cms_off < digest_len or cms_sz <= 0 or cms_off + cms_sz > heap_size:
            r.fail("cms-signature", "CMS signature offset/size out of heap bounds", "code")
            return
        f.seek(heap_start + cms_off)
        cms_der = f.read(cms_sz)

        try:
            cms_der = normalize_ber_to_der(cms_der, allow_trailing_zeros=True)
            c = parse_cms(cms_der)
        except (ValueError, IndexError, UnicodeDecodeError, StopIteration) as e:
            r.fail("cms-signature", f"installer package: CMS not readable: {e}", "code")
            return

        when = c["signing_time"]
        if c["token"]:
            try:
                imprint, gen = parse_token(c["token"])
                want_alg = {20: "sha1", 32: "sha256", 48: "sha384", 64: "sha512"}[len(imprint)]
                want_imprint = hashlib.new(want_alg, c["signature"]).digest()
                when = gen
                if imprint != want_imprint:
                    r.fail("secure-timestamp", "installer package: the token covers other bytes than the CMS signature")
                else:
                    rc, _, err = trust.verify_token(c["token"], imprint, gen)
                    if rc:
                        r.fail("secure-timestamp", f"installer package: token not valid under the pinned Apple Root CA: {err.strip().splitlines()[-1] if err.strip() else 'openssl failed'}")
                    else:
                        r.ok("secure-timestamp", f"installer package: {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(gen))}")
            except (ValueError, IndexError, KeyError, StopIteration, UnicodeDecodeError) as e:
                r.fail("secure-timestamp", f"installer package: token not readable: {e}")
        else:
            r.fail("secure-timestamp", "installer package: no secure timestamp in the CMS signature (the notary service rejects this)")

        team = identity(r, "installer package", c["certs"], trust, pkg=True)
        if team:
            r.facts["team"] = team
        rc, _, err = trust.verify_cms(cms_der, digest_bytes, when)
        last = err.strip().splitlines()[-1] if err.strip() else ""
        if rc:
            cls = "chain" if re.search(r"certificate verify error|unable to get|self.signed|untrusted|issuer", err) else "code"
            r.fail("developer-id-chain" if cls == "chain" else "cms-signature", f"installer package: {last[:160]}", cls)
        else:
            r.ok("developer-id-chain", "installer package: chains to the pinned Apple Root CA")

        want_hash = digest_bytes[:20].hex()
        want = {want_hash: "installer package"}
        ticket_raw = _extract_pkg_ticket(f, file_size, heap_start, heap_size, toc_el)
        good = False
        if ticket_raw is not None:
            good = check_ticket(r, ticket_raw, want, trust)
        if not good and not r.of("fail") and not any(chk["check"] == "stapled-ticket" for chk in r.checks):
            if not check_notary(r, path, notary_results) and not any(chk["check"] == "notary-log" for chk in r.checks):
                r.refuse("notarisation", "no stapled ticket and no notary log for this installer package")


def check(path, notary_results=None):
    """Report for one artefact; the verdict never depends on the path it was given."""
    kind = "pkg" if path.endswith(".pkg") else "dmg" if path.endswith(".dmg") else "zip" if path.endswith(".zip") else "app"
    r = Report(os.path.basename(path.rstrip("/")), kind); work = tempfile.mkdtemp(prefix="inix591-")
    try:
        trust = Trust(work)
        if kind == "pkg": check_pkg(r, path, trust, notary_results)
        elif kind == "dmg": check_dmg(r, path, trust, notary_results)
        elif kind == "zip":
            os.makedirs(work + "/z"); app = None
            try: app = extract_zip(path, work + "/z")
            except safe_extract.Unsafe as e: r.fail("bundle-structure", f"unsafe archive: {e}", "structure"); return r
            if app is None: r.fail("bundle-structure", "no .app in the archive", "structure")
            else: check_app(r, app, trust, notary_for=path, notary_results=notary_results)
        else: check_app(r, path.rstrip("/"), trust)
    finally: shutil.rmtree(work, ignore_errors=True)
    return r


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("artefact"); ap.add_argument("--notary-results"); ap.add_argument("--json", action="store_true"); a = ap.parse_args()
    r = check(a.artefact, a.notary_results); j = r.json()
    if a.json: print(json.dumps(j, indent=1))
    else:
        print(f"{j['artefact']}: {j['verdict']}" + (f", source={j['source']}" if j.get("source") else ""))
        for x in j["reasons"]: print("  " + x)
    sys.exit({"pass": 0, "fail": 1, "refuse": 2}[j["verdict"]])


if __name__ == "__main__": main()
