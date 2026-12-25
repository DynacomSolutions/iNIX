#!/usr/bin/env python3
"""11.INIX-548: the ad hoc signing step the scaffold harnesses share (the part scripts/ios-ext/run.py did by hand).

  sign_app(run, repo, rcodesign, tid, app, signed_dir, nested=(), entitlements=None, nested_entitlements=None) -> bool

Copies `app` to `signed_dir`, signs every nested bundle (path relative to the app) and then the app ad hoc through the INIX-121 codesign stand-in, and checks each
signature with scripts/signing/adhoc.py (page hashes, sealed resources, special slots). `run(command_id, argv)` is the harness's command recorder; the ids are
`<tid>-sign-<name>` and `<tid>-adhoc-<name>`, which the harnesses' `signing` stage selects. Returns True when every step exited 0. No certificate, no profile.
"""
import os, plistlib, shutil, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import siments  # noqa: E402


def main_exe(bundle):
    """Main executable of a bundle (macOS layout or flat)."""
    mac = os.path.isdir(f"{bundle}/Contents")
    info = plistlib.load(open(f"{bundle}/Contents/Info.plist" if mac else f"{bundle}/Info.plist", "rb"))
    return f"{bundle}/Contents/MacOS/{info['CFBundleExecutable']}" if mac else f"{bundle}/{info['CFBundleExecutable']}"


def ents_for(bundle, ents):
    """11.INIX-602: the entitlements file to sign `bundle` with. A simulator executable that links its entitlements (scripts/signing/siments.py) is signed
    without them, as Xcode does; the simulator refuses to spawn one whose signature carries them (8.INIX-424, the 11.INIX-573 persist_net launch)."""
    return siments.sign_entitlements(main_exe(bundle), ents) if ents else None


# macOS entitlements AMFI accepts only with a provisioning profile that grants them (taskgated-helper "no eligible provisioning profiles found", amfid -413
# "No matching profile found", SIGKILL at exec; the 11.INIX-573 persist_net launch). The App Sandbox, app-group and file/network sandbox keys need none.
PROFILE_ONLY = ("keychain-access-groups", "com.apple.application-identifier", "com.apple.developer.", "com.apple.security.application-groups.")


def needs_profile(bundle, ents):
    """11.INIX-602: the entitlements of a macOS bundle that need an embedded provisioning profile it does not have (empty for iOS-family bundles)."""
    if not ents or not os.path.isdir(f"{bundle}/Contents") or os.path.isfile(f"{bundle}/Contents/embedded.provisionprofile"): return []
    return sorted(k for k in plistlib.load(open(ents, "rb")) if k.startswith(PROFILE_ONLY))


def expand_prefix(ents, out_dir, team):
    """11.INIX-602: Xcode replaces $(AppIdentifierPrefix) and $(TeamIdentifierPrefix) in the entitlements with the signing team ID and a dot. Returns the
    path of an expanded copy, or `ents` unchanged when it names neither or no team is known (an ad hoc signature has no team)."""
    if not ents or not team: return ents
    raw = open(ents, "rb").read()
    if b"$(AppIdentifierPrefix)" not in raw and b"$(TeamIdentifierPrefix)" not in raw: return ents
    os.makedirs(out_dir, exist_ok=True); out = os.path.join(out_dir, os.path.basename(ents))
    open(out, "wb").write(raw.replace(b"$(AppIdentifierPrefix)", team.encode() + b".").replace(b"$(TeamIdentifierPrefix)", team.encode() + b"."))
    return out


def sign_app(run, repo, rcodesign, tid, app, signed_dir, nested=(), entitlements=None, nested_entitlements=None):
    shutil.rmtree(signed_dir, ignore_errors=True)
    shutil.copytree(app, signed_dir, symlinks=True)
    cs = [sys.executable, "-I", f"{repo}/scripts/swiftbuild/standins/codesign.py", "--force", "--sign", "-"]
    ok = True
    for rel in nested:
        n = os.path.basename(rel).rsplit(".", 1)[0]
        e = ents_for(f"{signed_dir}/{rel}", nested_entitlements); ents = ["--entitlements", e] if e else []
        ok = run(f"{tid}-sign-{n}", [*cs, *ents, f"{signed_dir}/{rel}"])[0].returncode == 0 and ok
    e = ents_for(signed_dir, entitlements); ents = ["--entitlements", e] if e else []
    ok = run(f"{tid}-sign-app", [*cs, *ents, signed_dir])[0].returncode == 0 and ok
    for rel in ("", *nested):
        p = f"{signed_dir}/{rel}" if rel else signed_dir
        info = plistlib.load(open(f"{p}/Contents/Info.plist" if os.path.isdir(f"{p}/Contents") else f"{p}/Info.plist", "rb"))
        n = os.path.basename(rel).rsplit(".", 1)[0] if rel else "app"
        ok = run(f"{tid}-adhoc-{n}", [sys.executable, "-I", f"{repo}/scripts/signing/adhoc.py", "--rcodesign", rcodesign, "--executable", info["CFBundleExecutable"], p])[0].returncode == 0 and ok
    if ok and os.environ.get("INIX_SIGN_IDENTITY"):
        ok = identity_sign(run, repo, rcodesign, tid, app, signed_dir + "-id", nested, entitlements, nested_entitlements)
    return ok


def identity_sign(run, repo, rcodesign, tid, app, out_dir, nested=(), entitlements=None, nested_entitlements=None):
    """11.INIX-559: the same bundle signed with the Dynacom Apple Development identity named by INIX_SIGN_IDENTITY (certificate SHA-1; the p12 and its password file come from
    INIX_CODESIGN_P12 and INIX_CODESIGN_P12_PASSWORD_FILE, see scripts/signing/identity.py). Command ids `<tid>-sign-id-<name>` and `<tid>-sign-id-check-<name>`; the check is that
    rcodesign reads a CMS signature made by an `Apple Development` certificate, not an ad hoc one. Apple's own verdict (codesign --verify --deep --strict) comes from the Mac oracle."""
    ident = os.environ["INIX_SIGN_IDENTITY"]
    shutil.rmtree(out_dir, ignore_errors=True)
    shutil.copytree(app, out_dir, symlinks=True)
    cs = [sys.executable, "-I", f"{repo}/scripts/swiftbuild/standins/codesign.py", "--force", "--sign", ident, "--timestamp=none"]
    ok = True
    team = os.environ.get("INIX_SIGN_TEAM"); xd = tempfile.mkdtemp(prefix="inix-ents-")
    entitlements, nested_entitlements = expand_prefix(entitlements, f"{xd}/app", team), expand_prefix(nested_entitlements, f"{xd}/nested", team)
    for rel in nested:
        n = os.path.basename(rel).rsplit(".", 1)[0]
        e = ents_for(f"{out_dir}/{rel}", nested_entitlements); ents = ["--entitlements", e] if e else []
        ok = run(f"{tid}-sign-id-{n}", [*cs, *ents, f"{out_dir}/{rel}"])[0].returncode == 0 and ok
    e = ents_for(out_dir, entitlements); ents = ["--entitlements", e] if e else []
    if (np := needs_profile(out_dir, e)): print(f"stage: warning: {out_dir}: {np} need a provisioning profile on macOS; without Contents/embedded.provisionprofile AMFI kills the app at launch", file=sys.stderr)
    ok = run(f"{tid}-sign-id-app", [*cs, *ents, out_dir])[0].returncode == 0 and ok
    shutil.rmtree(xd, ignore_errors=True)
    for rel in ("", *nested):
        p = f"{out_dir}/{rel}" if rel else out_dir
        n = os.path.basename(rel).rsplit(".", 1)[0] if rel else "app"
        ok = run(f"{tid}-sign-id-check-{n}", [sys.executable, "-I", f"{repo}/scripts/signing/stage.py", "check-identity", rcodesign, p])[0].returncode == 0 and ok
    return ok


def check_identity(rcodesign, bundle):
    """Exit 0 when the main executable of `bundle` carries a CMS signature of an Apple Development certificate and is not ad hoc."""
    p = f"{bundle}/Contents/Info.plist" if os.path.isdir(f"{bundle}/Contents") else f"{bundle}/Info.plist"
    exe = plistlib.load(open(p, "rb"))["CFBundleExecutable"]
    path = f"{bundle}/Contents/MacOS/{exe}" if os.path.isdir(f"{bundle}/Contents") else f"{bundle}/{exe}"
    r = subprocess.run([rcodesign, "print-signature-info", path], capture_output=True, text=True)
    out = r.stdout + r.stderr
    if r.returncode or "Apple Development" not in out or "ADHOC" in out:
        print(f"REJECT: {path}: not signed by an Apple Development identity"); return 1
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "swiftbuild", "standins"))
    import cmsresign
    bad = cmsresign.verify_file(path)   # 11.INIX-573: the CMS signature covers the final CodeDirectory (openssl cms -verify)
    if bad: print(f"REJECT: {path}: {'; '.join(bad)}"); return 1
    print(f"ok: {path} signed by an Apple Development identity, CMS verifies"); return 0


if __name__ == "__main__" and sys.argv[1:2] == ["check-identity"]:
    sys.exit(check_identity(sys.argv[2], sys.argv[3]))
