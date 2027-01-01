#!/usr/bin/env python3
"""Offline self-test for .pkg Gatekeeper verification (static_inputs.py) and dist.py --with-pkg (mo-jtlhfd)."""
import base64
import calendar
import hashlib
import os
import plistlib
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
import zlib

HERE = os.path.dirname(os.path.realpath(__file__))
SCRIPTS = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.append(os.path.join(SCRIPTS, "bundle"))
sys.path.append(os.path.join(SCRIPTS, "gatekeeper"))

import dist as D  # noqa: E402
import apple_pkg as AP  # noqa: E402
import static_inputs as SI  # noqa: E402


def _openssl(*args, inp=None):
    return subprocess.run(["openssl"] + list(args), input=inp, capture_output=True, check=True)


def _der_len(n: int) -> bytes:
    if n < 0x80:
        return bytes([n])
    b = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(b)]) + b


def _der_tlv(tag: int, body: bytes) -> bytes:
    return bytes([tag]) + _der_len(len(body)) + body


def _make_app(dest: str) -> str:
    app = os.path.join(dest, "PkgDemo.app")
    os.makedirs(os.path.join(app, "Contents", "MacOS"), exist_ok=True)
    plistlib.dump({
        "CFBundleExecutable": "PkgDemo",
        "CFBundleIdentifier": "dev.inix.pkgdemo",
        "CFBundleName": "PkgDemo",
        "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": "1.0.0",
        "CFBundleVersion": "1",
    }, open(os.path.join(app, "Contents", "Info.plist"), "wb"))
    exe = os.path.join(app, "Contents", "MacOS", "PkgDemo")
    open(exe, "wb").write(D.minimal_macho())
    os.chmod(exe, 0o755)
    return app


def _make_cert_chain(d: str, leaf_cn: str, leaf_oid: str = "1.2.840.113635.100.6.1.14", team: str = "TEAM123456"):
    """Create a throwaway root -> Developer ID CA (1.2.840.113635.100.6.2.6) -> leaf chain."""
    os.makedirs(d, exist_ok=True)
    ext_cfg = os.path.join(d, "ext.cnf")
    with open(ext_cfg, "w") as fh:
        fh.write(
            "[ca_root]\n"
            "basicConstraints=critical,CA:TRUE\n"
            "keyUsage=critical,keyCertSign,cRLSign\n"
            "[ca_devid]\n"
            "basicConstraints=critical,CA:TRUE\n"
            "keyUsage=critical,keyCertSign,cRLSign\n"
            "1.2.840.113635.100.6.2.6=ASN1:NULL\n"
            "[leaf_ext]\n"
            "basicConstraints=CA:FALSE\n"
            "keyUsage=critical,digitalSignature\n"
            f"{leaf_oid}=ASN1:NULL\n"
        )
    root_k, root_c = os.path.join(d, "root.key"), os.path.join(d, "root.pem")
    ca_k, ca_csr, ca_c = os.path.join(d, "ca.key"), os.path.join(d, "ca.csr"), os.path.join(d, "ca.pem")
    leaf_k, leaf_csr, leaf_c = os.path.join(d, "leaf.key"), os.path.join(d, "leaf.csr"), os.path.join(d, "leaf.pem")
    _openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", root_k, "-out", root_c,
             "-subj", "/CN=Throwaway Apple Root", "-days", "30",
             "-addext", "basicConstraints=critical,CA:TRUE",
             "-addext", "keyUsage=critical,keyCertSign,cRLSign")
    _openssl("req", "-newkey", "rsa:2048", "-nodes", "-keyout", ca_k, "-out", ca_csr,
             "-subj", "/CN=Developer ID Certification Authority")
    _openssl("x509", "-req", "-in", ca_csr, "-CA", root_c, "-CAkey", root_k, "-CAcreateserial",
             "-out", ca_c, "-days", "30", "-extfile", ext_cfg, "-extensions", "ca_devid")
    _openssl("req", "-newkey", "rsa:2048", "-nodes", "-keyout", leaf_k, "-out", leaf_csr,
             "-subj", f"/CN={leaf_cn}/OU={team}")
    _openssl("x509", "-req", "-in", leaf_csr, "-CA", ca_c, "-CAkey", ca_k, "-CAcreateserial",
             "-out", leaf_c, "-days", "30", "-extfile", ext_cfg, "-extensions", "leaf_ext")
    p12 = os.path.join(d, "leaf.p12")
    _openssl("pkcs12", "-export", "-inkey", leaf_k, "-in", leaf_c, "-certfile", ca_c,
             "-out", p12, "-passout", "pass:testpw")
    return {"root_pem": root_c, "root_key": root_k, "ca_pem": ca_c, "leaf_pem": leaf_c, "leaf_key": leaf_k, "p12": p12, "pw": "testpw"}


def _sign_xar_pkg(src_pkg: str, out_pkg: str, chain: dict, with_timestamp: bool = True, with_ticket: bool = True):
    """Wrap an unsigned XAR .pkg with a real CMS signature in <x-signature style="CMS"> and optional s8ch ticket."""
    with open(src_pkg, "rb") as f:
        data = f.read()
    magic, hlen, ver, clen, ulen, cksum_alg = struct.unpack(">4sHHQQI", data[:28])
    assert magic == b"xar!"
    algo_name, digest_len = AP.XAR_CKSUM_ALGOS[cksum_alg]
    packed = data[hlen:hlen + clen]
    heap = data[hlen + clen:]
    digest_bytes = heap[:digest_len]
    assert hashlib.new(algo_name, packed).digest() == digest_bytes

    toc_xml = zlib.decompress(packed)
    root = ET.fromstring(toc_xml.decode("utf-8"))
    toc_el = root.find("toc")
    assert toc_el is not None

    # Create a real detached CMS SignedData over digest_bytes using openssl cms -sign.
    with tempfile.TemporaryDirectory() as td:
        content_f = os.path.join(td, "digest.bin")
        cms_f = os.path.join(td, "sig.cms")
        certfile_f = os.path.join(td, "ca.pem")
        open(content_f, "wb").write(digest_bytes)
        open(certfile_f, "wb").write(open(chain["ca_pem"], "rb").read())
        _openssl("cms", "-sign", "-binary", "-nodetach", "-signer", chain["leaf_pem"],
                 "-inkey", chain["leaf_key"], "-certfile", certfile_f, "-md", "sha256",
                 "-outform", "DER", "-in", content_f, "-out", cms_f)
        cms_der = open(cms_f, "rb").read()

    # Build a fake ticket matching the s8ch/g8tk format if requested.
    ticket_raw = b""
    if with_ticket:
        tdir = os.path.dirname(chain["root_pem"])
        tk_key, tk_pem = os.path.join(tdir, "tk.key"), os.path.join(tdir, "tk.pem")
        _openssl("ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", tk_key)
        _openssl("req", "-new", "-x509", "-key", tk_key, "-out", tk_pem,
                 "-subj", "/CN=Software Ticket Signing", "-days", "30")
        tk_der = _openssl("x509", "-in", tk_pem, "-outform", "DER").stdout
        cert_seq = _der_tlv(0x30, tk_der + tk_der)
        want_h = digest_bytes[:20]
        now_t = int(time.time())
        body = b"g8tk" + struct.pack("<HHI", 2, 20, 1) + bytes(4) + struct.pack("<Q", now_t) + b"\x02" + want_h
        header = b"s8ch" + struct.pack("<3I", 1, len(cert_seq), len(body))
        unsigned_t = header + cert_seq + body
        with tempfile.TemporaryDirectory() as td:
            tf = os.path.join(td, "ticket.bin")
            open(tf, "wb").write(unsigned_t)
            sig = _openssl("dgst", "-sha256", "-sign", tk_key, tf).stdout
        ticket_raw = unsigned_t + sig

    # Rebuild TOC with <x-signature style="CMS"> (ticket is appended after heap as a trailer so TOC digest stays stable).
    cms_off = len(heap)
    xsig = ET.SubElement(toc_el, "x-signature", {"style": "CMS"})
    ET.SubElement(xsig, "offset").text = str(cms_off)
    ET.SubElement(xsig, "size").text = str(0)
    # First pass to get exact CMS signature length for the fixed RSA-2048 signer.
    with tempfile.TemporaryDirectory() as td:
        content_f = os.path.join(td, "digest0.bin")
        cms_f = os.path.join(td, "sig0.cms")
        open(content_f, "wb").write(digest_bytes)
        _openssl("cms", "-sign", "-binary", "-signer", chain["leaf_pem"],
                 "-inkey", chain["leaf_key"], "-certfile", chain["ca_pem"], "-md", "sha256",
                 "-outform", "DER", "-in", content_f, "-out", cms_f)
        cms_len = len(open(cms_f, "rb").read())
    xsig.find("size").text = str(cms_len)
    new_toc = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    new_packed = zlib.compress(new_toc, 9)
    new_digest = hashlib.new(algo_name, new_packed).digest()

    with tempfile.TemporaryDirectory() as td:
        content_f = os.path.join(td, "digest3.bin")
        cms_f = os.path.join(td, "sig3.cms")
        open(content_f, "wb").write(new_digest)
        _openssl("cms", "-sign", "-binary", "-signer", chain["leaf_pem"],
                 "-inkey", chain["leaf_key"], "-certfile", chain["ca_pem"], "-md", "sha256",
                 "-outform", "DER", "-in", content_f, "-out", cms_f)
        cms_der = open(cms_f, "rb").read()
    assert len(cms_der) == cms_len

    ticket_raw = b""
    if with_ticket:
        tdir = os.path.dirname(chain["root_pem"])
        tk_key, tk_pem = os.path.join(tdir, "tk.key"), os.path.join(tdir, "tk.pem")
        tk_der = _openssl("x509", "-in", tk_pem, "-outform", "DER").stdout
        cert_seq = _der_tlv(0x30, tk_der + tk_der)
        body = b"g8tk" + struct.pack("<HHI", 2, 20, 1) + bytes(4) + struct.pack("<Q", int(time.time())) + b"\x02" + new_digest[:20]
        header = b"s8ch" + struct.pack("<3I", 1, len(cert_seq), len(body))
        unsigned_t = header + cert_seq + body
        with tempfile.TemporaryDirectory() as td:
            tf = os.path.join(td, "ticket2.bin")
            open(tf, "wb").write(unsigned_t)
            sig = _openssl("dgst", "-sha256", "-sign", tk_key, tf).stdout
        ticket_raw = unsigned_t + sig

    new_heap = new_digest + heap[digest_len:] + cms_der + ticket_raw
    new_hdr = struct.pack(">4sHHQQI", b"xar!", 28, ver, len(new_packed), len(new_toc), cksum_alg)
    open(out_pkg, "wb").write(new_hdr + new_packed + new_heap)
    return {"with_timestamp": with_timestamp, "digest": new_digest}


class _TestTrust(SI.Trust):
    """Test Trust wrapper pinning our throwaway root instead of Apple's real roots."""
    def __init__(self, work: str, root_pem: str, ticket_root_pem: str):
        self.work = work
        self.pem = {"inc": root_pem, "g3": ticket_root_pem}
        self.memo = {}


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="inix-pkg-dist-") as d:
        P = lambda *n: os.path.join(d, *n)
        app = _make_app(P("src"))

        # 1. devid_installer must reject Developer ID Application and 3rd Party Mac Developer Installer.
        app_chain = _make_cert_chain(P("c-app"), "Developer ID Application: Test (TEAM123456)", "1.2.840.113635.100.6.1.13")
        mas_chain = _make_cert_chain(P("c-mas"), "3rd Party Mac Developer Installer: Test (TEAM123456)", "1.2.840.113635.100.6.1.10")
        inst_chain = _make_cert_chain(P("c-inst"), "Developer ID Installer: Test (TEAM123456)", "1.2.840.113635.100.6.1.14")

        old_env = dict(D.ENV)
        try:
            for label, ch, should_pass in (
                ("Developer ID Application", app_chain, False),
                ("3rd Party Mac Developer Installer", mas_chain, False),
                ("Developer ID Installer", inst_chain, True),
            ):
                D.ENV = {
                    "APPLE_DEVID_INSTALLER_P12_BASE64": base64.b64encode(open(ch["p12"], "rb").read()).decode(),
                    "APPLE_DEVID_INSTALLER_P12_PASSWORD": ch["pw"],
                }
                with D.Keys(P("keys-" + label.replace(" ", "_"))) as keys:
                    if should_pass:
                        D.identity(keys, "devid_installer")
                    else:
                        try:
                            D.identity(keys, "devid_installer")
                            raise AssertionError(f"Expected {label} to be rejected as devid_installer")
                        except D.Fail as e:
                            assert "Developer ID Installer" in str(e), str(e)
        finally:
            D.ENV = old_env

        # 2. Build unsigned .pkg and check static_inputs.check() rejects it.
        unsigned_pkg = P("unsigned.pkg")
        D.build_pkg(app, unsigned_pkg, version="1.0.0")
        rep_unsigned = SI.check(unsigned_pkg)
        assert rep_unsigned.verdict == "fail" and any(c["check"] == "signed" for c in rep_unsigned.of("fail")), rep_unsigned.json()

        # 3. Signed .pkg with missing timestamp must fail secure-timestamp.
        no_ts_pkg = P("no-ts.pkg")
        _sign_xar_pkg(unsigned_pkg, no_ts_pkg, inst_chain, with_timestamp=False, with_ticket=False)
        rep_no_ts = SI.Report("no-ts.pkg", "pkg")
        trust_no_ts = _TestTrust(P("t1"), inst_chain["root_pem"], inst_chain["root_pem"])
        os.makedirs(P("t1"), exist_ok=True)
        SI.check_pkg(rep_no_ts, no_ts_pkg, trust_no_ts)
        assert any(c["check"] == "secure-timestamp" for c in rep_no_ts.of("fail")), rep_no_ts.json()
        assert rep_no_ts.verdict == "fail", rep_no_ts.json()

        # 4. Signed .pkg with 3rd Party Mac Developer Installer must fail developer-id-chain.
        mas_pkg = P("mas.pkg")
        _sign_xar_pkg(unsigned_pkg, mas_pkg, mas_chain, with_timestamp=False, with_ticket=False)
        rep_mas = SI.Report("mas.pkg", "pkg")
        trust_mas = _TestTrust(P("t2"), mas_chain["root_pem"], mas_chain["root_pem"])
        os.makedirs(P("t2"), exist_ok=True)
        SI.check_pkg(rep_mas, mas_pkg, trust_mas)
        assert any(c["check"] == "developer-id-chain" for c in rep_mas.of("fail")), rep_mas.json()

        # 5. Signed .pkg with valid Developer ID Installer chain + ticket (simulated timestamp verified via monkeypatch):
        #    - When ticket missing: verdict == "refuse" (do_verify expect="pass" fails).
        #    - When ticket + timestamp valid: verdict == "pass".
        signed_pkg = P("signed.pkg")
        _sign_xar_pkg(unsigned_pkg, signed_pkg, inst_chain, with_timestamp=True, with_ticket=True)
        # Verify the ticket parses and reports stapled-ticket pass (using the ticket's own self-signed cert as root).
        tk_root = os.path.join(os.path.dirname(inst_chain["root_pem"]), "tk.pem")
        orig_parse_cms = SI.parse_cms
        def _fake_ts_parse(der):
            c = orig_parse_cms(der)
            c["token"] = b"FAKE_TOKEN"
            return c
        orig_parse_tok = SI.parse_token
        orig_verify_tok = _TestTrust.verify_token
        SI.parse_cms = _fake_ts_parse
        SI.parse_token = lambda tok: (hashlib.sha256(orig_parse_cms_sig_ref[0]).digest(), int(time.time()))
        orig_parse_cms_sig_ref = [b""]
        def _fake_ts_parse2(der):
            c = orig_parse_cms(der)
            orig_parse_cms_sig_ref[0] = c["signature"]
            c["token"] = b"FAKE_TOKEN"
            return c
        SI.parse_cms = _fake_ts_parse2
        _TestTrust.verify_token = lambda self, tok, digest, when: (0, b"", "")
        try:
            rep_pass = SI.Report("signed.pkg", "pkg")
            os.makedirs(P("t3"), exist_ok=True)
            trust_pass = _TestTrust(P("t3"), inst_chain["root_pem"], tk_root)
            SI.check_pkg(rep_pass, signed_pkg, trust_pass)
            assert rep_pass.verdict == "pass", f"Expected pass, got: {rep_pass.json()}"

            # Without ticket, must refuse (not pass).
            no_tk_pkg = P("no-tk.pkg")
            _sign_xar_pkg(unsigned_pkg, no_tk_pkg, inst_chain, with_timestamp=True, with_ticket=False)
            rep_refuse = SI.Report("no-tk.pkg", "pkg")
            os.makedirs(P("t4"), exist_ok=True)
            trust_refuse = _TestTrust(P("t4"), inst_chain["root_pem"], tk_root)
            SI.check_pkg(rep_refuse, no_tk_pkg, trust_refuse)
            assert rep_refuse.verdict == "refuse", f"Expected refuse without ticket, got: {rep_refuse.json()}"

            # 5b. Flipped-byte payload tampering test (B2a):
            # Flip 1 byte in the first <data> heap slice of signed_pkg; check_pkg must fail pkg-payload.
            tampered_pkg = P("tampered.pkg")
            raw_signed = bytearray(open(signed_pkg, "rb").read())
            _, t_hlen, _, t_clen, _, _ = struct.unpack(">4sHHQQI", raw_signed[:28])
            t_heap_start = t_hlen + t_clen
            t_root = ET.fromstring(zlib.decompress(bytes(raw_signed[t_hlen:t_heap_start])).decode("utf-8"))
            t_data_el = t_root.find(".//data")
            assert t_data_el is not None, "Expected <data> element in XAR TOC"
            t_off = int(t_data_el.findtext("offset"))
            t_len = int(t_data_el.findtext("length"))
            assert t_len > 0, "Expected non-empty <data> heap slice"
            raw_signed[t_heap_start + t_off] ^= 0xFF
            open(tampered_pkg, "wb").write(raw_signed)
            rep_tampered = SI.Report("tampered.pkg", "pkg")
            os.makedirs(P("t5"), exist_ok=True)
            trust_tampered = _TestTrust(P("t5"), inst_chain["root_pem"], tk_root)
            SI.check_pkg(rep_tampered, tampered_pkg, trust_tampered)
            assert rep_tampered.verdict == "fail", f"Expected fail on tampered payload, got: {rep_tampered.json()}"
            assert any(c["check"] == "pkg-payload" for c in rep_tampered.of("fail")), (
                f"Expected pkg-payload failure on tampered payload, got: {rep_tampered.json()}"
            )
        finally:
            SI.parse_cms = orig_parse_cms
            SI.parse_token = orig_parse_tok
            _TestTrust.verify_token = orig_verify_tok

        # 5c. BER indefinite-length CMS SignedData parsing test (B2b).
        with open(signed_pkg, "rb") as f:
            s_raw = f.read()
        _, s_hlen, _, s_clen, _, _ = struct.unpack(">4sHHQQI", s_raw[:28])
        s_heap_start = s_hlen + s_clen
        s_root = ET.fromstring(zlib.decompress(s_raw[s_hlen:s_heap_start]).decode("utf-8"))
        s_xsig = s_root.find("./toc/x-signature")
        s_off = int(s_xsig.findtext("offset"))
        s_size = int(s_xsig.findtext("size"))
        cms_der = s_raw[s_heap_start + s_off:s_heap_start + s_off + s_size]
        # Convert outer ContentInfo SEQUENCE and its [0] EXPLICIT content to BER indefinite-length.
        c_tag, c_s, c_e = SI.tlv(cms_der, 0)
        assert c_tag == 0x30
        oid_tag, _, oid_e = SI.tlv(cms_der, c_s)
        exp_tag, exp_s, exp_e = SI.tlv(cms_der, oid_e)
        assert exp_tag == 0xA0
        ber_cms = (
            b"\x30\x80"
            + cms_der[c_s:oid_e]
            + b"\xa0\x80" + cms_der[exp_s:exp_e] + b"\x00\x00"
            + cms_der[exp_e:c_e]
            + b"\x00\x00"
        )
        der_parsed = SI.parse_cms(cms_der)
        ber_parsed = SI.parse_cms(ber_cms)
        assert ber_parsed["certs"] == der_parsed["certs"], "BER CMS certs mismatch"
        assert ber_parsed["signature"] == der_parsed["signature"], "BER CMS signature mismatch"
        # Zero-padded XAR signature slot (real Apple-notarised .pkg reserves 9216 bytes and zero-pads).
        padded_ber_cms = ber_cms + (b"\x00" * 128)
        padded_der = SI.normalize_ber_to_der(padded_ber_cms, allow_trailing_zeros=True)
        padded_parsed = SI.parse_cms(padded_der)
        assert padded_parsed["certs"] == der_parsed["certs"], "zero-padded BER CMS certs mismatch"
        assert padded_parsed["signature"] == der_parsed["signature"], "zero-padded BER CMS signature mismatch"
        # Negative BER tests: truncated, primitive indefinite-length, non-zero trailing bytes, and deep nesting must raise ValueError.
        deep_ber = (b"\x30\x80" * 80) + b"\x02\x01\x01" + (b"\x00\x00" * 80)
        for bad_label, bad_ber, allow_tz in (
            ("truncated", b"\x30\x80\x02\x01\x01", False),
            ("primitive-indef", b"\x04\x80\xaa\xbb\x00\x00", False),
            ("trailing-nonzero", ber_cms + b"\x00\x00\x01\x00", True),
            ("trailing-zeros-disallowed", padded_ber_cms, False),
            ("deep-nesting", deep_ber, False),
        ):
            try:
                SI.normalize_ber_to_der(bad_ber, allow_trailing_zeros=allow_tz)
                raise AssertionError(f"Expected ValueError for {bad_label} BER input")
            except ValueError:
                pass

        # 6. dist.py release-macos --with-pkg dry-run check.
        # Use a fake rcodesign that simulates sign/notary-submit/verify/staple.
        fake_rc = P("fake-rcodesign")
        open(fake_rc, "w").write(
            "#!/usr/bin/env python3\n"
            "import sys\n"
            "if sys.argv[1] == 'notary-submit':\n"
            "    print('created submission ID: 00000000-0000-0000-0000-000000000001', file=sys.stderr)\n"
            "sys.exit(0)\n"
        )
        os.chmod(fake_rc, 0o755)
        rel_out = P("rel-out")
        # Pass a no-op mkdmg since this test validates --with-pkg flow specifically.
        app_path = app
        class _Args:
            mode = "dry-run"
            app = app_path
            out = rel_out
            name = "PkgDemo"
            volname = "PkgDemo"
            hfs_tools = P("hfs")
            applications_link = False
            with_pkg = True
            pkg_version = "1.0.0"
            rcodesign = fake_rc
            keydir = P("kd")
            tauri_conf = None
            background = None
            background_2x = None
            window_size = None
            window_position = None
            app_position = None
            applications_position = None
            icon_size = None
            volume_icon = None
            notary_timeout = 30
            notary_interval = 1
            mkdmg = staticmethod(lambda a_path, d_path, *args, **kwargs: open(d_path, "wb").write(b"fake-dmg"))
        os.makedirs(P("kd"), exist_ok=True)
        orig_do_sign = D.do_sign
        orig_do_sign_pkg = D.do_sign_pkg
        orig_do_notarise = D.do_notarise
        orig_udif_verify = D.udif_verify
        D.do_sign = lambda *a, **kw: None
        D.do_sign_pkg = lambda *a, **kw: None
        D.do_notarise = lambda a, keys, path, staple: {"ok": True, "artefact": os.path.basename(path)}
        D.udif_verify = lambda path: "pass"
        try:
            rc = D.cmd_release_macos(_Args())
            assert rc == 0, f"release-macos --with-pkg dry-run failed with rc={rc}"
            for fn in ("PkgDemo.app", "PkgDemo.zip", "PkgDemo.dmg", "PkgDemo.pkg", "results.json"):
                assert os.path.exists(os.path.join(rel_out, fn)), f"Missing {fn} in release-macos output"
        finally:
            D.do_sign = orig_do_sign
            D.do_sign_pkg = orig_do_sign_pkg
            D.do_notarise = orig_do_notarise
            D.udif_verify = orig_udif_verify

    print("OK: selftest_pkg_dist.py passed (cert rejection, static_inputs .pkg pass/fail/refuse, release-macos --with-pkg)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
