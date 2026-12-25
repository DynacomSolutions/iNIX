#!/usr/bin/env python3
"""Build App Store artefacts WITH their nested bundles on Linux and sign them with the real Dynacom identity (8.INIX-286, 8.INIX-266, 8.INIX-179). No account access, only local signing.

  build.py build --work DIR --out DIR --rcodesign BIN [--variants a,b] [--no-child-profiles] [--state FILE]
  build.py --self-test

--work is the output of the 6.INIX-030..037 builds (the INIX-182 work directory): ios-ext/out/device/IOSExt.app, tvos-lab/out/device/TVLab.app, macos-lab/out/MacLab.app,
watch-companion/bundles/{device,sim}-companion/CompanionPhone.app, visionos-lab/out/device/VisionLab.app and watchos-lab/assets/watchos-26.0 (icons of the watch app).
Every bundle gets a bundle ID under dev.inix.throwaway (the only app record), the Info.plist keys App Store processing reads, its own App Store profile when one is stored
(DYNACOM_INIX_NESTED_<NAME>_PROFILE_BASE64; --no-child-profiles omits them to record Apple's refusal), and is signed deepest first: each nested bundle on its own, the root last.
Secrets come from ~/.secrets and are never printed; passwords reach rcodesign through 0600 files that are deleted afterwards. Writes OUT/manifest.json (no secrets).
"""
import argparse, base64, hashlib, json, os, plistlib, shutil, sys, tempfile
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "asc-upload"))
import ascup as A, build_artefacts as B
import assemble, signlib as S

BID = A.BUNDLE
IOS_STORE = "DYNACOM_INIX_THROWAWAY_STORE_PROFILE_BASE64"
DIST = "DYNACOM_INIX_APPLE_DISTRIBUTION"        # certificate that signs every iOS family bundle (the 8.INIX-220 identity)
MAC_APP = "INIX_THROWAWAY_MAC_APP"                # Mac App Distribution, from 8.INIX-274
MAC_STORE = "INIX_THROWAWAY_MAC_APPSTORE_PROFILE_BASE64"
TVOS_STORE = "DYNACOM_INIX_THROWAWAY_TVOS_STORE_PROFILE_BASE64"
# role of a nested item: child ID suffix, whether it is a bare executable, App Store profile type of its ID
SPECS = {
    "ios-ext": dict(plat="ios", src="ios-ext/out/device/IOSExt.app", kind="ipa", altool="ios", profile=IOS_STORE, ptype="IOS_APP_STORE",
                    nested={"PlugIns/Share.appex": "share", "PlugIns/Widget.appex": "widget", "PlugIns/NotificationService.appex": "notifsvc"}, drop=("PlugIns", "Frameworks")),
    "tvos": dict(plat="tvos", src="tvos-lab/out/device/TVLab.app", kind="ipa", altool="appletvos", profile=TVOS_STORE, ptype="TVOS_APP_STORE",
                 nested={"PlugIns/TopShelf.appex": "topshelf"}, drop=("PlugIns", "Frameworks")),
    "macos": dict(plat="macos", src="macos-lab/out/MacLab.app", kind="pkg", altool="macos", profile=MAC_STORE, ptype="MAC_APP_STORE",
                  nested={"Contents/XPCServices/LabXPCService.xpc": "xpc", "Contents/Library/LoginItems/LabLoginItem.app": "loginitem", "Contents/Helpers/lab-helper": "helper"},
                  drop=("Contents/PlugIns", "Contents/Frameworks", "Contents/XPCServices", "Contents/Library", "Contents/Helpers")),
    "companion": dict(plat="ios", src="watch-companion/bundles/device-companion/CompanionPhone.app", kind="ipa", altool="ios", profile=IOS_STORE, ptype="IOS_APP_STORE",
                      nested={"Watch/CompanionWatch.app": "watchkitapp"}, drop=("PlugIns", "Frameworks", "Watch")),
    # 8.INIX-179: simulator builds of the pair (watchsimulator slices, minos lowered to the VM's 26.0 runtimes). `watch_info` changes the watch app's keys to see what installs.
    "pair-companion": dict(plat="ios", src="watch-companion/bundles/sim-companion/CompanionPhone.app", kind="ipa", altool=None, profile=IOS_STORE, ptype="IOS_APP_STORE",
                           nested={"Watch/CompanionWatch.app": "watchkitapp"}, drop=("PlugIns", "Frameworks", "Watch"), sim=True),
    "pair-independent": dict(plat="ios", src="watch-companion/bundles/sim-independent/CompanionPhone.app", kind="ipa", altool=None, profile=IOS_STORE, ptype="IOS_APP_STORE",
                             nested={"Watch/CompanionWatch.app": "watchkitapp"}, drop=("PlugIns", "Frameworks", "Watch"), sim=True),
    "pair-watchonly": dict(plat="ios", src="watch-companion/bundles/sim-companion/CompanionPhone.app", kind="ipa", altool=None, profile=IOS_STORE, ptype="IOS_APP_STORE",
                           nested={"Watch/CompanionWatch.app": "watchkitapp"}, drop=("PlugIns", "Frameworks", "Watch"), sim=True, watch_info={"WKWatchOnly": True, "WKCompanionAppBundleIdentifier": None}),
    "pair-adhoc-companion": dict(plat="ios", src="watch-companion/bundles/sim-companion/CompanionPhone.app", kind="ipa", altool=None, profile=IOS_STORE, ptype="IOS_APP_STORE",
                                 nested={"Watch/CompanionWatch.app": "watchkitapp"}, drop=("PlugIns", "Frameworks", "Watch"), sim=True, adhoc=True, sim_ents={"get-task-allow": True}),
    "pair-adhoc-noents": dict(plat="ios", src="watch-companion/bundles/sim-companion/CompanionPhone.app", kind="ipa", altool=None, profile=IOS_STORE, ptype="IOS_APP_STORE",
                              nested={"Watch/CompanionWatch.app": "watchkitapp"}, drop=("PlugIns", "Frameworks", "Watch"), sim=True, adhoc=True),
    "pair-standin": dict(plat="ios", src="watch-companion/bundles/sim-companion/CompanionPhone.app", kind="ipa", altool=None, profile=IOS_STORE, ptype="IOS_APP_STORE",
                         nested={"Watch/CompanionWatch.app": "watchkitapp"}, drop=("PlugIns", "Frameworks", "Watch"), sim=True, adhoc=True, standin=True),
    "pair-standin-independent": dict(plat="ios", src="watch-companion/bundles/sim-independent/CompanionPhone.app", kind="ipa", altool=None, profile=IOS_STORE, ptype="IOS_APP_STORE",
                                     nested={"Watch/CompanionWatch.app": "watchkitapp"}, drop=("PlugIns", "Frameworks", "Watch"), sim=True, adhoc=True, standin=True),
    "pair-adhoc-independent": dict(plat="ios", src="watch-companion/bundles/sim-independent/CompanionPhone.app", kind="ipa", altool=None, profile=IOS_STORE, ptype="IOS_APP_STORE",
                                    nested={"Watch/CompanionWatch.app": "watchkitapp"}, drop=("PlugIns", "Frameworks", "Watch"), sim=True, adhoc=True, sim_ents={"get-task-allow": True}),
    "pair-real-noents": dict(plat="ios", src="watch-companion/bundles/sim-companion/CompanionPhone.app", kind="ipa", altool=None, profile=IOS_STORE, ptype="IOS_APP_STORE",
                             nested={"Watch/CompanionWatch.app": "watchkitapp"}, drop=("PlugIns", "Frameworks", "Watch"), sim=True, no_ents=True),
    "pair-mismatch": dict(plat="ios", src="watch-companion/bundles/sim-companion/CompanionPhone.app", kind="ipa", altool=None, profile=IOS_STORE, ptype="IOS_APP_STORE",
                          nested={"Watch/CompanionWatch.app": "watchkitapp"}, drop=("PlugIns", "Frameworks", "Watch"), sim=True, watch_info={"WKCompanionAppBundleIdentifier": "dev.inix.throwaway.other"}),
    # the legacy watch-only layout: an iPhone placeholder app that holds the watch app (WKWatchOnly, no companion key). altool has no watchOS platform, so this is the form it can read.
    "watchonly-stub": dict(plat="ios", src="watch-companion/bundles/device-companion/CompanionPhone.app", kind="ipa", altool="ios", profile=IOS_STORE, ptype="IOS_APP_STORE",
                           nested={"Watch/CompanionWatch.app": "watchkitapp"}, drop=("PlugIns", "Frameworks", "Watch"), watch_info={"WKWatchOnly": True, "WKCompanionAppBundleIdentifier": None},
                           root_info={"LSApplicationLaunchProhibited": True, "ITSWatchOnlyContainer": True}),   # Apple: the root bundle needs both keys when the watch app has WKWatchOnly
    "watchonly-plain": dict(plat="watchos", src="watch-companion/bundles/device-companion/CompanionPhone.app/Watch/CompanionWatch.app", kind="ipa", altool="watchos", profile=IOS_STORE,
                            ptype="IOS_APP_STORE", nested={}, drop=(), root_info={"WKWatchOnly": None}),
    "watchonly-indep": dict(plat="watchos", src="watch-companion/bundles/device-companion/CompanionPhone.app/Watch/CompanionWatch.app", kind="ipa", altool="watchos", profile=IOS_STORE,
                            ptype="IOS_APP_STORE", nested={}, drop=(), root_info={"WKWatchOnly": None, "WKRunsIndependentlyOfCompanionApp": True}),
    "watchonly": dict(plat="watchos", src="watch-companion/bundles/device-companion/CompanionPhone.app/Watch/CompanionWatch.app", kind="ipa", altool="watchos", profile=IOS_STORE,
                      ptype="IOS_APP_STORE", nested={}, drop=()),
    "visionos": dict(plat="visionos", src="visionos-lab/out/device/VisionLab.app", kind="ipa", altool="visionos", profile=IOS_STORE, ptype="IOS_APP_STORE", nested={}, drop=("PlugIns", "Frameworks")),
}
# macOS nested entitlements (App Sandbox is mandatory for the Mac App Store); the sandbox keys are the committed examples/macos-lab/Resources/*.entitlements without the hardened-runtime exception
MAC_ENTS = {"xpc": {"com.apple.security.app-sandbox": True, "com.apple.security.network.client": True},
            "loginitem": {"com.apple.security.app-sandbox": True},
            "helper": {"com.apple.security.app-sandbox": True, "com.apple.security.inherit": True}}
DT = {k: B.TOOLCHAIN[k] for k in ("DTCompiler",)}


def child_id(suffix): return f"{BID}.{suffix}"
def secret_key(suffix): return f"DYNACOM_INIX_NESTED_{suffix.upper()}_PROFILE_BASE64"


def stamp(info, bid, build, plat):
    """Identifier, versions and the toolchain keys on one bundle's Info.plist (the root also gets the display name and encryption key from B.reidentify). Apple's first answer on nested
    iOS and tvOS extensions asked for CFBundleDisplayName and UIRequiredDeviceCapabilities arm64 (docs/research/inix-286-nested-bundles.md)."""
    info = dict(info); info.update(CFBundleIdentifier=bid, CFBundleShortVersionString=B.VERSION, CFBundleVersion=str(build), **B.TOOLCHAIN)
    if plat == "macos": info.setdefault("LSMinimumSystemVersion", "27.0")
    elif info.get("DTPlatformName") != "watchos": info.setdefault("UIRequiredDeviceCapabilities", ["arm64"])
    info.setdefault("CFBundleDisplayName", info.get("CFBundleName", bid.rsplit(".", 1)[-1]))
    return info


def entitlements(plat, role, team, bid, profile=None):
    """The signed entitlements of one bundle: the iOS family always the identifiers (App Store processing refuses 'Missing Code Signing Entitlements' without them), the Mac only with a profile,
    plus the Mac sandbox keys of the role. A profile that does not cover `bid` is refused."""
    if profile is not None:
        got = profile["Entitlements"].get("application-identifier", profile["Entitlements"].get("com.apple.application-identifier"))
        if got not in (f"{team}.{bid}", f"{team}.*"): raise ValueError(f"profile covers {got}, not {team}.{bid}")
    if plat == "macos":
        e = dict(MAC_ENTS.get(role, {"com.apple.security.app-sandbox": True, "com.apple.security.files.user-selected.read-write": True, "com.apple.security.network.client": True}))
        if profile is not None: e.update({"com.apple.application-identifier": f"{team}.{bid}", "com.apple.developer.team-identifier": team})
        return e
    return {"application-identifier": f"{team}.{bid}", "com.apple.developer.team-identifier": team}


def main_exe(target):
    """The executable a signature of `target` sits in: the bundle's CFBundleExecutable (flat or Contents/MacOS), or the file itself."""
    if not os.path.isdir(target): return target
    for info, sub in (("Info.plist", ""), ("Contents/Info.plist", "Contents/MacOS/")):
        if os.path.isfile(os.path.join(target, info)): return os.path.join(target, sub + plistlib.load(open(os.path.join(target, info), "rb"))["CFBundleExecutable"])
    return target


def sign_one(sh, rcodesign, p12, pw, wwdr, ts, target, ents, tmp, ident=None):
    """One rcodesign call. A bundle is signed on its own (--exclude '**' keeps the nested signatures it already holds); a bare executable gets its identifier.
    10.INIX-578: with INIX_REPAGE16K=1 the signature is made without a timestamp (a timestamp token covers the CMS signature, which is redone), the code is rehashed in 16 KiB pages as Apple's
    codesign does and the CMS is rebuilt over the new CodeDirectories (cdflags.repage, cmsresign.py). Done per bundle, deepest first, so the parent's CodeResources seals the final bytes."""
    repage = os.environ.get("INIX_REPAGE16K") == "1"
    if repage: ts = "none"
    c = B.sign_cmd(rcodesign, p12, pw, wwdr, ts, None, target)
    pre = []
    if ents:
        ef = os.path.join(tmp, "e%d.plist" % len(os.listdir(tmp))); plistlib.dump(ents, open(ef, "wb"), fmt=plistlib.FMT_XML); c[c.index("--timestamp-url"):c.index("--timestamp-url")] = ["-e", ef]
    if os.path.isdir(target): pre = ["--exclude", "**"]
    elif ident: pre = ["--binary-identifier", ident]
    r = sh(c[:2] + pre + c[2:])
    if repage:
        sys.path.insert(0, os.path.join(os.path.dirname(HERE), "swiftbuild", "standins")); import cdflags, cmsresign
        exe = main_exe(target); cdflags.repage(exe); cmsresign.resign_file(exe, p12, pw)
    return r


def build_one(name, work, out, secrets, rcodesign, build, wwdr_dir, ts, tmp, child_profiles=True, sh=B.sh, lipo=None):
    sp = SPECS[name]; plat = sp["plat"]; mac = plat == "macos"; app = os.path.join(tmp, os.path.basename(sp["src"]))
    shutil.copytree(os.path.join(work, sp["src"]), app, symlinks=True)
    root = os.path.join(app, "Contents") if mac else app
    for dp, dn, _ in os.walk(app):
        if "_CodeSignature" in dn: shutil.rmtree(os.path.join(dp, "_CodeSignature"))
    keep = {os.path.join(app, k) for k in sp["nested"]}
    for d in sp["drop"]:   # drop every nested item the variant does not name (each would need its own bundle ID and profile)
        p = os.path.join(app, d)
        if not os.path.isdir(p): continue
        for e in sorted(os.listdir(p)):
            q = os.path.join(p, e)
            if q not in keep and not any(k.startswith(q + os.sep) for k in keep): shutil.rmtree(q) if os.path.isdir(q) else os.remove(q)
        if not os.listdir(p): os.rmdir(p)
    ip = os.path.join(root, "Info.plist"); info = plistlib.load(open(ip, "rb"))
    if plat == "watchos":   # the watch app on its own: no companion, Xcode's watch-only keys
        info = stamp(info, BID, build, plat); info.pop("WKCompanionAppBundleIdentifier", None); info.pop("WKRunsIndependentlyOfCompanionApp", None); info["WKWatchOnly"] = True; info["ITSAppUsesNonExemptEncryption"] = False

    else:
        info = B.reidentify(info, plat, build)
        if plat == "ios" and "UILaunchScreen" not in info and "UILaunchStoryboardName" not in info: info["UILaunchScreen"] = {}
    for k, v in sp.get("root_info", {}).items(): info.pop(k, None) if v is None else info.__setitem__(k, v)
    plistlib.dump(info, open(ip, "wb"), fmt=plistlib.FMT_XML)
    if plat in ("tvos", "visionos", "macos"): B.add_icons(plat, app, root, tmp, B.sh)
    elif plat == "ios" and not sp.get("sim") and not os.path.exists(os.path.join(app, "Assets.car")):   # the companion phone app has no icon of its own: the extension lab's catalogue and keys
        src = os.path.join(work, SPECS["ios-ext"]["src"]); shutil.copy(os.path.join(src, "Assets.car"), app)
        ii = plistlib.load(open(os.path.join(src, "Info.plist"), "rb")); info = plistlib.load(open(ip, "rb")); info.update({k: ii[k] for k in ("CFBundleIcons", "CFBundleIcons~ipad")}); plistlib.dump(info, open(ip, "wb"), fmt=plistlib.FMT_XML)
    if plat == "watchos":
        if not os.path.exists(os.path.join(app, "Assets.car")): add_watch_icon(work, app)
        make_watch_fat(work, app, info["CFBundleExecutable"], lipo)
    team = None; profs = {}
    ptag = "embedded.provisionprofile" if mac else "embedded.mobileprovision"
    # (relative path, bundle id, role, profile key)
    items = [(rel, child_id(suf), suf, secret_key(suf)) for rel, suf in sp["nested"].items()]
    for rel, bid, suf, key in items:
        p = os.path.join(app, rel); isdir = os.path.isdir(p); nroot = os.path.join(p, "Contents") if mac and isdir else p
        if isdir:
            nip = os.path.join(nroot, "Info.plist"); ni = stamp(plistlib.load(open(nip, "rb")), bid, build, plat)
            if "WKCompanionAppBundleIdentifier" in ni: ni["WKCompanionAppBundleIdentifier"] = BID   # the watch app names the iPhone app by its new ID
            for k, v in sp.get("watch_info", {}).items(): ni.pop(k, None) if v is None else ni.__setitem__(k, v)
            plistlib.dump(ni, open(nip, "wb"), fmt=plistlib.FMT_XML)
            if ni.get("DTPlatformName") == "watchos":
                if not os.path.exists(os.path.join(p, "Assets.car")): add_watch_icon(work, p)
                make_watch_fat(work, p, ni["CFBundleExecutable"], lipo)
        if child_profiles and key in secrets and not sp.get("adhoc"):
            if mac and not isdir: raise ValueError("a bare executable cannot hold a profile")
            pf = os.path.join(nroot, ptag); A.write_private(pf, base64.b64decode(secrets[key])); os.chmod(pf, 0o644); profs[rel] = S.decode_profile(pf, None)
    if sp.get("sim"): lower_min_os(app)   # before signing: it patches Mach-O load commands
    B.normalise_modes(app)
    if sp.get("adhoc"):   # what Xcode does for a simulator build: ad hoc, no profile, no restricted entitlements (the host's AMFI refuses a launch with them: 8.INIX-179)
        order = []; ef = os.path.join(tmp, "sim.plist"); plistlib.dump(sp.get("sim_ents", {}), open(ef, "wb"), fmt=plistlib.FMT_XML)   # replaces any entitlements an earlier signature left behind
        ea = ["-e", ef] if sp.get("sim_ents", {}) else []
        if sp.get("standin"):   # the iNIX codesign stand-in (scripts/swiftbuild/standins/codesign.py), as Swift Build calls it: one call per bundle, 16 KiB pages, Apple's default identifiers
            st = ["python3", "-I", os.path.join(os.path.dirname(HERE), "swiftbuild/standins/codesign.py"), "--force", "--sign", "-"] + (["--entitlements", ef] if ea else [])
            os.environ["INIX_RCODESIGN"] = rcodesign
            for rel in sorted(sp["nested"], key=lambda r: -r.count("/")): order.append(rel); sh(st + [os.path.join(app, rel)])
            sh(st + [app]); order.append("")
        else:
            for rel in sorted(sp["nested"], key=lambda r: -r.count("/")): order.append(rel); sh([rcodesign, "sign", "--exclude", "**"] + ea + [os.path.join(app, rel)])
            sh([rcodesign, "sign", "--exclude", "**"] + ea + [app]); order.append("")
        f = assemble.make_ipa(app, os.path.join(out, name + ".ipa"))
        return {"name": name, "file": os.path.relpath(f, out), "sha256": hashlib.sha256(open(f, "rb").read()).hexdigest(), "size": os.path.getsize(f), "version": B.VERSION, "build": str(build),
                "altool": None, "signing_order": order, "bundle_ids": {rel or ".": (BID if not rel else child_id(sp["nested"][rel])) for rel in order}, "profiles": [], "child_profiles": False}
    pk = sp["profile"]
    if pk not in secrets: raise KeyError(pk + " is missing from ~/.secrets")
    pf = os.path.join(root, ptag); A.write_private(pf, base64.b64decode(secrets[pk])); os.chmod(pf, 0o644); pd = S.decode_profile(pf, None); team = pd["TeamIdentifier"][0]   # 10.INIX-592: 0600 here made App Store processing refuse the macOS package (90255), which altool had accepted
    pre, p12n = (MAC_APP, "app") if mac else (DIST, "dist")
    p12, pw = os.path.join(tmp, p12n + ".p12"), os.path.join(tmp, p12n + ".pw")
    A.write_private(p12, base64.b64decode(secrets[pre + "_P12_BASE64"])); A.write_private(pw, secrets[pre + "_P12_PASSWORD"])
    leaf = sh(["openssl", "pkcs12", "-in", p12, "-passin", "file:" + pw, "-clcerts", "-nokeys"]); wwdr = B.pick_wwdr(leaf, wwdr_dir, sh)
    order = []
    for rel, bid, suf, key in sorted(items, key=lambda i: -i[0].count("/")):   # deepest first, then the root
        e = {} if sp.get("no_ents") else entitlements(plat, suf, team, bid, profs.get(rel)); order.append(rel)
        sign_one(sh, rcodesign, p12, pw, wwdr, ts, os.path.join(app, rel), e, tmp, ident=bid)
    sign_one(sh, rcodesign, p12, pw, wwdr, ts, app, {} if sp.get("no_ents") else entitlements(plat, "app", team, BID, pd), tmp); order.append("")
    base = f"{BID}-{name}-{B.VERSION}-{build}"; o = os.path.join(out, name); os.makedirs(o, exist_ok=True)
    if sp["kind"] == "ipa":
        f = assemble.make_ipa(app, os.path.join(o, base + ".ipa"))
    else:
        raw = os.path.join(tmp, "unsigned.pkg"); assemble.make_macos_pkg(app, raw, B.VERSION, min_os=info["LSMinimumSystemVersion"])
        ip12, ipw = os.path.join(tmp, "inst.p12"), os.path.join(tmp, "inst.pw"); A.write_private(ip12, base64.b64decode(secrets["INIX_THROWAWAY_MAC_INSTALLER_P12_BASE64"])); A.write_private(ipw, secrets["INIX_THROWAWAY_MAC_INSTALLER_P12_PASSWORD"])
        il = sh(["openssl", "pkcs12", "-in", ip12, "-passin", "file:" + ipw, "-clcerts", "-nokeys"]); f = os.path.join(o, base + ".pkg")
        sh(B.sign_cmd(rcodesign, ip12, ipw, B.pick_wwdr(il, wwdr_dir, sh), ts, None, raw, f))
    return {"name": name, "file": os.path.relpath(f, out), "sha256": hashlib.sha256(open(f, "rb").read()).hexdigest(), "size": os.path.getsize(f), "version": B.VERSION, "build": str(build),
            "altool": sp["altool"], "signing_order": order, "bundle_ids": {rel or ".": (BID if not rel else child_id(sp["nested"][rel])) for rel in order},
            "profiles": sorted(profs) + ["."], "child_profiles": bool(profs)}


def make_watch_fat(work, app, exe, lipo):
    """App Store processing requires arm64_32 in a watchOS app ('Missing architecture'): merge the 7.INIX-036 arm64 and arm64_32 executables into one fat file."""
    if lipo is None: return
    o = os.path.join(work, "watch-companion/out"); B.sh([lipo, "-create", os.path.join(o, "watch-dev-arm64_32/CompanionWatch"), os.path.join(o, "watch-dev-arm64/CompanionWatch"), "-output", os.path.join(app, exe)])


def add_watch_icon(work, app):
    """The watch app's Assets.car and CFBundleIcons from the 7.INIX-035 catalogue compiled by the actool stand-in."""
    d = os.path.join(work, "watchos-lab/assets/watchos-26.0"); shutil.copy(os.path.join(d, "Assets.car"), app)
    ip = os.path.join(app, "Info.plist"); i = plistlib.load(open(ip, "rb")); i["CFBundleIcons"] = plistlib.load(open(os.path.join(d, "partial.plist"), "rb"))["CFBundleIcons"]; plistlib.dump(i, open(ip, "wb"), fmt=plistlib.FMT_XML)


def lower_min_os(app, target="26.0"):
    """Simulator runtimes on the VM are 26.0: lower MinimumOSVersion and the Mach-O minos where higher, as 8.INIX-041 does (nothing is recompiled; done before signing is not possible
    for the Mach-O, so callers sign a copy whose executables are patched first)."""
    sys.path.insert(0, os.path.join(os.path.dirname(HERE), "install")); import artefacts
    artefacts.lower_min_os(app, target)


def build(a):
    secrets = A.read_secrets(A.SECRETS, ("INIX_THROWAWAY_", "DYNACOM_INIX_"))
    wwdr = os.path.join(A.KEYDIR, "pub")
    if not os.path.isdir(wwdr): A.R.fetch_ca(wwdr)
    os.makedirs(a.out, exist_ok=True); n = B.next_build(a.state); res = []; rc = 0
    for name in a.variants.split(","):
        t = tempfile.mkdtemp(dir=a.out, prefix=".work-")
        try: r = build_one(name, a.work, a.out, secrets, a.rcodesign, n, wwdr, a.timestamp_url, t, not a.no_child_profiles, lipo=a.llvm_lipo or None); res.append(r); A.say("build " + name, True, f"{r['file']} {r['size']} bytes build={n}")
        except Exception as e: A.say("build " + name, False, f"{type(e).__name__}: {str(e)[:300]}"); rc = 1
        finally: shutil.rmtree(t, ignore_errors=True)
    json.dump(res, open(os.path.join(a.out, "manifest.json"), "w"), indent=1); return rc


def self_test():
    import subprocess, zipfile
    # identifiers: every child ID is under dev.inix.throwaway and unique, every variant's nested item is dropped or kept by name
    ids = [child_id(s) for sp in SPECS.values() if not sp.get("sim") for s in sp["nested"].values()]
    assert all(i.startswith(BID + ".") for i in ids) and len(set(ids)) == 8
    assert secret_key("share") == "DYNACOM_INIX_NESTED_SHARE_PROFILE_BASE64"
    # entitlements: identifiers only with a covering profile; a profile for another id is refused; the Mac roles keep the sandbox
    prof = {"Entitlements": {"application-identifier": "T1." + child_id("share")}}
    assert entitlements("ios", "share", "T1", child_id("share"), prof) == {"application-identifier": "T1." + child_id("share"), "com.apple.developer.team-identifier": "T1"}
    assert entitlements("ios", "share", "T1", child_id("share")) == {"application-identifier": "T1." + child_id("share"), "com.apple.developer.team-identifier": "T1"}
    try: entitlements("ios", "share", "T1", child_id("widget"), prof); raise SystemExit("profile for another id accepted")
    except ValueError: pass
    assert entitlements("macos", "helper", "T1", child_id("helper")) == {"com.apple.security.app-sandbox": True, "com.apple.security.inherit": True}
    assert entitlements("macos", "xpc", "T1", child_id("xpc"), {"Entitlements": {"com.apple.application-identifier": "T1.*"}})["com.apple.application-identifier"] == "T1." + child_id("xpc")
    # stamp
    i = stamp({"CFBundleIdentifier": "x"}, child_id("share"), 9, "ios"); assert i["CFBundleIdentifier"] == child_id("share") and i["CFBundleVersion"] == "9" and i["DTSDKBuild"]
    # signing order and per-bundle profile with a recorded signer
    d = tempfile.mkdtemp(dir=HERE, prefix="selftest-")
    try:
        calls = []
        def fake(argv, inp=None):
            if os.path.basename(argv[0]) == "rcodesign": calls.append(argv); return b""
            if argv[0] == "openssl" and argv[1] == "pkcs12": return b"leaf"
            raise AssertionError(argv)
        B.pick_wwdr = lambda leaf, w, run: "wwdr.cer"
        app = os.path.join(d, "work/x/Host.app"); os.makedirs(app + "/PlugIns/Share.appex"); os.makedirs(app + "/PlugIns/Other.appex"); os.makedirs(app + "/Watch")
        plistlib.dump({"CFBundleIdentifier": "a"}, open(app + "/Info.plist", "wb")); plistlib.dump({"CFBundleIdentifier": "b"}, open(app + "/PlugIns/Share.appex/Info.plist", "wb"))
        open(app + "/Host", "w").write("x"); open(app + "/Assets.car", "w").write("x")
        def profile(bid):
            plistlib.dump({"TeamIdentifier": ["T1"], "Entitlements": {"application-identifier": "T1." + bid}}, open(d + "/p.plist", "wb"))
            subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", d + "/k", "-out", d + "/c", "-subj", "/CN=x", "-days", "2"], capture_output=True, check=True)
            subprocess.run(["openssl", "cms", "-sign", "-nodetach", "-binary", "-outform", "DER", "-in", d + "/p.plist", "-signer", d + "/c", "-inkey", d + "/k", "-out", d + "/p.prof"], capture_output=True, check=True)
            return base64.b64encode(open(d + "/p.prof", "rb").read()).decode()
        SPECS["t"] = dict(plat="ios", src="x/Host.app", kind="ipa", altool="ios", profile="P", ptype="IOS_APP_STORE", nested={"PlugIns/Share.appex": "share"}, drop=("PlugIns", "Frameworks", "Watch"))
        sec = {"P": profile(BID), secret_key("share"): profile(child_id("share")), DIST + "_P12_BASE64": "AA==", DIST + "_P12_PASSWORD": "pw"}
        out = os.path.join(d, "out"); os.makedirs(out); t = os.path.join(d, "tmp"); os.makedirs(t)
        # B.TOOLCHAIN needs no tool; reidentify needs UIRequiredDeviceCapabilities-free input only
        r = build_one("t", os.path.join(d, "work"), out, sec, "rcodesign", 7, "w", "none", t, True, sh=fake)
        assert r["signing_order"] == ["PlugIns/Share.appex", ""] and r["bundle_ids"] == {"PlugIns/Share.appex": child_id("share"), ".": BID} and r["child_profiles"], r
        assert calls[0][-1].endswith("Share.appex") and "--exclude" in calls[0] and calls[1][-1].endswith("Host.app") and len(calls) == 2
        z = zipfile.ZipFile(os.path.join(out, r["file"])); n = z.namelist()
        assert "Payload/Host.app/embedded.mobileprovision" in n and "Payload/Host.app/PlugIns/Share.appex/embedded.mobileprovision" in n and not any("Other.appex" in x for x in n)
        assert plistlib.loads(z.read("Payload/Host.app/PlugIns/Share.appex/Info.plist"))["CFBundleIdentifier"] == child_id("share")
        # without child profiles the appex carries none but is still signed with its identifiers
        calls.clear(); shutil.rmtree(t); os.makedirs(t); r = build_one("t", os.path.join(d, "work"), out, sec, "rcodesign", 8, "w", "none", t, False, sh=fake)
        assert not r["child_profiles"] and "-e" in calls[0] and "-e" in calls[1]
        assert "embedded.mobileprovision" not in " ".join(zipfile.ZipFile(os.path.join(out, r["file"])).namelist()).replace("Host.app/embedded.mobileprovision", "")
        # a simulator build is signed ad hoc, deepest first, with no key, profile or entitlements
        SPECS["t2"] = dict(SPECS["t"], adhoc=True, sim_ents={"get-task-allow": True}); calls.clear(); shutil.rmtree(t); os.makedirs(t); r = build_one("t2", os.path.join(d, "work"), out, sec, "rcodesign", 9, "w", "none", t, True, sh=fake)
        assert [c[-1].rsplit("/", 1)[-1] for c in calls] == ["Share.appex", "Host.app"] and not any("--p12-file" in c for c in calls) and all("-e" in c for c in calls) and r["signing_order"] == ["PlugIns/Share.appex", ""] and not r["profiles"]
        assert "embedded.mobileprovision" not in " ".join(zipfile.ZipFile(os.path.join(out, r["file"])).namelist())
        SPECS["t2"] = dict(SPECS["t"], adhoc=True); calls.clear(); shutil.rmtree(t); os.makedirs(t); build_one("t2", os.path.join(d, "work"), out, sec, "rcodesign", 10, "w", "none", t, True, sh=fake)
        assert len(calls) == 2 and not any("-e" in c for c in calls)   # no simulator entitlements: no -e at all
        print("self-test nested-store build: child ids, entitlements, stamping, deepest-first signing, per-bundle profiles, dropped bundles, ad hoc simulator signing pass")
    finally: shutil.rmtree(d, ignore_errors=True); SPECS.pop("t", None); SPECS.pop("t2", None)


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: self_test(); sys.exit(0)
    ap = argparse.ArgumentParser(); sp = ap.add_subparsers(dest="cmd", required=True); b = sp.add_parser("build")
    b.add_argument("--work", required=True); b.add_argument("--out", required=True); b.add_argument("--rcodesign", required=True)
    b.add_argument("--variants", default=",".join(k for k in SPECS if not k.startswith("pair-"))); b.add_argument("--no-child-profiles", action="store_true")
    b.add_argument("--llvm-lipo", default=os.environ.get("INIX_LLVM_LIPO", "llvm-lipo"), help="llvm-lipo, to merge the watch app arm64 and arm64_32 slices; default $INIX_LLVM_LIPO or the PATH")
    b.add_argument("--state", default=os.path.join(A.KEYDIR, "build-number-286.json")); b.add_argument("--timestamp-url", default="http://timestamp.apple.com/ts01")
    sys.exit(build(ap.parse_args()))
