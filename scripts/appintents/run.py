#!/usr/bin/env python3
"""5.INIX-139: make Metadata.appintents on Linux for the App Intents in examples/system-caps and place it in a bundle.

  systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M python3 -I scripts/appintents/run.py \
    --downloads DIR --work DIR --target iphoneos --bundle SysCaps.app [--executable BIN] [--src DIR --module NAME [--bundle-id ID]]
Compiles the probe module with swiftc -emit-const-values (the same flags Xcode passes), runs appintentsmeta.py (Linux stand-in for
appintentsmetadataprocessor, MIT, from omarchy-apple-dev), copies Metadata.appintents into the bundle and runs check.py.
root.ssu.yaml and nlu/ (appintentsnltrainingprocessor, iOS targets only) are produced when --ssu-resources points at a copy of Xcode's
SiriSSUKitModel Resources (prefix/, standardAppShortcutNegatives/; the Xcode 27 extract lacks them, INIX-203); --app-name sets the display name.
"""
import argparse, os, plistlib, shutil, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
from check import check
# target -> (SDK dir, triple)
T = {"iphoneos": ("iPhoneOS", "arm64-apple-ios17.0"), "iphonesimulator": ("iPhoneSimulator", "arm64-apple-ios17.0-simulator"),
     "macosx": ("MacOSX", "arm64-apple-macos14.0"), "appletvos": ("AppleTVOS", "arm64-apple-tvos17.0"),
     "watchos": ("WatchOS", "arm64_32-apple-watchos10.0"), "xros": ("XROS", "arm64-apple-xros1.0"),
     "watchsimulator": ("WatchSimulator", "arm64-apple-watchos10.0-simulator"), "xrsimulator": ("XRSimulator", "arm64-apple-xros1.0-simulator")}
PROTOCOLS = '["AppIntent","AppShortcutsProvider","AppEntity","AppEnum","EntityQuery","AppIntentsPackage"]'


def main():
    ap = argparse.ArgumentParser()
    for n in ("downloads", "work", "bundle"):
        ap.add_argument("--" + n, required=True)
    ap.add_argument("--target", default="iphoneos", choices=T); ap.add_argument("--executable")
    # INIX-204: --src/--module also run the app extension (Sources/Widget) and the Xcode-oracle reconstruction (fixtures/tav).
    ap.add_argument("--src"); ap.add_argument("--module", default="SysCaps"); ap.add_argument("--bundle-id", default="uk.co.dynacom.inix.syscaps")
    ap.add_argument("--triple", help="override the target triple, e.g. arm64-apple-xros26.0 (WidgetKit needs visionOS 26.0; INIX-252)")
    # INIX-251: a framework module and an app that imports it. --emit-module writes the module (with --module-dir for the importing run); --dependency-metadata passes the framework's extract.actionsdata.
    ap.add_argument("--emit-module", action="store_true"); ap.add_argument("--module-dir", action="append", default=[]); ap.add_argument("--dependency-metadata", action="append", default=[])
    ap.add_argument("--ssu-resources"); ap.add_argument("--app-name", default="SSU Probe")
    a = ap.parse_args(); DL, W = os.path.abspath(a.downloads), os.path.abspath(a.work)
    sdkn, triple = T[a.target]; triple = a.triple or triple
    SW = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr"; sdk = f"{DL}/xcode-27-cirrus/sdks/{sdkn}.platform/Developer/SDKs/{sdkn}.sdk"
    shutil.rmtree(W, ignore_errors=True); os.makedirs(f"{W}/cv"); RES = f"{W}/res/lib/swift"; os.makedirs(RES)
    for e in os.listdir(f"{SW}/lib/swift"):
        if e not in ("CoreFoundation", "Block", "dispatch", "os", "_FoundationCShims", "_foundation_unicode"):
            os.symlink(f"{SW}/lib/swift/{e}", f"{RES}/{e}")
    open(f"{RES}/module.modulemap", "w").write(open(f"{SW}/lib/swift/shims/module.modulemap").read().replace('header "', 'header "shims/'))
    open(f"{W}/protocols.json", "w").write(PROTOCOLS)
    src = a.src or f"{REPO}/examples/system-caps/Sources/SysCaps"; M = a.module
    sh = lambda argv: subprocess.run(argv, check=True)
    sh([f"{SW}/bin/swiftc", "-target", triple, "-sdk", sdk, "-resource-dir", RES, "-Xcc", "-isystem", "-Xcc", f"{SW}/lib/swift/clang/include", "-module-cache-path", f"{W}/mc",
        "-Xcc", f"-fmodules-cache-path={W}/cmc", "-swift-version", "6", "-parse-as-library", "-module-name", M, "-wmo", *(["-emit-module", "-emit-module-path", f"{W}/cv/{M}.swiftmodule"] if a.emit_module else []),
        *(x for d in a.module_dir for x in ("-I", os.path.abspath(d))), "-emit-const-values",
        "-const-gather-protocols-list", f"{W}/protocols.json", "-c", *sorted(os.path.join(src, s) for s in os.listdir(src)), "-o", f"{W}/cv/{M}.o"])
    # Xcode trains App Shortcuts for iOS targets only, and only the SiriSSUKitModel resources make that possible.
    train = a.ssu_resources and a.target.startswith("iphone")
    os.makedirs(f"{W}/out"); plistlib.dump({"CFBundleDisplayName": a.app_name, "CFBundleDevelopmentRegion": "en"}, open(f"{W}/out/Info.plist", "wb"))
    sh([sys.executable, "-I", f"{HERE}/appintentsmeta.py", "--module-name", M, "--bundle-identifier", a.bundle_id, "--output", W + "/out",
        "--platform-family", "iOS" if train else "none", *(["--ssu-resources", a.ssu_resources] if train else []),
        *(x for d in a.dependency_metadata for x in ("--dependency-metadata", d)), "--const-values", f"{W}/cv/{M}.swiftconstvalues"])
    dest = os.path.join(a.bundle, "Contents/Resources" if a.target == "macosx" else "")
    shutil.rmtree(f"{dest}/Metadata.appintents", ignore_errors=True); shutil.copytree(f"{W}/out/Metadata.appintents", f"{dest}/Metadata.appintents")
    e = check(a.bundle, a.executable); print("\n".join(e) or "check ok"); sys.exit(1 if e else 0)


if __name__ == "__main__":
    main()
