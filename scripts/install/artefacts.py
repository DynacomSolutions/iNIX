#!/usr/bin/env python3 -I
"""Installation artefacts for iOS/iPadOS and tvOS (8.INIX-041): build IPAs on Linux, validate them structurally, and reject the broken ones.

  artefacts.py run --rcodesign BIN --labs DIR --sim-ios APP --sim-tvos APP --work DIR --out RESULTS.json [--publish DIR]
  artefacts.py --self-test

Variants per platform (iOS lab IOSExt with six extensions, tvOS lab TVLab with Top Shelf), all signed with rcodesign and a throwaway fake_apple.py identity:
  development      Apple Development certificate, development profile (device list, get-task-allow), embedded.mobileprovision in the app and every extension
  ad-hoc           Apple Distribution certificate, distribution profile with a device list (the Xcode `ad-hoc` export method), no get-task-allow
  adhoc-signature  rcodesign ad hoc signature, no profile (what a simulator accepts; a device does not)
  simulator        a Linux-built simulator app, minimum OS lowered to the VM's 26.0 without recompiling, signed ad hoc
The checker is not new: scripts/bundle/check.py (IPA shape, Info.plist, Mach-O platform), scripts/signing/adhoc.py and suite.py (signatures, flags, CMS) and signlib.py
(certificate, profile, App ID, device) do the work; this file wires them to an unpacked IPA and adds the zip attribute checks. Not covered: installd, amfid and Apple's codesign.
"""
import argparse, datetime, hashlib, importlib.util, json, os, plistlib, re, shutil, struct, subprocess, sys, tempfile, zipfile
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [os.path.join(REPO, "scripts/signing"), os.path.join(REPO, "scripts/bundle")]
import adhoc, suite, signlib as S, fake_apple, assemble, common
sys.path.append(os.path.join(REPO, "scripts/lib"))
import board_refs  # rows of TASKS.md by old or new id (scripts/lib/board_refs.py)
from adhoc import Reject

_s = importlib.util.spec_from_file_location("bundle_check", os.path.join(REPO, "scripts/bundle/check.py")); B = importlib.util.module_from_spec(_s); _s.loader.exec_module(B)  # signing/check.py has the same name
PLAT = {"iphoneos": "iOS", "appletvos": "tvOS", "iphonesimulator": "iOS", "appletvsimulator": "tvOS"}  # Platform value of a profile
TARGET = {"iphoneos": "ios", "appletvos": "tvos", "iphonesimulator": "ios", "appletvsimulator": "tvos"}
PROFILED = ("development", "ad-hoc"); TEAM = fake_apple.FakeAppleService.TEAM; UDID = "00008110-001A2B3C4D5E6F70"; PATTERN = "uk.co.dynacom.inix.*"
UTC = datetime.timezone.utc


def unpack(ipa, d):
    """Extract with the modes and symlinks the archive records; returns the single Payload/<X>.app."""
    z = zipfile.ZipFile(ipa)
    for i in z.infolist():
        p = os.path.join(d, i.filename)
        if i.filename.endswith("/"): os.makedirs(p, exist_ok=True); continue
        os.makedirs(os.path.dirname(p), exist_ok=True); mode = i.external_attr >> 16
        if mode & 0o170000 == 0o120000: os.symlink(z.read(i).decode(), p)
        else: open(p, "wb").write(z.read(i)); os.chmod(p, (mode & 0o777) or 0o644)
    return os.path.join(d, "Payload", [x for x in os.listdir(os.path.join(d, "Payload")) if x.endswith(".app")][0])


def zip_checks(ipa):
    """Attributes an installer relies on and check.py does not look at: Unix entries, Payload/ first, modes recorded, main executable runnable, no duplicates."""
    z = zipfile.ZipFile(ipa); f = []; infos = z.infolist(); names = [i.filename for i in infos]
    if infos and infos[0].filename != "Payload/": f.append("zip: first entry is not the Payload/ directory")
    if len(set(names)) != len(names): f.append("zip: duplicate member names")
    if any(i.create_system != 3 for i in infos): f.append("zip: an entry was not made on Unix, so its mode bits are not recorded")
    if any(not (i.external_attr >> 16) for i in infos): f.append("zip: an entry has no Unix mode")
    app = next((n.split("/")[1] for n in names if n.startswith("Payload/") and n.count("/") > 1), None)
    if app:
        try: exe = plistlib.loads(z.read(f"Payload/{app}/Info.plist")).get("CFBundleExecutable")
        except (KeyError, plistlib.InvalidFileException, ValueError): exe = None
        try:
            if (z.getinfo(f"Payload/{app}/{exe}").external_attr >> 16) & 0o111 != 0o111: f.append(f"zip: executable {exe} is not marked executable")
        except KeyError: f.append("zip: executable member missing")
    return f


def signer_cert(rc, exe, work):
    """The signing certificate inside the CMS signature of `exe` (thin file or first slice), as PEM bytes."""
    ix = ["--universal-index", "0"] if len(adhoc.slices(exe)) > 1 else []
    open(os.path.join(work, "c.cms"), "wb").write(adhoc.run_rc(rc, ["extract", "cms-raw"] + ix + [exe]))
    out = subprocess.run(["openssl", "pkcs7", "-inform", "DER", "-in", os.path.join(work, "c.cms"), "-print_certs"], capture_output=True, text=True).stdout
    for m in re.findall(r"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----\n", out, re.S):
        if S.cert_info(m.encode())["apple_oids"] and S.cert_info(m.encode())["codesign_eku"]: return m.encode()
    raise Reject(f"{os.path.basename(exe)}: no code signing certificate in the CMS signature")


def check_profile(item, rel, plat, variant, root, cert, ents, bid, now, udid, team):
    """embedded.mobileprovision of one app or extension against its certificate, bundle id, device and signed entitlements. Reject on the first problem."""
    p = os.path.join(item, "embedded.mobileprovision")
    if not os.path.isfile(p): raise Reject(f"{rel or '.'}: no embedded.mobileprovision")
    prof = S.decode_profile(p, root)
    if PLAT[plat] not in prof.get("Platform", []): raise Reject(f"{rel or '.'}: profile platform {prof.get('Platform')} is not {PLAT[plat]}")
    if variant == "development" and prof.get("Entitlements", {}).get("get-task-allow") is not True: raise Reject(f"{rel or '.'}: development profile lacks get-task-allow")
    if variant == "ad-hoc" and (prof.get("Entitlements", {}).get("get-task-allow") or not prof.get("ProvisionedDevices")): raise Reject(f"{rel or '.'}: ad hoc distribution profile must list devices and must not allow debugging")
    try: S.validate(prof, cert, bid, ents or {}, now, udid, team)
    except S.Reject as e: raise Reject(f"{rel or '.'}: profile: {e}")


def verify_signatures(rc, app, plat, variant, root, work, now, udid, fails):
    """Structure and seals (adhoc.py), then per Mach-O slice flags, CMS and entitlements (suite.py), then per bundle the profile. Appends to `fails`."""
    ah = variant in ("adhoc-signature", "simulator"); target = TARGET[plat]; sg = "adhoc" if ah else "identity"
    def tryit(f, *a):
        try: return f(*a)
        except (Reject, S.Reject) as e: fails.append(str(e).splitlines()[0])
    if tryit(adhoc.verify, app, None, rc, ah) is None: return
    for rel, kind in sorted(suite.items(app).items()):
        item = os.path.join(app, rel); exe = adhoc.layout(item)[1] if kind != "bare" else item
        r = subprocess.run([rc, "print-signature-info", exe], capture_output=True, text=True); infos = suite.parse_info(r.stdout) if r.returncode == 0 else []
        if not infos: fails.append(f"{rel or '.'}: rcodesign cannot read the signature"); continue
        for i, d in enumerate(infos):
            if not d["signed"]: fails.append(f"{rel or '.'}: slice {i} unsigned"); continue
            if d["flags"] != suite.expected_flags(target, sg): fails.append(f"{rel or '.'}: CodeDirectory flags {sorted(d['flags'])} do not fit a {variant} signature")
            if not ah: tryit(suite.cms_check, rc, exe, i if len(infos) > 1 else None, root, work)
        if not ah: tryit(suite.rc_verify, rc, exe)
        if variant in PROFILED and kind in (".app", ".appex"):
            bid = plistlib.load(open(adhoc.layout(item)[2], "rb"))["CFBundleIdentifier"]; ents = infos[0]["ents"] or {}
            if ents.get("application-identifier") != f"{TEAM}.{bid}": fails.append(f"{rel or '.'}: signed application-identifier is {ents.get('application-identifier')}, not {TEAM}.{bid}")
            cert = tryit(signer_cert, rc, exe, work)
            if cert: tryit(check_profile, item, rel, plat, variant, root, cert, ents, bid, now, udid, TEAM)
            cr = plistlib.load(open(os.path.join(adhoc.layout(item)[0], "_CodeSignature/CodeResources"), "rb"))["files2"]
            if "embedded.mobileprovision" not in cr: fails.append(f"{rel or '.'}: embedded.mobileprovision is not sealed by CodeResources")


def validate(ipa, plat, variant, rc=None, root=None, cert=None, udid=UDID, now=None, work=None):
    """List of failed checks of one IPA (empty: it holds). With `rc` None the signatures are not examined; `cert` (PEM) then stands for the signing certificate."""
    now = now or datetime.datetime.now(UTC); fails = []
    r = B.check_ipa(ipa, platform=plat); fails += [k for k, v in r.items() if not v]; fails += zip_checks(ipa)
    if any("exactly one Payload" in k or "top-level entries" in k or "relative" in k for k in fails): return fails
    d = tempfile.mkdtemp(prefix="inix041-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
    try:
        app = unpack(ipa, d); work = work or d
        if rc: verify_signatures(rc, app, plat, variant, root, work, now, udid, fails)
        elif variant in PROFILED:
            for rel, kind in suite.items(app).items():
                if kind in (".app", ".appex"):
                    try: check_profile(os.path.join(app, rel), rel, plat, variant, root, cert, {}, plistlib.load(open(adhoc.layout(os.path.join(app, rel))[2], "rb"))["CFBundleIdentifier"], now, udid, TEAM)
                    except (Reject, S.Reject) as e: fails.append(str(e).splitlines()[0])
    finally: shutil.rmtree(d, ignore_errors=True)
    return fails


class Factory:
    """Throwaway identities, profiles and signed apps from one fake Apple."""
    def __init__(self, work, rc):
        self.work, self.rc = work, rc; os.makedirs(work, exist_ok=True); self.fa = fake_apple.FakeAppleService(os.path.join(work, "ca")); self.ids = {}; self.fa.register_device(UDID, "Test Device"); self.fa.register_device("00008110-DEADBEEFDEADBEEF", "Other Device")
        self.root = self.fa.p("root.pem")
    def identity(self, kind):
        if kind not in self.ids:
            n, cert = self.fa.new_identity(kind); p12 = os.path.join(self.work, n + ".p12"); pw = os.path.join(self.work, "pw"); open(pw, "w").write("throwaway")
            subprocess.run(["openssl", "pkcs12", "-export", "-inkey", self.fa.p(n + ".key"), "-in", cert, "-out", p12, "-passout", "pass:throwaway", "-certpbe", "PBE-SHA1-3DES", "-keypbe", "PBE-SHA1-3DES", "-macalg", "sha1"], check=True, capture_output=True)
            chain = os.path.join(self.work, "wwdr.der"); subprocess.run(["openssl", "x509", "-in", self.fa.p("wwdr.pem"), "-outform", "DER", "-out", chain], check=True)
            self.ids[kind] = {"p12": p12, "pw": pw, "chain": chain, "cert": cert}
        return self.ids[kind]
    def profile(self, variant, plat, pattern=PATTERN, udids=(UDID,), days=365, kind=None, cert=None, ptype=None):
        k = kind or ("development" if variant == "development" else "distribution")
        return self.fa.download_profile(pattern, k, cert or self.identity(k)["cert"], list(udids) or None, None, days, platform=ptype or PLAT[plat])
    def sign(self, app, variant, prof=None, kind=None, tag="s"):
        """Embed `prof` in every app and extension, then sign nested items first with the identity (or ad hoc), one rcodesign call per path."""
        its = suite.items(app); ident = None if variant in ("adhoc-signature", "simulator") else self.identity(kind or ("development" if variant == "development" else "distribution"))
        for rel, k in its.items():
            if prof and k in (".app", ".appex"): shutil.copy(prof, os.path.join(app, rel, "embedded.mobileprovision"))
        for i, rel in enumerate(sorted(its, key=lambda r: (-r.count("/"), r))):
            a = [self.rc, "sign"] + ([] if its[rel] == "bare" else ["--exclude", "**"])
            if ident:
                if its[rel] in (".app", ".appex"):
                    bid = plistlib.load(open(adhoc.layout(os.path.join(app, rel))[2], "rb"))["CFBundleIdentifier"]; e = {"application-identifier": f"{TEAM}.{bid}", "com.apple.developer.team-identifier": TEAM}
                    if variant == "development": e["get-task-allow"] = True
                    p = os.path.join(self.work, f"{tag}{i}.ent"); plistlib.dump(e, open(p, "wb")); a += ["-e", p]
                a += ["--p12-file", ident["p12"], "--p12-password-file", ident["pw"], "--certificate-der-file", ident["chain"], "--timestamp-url", "none"]
            r = subprocess.run(a + [os.path.join(app, rel)], capture_output=True, text=True)
            if r.returncode: raise Reject(f"signing {rel or '.'} failed: {r.stderr.strip().splitlines()[-1:]}")


def rezip(ipa, mutate, out):
    """Unpack `ipa`, apply mutate(app dir), write a new IPA (keeping top-level siblings of Payload)."""
    d = tempfile.mkdtemp(prefix="inix041-mut-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
    try:
        app = unpack(ipa, d); mutate(app); extra = {n: os.path.join(d, n) for n in os.listdir(d) if n != "Payload"}
        if os.path.exists(out): os.remove(out)
        assemble.make_ipa(app, out, extra)
    finally: shutil.rmtree(d, ignore_errors=True)
    return out


def edit_info(f):
    def m(app):
        p = os.path.join(app, "Info.plist"); i = plistlib.load(open(p, "rb")); f(i); plistlib.dump(i, open(p, "wb"))
    return m


def raw_rewrite(ipa, out, rename=lambda n: n, mode=lambda n, m: m):
    """Copy the archive entry by entry with renamed members or changed modes (zip-level negatives)."""
    zi, zo = zipfile.ZipFile(ipa), zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED)
    for i in zi.infolist():
        n = zipfile.ZipInfo(rename(i.filename), i.date_time); n.create_system = i.create_system; n.compress_type = i.compress_type; n.external_attr = mode(i.filename, i.external_attr >> 16) << 16; zo.writestr(n, zi.read(i))
    zo.close(); return out


def negatives(good, plat, variant, F, src, work, signed):
    """[(name, ipa path, platform to check as, tokens)]: each IPA is broken in one way and must fail with a message containing one of the tokens."""
    out = []; exe = plistlib.load(open(os.path.join(src, "Info.plist"), "rb"))["CFBundleExecutable"]; other = "appletvos" if plat == "iphoneos" else "iphoneos"
    n = lambda s: os.path.join(work, s + ".ipa")
    out.append(("missing-payload", raw_rewrite(good, n("np"), rename=lambda x: x.replace("Payload", "Paylod", 1)), plat, ["Payload"]))
    out.append(("parent-path-member", raw_rewrite(good, n("pp"), rename=lambda x: "Payload/../" + x[8:] if x.endswith("/Info.plist") and x.count("/") == 2 else x), plat, ["inside the archive"]))
    out.append(("executable-bit-lost", raw_rewrite(good, n("xb"), mode=lambda x, m: m & ~0o111 if x == f"Payload/{os.path.basename(src)}/{exe}" else m), plat, ["not marked executable"]))
    out.append(("wrong-platform", good, other, ["DTPlatformName", "CFBundleSupportedPlatforms", "Mach-O platform"]))
    for name, f, tk in (("info-missing-minimum-os", lambda i: i.pop("MinimumOSVersion"), ["MinimumOSVersion"]), ("info-macos-key", lambda i: i.update(LSMinimumSystemVersion="14.0"), ["MinimumOSVersion present and LSMinimumSystemVersion absent"]),
                        ("info-wrong-platform-key", lambda i: i.update(CFBundleSupportedPlatforms=["MacOSX"]), ["CFBundleSupportedPlatforms"]), ("info-no-executable-key", lambda i: i.pop("CFBundleExecutable"), ["required Info.plist keys", "executable at"]),
                        ("info-device-family", lambda i: i.update(UIDeviceFamily=[6]), ["UIDeviceFamily"])):
        out.append((name, rezip(good, edit_info(f), n(name)), plat, tk))
    sw = lambda app: (os.makedirs(os.path.join(app, "Frameworks"), exist_ok=True), shutil.copy(os.path.join(app, exe), os.path.join(app, "Frameworks/libswiftCore.dylib")))
    d = tempfile.mkdtemp(prefix="inix041-sw-", dir=work); os.makedirs(d + "/iphoneos"); open(d + "/iphoneos/libswiftNotEmbedded.dylib", "wb").write(b"\xcf\xfa\xed\xfe")
    a = tempfile.mkdtemp(prefix="inix041-swa-", dir=work); shutil.copytree(src, a + "/" + os.path.basename(src), symlinks=True)
    if os.path.exists(n("sw")): os.remove(n("sw"))
    out.append(("swiftsupport-not-embedded", assemble.make_ipa(a + "/" + os.path.basename(src), n("sw"), {"SwiftSupport": d}), plat, ["SwiftSupport dylib is embedded"]))
    if signed and variant in PROFILED:
        k = "development" if variant == "development" else "distribution"
        def resign(tag, **kw):
            def m(app):
                for r, _, fs in os.walk(app):
                    if "_CodeSignature" in r: shutil.rmtree(r, ignore_errors=True)
                for r, _, fs in os.walk(app):
                    for f in fs:
                        if f == "embedded.mobileprovision": os.remove(os.path.join(r, f))
                F.sign(app, variant, F.profile(variant, plat, **kw), kind=kw.get("kind"), tag=tag)
            return rezip(good, m, n(tag))
        out.append(("profile-bundle-id-mismatch", resign("pb", pattern="org.other.*"), plat, ["does not match profile App ID"]))
        out.append(("profile-expired", resign("pe", days=-1), plat, ["profile expired"]))
        out.append(("profile-device-not-listed", resign("pd", udids=("00008110-DEADBEEFDEADBEEF",)), plat, ["not in ProvisionedDevices"]))
        out.append(("profile-wrong-platform", resign("pl", ptype="iOS" if plat == "appletvos" else "tvOS"), plat, ["profile platform"]))
        other_cert = F.fa.new_identity(k, "Someone Else")[1]
        out.append(("profile-certificate-not-listed", resign("pc", cert=other_cert), plat, ["not in the profile DeveloperCertificates"]))
        out.append(("profile-missing", rezip(good, lambda app: os.remove(os.path.join(app, "embedded.mobileprovision")), n("pm")), plat, ["no embedded.mobileprovision", "sealed file missing"]))
        if variant == "development":
            out.append(("distribution-profile-in-development-app", resign("pf", kind="distribution", cert=F.identity("distribution")["cert"], udids=()), plat, ["no device list", "not in ProvisionedDevices", "lacks get-task-allow", "DeveloperCertificates"]))
        ext = next(r for r, k_ in suite.items(src).items() if k_ == ".appex") if any(v == ".appex" for v in suite.items(src).values()) else None
        if ext:
            out.append(("nested-extension-unsigned", rezip(good, lambda app: shutil.rmtree(os.path.join(app, ext, "_CodeSignature")), n("nu")), plat, ["sealed file", "no _CodeSignature", "no code signature"]))
            out.append(("nested-extension-executable-changed", rezip(good, lambda app: open(adhoc.layout(os.path.join(app, ext))[1], "ab").write(b"x"), n("nx")), plat, ["sealed file changed", "executable pages differ"]))
    elif signed:
        ext = next((r for r, k_ in suite.items(src).items() if k_ == ".appex"), None)
        if ext: out.append(("nested-extension-unsigned", rezip(good, lambda app: shutil.rmtree(os.path.join(app, ext, "_CodeSignature")), n("nu")), plat, ["sealed file", "no _CodeSignature"]))
    return out


def lower_min_os(app, target):
    """Set MinimumOSVersion in every Info.plist and the minos of every LC_BUILD_VERSION to `target` where they are higher (the VM has 26.0 runtimes; nothing is recompiled)."""
    major = lambda v: int(str(v).split(".")[0]); new = int(target.split(".")[0]) << 16
    for r, _, fs in os.walk(app):
        for f in fs:
            p = os.path.join(r, f)
            if f == "Info.plist":
                i = plistlib.load(open(p, "rb"))
                if "MinimumOSVersion" in i and major(i["MinimumOSVersion"]) > major(target): i["MinimumOSVersion"] = target; plistlib.dump(i, open(p, "wb"))
            elif suite.is_macho(p):
                d = bytearray(open(p, "rb").read())
                for off, _ in adhoc.slices(p):
                    ncmds = struct.unpack_from("<I", d, off + 16)[0]; q = off + 32
                    for _ in range(ncmds):
                        cmd, size = struct.unpack_from("<2I", d, q)
                        if cmd == 0x32 and (struct.unpack_from("<I", d, q + 12)[0] >> 16) > (new >> 16): struct.pack_into("<I", d, q + 12, new)
                        q += size
                open(p, "wb").write(d)


def sha(p): return hashlib.sha256(open(p, "rb").read()).hexdigest()


GAPS = [
    {"id": "device-install", "status": "gap", "owner": "8.INIX-263", "class": "no-device", "what": "installd, amfid and launch of a development or ad hoc IPA on a physical iPhone, iPad or Apple TV: no device is attached to this host or the macOS VM, so nothing could be installed; cable (usbmuxd), network (Wi-Fi pairing, OTA over HTTPS) and device-service (lockdownd, Developer Mode, installation proxy) paths are all unexercised"},
    {"id": "apple-tooling-acceptance", "status": "gap", "owner": "8.INIX-264", "class": "tooling", "what": "Apple's own acceptance of these IPAs: codesign --verify and spctl on the macOS VM, xcrun simctl install of a device-signed app (refused by design), App Store Connect validation; the chain is a throwaway one, so the VM would reject trust either way"},
    {"id": "ota-distribution", "status": "gap", "owner": "8.INIX-265", "class": "network", "what": "Over-the-air ad hoc installation: manifest.plist, itms-services link, HTTPS with a trusted certificate; no hosting and no device"},
]


def run_all(a):
    rc = os.path.abspath(a.rcodesign); work = os.path.abspath(a.work); shutil.rmtree(work, ignore_errors=True); os.makedirs(work); F = Factory(os.path.join(work, "id"), rc)
    res = {"rcodesign": subprocess.run([rc, "--version"], capture_output=True, text=True).stdout.strip(), "variants": [], "negatives": [], "gaps": GAPS}
    def build(src, plat, variant, name, d):
        app = os.path.join(d, os.path.basename(src)); shutil.copytree(src, app, symlinks=True)
        if variant == "simulator": lower_min_os(app, "26.0")
        F.sign(app, variant, F.profile(variant, plat) if variant in PROFILED else None); ipa = os.path.join(d, name + ".ipa"); assemble.make_ipa(app, ipa)
        fails = validate(ipa, plat, variant, rc, F.root, udid=UDID, work=d); return app, ipa, fails
    for plat, sub in (("iphoneos", "ios"), ("appletvos", "tvos")):
        src = os.path.join(a.labs, sub, [x for x in os.listdir(os.path.join(a.labs, sub)) if x.endswith(".app")][0])
        for variant in PROFILED + ("adhoc-signature",):
            d = os.path.join(work, plat, variant); os.makedirs(d); app, ipa, fails = build(src, plat, variant, f"{plat}-{variant}", d)
            if fails: raise SystemExit(f"{plat}/{variant}: {fails[:3]}")
            pub = bool(a.publish) and variant == "development"  # the VM must see that a simulator refuses a device-signed app
            if pub: os.makedirs(a.publish, exist_ok=True); shutil.copy(ipa, os.path.join(a.publish, os.path.basename(ipa)))
            res["variants"].append({"platform": plat, "variant": variant, "ipa": os.path.basename(ipa), "sha256": sha(ipa), "bytes": os.path.getsize(ipa), "items": len(suite.items(app)), "checks": len(B.check_ipa(ipa, platform=plat)), "published": pub})
            print(f"{plat}/{variant}: {os.path.getsize(ipa)} bytes, structure and signatures hold", flush=True)
            for name, bad, as_plat, tokens in negatives(ipa, plat, variant, F, src, d, True):
                f = validate(bad, as_plat, variant, rc, F.root, udid=UDID, work=d)
                if not f: raise SystemExit(f"{plat}/{variant}/{name}: broken IPA accepted")
                if not any(t in x for t in tokens for x in f): raise SystemExit(f"{plat}/{variant}/{name}: rejected for another reason: {f[:3]}")
                res["negatives"].append({"platform": plat, "variant": variant, "name": name, "result": "rejected", "reason": re.sub(r"\s+", " ", next(x for t in tokens for x in f if t in x))[:140]})
    for plat, src, out in (("iphonesimulator", a.sim_ios, "IOSLab-iphonesimulator.ipa"), ("appletvsimulator", a.sim_tvos, "TVLab-appletvsimulator.ipa")):
        d = os.path.join(work, plat); os.makedirs(d); app, ipa, fails = build(src, plat, "simulator", out[:-4], d)
        if fails: raise SystemExit(f"{plat}/simulator: {fails[:3]}")
        if a.publish: os.makedirs(a.publish, exist_ok=True); shutil.copy(ipa, os.path.join(a.publish, out))
        res["variants"].append({"platform": plat, "variant": "simulator", "ipa": out, "sha256": sha(ipa), "bytes": os.path.getsize(ipa), "items": len(suite.items(app)), "checks": len(B.check_ipa(ipa, platform=plat)),
                                "bundle_id": plistlib.load(open(app + "/Info.plist", "rb"))["CFBundleIdentifier"], "published": True})
        print(f"{plat}/simulator: {os.path.getsize(ipa)} bytes, structure and signatures hold", flush=True)
    json.dump(res, open(a.out, "w"), indent=1, sort_keys=True); open(a.out, "a").write("\n")


def synthetic(T, plat, name="Demo", n=[0]):
    """An unsigned app with one extension, built by assemble.py, for the offline self-test."""
    def exe(p):
        n[0] += 1; f = os.path.join(T, f"bin{n[0]}"); open(f, "wb").write(common.make_macho(p, ["/usr/lib/libSystem.B.dylib"], [], (17, 0))); return f
    sdk = {"canonical": plat + "27.0", "version": "27.0"}
    s = dict(kind="app", platform=plat, name=name, bundle_id="uk.co.dynacom.inix.demo", min_os="17.0", sdk=sdk, executable=exe(plat),
             plugins=[dict(kind="appex", platform=plat, name="Widget", bundle_id="uk.co.dynacom.inix.demo.widget", min_os="17.0", sdk=sdk, info={"NSExtension": {"NSExtensionPointIdentifier": "com.apple.widgetkit-extension"}}, executable=exe(plat))])
    out = os.path.join(T, f"syn-{plat}-{n[0]}"); os.makedirs(out); return assemble.assemble(s, out)


def self_test():
    T = tempfile.mkdtemp(prefix="inix041-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
    try:
        F = Factory(os.path.join(T, "id"), None)
        for plat in ("iphoneos", "appletvos"):
            for variant in PROFILED:
                app = synthetic(T, plat); prof = F.profile(variant, plat)
                for rel, k in suite.items(app).items(): shutil.copy(prof, os.path.join(app, rel, "embedded.mobileprovision"))
                ipa = assemble.make_ipa(app, os.path.join(T, f"{plat}-{variant}.ipa")); cert = open(F.identity("development" if variant == "development" else "distribution")["cert"], "rb").read()
                f = validate(ipa, plat, variant, None, F.root, cert, work=T); assert not f, (plat, variant, f)
                n = lambda s: os.path.join(T, f"{plat}{variant}{s}.ipa")
                bad = [("missing-payload", raw_rewrite(ipa, n("a"), rename=lambda x: x.replace("Payload", "Paylod", 1)), plat, "Payload"),
                       ("executable-bit", raw_rewrite(ipa, n("b"), mode=lambda x, m: m & ~0o111), plat, "not marked executable"),
                       ("parent-path", raw_rewrite(ipa, n("c"), rename=lambda x: "Payload/../x" if x.endswith("Demo.app/Info.plist") else x), plat, "inside the archive"),
                       ("wrong-platform", ipa, "iphonesimulator" if plat == "iphoneos" else "appletvsimulator", "DTPlatformName"),
                       ("no-minimum-os", rezip(ipa, edit_info(lambda i: i.pop("MinimumOSVersion")), n("d")), plat, "MinimumOSVersion"),
                       ("macos-platform-key", rezip(ipa, edit_info(lambda i: i.update(CFBundleSupportedPlatforms=["MacOSX"])), n("e")), plat, "CFBundleSupportedPlatforms"),
                       ("profile-removed", rezip(ipa, lambda a_: os.remove(a_ + "/embedded.mobileprovision"), n("f")), plat, "no embedded.mobileprovision"),
                       ("bundle-id-mismatch", rezip(ipa, lambda a_: shutil.copy(F.profile(variant, plat, pattern="org.other.*"), a_ + "/embedded.mobileprovision"), n("g")), plat, "does not match profile App ID"),
                       ("profile-expired", rezip(ipa, lambda a_: shutil.copy(F.profile(variant, plat, days=-1), a_ + "/embedded.mobileprovision"), n("h")), plat, "profile expired"),
                       ("profile-platform", rezip(ipa, lambda a_: shutil.copy(F.fa.download_profile(PATTERN, "development" if variant == "development" else "distribution", F.identity("development" if variant == "development" else "distribution")["cert"], [UDID], None, 365, platform="watchOS"), a_ + "/embedded.mobileprovision"), n("i")), plat, "profile platform"),
                       ("device-not-listed", ipa, plat, "not in ProvisionedDevices")]
                for name, p, as_plat, tok in bad:
                    f = validate(p, as_plat, variant, None, F.root, cert, udid="00008110-DEADBEEFDEADBEEF" if name == "device-not-listed" else UDID, work=T)
                    assert f and any(tok in x for x in f), (plat, variant, name, f[:3])
        # SwiftSupport: listed and embedded passes, listed but not embedded fails
        app = synthetic(T, "iphoneos"); os.makedirs(app + "/Frameworks"); os.makedirs(T + "/sw/iphoneos"); lib = common.make_macho("iphoneos", ["/usr/lib/libSystem.B.dylib"], [], (17, 0), ftype=6, dylib_id="@rpath/libswiftCore.dylib")
        open(app + "/Frameworks/libswiftCore.dylib", "wb").write(lib); open(T + "/sw/iphoneos/libswiftCore.dylib", "wb").write(lib)
        ok = assemble.make_ipa(app, T + "/sw.ipa", {"SwiftSupport": T + "/sw"}); assert not validate(ok, "iphoneos", "adhoc-signature", work=T), validate(ok, "iphoneos", "adhoc-signature", work=T)
        os.remove(app + "/Frameworks/libswiftCore.dylib"); no = assemble.make_ipa(app, T + "/sw2.ipa", {"SwiftSupport": T + "/sw"}); assert any("SwiftSupport dylib is embedded" in x for x in validate(no, "iphoneos", "adhoc-signature", work=T))
        # committed results and published simulator IPAs
        rp = os.path.join(REPO, "docs/research/inix-041-results.json")
        if os.path.exists(rp):
            r = json.load(open(rp))
            rows = board_refs.load_optional(REPO)
            got = {(v["platform"], v["variant"]) for v in r["variants"]}
            assert {(p, v) for p in ("iphoneos", "appletvos") for v in PROFILED + ("adhoc-signature",)} | {("iphonesimulator", "simulator"), ("appletvsimulator", "simulator")} <= got, got
            assert r["negatives"] and all(x["result"] == "rejected" for x in r["negatives"]); assert len({x["name"] for x in r["negatives"]}) >= 12
            for need in ("missing-payload", "nested-extension-unsigned", "wrong-platform", "profile-bundle-id-mismatch"): assert any(x["name"] == need for x in r["negatives"]), need
            for g in r["gaps"]: assert board_refs.exists(rows, g["owner"]), g
            for v in r["variants"]:
                if v["published"]:
                    p = os.path.join(REPO, "examples/install-artefacts", v["ipa"]); assert sha(p) == v["sha256"], p
                    assert not [k for k, ok_ in B.check_ipa(p, platform=v["platform"]).items() if not ok_] and not zip_checks(p), p
            assert not re.search(r"\u2014|/home/|dynacom\.dev", open(rp).read())
    finally: shutil.rmtree(T, ignore_errors=True)
    print("self-test ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--self-test", action="store_true"); sub = ap.add_subparsers(dest="cmd"); r = sub.add_parser("run")
    for k in ("rcodesign", "labs", "sim-ios", "sim-tvos", "work", "out"): r.add_argument("--" + k, required=True)
    r.add_argument("--publish"); a = ap.parse_args()
    if a.self_test: self_test()
    elif a.cmd == "run":
        try: run_all(a)
        except Reject as e: sys.exit(f"REJECT: {e}")
    else: ap.error("need run or --self-test")
