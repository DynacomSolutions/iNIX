#!/usr/bin/env python3
"""10.INIX-755: minisign verification in the standard library, for the updater archives that `cargo tauri build` writes.

Tauri's updater signs `APP.app.tar.gz` with a minisign key (`cargo tauri signer generate`, TAURI_SIGNING_PRIVATE_KEY) and writes `APP.app.tar.gz.sig`.
tauri-plugin-updater checks that signature before it replaces the installed app. This module does the same check in Python, so a Linux CI job can say
that an archive is signed with the key of the app's `plugins.updater.pubkey` and that an altered archive is refused, without running a Darwin program.

  python3 -I scripts/tauri-apple/minisign.py verify --pubkey FILE_OR_BASE64 --sig FILE_OR_BASE64 ARCHIVE
  python3 -I scripts/tauri-apple/minisign.py selftest

Both the key and the signature are what Tauri keeps: the text of the minisign file, usually base64-encoded once more. Either form is read.
Ed25519 is RFC 8032 (checked against its first test vector by `selftest`). Signature algorithm "ED" signs the BLAKE2b-512 of the file (what minisign and
Tauri write); "Ed" signs the file itself. The global signature over the signature and the trusted comment is checked too.
"""
import argparse, base64, binascii, hashlib, os, sys

P = 2**255 - 19
D = -121665 * pow(121666, P - 2, P) % P
Q = 2**252 + 27742317777372353535851937790883648493
I = pow(2, (P - 1) // 4, P)


def _inv(x):
    return pow(x, P - 2, P)


def _xrecover(y):
    xx = (y * y - 1) * _inv(D * y * y + 1) % P
    x = pow(xx, (P + 3) // 8, P)
    if (x * x - xx) % P:
        x = x * I % P
    if (x * x - xx) % P:
        raise ValueError("not a point on the curve")
    return P - x if x % 2 else x


BY = 4 * _inv(5) % P
BX = _xrecover(BY)
BASE = (BX % P, BY % P)


def _add(a, b):
    x1, y1 = a
    x2, y2 = b
    t = D * x1 * x2 * y1 * y2 % P
    return (x1 * y2 + x2 * y1) * _inv(1 + t) % P, (y1 * y2 + x1 * x2) * _inv(1 - t) % P


def _mul(point, e):
    r, q = (0, 1), point
    while e:
        if e & 1:
            r = _add(r, q)
        q = _add(q, q)
        e >>= 1
    return r


def _enc(point):
    x, y = point
    return (y | ((x & 1) << 255)).to_bytes(32, "little")


def _dec(b):
    if len(b) != 32:
        raise ValueError("a point is 32 bytes")
    n = int.from_bytes(b, "little")
    y, sign = n & ((1 << 255) - 1), n >> 255
    if y >= P:
        raise ValueError("y out of range")
    x = _xrecover(y)
    if x == 0 and sign:
        raise ValueError("non-canonical point")
    if x & 1 != sign:
        x = P - x
    return x, y


def ed25519_verify(pk, msg, sig):
    """RFC 8032 verification. False on any malformed input."""
    try:
        if len(sig) != 64 or len(pk) != 32:
            return False
        r_point, a_point = _dec(sig[:32]), _dec(pk)
        s = int.from_bytes(sig[32:], "little")
        if s >= Q:
            return False
        h = int.from_bytes(hashlib.sha512(sig[:32] + pk + msg).digest(), "little") % Q
        return _mul(BASE, s) == _add(r_point, _mul(a_point, h))
    except ValueError:
        return False


def ed25519_public(sk):
    h = hashlib.sha512(sk).digest()
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    return _enc(_mul(BASE, a))


def ed25519_sign(sk, msg):
    """RFC 8032 signing. Only the self-test signs; real keys stay with `cargo tauri signer`."""
    h = hashlib.sha512(sk).digest()
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    pk = _enc(_mul(BASE, a))
    r = int.from_bytes(hashlib.sha512(h[32:] + msg).digest(), "little") % Q
    r_enc = _enc(_mul(BASE, r))
    k = int.from_bytes(hashlib.sha512(r_enc + pk + msg).digest(), "little") % Q
    return r_enc + ((r + k * a) % Q).to_bytes(32, "little")


def _text(value):
    """The minisign file text of a path, of the text itself, or of its base64 (what Tauri keeps)."""
    if os.path.isfile(value):
        value = open(value, "r", encoding="utf-8").read()
    value = value.strip()
    if not value.startswith("untrusted comment:"):
        try:
            value = base64.b64decode(value, validate=True).decode("utf-8").strip()
        except (binascii.Error, UnicodeDecodeError, ValueError):
            raise ValueError("not a minisign file and not base64 of one")
    if not value.startswith("untrusted comment:"):
        raise ValueError("no `untrusted comment:` line")
    return value


def parse_public(value):
    lines = _text(value).split("\n")
    if len(lines) < 2:
        raise ValueError("the public key has no key line")
    raw = base64.b64decode(lines[1].strip(), validate=True)
    if len(raw) != 42 or raw[:2] != b"Ed":
        raise ValueError("not a minisign public key")
    return raw[2:10], raw[10:42]


def parse_signature(value):
    lines = _text(value).split("\n")
    if len(lines) < 4 or not lines[2].startswith("trusted comment: "):
        raise ValueError("the signature has no trusted comment")
    raw = base64.b64decode(lines[1].strip(), validate=True)
    if len(raw) != 74 or raw[:2] not in (b"ED", b"Ed"):
        raise ValueError("not a minisign signature")
    return raw[:2], raw[2:10], raw[10:74], lines[2][len("trusted comment: "):].encode(), base64.b64decode(lines[3].strip(), validate=True)


def verify(pubkey, signature, data):
    """True when `data` is signed by `pubkey`. Returns (ok, why)."""
    try:
        key_id, pk = parse_public(pubkey)
        alg, sig_id, sig, comment, global_sig = parse_signature(signature)
    except (ValueError, binascii.Error) as e:
        return False, f"unreadable: {e}"
    if sig_id != key_id:
        return False, "the signature was made with another key (key id differs)"
    msg = hashlib.blake2b(data, digest_size=64).digest() if alg == b"ED" else data
    if not ed25519_verify(pk, msg, sig):
        return False, "the signature does not match the file"
    if not ed25519_verify(pk, sig + comment, global_sig):
        return False, "the trusted comment does not match its signature"
    return True, "ok"


def selftest():
    fails = []
    # RFC 8032, section 7.1, test 1 (empty message)
    sk = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
    pk = bytes.fromhex("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
    sig = bytes.fromhex("e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b")
    if ed25519_public(sk) != pk:
        fails.append("rfc8032 public key")
    if ed25519_sign(sk, b"") != sig:
        fails.append("rfc8032 signature")
    if not ed25519_verify(pk, b"", sig):
        fails.append("rfc8032 verify")
    if ed25519_verify(pk, b"x", sig):
        fails.append("rfc8032 accepted another message")
    if ed25519_verify(pk, b"", sig[:63] + bytes([sig[63] ^ 1])):
        fails.append("rfc8032 accepted an altered signature")

    # a minisign signature in Tauri's form, made here
    def make(sk, key_id, data, comment=b"timestamp:1 file:app.tar.gz", alg=b"ED"):
        msg = hashlib.blake2b(data, digest_size=64).digest() if alg == b"ED" else data
        s = ed25519_sign(sk, msg)
        g = ed25519_sign(sk, s + comment)
        pub = "untrusted comment: minisign public key: 0102\n" + base64.b64encode(b"Ed" + key_id + ed25519_public(sk)).decode() + "\n"
        sg = ("untrusted comment: signature from tauri secret key\n" + base64.b64encode(alg + key_id + s).decode() + "\ntrusted comment: " + comment.decode()
              + "\n" + base64.b64encode(g).decode() + "\n")
        return base64.b64encode(pub.encode()).decode(), base64.b64encode(sg.encode()).decode(), sg
    data = b"app archive bytes" * 1000
    pub, sg, plain = make(sk, b"12345678", data)
    if verify(pub, sg, data) != (True, "ok"):
        fails.append("good signature refused")
    if verify(pub, plain, data)[0] is not True:
        fails.append("plain text signature refused")
    if verify(pub, sg, data[:-1] + b"!")[0]:
        fails.append("altered file accepted")
    if verify(pub, sg, data + b"x")[0]:
        fails.append("appended file accepted")
    other_pub, _, _ = make(bytes(range(32)), b"12345678", data)
    if verify(other_pub, sg, data)[0]:
        fails.append("another key accepted")
    other_id_pub, _, _ = make(sk, b"87654321", data)
    if "key id" not in verify(other_id_pub, sg, data)[1]:
        fails.append("another key id accepted")
    if verify("untrusted comment: x", sg, data)[0] or verify(pub, "untrusted comment: x", data)[0]:
        fails.append("one-line key or signature accepted")
    try:
        _dec((1 | (1 << 255)).to_bytes(32, "little"))
        fails.append("accepted a non-canonical point")
    except ValueError:
        pass
    bad_comment = base64.b64encode(base64.b64decode(sg).decode().replace("timestamp:1", "timestamp:9").encode()).decode()
    if verify(pub, bad_comment, data)[0]:
        fails.append("altered trusted comment accepted")
    if verify(pub, "", data)[0] or verify(pub, "not a signature", data)[0] or verify("", sg, data)[0]:
        fails.append("garbage accepted")
    legacy_pub, legacy_sg, _ = make(sk, b"12345678", data, alg=b"Ed")
    if verify(legacy_pub, legacy_sg, data)[0] is not True or verify(legacy_pub, legacy_sg, data + b"x")[0]:
        fails.append("legacy Ed signature")
    print("minisign selftest: " + ("FAIL " + ", ".join(fails) if fails else "ok"))
    return 1 if fails else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("verify")
    v.add_argument("--pubkey", required=True)
    v.add_argument("--sig", required=True)
    v.add_argument("archive")
    sub.add_parser("selftest")
    a = ap.parse_args()
    if a.cmd == "selftest":
        return selftest()
    with open(a.archive, "rb") as f:
        ok, why = verify(a.pubkey, a.sig, f.read())
    print(("verified: " if ok else "REFUSED: ") + why)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
