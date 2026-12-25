#!/usr/bin/env python3
"""5.INIX-252: link the SysCaps app and its Widget App Intents extension on Linux, give each its own Metadata.appintents, check them, and pack the bundles.

  systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M -p IOWeight=10 nice -n19 python3 -I scripts/appintents/ext_run.py \
    --downloads DIR --work DIR --out-dir examples/appintents-ext [--only iphonesimulator,macosx]
Per target: swiftc and ld64.lld (as scripts/system-caps/run.py) build SysCaps and Widget.appex, scripts/bundle/assemble.py lays out the app with the appex in PlugIns,
scripts/appintents/run.py (the INIX-139 stand-in for appintentsmetadataprocessor) writes Metadata.appintents into the app and into the appex, and check.py
--executable proves every mangled type name is in the linked Mach-O. Output: <target>.zip (deterministic) and manifest.json (sha256 of each zip and executable).
The macOS VM runner unpacks these zips (scripts/appintents/mac_oracle.py) and asks Apple's tools about them.
"""
import argparse, hashlib, json, os, shutil, subprocess, sys, zipfile
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(REPO, "scripts/lib"))
from lld_path import ld64_lld
from run import T  # target -> (SDK dir, triple)

# target -> (UI framework, minimum OS, bundle assertions platform key of the 022 assembler)
# WidgetKit needs visionOS 26.0
TARGETS = {"iphoneos": ("UIKit", "17.0"), "iphonesimulator": ("UIKit", "17.0"), "macosx": ("AppKit", "14.0"), "watchos": ("WatchKit", "10.0"), "watchsimulator": ("WatchKit", "10.0"),
           "xros": ("UIKit", "26.0"), "xrsimulator": ("UIKit", "26.0")}
FWS = ["Foundation", "UserNotifications", "AppIntents", "StoreKit", "CloudKit", "CoreLocation"]
EX = f"{REPO}/examples/system-caps"; BUNDLE_ID = "uk.co.dynacom.inix.syscaps"
sh = lambda argv, **k: subprocess.run(argv, check=True, **k)
sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()


def pack(src, dest):
    """Deterministic zip: sorted names, fixed time, mode kept."""
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        for root, dirs, files in os.walk(src):
            dirs.sort()
            for f in sorted(files):
                p = os.path.join(root, f); i = zipfile.ZipInfo(os.path.relpath(p, os.path.dirname(src)), (2026, 1, 1, 0, 0, 0))
                i.external_attr = (os.stat(p).st_mode & 0o777) << 16; i.compress_type = zipfile.ZIP_DEFLATED; z.writestr(i, open(p, "rb").read())


def main():
    ap = argparse.ArgumentParser()
    for n in ("downloads", "work", "out-dir"):
        ap.add_argument("--" + n, required=True)
    ap.add_argument("--only", default=""); a = ap.parse_args()
    DL, W, OUT = os.path.abspath(a.downloads), os.path.abspath(a.work), os.path.abspath(a.out_dir)
    SW = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr"; LLVM = f"{DL}/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"
    env = {k: v for k, v in os.environ.items() if k != "LD_LIBRARY_PATH"}
    shutil.rmtree(W, ignore_errors=True); os.makedirs(W); os.makedirs(OUT, exist_ok=True)
    RES = f"{W}/swift-res/lib/swift"; os.makedirs(RES)
    for e in os.listdir(f"{SW}/lib/swift"):
        if e not in ("CoreFoundation", "Block", "dispatch", "os", "_FoundationCShims", "_foundation_unicode"):
            os.symlink(f"{SW}/lib/swift/{e}", f"{RES}/{e}")
    open(f"{RES}/module.modulemap", "w").write(open(f"{SW}/lib/swift/shims/module.modulemap").read().replace('header "', 'header "shims/'))
    cfg = json.load(open(f"{EX}/config/info.json")); manifest = {}
    for tid, (ui, minos) in TARGETS.items():
        if a.only and tid not in a.only.split(","):
            continue
        sdkn, triple = T[tid]; triple = triple.replace("xros1.0", "xros" + minos); s = f"{DL}/xcode-27-cirrus/sdks/{sdkn}.platform/Developer/SDKs/{sdkn}.sdk"; mac = tid == "macosx"; d = f"{W}/{tid}"; os.makedirs(d)
        shim = f"{d}/shim.o"; sh([f"{LLVM}/clang", "-target", triple, "-isysroot", s, "-c", f"{REPO}/examples/api-canaries/src/compiler_rt_shim.c", "-o", shim], env=env)

        def build(name, src, fws, ext):
            o, x = f"{d}/{name}.o", f"{d}/{name}"
            sh([f"{SW}/bin/swiftc", "-target", triple, "-sdk", s, "-resource-dir", RES, "-Xcc", "-isystem", "-Xcc", f"{SW}/lib/swift/clang/include", "-module-cache-path", f"{W}/mc-{tid}",
                "-Xcc", f"-fmodules-cache-path={W}/cmc-{tid}", "-swift-version", "6", "-parse-as-library", *(["-application-extension"] if ext else []), "-module-name", name, "-wmo", "-c",
                *sorted(os.path.join(src, f) for f in os.listdir(src)), "-o", o], env=env)
            sh([f"{LLVM}/clang", "-target", triple, "-isysroot", s, f"--ld-path={ld64_lld(LLVM, triple)}", "-mlinker-version=1000", o, shim, f"-L{s}/usr/lib/swift",
                *(["-fapplication-extension", "-Wl,-e,_NSExtensionMain"] if ext else []), *[y for f in fws for y in ("-framework", f)], "-o", x], env=env)
            return x
        app_exe = build("SysCaps", f"{EX}/Sources/SysCaps", FWS + [ui], False)
        wid_exe = build("Widget", f"{EX}/Sources/Widget", ["Foundation", "SwiftUI", "WidgetKit"], True)
        sdk_settings = f"{s}/SDKSettings.json"
        plugin = dict(kind="appex", platform=tid, name="Widget", bundle_id=f"{BUNDLE_ID}.widget", executable=wid_exe, min_os=minos, sdk_settings=sdk_settings, info=cfg["extensions"]["Widget"])
        # A watchOS app with no companion installs on a simulator only as a stand-alone app (WKWatchOnly; with only WKRunsIndependentlyOfCompanionApp it wants a companion id).
        info = dict(cfg["common"], **({"NSPrincipalClass": "NSApplication"} if mac else {}), **({"WKWatchOnly": True} if tid.startswith("watch") else {}))  # not WKRunsIndependentlyOfCompanionApp: the simulator refuses both together
        spec = dict(kind="app", platform=tid, name="SysCaps", bundle_id=BUNDLE_ID, executable=app_exe, min_os=minos, sdk_settings=sdk_settings, info=info,
                    privacy=f"{EX}/config/PrivacyInfo.xcprivacy", plugins=[plugin], independent=False)
        json.dump(spec, open(f"{d}/spec.json", "w"), indent=1)
        sh([sys.executable, "-I", f"{REPO}/scripts/bundle/assemble.py", f"{d}/spec.json", f"{d}/out"], env=env)
        app = f"{d}/out/SysCaps.app"; appex = f"{app}/{'Contents/' if mac else ''}PlugIns/Widget.appex"
        common = ["--downloads", DL, "--target", tid, "--triple", triple]
        sh([sys.executable, "-I", f"{HERE}/run.py", *common, "--work", f"{d}/ai-app", "--bundle", app, "--executable", app_exe], env=env)
        sh([sys.executable, "-I", f"{HERE}/run.py", *common, "--work", f"{d}/ai-ext", "--bundle", appex, "--executable", wid_exe, "--src", f"{EX}/Sources/Widget", "--module", "Widget",
            "--bundle-id", f"{BUNDLE_ID}.widget"], env=env)
        for mod in ("SysCaps", "Widget"):  # the compiler's const values, for replaying Apple's processor on the Linux-linked executables
            os.makedirs(f"{OUT}/constvalues/{tid}", exist_ok=True)
            cv = open(f"{d}/ai-{'app' if mod == 'SysCaps' else 'ext'}/cv/{mod}.swiftconstvalues").read()
            assert f"{EX}/Sources/" in cv and "/home/" not in cv.replace(f"{EX}/Sources/", "")  # the only host path is the source directory, which the Mac side points at its copy
            open(f"{OUT}/constvalues/{tid}/{mod}.swiftconstvalues", "w").write(cv.replace(f"{EX}/Sources/", "$SRC/"))
        z = f"{OUT}/{tid}.zip"; pack(app, z)
        manifest[tid] = {"zip": os.path.basename(z), "zip_sha256": sha(z), "app_executable_sha256": sha(app_exe), "widget_executable_sha256": sha(wid_exe), "triple": triple}
        print(tid, "ok", flush=True)
    old = json.load(open(f"{OUT}/manifest.json")) if os.path.exists(f"{OUT}/manifest.json") else {}  # a partial run keeps the other platforms
    json.dump({**old, **manifest}, open(f"{OUT}/manifest.json", "w"), indent=1, sort_keys=True); open(f"{OUT}/manifest.json", "a").write("\n")


if __name__ == "__main__":
    main()
