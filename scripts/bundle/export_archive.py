#!/usr/bin/env python3 -I
"""9.INIX-681: `xcodebuild -exportArchive` on Linux. An .xcarchive in, the signed .ipa that Xcode's export leaves out, with no macOS.

  export_archive.py -archivePath A.xcarchive -exportPath DIR -exportOptionsPlist OPTS.plist
      [--identity P12=PASSWORD_FILE ...]   the keychain stand-in: every identity Xcode would find in the login keychain
      [--profiles DIR]                     the stand-in for ~/Library/Developer/Xcode/UserData/Provisioning Profiles (*.mobileprovision)
      [--apple-root PEM]                   verify each profile's CMS signature against this root (default: not verified, and Packaging.log says so)
      [--wwdr DIR]                         more CA certificates (*.cer). The issuer of the leaf and the root are embedded in the signature, as codesign does; Apple's
                                           current ones (WWDR G3, Apple Root CA) are built in
      [--signing-time ISO-DATE]            the time in the signatures and of the files the export writes (default: now). With it, one archive gives one IPA, byte for byte
      [--rcodesign BIN] [--timestamp-url URL|none] [--xcode 26.0|27.0] [--now ISO-DATE] [-allowProvisioningUpdates]
      [--watch-stub EXE] [--ios-sdk DIR]   mo-4zvmmv: the container executable of a watch-only archive (or $INIX_WATCH_STUB, $INIX_SDK_IPHONEOS with clang)
      [--watch-icon PNG]                   mo-4zvmmv: a 1024 px icon for that container when the watch app's Assets.car gives none (or $INIX_WATCH_ICON)

mo-4zvmmv: an archive that holds only a standalone watch app is exported for the App Store methods inside the iPhone container that App Store Connect
accepts (distribute/watch_container.py). The watch app is signed first, then the container.

The single-dash flags are xcodebuild's own, so a build script can call this in place of xcodebuild. Exit 0 and `** EXPORT SUCCEEDED **`, or exit 70 and
`error: exportArchive <reason>` then `** EXPORT FAILED **`, as Xcode does (rc 70 is EX_SOFTWARE, what xcodebuild returned in every Mac run).

Refusals. Three were seen on the Mac (examples/export-681/xcode-2{6,7}.0-refusals.txt, runs 41118844166 and 41118850969) and are reproduced word for word,
Xcode 27's second (recovery) line included with --xcode 27.0:
  ORACLE  no team in the options or the archive        No Team Found in Archive
  ORACLE  manual signing, no matching identity         No signing certificate "iOS Distribution" found
  ORACLE  automatic signing, no matching profile       No profiles for 'BUNDLE' were found
A fourth (9.INIX-702, examples/export-702, runs 42104218344 Xcode 26.0 and 42104224305 Xcode 27.0), one error per bundle, Xcode 27 adding its hint:
  ORACLE  manual signing, named profile not installed  No "iOS App Store|iOS Ad Hoc|iOS App Development" profiles for team 'T' matching 'NAME' are installed.
Every other refusal is iNIX's own wording (origin INIX): Xcode was never seen to give it, because the Mac never held a usable identity.

Order follows what the Mac showed: the team first; then, for manual signing, the named profiles (9.INIX-702: refused by name with no valid identity
present), then the certificate (681 case 2 named no profile and was refused for the certificate), then the remaining profile checks; for automatic
signing the profile before the certificate (case 3 had neither and named the profile).

What the export does once signing resolves (mo-hoxru0; each point measured on public Xcode 13 to 26 exports, their logs and DistributionSummary.plist files,
parity_oracles.json): every framework, dylib, .appex and nested .app, then the app, deepest first, is signed by apple_codesign.py in the byte
layout of Apple's codesign. Apps and extensions get their profile as embedded.mobileprovision and the entitlements of the archived signature (if any) plus the
profile's identifiers (application-identifier, com.apple.developer.team-identifier, get-task-allow, beta-reports-active), each checked against the profile
first; frameworks and dylibs get neither. ditto_zip.py packs Payload/, and SwiftSupport/ for App Store Connect only, in the byte layout of Apple's ditto.
For App Store Connect the Info.plist of the app is written again by xcode_plist.py, as Xcode does, with TFInternalTestingOnly for testFlightInternalTestingOnly.
The file is named after the app's CFBundleName. ExportOptions.plist (the options as resolved), DistributionSummary.plist and Packaging.log are written beside it, and
manifest.plist for an installation over the web when the options have a "manifest". An app with iCloud entitlements gets the container environment of its
distribution profile (Production), or the one that iCloudContainerEnvironment names. An app with push notifications gets the aps-environment of its profile.
rcodesign signs only what apple_codesign.py refuses (a key that is not RSA) or a run with --timestamp-url; Packaging.log then says so.
Refused: app thinning to other than <none>, -allowProvisioningUpdates and the destination "upload" (they need Apple's servers), distributionBundleIdentifier, and
testFlightInternalTestingOnly for a method that is not for App Store Connect (an .ipa without them is not what was asked for).
An archive can come from somebody else, and the export writes into the app: so it signs its own copy of the app, and refuses an archive in which a link or a name (ApplicationPath,
CFBundleExecutable) leads out of the app, or a link stands where the export writes (guard()).
Gaps, said in Packaging.log when they apply: the build number that Xcode gets from App Store Connect (manageAppVersionAndBuildNumber), AppStoreInfo.plist (generateAppStoreInformation), Symbols/ (Apple's symbols tool has no Linux build and its file format is not published) and an arm64e slice (Xcode
removes it). stripSwiftSymbols has nothing to do in Xcode 26 and 27: they embed no Swift libraries, and the last exports with some (Xcode 16) left their symbol
tables whole. The times in an IPA come from the Mac's clock and disk, so a Mac and a Linux export of one archive differ there; the layout does not.
"""
import argparse, base64, datetime, glob, hashlib, os, plistlib, re, shutil, struct, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "..", "signing")); sys.path.append(os.path.join(HERE, "..", "lib"))
from assemble import make_ipa
sys.path.append(os.path.join(HERE, "..", "distribute"))
import watch_container as W
from common import slices
from ditto_zip import deflate_is_reference
import apple_codesign as C
import safe_extract
import signlib as S
import xcode_plist

RC_FAILED = 70
# Xcode 15.3 renamed the methods; both spellings are accepted, the new one is canonical.
METHOD_ALIAS = {"app-store": "app-store-connect", "ad-hoc": "release-testing", "development": "debugging", "mac-app-store": "mac-application"}
METHODS = ("app-store-connect", "release-testing", "debugging", "enterprise", "validation", "developer-id", "mac-application")
STORE = ("app-store-connect", "validation")  # the methods whose IPA goes to App Store Connect
MACOS_METHODS = ("app-store-connect", "validation", "developer-id", "mac-application", "debugging")
MACOS_ONLY_METHODS = ("developer-id", "mac-application")
# Profile kind each method needs, and the name Xcode gives it in messages ("iOS App Store", "iOS Ad Hoc" and "iOS App Development" are ORACLE, 9.INIX-702;
# "In House", "Developer ID" and macOS kinds are INIX).
PROFILE_KIND = {"app-store-connect": "App Store", "validation": "App Store", "release-testing": "Ad Hoc", "debugging": "App Development", "enterprise": "In House",
                "developer-id": "Developer ID", "mac-application": "App Store"}
# Certificate selector by method. "iOS Distribution" for an empty signingCertificate under app-store-connect is ORACLE; Xcode treats the legacy names as
# classes that also match the current "Apple Distribution" / "Apple Development" certificates.
DEFAULT_CERT = {"app-store-connect": "iOS Distribution", "validation": "iOS Distribution", "release-testing": "iOS Distribution", "enterprise": "iOS Distribution",
                "debugging": "iOS Development", "developer-id": "Developer ID Application", "mac-application": "Apple Distribution"}
MACOS_DEFAULT_CERT = {"app-store-connect": "Apple Distribution", "validation": "Apple Distribution", "developer-id": "Developer ID Application",
                      "mac-application": "Apple Distribution", "debugging": "Apple Development"}
CERT_CLASS = {
    "distribution": ("iOS Distribution", "iPhone Distribution", "Apple Distribution"),
    "development": ("iOS Development", "iPhone Developer", "Apple Development", "Mac Developer"),
    "developer-id": ("Developer ID Application",),
    "mac-distribution": ("3rd Party Mac Developer Application", "Mac App Distribution", "Apple Distribution"),
}
ICLOUD = "com.apple.developer.icloud-container-environment"
MANIFEST = (("software-package", "appURL"), ("display-image", "displayImageURL"), ("full-size-image", "fullSizeImageURL"))  # kind of the asset, its key in the options
PLATFORM = {"iPhoneOS": "iOS", "AppleTVOS": "tvOS", "WatchOS": "iOS", "XROS": "visionOS", "MacOSX": "macOS"}  # a watch app ships in an iOS profile
PROFILE_PLATFORM = {"iOS": ("iOS",), "tvOS": ("tvOS", "iOS"), "visionOS": ("xrOS", "visionOS", "iOS"), "macOS": ("OSX", "macOS")}
EXT = (".app", ".appex", ".xpc", ".bundle", ".systemextension")
PROFILE_GATED_EXACT = ("com.apple.application-identifier", "application-identifier", "keychain-access-groups",
                       "com.apple.security.application-groups", "aps-environment", "beta-reports-active")


class Refusal(Exception):
    def __init__(self, line, hint=None, origin="INIX", more=()):
        super().__init__(line); self.line, self.hint, self.origin, self.more = line, hint, origin, list(more)

    def all(self): return [self] + self.more  # Xcode prints one error (and, from 27.0, its hint) per failing bundle


def no_team():
    return Refusal("No Team Found in Archive", "Use the Signing & Capabilities editor to assign a team to the targets and build a new archive.", "ORACLE")


def no_cert(sel, team):
    return Refusal(f'No signing certificate "{sel}" found', f'No "{sel}" signing certificate matching team ID "{team}" with a private key was found.', "ORACLE")


def no_profiles(bid, plat, kind):
    return Refusal(f"No profiles for '{bid}' were found",
                   f"Xcode couldn't find any {plat} {kind} provisioning profiles matching '{bid}'. Automatic signing is disabled and unable to generate a profile. "
                   "To enable automatic signing, pass -allowProvisioningUpdates to xcodebuild.", "ORACLE")


def not_installed(plat, kind, team, spec):
    """9.INIX-702 ORACLE (runs 42104218344 Xcode 26.0, 42104224305 Xcode 27.0): manual signing names a profile that is not installed."""
    return Refusal(f"No \"{plat} {kind}\" profiles for team '{team}' matching '{spec}' are installed.",
                   "Install a profile (by dragging and dropping it onto Xcode's dock item) or specify a different profile in your Export Options property list.", "ORACLE")


def cert_class(sel, plat=None):
    if plat == "macOS" and sel in CERT_CLASS["mac-distribution"]: return "mac-distribution"
    for k, names in CERT_CLASS.items():
        if sel in names: return k
    return None


class Identity:
    def __init__(self, p12, pwfile):
        self.p12, self.pwfile = p12, pwfile
        os.environ["INIX_681_P12PASS"] = open(pwfile).read().rstrip("\n")
        try: cert, key, chain = S.import_p12(p12, "INIX_681_P12PASS", None)
        finally: del os.environ["INIX_681_P12PASS"]
        self.has_key = b"PRIVATE KEY" in key
        if self.has_key: S.key_matches(cert, key)
        self._key = key  # kept in memory only; written to a 0600 file in the 0700 staging directory while signing
        self.pem = cert; self.chain = chain; self.info = S.cert_info(cert); self.sha1 = self.info["sha1"]; self.cn = self.info["cn"]; self.team = self.info["team"]
        oids = set(self.info["apple_oids"])
        self.kinds = set()
        if "1.2.840.113635.100.6.1.4" in oids: self.kinds.update(("distribution", "mac-distribution"))
        if "1.2.840.113635.100.6.1.7" in oids: self.kinds.add("mac-distribution")
        if "1.2.840.113635.100.6.1.2" in oids or "1.2.840.113635.100.6.1.12" in oids: self.kinds.add("development")
        if "1.2.840.113635.100.6.1.13" in oids: self.kinds.add("developer-id")
        self.kind = ("developer-id" if "developer-id" in self.kinds else
                     "distribution" if "distribution" in self.kinds else
                     "mac-distribution" if "mac-distribution" in self.kinds else
                     "development" if "development" in self.kinds else None)

    def matches(self, sel, team, now, plat=None):
        if not self.has_key or self.team != team or not S.certificate_valid_at(self.info["not_before"], self.info["not_after"], now): return False
        c = cert_class(sel, plat)
        if c: return c in self.kinds and self.cn.startswith(CERT_CLASS[c])
        return sel.upper() == self.sha1 or self.cn == sel or self.cn.startswith(sel + ":")


class Profile:
    def __init__(self, path, root):
        self.path = path; self.pl = S.decode_profile(path, root); p = self.pl
        self.name, self.uuid = p.get("Name", ""), p.get("UUID", ""); self.teams = p.get("TeamIdentifier") or []; self.ent = p.get("Entitlements") or {}
        self.certs = {hashlib.sha1(c).hexdigest().upper() for c in p.get("DeveloperCertificates", [])}
        self.platforms = p.get("Platform") or []; self.expires = p.get("ExpirationDate")
        is_mac = bool(set(self.platforms) & {"OSX", "macOS"})
        self.kind = (("Developer ID" if is_mac else "In House") if p.get("ProvisionsAllDevices") else
                     "App Development" if (self.ent.get("get-task-allow") or self.ent.get("com.apple.security.get-task-allow")) else
                     "Ad Hoc" if p.get("ProvisionedDevices") is not None else "App Store")

    def covers(self, bid, team, plat, kind, now):
        if team not in self.teams or self.kind != kind or not set(self.platforms) & set(PROFILE_PLATFORM[plat]): return False
        if self.expires is None or not S.profile_valid_at(self.expires, now): return False
        app_id_pat = self.ent.get("com.apple.application-identifier", self.ent.get("application-identifier", "")) if plat == "macOS" else self.ent.get("application-identifier", "")
        try: S.match_app_id(app_id_pat, f"{(self.pl.get('ApplicationIdentifierPrefix') or self.teams)[0]}.{bid}")
        except S.Reject: return False
        return True


def is_macos_framework(b):
    return b.endswith(".framework") and os.path.isdir(os.path.join(b, "Versions"))


def is_macos_bundle(b):
    return os.path.isdir(os.path.join(b, "Contents")) or is_macos_framework(b)


def framework_version_dir(b):
    cur = os.path.join(b, "Versions", "Current")
    if os.path.islink(cur):
        target = os.readlink(cur)
        ver_dir = os.path.normpath(os.path.join(b, "Versions", target))
        if safe_extract.inside(b, os.path.relpath(ver_dir, b)) and os.path.isdir(ver_dir):
            return ver_dir
    elif os.path.isdir(cur):
        return cur
    a_dir = os.path.join(b, "Versions", "A")
    if os.path.isdir(a_dir): return a_dir
    return b


def bundle_root(b):
    if is_macos_framework(b): return framework_version_dir(b)
    if os.path.isdir(os.path.join(b, "Contents")): return os.path.join(b, "Contents")
    return b


def info_path(b):
    if is_macos_framework(b): return os.path.join(framework_version_dir(b), "Resources", "Info.plist")
    if os.path.isdir(os.path.join(b, "Contents")): return os.path.join(b, "Contents", "Info.plist")
    return os.path.join(b, "Info.plist")


def profile_rel(b):
    return os.path.join("Contents", "embedded.provisionprofile") if os.path.isdir(os.path.join(b, "Contents")) else "embedded.mobileprovision"


def codesig_dir(b):
    return os.path.join(bundle_root(b), "_CodeSignature")


def _is_code_bundle(d, dp):
    name = os.path.basename(d)
    if os.path.islink(d): return False
    if name.endswith(".bundle") and os.path.basename(dp) == "Resources": return False
    if not name.endswith(EXT): return False
    if name.endswith(".bundle"): return os.path.isfile(info_path(d)) and bool(info_of(d).get("CFBundleExecutable"))
    return True


def _is_macho_file(path):
    if os.path.islink(path) or not os.path.isfile(path): return False
    try:
        with open(path, "rb") as f: head = f.read(4)
    except OSError: return False
    return head in (*C.THIN, *C.FAT_MAGICS)


def bundles(app):
    """The app and every nested .app/.appex/.xpc/.systemextension/code .bundle, deepest first. A link to one is no bundle: its parent seals the link."""
    out = [app]
    for dp, dn, _ in os.walk(app):
        out += [os.path.join(dp, d) for d in dn if _is_code_bundle(os.path.join(dp, d), dp)]
    return sorted(out, key=lambda p: (-p.count(os.sep), os.fsencode(p)))


def executable(b):
    """The path of the executable of the bundle B, or None for a framework without one."""
    name = info_of(b).get("CFBundleExecutable")
    if is_macos_framework(b):
        exe_dir = framework_version_dir(b)
        if not name or not os.path.lexists(os.path.join(exe_dir, str(name))): return None
    elif os.path.isdir(os.path.join(b, "Contents")):
        exe_dir = os.path.join(b, "Contents", "MacOS")
    else:
        exe_dir = b
        if b.endswith(".framework") and (not name or not os.path.lexists(os.path.join(b, str(name)))): return None
    try: return C.own_file(exe_dir, name)
    except C.Refuse as why: raise Refusal(f"The executable of {os.path.basename(b)} cannot be signed: {why}")


def code_items(app):
    """Everything Xcode's export signs, deepest first: all code bundles, every framework with an executable, and every bare Mach-O (dylib, helper, extra MacOS binary)."""
    bs = bundles(app)
    fws = []
    for dp, dn, _ in os.walk(app):
        for d in dn:
            p = os.path.join(dp, d)
            if d.endswith(".framework") and not os.path.islink(p) and os.path.isfile(info_path(p)) and executable(p):
                fws.append(p)
    bundle_set = set(bs) | set(fws)
    bundle_exes = set()
    for b in bundle_set:
        if os.path.isfile(info_path(b)):
            exe = executable(b)
            if exe: bundle_exes.add(os.path.realpath(exe))
    machos = []
    for dp, dn, fn in os.walk(app):
        for f in fn:
            p = os.path.join(dp, f)
            if os.path.islink(p): continue
            if f.endswith(".dylib") and os.path.basename(dp) == "Frameworks":
                machos.append(p)
            elif _is_macho_file(p) and os.path.realpath(p) not in bundle_exes:
                machos.append(p)
    out = list(dict.fromkeys(list(bundle_set) + machos))
    return sorted(out, key=lambda p: (-p.count(os.sep), os.fsencode(p)))


def info_of(b):
    with open(info_path(b), "rb") as f: return plistlib.load(f)


def links_stay(root):
    """Refuse a link in the folder ROOT that leaves it: its target is a file of this host, not of the archive."""
    for dp, dn, fn in os.walk(root):
        for rel in (os.path.relpath(os.path.join(dp, n), root) for n in dn + fn):
            if os.path.islink(os.path.join(root, rel)) and not safe_extract.inside(root, rel): raise Refusal(f"The symbolic link '{rel}' leaves {os.path.basename(root)}")


def guard(app):
    """Refuse an app that would lead a write out of it, before the first write. This is a Refusal, not a C.Refuse: rcodesign must not get such an app either."""
    links_stay(app)
    for b in code_items(app):
        if not (os.path.isdir(b) and executable(b)): continue
        if is_macos_framework(b):
            ver_rel = os.path.relpath(framework_version_dir(b), b)
            checks = (os.path.join(ver_rel, "Resources", "Info.plist"), os.path.join(ver_rel, "_CodeSignature"), os.path.join(ver_rel, "_CodeSignature", "CodeResources"))
        elif os.path.isdir(os.path.join(b, "Contents")):
            checks = ("Contents/Info.plist", "Contents/embedded.provisionprofile", "Contents/_CodeSignature", "Contents/_CodeSignature/CodeResources",
                      "Info.plist", "embedded.provisionprofile", "_CodeSignature")
        else:
            checks = ("Info.plist", "embedded.mobileprovision", "_CodeSignature")
        for n in checks:
            if os.path.islink(os.path.join(b, n)): raise Refusal(f"{n} of {os.path.basename(b)} is a symbolic link, and the export writes there")


def archived_entitlements(exe):
    """Entitlements of the archived signature, from the Entitlements blob (slot 5); {} when the archive is unsigned."""
    import sig_dump
    try: d = sig_dump.dump(exe)
    except Exception: return {}
    for s in d:
        for blob in (s.get("superblob") or {}).get("blobs", []):
            if blob.get("slot") == "Entitlements" and isinstance(blob.get("xml"), dict): return blob["xml"]
    return {}


def profileless_mac_entitlements(base, team, method):
    """Sanitise archived entitlements for a macOS export without a provisioning profile (developer-id / ad-hoc mac-application).
    Refuses foreign team/app IDs and profile-gated entitlements; strips get-task-allow keys on non-debugging exports."""
    if not base: return None
    e = dict(base)
    if method != "debugging":
        e.pop("get-task-allow", None)
        e.pop("com.apple.security.get-task-allow", None)
    if team:
        tid = e.get("com.apple.developer.team-identifier")
        if tid is not None and tid != team:
            raise Refusal(f"Archived entitlement com.apple.developer.team-identifier '{tid}' does not match team '{team}'")
        for id_key in ("com.apple.application-identifier", "application-identifier"):
            aid = e.get(id_key)
            if aid is not None and not (isinstance(aid, str) and aid.startswith(f"{team}.")):
                raise Refusal(f"Archived entitlement {id_key} '{aid}' does not match team '{team}'")
    else:
        e.pop("com.apple.developer.team-identifier", None)
    for k in list(e):
        if k == "com.apple.developer.team-identifier": continue
        if k in PROFILE_GATED_EXACT or k.startswith("com.apple.developer."):
            raise Refusal(f"Entitlement '{k}' requires a provisioning profile, but none is provided for this {method} export")
    return e or None


def signed_entitlements(base, prof, bid, team, method="debugging", cloud=None, is_mac=False):
    drop = ("application-identifier", "com.apple.application-identifier", "com.apple.developer.team-identifier",
            "get-task-allow", "com.apple.security.get-task-allow", "beta-reports-active")
    e = {k: v for k, v in base.items() if k not in drop}
    prefix = (prof.pl.get("ApplicationIdentifierPrefix") or prof.teams)[0]
    app_id_key = "com.apple.application-identifier" if is_mac else "application-identifier"
    gta_key = "com.apple.security.get-task-allow" if is_mac else "get-task-allow"
    e[app_id_key] = f"{prefix}.{bid}"; e["com.apple.developer.team-identifier"] = team
    if method == "debugging":
        e[gta_key] = bool(prof.ent.get(gta_key, prof.ent.get("get-task-allow", False)))
    elif not is_mac:
        e[gta_key] = False
    if prof.ent.get("beta-reports-active"): e["beta-reports-active"] = True
    if method != "debugging" and prof.ent.get(ICLOUD) and any(k in e for k in ("com.apple.developer.icloud-services", "com.apple.developer.icloud-container-identifiers")):
        e[ICLOUD] = cloud or "Production"  # seen in each of 7 public ad hoc and store exports; a development export keeps what the archive has
    if "aps-environment" in e and prof.ent.get("aps-environment"): e["aps-environment"] = prof.ent["aps-environment"]  # an archive has "development", a public App Store export of it "production"
    if e.get(ICLOUD) not in [None, prof.ent.get(ICLOUD), *(prof.ent.get(ICLOUD) or [])]: raise Refusal(f'Provisioning profile "{prof.name}" does not support the iCloud container environment {e[ICLOUD]}')
    if is_mac:
        check_req = {}
        for k, v in e.items():
            if k == ICLOUD: continue
            if k == "com.apple.security.get-task-allow":
                if v: check_req["get-task-allow"] = v
                continue
            if k == "com.apple.application-identifier":
                check_req["application-identifier"] = v
                continue
            check_req[k] = v
        check_grant = dict(prof.ent)
        if "com.apple.application-identifier" in check_grant and "application-identifier" not in check_grant:
            check_grant["application-identifier"] = check_grant["com.apple.application-identifier"]
        if "com.apple.security.get-task-allow" in check_grant and "get-task-allow" not in check_grant:
            check_grant["get-task-allow"] = check_grant["com.apple.security.get-task-allow"]
    else:
        check_req = {k: v for k, v in e.items() if k != ICLOUD and (k != "get-task-allow" or v)}
        check_grant = prof.ent
    try: S.check_entitlements(check_req, check_grant)
    except S.Reject as r: raise Refusal(f'Provisioning profile "{prof.name}" does not support this app: {r}')
    return e


def resolve(archive, opts, ids, profs, now, log, xcode="27.0"):
    """The signing plan: (method, team, identity, {bundle path: profile}), or a Refusal. Pure: nothing is written."""
    try: top = plistlib.loads(safe_extract.read_file(archive, "Info.plist")); props = top.get("ApplicationProperties") or {}
    except safe_extract.Unsafe: raise Refusal(f"The archive at '{archive}' has no Info.plist")
    if "ApplicationPath" not in props: raise Refusal(f"The archive at '{archive}' holds no application", None)
    path = os.path.join("Products", str(props["ApplicationPath"])); app = os.path.join(archive, path)
    if not path.endswith(".app") or not os.path.isdir(app) or not safe_extract.inside(archive, path): raise Refusal(f"The archive names the application '{props['ApplicationPath']}', which is not an app in its Products folder")
    links_stay(app)  # before a file of the app is read
    method = METHOD_ALIAS.get(opts.get("method", "debugging"), opts.get("method", "debugging"))
    if method not in METHODS: raise Refusal(f"Unknown export method '{opts.get('method')}'")
    plat = PLATFORM.get((info_of(app).get("CFBundleSupportedPlatforms") or ["iPhoneOS"])[0])
    if plat is None: raise Refusal("Only iOS-family and macOS archives are supported")
    if plat == "macOS" and method not in MACOS_METHODS:
        raise Refusal(f"Export method '{method}' is not supported for macOS archives")
    if plat != "macOS" and method in MACOS_ONLY_METHODS:
        raise Refusal(f"Export method '{method}' is only supported for macOS archives")
    adhoc_mac = plat == "macOS" and method == "mac-application" and opts.get("signingCertificate") == "-"
    team = opts.get("teamID") or props.get("Team") or ""
    if not team and not adhoc_mac: raise no_team()
    kind = PROFILE_KIND[method]; style = opts.get("signingStyle", "automatic")
    default_sel = MACOS_DEFAULT_CERT[method] if plat == "macOS" and method in MACOS_DEFAULT_CERT else DEFAULT_CERT[method]
    sel = opts.get("signingCertificate") or default_sel
    profiles_optional = plat == "macOS" and (method == "developer-id" or adhoc_mac)
    bs = bundles(app); bid_of = {b: info_of(b)["CFBundleIdentifier"] for b in bs}
    log.append(f"method={method} team={team} style={style} certificate={sel} platform={plat} profile-kind={kind} bundles={[os.path.relpath(b, archive) for b in bs]}")

    if adhoc_mac:
        return top, app, method, team, None, {}, bid_of

    def pick_identity(allowed=None):
        c = [i for i in ids if i.matches(sel, team, now, plat) and (allowed is None or i.sha1 in allowed)]
        if not c: raise no_cert(sel, team)
        return max(c, key=lambda i: i.info["not_after"])

    if style == "manual":
        # 9.INIX-702: the named profiles are looked up before the certificate (the Mac named the profile while it held no valid identity), and every bundle
        # whose profile is missing gets its own error: Xcode 26.0 listed the appex before the app, Xcode 27.0 the app first (one run each).
        want = opts.get("provisioningProfiles") or {}; found = {}; missing = []
        for b in bs:  # deepest first
            spec = want.get(bid_of[b])
            if not spec: continue
            p = [x for x in profs if spec in (x.name, x.uuid) and team in x.teams and x.kind == kind and set(x.platforms) & set(PROFILE_PLATFORM[plat])]
            if p: found[b] = max(p, key=lambda x: x.pl.get("CreationDate") or now)
            else: missing.append(not_installed(plat, kind, team, spec))
        if missing:
            if xcode != "26.0": missing.reverse()
            # Xcode 26.6 (mo-ogshjc): embedded frameworks and dylibs without a profile also report a missing signing certificate when none matches.
            if not [i for i in ids if i.matches(sel, team, now, plat)]:
                missing.extend(no_cert(sel, team) for x in code_items(app) if x not in bs)
            raise Refusal(missing[0].line, missing[0].hint, "ORACLE", missing[1:])
        ident = pick_identity(); plan = {}
        for b in bs:
            bid = bid_of[b]; spec = want.get(bid)
            if not spec:
                if profiles_optional: continue
                raise Refusal(f'"{os.path.basename(b)}" requires a provisioning profile.', 'Add a profile to the "provisioningProfiles" dictionary in your Export Options property list.')
            p = found[b]
            if not p.covers(bid, team, plat, kind, now): raise Refusal(f"Provisioning profile \"{p.name}\" is not an {plat} {kind} profile for '{bid}'")
            if ident.sha1 not in p.certs: raise Refusal(f'Provisioning profile "{p.name}" doesn\'t include signing certificate "{ident.cn}".')
            plan[b] = p
    elif style == "automatic":
        if opts.get("_allowProvisioningUpdates"): raise Refusal("-allowProvisioningUpdates needs Apple's servers; install the profiles and run without it")
        plan = {}
        for b in bs:
            c = [x for x in profs if x.covers(bid_of[b], team, plat, kind, now)]
            if not c:
                if profiles_optional: continue
                raise no_profiles(bid_of[b], plat, kind)
            plan[b] = c
        common = set.intersection(*[set().union(*[x.certs for x in c]) for c in plan.values()]) if plan else None
        ident = pick_identity(common)
        plan = {b: max([x for x in c if ident.sha1 in x.certs], key=lambda x: x.pl.get("CreationDate") or now) for b, c in plan.items()}
    else: raise Refusal(f"Unknown signingStyle '{style}'")
    # after the profiles and the certificate: the Mac named a missing profile first (examples/export-702, adhoc-thin)
    if plat != "macOS" and method not in STORE and opts.get("thinning", "<none>") != "<none>":
        raise Refusal(f"App thinning '{opts['thinning']}' is not available on Linux", 'Set "thinning" to "<none>" in your Export Options property list to export one universal .ipa.')
    if opts.get("destination", "export") != "export": raise Refusal(f"The destination '{opts['destination']}' needs App Store Connect", 'Set "destination" to "export" in your Export Options property list, and upload the .ipa yourself.')
    for k in ("distributionBundleIdentifier", "testFlightInternalTestingOnly"):
        if opts.get(k) and not (method in STORE and k == "testFlightInternalTestingOnly"): raise Refusal(f"The option '{k}' is not available on Linux", f'Remove "{k}" from your Export Options property list.')
    lost = [k for _, k in MANIFEST if not opts["manifest"].get(k)] if opts.get("manifest") else []
    if lost: raise Refusal(f"The manifest has no {', '.join(lost)}", 'Add it to the "manifest" dictionary in your Export Options property list.')
    return top, app, method, team, ident, plan, bid_of


def fallback_sign(rcodesign, ident, wwdr, ts, item, ents, tmp, team, when):
    """Sign ITEM with rcodesign, for what apple_codesign.py refuses."""
    # rcodesign pairs the key with the first certificate it reads, and a p12 exported with its chain may list the intermediate first: so the key and the leaf
    # alone go in, and the chain goes in as --certificate-der-file.
    c = [rcodesign, "sign", "--exclude", "**", "--pem-file", key_file(ident, tmp), "--timestamp-url", ts, "--team-name", team, "--signing-time", when.strftime("%Y-%m-%dT%H:%M:%SZ")]
    if ents is not None:
        ef = os.path.join(tmp, f"e{len(os.listdir(tmp))}.plist"); c += ["-e", ef]
        with open(ef, "wb") as f: f.write(ents)
    if wwdr: c += ["--certificate-der-file", wwdr]
    r = subprocess.run(c + [item], capture_output=True, text=True)
    if r.returncode: raise Refusal("Code signing failed for " + os.path.basename(item) + ": " + (r.stderr.strip().splitlines() or ["no output"])[-1])


def key_file(ident, tmp):
    kp = os.path.join(tmp, "signer.pem")
    if not os.path.exists(kp):
        fd = os.open(kp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f: f.write(ident._key + ident.pem)
    return kp


def certificates(*sources):
    """DER certificates of PEM bytes, PEM or DER files, and directories of *.cer files, without duplicates."""
    out = []
    def add(b):
        for m in re.findall(rb"-----BEGIN CERTIFICATE-----(.*?)-----END CERTIFICATE-----", b, re.S) or []: out.append(base64.b64decode(m))
        if b[:1] == b"\x30": out.append(b)
    for x in sources:
        if isinstance(x, bytes): add(x)
        elif x:
            for p in (sorted(glob.glob(os.path.join(x, "*.cer"))) if os.path.isdir(x) else [x]):
                with open(p, "rb") as f: add(f.read())
    return list(dict.fromkeys(out))


def chain_of(leaf, pool):
    """The issuers of LEAF up to the root, in the order codesign writes them: intermediate, root."""
    out = []; at = leaf
    while len(out) < 5:
        issuer, subject = C.names(at)
        if issuer == subject: break
        at = next((c for c in pool if C.names(c)[1] == issuer and c != at), None)
        if at is None: break
        out.append(at)
    return out


def pick_wwdr(ident, d):
    if not d: return None
    iss = subprocess.run(["openssl", "x509", "-noout", "-issuer", "-nameopt", "RFC2253"], input=ident.pem, capture_output=True).stdout.decode().strip().split("=", 1)[-1]
    for p in sorted(glob.glob(os.path.join(d, "AppleWWDRCA*.cer"))):
        s = subprocess.run(["openssl", "x509", "-inform", "DER", "-noout", "-subject", "-nameopt", "RFC2253", "-in", p], capture_output=True).stdout.decode().strip().split("=", 1)[-1]
        if s == iss: return p
    return None


def ipa_name(app_info, app):
    """Xcode 13 and later name the .ipa after CFBundleName: Runner.app with the bundle name demo_reader gives demo_reader.ipa."""
    n = app_info.get("CFBundleName")
    return n if isinstance(n, str) and n and "/" not in n and "\0" not in n else os.path.splitext(os.path.basename(app))[0]


def resolved_options(opts, method, team, named, plat=None):
    """ExportOptions.plist as Xcode writes it beside the .ipa: the options in effect, with Xcode's defaults. named: {bundle ID: profile name}, for manual signing."""
    out = {"destination": "export", "method": method, "signingStyle": opts.get("signingStyle", "automatic"), "stripSwiftSymbols": opts.get("stripSwiftSymbols", True), "teamID": team}
    if method in STORE: out.update({k: opts.get(k, v) for k, v in (("generateAppStoreInformation", False), ("manageAppVersionAndBuildNumber", True), ("testFlightInternalTestingOnly", False), ("uploadSymbols", True))})
    else: out["thinning"] = opts.get("thinning", "<none>")
    default_sel = MACOS_DEFAULT_CERT[method] if plat == "macOS" and method in MACOS_DEFAULT_CERT else DEFAULT_CERT[method]
    if out["signingStyle"] == "manual": out.update(signingCertificate=opts.get("signingCertificate") or default_sel, provisioningProfiles=named)
    if "iCloudContainerEnvironment" in opts: out["iCloudContainerEnvironment"] = opts["iCloudContainerEnvironment"]
    if opts.get("manifest") and method not in STORE: out["manifest"] = opts["manifest"]
    return out


def store_plist(app, options, log):
    """Write the Info.plist of APP again, as an App Store export does. Returns its path, or None when it stays as it is."""
    path = os.path.join(app, "Info.plist")
    with open(path, "rb") as f: data = f.read()
    if options["manageAppVersionAndBuildNumber"]: log.append(f"gap: manageAppVersionAndBuildNumber is on: Xcode can get a new build number from App Store Connect, this .ipa keeps {plistlib.loads(data).get('CFBundleVersion')}")
    if len(bundles(app)) > 1: log.append("gap: no public App Store export has an extension or a watch app: their Info.plist stays as archived")
    try: new, proven = xcode_plist.store(data, bool(options["testFlightInternalTestingOnly"]))
    except ValueError as why: log.append(f"gap: Info.plist stays as archived, Xcode writes it again: {why}"); return None
    if not proven: log.append("gap: Xcode writes Info.plist again. Its content is right, the order of some keys is not compared with a Mac")
    C.put(path, new); return path


def web_manifest(urls, info):
    """manifest.plist, which a web page names to install the app. Measured on 50 public ones; the title is the display name (seen where the two names differ)."""
    return {"items": [{"assets": [{"kind": kind, "url": urls[k]} for kind, k in MANIFEST],
                       "metadata": {"bundle-identifier": info["CFBundleIdentifier"], "bundle-version": info.get("CFBundleShortVersionString") or info.get("CFBundleVersion", ""), "kind": "software",
                                    "platform-identifier": "com.apple.platform." + info.get("DTPlatformName", "iphoneos"), "title": info.get("CFBundleDisplayName") or info.get("CFBundleName", "")}}]}


def summary_of(item, app, ident, team, team_name, signed):
    """One entry of DistributionSummary.plist. The code inside it is in embeddedBinaries: frameworks, extensions and nested apps in the order of their paths, no dylibs."""
    date = lambda d: f"{d.month}/{d.day}/{d:%y}"  # the short date of a Mac set to US English
    info = info_of(item); exe = executable(item)
    if ident is None:
        cert = {"type": "Ad Hoc"}
    else:
        kind = ident.cn.split(":", 1)[0]
        cert = {"SHA1": ident.sha1, "dateExpires": date(ident.info["not_after"]), "type": {"iPhone Distribution": "iOS Distribution", "iPhone Developer": "iOS Development"}.get(kind, kind)}
    out = {"name": os.path.basename(item), "architectures": [x[0] for x in slices(exe)], "team": {"id": team, "name": team_name}, "certificate": cert}
    for k, v in (("versionNumber", "CFBundleShortVersionString"), ("buildNumber", "CFBundleVersion")):
        if info.get(v): out[k] = info[v]
    if item in signed:
        p, ents = signed[item]; out["entitlements"] = ents; out["profile"] = {"UUID": p.uuid, "name": p.name, "dateExpires": date(p.expires)}
    inner = [x for x in code_items(item) if x != item and os.path.isdir(x)]
    direct = [x for x in inner if not any(x != y and x.startswith(y + os.sep) for y in inner)]
    if direct: out["embeddedBinaries"] = [summary_of(x, app, ident, team, team_name, signed) for x in sorted(direct, key=os.fsencode)]
    return out


def watch_only_archive(archive, opts, work, watch_stub, ios_sdk, log, watch_icon=None, watch_container_id=None, watch_bundle_id=None):
    """mo-4zvmmv: the archive itself, or for an App Store method and an archive of one standalone watch app an archive of its iPhone container below work."""
    if METHOD_ALIAS.get(opts.get("method"), opts.get("method")) not in STORE: return archive
    try:
        props = plistlib.loads(safe_extract.read_file(archive, "Info.plist")).get("ApplicationProperties") or {}
        path = os.path.join("Products", props["ApplicationPath"]); app = os.path.join(archive, path)
    except (safe_extract.Unsafe, OSError, KeyError, TypeError, ValueError): return archive  # resolve() says what is wrong
    if not path.endswith(".app") or not os.path.isdir(app) or not safe_extract.inside(archive, path): return archive  # resolve() refuses it
    links_stay(app)  # as in resolve(): before a file of the app is read
    if PLATFORM.get((info_of(app).get("CFBundleSupportedPlatforms") or ["iPhoneOS"])[0]) == "macOS": return archive
    if not (opts.get("teamID") or props.get("Team")): raise no_team()  # the team comes first, as for every archive
    try:
        r = W.store_app(app, os.path.join(work, "container"), stub=watch_stub, ios_sdk=ios_sdk, icon=watch_icon,
                        bundle_id=watch_container_id, watch_bundle_id=watch_bundle_id)
        if r is None: return archive
        out = W.write_archive(r["app"], os.path.join(work, "Container.xcarchive"), archive)
    except (ValueError, OSError, subprocess.TimeoutExpired) as e: raise Refusal(f"Watch-only archive: {e}")  # W.Refused is a ValueError
    log.append(f"watch-only archive: exported inside the iPhone container {r['container_id']} with Watch/ app {r['watch_id']}")
    if not r["sdk_build"]: log.append("watch-only archive: DTSDKBuild and DTPlatformBuild are left out of the container (--ios-sdk of the stub's SDK gives them)")
    return out


def export(archive, export_path, opts, ids, profs, rcodesign, now, wwdr_dir=None, ts="none", apple_root=None, xcode="27.0", when=None, watch_stub=None, ios_sdk=None, watch_icon=None, watch_container_id=None, watch_bundle_id=None):
    """Returns (the .ipa path, the name of the archive); raises Refusal."""
    arc_real = os.path.realpath(archive); exp_real = os.path.realpath(export_path)
    if exp_real == arc_real or exp_real.startswith(arc_real + os.sep):
        raise Refusal(f"The export path '{export_path}' is inside the archive '{archive}'")
    when = (when or now).astimezone(datetime.timezone.utc).replace(microsecond=0, tzinfo=None); stamp = int(when.replace(tzinfo=datetime.timezone.utc).timestamp())
    log = [f"iNIX exportArchive (9.INIX-681) {when:%Y-%m-%d %H:%M:%S} +0000", f"archive {archive}",
           "profile signatures verified against the given Apple root" if apple_root else "profile signatures NOT verified (no --apple-root)"]
    work = tempfile.mkdtemp(prefix="inix-681-w-")  # mo-4zvmmv: holds the container of a watch-only archive
    try:
        archive = watch_only_archive(archive, opts, work, watch_stub, ios_sdk, log, watch_icon, watch_container_id, watch_bundle_id)
        return export_app(archive, export_path, opts, ids, profs, rcodesign, now, wwdr_dir, ts, apple_root, xcode, when, stamp, log)
    finally: shutil.rmtree(work, ignore_errors=True)


def _has_hardened_runtime(path):
    """True when every slice of the signed Mach-O at path has CS_RUNTIME (0x10000) set."""
    try:
        with open(path, "rb") as f: data = f.read()
        parts = [x[3] for x in C.slices(data)] if C.slices(data) else [data]
        if not parts: return False
        for sl in parts:
            im = C.Image(sl)
            if not im.sig: return False
            sb = sl[im.sig[0]:]
            cd_off = struct.unpack_from(">I", sb, 16)[0]
            if not (struct.unpack_from(">I", sb, cd_off + 12)[0] & C.RUNTIME):
                return False
        return True
    except (C.Refuse, struct.error):
        return False


def export_app(archive, export_path, opts, ids, profs, rcodesign, now, wwdr_dir, ts, apple_root, xcode, when, stamp, log):
    top, app, method, team, ident, plan, bid_of = resolve(archive, opts, ids, profs, now, log, xcode)
    plat = PLATFORM.get((info_of(app).get("CFBundleSupportedPlatforms") or ["iPhoneOS"])[0])
    is_mac = plat == "macOS"
    if ident is not None:
        if not S.certificate_valid_at(ident.info["not_before"], ident.info["not_after"], when): raise Refusal(f'The signing time {when:%Y-%m-%d} is outside the validity of "{ident.cn}"')
        chain = chain_of(ident.info["der"], certificates(ident.chain, wwdr_dir, apple_root) + list(C.APPLE_CA)); whole = bool(chain) and C.names(chain[-1])[0] == C.names(chain[-1])[1]
        if not whole and rcodesign is None: log.append("gap: the signatures do not hold the certificate chain up to the root (--wwdr, --apple-root)")
    else:
        chain, whole = [], True
    if is_mac:
        if ts == "none": log.append("gap: secure timestamp is not embedded (--timestamp-url none)")
        if method in ("app-store-connect", "mac-application", "validation"):
            log.append("gap: Mac App Store .pkg wrapping is not performed by exportArchive (outputs signed .app only)")
    os.makedirs(export_path, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="inix-681-")
    try:
        if is_mac:
            stage = tmp; out_app = os.path.join(stage, os.path.basename(app)); extra = {}
        else:
            stage = os.path.join(tmp, "Payload"); os.makedirs(stage); out_app = os.path.join(stage, os.path.basename(app))
            extra = {"SwiftSupport": os.path.join(archive, "SwiftSupport")} if method in STORE and os.path.isdir(os.path.join(archive, "SwiftSupport")) else {}  # an ad hoc, development or enterprise IPA has none
        for d in extra.values():
            if os.path.islink(d): raise Refusal(f"{os.path.basename(d)} of the archive is a symbolic link")
            links_stay(d)
        shutil.copytree(app, out_app, symlinks=True); guard(out_app); keys = os.path.join(tmp, "keys"); os.makedirs(keys, mode=0o700)
        if ident is None:
            signer, no_signer = None, None
        else:
            try: signer, no_signer = C.Signer(chain + [ident.info["der"]], C.key_signer(key_file(ident, keys))), None
            except C.Refuse as why: signer, no_signer = None, str(why)
        signed = {}; touched = [] if is_mac else [stage]; kept = {}; team_name = next((p.pl.get("TeamName", "") for p in plan.values()), "")
        options = resolved_options(opts, method, team, {bid_of[b]: p.name for b, p in sorted(plan.items())}, plat=plat)
        if not is_mac and method in STORE: touched += filter(None, [store_plist(out_app, options, log)])
        for b in code_items(out_app):  # deepest first; each parent's CodeResources then seals the final child bytes
            src = os.path.normpath(os.path.join(app, os.path.relpath(b, out_app))); rel = os.path.relpath(b, tmp); p = plan.get(src); ents = None; exe = b
            seal = None
            if os.path.isdir(b):
                exe = executable(b); seal = codesig_dir(b)
                if os.path.isdir(seal): kept[seal] = os.stat(seal); shutil.rmtree(seal)  # codesign writes into the folder that is there, so the folder keeps its time
            if p:
                prof_dest = os.path.join(b, profile_rel(b))
                with open(p.path, "rb") as f: C.put(prof_dest, f.read())
                touched.append(prof_dest); ents = signed_entitlements(archived_entitlements(exe), p, bid_of[src], team, method, opts.get("iCloudContainerEnvironment"), is_mac=is_mac); signed[b] = (p, ents); ents = plistlib.dumps(ents, fmt=plistlib.FMT_XML)
            elif is_mac and os.path.isdir(b) and b in bundles(out_app):
                clean_ents = profileless_mac_entitlements(archived_entitlements(exe), team, method)
                if clean_ents: ents = plistlib.dumps(clean_ents, fmt=plistlib.FMT_XML)
            if any(x[0] == "arm64e" for x in slices(exe)): log.append(f"gap: {rel} has an arm64e slice, which Xcode removes")
            try:
                if no_signer or ts != "none": raise C.Refuse(no_signer or "--timestamp-url is given")
                if ident is not None and not whole and rcodesign: raise C.Refuse("an issuer of the certificate is not known (--wwdr, --apple-root)")  # rcodesign knows more of Apple's certificates
                C.sign_path(b, signer, when, team or None, ents)
            except C.Refuse as why:
                if rcodesign is None or ident is None: raise Refusal(f"Code signing failed for {os.path.basename(b)}: {why}, and no rcodesign is given (--rcodesign or INIX_RCODESIGN)")
                fallback_sign(rcodesign, ident, pick_wwdr(ident, wwdr_dir), ts, b, ents, keys, team, when); log.append(f"gap: {rel} is signed by rcodesign, not in the byte layout of Apple's codesign: {why}")
            if is_mac and not _has_hardened_runtime(exe):
                log.append(f"gap: {rel} does not have hardened runtime flag (CS_RUNTIME)")
            # codesign writes a new file beside the old one, so the folder of a dylib gets the time too, as Frameworks/ has it in Xcode's exports
            touched += [exe] + ([os.path.join(seal, "CodeResources"), seal, b] if os.path.isdir(b) else [os.path.dirname(b)])
            cert_desc = "-" if ident is None else f"{ident.cn} ({ident.sha1})"
            log.append(f"signed {rel} " + (f"bundle={bid_of[src]} profile={p.name} ({p.uuid}) " if p else "") + f"certificate={cert_desc}")
        if not is_mac and method in STORE and info_of(out_app).get("ITSWatchOnlyContainer") is True:
            try: W.require_store_app(out_app, signed=True, now=now)
            except (OSError, ValueError) as e: raise Refusal(f"Watch-only signing: {e}")
        for t in touched: os.utime(t, (stamp, stamp))
        for t, was in kept.items(): os.utime(t, ns=(was.st_atime_ns, was.st_mtime_ns))
        if is_mac:
            name = os.path.basename(app)
            artifact = os.path.join(export_path, name)
            summary = {name: [summary_of(out_app, out_app, ident, team, team_name, signed)]}
            stage_parent = tempfile.mkdtemp(prefix=".inix-stage-", dir=export_path)
            stage_app = os.path.join(stage_parent, name)
            backup = None
            keep_stage = False
            try:
                shutil.move(out_app, stage_app)
                if os.path.lexists(artifact):
                    backup = os.path.join(stage_parent, "backup-" + name)
                    os.rename(artifact, backup)
                try:
                    os.rename(stage_app, artifact)
                except BaseException:
                    if backup is not None:
                        try:
                            os.rename(backup, artifact)
                        except BaseException:
                            keep_stage = True
                            msg = f"error: failed to swap {artifact} and rollback failed; previous app backup preserved at {backup}"
                            log.append(msg)
                            print(msg, file=sys.stderr)
                            raise
                    raise
            finally:
                if not keep_stage:
                    shutil.rmtree(stage_parent, ignore_errors=True)
        else:
            name = ipa_name(info_of(out_app), app) + ".ipa"; artifact = make_ipa(out_app, os.path.join(export_path, name), extra, times="disk", log=log)
            if not deflate_is_reference(): log.append("gap: this Python has another zlib than Apple's ditto, so the compressed bytes differ")
            summary = {name: [summary_of(out_app, out_app, ident, team, team_name, signed)]}
        if options.get("uploadSymbols") and os.path.isdir(os.path.join(archive, "dSYMs")):
            log.append("gap: uploadSymbols is on and the archive has dSYMs, but Symbols/ is not produced (Apple's symbols tool has no Linux build)")
        if options.get("generateAppStoreInformation"): log.append("gap: generateAppStoreInformation is on, but AppStoreInfo.plist is not written")
        with open(os.path.join(export_path, "ExportOptions.plist"), "wb") as f: plistlib.dump(options, f, fmt=plistlib.FMT_XML)
        if "manifest" in options and not is_mac:
            with open(os.path.join(export_path, "manifest.plist"), "wb") as f: plistlib.dump(web_manifest(options["manifest"], info_of(out_app)), f, fmt=plistlib.FMT_XML)
        with open(os.path.join(export_path, "DistributionSummary.plist"), "wb") as f: plistlib.dump(summary, f, fmt=plistlib.FMT_XML)
        log.append(f"wrote {artifact}")
        with open(os.path.join(export_path, "Packaging.log"), "w") as f: f.write("\n".join(log) + "\n")
        return artifact, top.get("Name") or os.path.splitext(name)[0]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def load_identities(specs):
    out = []
    for s in specs:
        p12, _, pw = s.partition("=")
        if not pw: raise Refusal(f"--identity {p12}: give it as P12=PASSWORD_FILE")
        try: out.append(Identity(p12, pw))
        except S.Reject as r: raise Refusal(f"cannot read identity {os.path.basename(p12)}: {r}")
    return out


def load_profiles(d, root):
    if not d: return []
    out = []
    for p in sorted(glob.glob(os.path.join(d, "*.mobileprovision")) + glob.glob(os.path.join(d, "*.provisionprofile"))):
        try: out.append(Profile(p, root))
        except S.Reject as r: print(f"warning: skipping profile {os.path.basename(p)}: {r}", file=sys.stderr)
    return out


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__.split("\n")[0], prefix_chars="-")
    a.add_argument("-exportArchive", action="store_true", help="accepted for xcodebuild compatibility")
    a.add_argument("-archivePath", required=True); a.add_argument("-exportPath", required=True); a.add_argument("-exportOptionsPlist", required=True)
    a.add_argument("-allowProvisioningUpdates", action="store_true")
    a.add_argument("--identity", action="append", default=[]); a.add_argument("--profiles"); a.add_argument("--apple-root"); a.add_argument("--wwdr")
    a.add_argument("--rcodesign", default=os.environ.get("INIX_RCODESIGN")); a.add_argument("--timestamp-url", default="none")
    a.add_argument("--xcode", default="27.0", choices=("26.0", "27.0")); a.add_argument("--now"); a.add_argument("--signing-time")
    W.add_export_options(a)
    a = a.parse_args(argv)
    def date(s): d = datetime.datetime.fromisoformat(s.replace("Z", "+00:00")); return d if d.tzinfo else d.replace(tzinfo=datetime.timezone.utc)
    when = date(a.signing_time) if a.signing_time else None; now = date(a.now) if a.now else when or datetime.datetime.now(datetime.timezone.utc)
    try:
        opts = plistlib.load(open(a.exportOptionsPlist, "rb"))
        if a.allowProvisioningUpdates: opts["_allowProvisioningUpdates"] = True
        _, name = export(os.path.abspath(a.archivePath.rstrip("/")), a.exportPath, opts, load_identities(a.identity), load_profiles(a.profiles, a.apple_root),
                         a.rcodesign, now, a.wwdr, a.timestamp_url, a.apple_root, a.xcode, when, a.watch_stub, a.ios_sdk, a.watch_icon,
                         a.watch_container_id, a.watch_bundle_id)
    except Refusal as r:
        for x in r.all():
            print(f"error: exportArchive {x.line}")
            if x.hint and a.xcode != "26.0": print(f"  {x.hint}")
            print()
        print("** EXPORT FAILED **\n"); return RC_FAILED
    print(f"Exported {name} to: {os.path.abspath(a.exportPath)}\n** EXPORT SUCCEEDED **\n"); return 0


if __name__ == "__main__":
    sys.exit(main())
