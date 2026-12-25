#!/usr/bin/env python3
"""6.INIX-032, switched to Swift Build by 3.INIX-224: build examples/macos-lab for macOS (arm64 only, 10.INIX-939: no x86_64 macOS output; deployment 26.0 (11.INIX-602; was 27.0), stable (Xcode 27.1 image) SDKs) on x86-64 Linux with `swbuild`
(patched Swift Build 6.4.1, scripts/macos-lab/swbuild_sign.py and swbuild_pif.py) through the DEVELOPER_DIR stand-ins: it compiles, links, embeds the XPC service, login item, tool and plug-in,
compiles the nib and default.metallib and signs ad hoc through its CodeSign tasks. Then wrap the app in .pkg and .dmg (INIX-124), assert it, run the INIX-028 canary gate on the MacLabGate
build and write an evidence-v1 record. Nothing is executed.

  systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M nice -n19 \\
    python3 -I scripts/macos-lab/run.py --downloads DIR --work DIR --repo REPO --out evidence.json [--schema FILE] [--swbuild BIN --bundle DIR --viraptor BIN]

Metal shaders (Lab.metal) are compiled natively on Linux through the DEVELOPER_DIR stand-in (scripts/appletools/msl.py). The source-level negatives still call swiftc and clang directly with
explicit -sdk (as scripts/visionos-lab/run.py); the former direct-swiftc build route was removed (see git history before 3.INIX-224).
"""
import argparse, functools, glob, hashlib, json, os, platform, plistlib, shutil, subprocess, sys, time

sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
now = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
HERE = os.path.dirname(os.path.abspath(__file__))
ARCHS = ("arm64",)   # 10.INIX-939: iNIX makes arm64 macOS apps only
SDKV = "27.0"
DEPLOY = os.environ.get("INIX_DEPLOYMENT_TARGET", "26.0")  # 10.INIX-259: the 27.0 SDK built for an older macOS, as Xcode does. 11.INIX-602: 26.0 is the default, so the lab launches on the macOS 26.5 runners (DiskImageKit weak, MacOS27.swift behind #available)
# 3.INIX-397: Swift Build patch 0011 makes the SDK field the SDK version (27.0) at any deployment target, as Xcode writes it
SDKF = SDKV
APP_ID = "uk.co.dynacom.inix.macoslab"
FRAMEWORKS = ["Foundation", "AppKit", "SwiftUI", "Security", "ServiceManagement", "DiskImageKit", "UniformTypeIdentifiers"]
SWIFT_FLAGS = ["-swift-version", "6"]
DMG_EPOCH = "1735689600"  # 2025-01-01T00:00:00Z


def main():
    ap = argparse.ArgumentParser()
    for n in ("downloads", "work", "repo", "out"):
        ap.add_argument("--" + n, required=True)
    ap.add_argument("--schema")
    ap.add_argument("--swbuild", default=os.environ.get("INIX_SWBUILD"), help="swbuild with patches 0001 to 0008; default $INIX_SWBUILD")
    ap.add_argument("--bundle", default=os.environ.get("INIX_BUNDLE"), help="Darwin Swift SDK artifact bundle, read only; default $INIX_BUNDLE")
    ap.add_argument("--viraptor", default=os.environ.get("INIX_VIRAPTOR_ACTOOL"), help="viraptor-actool; default $INIX_VIRAPTOR_ACTOOL")
    ap.add_argument("--macro-server", default=os.path.expanduser("~/.swiftpm/swift-sdks/darwin.artifactbundle/OpenAppleMacrosServer"), help="open reimplementation of Apple's macro plugins; read only")
    a = ap.parse_args()
    for n in ("swbuild", "bundle", "viraptor"):
        if not getattr(a, n): ap.error(f"--{n} (or its INIX_ variable) is required")
    DL, W, REPO = (os.path.abspath(x) for x in (a.downloads, a.work, a.repo))
    SW = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr"
    LLVM = f"{DL}/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"
    RCS = f"{DL}/rcodesign-0.29.0/apple-codesign-0.29.0-x86_64-unknown-linux-musl/rcodesign"
    EX = f"{REPO}/examples/macos-lab"
    env = {k: v for k, v in os.environ.items() if k != "LD_LIBRARY_PATH"}
    SDKS = f"{DL}/xcode-27-cirrus/sdks"
    MAC = f"{SDKS}/MacOSX.platform/Developer/SDKs/MacOSX.sdk"
    IOS = f"{SDKS}/iPhoneOS.platform/Developer/SDKs/iPhoneOS.sdk"
    dirty = [l for l in subprocess.run(["git", "-C", REPO, "status", "--porcelain"], capture_output=True, text=True).stdout.splitlines() if os.path.abspath(os.path.join(REPO, l[3:])) != os.path.abspath(a.out)]
    if dirty:
        sys.exit("refusing to write evidence from a dirty tree; commit first:\n" + "\n".join(dirty))
    shutil.rmtree(W, ignore_errors=True)
    os.makedirs(f"{W}/logs"); os.makedirs(f"{W}/out")
    extra = [(os.path.abspath(a.swbuild), "$SWBUILD"), (os.path.abspath(a.bundle), "$BUNDLE"), (os.path.abspath(a.viraptor), "$VIRAPTOR")]
    scrub = lambda s: functools.reduce(lambda t, kv: t.replace(*kv), extra, s).replace(W, "$WORK").replace(DL, "$DOWNLOADS").replace(REPO, "$REPO").replace(os.path.expanduser("~"), "$HOME")
    cmds, outs, neg = [], [], []

    def run(cid, argv, extra_env=None, timeout=1800):
        t = now()
        p = subprocess.run(argv, capture_output=True, text=True, env={**env, **(extra_env or {})}, timeout=timeout)
        log = scrub(p.stdout + p.stderr)
        open(f"{W}/logs/{cid}.log", "w").write(log)
        cmds.append({"id": cid, "argv": [scrub(x) for x in argv], "exit_code": p.returncode, "started_utc": t, "log_sha256": hashlib.sha256(log.encode()).hexdigest(), "log_sanitised": True})
        print(f"{cid}: exit {p.returncode}", flush=True)
        return p, log

    def output(oid, path):
        outs.append({"id": oid, "path": os.path.relpath(path, W), "sha256": sha(path)})

    def negative(nid, stage, desc, argv, expect, extra_env=None):
        p, log = run(nid, argv, extra_env)
        neg.append({"id": nid, "stage": stage, "description": desc, "command_id": nid, "expected_failure": expect, "result": "pass" if p.returncode != 0 and expect in log else "fail"})

    # Minimal Swift resource dir (as scripts/visionos-lab/run.py).
    RES = f"{W}/swift-res/lib/swift"
    os.makedirs(RES)
    for e in os.listdir(f"{SW}/lib/swift"):
        if e not in ("CoreFoundation", "Block", "dispatch", "os", "_FoundationCShims", "_foundation_unicode"):
            os.symlink(f"{SW}/lib/swift/{e}", f"{RES}/{e}")
    open(f"{RES}/module.modulemap", "w").write(open(f"{SW}/lib/swift/shims/module.modulemap").read().replace('header "', 'header "shims/'))
    swiftc = lambda t, s, tag, flags=SWIFT_FLAGS: [f"{SW}/bin/swiftc", "-target", t, "-sdk", s, "-resource-dir", RES, "-Xcc", "-isystem", "-Xcc", f"{SW}/lib/swift/clang/include",
                                                 "-module-cache-path", f"{W}/mc-{tag}", "-Xcc", f"-fmodules-cache-path={W}/cmc-{tag}", *flags,
                                                 "-load-plugin-executable", f"{a.macro_server}#SwiftUIMacros"]
    clang = lambda t, s: [f"{LLVM}/clang", "-target", t, "-isysroot", s]
    link = lambda t, s, objs, exe, fw, extra=(): [*clang(t, s), f"--ld-path={LLVM}/ld64.lld", "-mlinker-version=1000", *extra, *objs, f"-L{s}/usr/lib/swift", *[x for f in fw for x in ("-framework", f)], "-o", exe]

    # Source inspection: the 27.0 symbols the lab names exist in the SDK headers and interfaces.
    FW = f"{MAC}/System/Library/Frameworks"
    probes = [("NSRefreshController", f"{FW}/AppKit.framework/Headers/NSRefreshController.h"), ("NSTextSelectionManager", f"{FW}/AppKit.framework/Headers/NSTextSelectionManager.h"),
              ("NSToolbarItemGroupRoleTabs", f"{FW}/AppKit.framework/Headers/NSToolbarItemGroup.h"), ("NSApplicationPresentationDisableScreenCornerInteractions", f"{FW}/AppKit.framework/Headers/NSApplication.h"),
              ("ASIFCreationConfiguration", f"{FW}/DiskImageKit.framework/Modules/DiskImageKit.swiftmodule/x86_64-apple-macos.swiftinterface")]
    for sym, path in probes:
        run(f"inspect-{sym}", ["grep", "-c", sym, path])
    run("inspect-sdk-settings", ["grep", "-n", '"CanonicalName"', f"{MAC}/SDKSettings.json"])
    output("inspect-sdk-settings-log", f"{W}/logs/inspect-sdk-settings.log")

    # ------------------------------------------------------------------ build (3.INIX-224): Swift Build compiles, links, embeds and signs
    # swbuild_sign.py (3.INIX-189) builds the arm64 app with its XPC service, login item, tool and plug-in, the nib and default.metallib through the DEVELOPER_DIR stand-ins,
    # asserts the CodeSign tasks (nested code first, own entitlements, the app last), the print-signature-info properties, adhoc.py and verify.py, runs its own negative
    # (no codesign stand-in) and, with --gate, builds MacLabGate (the lab plus the 028 canary objects) and cuts one thin Mach-O per architecture.
    swb = os.path.join(W, "sw")
    sr, _ = run("swbuild-sign", ["python3", "-I", f"{HERE}/swbuild_sign.py", "--downloads", DL, "--work", swb, "--repo", REPO, "--bundle", a.bundle, "--swbuild", a.swbuild, "--rcodesign", RCS,
                                 "--viraptor", a.viraptor, "--archs", " ".join(ARCHS), "--gate", "--json", f"{W}/swbuild-result.json"], {"INIX_RCODESIGN": RCS}, timeout=5400)
    built = {x: sr.returncode == 0 for x in ARCHS}
    sres = json.load(open(f"{W}/swbuild-result.json")) if os.path.isfile(f"{W}/swbuild-result.json") else {}
    sapp = f"{swb}/dd/Products/Debug/MacLab.app"
    if sr.returncode != 0 or not os.path.isdir(sapp):
        print("swbuild build failed; stopping"); sys.exit(1)
    neg.append({"id": "neg-swbuild-no-codesign-standin", "stage": "signing", "description": "a DEVELOPER_DIR without the codesign stand-in must fail Swift Build's CodeSign task", "command_id": "swbuild-sign",
                "expected_failure": "unable to spawn process", "result": "pass" if sres.get("negative_nocodesign") == "pass" else "fail"})
    MACHO = {"MacLab": "Contents/MacOS/MacLab", "LabXPCService": "Contents/XPCServices/LabXPCService.xpc/Contents/MacOS/LabXPCService",
             "LabLoginItem": "Contents/Library/LoginItems/LabLoginItem.app/Contents/MacOS/LabLoginItem", "lab-helper": "Contents/Helpers/lab-helper",
             "LabPlugIn": "Contents/PlugIns/LabPlugIn.bundle/Contents/MacOS/LabPlugIn"}
    for n, rel in MACHO.items():
        output(f"app-{n}", f"{sapp}/{rel}")
    gate = {}
    for arch in ARCHS:
        output(f"{arch}-MacLab-gate-exe", f"{swb}/gate/{arch}")
        g, _ = run(f"gate-{arch}", ["python3", "-I", f"{REPO}/scripts/api-canaries/gate.py", "check", "--binary", f"{swb}/gate/{arch}", "--platform", "macos", "--floor", SDKF])
        gate[arch] = g.returncode == 0
    output("main-menu-nib", f"{sapp}/Contents/Resources/MainMenu.nib")
    mlib_built = os.path.isfile(f"{sapp}/Contents/Resources/default.metallib")
    if mlib_built: output("default-metallib", f"{sapp}/Contents/Resources/default.metallib")
    # The unsigned layout the plist and layout mutants start from: a copy of the built app without _CodeSignature folders.
    app = f"{W}/out/MacLab.app"
    shutil.copytree(sapp, app, symlinks=True)
    for dp, dn, _ in os.walk(app):
        for d in list(dn):
            if d == "_CodeSignature": shutil.rmtree(os.path.join(dp, d)); dn.remove(d)
    output("plist-unsigned", f"{app}/Contents/Info.plist")
    ents = f"{EX}/Resources"
    vbase = ["python3", "-I", f"{HERE}/verify.py"]
    run("assert-unsigned", [*vbase, app, "--minos", DEPLOY, "--sdk", SDKF, "--entitlements-dir", ents])

    # ------------------------------------------------------------------ signing (ad hoc)
    # Swift Build signed the built app (sapp) through its CodeSign tasks; swbuild_sign.py asserted them. The mutants below re-sign copies of the unsigned layout with the INIX-078
    # codesign stand-in (INIX-166), one path per call, nested code first, as the CodeSign tasks do. rcodesign is only its backend ($INIX_RCODESIGN).
    CS = ["python3", "-I", f"{REPO}/scripts/swiftbuild/standins/codesign.py", "--force", "--sign", "-", "--timestamp=none", "--generate-entitlement-der"]
    NESTED = (("xpc", "Contents/XPCServices/LabXPCService.xpc", "XPCService", f"{APP_ID}.xpc"), ("loginitem", "Contents/Library/LoginItems/LabLoginItem.app", "LoginItem", f"{APP_ID}.loginitem"),
              ("plugin", "Contents/PlugIns/LabPlugIn.bundle", None, f"{APP_ID}.plugin"), ("tool", "Contents/Helpers/lab-helper", "Tool", "lab-helper"))

    def sign(tag, dest, ent_dir=ents, runtime=True, only_ents=None, cs=None):
        """Copy the unsigned app to dest and sign it; ent_dir holds App/XPCService/LoginItem/Tool .entitlements."""
        shutil.rmtree(os.path.dirname(dest), ignore_errors=True)
        shutil.copytree(app, dest, symlinks=True)
        fl = ["--options", "runtime" if runtime else "library"]  # a copy of the swbuild bundle is signed already: the stand-in needs options (library validation only is "no hardened runtime")
        ok = True
        for n, rel, ef, ident in NESTED:
            pe = []  # 11.INIX-573: an MH_BUNDLE plug-in with entitlements signed by the identity (Swift Build writes none for it since patch 0014, so the copy gets application-identifier as before)
            if cs and n == "plugin":
                pe = [f"{os.path.dirname(dest)}/plugin.entitlements"]; plistlib.dump({"application-identifier": ident}, open(pe[0], "wb"))
            p, _ = run(f"{tag}-sign-{n}", [*(cs or CS), *fl, *(["--entitlements", f"{ent_dir}/{ef}.entitlements"] if ef else ["--entitlements", pe[0]] if pe else ["--preserve-metadata=entitlements"]), "--identifier", ident, f"{dest}/{rel}"], {"INIX_RCODESIGN": RCS})
            ok = ok and p.returncode == 0
        p, _ = run(f"{tag}-sign-app", [*(cs or CS), *fl, "--entitlements", f"{ent_dir}/App.entitlements", "--identifier", APP_ID, dest], {"INIX_RCODESIGN": RCS})
        return ok and p.returncode == 0

    sign_ok = sres.get("build_ok") is True and not sres.get("problems")
    # 11.INIX-559: the same app signed with the Dynacom Apple Development identity (INIX_SIGN_IDENTITY, scripts/signing/with_identity.py); Apple's verdict comes from the Mac oracle
    if os.environ.get("INIX_SIGN_IDENTITY"):
        idapp = f"{W}/out/signed-id/MacLab.app"
        csid = [*CS[:CS.index("--sign") + 1], os.environ["INIX_SIGN_IDENTITY"], *CS[CS.index("--sign") + 2:]]
        ok_id = sign("sign-id", idapp, cs=csid)
        for rel in ("", *(n[1] for n in NESTED)):
            q = f"{idapp}/{rel}" if rel else idapp
            if os.path.isdir(q): ok_id = run(f"sign-id-check-{os.path.basename(rel) or 'app'}", ["python3", "-I", f"{REPO}/scripts/signing/stage.py", "check-identity", RCS, q])[0].returncode == 0 and ok_id
        sign_ok = sign_ok and ok_id
    run("assert-signed", [*vbase, sapp, "--minos", DEPLOY, "--sdk", SDKF, "--entitlements-dir", ents, "--require-signed"])
    run("rcodesign-signature-info", [RCS, "print-signature-info", f"{sapp}/Contents/Helpers/lab-helper"])
    output("plist-signed", f"{sapp}/Contents/Info.plist"); output("code-resources", f"{sapp}/Contents/_CodeSignature/CodeResources")
    output("exe-signed", f"{sapp}/Contents/MacOS/MacLab")

    # rcodesign print-signature-info on every Mach-O: runtime flag, own entitlements plus the application-identifier Swift Build adds, and DER entitlements (codesign_assert.py, INIX-166).
    # The plug-in (an MH_BUNDLE, DER blob added by the codesign stand-in, INIX-292) is asserted by swbuild_sign.py.
    exe = lambda rel: f"{sapp}/{rel}"
    xe = f"{swb}/expected"
    run("assert-signature-info", ["python3", "-I", f"{REPO}/scripts/swiftbuild/standins/codesign_assert.py", "--rcodesign", RCS,
         f"{exe(MACHO['MacLab'])}={xe}/App.entitlements", f"{exe(MACHO['LabXPCService'])}={xe}/XPCService.entitlements",
         f"{exe(MACHO['LabLoginItem'])}={xe}/LoginItem.entitlements", f"{exe(MACHO['lab-helper'])}={xe}/Tool.entitlements"])

    # Apple's embedded-binary validation checks the signature of the login item Swift Build copies; the stand-in does the same through adhoc.py.
    li = f"{W}/mut-embed/LabLoginItem.app"
    shutil.rmtree(f"{W}/mut-embed", ignore_errors=True)
    shutil.copytree(f"{sapp}/Contents/Library/LoginItems/LabLoginItem.app", li, symlinks=True)
    ebv = ["python3", "-I", f"{REPO}/scripts/swiftbuild/standins/embeddedBinaryValidationUtility.py", li, "-signing-cert", "-", "-info-plist-path", f"{sapp}/Contents/Info.plist"]
    run("embedded-validation-signed", ebv, {"INIX_RCODESIGN": RCS})
    open(f"{li}/Contents/Info.plist", "ab").write(b" ")  # sealed in the CodeDirectory's Info slot
    negative("neg-embedded-validation-tampered", "signing", "the embedded-binary validation stand-in must reject a login item changed after signing", ebv, "the code signature is not valid", {"INIX_RCODESIGN": RCS})

    # ------------------------------------------------------------------ distribution layouts (INIX-124): .pkg and .dmg of the signed app
    dist = ["python3", "-I", f"{REPO}/scripts/bundle/dist.py"]
    os.makedirs(f"{W}/dist")
    pk, dm = f"{W}/dist/MacLab.pkg", f"{W}/dist/MacLab.dmg"
    p1, _ = run("dist-pkg", [*dist, "pkg", sapp, pk])
    # xorriso stamps real times into the image, so pin the clock unless the caller chose one (10.INIX-293).
    p2, _ = run("dist-dmg", [*dist, "dmg", sapp, dm], {"SOURCE_DATE_EPOCH": env.get("SOURCE_DATE_EPOCH") or DMG_EPOCH})
    for pth, cid in ((pk, "check-pkg"), (dm, "check-dmg")):
        if os.path.exists(pth):
            run(cid, ["python3", "-I", f"{REPO}/scripts/bundle/check.py", pth])
            output(cid.replace("check-", "dist-"), pth)

    # ------------------------------------------------------------------ negative tests
    # Source level.
    nsw = swiftc(f"arm64-apple-macos{SDKV}", MAC, "neg")
    negative("neg-ios-only-api", "compile", "SwiftUI navigationBarTitleDisplayMode (iOS only) must not compile for macOS", [*nsw, "-module-name", "Neg", "-typecheck", f"{EX}/Negative/ios_only_api.swift"], "'navigationBarTitleDisplayMode' is unavailable in macOS")
    negative("neg-ios-only-import", "compile", "import UIKit must not compile for native macOS", [*nsw, "-module-name", "Neg", "-typecheck", f"{EX}/Negative/ios_only_import.swift"], "no such module 'UIKit'")
    ios = swiftc("arm64-apple-ios27.0", IOS, "ios")
    for n in ("ios_only_api", "ios_only_import"):
        p, _ = run(f"ctl-{n}-ios", [*ios, "-module-name", "Neg", "-typecheck", f"{EX}/Negative/{n}.swift"])
        neg.append({"id": f"ctl-{n}-ios", "stage": "compile", "description": f"control: {n}.swift compiles for iOS 27.0, so the macOS failure is platform-specific", "command_id": f"ctl-{n}-ios",
                    "expected_failure": "none (exit 0 required)", "result": "pass" if p.returncode == 0 else "fail"})
    sc_obj = sorted(glob.glob(f"{swb}/dd/Intermediates.noindex/MacLab.build/Debug/ShareCore.build/Objects-normal/arm64/*.o"))[0]  # an arm64 macOS object of the swbuild build
    negative("neg-macos-object-into-ios-link", "link", "macOS object linked against the iPhoneOS SDK must fail", link("arm64-apple-ios27.0", IOS, [sc_obj], f"{W}/out/neg-link", ["Foundation"]),
             "has platform macOS, which is different from target platform iOS")
    # Gate at a floor above the SDK (27.1 > 27.0).
    negative("neg-gate-27-1", "link", "028 gate at floor 27.1 must reject a binary built against SDK 27.0", ["python3", "-I", f"{REPO}/scripts/api-canaries/gate.py", "check", "--binary", f"{swb}/gate/arm64", "--platform", "macos", "--floor", "27.1"], "GATE FAIL")

    # Entitlement mutants: re-sign a copy with the bad entitlements, then verify what the signature embeds.
    def ent_mutant(mid, name, mutate):
        d = f"{W}/mut-ents-{mid}"
        shutil.copytree(ents, d)
        e = plistlib.load(open(f"{d}/{name}.entitlements", "rb")); mutate(e); plistlib.dump(e, open(f"{d}/{name}.entitlements", "wb"))
        sign(f"neg-{mid}", f"{W}/mut-{mid}/MacLab.app", ent_dir=d)
        return f"{W}/mut-{mid}/MacLab.app"
    vs = lambda target, *x: [*vbase, target, "--minos", DEPLOY, "--sdk", SDKF, "--entitlements-dir", ents, "--require-signed", *x]
    for mid, desc, name, fn, want in (
            ("no-bookmark-entitlement", "signed without com.apple.security.files.bookmarks.app-scope although the binary calls startAccessingSecurityScopedResource", "App", lambda e: e.pop("com.apple.security.files.bookmarks.app-scope"), "security-scoped bookmarks used but no files.bookmarks entitlement"),
            ("no-sandbox", "signed without com.apple.security.app-sandbox", "App", lambda e: e.pop("com.apple.security.app-sandbox"), "com.apple.security.app-sandbox is not true"),
            ("no-network-client", "signed without com.apple.security.network.client although the binary uses URLSession", "App", lambda e: e.pop("com.apple.security.network.client"), "com.apple.security.network.client is not true"),
            ("keychain-group-without-profile", "signed with keychain-access-groups, which needs a provisioning profile", "App", lambda e: e.update({"keychain-access-groups": ["TEAM.uk.co.dynacom.inix.macoslab"]}), "not granted by the profile"),
            ("tool-without-inherit", "helper tool signed without com.apple.security.inherit", "Tool", lambda e: e.pop("com.apple.security.inherit"), "inherit missing on the inheriting tool")):
        t = ent_mutant(mid, name, fn)
        negative(f"neg-{mid}", "signing", desc + " must be rejected", vs(t), want)
    sign("neg-no-runtime", f"{W}/mut-no-runtime/MacLab.app", runtime=False)
    negative("neg-no-hardened-runtime", "signing", "ad hoc signature without the runtime flag must be rejected", vs(f"{W}/mut-no-runtime/MacLab.app"), "ad hoc and hardened runtime flags")
    negative("neg-signature-info-no-runtime", "signing", "print-signature-info assertion must reject a bundle signed without --options runtime", ["python3", "-I", f"{REPO}/scripts/swiftbuild/standins/codesign_assert.py", "--rcodesign", RCS,
             f"{W}/mut-no-runtime/MacLab.app/Contents/MacOS/MacLab={ents}/App.entitlements"], "lack RUNTIME")
    negative("neg-standin-unknown-option", "signing", "the codesign stand-in must fail on an option it does not implement", [*CS, "--frobnicate", app], "unsupported option --frobnicate", {"INIX_RCODESIGN": RCS})
    negative("neg-standin-missing-entitlements", "signing", "the codesign stand-in must fail when the entitlements file is missing", [*CS, "--options", "runtime", "--entitlements", f"{W}/missing.entitlements", app], "entitlements file not found", {"INIX_RCODESIGN": RCS})
    negative("neg-standin-bad-options", "signing", "the codesign stand-in must fail on --options values Apple's codesign does not take (bogus)", [*CS, "--options", "bogus", app], "unsupported --options value", {"INIX_RCODESIGN": RCS})

    tam = f"{W}/mut-tamper/MacLab.app"
    shutil.copytree(sapp, tam, symlinks=True)
    open(f"{tam}/Contents/Resources/MainMenu.nib", "ab").write(b"x")
    negative("neg-tampered-resource", "signing", "a sealed resource changed after signing must be rejected", vs(tam), "sealed file changed: Resources/MainMenu.nib")
    # One negative per adhoc_tamper.py case (3.INIX-225): each tampered copy of the signed app must be rejected by adhoc.py.
    p, _ = run("adhoc-tamper", ["python3", "-I", f"{REPO}/scripts/signing/adhoc_tamper.py", "--rcodesign", RCS, "--work", f"{W}/tamper-work", sapp])
    try:
        tcases = json.loads(p.stdout)
    except ValueError:
        tcases = []
    for c in tcases:
        neg.append({"id": f"neg-adhoc-{c['name']}", "stage": "signing", "description": f"adhoc.py must reject the signed app after the {c['name']} tamper", "command_id": "adhoc-tamper", "expected_failure": c["expect"], "result": "pass" if c["result"] == "rejected" else "fail"})
    if p.returncode or not tcases: neg.append({"id": "neg-adhoc-tamper-ran", "stage": "signing", "description": "adhoc_tamper.py must complete every case", "command_id": "adhoc-tamper", "expected_failure": "exit 0 with tamper results", "result": "fail"})

    # Layout mutants on copies of the unsigned app.
    def moved(mid, src, dst):
        d = f"{W}/mut-{mid}/MacLab.app"
        shutil.copytree(app, d, symlinks=True)
        os.makedirs(f"{d}/{os.path.dirname(dst)}", exist_ok=True)
        shutil.move(f"{d}/{src}", f"{d}/{dst}")
        return d
    vu = lambda target, *x: [*vbase, target, "--minos", DEPLOY, "--sdk", SDKF, "--entitlements-dir", ents, *x]
    negative("neg-xpc-wrong-path", "packaging", "XPC service in Contents/Resources instead of Contents/XPCServices must be rejected",
             vu(moved("xpc", "Contents/XPCServices/LabXPCService.xpc", "Contents/Resources/LabXPCService.xpc")), "sits in Contents/XPCServices")
    negative("neg-login-item-wrong-path", "packaging", "login item in Contents/Helpers instead of Contents/Library/LoginItems must be rejected",
             vu(moved("li", "Contents/Library/LoginItems/LabLoginItem.app", "Contents/Helpers/LabLoginItem.app")), "sits in Contents/Library/LoginItems")
    negative("neg-plugin-wrong-path", "packaging", "plug-in in Contents/Resources instead of Contents/PlugIns must be rejected",
             vu(moved("pl", "Contents/PlugIns/LabPlugIn.bundle", "Contents/Resources/LabPlugIn.bundle")), "sits in Contents/PlugIns")
    flat = f"{W}/mut-flat/MacLab.app"
    shutil.copytree(app, flat, symlinks=True)
    for n in os.listdir(f"{flat}/Contents"):
        shutil.move(f"{flat}/Contents/{n}", f"{flat}/{n}")
    os.rmdir(f"{flat}/Contents")
    negative("neg-flat-layout", "packaging", "iOS-style flat bundle asserted as a macOS bundle must be rejected", vu(flat), "Contents/Info.plist exists")
    negative("neg-wrong-minos", "link", "bundle asserted at minos 99.0 must be rejected", [*vbase, app, "--minos", "99.0", "--sdk", SDKV, "--entitlements-dir", ents], "minos 99.0")
    WRONG_SDK = "26.0" if SDKF != "26.0" else "25.0"  # a value that is not the SDK field of this build
    negative("neg-wrong-sdk", "link", f"bundle asserted at SDK {WRONG_SDK} must be rejected", [*vbase, app, "--minos", DEPLOY, "--sdk", WRONG_SDK, "--entitlements-dir", ents], f"sdk {WRONG_SDK}")
    for mid, desc, key, want in (("no-exported-uti", "Info.plist without UTExportedTypeDeclarations", "UTExportedTypeDeclarations", "every UTI is exported"),
                                 ("no-document-types", "Info.plist without CFBundleDocumentTypes", "CFBundleDocumentTypes", "lists at least two document types"),
                                 ("no-min-system", "Info.plist without LSMinimumSystemVersion", "LSMinimumSystemVersion", "LSMinimumSystemVersion")):
        d = f"{W}/mut-{mid}/MacLab.app"
        shutil.copytree(app, d, symlinks=True)
        info = plistlib.load(open(f"{d}/Contents/Info.plist", "rb")); info.pop(key); plistlib.dump(info, open(f"{d}/Contents/Info.plist", "wb"), fmt=plistlib.FMT_XML)
        negative(f"neg-{mid}", "packaging", desc + " must be rejected", vu(d), want)

    # ---------------------------------------------------------------- evidence
    cl = {c["id"]: c["exit_code"] for c in cmds}
    asserted = cl.get("assert-unsigned") == 0 and cl.get("assert-signed") == 0 and cl.get("assert-signature-info") == 0 and sign_ok
    notool = cl.get("check-dmg") == 0 and cl.get("check-pkg") == 0 and cl.get("dist-dmg") == 0 and cl.get("dist-pkg") == 0
    allok = all(built.values()) and len(built) == len(ARCHS) and all(gate.values()) and asserted and notool and all(n["result"] == "pass" for n in neg) and mlib_built
    S = lambda pred, outp, why: ({"status": "pass", "command_ids": [c["id"] for c in cmds if pred(c["id"]) and c["exit_code"] == 0], "output_ids": [o["id"] for o in outs if outp(o["id"])]} if allok
                                 else {"status": "fail", "command_ids": [], "output_ids": [], "reason": why})
    ns = lambda why, st="not_run": {"status": st, "command_ids": [], "output_ids": [], "reason": why}
    insp = {e["sdk"].split("/")[0].split(".")[0]: e["tree_sha256"] for e in json.load(open(f"{DL}/xcode-27-cirrus/inspect.json"))}
    ver = plistlib.load(open(f"{DL}/xcode-27-cirrus/meta/version.plist", "rb"))
    assert ver["ProductBuildVersion"] == "27A9275", ver
    inputs = [{"id": f"{n.lower()}-sdk-27.0", "kind": "sdk", "sha256": insp[n], "produced_on": "linux-x86_64",
               "provenance": {"origin": "Xcode 27.1 (27A9275) SDK extracted from the public third-party Cirrus Labs tart image ghcr.io/cirruslabs/macos-tahoe-xcode:27.1 (docs/research/inix-006-sdk-extraction.md); sha256 is the SDK tree hash from inspect.json",
                              "retrieved_utc": "2026-10-17T00:00:00Z", "authenticated": False}} for n in ("MacOSX", "iPhoneOS")]
    h = hashlib.sha256()
    for d in (EX, f"{REPO}/examples/shared-core/Sources", f"{REPO}/examples/api-canaries", f"{REPO}/examples/ib-fixtures/macos"):
        for root, _, fs in sorted(os.walk(d)):
            for f in sorted(fs):
                h.update(open(os.path.join(root, f), "rb").read())
    inputs.append({"id": "macos-lab-sources", "kind": "source", "sha256": h.hexdigest(), "produced_on": "linux-x86_64",
                   "provenance": {"origin": "examples/macos-lab, examples/shared-core/Sources, examples/api-canaries, examples/ib-fixtures/macos (file contents in path order)", "retrieved_utc": now(), "authenticated": False}})
    git = lambda *x: subprocess.run(["git", "-C", REPO, *x], capture_output=True, text=True).stdout.strip()
    tool = lambda name, argv, path: {"name": name, "version": next(iter((subprocess.run(argv, capture_output=True, text=True, env=env).stdout or "?").splitlines()), "?").strip(), "sha256": sha(path)}
    cover = []
    plan = {"appkit-refresh": ("compile",), "appkit-textselection": ("compile",), "appkit-toolbar-role": ("compile",), "appkit-hotcorners": ("compile",), "diskimagekit": ("compile", "link"),
            "nsmenu": ("compile", "link"), "sandbox-bookmarks": ("compile", "package"), "hardened-runtime": ("package",), "xpc": ("compile", "link", "package"),
            "servicemanagement": ("compile", "link", "package"), "arm64e-rosetta-intel": ("compile", "link", "package")}
    for csv_id, asserts in plan.items():
        for ass in asserts:
            cover.append({"csv_id": csv_id, "platform": "macOS", "assertion": ass, "result": "pass" if allok else "fail"})
        if csv_id not in ("arm64e-rosetta-intel",):
            cover.append({"csv_id": csv_id, "platform": "macOS", "assertion": "runtime", "result": "unverified"})
    for csv_id in ("system-stat", "uikit-nstexttable"):
        for ass in ("compile", "link"):
            cover.append({"csv_id": csv_id, "platform": "macOS", "assertion": ass, "result": "pass" if allok else "fail"})
    summary = {"arm64": built["arm64"], "gate": gate, "signed": sign_ok, "dist": notool}
    ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-032", "created_utc": now(),
          "host": {"os": "Linux", "arch": "x86_64", "kernel": platform.release(), "apple_build_execution": False},
          "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": False},
          "tools": [tool("clang-llvm-23.1.3", [f"{LLVM}/clang", "--version"], f"{LLVM}/clang"), tool("ld64.lld-23.1.3", [f"{LLVM}/ld64.lld", "--version"], f"{LLVM}/ld64.lld"),
                    tool("llvm-lipo-23.1.3", [f"{LLVM}/llvm-lipo", "--version"], f"{LLVM}/llvm-lipo"), tool("swiftc-6.4.1", [f"{SW}/bin/swiftc", "--version"], f"{SW}/bin/swiftc"),
                    tool("rcodesign-0.29.0", [RCS, "--version"], RCS), {"name": "swbuild-6.4.1-patches-0001-0008", "version": "Swift Build 6.4.1 with patches 0001 to 0008 (scripts/swiftbuild/patches)", "sha256": sha(a.swbuild)}],
          "inputs": inputs, "commands": cmds, "outputs": outs,
          "stages": {"source_inspection": {"status": "pass", "command_ids": [c["id"] for c in cmds if c["id"].startswith("inspect-") and c["exit_code"] == 0], "output_ids": ["inspect-sdk-settings-log"]} if all(cl[c] == 0 for c in cl if c.startswith("inspect-")) else ns("an SDK symbol was not found", "fail"),
                     "compile": S(lambda i: i == "swbuild-sign", lambda i: i.startswith("app-"), "the Swift Build compile failed"),
                     "link": S(lambda i: i == "swbuild-sign" or i.startswith("gate-"), lambda i: i.endswith("-gate-exe") or i.startswith("app-"), "the Swift Build link or a gate step failed"),
                     "resource_processing": S(lambda i: i == "swbuild-sign", lambda i: i in ("main-menu-nib", "default-metallib"), "the nib or the Metal library failed") if allok else ns("a step failed", "fail"),
                     "packaging": S(lambda i: i in ("swbuild-sign", "assert-unsigned", "assert-signed", "dist-pkg", "dist-dmg", "check-pkg", "check-dmg"), lambda i: i in ("plist-unsigned", "plist-signed", "dist-pkg", "dist-dmg"), "the build, an assertion or a distribution layout failed"),
                     "signing": S(lambda i: i in ("swbuild-sign", "assert-signed", "assert-signature-info", "embedded-validation-signed"), lambda i: i in ("plist-signed", "code-resources", "exe-signed"), "ad hoc signing or its assertion failed"),
                     "runtime": ns("no Apple host; nothing was executed, so no window, menu, document, bookmark, Keychain item, XPC connection, login item registration or plug-in load is verified", "unverified"),
                     "distribution": ns("the .pkg and .dmg are unsigned installer and image layouts; no Developer ID, notarisation or Gatekeeper evaluation was possible", "unverified")},
          "negative_tests": neg, "coverage": cover,
          "conclusion": {"result": "partial" if allok else "fail",
                         "statement": f"An arm64 macOS app of examples/macos-lab (no x86_64 slice: iNIX makes arm64 macOS apps only, 10.INIX-939) linking ShareCore, built against the stable (Xcode 27.1 image) SDKs with deployment target {DEPLOY}, was built by Swift Build (swbuild, patches 0001 to 0008, with the DEVELOPER_DIR stand-ins) with an XPC service, login item, tool and plug-in embedded and signed ad hoc by its CodeSign tasks with the hardened-runtime flag and sandbox entitlements, wrapped in .pkg and .dmg, and passed the Mach-O, Info.plist, entitlement and bundle assertions and the 028 gate: {summary}. {len(neg)} negative and control tests. Nothing was executed."}}
    json.dump(ev, open(a.out, "w"), indent=1)
    open(a.out, "a").write("\n")
    if a.schema:
        import jsonschema
        jsonschema.Draft202012Validator(json.load(open(a.schema))).validate(ev)
        print("schema ok")
    print(json.dumps(summary)); print("negatives:", [(n["id"], n["result"]) for n in neg]); print("ALL OK" if allok else "NOT ALL OK")
    sys.exit(0 if allok else 1)


if __name__ == "__main__":
    main()
