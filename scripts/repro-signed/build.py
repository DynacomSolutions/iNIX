#!/usr/bin/env python3
"""One signed-and-packaged build for the reproducibility proof (2.INIX-112). Run it twice, from different directories and times, then compare.py.

  build.py --run DIR --ident IDENT_DIR --downloads DL [--signing-time now|RFC3339] [--tsa none|URL] [--skew SECONDS] [--naive] [--no-prefix-map]

Compiles an Objective-C app for iOS (arm64) and macOS (arm64 only, 10.INIX-919) with clang + ld64.lld, makes the dSYM with dsymutil, assembles
.app bundles and an .xcarchive (scripts/bundle), signs with rcodesign and a development identity, then packages .ipa, .zip and .dmg.
DIR/out holds the products. Nothing contacts a network unless --tsa is a URL. Needs the pinned LLVM, the Xcode 27 SDKs, rcodesign, xorriso.
"""
import argparse, glob, hashlib, json, os, plistlib, shutil, subprocess, sys, time, zipfile
H = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.abspath(os.path.join(H, "..", ".."))
sys.path.insert(0, os.path.join(REPO, "scripts", "bundle"))
from assemble import assemble, make_xcarchive, export_ipa, make_macos_dmg, make_ipa

def sh(argv, **kw):
    p = subprocess.run(argv, capture_output=True, **kw)
    if p.returncode: sys.exit(f"FAILED {argv[:3]}: exit {p.returncode}\n--- stdout\n{p.stdout.decode(errors='replace')}\n--- stderr\n{p.stderr.decode(errors='replace')}")  # 10.INIX-484: whole output, not a tail
    return p.stdout

def zip_tree(app, out, normalise):
    """Zip a macOS .app. naive: Info-ZIP as a user would run it (filesystem order, real mtimes). normalised: sorted, fixed time, fixed modes."""
    if not normalise:
        d = os.path.dirname(app); sh(["zip", "-qry", out, os.path.basename(app)], cwd=d); return out
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        top = os.path.basename(app)
        for dp, dn, fn in os.walk(app):
            dn.sort()
            for n in sorted(dn) + sorted(fn):
                p = os.path.join(dp, n); arc = top + "/" + os.path.relpath(p, app); isdir = os.path.isdir(p) and not os.path.islink(p)
                zi = zipfile.ZipInfo(arc + ("/" if isdir else ""), (1980, 1, 1, 0, 0, 0)); zi.create_system = 3; zi.compress_type = zipfile.ZIP_DEFLATED
                if os.path.islink(p): zi.external_attr = 0o120777 << 16; z.writestr(zi, os.readlink(p))
                else: zi.external_attr = ((0o40755 if isdir else 0o100755 if os.access(p, os.X_OK) else 0o100644) << 16); z.writestr(zi, b"" if isdir else open(p, "rb").read())
    return out

def main():
    a = argparse.ArgumentParser()
    a.add_argument("--run", required=True); a.add_argument("--ident", required=True); a.add_argument("--downloads", required=True)
    a.add_argument("--signing-time", default="now"); a.add_argument("--tsa", default="none"); a.add_argument("--skew", type=int, default=0)
    a.add_argument("--no-prefix-map", action="store_true", help="negative control: leave the run directory in the debug info")
    a.add_argument("--lang", choices=("objc", "swift", "spm", "macro", "swb"), default="objc", help="swift (2.INIX-217): Swift app + framework + iOS app extension with swiftc; spm: the same app from a SwiftPM package (`swift build`, native backend), thin arm64, no framework; macro (2.INIX-395): SwiftPM package using SwiftData, TipKit, App Intents and Foundation macros through the prebuilt Linux plugin; swb (2.INIX-395): the spm package built with Swift Build (patched swift-build driver, --build-system swiftbuild)")
    a.add_argument("--fixed", help="swift: fixed directory (same for both runs, emptied per run) for the Swift resource directory and module caches")
    a.add_argument("--no-fixed-cache", action="store_true", help="swift negative control: module caches inside the run directory")
    a.add_argument("--shared", help="macro, swb: directory made once by run.sh, same for both runs: sdks/ (Swift SDK bundle carrying the macro plugin) and dev-stubs/ (DEVELOPER_DIR for Swift Build)")
    a.add_argument("--no-det-hash", action="store_true", help="swift negative control: leave SWIFT_DETERMINISTIC_HASHING unset"); a.add_argument("--naive", action="store_true", help="skip the zip/dmg normalisation (shows what an unprepared pipeline does)"); a = a.parse_args()
    R = os.path.abspath(a.run); shutil.rmtree(R, ignore_errors=True); os.makedirs(R + "/out")
    DL = a.downloads; LLVM = f"{DL}/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"; SDKS = f"{DL}/xcode-27-cirrus/sdks"
    RC = glob.glob(f"{DL}/rcodesign-0.29.0/*/rcodesign")[0]
    env = dict(os.environ, SOURCE_DATE_EPOCH="1700000000", TZ="UTC", LC_ALL="C"); os.environ.update(env)
    if a.lang != "objc" and not a.no_det_hash: os.environ["SWIFT_DETERMINISTIC_HASHING"] = "1"   # Swift Dictionary order is seeded per process
    # source tree: same bytes, different mtimes per run
    src = R + "/src"; os.makedirs(src); t = time.time() + a.skew
    PK = ("spm", "macro", "swb")
    if a.lang in PK: shutil.copytree(f"{H}/macropkg" if a.lang == "macro" else f"{H}/pkg", src + "/pkg"); [os.utime(os.path.join(dp, x), (t, t)) for dp, _, fn in os.walk(src + "/pkg") for x in fn]
    for f in (["hello_foundation.m"] if a.lang == "objc" else [] if a.lang in PK else ["main.swift", "Greeter.swift", "Ext.swift"]):
        shutil.copy(f"{REPO}/scripts/macos-cross/src/{f}" if a.lang == "objc" else f"{H}/src/{f}", src); os.utime(f"{src}/{f}", (t, t))
    maps = [] if a.no_prefix_map else [f"-ffile-prefix-map={R}=/r", f"-ffile-prefix-map={REPO}=/s"]
    def build(name, target, sdk):
        o = f"{R}/obj/{name}"; os.makedirs(o); exe = f"{R}/bin/{name}"; os.makedirs(os.path.dirname(exe), exist_ok=True)
        sh([f"{LLVM}/clang", "-target", target, "-isysroot", sdk, "-fobjc-arc", "-g", *maps, "-c", f"{src}/hello_foundation.m", "-o", f"{o}/main.o"])
        os.utime(f"{o}/main.o", (1700000000, 1700000000))
        sh([f"{LLVM}/clang", "-target", target, "-isysroot", sdk, f"--ld-path={LLVM}/ld64.lld", "-mlinker-version=1000", f"-Wl,-oso_prefix,{o}/", f"{o}/main.o", "-framework", "Foundation", "-o", exe])
        return exe
    ios_sdk = f"{SDKS}/iPhoneOS.platform/Developer/SDKs/iPhoneOS.sdk"; mac_sdk = f"{SDKS}/MacOSX.platform/Developer/SDKs/MacOSX.sdk"
    work = R   # PK langs may build elsewhere (see spmbuild)
    parts = {}   # extra bundles of the Swift fixture: framework per platform, iOS extension
    if a.lang == "objc":
        ios = build("ios", "arm64-apple-ios27.0", ios_sdk)
        mac = build("mac-arm64", "arm64-apple-macos27.0", mac_sdk)
    elif a.lang in PK:
        # SwiftPM (2.INIX-217): `swift build` with the Darwin Swift SDK in ~/.swiftpm. ld.gold is a host linker, so build tools and manifests use lld.
        TC = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin"; SWB = [TC + "/swift", "build"]
        # macro (2.INIX-395): the Swift SDK bundle in --shared carries the prebuilt Linux plugin. swb: the patched swift-build driver (2.INIX-385) with the Swift Build backend, DEVELOPER_DIR stubs in --shared.
        be = "swiftbuild" if a.lang == "swb" else "native"; prod = "FixtureApp" if a.lang == "macro" else "Demo"
        sdkpath = f"{a.shared}/sdks" if a.lang == "macro" else os.path.expanduser("~/.swiftpm/swift-sdks")
        if a.lang == "swb": SWB = [f"{DL}/../toolchains/swift-build-patched/swift-build"]; os.environ["DEVELOPER_DIR"] = f"{a.shared}/dev-stubs"
        os.environ["PATH"] = TC + ":" + os.environ["PATH"]   # Swift Build looks up swiftc on PATH
        # macro, swb (2.INIX-395): the Swift module hash (__swift_modhash) and the Clang module cache hash directory in the debug info follow from the
        # search paths and the prefix maps of the compile, so a build in a different directory differs even with prefix maps. The package therefore builds at a fixed
        # path outside the run directory (--fixed, emptied per run) and only the products come back; --no-fixed-cache (probe) and --no-prefix-map (control) build inside the run directory.
        work = R if a.lang == "spm" or a.no_fixed_cache or a.no_prefix_map else os.path.abspath(a.fixed) + "/w"
        if work != R:
            shutil.rmtree(work, ignore_errors=True); os.makedirs(work); shutil.copytree(src + "/pkg", work + "/pkg"); pkg = work + "/pkg"
        else: pkg = src + "/pkg"
        def spmbuild(name, triple):
            sp = f"{work}/b-{name}"; os.makedirs(R + "/bin", exist_ok=True)
            fm = [] if a.no_prefix_map else ["-Xswiftc", "-file-prefix-map", "-Xswiftc", f"{R}=/r", "-Xswiftc", "-file-prefix-map", "-Xswiftc", f"{work}=/r", "-Xcc", f"-ffile-prefix-map={R}=/r", "-Xcc", f"-ffile-prefix-map={work}=/r"] if work != R else \
                 ["-Xswiftc", "-file-prefix-map", "-Xswiftc", f"{R}=/r", "-Xcc", f"-ffile-prefix-map={R}=/r"]
            sh([*SWB, "--swift-sdk", triple, "--build-system", be, "--scratch-path", sp, "--cache-path", work + "/cache", "--config-path", work + "/cfg", "--security-path", work + "/sec",
                "--swift-sdks-path", sdkpath, "--disable-automatic-resolution", "-j", "8", "-c", "release", "-Xbuild-tools-swiftc", "-use-ld=lld", "-Xmanifest", "-use-ld=lld", "-Xlinker", "-oso_prefix", "-Xlinker", work + "/", *fm], cwd=pkg)
            built = glob.glob(f"{sp}/{triple}/release/{prod}") if be == "native" else glob.glob(f"{sp}/out/Products/Release*/{prod}")
            assert len(built) == 1, built; shutil.copy(built[0], f"{R}/bin/{name}"); return f"{R}/bin/{name}"
        ios, mac = spmbuild("ios", "arm64-apple-ios"), spmbuild("mac", "arm64-apple-macosx")
    else:
        # Swift (2.INIX-217). swiftc applies the FIRST matching prefix map. The resource directory and the Swift and clang module caches feed hash names
        # into the debug info, so they live at a fixed path outside the run directory (emptied per run), as in 2.INIX-012.
        SWR = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr"; FIX = R + "/fixed" if a.no_fixed_cache else os.path.abspath(a.fixed)
        if not a.no_fixed_cache: shutil.rmtree(FIX, ignore_errors=True)
        RES = FIX + "/swift-res/lib/swift"; os.makedirs(RES, exist_ok=True)
        for e in sorted(os.listdir(SWR + "/lib/swift")):
            if e not in ("CoreFoundation", "Block", "dispatch", "os", "_FoundationCShims", "_foundation_unicode"): os.symlink(f"{SWR}/lib/swift/{e}", f"{RES}/{e}")
        open(RES + "/module.modulemap", "w").write(open(SWR + "/lib/swift/shims/module.modulemap").read().replace('header "', 'header "shims/'))
        # the clang module cache records input mtimes and the Swift module hash follows from them: pin the resource directory to the epoch
        for e in [RES + "/module.modulemap"] + [f"{RES}/{x}" for x in os.listdir(RES)]: os.utime(e, (1700000000, 1700000000), follow_symlinks=False)
        smaps = [] if a.no_prefix_map else ["-file-prefix-map", f"{R}=/r", "-file-prefix-map", f"{REPO}=/s"]
        def swbuild(name, target, sdk, mac_os):
            o = f"{R}/obj/{name}"; os.makedirs(o); os.makedirs(f"{R}/bin/{name}")
            sw = [f"{SWR}/bin/swiftc", "-target", target, "-sdk", sdk, "-resource-dir", RES, "-Xcc", "-isystem", "-Xcc", f"{SWR}/lib/swift/clang/include", "-module-cache-path", f"{FIX}/mc-{name}",
                  "-Xcc", f"-fmodules-cache-path={FIX}/cmc-{name}", "-g", *smaps]
            ld = [f"{LLVM}/clang", "-target", target, "-isysroot", sdk, f"--ld-path={LLVM}/ld64.lld", "-mlinker-version=1000", f"-Wl,-oso_prefix,{o}/", "-L" + sdk + "/usr/lib/swift", "-framework", "Foundation"]
            fwid = "Greeter.framework/Versions/A/Greeter" if mac_os else "Greeter.framework/Greeter"
            sh([*sw, "-module-name", "Greeter", "-parse-as-library", "-emit-module", "-emit-module-path", f"{o}/Greeter.swiftmodule", "-c", f"{src}/Greeter.swift", "-o", f"{o}/Greeter.o"])
            sh([*sw, "-module-name", "Demo", "-I", o, "-c", f"{src}/main.swift", "-o", f"{o}/main.o"])
            if not mac_os: sh([*sw, "-module-name", "Ext", "-parse-as-library", "-application-extension", "-c", f"{src}/Ext.swift", "-o", f"{o}/Ext.o"])
            for x in glob.glob(o + "/*.o"): os.utime(x, (1700000000, 1700000000))   # object mtimes feed the ld64.lld LC_UUID hash
            sh([*ld, "-dynamiclib", "-install_name", "@rpath/" + fwid, f"{o}/Greeter.o", "-o", f"{R}/bin/{name}/Greeter"])
            sh([*ld, "-Wl,-rpath,@executable_path/" + ("../Frameworks" if mac_os else "Frameworks"), f"{o}/main.o", f"{R}/bin/{name}/Greeter", "-o", f"{R}/bin/{name}/Demo"])
            if not mac_os: sh([*ld, "-fapplication-extension", "-Wl,-e,_NSExtensionMain", "-Wl,-rpath,@executable_path/Frameworks", "-Wl,-rpath,@executable_path/../../Frameworks", f"{o}/Ext.o", f"{R}/bin/{name}/Greeter", "-o", f"{R}/bin/{name}/Ext"])
            return {k: f"{R}/bin/{name}/{k}" for k in ("Demo", "Greeter", "Ext") if os.path.exists(f"{R}/bin/{name}/{k}")}
        i, m1 = swbuild("ios", "arm64-apple-ios27.0", ios_sdk, False), swbuild("mac-arm64", "arm64-apple-macos27.0", mac_sdk, True)   # 10.INIX-919: macOS arm64 only
        ios = i["Demo"]; mac = m1["Demo"]
        macfw = m1["Greeter"]; parts = dict(ios_fw=i["Greeter"], ios_ext=i["Ext"], mac_fw=macfw)
    # dSYM: DWARF companion from the debug map (object paths relative to oso_prefix)
    dw = R + "/dsym/Demo"; os.makedirs(os.path.dirname(dw)); sh([f"{LLVM}/dsymutil", f"--oso-prefix={work}/" + ("" if a.lang in PK else "obj/ios/"), ios, "-o", dw])
    dwarfs = {"Demo.app": dw + "/Contents/Resources/DWARF/" + os.path.basename(ios)}
    if parts:
        for k, bundle in (("ios_fw", "Greeter.framework"), ("ios_ext", "Ext.appex")):
            d = f"{R}/dsym/{k}"; sh([f"{LLVM}/dsymutil", f"--oso-prefix={R}/obj/ios/", parts[k], "-o", d]); dwarfs[bundle] = d + "/Contents/Resources/DWARF/" + os.path.basename(parts[k])
    sset = lambda sdk: sdk + "/SDKSettings.json"
    ident = a.ident; team = "TESTTEAM01"; prof = glob.glob(ident + "/*.mobileprovision")[0]
    pem = [f"--pem-file={ident}/{p}" for p in ("dev.pem", "dev.key", "wwdr.pem")]
    when = [] if a.signing_time == "now" else ["--signing-time", a.signing_time]
    ts = ["--timestamp-url", a.tsa]
    def sign(path, extra=()): sh([RC, "sign", *pem, *ts, *when, *extra, path])
    def spec(plat, sdk, exe, fam=None):
        b = lambda kind, name, exe, **x: dict(kind=kind, platform=plat, name=name, bundle_id="org.inix.repro" + ("" if kind == "app" else "." + name.lower()), executable=exe, min_os="27.0", sdk_settings=sset(sdk), version="1.0", build="1", **x)
        if not parts: return b("app", "Demo", exe, **({"device_family": fam} if fam else {}))
        ext = [b("appex", "Ext", parts["ios_ext"], device_family=fam, info={"NSExtension": {"NSExtensionPointIdentifier": "com.apple.widget-extension", "NSExtensionPrincipalClass": "ReproExtension"}})] if fam else []
        return b("app", "Demo", exe, frameworks=[b("framework", "Greeter", parts["ios_fw" if fam else "mac_fw"], **({"device_family": fam} if fam else {}))], plugins=ext, **({"device_family": fam} if fam else {}))
    # iOS: .xcarchive, embed profile, sign inside the archive, export .ipa
    arc = make_xcarchive(spec("iphoneos", ios_sdk, ios, [1, 2]), R + "/out", dwarf=dwarfs, created=__import__("datetime").datetime(2025, 1, 1), signing_identity="Apple Development: Test Developer (TESTTEAM01)", team=team)
    iapp = arc + "/Products/Applications/Demo.app"; shutil.copy(prof, iapp + "/embedded.mobileprovision")
    ent = R + "/ent.plist"; pl = plistlib.loads(sh(["openssl", "cms", "-verify", "-noverify", "-inform", "DER", "-in", prof]))
    plistlib.dump(pl["Entitlements"], open(ent, "wb")); sign(iapp, ["-e", ent])
    ipa = export_ipa(arc, R + "/out/export")
    # macOS: app, hardened runtime signing, zip, dmg
    mapp = assemble(spec("macosx", mac_sdk, mac), R + "/out/mac"); sign(mapp, ["--code-signature-flags", "runtime"])
    zp = zip_tree(mapp, R + "/out/Demo-mac.zip", not a.naive)
    if a.naive: os.environ.pop("SOURCE_DATE_EPOCH")   # xorriso then stamps the real clock and the staging times
    dmg = make_macos_dmg(mapp, R + "/out/Demo.dmg"); sign(dmg)   # rcodesign signs a UDIF in its koly trailer
    res = {}
    for dp, _, fn in os.walk(R + "/out"):
        for n in fn: p = os.path.join(dp, n); res[os.path.relpath(p, R + "/out")] = hashlib.sha256(open(p, "rb").read()).hexdigest()
    json.dump(dict(sorted(res.items())), open(R + "/sha256.json", "w"), indent=1)
    print(f"built {len(res)} files in {R}")
if __name__ == "__main__": main()
