#!/usr/bin/env python3 -I
"""macOS direct distribution on Linux (8.INIX-042): Developer ID style signing, .zip/.dmg/.pkg packaging, notarisation request shape, fixture staple.

  run.py run --rcodesign BIN --app MacLab.app --hfs-work DIR --sevenzip 7zz --work DIR --out RESULTS.json
  run.py --self-test

Signing uses the throwaway CA of fake_apple.py with certificate extensions shaped like "Developer ID Application" and "Developer ID Installer" (never a real identity), hardened runtime,
entitlements and `--timestamp-url none`. Nothing contacts Apple: the notarisation request is only constructed, and `rcodesign notary-submit` runs inside an empty network namespace
(`unshare -rn`) with a throwaway API key, so it can only fail locally. See docs/research/inix-042-macos-direct-dist.md.
"""
import argparse, glob, hashlib, json, os, re, shutil, stat, subprocess, sys, tempfile, zipfile
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [HERE + "/../signing", HERE + "/../bundle"]
import suite  # noqa: E402  (scripts/signing/suite.py, PR #177)
import adhoc  # noqa: E402
import fake_apple  # noqa: E402
sys.path.append(HERE + "/../lib")
import board_refs  # rows of TASKS.md by old or new id (scripts/lib/board_refs.py)

OID_APP, OID_INSTALLER = "1.2.840.113635.100.6.1.13", "1.2.840.113635.100.6.1.14"  # Developer ID Application / Installer leaf markers
TICKET = b"INIX-042 FIXTURE TICKET, NOT ISSUED BY APPLE\n"
CMD = []


def sh(argv, ok=(0,), **kw):
    r = subprocess.run(argv, capture_output=True, text=True, **kw); CMD.append({"argv": [os.path.basename(argv[0])] + [x for x in argv[1:2] if re.fullmatch(r"[a-z][\w-]*", x)], "exit_code": r.returncode})
    if r.returncode not in ok: raise SystemExit(f"FAIL {' '.join(argv)}\n{(r.stdout + r.stderr)[-1200:]}")
    return r.stdout + r.stderr


def sha(p): return hashlib.sha256(open(p, "rb").read()).hexdigest()


def tree_digest(root):
    """Digest of relative path, file type, executable bit, and content or link target of everything under root."""
    h = hashlib.sha256()
    for r, ds, fs in os.walk(root):
        ds.sort()
        for n in sorted(ds + fs):
            p = os.path.join(r, n); st = os.lstat(p); rel = os.path.relpath(p, root)
            if stat.S_ISLNK(st.st_mode): h.update(f"{rel}|L|{os.readlink(p)}\n".encode())
            elif stat.S_ISDIR(st.st_mode): h.update(f"{rel}|D\n".encode())
            else: h.update(f"{rel}|F|{bool(st.st_mode & 0o100)}|{sha(p)}\n".encode())
    return h.hexdigest()


def make_zip(app, out):
    """ditto -c -k --keepParent shape: the .app directory is the top entry, Unix modes in external_attr, symlinks stored as links (create_system 3)."""
    base = os.path.basename(app)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        paths = [app]
        for r, ds, fs in os.walk(app):
            ds.sort(); paths += [os.path.join(r, n) for n in sorted(ds + fs)]
        for p in paths:
            rel = os.path.join(base, os.path.relpath(p, app)) if p != app else base
            st = os.lstat(p); zi = zipfile.ZipInfo(rel + ("/" if stat.S_ISDIR(st.st_mode) else ""), (2026, 1, 1, 0, 0, 0)); zi.create_system = 3
            zi.external_attr = (st.st_mode & 0xFFFF) << 16
            if stat.S_ISLNK(st.st_mode): z.writestr(zi, os.readlink(p))
            elif stat.S_ISDIR(st.st_mode): zi.external_attr |= 0x10; z.writestr(zi, b"")
            else: zi.compress_type = zipfile.ZIP_DEFLATED; z.writestr(zi, open(p, "rb").read())


def notary_request(path, name=None):
    """Body of POST /notary/v2/submissions (App Store Connect Notary API); the S3 upload that follows needs the response, so only the submission body is built."""
    return {"submissionName": name or os.path.basename(path), "sha256": sha(path)}


def place_ticket(app):
    """Fixture staple: rcodesign writes the ticket to Contents/CodeResources of a bundle (the string is in rcodesign 0.29.0's bundle stapler)."""
    open(os.path.join(app, "Contents/CodeResources"), "wb").write(TICKET)


def dev_id(f, work, kind):
    """Leaf signed by the throwaway WWDR-style intermediate with a Developer ID extension; returns an identity dict like suite.make_identity."""
    app = kind == "application"; n = "devid-" + kind; label = f"Developer ID {kind.title()}"
    subprocess.run(["openssl", "req", "-new", "-newkey", "rsa:2048", "-nodes", "-keyout", f.p(n + ".key"), "-out", f.p(n + ".csr"), "-subj", f"/UID=TESTUID01/CN={label}: Throwaway Test ({f.TEAM})/OU={f.TEAM}/O=Throwaway Test/C=US"], check=True, capture_output=True)
    cert = f._sign(n, "wwdr", f"basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=critical,{'codeSigning' if app else '1.2.840.113635.100.4.13'}\n{OID_APP if app else OID_INSTALLER}=critical,ASN1:NULL\n")
    pw = os.path.join(work, "pw"); open(pw, "w").write("throwaway"); p12 = os.path.join(work, n + ".p12")
    subprocess.run(["openssl", "pkcs12", "-export", "-inkey", f.p(n + ".key"), "-in", cert, "-out", p12, "-passout", "pass:throwaway", "-certpbe", "PBE-SHA1-3DES", "-keypbe", "PBE-SHA1-3DES", "-macalg", "sha1"], check=True, capture_output=True)
    chain = os.path.join(work, "wwdr.der"); subprocess.run(["openssl", "x509", "-in", f.p("wwdr.pem"), "-outform", "DER", "-out", chain], check=True)
    return {"p12": p12, "pw": pw, "chain": chain, "root": f.p("root.pem"), "cert": cert}


def rc_sign(rc, ident, path, out=None):
    return sh([rc, "sign", "--p12-file", ident["p12"], "--p12-password-file", ident["pw"], "--certificate-der-file", ident["chain"], "--timestamp-url", "none", path] + ([out] if out else []))


def hfs_tools(w):
    g = lambda pat: (glob.glob(os.path.join(w, pat)) or [""])[0]
    t = (g("src/diskdev_cmds-*/newfs_hfs.tproj/newfs_hfs"), g("b/hfs/hfsplus"), g("b/dmg/dmg"))
    if not all(t): raise SystemExit(f"no newfs_hfs, hfsplus and dmg under {w}; run the hfsdmg-run cell first")
    return t


def build_dmg(app, dm, hfs_work, w):
    """Pure HFS+ UDIF of the app (INIX-136 tools); w is a scratch directory."""
    newfs, hfsplus, dmg = hfs_tools(hfs_work); t = w + "/dmgtree"; shutil.rmtree(t, ignore_errors=True); os.makedirs(t); shutil.copytree(app, t + "/" + os.path.basename(app), symlinks=True)
    img = w + "/MacLab.hfs"
    size_mib = 8 + 2 * (sum(os.path.getsize(os.path.join(r, n)) for r, _, fs in os.walk(t) for n in fs) >> 20)
    with open(img, "wb") as fh: fh.truncate(size_mib << 20)
    sh([newfs, "-v", "MacLab", img]); sh([hfsplus, img, "addall", t, "/"])
    for r, _, fs in os.walk(t):  # `hfsplus addall` stores every file as 0644; hardened-runtime Mach-O files need their execute bit back
        for n in fs:
            if os.lstat(os.path.join(r, n)).st_mode & 0o100: sh([hfsplus, img, "chmod", "755", "/" + os.path.relpath(os.path.join(r, n), t)])
    sh([dmg, "build", img, dm])


def run(a):
    rc = os.path.abspath(a.rcodesign); w = os.path.abspath(a.work); shutil.rmtree(w, ignore_errors=True); os.makedirs(w + "/tmp"); res = {"checks": {}, "artifacts": {}}; ck = res["checks"]
    f = fake_apple.FakeAppleService(w + "/ca"); app_id, pkg_id = dev_id(f, w, "application"), dev_id(f, w, "installer")
    ck["developer_id_cert_shape"] = "DeveloperIdApplication" in sh([rc, "analyze-certificate", "--pem-file", app_id["cert"]]) and "DeveloperIdInstaller" in sh([rc, "analyze-certificate", "--pem-file", pkg_id["cert"]])

    # 1. sign nested-first with hardened runtime and entitlements, then verify every slice (suite.py) and the CMS chain
    app = os.path.join(w, "app", os.path.basename(a.app)); shutil.copytree(a.app, app, symlinks=True)
    suite.sign_tree(rc, "macos", app, "identity", app_id, w + "/tmp"); rep = suite.verify_app(rc, "macos", app, "identity", app_id["root"], w + "/tmp")
    ck["signed_app_verifies"] = True; res["verify_app"] = rep
    want = tree_digest(app); res["artifacts"]["app_tree_sha256"] = want

    # 2. zip: ditto shape, then unzip and re-verify the extracted copy
    z = w + "/MacLab.zip"; make_zip(app, z); sh(["unzip", "-tq", z]); ex = w + "/unzip"; os.makedirs(ex); sh(["unzip", "-q", z, "-d", ex])
    ck["zip_roundtrip_identical"] = tree_digest(ex + "/" + os.path.basename(app)) == want; suite.verify_app(rc, "macos", ex + "/" + os.path.basename(app), "identity", app_id["root"], w + "/tmp"); ck["zip_extracted_app_verifies"] = True
    res["artifacts"]["zip_sha256"] = sha(z)

    # 3. pkg: existing INIX-022/124 tooling, then Developer ID Installer style signature on the xar
    from assemble import make_macos_pkg
    pk = w + "/MacLab.pkg"; make_macos_pkg(app, pk); sh([sys.executable, "-I", REPO + "/scripts/bundle/check.py", pk]); ck["pkg_unsigned_checked"] = True
    rc_sign(rc, pkg_id, pk, w + "/MacLab-signed.pkg"); info = sh([rc, "print-signature-info", w + "/MacLab-signed.pkg"]); ck["pkg_signed_xar"] = "Throwaway Test" in info and "Developer ID Installer" in info
    res["artifacts"]["pkg_sha256"] = sha(w + "/MacLab-signed.pkg"); res["pkg_signature_info"] = [l.strip() for l in info.splitlines() if "Developer ID" in l or "subject" in l.lower()][:6]

    # 4. dmg: pure HFS+ UDIF (INIX-136 tools), Developer ID Application signature on the image, extract with 7zz and re-verify
    dm = w + "/MacLab.dmg"; build_dmg(app, dm, a.hfs_work, w)
    sh([sys.executable, "-I", REPO + "/scripts/bundle/check.py", dm]); sh([a.sevenzip, "t", dm])
    rc_sign(rc, app_id, dm, w + "/MacLab-signed.dmg"); dinfo = sh([rc, "print-signature-info", w + "/MacLab-signed.dmg"]); ck["dmg_signed"] = "Developer ID Application" in dinfo
    d7 = w + "/dmgx"; os.makedirs(d7); sh([a.sevenzip, "x", "-y", "-o" + d7, w + "/MacLab-signed.dmg"])
    got = glob.glob(d7 + "/**/" + os.path.basename(app), recursive=True)
    ck["dmg_extracted_tree_identical"] = bool(got) and tree_digest(got[0]) == want
    if not ck["dmg_extracted_tree_identical"]: res["dmg_note"] = "7zz extraction does not preserve the tree (modes or symlinks); compare tree_digest"
    res["artifacts"]["dmg_sha256"] = sha(w + "/MacLab-signed.dmg")

    # 5. notarisation request: the body, and rcodesign notary-submit with a throwaway API key inside an empty network namespace
    req = notary_request(z); res["notary_request"] = {"endpoint": "POST https://appstoreconnect.apple.com/notary/v2/submissions", "body": req, "constructed_only": True}
    subprocess.run(["openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", w + "/k.ec"], check=True, capture_output=True)
    subprocess.run(["openssl", "pkcs8", "-topk8", "-nocrypt", "-in", w + "/k.ec", "-out", w + "/AuthKey_THROWAWAY1.p8"], check=True, capture_output=True)
    sh([rc, "encode-app-store-connect-api-key", "-o", w + "/key.json", "00000000-0000-0000-0000-000000000000", "THROWAWAY1", w + "/AuthKey_THROWAWAY1.p8"])
    iso = ["unshare", "-rn"]; probe = subprocess.run(iso + ["true"], capture_output=True)
    if probe.returncode: res["notary_submit_offline"] = {"status": "skipped", "why": "unshare -rn unavailable; refusing to run notary-submit with network access"}
    else:
        r = subprocess.run(iso + [rc, "notary-submit", "--api-key-file", w + "/key.json", z], capture_output=True, text=True, timeout=120); out = (r.stdout + r.stderr).strip()
        res["notary_submit_offline"] = {"status": "failed_offline_as_expected" if r.returncode else "UNEXPECTED_SUCCESS", "exit_code": r.returncode, "last_lines": [l[:200].replace(w, "<work>") for l in out.splitlines()[-3:]]}
        s = subprocess.run(iso + [rc, "staple", app], capture_output=True, text=True, timeout=120); res["staple_real_offline"] = {"exit_code": s.returncode, "last_lines": [l[:200].replace(w, "<work>") for l in (s.stdout + s.stderr).strip().splitlines()[-3:]]}
        ck["notary_submit_did_not_succeed"] = r.returncode != 0
    # 6. staple on a fixture ticket: placed where rcodesign puts it; the signed app must still verify and the signature must be untouched
    st = w + "/stapled/" + os.path.basename(app); shutil.copytree(app, st, symlinks=True); place_ticket(st)
    ck["fixture_ticket_leaves_signature_unchanged"] = all(sha(f"{st}/Contents/{x}") == sha(f"{app}/Contents/{x}") for x in ("_CodeSignature/CodeResources", "MacOS/MacLab", "Info.plist"))
    try: suite.verify_app(rc, "macos", st, "identity", app_id["root"], w + "/tmp"); res["staple_fixture_inix_verifier"] = "accepts the ticket file"
    except adhoc.Reject as e: res["staple_fixture_inix_verifier"] = "rejects: " + str(e)  # a finding: the INIX verifier treats Contents/CodeResources as an unsealed file
    res["commands"] = CMD; res["gaps"] = GAPS; json.dump(res, open(a.out, "w"), indent=1, sort_keys=True); print(json.dumps(ck, indent=1))
    if not all(ck.values()): raise SystemExit("some checks failed")


GAPS = [
    {"id": "real-notarisation", "status": "gap", "owner": "8.INIX-269", "what": "Real notary submission, status poll, log and ticket with an owner-approved Apple account; real Developer ID Application and Installer certificates; trusted timestamp (secure timestamp is only the flag shape here: `--timestamp-url none` was passed)"},
    {"id": "gatekeeper-spctl", "status": "gap", "owner": "8.INIX-270", "what": "codesign --verify --deep --strict, spctl --assess, pkgutil --check-signature, hdiutil verify and attach, and first launch of the zip, dmg and pkg outputs on a Mac"},
    {"id": "staple-real-ticket", "status": "gap", "owner": "8.INIX-271", "what": "rcodesign staple needs the ticket from Apple's ticket service, so offline only a fixture placement was checked; real ticket format, stapling .dmg and .pkg, and `stapler validate` are open"},
]


def self_test():
    d = tempfile.mkdtemp(prefix="inix042-"); app = d + "/A.app"; os.makedirs(app + "/Contents/MacOS"); os.makedirs(app + "/Contents/Frameworks/X.framework/Versions/A")
    open(app + "/Contents/MacOS/A", "w").write("x"); os.chmod(app + "/Contents/MacOS/A", 0o755); os.symlink("A", app + "/Contents/Frameworks/X.framework/Versions/Current")
    z = d + "/A.zip"; make_zip(app, z)
    with zipfile.ZipFile(z) as zf:
        names = zf.namelist(); assert names[0] == "A.app/" and "A.app/Contents/MacOS/A" in names, names
        li = zf.getinfo("A.app/Contents/Frameworks/X.framework/Versions/Current"); assert stat.S_ISLNK(li.external_attr >> 16) and zf.read(li) == b"A"
        assert zf.getinfo("A.app/Contents/MacOS/A").external_attr >> 16 & 0o111
    if shutil.which("unzip"):
        subprocess.run(["unzip", "-q", z, "-d", d + "/x"], check=True); assert tree_digest(d + "/x/A.app") == tree_digest(app)
    q = notary_request(z, "A.zip"); assert q == {"submissionName": "A.zip", "sha256": sha(z)} and len(q["sha256"]) == 64
    place_ticket(app); assert open(app + "/Contents/CodeResources", "rb").read() == TICKET
    rows = board_refs.load_optional(REPO)
    for g in GAPS: assert board_refs.exists(rows, g["owner"]), g
    r = json.load(open(REPO + "/docs/research/inix-042-results.json"))  # committed run: every check true, nothing reached Apple
    assert r["checks"] and all(r["checks"].values()), r["checks"]
    assert r["notary_submit_offline"]["status"] == "failed_offline_as_expected" and r["notary_request"]["constructed_only"] and r["gaps"] == GAPS
    shutil.rmtree(d); print("self-test ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("cmd", nargs="?"); ap.add_argument("--self-test", action="store_true")
    for o in ("rcodesign", "app", "hfs-work", "sevenzip", "work", "out"): ap.add_argument("--" + o)
    a = ap.parse_args()
    if a.self_test: self_test()
    elif a.cmd == "run": run(a)
    else: ap.error("run or --self-test")
