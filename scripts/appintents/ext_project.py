#!/usr/bin/env python3
"""Write one Xcode project per platform for the INIX-252 oracle: the SysCaps app and its Widget App Intents extension, built from the same
sources (examples/system-caps/Sources/SysCaps and /Widget) that scripts/appintents/ext_run.py links on Linux.

  python3 -I scripts/appintents/ext_project.py OUT_DIR
Standard library only. Reuses scripts/bundle/xcode_projects.py.
"""
import os, shutil, sys
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE)); sys.path.insert(0, f"{REPO}/scripts/bundle")
from xcode_projects import project, EXT_PLIST

EX = f"{REPO}/examples/system-caps/Sources"
WATCH = {"INFOPLIST_KEY_WKApplication": "YES", "INFOPLIST_KEY_WKRunsIndependentlyOfCompanionApp": "YES", "WATCHOS_DEPLOYMENT_TARGET": "10.0"}
# WidgetKit needs visionOS 26.0.
# platform id (as ext_run.py) -> (xcodebuild destination, SDKROOT, SUPPORTED_PLATFORMS, deployment settings)
PLATFORMS = {
    "iphoneos": ("generic/platform=iOS", "iphoneos", "iphoneos iphonesimulator", {"IPHONEOS_DEPLOYMENT_TARGET": "17.0", "TARGETED_DEVICE_FAMILY": "1,2"}),
    "iphonesimulator": ("generic/platform=iOS Simulator", "iphoneos", "iphoneos iphonesimulator", {"IPHONEOS_DEPLOYMENT_TARGET": "17.0", "TARGETED_DEVICE_FAMILY": "1,2"}),
    "macosx": ("generic/platform=macOS", "macosx", "macosx", {"MACOSX_DEPLOYMENT_TARGET": "14.0"}),
    "watchos": ("generic/platform=watchOS", "watchos", "watchos watchsimulator", WATCH),
    "watchsimulator": ("generic/platform=watchOS Simulator", "watchos", "watchos watchsimulator", WATCH),
    "xros": ("generic/platform=visionOS", "xros", "xros xrsimulator", {"XROS_DEPLOYMENT_TARGET": "26.0"}),
    "xrsimulator": ("generic/platform=visionOS Simulator", "xros", "xros xrsimulator", {"XROS_DEPLOYMENT_TARGET": "26.0"}),
}
BUNDLE_ID = "uk.co.dynacom.inix.syscaps"


def write(out, tid):
    _, sdkroot, plats, dep = PLATFORMS[tid]; d = os.path.join(out, tid); os.makedirs(f"{d}/AIExt.xcodeproj", exist_ok=True)
    files = {}
    for mod in ("SysCaps", "Widget"):
        os.makedirs(f"{d}/{mod}", exist_ok=True); files[mod] = []
        for f in sorted(os.listdir(f"{EX}/{mod}")):
            shutil.copy(f"{EX}/{mod}/{f}", f"{d}/{mod}/{f}"); files[mod].append(f"{mod}/{f}")
    open(f"{d}/Extension.plist", "w").write(EXT_PLIST)
    s = {"SWIFT_VERSION": "6.0", **dep}
    open(f"{d}/AIExt.xcodeproj/project.pbxproj", "w").write(project([
        dict(name="SysCaps", bundle_id=BUNDLE_ID, sdkroot=sdkroot, platforms=plats, settings=s, files=files["SysCaps"], deps=["Widget"], embed_appex=["Widget"]),
        dict(name="Widget", bundle_id=BUNDLE_ID + ".widget", sdkroot=sdkroot, platforms=plats, settings=s, files=files["Widget"], appex=True)]))
    return d


if __name__ == "__main__":
    for tid in PLATFORMS:
        print("wrote", write(sys.argv[1], tid))
