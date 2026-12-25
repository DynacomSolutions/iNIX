#!/usr/bin/env python3
"""Device-signed IPAs for Apple's tools to judge (8.INIX-263, 8.INIX-264). Linux only; no Apple account call, secrets are read from ~/.secrets and never printed.

  accept_build.py build --rcodesign BIN --out DIR [--src DIR]
  accept_build.py --self-test

Starts from the 8.INIX-041 device IPAs (examples/install-artefacts) and writes DIR/<platform>-<variant>--<altool type>.ipa, all at minimum OS 26.0 so the VM's 26.0 simulators can judge them:
  fake-development  throwaway chain, development profile with a device list, get-task-allow (the 041 build, repackaged for 26.0, extensions kept)
  fake-adhoc        throwaway chain, distribution profile with a device list, no get-task-allow
  real-development  the real Apple Development certificate, get-task-allow, NO profile (a development profile needs a registered device and the team has none)
  real-adhoc        the real Apple Distribution certificate, no get-task-allow, NO profile (an ad hoc profile needs devices too)
  real-store        the real Apple Distribution certificate and the App Store profile of dev.inix.throwaway: the one profile type the team can make, so the control
The real-* IPAs use the only app record (dev.inix.throwaway), no extensions. Writes DIR/manifest.json.
"""
import argparse, base64, hashlib, json, os, plistlib, shutil, sys, tempfile
HERE = os.path.dirname(os.path.realpath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [os.path.join(REPO, "scripts/asc-upload"), os.path.join(REPO, "scripts/signing"), os.path.join(REPO, "scripts/bundle"), HERE]
import ascup as A, build_artefacts as B, artefacts as X, assemble, signlib as S

PLATS = (("iphoneos", "iphoneos-development.ipa", "ios", "ios"), ("appletvos", "appletvos-development.ipa", "tvos", "appletvos"))  # platform, source IPA, build_artefacts plat, altool type
REAL = {"real-development": ("DYNACOM_INIX_APPLE_DEVELOPMENT", True), "real-adhoc": ("DYNACOM_INIX_APPLE_DISTRIBUTION", False), "real-store": ("DYNACOM_INIX_APPLE_DISTRIBUTION", False)}
STORE = {"iphoneos": "DYNACOM_INIX_THROWAWAY_STORE_PROFILE_BASE64", "appletvos": "DYNACOM_INIX_THROWAWAY_TVOS_STORE_PROFILE_BASE64"}


def ents(team, bid, task_allow):
    e = {"application-identifier": f"{team}.{bid}", "com.apple.developer.team-identifier": team}
    if task_allow: e["get-task-allow"] = True
    return e


def fresh(src, work, name):
    """Unpack the 041 IPA, drop its signatures, minimum OS 26.0."""
    d = os.path.join(work, name); os.makedirs(d); app = X.unpack(src, d)
    for dp, dn, _ in os.walk(app):
        if "_CodeSignature" in dn: shutil.rmtree(os.path.join(dp, "_CodeSignature"))
    X.lower_min_os(app, "26.0"); return app


def build(a):
    secrets = A.read_secrets(A.SECRETS, ("DYNACOM_INIX_",)); rc = os.path.abspath(a.rcodesign); out = os.path.abspath(a.out); os.makedirs(out, exist_ok=True)
    work = tempfile.mkdtemp(dir=out, prefix=".work-"); os.chmod(work, 0o700); F = X.Factory(os.path.join(work, "id"), rc); res = []
    wwdr = os.path.join(A.KEYDIR, "pub")
    if not os.path.isdir(wwdr): A.R.fetch_ca(wwdr)
    build_no = B.next_build(a.state)
    try:
        for plat, srcipa, bplat, altool in PLATS:
            src = os.path.join(a.src, srcipa)
            for variant, prof in (("fake-development", "development"), ("fake-adhoc", "ad-hoc")):
                app = fresh(src, work, f"{plat}-{variant}"); F.sign(app, prof, F.profile(prof, plat)); f = assemble.make_ipa(app, os.path.join(out, f"{plat}-{variant}--{altool}.ipa")); res.append((plat, variant, f))
            for variant, (pre, task_allow) in REAL.items():
                app = fresh(src, work, f"{plat}-{variant}"); shutil.rmtree(os.path.join(app, "PlugIns"), ignore_errors=True)
                if os.path.exists(os.path.join(app, "embedded.mobileprovision")): os.remove(os.path.join(app, "embedded.mobileprovision"))
                ip = os.path.join(app, "Info.plist"); info = B.reidentify(plistlib.load(open(ip, "rb")), bplat, build_no); plistlib.dump(info, open(ip, "wb"), fmt=plistlib.FMT_XML)
                if bplat == "tvos": B.add_icons(bplat, app, app, os.path.join(work, f"{plat}-{variant}"), B.sh)
                p12, pw = os.path.join(work, pre + ".p12"), os.path.join(work, pre + ".pw")
                if not os.path.exists(p12): A.write_private(p12, base64.b64decode(secrets[pre + "_P12_BASE64"])); A.write_private(pw, secrets[pre + "_P12_PASSWORD"])
                team = secrets["DYNACOM_INIX_APPLE_TEAM_ID"]
                if variant == "real-store":
                    pf = os.path.join(app, "embedded.mobileprovision"); A.write_private(pf, base64.b64decode(secrets[STORE[plat]])); pd = S.decode_profile(pf, None)
                    assert pd["Entitlements"]["application-identifier"] == f"{team}.{A.BUNDLE}", "profile does not cover dev.inix.throwaway"
                ef = os.path.join(work, f"{plat}-{variant}.ent"); plistlib.dump(ents(team, A.BUNDLE, task_allow), open(ef, "wb"), fmt=plistlib.FMT_XML)
                leaf = B.sh(["openssl", "pkcs12", "-in", p12, "-passin", "file:" + pw, "-clcerts", "-nokeys"]); B.normalise_modes(app)
                B.sh(B.sign_cmd(rc, p12, pw, B.pick_wwdr(leaf, wwdr, B.sh), a.timestamp_url, ef, app))
                f = assemble.make_ipa(app, os.path.join(out, f"{plat}-{variant}--{altool}.ipa")); res.append((plat, variant, f))
    finally: shutil.rmtree(work, ignore_errors=True)
    m = [{"platform": p, "variant": v, "file": os.path.basename(f), "sha256": hashlib.sha256(open(f, "rb").read()).hexdigest(), "size": os.path.getsize(f)} for p, v, f in res]
    json.dump(m, open(os.path.join(out, "manifest.json"), "w"), indent=1)
    for r in m: print(f"{r['file']} {r['size']} bytes")


def self_test():
    assert ents("T", "a.b", True) == {"application-identifier": "T.a.b", "com.apple.developer.team-identifier": "T", "get-task-allow": True}
    assert "get-task-allow" not in ents("T", "a.b", False)
    assert set(REAL) == {"real-development", "real-adhoc", "real-store"} and all(STORE[p] for p, *_ in PLATS)
    print("accept_build self-test ok")


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--self-test", action="store_true"); sp = ap.add_subparsers(dest="cmd"); b = sp.add_parser("build")
    b.add_argument("--rcodesign", required=True); b.add_argument("--out", required=True); b.add_argument("--src", default=os.path.join(REPO, "examples/install-artefacts"))
    b.add_argument("--state", default=os.path.join(A.KEYDIR, "build-number-263.json")); b.add_argument("--timestamp-url", default="http://timestamp.apple.com/ts01")
    a = ap.parse_args()
    if a.self_test: return self_test()
    return build(a) or 0


if __name__ == "__main__": sys.exit(main())
