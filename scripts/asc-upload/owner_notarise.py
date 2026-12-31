#!/usr/bin/env python3
"""Owner-approved, run outside the agent (8.INIX-269): sign the macOS lab app (or, with --name, the Mac Catalyst lab of 10.INIX-526) with a real Developer ID Application identity and notarise it.

  python3 -I owner_notarise.py --rcodesign BIN --app MacLab.app --hfs-work DIR --out DIR     real run (talks to Apple's timestamp and notary services)
  python3 -I owner_notarise.py --self-test                                                   offline, fake rcodesign, no network, no ~/.secrets

Needs ~/.secrets keys DYNACOM_APPLE_DEVELOPER_ID_P12_BASE64 and _P12_PASSWORD (owner_devid.py) and the Dynacom admin key DYNACOM_APPLE_ASC_KEY_P8_BASE64, _KEY_ID, _ISSUER_ID.
Steps: sign every nested item then the app (rcodesign sign, hardened runtime, entitlements, --for-notarization, Apple's timestamp server) -> check flags and the timestamp token
-> zip (ditto shape) and pure HFS+ dmg (scripts/macos-dist/run.py, signed too) -> `rcodesign notary-submit --api-key-file KEY.json --wait` for each (the dmg with --staple)
-> notary-log -> `rcodesign staple` on the app (the zip submission covers its code directory hash). A zip cannot be stapled.
rcodesign 0.29.0 names the key option --api-key-file (there is no --api-key-path). The key JSON and the p12 live under .data/_secrets/... with mode 0600 and are deleted afterwards.
Prints and records statuses, exit codes, log summaries and hashes of the artefacts; submission IDs and hex digests inside Apple text are replaced by <id>. OUT/results.json is written.
Uploads only the two signed throwaway artefacts. Nothing is submitted for review or released.
"""
import argparse, base64, hashlib, importlib.util, json, os, re, shutil, stat, struct, subprocess, sys, tempfile, zlib
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import ascup as A
from owner_devid import redact, PRE as DEVID, PRE_INSTALLER as DEVID_INSTALLER, KEYDIR
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "signing"))
import suite
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bundle"))
import apple_pkg as AP
_s = importlib.util.spec_from_file_location("macos_dist_run", os.path.join(os.path.dirname(HERE), "macos-dist", "run.py")); MD = importlib.util.module_from_spec(_s); _s.loader.exec_module(MD)
ASC = "DYNACOM_APPLE_ASC_"
UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
SAFE_NAME = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._ -]*\Z")
XAR_MAGIC = b"xar!"
XAR_HEADER_SIZE = 28

def sh(argv): return subprocess.run(argv, capture_output=True, text=True)
sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()

def is_safe_base_name(name):
    """Return True when name is a safe plain basename (no path separators, traversal, or leading hyphen)."""
    return bool(name) and name not in (".", "..") and ".." not in name and "/" not in name and "\\" not in name and bool(SAFE_NAME.fullmatch(name))

def _is_within_dir(path, directory):
    real_path = os.path.realpath(path)
    real_dir = os.path.realpath(directory)
    try:
        return os.path.commonpath([real_path, real_dir]) == real_dir
    except ValueError:
        return False

def is_xar_pkg(path):
    """Return True when path passes bounded XAR header/TOC/digest validation."""
    ok, _info = AP.validate_xar(path)
    return ok

def pkg_has_signature(path):
    """Validate a flat .pkg XAR (bounded read, digest, bounds, DER tag) and return True when signed. Raises ValueError on corrupt XAR."""
    ok, info = AP.validate_xar(path)
    if not ok:
        raise ValueError(f"invalid XAR .pkg archive ({os.path.basename(path or '')}): {info.get('error', 'unknown error')}")
    return bool(info.get("has_signature"))

def sign_pkg(rc, pkg_path, p12, pw):
    """Sign a flat .pkg (XAR) installer with Developer ID Installer via rcodesign and verify the resulting signature."""
    ok, info = AP.validate_xar(pkg_path)
    if not ok:
        raise ValueError(f"refusing to sign non-XAR or corrupt .pkg ({os.path.basename(pkg_path or '')}): {info.get('error', 'unknown error')}")
    r = sh([rc, "sign", "--for-notarization", "--p12-file", p12, "--p12-password-file", pw, pkg_path])
    if r.returncode:
        raise RuntimeError(f"signing {os.path.basename(pkg_path)} failed: {redact((r.stderr.strip().splitlines() or ['?'])[-1])[:200]}")
    if not pkg_has_signature(pkg_path):
        raise RuntimeError(f"signing {os.path.basename(pkg_path)} produced an unsigned .pkg (missing CMS signature in XAR TOC)")

def staple_pkg(rc, pkg_path):
    """Staple an Apple notarisation ticket onto a flat .pkg (XAR)."""
    ok, info = AP.validate_xar(pkg_path)
    if not ok:
        raise ValueError(f"refusing to staple non-XAR or corrupt .pkg ({os.path.basename(pkg_path or '')}): {info.get('error', 'unknown error')}")
    return sh([rc, "staple", pkg_path])

def sign_tree(rc, app, p12, pw, work):
    """Nested items first, root last; hardened runtime, per-item entitlements, Apple's timestamp server (rcodesign's default when no --timestamp-url is given)."""
    its = suite.items(app)
    for i, rel in enumerate(sorted(its, key=lambda r: (-r.count("/"), r))):
        kind = its[rel]; a = [rc, "sign", "--for-notarization", "--code-signature-flags", "runtime", "--p12-file", p12, "--p12-password-file", pw] + (["--exclude", "**"] if kind != "bare" and rel else [])  # 8.INIX-297: the root is signed without --exclude: with it Apple calls the main binary signature invalid (a 26.0-target lab), without it Accepted
        e = suite.expected_ents("macos", kind, "identity")
        if e is not None:
            import plistlib
            ep = os.path.join(work, f"e{i}.plist"); plistlib.dump(e, open(ep, "wb")); a += ["-e", ep]
        r = sh(a + [os.path.join(app, rel)])
        if r.returncode: raise RuntimeError(f"signing {rel or '.'} failed: {redact((r.stderr.strip().splitlines() or ['?'])[-1])[:200]}")

def check_signed(rc, app, work):
    """Every Mach-O slice has the runtime flag; the main executable carries a CMS timestamp token. RuntimeError otherwise."""
    for rel, kind in suite.items(app).items():
        exe = suite.adhoc.layout(os.path.join(app, rel))[1] if kind != "bare" else os.path.join(app, rel)
        for d in suite.parse_info(sh([rc, "print-signature-info", exe]).stdout):
            if "RUNTIME" not in d["flags"]: raise RuntimeError(f"{rel or '.'}: hardened runtime flag missing")
    exe = suite.adhoc.layout(app)[1]; cms = subprocess.run([rc, "extract", "cms-raw", exe], capture_output=True).stdout
    if b"timeStampToken" not in subprocess.run(["openssl", "asn1parse", "-inform", "DER"], input=cms, capture_output=True).stdout: raise RuntimeError("no secure timestamp token in the CMS signature")

def summarise(log_text):
    """Status, summary and issue list (severity, path, message) of a notary log; ids removed."""
    try: j = json.loads(log_text[log_text.index("{"):])
    except ValueError: return {"status": "unreadable log", "summary": redact(log_text[-200:]), "issues": []}
    return {"status": j.get("status"), "summary": redact(str(j.get("statusSummary", ""))), "issues": [{k: redact(str(i.get(k, "")))[:300] for k in ("severity", "path", "message")} for i in (j.get("issues") or [])][:20]}

def notarise(rc, art, key, staple):
    r = sh([rc, "notary-submit", "--api-key-file", key, "--wait", "--max-wait-seconds", "1500"] + (["--staple"] if staple else []) + [art])
    out = r.stdout + r.stderr; ids = UUID.findall(out)
    res = {"file": os.path.basename(art), "sha256": sha(art), "submit_exit": r.returncode, "tail": [redact(l)[:200].replace(os.path.dirname(art), "<out>") for l in out.strip().splitlines()[-4:]]}
    if ids:
        lg = sh([rc, "notary-log", "--api-key-file", key, ids[0]]); res.update(summarise(lg.stdout)); res["log_exit"] = lg.returncode
    return res

def run(rc, app_src, sec, keydir, out, mkdmg, check=check_signed, name="MacLab", pkg_src=None):
    if not is_safe_base_name(name):
        A.say("name", False, "invalid --name: must be a plain basename without path separators or '..'"); return 1
    if pkg_src and _is_within_dir(pkg_src, out):
        A.say("pkg", False, "refusing --pkg inside --out directory to prevent data loss"); return 1
    prefixes = (DEVID, ASC, DEVID_INSTALLER) if pkg_src else (DEVID, ASC)
    S = A.read_secrets(sec, prefixes); need = [DEVID + "P12_BASE64", DEVID + "P12_PASSWORD", ASC + "KEY_P8_BASE64", ASC + "KEY_ID", ASC + "ISSUER_ID"]
    if pkg_src:
        need += [DEVID_INSTALLER + "P12_BASE64", DEVID_INSTALLER + "P12_PASSWORD"]
    miss = [k for k in need if not S.get(k)]
    if miss: A.say("secrets", False, "missing in " + os.path.basename(sec) + ": " + ", ".join(miss)); return 1
    if pkg_src:
        xok, xinfo = AP.validate_xar(pkg_src)
        if not xok:
            A.say("pkg", False, f"refusing non-XAR or corrupt .pkg ({os.path.basename(pkg_src)}): {xinfo.get('error', 'unknown')}"); return 1
    shutil.rmtree(out, ignore_errors=True); os.makedirs(out); os.makedirs(keydir, mode=0o700, exist_ok=True); os.chmod(keydir, 0o700)
    run_kd = tempfile.mkdtemp(prefix="run-", dir=keydir); os.chmod(run_kd, 0o700)
    p12, pw, key = (os.path.join(run_kd, n) for n in ("devid.p12", "devid.pw", "api-key.json"))
    inst_p12, inst_pw = (os.path.join(run_kd, n) for n in ("devid-installer.p12", "devid-installer.pw"))
    res = {"artifacts": []}
    try:
        A.write_private_exclusive(p12, base64.b64decode(S[DEVID + "P12_BASE64"])); A.write_private_exclusive(pw, S[DEVID + "P12_PASSWORD"])
        pem = base64.b64decode(S[ASC + "KEY_P8_BASE64"]).decode(); der_b64 = "".join(l for l in pem.splitlines() if l and not l.startswith("-----"))
        A.write_private_exclusive(key, json.dumps({"issuer_id": S[ASC + "ISSUER_ID"], "key_id": S[ASC + "KEY_ID"], "private_key": der_b64}))
        app = os.path.join(out, os.path.basename(app_src)); shutil.copytree(app_src, app, symlinks=True); work = tempfile.mkdtemp(dir=run_kd)
        try:
            sign_tree(rc, app, p12, pw, work); check(rc, app, work)
        finally: shutil.rmtree(work, ignore_errors=True)
        A.say("sign app", True, "Developer ID Application, hardened runtime, timestamp token present")
        z, dm = os.path.join(out, name + ".zip"), os.path.join(out, name + ".dmg"); MD.make_zip(app, z); mkdmg(app, dm)
        r = sh([rc, "sign", "--for-notarization", "--p12-file", p12, "--p12-password-file", pw, dm])
        if r.returncode: A.say("sign dmg", False, redact((r.stderr.strip().splitlines() or ["?"])[-1])[:200]); return 1
        A.say("sign dmg", True)
        targets = [(z, False), (dm, True)]
        if pkg_src:
            A.write_private_exclusive(inst_p12, base64.b64decode(S[DEVID_INSTALLER + "P12_BASE64"]))
            A.write_private_exclusive(inst_pw, S[DEVID_INSTALLER + "P12_PASSWORD"])
            pkg = os.path.join(out, name + ".pkg")
            shutil.copy2(pkg_src, pkg)
            sign_pkg(rc, pkg, inst_p12, inst_pw)
            A.say("sign pkg", True, "Developer ID Installer, timestamp server default, XAR CMS verified")
            targets.append((pkg, True))
        for art, staple in targets:
            x = notarise(rc, art, key, staple); res["artifacts"].append(x); ok = x["submit_exit"] == 0 and x.get("status") == "Accepted"
            A.say("notarise " + x["file"], ok, f"status={x.get('status')} exit={x['submit_exit']}" + (f" {x['summary']}" if x.get("summary") else "") + "".join(f"\n  issue {i['severity']}: {i['path']}: {i['message']}" for i in x.get("issues", [])))
            if not ok: res["result"] = "not accepted"; return 1
        s = sh([rc, "staple", app]); res["staple_app"] = {"exit": s.returncode, "ticket_present": os.path.exists(os.path.join(app, "Contents/CodeResources")), "tail": [redact(l)[:200].replace(out, "<out>") for l in (s.stdout + s.stderr).strip().splitlines()[-2:]]}
        A.say("staple app", s.returncode == 0, "ticket file present" if res["staple_app"]["ticket_present"] else "no ticket file")
        res["result"] = "accepted" if s.returncode == 0 else "accepted, staple failed"; return 0 if s.returncode == 0 else 1
    except Exception as e: A.say("run", False, redact(type(e).__name__ + ": " + str(e).splitlines()[0][:200])); res["result"] = "error"; return 1
    finally:
        shutil.rmtree(run_kd, ignore_errors=True)
        json.dump(res, open(os.path.join(out, "results.json"), "w"), indent=1)

def main():
    ap = argparse.ArgumentParser(); [ap.add_argument("--" + o, required=True) for o in ("rcodesign", "app", "hfs-work", "out")]; ap.add_argument("--name", default="MacLab", help="base name of the zip and dmg (10.INIX-526: the Catalyst lab)"); ap.add_argument("--pkg", default=None, help="optional flat XAR .pkg installer to sign with Developer ID Installer, notarise, and staple"); a = ap.parse_args()
    rc = os.path.abspath(a.rcodesign); out = os.path.abspath(a.out)
    tmp = out + ".tmp"; shutil.rmtree(tmp, ignore_errors=True); os.makedirs(tmp)
    pkg_src = os.path.abspath(a.pkg) if a.pkg else None
    return run(rc, os.path.abspath(a.app), A.SECRETS, KEYDIR, out, lambda app, dm: MD.build_dmg(app, dm, os.path.abspath(a.hfs_work), tmp), name=a.name, pkg_src=pkg_src)

def self_test():
    d = tempfile.mkdtemp(dir=HERE, prefix="selftest-")
    try:
        P = lambda n: os.path.join(d, n); state = P("state.json"); fake = P("rcodesign")
        open(fake, "w").write('''#!/usr/bin/env python3
import hashlib, json, os, stat, struct, sys, zlib
st = json.load(open(%r)); a = sys.argv[1:]; st["calls"].append(a); c = a[0]
def save(): json.dump(st, open(%r, "w"))
def make_signed_xar(path):
    cms = b"\\x30\\x03\\x02\\x01\\x00"
    sig = f'<signature style="CMS"><offset>20</offset><size>{len(cms)}</size></signature>'
    toc = f'<?xml version="1.0" encoding="UTF-8"?><xar><toc>{sig}</toc></xar>'.encode("utf-8")
    packed = zlib.compress(toc)
    heap = hashlib.sha1(packed).digest() + cms
    open(path, "wb").write(struct.pack(">4sHHQQI", b"xar!", 28, 1, len(packed), len(toc), 1) + packed + heap)
if c == "sign":
    p12 = a[a.index("--p12-file") + 1]
    pwf = a[a.index("--p12-password-file") + 1]
    assert stat.S_IMODE(os.stat(p12).st_mode) == 0o600, oct(os.stat(p12).st_mode)
    assert stat.S_IMODE(os.stat(pwf).st_mode) == 0o600, oct(os.stat(pwf).st_mode)
    if a[-1].endswith(".pkg"):
        mode = st.get("pkg_sign_mode", "sign")
        if mode == "fail":
            save(); print("ERROR: simulated pkg sign failure", file=sys.stderr); sys.exit(1)
        if mode == "sign":
            make_signed_xar(a[-1])
        # mode == "unsigned": leave unsigned to verify post-sign fail-closed check
if c == "notary-submit":
    k = a[a.index("--api-key-file") + 1]; assert stat.S_IMODE(os.stat(k).st_mode) == 0o600 and set(json.load(open(k))) == {"issuer_id", "key_id", "private_key"}
    save(); print("created submission ID: 11111111-2222-3333-4444-555555555555", file=sys.stderr); sys.exit(0 if st["status"] == "Accepted" else 1)
if c == "notary-log":
    save(); print(json.dumps({"status": st["status"], "statusSummary": "summary for 11111111-2222-3333-4444-555555555555", "issues": [] if st["status"] == "Accepted" else [{"severity": "error", "path": "A.zip/A.app", "message": "not signed with a Developer ID"}]})); sys.exit(0)
save()
''' % (state, state)); os.chmod(fake, 0o755)
        app = P("A.app"); os.makedirs(app + "/Contents/MacOS"); open(app + "/Contents/MacOS/A", "w").write("x")
        import plistlib; plistlib.dump({"CFBundleExecutable": "A", "CFBundleIdentifier": "x.y", "CFBundlePackageType": "APPL"}, open(app + "/Contents/Info.plist", "wb"))
        sec = P("secrets"); pemb = subprocess.run(["openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout"], capture_output=True).stdout
        pk8 = subprocess.run(["openssl", "pkcs8", "-topk8", "-nocrypt"], input=pemb, capture_output=True).stdout
        vals = {DEVID + "P12_BASE64": base64.b64encode(b"p12bytes").decode(), DEVID + "P12_PASSWORD": "pw-secret", ASC + "KEY_P8_BASE64": base64.b64encode(pk8).decode(), ASC + "KEY_ID": "KEYID99", ASC + "ISSUER_ID": "ISSUER-SECRET"}
        open(sec, "w").write("".join(f"{k}={v}\n" for k, v in vals.items())); os.chmod(sec, 0o600)
        vals_pkg = {**vals, DEVID_INSTALLER + "P12_BASE64": base64.b64encode(b"instp12bytes").decode(), DEVID_INSTALLER + "P12_PASSWORD": "inst-pw-secret"}
        sec_pkg = P("secrets_pkg"); open(sec_pkg, "w").write("".join(f"{k}={v}\n" for k, v in vals_pkg.items())); os.chmod(sec_pkg, 0o600)
        def make_xar(path, signed=False, corrupt_sha=False):
            cms = b"\x30\x03\x02\x01\x00" if signed else b""
            sig = f'<signature style="CMS"><offset>20</offset><size>{len(cms)}</size></signature>' if signed else ''
            toc = f'<?xml version="1.0" encoding="UTF-8"?><xar><toc>{sig}</toc></xar>'.encode("utf-8")
            packed = zlib.compress(toc)
            digest = bytearray(hashlib.sha1(packed).digest())
            if corrupt_sha:
                digest[0] ^= 0xFF
            heap = bytes(digest) + cms
            open(path, "wb").write(struct.pack(">4sHHQQI", XAR_MAGIC, XAR_HEADER_SIZE, 1, len(packed), len(toc), 1) + packed + heap)
        good_pkg = P("unsigned.pkg"); make_xar(good_pkg, signed=False)
        signed_pkg = P("signed.pkg"); make_xar(signed_pkg, signed=True)
        bad_sha_pkg = P("badsha.pkg"); make_xar(bad_sha_pkg, signed=False, corrupt_sha=True)
        bad_pkg = P("corrupt.pkg"); open(bad_pkg, "wb").write(b"NOT_A_XAR_ARCHIVE")
        kd, out = P("kd"), P("out")
        def go(status, secpath=sec, pkg_src=None, pkg_sign_mode="sign", name="MacLab", out_dir=None):
            target_out = out_dir or out
            json.dump({"status": status, "calls": [], "pkg_sign_mode": pkg_sign_mode}, open(state, "w")); import contextlib, io
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf): rc = run(fake, app, secpath, kd, target_out, lambda a, dm: open(dm, "wb").write(b"dmg"), check=lambda *_: None, name=name, pkg_src=pkg_src)
            return rc, buf.getvalue(), json.load(open(state))["calls"]
        rc, text, calls = go("Accepted"); names = [c[0] for c in calls]
        assert rc == 0 and names == ["sign", "sign", "notary-submit", "notary-log", "notary-submit", "notary-log", "staple"], (rc, text, names)
        sg = calls[0]; assert "--for-notarization" in sg and "runtime" in sg and "--timestamp-url" not in sg and "--p12-password-file" in sg and not any("pw-secret" in x for c in calls for x in c)
        subs = [c for c in calls if c[0] == "notary-submit"]; assert [("--staple" in c) for c in subs] == [False, True] and all("--wait" in c for c in subs) and subs[0][-1].endswith("MacLab.zip")
        r = open(os.path.join(out, "results.json")).read()
        for s in ("pw-secret", "KEYID99", "ISSUER-SECRET", "11111111-2222"): assert s not in r and s not in text, s
        assert "Accepted" in r and not os.listdir(kd), os.listdir(kd)
        rc, text, calls = go("Invalid"); assert rc == 1 and [c[0] for c in calls].count("notary-submit") == 1 and "staple" not in [c[0] for c in calls] and "not signed with a Developer ID" in text and not os.listdir(kd)
        open(P("s2"), "w").write(f"{DEVID}P12_BASE64=x\n"); rc, text, calls = go("Accepted", P("s2")); assert rc == 1 and calls == [] and "missing" in text
        # .pkg scenarios (mo-03tg72)
        assert is_xar_pkg(good_pkg) and not is_xar_pkg(bad_pkg) and not is_xar_pkg(bad_sha_pkg) and not is_xar_pkg(P("missing.pkg"))
        assert not pkg_has_signature(good_pkg) and pkg_has_signature(signed_pkg)
        for bad in (bad_pkg, bad_sha_pkg):
            try: pkg_has_signature(bad); raise SystemExit(f"corrupt xar accepted: {bad}")
            except ValueError: pass
            try: sign_pkg(fake, bad, "p", "w"); raise SystemExit(f"corrupt pkg signed: {bad}")
            except ValueError: pass
            try: staple_pkg(fake, bad); raise SystemExit(f"corrupt pkg stapled: {bad}")
            except ValueError: pass
        # Refuse path traversal --name
        rc, text, calls = go("Accepted", name="../escape")
        assert rc == 1 and calls == [] and "invalid --name" in text
        # Refuse --pkg inside --out without deleting it
        overlap_dir = P("overlap"); os.makedirs(overlap_dir, exist_ok=True)
        overlap_pkg = os.path.join(overlap_dir, "keep.pkg"); shutil.copy2(good_pkg, overlap_pkg)
        rc, text, calls = go("Accepted", secpath=sec_pkg, pkg_src=overlap_pkg, out_dir=overlap_dir)
        assert rc == 1 and calls == [] and os.path.isfile(overlap_pkg) and "inside --out" in text
        # Missing installer cert refuses .pkg signing before invoking rcodesign
        rc, text, calls = go("Accepted", secpath=sec, pkg_src=good_pkg)
        assert rc == 1 and calls == [] and DEVID_INSTALLER + "P12_BASE64" in text
        # Corrupt/non-XAR .pkg refused before invoking rcodesign
        rc, text, calls = go("Accepted", secpath=sec_pkg, pkg_src=bad_pkg)
        assert rc == 1 and calls == [] and "non-XAR" in text
        # Failed .pkg signing fails closed before notarisation
        rc, text, calls = go("Accepted", secpath=sec_pkg, pkg_src=good_pkg, pkg_sign_mode="fail")
        assert rc == 1 and "notary-submit" not in [c[0] for c in calls] and "failed" in text and not os.listdir(kd)
        # rcodesign exit 0 that leaves .pkg unsigned fails closed at post-sign verification
        rc, text, calls = go("Accepted", secpath=sec_pkg, pkg_src=good_pkg, pkg_sign_mode="unsigned")
        assert rc == 1 and "notary-submit" not in [c[0] for c in calls] and "unsigned .pkg" in text and not os.listdir(kd)
        # Accepted .pkg flow signs app, dmg, pkg; verifies CMS; notarises zip, dmg (--staple), pkg (--staple); staples app; cleans up secrets
        rc, text, calls = go("Accepted", secpath=sec_pkg, pkg_src=good_pkg, pkg_sign_mode="sign"); names = [c[0] for c in calls]
        assert rc == 0 and names == ["sign", "sign", "sign", "notary-submit", "notary-log", "notary-submit", "notary-log", "notary-submit", "notary-log", "staple"], (rc, text, names)
        pkg_sign = calls[2]; assert "--for-notarization" in pkg_sign and "--p12-password-file" in pkg_sign and pkg_sign[-1].endswith("MacLab.pkg") and "devid-installer.p12" in " ".join(pkg_sign)
        subs = [c for c in calls if c[0] == "notary-submit"]; assert [("--staple" in c) for c in subs] == [False, True, True] and subs[2][-1].endswith("MacLab.pkg")
        r = open(os.path.join(out, "results.json")).read()
        for s in ("pw-secret", "inst-pw-secret", "KEYID99", "ISSUER-SECRET", "11111111-2222"): assert s not in r and s not in text, s
        assert not os.listdir(kd), os.listdir(kd)
        # Direct staple_pkg helper
        json.dump({"status": "Accepted", "calls": []}, open(state, "w"))
        assert staple_pkg(fake, good_pkg).returncode == 0
        assert json.load(open(state))["calls"][-1] == ["staple", good_pkg]
        # write_private_exclusive must reject existing files and symlinks (O_EXCL | O_NOFOLLOW)
        ex_file = P("excl.secret")
        A.write_private_exclusive(ex_file, b"one")
        assert stat.S_IMODE(os.stat(ex_file).st_mode) == 0o600
        try: A.write_private_exclusive(ex_file, b"two"); raise SystemExit("write_private_exclusive overwrote existing file")
        except FileExistsError: pass
        sym_target = P("sym-target"); open(sym_target, "w").write("keep"); os.chmod(sym_target, 0o644)
        sym_path = P("excl.sym"); os.symlink(sym_target, sym_path)
        try: A.write_private_exclusive(sym_path, b"bad"); raise SystemExit("write_private_exclusive followed symlink")
        except OSError: pass
        assert open(sym_target).read() == "keep" and stat.S_IMODE(os.stat(sym_target).st_mode) == 0o644
        assert redact("a 11111111-2222-3333-4444-555555555555 b " + "ab" * 20) == "a <id> b <id>"
        print("self-test owner_notarise: 13 scenarios pass (app+dmg+pkg accepted, post-sign CMS verified, 0600 exclusive secret files, symlink/overwrite/traversal/overlap refused, sign failure/unsigned fail-closed, corrupt SHA/non-XAR refused, missing installer secret refused, invalid stops before staple)")
    finally: shutil.rmtree(d, ignore_errors=True)

if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: self_test()
    else: sys.exit(main())
