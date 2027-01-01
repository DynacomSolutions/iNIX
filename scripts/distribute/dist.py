#!/usr/bin/env python3
"""10.INIX-747: Apple distribution as CI steps. The owner-run scripts (asc-upload/owner_notarise.py, owner_upload.py, bundle/export_archive.py,
the HFS+ dmg of macos-dist/run.py, rcodesign staple, gatekeeper/static_inputs.py for spctl) as one CLI that reads every secret from the
environment, so a workflow passes repository secrets in and nothing is read from ~/.secrets.

  dist.py secrets   --need devid,dist,asc,profiles                         offline shape check of the secrets named below
  dist.py hfs-tools --work DIR                                             build newfs_hfs, hfsplus and dmg (pinned sources, as hfsdmg/run.py)
  dist.py sign      --path APP|DMG [--entitlements REL=PLIST ...]          Developer ID Application, hardened runtime, --for-notarization
  dist.py zip       --app APP --out Z.zip                                  the bytes of ditto -c -k --keepParent (bundle/ditto_zip.py)
  dist.py unzip     --path Z.zip --out DIR                                 ditto -x -k (modes and symlinks kept)
  dist.py fixture-app --out APP.app [--name N] [--bundle-id ID]            create a clean-room minimal arm64 macOS .app bundle (no Apple binaries)
  dist.py dmg       --app APP --out D.dmg --hfs-tools DIR [--volname N]    pure HFS+ UDIF, no root, no mount; symlinks kept as symlinks.
                                                                           With SOURCE_DATE_EPOCH one app gives one file on every host
                    [--applications-link] [--volume-icon ICNS]            adds /Applications link (10.INIX-756) and/or /.VolumeIcon.icns with kHasCustomIcon
                    [--tauri-conf JSON] [--background PNG]                Finder layout in the image's .DS_Store (10.INIX-796): bundle.macOS.dmg of a
                    [--background-2x PNG]                                 2x Retina PNG combined with --background into a multi-page 72/144 DPI TIFF
                    [--window-size WxH] [--window-position X,Y]           tauri.conf.json, or these options (they win). Defaults: window 660x400 at 10,60,
                    [--app-position X,Y] [--applications-position X,Y]    app 180,170, Applications 480,170, icon size 128. A layout adds the
                    [--icon-size N]                                       /Applications link
  dist.py notarise  --path Z.zip|D.dmg [--staple]                          rcodesign notary-submit --wait, then the notary log summary
  dist.py staple    --path APP|DMG                                         rcodesign staple (Apple's public ticket service, no credential)
  dist.py verify    --path APP|ZIP|DMG [--expect pass]                     codesign --verify (rcodesign verify), spctl --assess and stapler validate
                    [--link NAME=TARGET ...]                              (dmg) the volume root holds these symlinks (as attach726.py reads it)
                    [layout options as dmg]                               (dmg) the .DS_Store holds that window, view, background and icon positions
                                                                           (static_inputs.py), hdiutil verify (udif_info.py decode)
  dist.py export    -archivePath .. -exportPath .. -exportOptionsPlist ..  xcodebuild -exportArchive (export_archive.py) with the dist p12 and profiles
  dist.py upload    --manifest DIR --bundle-id ID                          App Store Connect build upload, stopped at processing (owner_upload.py flow)
  dist.py watch-container --input APP|XCARCHIVE --out NAME.app             mo-4zvmmv: the iPhone container of a standalone watchOS app (watch app
                    [--xcarchive A.xcarchive] [--ipa A.ipa]                in Watch/), the only form App Store Connect takes; unsigned. No secret is
                    [--stub EXE | --ios-sdk DIR [--clang BIN]]              read, so every mode does the same. The stub is compiled from our source,
                    [--icon PNG] [--bundle-id ID] [--watch-bundle-id ID]    the icon comes from the watch app's Assets.car (or --icon, 1024 px)
                    [--ios-min V] [--name N]                                export does the same itself for a watch-only archive (export_archive.py)
  dist.py watch-check --path IPA|XCARCHIVE|APP                             mo-4zvmmv: each known App Store rule for that shape, one line per rule with
                                                                           its source and, where recorded, Apple's error code; offline
  dist.py pkg       --app APP --out P.pkg [--version V] [--sign] [--notarise] [--staple]  flat component .pkg (bundle/apple_pkg.py), Developer ID Installer sign & notarise
  dist.py release-macos --app APP --name N --hfs-tools DIR --out DIR       sign, zip, notarise zip, staple & re-zip (real), dmg, sign & notarise dmg, [--with-pkg], verify all; OUT/results.json
                    [--applications-link] [layout options as dmg]         as dmg; the dmg is verified with the layout
  dist.py batch     --file STEPS [--mode M] [--hfs-tools DIR]               one step per line (shlex words, no shell); a line's own --mode wins;
                                                                           stops at the first failing line (the consumer workflow's entry point)
  dist.py --self-test                                                      fake rcodesign and fake Apple, no network, no secrets

Every step takes --mode (default dry-run):
  dry-run   no secret is read. A throwaway Developer ID identity (fake_apple.py CA) and API key stand in; signing uses --timestamp-url none;
            notary-submit and staple run inside an empty network namespace (unshare -rn) so they can only fail, or are skipped if it is missing.
  validate  the real secrets are decoded and checked offline; Apple is called read-only (GET only: the app record for --bundle-id, the notary
            submission list). Nothing is signed with them, submitted, uploaded or changed.
  real      the real step. Upload stops at processing: no review submission, TestFlight group, tester or release call exists in this file.

Secrets (environment; a workflow maps its own repository secrets onto these names):
  APPLE_DEVID_P12_BASE64, APPLE_DEVID_P12_PASSWORD   Developer ID Application identity (sign, notarise)
  APPLE_DEVID_INSTALLER_P12_BASE64, APPLE_DEVID_INSTALLER_P12_PASSWORD  Developer ID Installer identity (pkg, release-macos --with-pkg)
  APPLE_DIST_P12_BASE64, APPLE_DIST_P12_PASSWORD     Apple Distribution identity (export)
  APPLE_PROFILES_BASE64                              provisioning profiles for export, base64 each, separated by whitespace or commas
  ASC_KEY_P8_BASE64, ASC_KEY_ID, ASC_ISSUER_ID       App Store Connect API key (notarise, upload, validate)
Secret files are written 0600 under a 0700 directory in --keydir (default $RUNNER_TEMP or the system temp) and removed when the step ends.
Values are never printed; tool output is passed through owner_devid.redact (submission ids, digests) and has the key directory masked.
Exit: 0 ok, 1 step failed, 2 bad use or missing secret.
"""
import argparse, base64, contextlib, glob, hashlib, importlib.util, json, os, plistlib, re, shutil, struct, subprocess, sys, tarfile, tempfile, urllib.request, zipfile, zlib

HERE = os.path.dirname(os.path.realpath(__file__)); SCRIPTS = os.path.dirname(HERE); REPO = os.path.dirname(SCRIPTS)
for d in ("asc-upload", "signing", "gatekeeper", "hfsdmg", "bundle"): sys.path.insert(0, os.path.join(SCRIPTS, d))
sys.path.insert(0, HERE)  # dsstore.py (10.INIX-796)


def _load(name, rel):
    s = importlib.util.spec_from_file_location(name, os.path.join(SCRIPTS, rel)); m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m


MD = _load("macos_dist_run", "macos-dist/run.py")
import ascup as A  # noqa: E402
import owner_upload as U  # noqa: E402
from owner_devid import redact  # noqa: E402
import real_apple as R  # noqa: E402
import suite  # noqa: E402
import fake_apple  # noqa: E402

DEVID = ("APPLE_DEVID_P12_BASE64", "APPLE_DEVID_P12_PASSWORD")
DEVID_INSTALLER = ("APPLE_DEVID_INSTALLER_P12_BASE64", "APPLE_DEVID_INSTALLER_P12_PASSWORD")
DIST = ("APPLE_DIST_P12_BASE64", "APPLE_DIST_P12_PASSWORD")
ASC = ("ASC_KEY_P8_BASE64", "ASC_KEY_ID", "ASC_ISSUER_ID")
PROFILES = "APPLE_PROFILES_BASE64"
NEED = {"devid": DEVID, "devid_installer": DEVID_INSTALLER, "dist": DIST, "asc": ASC, "profiles": (PROFILES,)}
# hfsdmg/run.py's pinned sources (that file runs main() on import, so the pins are repeated; the self-test checks they are equal)
HFS_SRC = {
    "hfsprogs.tar.gz": ("https://deb.debian.org/debian/pool/main/h/hfsprogs/hfsprogs_540.1.linux3.orig.tar.gz", "b01b203a97f9a3bf36a027c13ddfc59292730552e62722d690d33bd5c24f5497"),
    "libdmg-hfsplus.tar.gz": ("https://github.com/planetbeing/libdmg-hfsplus/archive/7ac55ec64c96f7800d9818ce64c79670e7f02b67.tar.gz", "56fbdc48ec110966342f0ecddd6f8f89202f4143ed2a3336e42bbf88f940850c"),
}
NOTARY = "https://appstoreconnect.apple.com/notary/v2"
UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
LEAF = {"devid": ("Developer ID Application:",), "devid_installer": ("Developer ID Installer:",), "dist": ("Apple Distribution:", "iPhone Distribution:", "iOS Distribution:")}
ENV = os.environ  # the self-test swaps this for a dict


class Fail(Exception): pass
class Usage(Exception): pass


def say(step, ok, extra=""): print(f"{step}: {'OK' if ok else 'FAIL'}" + (f" {extra}" if extra else ""), flush=True)


class Keys:
    """0700 directory of 0600 secret files for one step, removed on exit. clean() masks its path in tool output."""
    def __init__(self, base): self.base = base
    def __enter__(self):
        os.makedirs(self.base, exist_ok=True); self.d = tempfile.mkdtemp(prefix="inix747-", dir=self.base); os.chmod(self.d, 0o700); return self
    def __exit__(self, *_): shutil.rmtree(self.d, ignore_errors=True)
    def put(self, name, data):
        p = os.path.join(self.d, name); A.write_private(p, data); return p
    def clean(self, s): return redact(s.replace(self.d, "<keys>"))


def need(names):
    miss = [k for k in names if not ENV.get(k)]
    if miss: raise Usage("missing secret(s) in the environment: " + ", ".join(miss))
    return [ENV[k].strip("\r\n") for k in names]  # gh secret set from a pipe may keep a trailing newline


def b64(name, v):
    try: return base64.b64decode(v.strip(), validate=False)
    except Exception: raise Fail(f"{name} is not base64")


def p12_leaf(p12, pw):
    """PEM of the leaf certificate of a p12 (OpenSSL 3, legacy algorithms tried second). Fail if the password does not open it."""
    for extra in ([], ["-legacy"]):
        r = subprocess.run(["openssl", "pkcs12", "-in", p12, "-passin", "file:" + pw, "-nokeys", "-clcerts"] + extra, capture_output=True, text=True)
        if r.returncode == 0 and "BEGIN CERTIFICATE" in r.stdout: return r.stdout
    raise Fail("the p12 does not open with its password")


def cert_facts(pem):
    r = subprocess.run(["openssl", "x509", "-noout", "-subject", "-enddate", "-nameopt", "RFC2253,sep_multiline"], input=pem, capture_output=True, text=True)
    cn = next((l.split("=", 1)[1] for l in r.stdout.splitlines() if l.strip().startswith("CN=")), "")
    end = next((l.split("=", 1)[1] for l in r.stdout.splitlines() if l.startswith("notAfter=")), "?")
    return cn, end


def identity(keys, kind):
    """(p12 path, password file path) of the real devid/dist identity, written into keys. Checks that it opens and that its leaf is the right type."""
    v64, pw = need(NEED[kind]); p12 = keys.put(kind + ".p12", b64(NEED[kind][0], v64)); pwf = keys.put(kind + ".pw", pw)
    cn, end = cert_facts(p12_leaf(p12, pwf))
    if not cn.startswith(LEAF[kind]): raise Fail(f"{NEED[kind][0]}: the leaf is not a {LEAF[kind][0][:-1]} certificate")
    return p12, pwf, end


def asc_key_json(keys):
    """rcodesign --api-key-file JSON from the ASC_* secrets (owner_notarise.py shape)."""
    p8, kid, iss = need(ASC); pem = b64(ASC[0], p8).decode("ascii", "replace")
    if "PRIVATE KEY" not in pem: raise Fail(f"{ASC[0]} is not a PEM private key")
    p8f = keys.put("asc.p8", pem)
    if subprocess.run(["openssl", "pkey", "-in", p8f, "-noout"], capture_output=True).returncode: raise Fail(f"{ASC[0]} does not parse as a private key")
    if not re.fullmatch(r"[A-Z0-9]{10}", kid): raise Fail(f"{ASC[1]} is not a 10-character key id")
    if not UUID.fullmatch(iss): raise Fail(f"{ASC[2]} is not an issuer UUID")
    der = "".join(l for l in pem.splitlines() if l and not l.startswith("-----"))
    return keys.put("asc.json", json.dumps({"issuer_id": iss, "key_id": kid, "private_key": der})), p8f, kid, iss


def throwaway_identity(keys):
    """Developer ID Application shaped identity from the fake_apple.py CA (never a real one): dict with p12, pw, chain, root, cert."""
    return MD.dev_id(fake_apple.FakeAppleService(os.path.join(keys.d, "ca")), keys.d, "application")


def throwaway_key(keys):
    k = os.path.join(keys.d, "k.ec"); p8 = os.path.join(keys.d, "AuthKey_THROWAWAY1.p8")
    subprocess.run(["openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", k], check=True, capture_output=True)
    subprocess.run(["openssl", "pkcs8", "-topk8", "-nocrypt", "-in", k, "-out", p8], check=True, capture_output=True)
    der = "".join(l for l in open(p8).read().splitlines() if l and not l.startswith("-----"))
    return keys.put("asc.json", json.dumps({"issuer_id": "00000000-0000-0000-0000-000000000000", "key_id": "THROWAWAY1", "private_key": der}))


def offline(argv):
    """argv inside an empty network namespace, or None when unshare -rn is not allowed here."""
    return ["unshare", "-rn"] + argv if subprocess.run(["unshare", "-rn", "true"], capture_output=True).returncode == 0 else None


def run_tool(keys, argv, timeout=3600):
    r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    return r.returncode, [keys.clean(l)[:240] for l in (r.stdout + r.stderr).strip().splitlines()]


# --- read-only App Store Connect access (validate) and the upload client (real) ---

class EnvClient(A.Client):
    """ascup.Client built from the ASC_* environment instead of ~/.secrets. readonly=True refuses every method but GET before it is sent."""
    def __init__(self, keys, readonly, transport=None):
        _, p8f, self.kid, self.iss = asc_key_json(keys); self.keyfile = p8f; self.calls = 0; self.readonly = readonly
        self.transport = transport or R.RealAppleService._http.__get__(self)
    def req(self, method, path, body=None, expect=(200, 201, 204)):
        if self.readonly and method != "GET": raise Fail(f"read-only mode refused {method} {path.split('?')[0]}")
        return super().req(method, path, body, expect)
    def list(self, kind, query=""): return self.req("GET", f"/{kind}?limit=200{query}")[1]["data"]
    def notary_list(self):
        h = {"Authorization": "Bearer " + R.make_jwt(self.keyfile, self.kid, self.iss)}; self.calls += 1
        st, raw = self.transport("GET", NOTARY + "/submissions", h, None)
        if st != 200: raise A.AscError(st, A.apple_errors(raw))
        return len(json.loads(raw).get("data", []))


def app_record(svc, bundle):
    apps = A.find_exact(svc, "apps", "bundleId", bundle)
    if len(apps) != 1: raise Fail(f"{len(apps)} app records have the bundle ID {bundle}; need exactly one")
    return apps[0]["id"]


# --- steps ---

def cmd_secrets(a):
    kinds = [k for k in a.need.split(",") if k]
    bad = [k for k in kinds if k not in NEED]
    if bad: raise Usage("unknown --need: " + ", ".join(bad))
    with Keys(a.keydir) as keys:
        for k in kinds:
            if k in ("devid", "devid_installer", "dist"): _, _, end = identity(keys, k); say("secret " + k, True, f"{LEAF[k][0][:-1]} identity opens, valid until {end}")
            elif k == "asc": asc_key_json(keys); say("secret asc", True, "API key parses; key id and issuer id are well formed")
            else:
                n = profiles(keys, need((PROFILES,))[0]); say("secret profiles", True, f"{n} provisioning profile(s) decode")
    return 0


def profiles(keys, v):
    d = os.path.join(keys.d, "profiles"); os.makedirs(d, mode=0o700, exist_ok=True); n = 0
    for i, part in enumerate(x for x in re.split(r"[\s,]+", v) if x):
        raw = b64(PROFILES, part)
        if b"<plist" not in raw: raise Fail(f"{PROFILES} entry {i + 1} is not a provisioning profile")
        A.write_private(os.path.join(d, f"p{i}.mobileprovision"), raw); n += 1
    return n


def sign_tree(rc, path, p12, pw, chain, timestamp, ents):
    """Nested items deepest first with --exclude ** (8.INIX-297: not on the root), then the root; hardened runtime on code, --for-notarization.
    ents: {relative path: plist}. A dmg is one signature. Returns the argv list (secrets are file paths, never values)."""
    # --for-notarization makes rcodesign refuse a non-Apple certificate and a missing timestamp server, so the throwaway (dry-run) signature leaves it out
    base = [rc, "sign"] + (["--for-notarization"] if timestamp else []) + ["--p12-file", p12, "--p12-password-file", pw] + (["--certificate-der-file", chain] if chain else []) + ([] if timestamp else ["--timestamp-url", "none"])
    if path.endswith(".dmg"): todo = [(base, path)]
    else:
        its = suite.items(path); todo = []
        for rel in sorted(its, key=lambda r: (-r.count("/"), r)):
            argv = base + ["--code-signature-flags", "runtime"] + (["--exclude", "**"] if its[rel] != "bare" and rel else []) + (["-e", ents[rel]] if rel in ents else [])
            todo.append((argv, os.path.join(path, rel)))
    for argv, p in todo:
        r = subprocess.run(argv + [p], capture_output=True, text=True)
        if r.returncode: raise Fail(f"signing {os.path.relpath(p, os.path.dirname(path)) or '.'} failed: {redact((r.stderr.strip().splitlines() or ['?'])[-1])[:200]}")
    return [x[0] for x in todo]


def check_runtime(rc, app):
    for rel, kind in suite.items(app).items():
        exe = suite.adhoc.layout(os.path.join(app, rel))[1] if kind != "bare" else os.path.join(app, rel)
        for d in suite.parse_info(subprocess.run([rc, "print-signature-info", exe], capture_output=True, text=True).stdout):
            if "RUNTIME" not in d["flags"]: raise Fail(f"{rel or '.'}: hardened runtime flag missing")


def do_sign(a, keys, path):
    ents = dict(e.split("=", 1) for e in (a.entitlements or []))
    if a.mode == "dry-run":
        t = throwaway_identity(keys); sign_tree(a.rcodesign, path, t["p12"], t["pw"], t["chain"], False, ents); what = "throwaway Developer ID (fake_apple CA), --timestamp-url none"
    elif a.mode == "validate":
        identity(keys, "devid"); say("sign " + os.path.basename(path), True, "validate: identity checked, nothing signed"); return
    else:
        p12, pw, _ = identity(keys, "devid"); sign_tree(a.rcodesign, path, p12, pw, None, True, ents); what = "Developer ID Application, Apple timestamp"
        if not path.endswith(".dmg"):
            from owner_notarise import check_signed
            check_signed(a.rcodesign, path, keys.d)  # runtime on every slice and a timestamp token on the main executable
    if not path.endswith(".dmg") and a.mode == "dry-run": check_runtime(a.rcodesign, path)
    say("sign " + os.path.basename(path), True, what)


def throwaway_installer_identity(keys):
    """Developer ID Installer shaped identity from the fake_apple.py CA (never a real one)."""
    return MD.dev_id(fake_apple.FakeAppleService(os.path.join(keys.d, "ca-inst")), keys.d, "installer")


def build_pkg(app, out, version=None):
    """Build a deterministic flat component .pkg (productbuild --component App.app /Applications OUT.pkg)."""
    import apple_pkg as AP
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    AP.write(app, out, product=True, version=version, when=pinned_time())
    ok, info = AP.validate_xar(out)
    if not ok:
        raise Fail(f"built .pkg failed XAR validation: {info.get('error', 'unknown')}")
    return info


def do_sign_pkg(a, keys, pkg_path):
    """Validate XAR, sign a flat .pkg with Developer ID Installer, and verify CMS signature in XAR TOC."""
    import apple_pkg as AP
    import owner_notarise as ON
    ok, info = AP.validate_xar(pkg_path)
    if not ok:
        raise Fail(f"refusing non-XAR or corrupt .pkg ({os.path.basename(pkg_path)}): {info.get('error', 'unknown')}")
    if a.mode == "validate":
        identity(keys, "devid_installer")
        say("sign pkg " + os.path.basename(pkg_path), True, "validate: devid_installer identity checked, nothing signed")
        return
    if a.mode == "dry-run":
        t = throwaway_installer_identity(keys)
        argv = [a.rcodesign, "sign", "--p12-file", t["p12"], "--p12-password-file", t["pw"], "--certificate-der-file", t["chain"], "--timestamp-url", "none", pkg_path]
        r = subprocess.run(argv, capture_output=True, text=True)
        if r.returncode:
            raise Fail(f"dry-run pkg signing failed: {redact((r.stderr.strip().splitlines() or ['?'])[-1])[:200]}")
        if not ON.pkg_has_signature(pkg_path):
            raise Fail(f"signing {os.path.basename(pkg_path)} produced an unsigned .pkg (missing CMS signature in XAR TOC)")
        say("sign pkg " + os.path.basename(pkg_path), True, "throwaway Developer ID Installer (fake_apple CA), XAR CMS verified")
        return
    p12, pw, _ = identity(keys, "devid_installer")
    try:
        ON.sign_pkg(a.rcodesign, pkg_path, p12, pw)
    except (ValueError, RuntimeError) as e:
        raise Fail(redact(str(e)))
    say("sign pkg " + os.path.basename(pkg_path), True, "Developer ID Installer, timestamp server default, XAR CMS verified")


def cmd_pkg(a):
    """Build a flat component .pkg, optionally sign with Developer ID Installer, notarise, and staple."""
    import apple_pkg as AP
    import owner_notarise as ON
    app = os.path.abspath(a.app).rstrip("/")
    out = os.path.abspath(a.out)
    if not os.path.isdir(app):
        raise Usage(f"app bundle not found: {app}")
    if a.notarise and not a.sign:
        raise Usage("--notarise requires --sign for .pkg")
    if a.mode == "real" and not a.sign:
        raise Usage("refusing to build unsigned .pkg in real mode; pass --sign")
    with Keys(a.keydir) as keys:
        if a.mode == "validate":
            if a.sign:
                identity(keys, "devid_installer")
            say("pkg " + os.path.basename(out), True, "validate: checks passed; nothing built")
            return 0
        build_pkg(app, out, version=a.version)
        say("pkg " + os.path.basename(out), True, "flat component .pkg built (XAR validated)")
        if a.sign:
            do_sign_pkg(a, keys, out)
        if a.notarise:
            r = do_notarise(a, keys, out, bool(a.staple))
            if not r["ok"]:
                return 1
            if a.mode == "real" and a.staple:
                if not ON.pkg_has_signature(out):
                    raise Fail("post-notarise .pkg lost CMS signature")
        elif a.staple:
            s = do_staple(a, keys, out)
            if not s["ok"]:
                return 1
        ok, info = AP.validate_xar(out)
        if not ok:
            raise Fail(f"final .pkg failed XAR validation: {info.get('error', 'unknown')}")
    return 0


def cmd_sign(a):
    with Keys(a.keydir) as keys: do_sign(a, keys, os.path.abspath(a.path).rstrip("/"))
    return 0


def pinned_time():
    """SOURCE_DATE_EPOCH, or None when it is not set."""
    v = os.environ.get("SOURCE_DATE_EPOCH")
    if not v: return None
    if not re.fullmatch(r"\d{1,10}", v) or not 315532800 <= int(v) < 1 << 31: raise Usage("SOURCE_DATE_EPOCH must be seconds since 1970, from 1980 to 2038")
    return int(v)


def make_zip(app, out):
    """What `ditto -c -k --keepParent APP OUT` writes on a Mac, every byte. All members have one time, SOURCE_DATE_EPOCH or 2026-01-01, so one app gives one file.
    Returns what the layout is: an app that is too big for ditto's gives a zip64 archive."""
    import ditto_zip
    when = pinned_time() or 1767225600; name = os.path.basename(app)
    members = [ditto_zip.Member(name, os.stat(app).st_mode, when, when)] + ditto_zip.scan(app, name + "/", when)
    return ditto_zip.save(out, members) or "ditto -c -k --keepParent"


def cmd_zip(a): layout = make_zip(os.path.abspath(a.app).rstrip("/"), a.out); say("zip " + os.path.basename(a.out), True, layout); return 0


def cmd_unzip(a):
    import safe_extract, static_inputs as SI
    os.makedirs(a.out, exist_ok=True)
    try: app = SI.extract_zip(a.path, a.out)
    except safe_extract.Unsafe as e: say("unzip " + os.path.basename(a.path), False, f"unsafe archive: {e}"); return 1
    say("unzip " + os.path.basename(a.path), app is not None, os.path.basename(app) if app else "no .app in the archive"); return 0 if app else 1


def minimal_macho():
    """Minimal thin arm64 macOS MH_EXECUTE Mach-O with __TEXT (__text) and __LINKEDIT, the least rcodesign 0.29.0 signs cleanly."""
    seg = lambda n, va, fo, fs, sec=b"": struct.pack(
        "<2I16s4Q4I", 0x19, 72 + len(sec), n, va, 0x4000, fo, fs,
        7 if n == b"__TEXT" else 1, 5 if n == b"__TEXT" else 1, len(sec) // 80, 0
    ) + sec
    sec = struct.pack("<16s16s2Q8I", b"__text", b"__TEXT", 0x3000, 4, 0x3000, 2, 0, 0, 0x80000400, 0, 0, 0)
    bv = struct.pack("<6I", 0x32, 24, 1, 14 << 16, 14 << 16, 0)
    body = seg(b"__TEXT", 0, 0, 0x4000, sec) + seg(b"__LINKEDIT", 0x4000, 0x4000, 0x100) + bv
    h = struct.pack("<8I", 0xfeedfacf, 0x0100000C, 0, 2, 3, len(body), 0, 0) + body
    return h + b"\0" * (0x4100 - len(h))


def cmd_fixture_app(a):
    """Create a clean-room minimal macOS .app bundle (Info.plist + minimal arm64 Mach-O) with no committed binaries."""
    if any(ord(c) < 32 or ord(c) == 127 for c in a.out):
        raise Usage("--out must not contain control characters")
    out = os.path.abspath(a.out).rstrip("/")
    if not out.endswith(".app"): raise Usage("--out must end with .app")
    stem = os.path.basename(out)[:-4]
    if not stem or stem in (".", ".."): raise Usage("--out must have a non-empty bundle stem before .app")
    name = stem if a.name is None else a.name
    if not name or not name.strip() or name in (".", "..") or "/" in name or "\\" in name or ".." in name or any(ord(c) < 32 or ord(c) == 127 for c in name):
        raise Usage("--name must be a non-empty single path component without '/', '\\', '..', '.' or control characters")
    if a.bundle_id is None:
        bid = f"dev.inix.{re.sub(r'[^a-z0-9]+', '', name.lower()) or 'fixture'}"
    else:
        bid = a.bundle_id
        if not re.fullmatch(r"\A[A-Za-z0-9][A-Za-z0-9.-]*\Z", bid) or ".." in bid or bid.endswith("."):
            raise Usage("--bundle-id must match [A-Za-z0-9][A-Za-z0-9.-]* without '..', trailing '.' or control characters")
    shutil.rmtree(out, ignore_errors=True)
    macos_dir = os.path.join(out, "Contents", "MacOS")
    os.makedirs(macos_dir, exist_ok=True)
    plist = {
        "CFBundleDevelopmentRegion": "en",
        "CFBundleExecutable": name,
        "CFBundleIdentifier": bid,
        "CFBundleInfoDictionaryVersion": "6.0",
        "CFBundleName": name,
        "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": "1.0",
        "CFBundleVersion": "1",
        "LSMinimumSystemVersion": "14.0",
    }
    with open(os.path.join(out, "Contents", "Info.plist"), "wb") as fh:
        plistlib.dump(plist, fh)
    exe = os.path.join(macos_dir, name)
    with open(exe, "wb") as fh:
        fh.write(minimal_macho())
    os.chmod(exe, 0o755)
    say("fixture-app " + os.path.basename(out), True, f"clean-room arm64 macOS app ({bid})")
    return 0


def cmd_watch_container(a):
    """mo-4zvmmv: watch_container.py. It reads no secret and sends nothing, so --mode changes nothing (as zip and dmg)."""
    import watch_container as W
    try:
        W.check_outputs(a.input, a.out, a.xcarchive, a.ipa, a.stub, a.icon)
        r = W.build(a.input, a.out, stub=a.stub, ios_sdk=a.ios_sdk, clang=a.clang, icon=a.icon, bundle_id=a.bundle_id, watch_bundle_id=a.watch_bundle_id, ios_min=a.ios_min, name=a.name)
        extra = [W.write_archive(r["app"], a.xcarchive, r["archive"])] if a.xcarchive else []
        if a.ipa: extra.append(W.write_ipa(r["app"], a.ipa, r["archive"]))
    except (ValueError, OSError, subprocess.TimeoutExpired) as e: raise Fail(str(e))  # W.Refused is a ValueError
    say("watch-container " + os.path.basename(r["app"]), True, f"unsigned container {r['container_id']} with Watch/ app {r['watch_id']}"
        + "".join(", " + os.path.basename(x) for x in extra) + (f"; stamped the pinned {', '.join(r['filled'])}" if r["filled"] else "")
        + ("" if r["sdk_build"] else "; DTSDKBuild and DTPlatformBuild left out of the container (give --ios-sdk of the stub's SDK)")
        + ("" if r["arm64_32"] else "; warning: the watch app has no arm64_32 slice (App Store processing refused that once, inix-286)"))
    return 0


def cmd_watch_check(a):
    import watch_container as W
    try: res = W.check(a.path, require_signed=a.require_signed)
    except (OSError, ValueError) as e: raise Fail(str(e))
    print("\n".join(W.report(res)))
    bad = sum(s == "FAIL" for _, s, _ in res); skip = sum(s == "SKIP" for _, s, _ in res)
    say("watch-check " + os.path.basename(a.path.rstrip("/")), not bad, f"{len(res)} rules, {bad} failed, {skip} skipped; offline, not Apple's verdict")
    return 1 if bad else 0


def cmd_batch(a):
    """Each non-empty, non-# line of --file is one dist.py step. --mode, --keydir, --rcodesign and --hfs-tools are added when the line has none.
    The words are shlex-split and passed to main(), never to a shell, so a caller's step text cannot run commands."""
    import shlex
    lines = [l.strip() for l in open(a.file, encoding="utf-8") if l.strip() and not l.strip().startswith("#")]
    if not lines: raise Usage("no steps in " + a.file)
    for n, line in enumerate(lines, 1):
        w = shlex.split(line)
        if not w or w[0] not in (*CMDS, "export") or w[0] == "batch": raise Usage(f"line {n}: unknown step {w[0] if w else ''!r}")
        for opt, val in (("--mode", a.mode), ("--keydir", a.keydir), ("--rcodesign", a.rcodesign), ("--hfs-tools", a.hfs_tools if w[0] in ("dmg", "release-macos") else None)):
            if val and opt not in w: w += [opt, val]
        print(f"== step {n}/{len(lines)}: {w[0]} ({w[w.index('--mode') + 1] if '--mode' in w else 'dry-run'})", flush=True)
        try: r = main(w, transport=a.transport, put=a.put, sleep=a.sleep, mkdmg=a.mkdmg)
        except SystemExit as e: r = e.code if isinstance(e.code, int) else 2  # argparse refused the line
        if r: print(f"== stopped at step {n}: exit {r}", flush=True); return r
    print(f"== {len(lines)} step(s) passed", flush=True); return 0


def cmd_hfs_tools(a):
    """newfs_hfs (hfsprogs 540.1.linux3) and libdmg-hfsplus's hfsplus and dmg, from hfsdmg/run.py's pinned sources, with its Apple_HFS label fix (INIX-207)
    and OpenSSL 3 fix. Laid out as macos-dist/run.py hfs_tools() expects. Reuses a finished build."""
    w = os.path.abspath(a.work)
    try: MD.hfs_tools(w); say("hfs-tools", True, "already built"); return 0
    except SystemExit: pass
    dl = os.path.join(w, "dl"); os.makedirs(dl, exist_ok=True); shutil.rmtree(w + "/src", ignore_errors=True); shutil.rmtree(w + "/b", ignore_errors=True)
    for f, (url, want) in HFS_SRC.items():
        p = os.path.join(dl, f)
        if not os.path.exists(p) or MD.sha(p) != want: urllib.request.urlretrieve(url, p)
        if MD.sha(p) != want: raise Fail(f"SHA-256 mismatch for {f}")
        tarfile.open(p).extractall(w + "/src", filter="data")
    hp = glob.glob(w + "/src/diskdev_cmds-*")[0]; ld = glob.glob(w + "/src/libdmg-hfsplus-*")[0]
    def sh(argv, cwd=None):
        r = subprocess.run(argv, cwd=cwd, capture_output=True, text=True)
        if r.returncode: raise Fail(f"{os.path.basename(argv[0])} failed: {(r.stdout + r.stderr)[-800:]}")
    sh(["sed", "-i", r"s/HMAC_CTX\thmacCTX;/HMAC_CTX\t*hmacCTX;/", ld + "/includes/dmg/filevault.h"])
    sh(["sed", "-i", "s/&(info->hmacCTX)/info->hmacCTX/g; s/HMAC_CTX_cleanup(/HMAC_CTX_free(/; s/HMAC_CTX_init(info->hmacCTX)/info->hmacCTX = HMAC_CTX_new()/", ld + "/dmg/filevault.c"])
    c = ld + "/dmg/dmglib.c"; src = open(c).read()
    src = src.replace("HFSX_VOLUME_TYPE);", 'volumeHeader->signature == HFSX_SIGNATURE ? HFSX_VOLUME_TYPE : "Apple_HFS");')
    src = src.replace('"Mac_OS_X (Apple_HFSX : 3)"', '(volumeHeader->signature == HFSX_SIGNATURE ? "Mac_OS_X (Apple_HFSX : 3)" : "Mac_OS_X (Apple_HFS : 3)")')
    open(c, "w").write(src)
    os.makedirs(w + "/shim/sys", exist_ok=True); open(w + "/shim/sys/sysctl.h", "w").close()
    sh(["make", "-f", "Makefile.lnx", "CC=gcc", f"CFLAGS=-O1 -fcommon -w -D_FILE_OFFSET_BITS=64 -DLINUX=1 -I../include -I{w}/shim"], cwd=hp + "/newfs_hfs.tproj")
    sh(["cmake", "-S", ld, "-B", w + "/b", "-DCMAKE_BUILD_TYPE=Release", "-DCMAKE_C_FLAGS=-fcommon -w -O1", "-DCMAKE_POLICY_VERSION_MINIMUM=3.5"])
    sh(["make", "-C", w + "/b", "-j4", "hfsplus", "dmg-bin"])
    MD.hfs_tools(w); say("hfs-tools", True, "newfs_hfs, hfsplus and dmg built from pinned sources"); return 0


def dmg_links(t):
    """Every symlink under the staging tree t as (HFS+ path, target), parents first; each is removed from t. libdmg's `hfsplus addall` follows a
    symlink (a framework's Versions/Current, a dangling link stops it with fopen ENOENT), so links are made afterwards with `hfsplus symlink`
    (kSymLinkFileType 'slnk', creator 'rhap', S_IFLNK, the target in the data fork; TN1150 "Symbolic Links")."""
    links = []
    for r, ds, fs in os.walk(t):
        for n in sorted(ds + fs):
            p = os.path.join(r, n)
            if os.path.islink(p):
                tgt = os.readlink(p)
                if not tgt or len(tgt.encode()) > 1024 or not (p + tgt).isascii(): raise Fail(f"symlink {os.path.relpath(p, t)} -> {tgt!r}: not storable (ASCII, 1 to 1024 bytes)")
                links.append(("/" + os.path.relpath(p, t), tgt))
        ds[:] = [d for d in ds if not os.path.islink(os.path.join(r, d))]
    for p, _ in links: os.unlink(t + p)
    return sorted(links)


def dmg_layout_ids(img, volname, bg):
    """From the raw HFS+ image: (root folder createDate, bg dict for dsstore.layout_records or None). The root folder is the folder with ID 2 (parent 1, the
    volume name); /.background and the background file are found by name. Dates are HFS seconds, as the alias record stores them."""
    import dmg_read, mmap
    try:
        with open(img, "rb") as fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as mm: recs = list(dmg_read.catalog(mm)[1])  # our own image, small
    except (dmg_read.Unsupported, struct.error, IndexError, ValueError) as e: raise Fail(f"the image catalog is not readable: {type(e).__name__}: {str(e)[:120]}")
    k = lambda r: struct.unpack_from(">h", r, 0)[0]
    root = [r for p, n, r in recs if p == 1 and k(r) == 1 and struct.unpack_from(">I", r, 8)[0] == 2]
    if len(root) != 1: raise Fail("no root folder record in the image")
    rd = struct.unpack_from(">I", root[0], 12)[0]
    if not bg: return rd, None
    fold = [r for p, n, r in recs if p == 2 and n == ".background" and k(r) == 1]; fcnid = struct.unpack_from(">I", fold[0], 8)[0] if fold else None
    fil = [r for p, n, r in recs if p == fcnid and n == bg and k(r) == 2]
    if not fold or not fil: raise Fail("/.background/" + bg + " is not in the image")
    return rd, {"name": bg, "cnid": struct.unpack_from(">I", fil[0], 8)[0], "date": struct.unpack_from(">I", fil[0], 12)[0], "folder_cnid": fcnid}


def set_hfs_root_custom_icon(img):
    """Set kHasCustomIcon (0x0400) in the HFS+ root folder record's FolderInfo.finderFlags (offset 56 of HFSPlusCatalogFolder)."""
    import mmap
    with open(img, "r+b") as fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_WRITE) as mm:
        if mm[1024:1026] not in (b"H+", b"HX"): raise Fail("not an HFS+ volume")
        block = struct.unpack_from(">I", mm, 1024 + 40)[0]
        fork = mm[1024 + 272:1024 + 352]
        cat_size, _clump, total_blocks = struct.unpack_from(">QII", fork, 0)
        extents = [struct.unpack_from(">II", fork, 16 + 8 * i) for i in range(8)]
        if sum(n for _, n in extents) < total_blocks: raise Fail("catalog fork continues in the extents overflow file")
        def cat_to_vol(cat_off, length):
            cur = 0
            for start, n in extents:
                span = n * block
                if cat_off < cur + span:
                    if cat_off + length > cur + span: raise Fail("catalog record straddles an extent boundary")
                    return start * block + (cat_off - cur)
                cur += span
            raise Fail("catalog offset outside extents")
        cat = bytearray()
        for start, n in extents:
            if n: cat += mm[start * block:(start + n) * block]
        cat = bytes(cat[:cat_size])
        first, node_size = struct.unpack_from(">I", cat, 14 + 10)[0], struct.unpack_from(">H", cat, 14 + 18)[0]
        n, seen, found = first, set(), []
        while n and n not in seen:
            seen.add(n); nd_off = n * node_size; nd = cat[nd_off:nd_off + node_size]
            if nd[8] != 0xFF: raise Fail("catalog leaf chain reaches a non-leaf node")
            for i in range(struct.unpack_from(">H", nd, 10)[0]):
                o = struct.unpack_from(">H", nd, node_size - 2 * (i + 1))[0]
                klen = struct.unpack_from(">H", nd, o)[0]
                parent = struct.unpack_from(">I", nd, o + 2)[0]
                d = o + 2 + klen; d += d & 1
                if parent == 1 and struct.unpack_from(">h", nd, d)[0] == 1 and struct.unpack_from(">I", nd, d + 8)[0] == 2:
                    found.append(nd_off + d + 56)
            n = struct.unpack_from(">I", nd, 0)[0]
        if len(found) != 1: raise Fail("no unique root folder record in the image")
        voff = cat_to_vol(found[0], 2)
        flags = struct.unpack_from(">H", mm, voff)[0] | 0x0400
        struct.pack_into(">H", mm, voff, flags)
        mm.flush()


def add_sorted(run, hfsplus, img, t):
    """`hfsplus addall` of the tree T, with the names of each directory sorted: addall takes them in the order of the build host's file system, and node IDs and blocks follow
    that order. One process per name (about 5 ms), so only reproducible images use it."""
    for r, ds, fs in os.walk(t):
        ds.sort(); up = "" if r == t else "/" + os.path.relpath(r, t)
        for n in ds: run([hfsplus, img, "mkdir", f"{up}/{n}"])
        for n in sorted(fs): run([hfsplus, img, "add", os.path.join(r, n), f"{up}/{n}"])


def pin_volume(img, when):
    """Make the raw HFS+ image a function of its content: every date that is set becomes WHEN, the free space of the catalog nodes becomes zero (hfsplus leaves old records there
    when it splits a node), and the volume ID, which newfs_hfs makes from the clock and the load of the build host, becomes a hash of the volume (TN1150: volume header at 1024
    and its copy 1024 before the end, catalog records)."""
    import dmg_read, mmap
    date = struct.pack(">I", when + 2082844800)
    with open(img, "r+b") as fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_WRITE) as mm:
        cat = dmg_read.catalog(mm)[1]; place = lambda o: next(pos + o - at for at, pos, n in cat.runs if at <= o < at + n); spots = []
        for off, n, _parent, _name, rec in cat.walk():  # folder and file records both hold create, content, attribute, access and backup date at 12
            spots += [[place(off + n - len(rec) + 12 + 4 * i + k) for k in range(4)] for i in range(5) if any(rec[12 + 4 * i:16 + 4 * i])]
        heads = [h for h in (1024, len(mm) - 1024) if mm[h:h + 2] in (b"H+", b"HX")]
        spots += [range(h + o, h + o + 4) for h in heads for o in (16, 20, 24, 28) if any(mm[h + o:h + o + 4])]
        for s in spots:
            for p, b in zip(s, date): mm[p] = b
        for at in range(0, cat.size - cat.node + 1, cat.node):
            nd = cat.read(at, cat.node); count = struct.unpack_from(">H", nd, 10)[0]; end = cat.node - 2 * (count + 1)
            if nd[8] in (0, 0xFF) and count:  # an index or a leaf node
                for p in range(struct.unpack_from(">H", nd, end)[0], end):
                    if nd[p]: mm[place(at + p)] = 0
        for h in heads: mm[h + 104:h + 112] = bytes(8)
        volume_id = hashlib.sha256(mm).digest()[:8]
        for h in heads: mm[h + 104:h + 112] = volume_id
        mm.flush()


def build_dmg(app, dm, tools, volname, applications_link=False, layout=None, volume_icon=None):
    """macos-dist/run.py build_dmg with the volume name as a parameter: pure HFS+ (H+, Apple_HFS label), exec bits restored, symlinks kept as
    symlinks, UDIF zlib. applications_link adds the drag-install link /Applications -> /Applications at the volume root (10.INIX-756).
    layout (layout_from) adds /.DS_Store with the Finder window, view, background (/.background/NAME) and icon positions (10.INIX-796); it implies the link.
    volume_icon adds /.VolumeIcon.icns and sets kHasCustomIcon (0x0400) on the HFS+ root folder.
    With SOURCE_DATE_EPOCH the image depends on the arguments only: sorted names, that time for every date, a volume ID from the content (mo-hoxru0)."""
    import dsstore
    newfs, hfsplus, dmg = MD.hfs_tools(tools); when = pinned_time(); w = tempfile.mkdtemp(prefix="inix747-dmg-"); applications_link = applications_link or bool(layout)
    try:
        t = w + "/tree"; os.makedirs(t); shutil.copytree(app, os.path.join(t, os.path.basename(app)), symlinks=True); img = w + "/v.hfs"; bgn = None
        if applications_link and os.path.lexists(t + "/Applications"): raise Fail("/Applications is already in the image")
        if volume_icon:
            if os.path.lexists(t + "/.VolumeIcon.icns"): raise Fail("the app tree already has .VolumeIcon.icns at the volume root")
            shutil.copyfile(volume_icon, os.path.join(t, ".VolumeIcon.icns"))
        if layout:
            if os.path.lexists(t + "/.background") or os.path.lexists(t + "/.DS_Store"): raise Fail("the app tree already has .background or .DS_Store at the volume root")
            if layout.get("background"):
                os.makedirs(t + "/.background")
                if layout.get("background_2x"):
                    import retina_tiff
                    bgn = os.path.splitext(os.path.basename(layout["background"]))[0] + ".tiff"
                    try: tiff_bytes = retina_tiff.combine_pngs(layout["background"], layout["background_2x"])
                    except ValueError as e: raise Fail(f"retina background TIFF failed: {e}")
                    with open(os.path.join(t, ".background", bgn), "wb") as fh: fh.write(tiff_bytes)
                else:
                    bgn = os.path.basename(layout["background"])
                    shutil.copyfile(layout["background"], os.path.join(t, ".background", bgn))
        links = dmg_links(t) + ([("/Applications", "/Applications")] if applications_link else [])
        size_mib = 8 + 2 * (sum(os.path.getsize(os.path.join(r, n)) for r, _, fs in os.walk(t) for n in fs) >> 20)
        with open(img, "wb") as fh: fh.truncate(size_mib << 20)
        run = lambda argv, **kw: subprocess.run(argv, capture_output=True, text=True, check=True, **kw)
        run([newfs, "-v", volname, img], env=dict(os.environ, TZ="UTC"))  # TZ: the volume header's local createDate is then GMT, as the folder's
        if when is None: run([hfsplus, img, "addall", t, "/"])
        else: add_sorted(run, hfsplus, img, t)
        for r, ds, fs in os.walk(t):
            ds.sort()
            for n in sorted(fs):
                if os.lstat(os.path.join(r, n)).st_mode & 0o100: run([hfsplus, img, "chmod", "755", "/" + os.path.relpath(os.path.join(r, n), t)])
        for p, tgt in links:
            run([hfsplus, img, "symlink", p, tgt])
        ls = {}
        for d in sorted({os.path.dirname(p) for p, _ in links}):
            ls[d] = run([hfsplus, img, "ls", d]).stdout
        for p, tgt in links:  # `hfsplus symlink` prints nothing and exits 0 on failure: read every link back
            if not any(l.split()[-1:] == [os.path.basename(p)] and l.startswith("120") for l in ls[os.path.dirname(p)].splitlines()): raise Fail(f"symlink {p} not in the image")
        if when is not None: pin_volume(img, when)  # now, because .DS_Store holds dates of the volume
        if layout:
            rd, bg = dmg_layout_ids(img, volname, bgn); ds = w + "/ds_store"
            with open(ds, "wb") as fh: fh.write(dsstore.write(dsstore.layout_records(volname, rd, os.path.basename(app), layout, bg)))
            run([hfsplus, img, "add", ds, "/.DS_Store"])
            if not any(l.split()[-1:] == [".DS_Store"] for l in run([hfsplus, img, "ls", "/"]).stdout.splitlines()): raise Fail(".DS_Store not in the image")
        if volume_icon:
            if not any(l.split()[-1:] == [".VolumeIcon.icns"] for l in run([hfsplus, img, "ls", "/"]).stdout.splitlines()): raise Fail(".VolumeIcon.icns not in the image")
            set_hfs_root_custom_icon(img)
        if when is not None: pin_volume(img, when)
        run([dmg, "build", img, dm])
    except subprocess.CalledProcessError as e: raise Fail(f"{os.path.basename(e.cmd[0])} failed: {(e.stdout + e.stderr)[-400:]}")
    finally: shutil.rmtree(w, ignore_errors=True)


# --- Finder layout options (10.INIX-796) ---

def _pair(v, sep, what, minimum):
    m = re.fullmatch(r"\s*(-?\d+)\s*" + sep + r"\s*(-?\d+)\s*", v) if isinstance(v, str) else None
    if not m or min(int(m[1]), int(m[2])) < minimum: raise Usage(f"{what}: need two whole numbers like " + ("660x400" if sep == "x" else "180,170"))
    return int(m[1]), int(m[2])


def layout_from(a):
    """The Finder layout dict of the layout options (--tauri-conf, --background, --background-2x, --window-size, ...) or None when none is given.
    Command-line values win over the conf; Tauri's and create-dmg's defaults fill the rest. background is an absolute path."""
    given = [getattr(a, k, None) for k in ("tauri_conf", "background", "background_2x", "window_size", "window_position", "app_position", "applications_position", "icon_size")]
    if all(g is None for g in given): return None
    c, bgp = {}, None
    if a.tauri_conf:
        try: conf = json.load(open(a.tauri_conf, encoding="utf-8")); c = conf["bundle"]["macOS"]["dmg"]
        except (OSError, ValueError, KeyError, TypeError) as e: raise Usage(f"--tauri-conf {a.tauri_conf}: no bundle.macOS.dmg section ({type(e).__name__})")
        if not isinstance(c, dict): raise Usage("--tauri-conf: bundle.macOS.dmg is not an object")
        if c.get("background"): bgp = os.path.join(os.path.dirname(os.path.abspath(a.tauri_conf)), c["background"])
    def xy(key, opt, dflt, sep, f1, f2, what, minimum):
        v = getattr(a, opt)
        if v is not None: return _pair(v, sep, what, minimum)
        if key in c:
            try: return int(c[key][f1]), int(c[key][f2])
            except (KeyError, TypeError, ValueError): raise Usage(f"--tauri-conf: bundle.macOS.dmg.{key} needs {f1} and {f2}")
        return dflt
    bgp = os.path.abspath(a.background) if a.background else bgp
    if bgp and not os.path.isfile(bgp): raise Usage(f"background image not found: {bgp}")
    if bgp and len(os.path.basename(bgp).encode()) > 63: raise Usage("background file name is longer than 63 bytes")
    bg2p = os.path.abspath(a.background_2x) if getattr(a, "background_2x", None) else None
    if bg2p:
        if not bgp: raise Usage("--background-2x requires --background (or bundle.macOS.dmg.background in --tauri-conf)")
        if not os.path.isfile(bg2p): raise Usage(f"2x background image not found: {bg2p}")
        if len((os.path.splitext(os.path.basename(bgp))[0] + ".tiff").encode()) > 63: raise Usage("background TIFF file name is longer than 63 bytes")
    if a.icon_size is not None and a.icon_size < 1: raise Usage("--icon-size: need a number of 1 or more")
    lay = {"background": bgp, "window": xy("windowSize", "window_size", (660, 400), "x", "width", "height", "--window-size", 1),
           "window_pos": xy("windowPosition", "window_position", (10, 60), ",", "x", "y", "--window-position", -(1 << 15)),
           "app": xy("appPosition", "app_position", (180, 170), ",", "x", "y", "--app-position", 0),
           "applications": xy("applicationFolderPosition", "applications_position", (480, 170), ",", "x", "y", "--applications-position", 0),
           "icon_size": a.icon_size or 128, "text_size": 16}
    if bg2p: lay["background_2x"] = bg2p
    if min(lay["window"]) < 1 or min(lay["app"] + lay["applications"]) < 0: raise Usage("window size must be 1 or more and icon positions 0 or more")
    return lay


def volume_icon_from(a):
    p = getattr(a, "volume_icon", None)
    if not p: return None
    p = os.path.abspath(p)
    if not os.path.isfile(p): raise Usage(f"volume icon not found: {p}")
    return p


def cmd_dmg(a):
    lay = layout_from(a); vicon = volume_icon_from(a)
    build_dmg(os.path.abspath(a.app).rstrip("/"), a.out, os.path.abspath(a.hfs_tools), a.volname or os.path.splitext(os.path.basename(a.app.rstrip("/")))[0],
              a.applications_link or bool(lay), lay, volume_icon=vicon)
    extra = (f", Finder layout {lay['window'][0]}x{lay['window'][1]}" if lay else "") + (", volume icon" if vicon else "")
    say("dmg " + os.path.basename(a.out), True, "pure HFS+ UDIF" + extra); return 0


def summarise(text):
    try: j = json.loads(text[text.index("{"):])
    except ValueError: return {"status": "unreadable log"}
    return {"status": j.get("status"), "summary": redact(str(j.get("statusSummary", "")))[:200], "issues": [{k: redact(str(i.get(k, "")))[:300] for k in ("severity", "path", "message")} for i in (j.get("issues") or [])][:20]}


def do_notarise(a, keys, path, staple):
    """Result dict: file, mode, status (Accepted, Invalid, ..., or dry-run/validate outcomes) and ok."""
    res = {"file": os.path.basename(path), "mode": a.mode}
    if a.mode == "validate":
        n = EnvClient(keys, True, a.transport).notary_list(); res.update(status="credentials accepted", ok=True, note=f"read-only GET /notary/v2/submissions: HTTP 200, {n} listed")
    elif a.mode == "dry-run":
        argv = offline([a.rcodesign, "notary-submit", "--api-key-file", throwaway_key(keys), "--wait"] + (["--staple"] if staple else []) + [path])
        if argv is None: res.update(status="not submitted", ok=True, note="dry-run: unshare -rn unavailable, notary-submit not started")
        else:
            rc, tail = run_tool(keys, argv, 300); res.update(status="not submitted", ok=rc != 0, exit=rc, tail=tail[-2:], note="dry-run: throwaway key, empty network namespace, fails as it must")
    else:
        key = asc_key_json(keys)[0]
        r = subprocess.run([a.rcodesign, "notary-submit", "--api-key-file", key, "--wait", "--max-wait-seconds", str(a.max_wait)] + (["--staple"] if staple else []) + [path],
                           capture_output=True, text=True, timeout=a.max_wait + 300)
        raw = r.stdout + r.stderr; ids = UUID.findall(raw); rc = r.returncode
        res.update(exit=rc, tail=[keys.clean(l)[:240] for l in raw.strip().splitlines()[-4:]], status="submitted" if ids else "not submitted")
        if ids:
            lg = subprocess.run([a.rcodesign, "notary-log", "--api-key-file", key, ids[0]], capture_output=True, text=True, timeout=300)
            res.update(summarise(lg.stdout)); res["log_exit"] = lg.returncode
        res["ok"] = rc == 0 and res.get("status") == "Accepted"
    say(f"notarise {res['file']}", res["ok"], f"{res['status']}" + (f" ({res['note']})" if res.get("note") else "") + (f" {res.get('summary')}" if res.get("summary") else "")
        + "".join(f"\n  issue {i['severity']}: {i['path']}: {i['message']}" for i in res.get("issues", [])))
    return res


def cmd_notarise(a):
    with Keys(a.keydir) as keys: r = do_notarise(a, keys, os.path.abspath(a.path), a.staple)
    return 0 if r["ok"] else 1


def do_staple(a, keys, path):
    if a.mode == "validate": say("staple " + os.path.basename(path), True, "validate: nothing to check offline"); return {"ok": True}
    argv = [a.rcodesign, "staple", path]
    if a.mode == "dry-run":
        argv = offline(argv)
        if argv is None: say("staple " + os.path.basename(path), True, "dry-run: unshare -rn unavailable, not started"); return {"ok": True, "status": "not started"}
    rc, tail = run_tool(keys, argv, 600); ok = (rc == 0) == (a.mode == "real")
    say("staple " + os.path.basename(path), ok, ("ticket stapled" if rc == 0 else "no ticket") + (" (dry-run: offline, fails as it must)" if a.mode == "dry-run" else "") + ("" if ok else "\n  " + "\n  ".join(tail[-3:])))
    return {"ok": ok, "exit": rc, "tail": tail[-3:]}


def cmd_staple(a):
    with Keys(a.keydir) as keys: return 0 if do_staple(a, keys, os.path.abspath(a.path).rstrip("/"))["ok"] else 1


def udif_verify(path):
    """hdiutil verify on Linux: every blkx table decodes (udif_info.image) and its CRC32 matches, and the data fork CRC32 in the koly trailer matches.
    A checksum of type 0 (none) is not checked. Returns a short description; raises on a mismatch."""
    import struct, zlib, udif_info
    with open(path, "rb") as f:
        f.seek(-512, 2); k = f.read(512)
        if k[:4] != b"koly": raise Fail("no koly trailer")
        dfo, dfl = struct.unpack(">QQ", k[24:40]); ct, cb = struct.unpack(">II", k[80:88])
        n_ck = 0
        if ct == 2:
            f.seek(dfo); crc = 0; left = dfl
            while left:
                b = f.read(min(left, 1 << 20)); crc = zlib.crc32(b, crc); left -= len(b)
                if not b: raise Fail(f"the file ends {left} bytes before the end of its data fork")
            if crc != struct.unpack(">I", k[88:92])[0]: raise Fail("data fork checksum differs")
            n_ck += 1
        im = udif_info.image(path); tables = im.tables
        for i, b in enumerate(tables):
            d = b["Data"]; data = im.part(i); t, _bits = struct.unpack(">II", d[64:72]); want = struct.unpack(">I", d[72:76])[0]
            if t == 2 and want:  # Apple_Free carries 0, in Mac-accepted images too (inix-591, inix-730)
                if data.crc() != want: raise Fail(f"blkx {b.get('Name')!r} checksum differs")
                n_ck += 1
        mt = struct.unpack(">I", k[352:356])[0]
        if mt == 2:  # master checksum: CRC32 of the blkx checksums in order
            if zlib.crc32(b"".join(b["Data"][72:76] for b in tables)) != struct.unpack(">I", k[360:364])[0]: raise Fail("master checksum differs")
            n_ck += 1
    return f"pass ({len(tables)} blkx decoded, {n_ck} CRC32 checked)"


def dmg_root_links(path):
    """The symlinks at the root of a dmg's HFS+ volume as {name: target}, read as attach726.py attaches it (dmg_read.extract_volume)."""
    import dmg_read
    w = tempfile.mkdtemp(prefix="inix747-l-")
    try:
        dmg_read.extract_apps(path, w)
        return {n: os.readlink(os.path.join(w, n)) for n in sorted(os.listdir(w)) if os.path.islink(os.path.join(w, n))}
    finally: shutil.rmtree(w, ignore_errors=True)


def layout_checks(path, layout):
    """10.INIX-796: the Finder layout of a dmg as named checks, each "pass" or "fail: ...". The volume is extracted as attach726.py attaches it (.DS_Store and
    .background are written), then /.DS_Store is decoded and compared with layout (layout_from)."""
    import dmg_read, dsstore, safe_extract
    w = tempfile.mkdtemp(prefix="inix796-v-"); res = {}; st = {}
    def need(code, name="."):
        if (name, code) not in st["recs"]: raise Fail(f"no {code.decode()} record for {name}")
        return st["recs"][(name, code)]
    def load():
        vol = dmg_read.hfs_partition(path); dmg_read.extract_volume(vol, w); st["cat"] = dmg_read.catalog(vol)[1]
        st["recs"] = {(n, c): v for n, c, _t, v in dsstore.read(safe_extract.read_file(w, ".DS_Store"))}
    def window():
        b = plistlib.loads(need(b"bwsp")); x, y = layout["window_pos"]; want = "{{%d, %d}, {%d, %d}}" % (x, y, *layout["window"])
        if b.get("WindowBounds") != want: raise Fail(f"WindowBounds {b.get('WindowBounds')!r}, want {want!r}")
        for k in ("ShowToolbar", "ShowStatusBar", "ShowSidebar"):
            if b.get(k) is not False: raise Fail(f"{k} is {b.get(k)!r}")
    def view():
        if need(b"vstl") != b"icnv": raise Fail(f"vstl {need(b'vstl')!r}")
        v = plistlib.loads(need(b"icvp"))
        if v.get("arrangeBy") != "none" or v.get("iconSize") != layout["icon_size"]: raise Fail(f"arrangeBy {v.get('arrangeBy')!r}, iconSize {v.get('iconSize')!r}, want none and {layout['icon_size']}")
    def background():
        v = plistlib.loads(need(b"icvp")); bg = layout.get("background"); bg2 = layout.get("background_2x")
        if not bg:
            if v.get("backgroundType") != 0: raise Fail(f"backgroundType {v.get('backgroundType')!r}, want 0")
            return
        if v.get("backgroundType") != 2: raise Fail(f"backgroundType {v.get('backgroundType')!r}, want 2")
        n = (os.path.splitext(os.path.basename(bg))[0] + ".tiff") if bg2 else os.path.basename(bg)
        al = dsstore.parse_alias(v["backgroundImageAlias"]); cat = st["cat"]
        root = [(r, nm) for p, nm, r in cat if p == 1 and struct.unpack_from(">h", r, 0)[0] == 1 and struct.unpack_from(">I", r, 8)[0] == 2]
        fold = [r for p, nm, r in cat if p == 2 and nm == ".background" and struct.unpack_from(">h", r, 0)[0] == 1]
        fcnid = struct.unpack_from(">I", fold[0], 8)[0] if fold else None; fil = [r for p, nm, r in cat if p == fcnid and nm == n and struct.unpack_from(">h", r, 0)[0] == 2]
        if len(root) != 1 or not fold or not fil: raise Fail("root folder, /.background or the background file is not in the image")
        want = {"name": n, "folder": ".background", "volname": root[0][1], "vol_date": struct.unpack_from(">I", root[0][0], 12)[0], "cnid": struct.unpack_from(">I", fil[0], 8)[0],
                "folder_cnid": fcnid, "posix_path": "/.background/" + n}
        bad = [f"{k} {al[k]!r} not {v2!r}" for k, v2 in want.items() if al[k] != v2]
        if bad: raise Fail("alias: " + "; ".join(bad))
        raw = safe_extract.read_file(w, os.path.join(".background", n))
        if bg2:
            import retina_tiff
            pages = retina_tiff.parse_tiff(raw)
            if len(pages) != 2: raise Fail(f"retina background TIFF has {len(pages)} page(s), want 2")
            for idx, dpi in ((0, (72, 1)), (1, (144, 1))):
                pg = pages[idx]
                if pg.get(retina_tiff.TAG_X_RESOLUTION) != dpi or pg.get(retina_tiff.TAG_Y_RESOLUTION) != dpi or pg.get(retina_tiff.TAG_RESOLUTION_UNIT) != 2:
                    raise Fail(f"retina background TIFF page {idx} resolution tags do not match {dpi[0]} DPI")
            if raw != retina_tiff.combine_pngs(bg, bg2): raise Fail("the retina background TIFF in the image differs from the combined sources")
        elif hashlib.sha256(raw).hexdigest() != hashlib.sha256(open(bg, "rb").read()).hexdigest():
            raise Fail("the background file in the image differs from the source")
    def icons():
        apps = [n for n in sorted(os.listdir(w)) if n.endswith(".app") and os.path.isdir(os.path.join(w, n)) and not os.path.islink(os.path.join(w, n))]
        if len(apps) != 1: raise Fail(f"{len(apps)} top-level .app folders, want 1")
        for nm, want in ((apps[0], layout["app"]), ("Applications", layout["applications"])):
            b = need(b"Iloc", nm); got = struct.unpack_from(">II", b, 0) if len(b) == 16 else None
            if got != tuple(want): raise Fail(f"{nm} Iloc {got}, want {tuple(want)}")
        if not os.path.islink(os.path.join(w, "Applications")) or os.readlink(os.path.join(w, "Applications")) != "/Applications": raise Fail("no /Applications -> /Applications link")
    try:
        for name, fn in (("ds_store", load), ("window", window), ("view", view), ("background", background), ("icons", icons)):
            try:
                if name != "ds_store" and res["ds_store"] != "pass": raise Fail("no readable .DS_Store")
                fn(); res[name] = "pass"
            except Exception as e: res[name] = f"fail: {type(e).__name__}: {str(e)[:160]}"
    finally: shutil.rmtree(w, ignore_errors=True)
    return res


def volume_icon_check(path, icon_path):
    """Verify /.VolumeIcon.icns matches icon_path byte-for-byte and the HFS+ root folder has kHasCustomIcon (0x0400)."""
    import dmg_read
    vol = dmg_read.hfs_partition(path); block, cat = dmg_read.catalog(vol)
    k = lambda r: struct.unpack_from(">h", r, 0)[0]
    root = [r for p, _nm, r in cat if p == 1 and k(r) == 1 and struct.unpack_from(">I", r, 8)[0] == 2]
    if len(root) != 1: raise Fail("no root folder record in the image")
    flags = struct.unpack_from(">H", root[0], 56)[0]
    if not (flags & 0x0400): raise Fail(f"root folder finderFlags {flags:#06x} missing kHasCustomIcon (0x0400)")
    fil = [r for p, nm, r in cat if p == 2 and nm == ".VolumeIcon.icns" and k(r) == 2]
    if not fil: raise Fail("/.VolumeIcon.icns is not in the image")
    got = dmg_read.fork_bytes(vol, block, fil[0][88:168])
    want = open(icon_path, "rb").read()
    if got != want: raise Fail("/.VolumeIcon.icns differs from the source icon")
    return "pass"


def do_verify(rc, path, expect, links=(), layout=None, volume_icon=None):
    """codesign --verify (rcodesign verify on every Mach-O), hdiutil verify (UDIF decode, dmg) and spctl/stapler (static_inputs verdict).
    links (dmg): NAME=TARGET symlinks the volume root must hold, e.g. Applications=/Applications (10.INIX-756).
    layout (dmg, layout_from): the .DS_Store holds that Finder window, view, background and icon positions (10.INIX-796).
    volume_icon (dmg): /.VolumeIcon.icns matches byte-for-byte and root folder has kHasCustomIcon."""
    import static_inputs as SI
    out = {"artefact": os.path.basename(path)}; ok = True
    if links and not path.endswith(".dmg"): raise Usage("--link is for a dmg")
    if layout and not path.endswith(".dmg"): raise Usage("the layout options are for a dmg")
    if volume_icon and not path.endswith(".dmg"): raise Usage("--volume-icon is for a dmg")
    if path.endswith(".pkg"):
        import apple_pkg as AP
        xok, xinfo = AP.validate_xar(path)
        has_sig = bool(xinfo.get("has_signature")) if xok else False
        out["xar_verify"] = "pass" if xok else f"fail: {xinfo.get('error', 'invalid xar')}"
        out["pkg_signed"] = has_sig
        if not xok:
            ok = False
        if expect == "pass" and not has_sig:
            ok = False
    elif path.endswith(".dmg"):
        try: out["hdiutil_verify"] = udif_verify(path)
        except Exception as e: out["hdiutil_verify"] = f"fail: {type(e).__name__}: {str(e)[:120]}"; ok = False
        if links:
            try: have = dmg_root_links(path)
            except Exception as e: have = {}; out["links_error"] = f"{type(e).__name__}: {str(e)[:120]}"
            want = dict(l.split("=", 1) for l in links); out["links"] = {n: have.get(n) for n in want}
            if any(have.get(n) != t for n, t in want.items()): ok = False
        if layout:
            out["layout"] = layout_checks(path, layout); ok &= all(v == "pass" for v in out["layout"].values())
        if volume_icon:
            try: out["volume_icon"] = volume_icon_check(path, volume_icon)
            except Exception as e: out["volume_icon"] = f"fail: {type(e).__name__}: {str(e)[:160]}"; ok = False
    else:
        w = tempfile.mkdtemp(prefix="inix747-v-")
        try:
            app = path
            if path.endswith(".zip"):
                app = SI.extract_zip(path, w)
                if app is None: raise Fail("no .app in the zip")
            bad = []
            for rel, kind in suite.items(app).items():
                exe = suite.adhoc.layout(os.path.join(app, rel))[1] if kind != "bare" else os.path.join(app, rel)
                r = subprocess.run([rc, "verify", exe], capture_output=True, text=True)
                if r.returncode: bad.append(rel or ".")
            out["codesign_verify"] = "pass" if not bad else "fail: " + ", ".join(bad); ok &= not bad
        finally: shutil.rmtree(w, ignore_errors=True)
    j = SI.check(path).json(); out["spctl_assess"] = j["verdict"] + (f", source={j['source']}" if j.get("source") else ""); out["reasons"] = j["reasons"][:6]
    if expect == "pass" and j["verdict"] != "pass": ok = False
    lk = "".join(f" link {n}->{t or 'missing'}" for n, t in out.get("links", {}).items())
    if "layout" in out: bad = [k for k, v in out["layout"].items() if v != "pass"]; lk += " layout=" + (f"fail({','.join(bad)})" if bad else "pass")
    if "volume_icon" in out: lk += " volume_icon=" + ("pass" if out["volume_icon"] == "pass" else "fail")
    say("verify " + out["artefact"], ok, f"codesign={out.get('codesign_verify', '-')} hdiutil={out.get('hdiutil_verify', '-')} spctl={out['spctl_assess']}{lk}" + "".join("\n  " + x for x in out["reasons"])
        + "".join(f"\n  layout {k}: {v}" for k, v in out.get("layout", {}).items() if v != "pass")
        + (f"\n  volume_icon: {out['volume_icon']}" if "volume_icon" in out and out["volume_icon"] != "pass" else ""))
    out["ok"] = ok; return out


def cmd_verify(a):
    if any("=" not in l for l in a.link or ()): raise Usage("--link takes NAME=TARGET")
    return 0 if do_verify(a.rcodesign, os.path.abspath(a.path).rstrip("/"), a.expect, a.link or (), layout_from(a), volume_icon_from(a))["ok"] else 1


def cmd_export(a, rest):
    """export_archive.py with --identity and --profiles from the APPLE_DIST_* and APPLE_PROFILES_BASE64 secrets. dry-run/validate: secrets checked
    (validate) or not read (dry-run) and the export_archive.py argv shape printed; real: the export runs and its exit code is returned."""
    tool = [sys.executable, "-I", os.path.join(SCRIPTS, "bundle", "export_archive.py")] + rest + (["--rcodesign", a.rcodesign] if a.rcodesign else [])
    with Keys(a.keydir) as keys:
        if a.mode == "dry-run": say("export", True, "dry-run: would run export_archive.py " + " ".join(x for x in rest if x.startswith("-")) + " --identity <p12>=<pw> --profiles <dir>"); return 0
        p12, pw, end = identity(keys, "dist"); n = profiles(keys, need((PROFILES,))[0])
        if a.mode == "validate": say("export", True, f"validate: distribution identity (until {end}) and {n} profile(s) decode; nothing exported"); return 0
        rc, tail = run_tool(keys, tool + ["--identity", f"{p12}={pw}", "--profiles", os.path.join(keys.d, "profiles")])
        print("\n".join(tail[-12:])); say("export", rc == 0, f"export_archive.py exit {rc}"); return 0 if rc == 0 else 1


def cmd_upload(a):
    """manifest.json: [{platform, file, version, build}] (asc-upload/build_artefacts.py shape). validate: GET the one app record and check the files;
    real: owner_upload.upload_one per artefact (reuses an existing upload of the same version, build and platform), stops at processing."""
    out = os.path.abspath(a.manifest); arts = json.load(open(os.path.join(out, "manifest.json")))
    for x in arts:
        if not os.path.isfile(os.path.join(out, x["file"])) or x["file"].rsplit(".", 1)[-1] not in U.UTI: raise Fail(f"{x['file']}: missing, or not an .ipa or .pkg")
        path = os.path.join(out, x["file"])
        # The documented fixture uses a text placeholder for a dry run or account lookup. It cannot be uploaded.
        if a.mode == "real" or zipfile.is_zipfile(path):
            try: U.watch_container.check_upload(path, x, a.bundle_id)
            except (OSError, ValueError, zipfile.BadZipFile, RuntimeError, zlib.error) as e: raise Fail(f"{x['file']}: {e}")
    if a.mode == "real" and os.path.realpath(out).startswith(os.path.join(HERE, "fixtures")): raise Usage("the fixture manifest is for validate mode only")
    if a.mode == "dry-run": say("upload", True, f"dry-run: {len(arts)} artefact(s) in the manifest; nothing sent"); return 0
    with Keys(a.keydir) as keys:
        svc = EnvClient(keys, a.mode == "validate", a.transport); app_id = app_record(svc, a.bundle_id)
        if a.mode == "validate": say("upload", True, f"validate: one app record for {a.bundle_id}; {len(arts)} artefact(s) ready; nothing sent"); return 0
        import time
        res = []; deadline = time.time() + a.timeout
        for art in arts:
            try: res.append(U.upload_one(svc, app_id, art, out, a.put or U.http_put, a.sleep or time.sleep, deadline, a.interval, a.bundle_id))
            except Exception as e: say(f"{art['platform']} upload", False, redact(f"{type(e).__name__}: {str(e)[:300]}")); res.append({"platform": art["platform"], "build": art["build"], "error": redact(str(e)[:300])})
        json.dump(res, open(os.path.join(out, "results.json"), "w"), indent=1)
        return 0 if all(x.get("processing_state") == "VALID" for x in res) else 1


def cmd_release_macos(a):
    """The macOS direct-distribution release (consumer release.yml, consumer app macos-release.yml): sign app -> zip -> notarise zip -> staple app & re-zip
    (real) -> dmg (from the stapled app) -> sign dmg -> notarise dmg (--staple) -> optional pkg (build from stapled app, sign Developer ID Installer, notarise --staple) -> verify all. OUT holds NAME.app, NAME.zip, NAME.dmg, optional NAME.pkg, and results.json."""
    out = os.path.abspath(a.out); shutil.rmtree(out, ignore_errors=True); os.makedirs(out)
    app = os.path.join(out, os.path.basename(a.app.rstrip("/"))); shutil.copytree(a.app, app, symlinks=True)
    z, dm = os.path.join(out, a.name + ".zip"), os.path.join(out, a.name + ".dmg")
    pkg = os.path.join(out, a.name + ".pkg") if getattr(a, "with_pkg", False) else None
    res = {"mode": a.mode, "steps": []}; rc = 0
    try:
        lay = layout_from(a); vicon = volume_icon_from(a)
        with Keys(a.keydir) as keys:
            if a.mode == "validate":
                identity(keys, "devid"); say("secret devid", True)
                if pkg:
                    identity(keys, "devid_installer"); say("secret devid_installer", True)
                res["steps"].append(do_notarise(a, keys, app, False)); return 0
            if pkg and a.mode == "real":
                # Fail fast before signing/notarising .app if Developer ID Installer secret is absent or wrong type.
                identity(keys, "devid_installer"); say("secret devid_installer", True)
            do_sign(a, keys, app); layout = make_zip(app, z); say("zip " + os.path.basename(z), True, layout)
            r = do_notarise(a, keys, z, False); res["steps"].append(r)
            if not r["ok"]: rc = 1; return 1
            if a.mode == "real":
                s = do_staple(a, keys, app); res["steps"].append({"staple": os.path.basename(app), **s})
                if not s["ok"]: rc = 1; return 1
                # a zip cannot carry a ticket: ship the stapled app re-zipped (the notarised zip only held the same cdhashes)
                os.remove(z); layout = make_zip(app, z); say("zip " + os.path.basename(z), True, "re-zipped the stapled app, " + layout)
            dmg_kw = {"volume_icon": vicon} if vicon else {}
            (a.mkdmg or build_dmg)(app, dm, a.hfs_tools, a.volname or a.name, a.applications_link or bool(lay), lay, **dmg_kw); say("dmg " + os.path.basename(dm), True)
            do_sign(a, keys, dm)
            r = do_notarise(a, keys, dm, True); res["steps"].append(r)
            if not r["ok"]: rc = 1; return 1
            verify_targets = [app, z, dm]
            if pkg:
                build_pkg(app, pkg, version=getattr(a, "pkg_version", None))
                say("pkg " + os.path.basename(pkg), True, "flat component .pkg built from stapled app")
                do_sign_pkg(a, keys, pkg)
                rp = do_notarise(a, keys, pkg, True); res["steps"].append(rp)
                if not rp["ok"]: rc = 1; return 1
                verify_targets.append(pkg)
            exp = "pass" if a.mode == "real" else None
            for p in verify_targets:
                v = do_verify(a.rcodesign, p, exp, ("Applications=/Applications",) if p == dm and (a.applications_link or lay) else (), lay if p == dm else None, vicon if p == dm else None); res["steps"].append(v); rc |= 0 if v["ok"] else 1
            return rc
    except (Fail, Usage) as e: say("release-macos", False, redact(str(e))); res["error"] = redact(str(e)); return 2 if isinstance(e, Usage) else 1
    finally: json.dump(res, open(os.path.join(out, "results.json"), "w"), indent=1)


# --- CLI ---

def parser():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    def p(name, *opts):
        s = sub.add_parser(name); s.add_argument("--mode", choices=("dry-run", "validate", "real"), default="dry-run")
        s.add_argument("--keydir", default=os.environ.get("RUNNER_TEMP") or tempfile.gettempdir()); s.add_argument("--rcodesign", default=os.environ.get("INIX_RCODESIGN") or shutil.which("rcodesign"))
        for o in opts: s.add_argument(*o[0], **o[1])
        return s
    LAYOUT = [(["--tauri-conf"], {"metavar": "JSON", "help": "tauri.conf.json: bundle.macOS.dmg gives the Finder layout (background, windowSize, windowPosition, appPosition, applicationFolderPosition)"}),
              (["--background"], {"metavar": "PNG"}),
              (["--background-2x"], {"metavar": "PNG", "help": "2x Retina background PNG combined with --background into a multi-page 72/144 DPI TIFF"}),
              (["--window-size"], {"metavar": "WxH"}), (["--window-position"], {"metavar": "X,Y"}),
              (["--app-position"], {"metavar": "X,Y"}), (["--applications-position"], {"metavar": "X,Y"}), (["--icon-size"], {"type": int, "metavar": "N"})]
    APPS_LINK = (["--applications-link"], {"action": "store_true", "help": "add the drag-install /Applications symlink at the dmg root"})
    VOLUME_ICON = (["--volume-icon"], {"metavar": "ICNS", "help": "custom volume icon (.icns), written as /.VolumeIcon.icns with kHasCustomIcon"})
    p("secrets", (["--need"], {"required": True}))
    p("hfs-tools", (["--work"], {"required": True}))
    p("sign", (["--path"], {"required": True}), (["--entitlements"], {"action": "append"}))
    p("zip", (["--app"], {"required": True}), (["--out"], {"required": True}))
    p("pkg", (["--app"], {"required": True}), (["--out"], {"required": True}), (["--version"], {}), (["--sign"], {"action": "store_true"}), (["--notarise"], {"action": "store_true"}), (["--staple"], {"action": "store_true"}), (["--max-wait"], {"type": int, "default": 1500}))
    p("dmg", (["--app"], {"required": True}), (["--out"], {"required": True}), (["--hfs-tools"], {"required": True}), (["--volname"], {}), APPS_LINK, VOLUME_ICON, *LAYOUT)
    p("notarise", (["--path"], {"required": True}), (["--staple"], {"action": "store_true"}), (["--max-wait"], {"type": int, "default": 1500}))
    p("staple", (["--path"], {"required": True}))
    p("unzip", (["--path"], {"required": True}), (["--out"], {"required": True}))
    p("fixture-app", (["--out"], {"required": True}), (["--name"], {}), (["--bundle-id"], {}))
    p("batch", (["--file"], {"required": True}), (["--hfs-tools"], {}))
    p("verify", (["--path"], {"required": True}), (["--expect"], {"choices": ("pass",)}), (["--link"], {"action": "append", "metavar": "NAME=TARGET"}), VOLUME_ICON, *LAYOUT)
    p("export").epilog = ("Pass -archivePath, -exportPath and -exportOptionsPlist. A standalone watch archive needs --watch-stub EXE "
                          "or --ios-sdk DIR. Optional overrides are --watch-icon PNG, --watch-container-id ID and --watch-bundle-id ID.")
    p("watch-container", (["--input"], {"required": True}), (["--out"], {"required": True}), (["--xcarchive"], {}), (["--ipa"], {}), (["--stub"], {}),
      (["--ios-sdk"], {"default": os.environ.get("INIX_SDK_IPHONEOS")}), (["--clang"], {}), (["--icon"], {}), (["--bundle-id"], {}), (["--watch-bundle-id"], {}),
      (["--ios-min"], {}), (["--name"], {}))
    p("watch-check", (["--path"], {"required": True}), (["--require-signed"], {"action": "store_true", "help": "require store profiles and signatures even if all signatures are absent"}))
    p("upload", (["--manifest"], {"required": True}), (["--bundle-id"], {"required": True}), (["--timeout"], {"type": int, "default": 2700}), (["--interval"], {"type": int, "default": 30}))
    p("release-macos", (["--app"], {"required": True}), (["--name"], {"required": True}), (["--hfs-tools"], {}), (["--out"], {"required": True}), (["--volname"], {}), APPS_LINK, VOLUME_ICON, *LAYOUT,
      (["--entitlements"], {"action": "append"}), (["--max-wait"], {"type": int, "default": 1500}),
      (["--with-pkg"], {"action": "store_true", "help": "build, Developer ID Installer-sign, notarise, and staple a flat .pkg from the stapled .app"}),
      (["--pkg-version"], {"default": None, "help": "override version written into the component .pkg"}))
    return ap


CMDS = {"secrets": cmd_secrets, "hfs-tools": cmd_hfs_tools, "sign": cmd_sign, "zip": cmd_zip, "pkg": cmd_pkg, "dmg": cmd_dmg, "notarise": cmd_notarise, "staple": cmd_staple, "unzip": cmd_unzip,
        "fixture-app": cmd_fixture_app, "batch": cmd_batch, "verify": cmd_verify, "upload": cmd_upload, "release-macos": cmd_release_macos,
        "watch-container": cmd_watch_container, "watch-check": cmd_watch_check}


def main(argv=None, **hooks):
    argv = sys.argv[1:] if argv is None else argv
    a, rest = parser().parse_known_args(argv)
    for k in ("transport", "put", "sleep", "mkdmg"): setattr(a, k, hooks.get(k))
    if rest and a.cmd != "export": print("error: unrecognised arguments: " + " ".join(rest), file=sys.stderr); return 2
    if a.cmd in ("sign", "notarise", "staple", "verify", "release-macos") and not a.rcodesign and not (a.cmd == "notarise" and a.mode == "validate"):
        print("error: rcodesign not found (--rcodesign or INIX_RCODESIGN)", file=sys.stderr); return 2
    if a.cmd == "pkg" and (a.sign or a.notarise or a.staple) and not a.rcodesign and a.mode != "validate":
        print("error: rcodesign not found (--rcodesign or INIX_RCODESIGN)", file=sys.stderr); return 2
    if a.cmd == "release-macos" and a.mode != "validate" and not (a.hfs_tools or a.mkdmg): print("error: --hfs-tools is required", file=sys.stderr); return 2
    try: return cmd_export(a, rest) if a.cmd == "export" else CMDS[a.cmd](a)
    except Usage as e: say(a.cmd, False, str(e)); return 2
    except (Fail, A.AscError) as e: say(a.cmd, False, redact(str(e))); return 1


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        sys.path.insert(0, HERE); import selftest; selftest.main()
    else: sys.exit(main())
