#!/usr/bin/env python3
"""6.INIX-160: prove swiftc 6.4.1 on Linux loads the SDK's SwiftUI cross-import overlays only with `-Xfrontend -enable-cross-import-overlays`.

  python3 -I scripts/crossimport/check.py --downloads DIR --work DIR

Each case type-checks a snippet against an Xcode 27.0 SDK twice: without the flag it must fail with "cannot find ..." and with the flag it must pass.
Cases: PhotosPicker (PhotosUI), Map (MapKit), RealityView (RealityKit, visionOS), plus WidgetKit and Charts as controls that never needed the overlay path.
"""
import argparse, os, subprocess, sys

CASES = [  # id, SDK dir, triple, source, text the failure without the flag must contain (None: control, must pass both ways)
    ("photospicker-ios", "iPhoneOS", "arm64-apple-ios27.0", "import SwiftUI\nimport PhotosUI\nstruct V: View { var s: Binding<PhotosPickerItem?>; var body: some View { PhotosPicker(\"x\", selection: s) } }\n", "cannot find 'PhotosPicker' in scope"),
    ("mapkit-ios", "iPhoneOS", "arm64-apple-ios27.0", "import SwiftUI\nimport MapKit\nstruct V: View { var body: some View { Map() } }\n", "cannot find 'Map' in scope"),
    ("realityview-visionos", "XROS", "arm64-apple-xros27.0", "import SwiftUI\nimport RealityKit\nstruct V: View { var body: some View { RealityView { content in } } }\n", "cannot find 'RealityView' in scope"),
    ("charts-ios", "iPhoneOS", "arm64-apple-ios27.0", "import SwiftUI\nimport Charts\nstruct V: View { var body: some View { Chart { BarMark(x: .value(\"a\", 1), y: .value(\"b\", 2)) } } }\n", None),
    ("widgetkit-ios", "iPhoneOS", "arm64-apple-ios27.0", "import SwiftUI\nimport WidgetKit\nstruct E: TimelineEntry { let date: Date }\nstruct V: View { var body: some View { Text(\"x\") } }\n", None),
]
FLAG = ["-Xfrontend", "-enable-cross-import-overlays"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--downloads", required=True)
    ap.add_argument("--work", required=True)
    a = ap.parse_args()
    DL, W = os.path.abspath(a.downloads), os.path.abspath(a.work)
    SW = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr"
    # Minimal resource dir, as scripts/ios-lab/run.py: drop the Linux-only module dirs that clash with the Darwin SDK.
    RES = f"{W}/swift-res/lib/swift"
    os.makedirs(RES, exist_ok=True)
    for e in os.listdir(f"{SW}/lib/swift"):
        if e not in ("CoreFoundation", "Block", "dispatch", "os", "_FoundationCShims", "_foundation_unicode") and not os.path.lexists(f"{RES}/{e}"):
            os.symlink(f"{SW}/lib/swift/{e}", f"{RES}/{e}")
    open(f"{RES}/module.modulemap", "w").write(open(f"{SW}/lib/swift/shims/module.modulemap").read().replace('header "', 'header "shims/'))
    bad = 0
    for cid, plat, triple, src, expect in CASES:
        sdk = f"{DL}/xcode-27-cirrus/sdks/{plat}.platform/Developer/SDKs/{plat}.sdk"
        f = f"{W}/{cid}.swift"
        open(f, "w").write(src)
        for flag in ([], FLAG):
            p = subprocess.run([f"{SW}/bin/swiftc", "-target", triple, "-sdk", sdk, "-resource-dir", RES, "-Xcc", "-isystem", "-Xcc", f"{SW}/lib/swift/clang/include",
                                "-module-cache-path", f"{W}/mc", "-Xcc", f"-fmodules-cache-path={W}/cmc", "-swift-version", "6", "-typecheck", *flag, f], capture_output=True, text=True)
            out = p.stdout + p.stderr
            want_fail = bool(expect) and not flag
            ok = (p.returncode != 0 and expect in out) if want_fail else p.returncode == 0
            bad += not ok
            print(f"{'PASS' if ok else 'FAIL'} {cid} {'with' if flag else 'without'} -enable-cross-import-overlays: rc={p.returncode}" + ("" if ok else "\n" + out[-600:]))
    sys.exit(1 if bad else 0)


main()
