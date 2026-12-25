#!/usr/bin/env python3 -I
"""2.INIX-186: assemble the iOS simulator UI-test layout that `xcodebuild build-for-testing` produces, and its .xctestrun, without Xcode. Python standard library only.

  python3 -I scripts/xctest/uitest_layout.py --host-app UIProbe.app --xctest LaunchUITests.xctest --xcode /Applications/Xcode.app/Contents/Developer --out PRODUCTS

PRODUCTS gets what the Xcode 26.0 reference holds (docs/research/inix-186-xctest-runner.md section 2): `Debug-iphonesimulator/<Name>-Runner.app` (the arm64 slice of Xcode's
XCTRunner template, its Info.plist with the two placeholders filled, PkgInfo, the test bundle in PlugIns, and the test frameworks in Frameworks), the target app next to
it, and `<Name>.xctestrun` for `xcodebuild test-without-building -xctestrun`. The runner executable and the frameworks are Apple files that come from --xcode (the platform
developer folder, as in Xcode) and are never committed. Nothing is signed here: sign inside out afterwards (scripts/xctest/runner_oracle.sh does it ad hoc).
"""
import argparse, os, plistlib, shutil, struct, sys

PLAT = "Platforms/iPhoneSimulator.platform/Developer"  # the iOS entry of TARGETS
# What the Xcode 26.0 reference copies into the runner's Frameworks: (folder under PLAT, name).
FRAMEWORKS = [("Library/Frameworks", "Testing"), ("Library/PrivateFrameworks", "XCTAutomationSupport"), ("Library/Frameworks", "XCTest"), ("Library/PrivateFrameworks", "XCTestCore"),
              ("Library/PrivateFrameworks", "XCTestSupport"), ("Library/Frameworks", "XCUIAutomation"), ("Library/PrivateFrameworks", "XCUnit")]
ARM64 = 0x0100000C
# 10.INIX-495: target -> (platform folder under Platforms, products configuration folder). The iOS entry is the Xcode 26.0 reference; the others use Xcode's naming
# (Debug-appletvsimulator, Debug-watchsimulator, Debug for macOS) and the same template/framework recipe, found by name, whatever of it the platform folder has.
TARGETS = {"ios": ("iPhoneSimulator.platform", "Debug-iphonesimulator"), "tvos": ("AppleTVSimulator.platform", "Debug-appletvsimulator"),
           "watchos": ("WatchSimulator.platform", "Debug-watchsimulator"), "visionos": ("XRSimulator.platform", "Debug-xrsimulator"), "macos": ("MacOSX.platform", "Debug")}


def thin(src, dst):
    """Write the arm64 slice of a fat Mach-O (a thin file is copied)."""
    d = open(src, "rb").read()
    if d[:4] == b"\xca\xfe\xba\xbe":
        for i in range(struct.unpack(">I", d[4:8])[0]):
            cpu, _, off, size, _ = struct.unpack(">5I", d[8 + 20 * i:28 + 20 * i])
            if cpu == ARM64:
                d = d[off:off + size]; break
        else:
            raise ValueError(f"{src}: no arm64 slice")
    if os.path.exists(dst):
        os.chmod(dst, 0o755)
    open(dst, "wb").write(d); os.chmod(dst, 0o755)


def runner_info(template, name, bundle_id):
    """The template Info.plist with its $(WRAPPEDPRODUCTNAME) and $(WRAPPEDPRODUCTBUNDLEIDENTIFIER) placeholders filled, as Xcode does."""
    fill = {"$(WRAPPEDPRODUCTNAME)": name, "$(WRAPPEDPRODUCTBUNDLEIDENTIFIER)": bundle_id}
    info = plistlib.load(open(template, "rb"))
    for k in ("CFBundleName", "CFBundleExecutable", "CFBundleIdentifier"):
        info[k] = fill[info[k]]
    return info


def xctestrun(name, scheme, app, app_id, runner, runner_id, test_id, container="Ref", config="Debug-iphonesimulator", platform="iPhoneSimulator.platform", mac=False, target_id=None):
    """The .xctestrun of the Xcode 26.0 reference (examples/xctest-runner-ref/expected.xctestrun) for a UI test bundle hosted by a runner app."""
    root = "__TESTROOT__/" + config
    host = f"{root}/{runner}"
    env = {"APP_DISTRIBUTOR_ID_OVERRIDE": "com.apple.AppStore", "DYLD_FRAMEWORK_PATH": root, "DYLD_LIBRARY_PATH": root, "XCODE_SCHEME_NAME": scheme,
           "__XCODE_BUILT_PRODUCTS_DIR_PATHS": root, "__XPC_DYLD_FRAMEWORK_PATH": root, "__XPC_DYLD_LIBRARY_PATH": root}
    tenv = {"DYLD_FRAMEWORK_PATH": root + f":__PLATFORMS__/{platform}/Developer/Library/Frameworks",
            "DYLD_INSERT_LIBRARIES": "__SIMRUNTIMEROOT__/usr/lib/libMainThreadChecker.dylib:/usr/lib/libRPAC.dylib",
            "DYLD_LIBRARY_PATH": root + f":__PLATFORMS__/{platform}/Developer/usr/lib", "PERFC_SUPPRESS_SYSTEM_REPORTS": "1",
            "XCODE_SCHEME_NAME": scheme, "__XCODE_BUILT_PRODUCTS_DIR_PATHS": root, "__XPC_DYLD_FRAMEWORK_PATH": root, "__XPC_DYLD_LIBRARY_PATH": root}
    if target_id:  # 10.INIX-495: tests that read INIX_TARGET_APP_ID drive this app instead of the UIProbe host
        tenv["INIX_TARGET_APP_ID"] = target_id
    if mac:  # no simulator runtime: the main thread checker comes from the platform, and libRPAC is a simulator-only insert
        del tenv["DYLD_INSERT_LIBRARIES"]
    rc = {name: {
        "BlueprintName": name, "BlueprintProviderName": container, "BlueprintProviderRelativePath": container + ".xcodeproj",
        "BundleIdentifiersForCrashReportEmphasis": [app_id, test_id], "CommandLineArguments": [], "DefaultTestExecutionTimeAllowance": 600,
        "DependentProductPaths": [f"{root}/{runner}", f"{root}/{runner}/PlugIns/{name}.xctest", f"{root}/{app}"], "DiagnosticCollectionPolicy": 1,
        "EnvironmentVariables": {"APP_DISTRIBUTOR_ID_OVERRIDE": "com.apple.AppStore", "DYLD_INSERT_LIBRARIES": "/usr/lib/libRPAC.dylib", "OS_ACTIVITY_DT_MODE": "YES",
                                 "PERFC_ENABLE_EXTENDED_DIAGNOSTIC_FORMAT": "1", "PERFC_ENABLE_PROFILE_MODE": "1", "PERFC_RESET_INSERT_LIBRARIES": "1",
                                 "PERFC_SUPPRESS_SYSTEM_REPORTS": "1", "SQLITE_ENABLE_THREAD_ASSERTIONS": "1", "TERM": "dumb"},
        "IsUITestBundle": True, "IsXCTRunnerHostedTestBundle": True, "PreferredScreenCaptureFormat": "screenRecording", "ProductModuleName": name, "RunOrder": 0,
        "SystemAttachmentLifetime": "deleteOnSuccess", "TestBundlePath": f"__TESTHOST__/PlugIns/{name}.xctest", "TestHostBundleIdentifier": runner_id,
        "TestHostPath": host, "TestLanguage": "", "TestRegion": "", "TestTimeoutsEnabled": False,
        "TestingEnvironmentVariables": tenv,
        "ToolchainsSettingValue": [], "UITargetAppCommandLineArguments": [], "UITargetAppEnvironmentVariables": env, "UITargetAppPath": f"{root}/{app}",
        "UITargetAppPerformanceAntipatternCheckerEnabled": True, "UserAttachmentLifetime": "deleteOnSuccess"},
        "__xctestrun_metadata__": {"ContainerInfo": {"ContainerName": container, "SchemeName": scheme}, "FormatVersion": 1}}
    if mac:
        e = rc[name]["EnvironmentVariables"]; e.pop("DYLD_INSERT_LIBRARIES")
        rc[name]["TestBundlePath"] = f"__TESTHOST__/Contents/PlugIns/{name}.xctest"
        rc[name]["DependentProductPaths"][1] = f"{root}/{runner}/Contents/PlugIns/{name}.xctest"
    return rc


def copy_framework(src, dst):
    """Copy a test framework thinned to arm64. Flat (iOS-like) frameworks keep binary, Info.plist and version.plist; a deep macOS framework (Versions/A, symlinks) is copied without Headers and Modules."""
    fw = os.path.basename(src)[:-len(".framework")]
    if os.path.islink(os.path.join(src, fw)):  # deep bundle
        shutil.copytree(src, dst, symlinks=True, ignore=shutil.ignore_patterns("Headers", "Modules", "PrivateHeaders", "_CodeSignature"))
        real = os.path.realpath(os.path.join(dst, fw))  # relative links, so this stays inside dst
        thin(real, real)
        return
    os.makedirs(dst)
    for f in ("Info.plist", "version.plist"):
        shutil.copy(os.path.join(src, f), dst)
    thin(os.path.join(src, fw), os.path.join(dst, fw))


def no_test_bundles(keep_signatures):
    """shutil ignore function: drop *.xctest from a PlugIns folder (and the folder when nothing else is in it), and _CodeSignature unless the signatures are kept."""
    def ig(d, names):
        out = [] if keep_signatures else [n for n in names if n == "_CodeSignature"]
        if "PlugIns" in names and all(x.endswith(".xctest") for x in os.listdir(os.path.join(d, "PlugIns"))):
            out.append("PlugIns")
        if os.path.basename(d) == "PlugIns":
            out += [n for n in names if n.endswith(".xctest")]
        return out
    return ig


def assemble_products(host_app, xctest, xcode_dev, out, config=None, target="ios", keep_signatures=False, platform_dev=None):
    """Build PRODUCTS/<config>/{<Name>-Runner.app, <host>.app} and PRODUCTS/<Name>.xctestrun; return the .xctestrun path.
    target (10.INIX-495) is ios, tvos, watchos, visionos (simulators) or macos. A macOS runner has the Contents layout and the test bundle sits in Contents/PlugIns. A test framework the platform
    folder lacks is skipped with a note on stderr (iOS keeps the Xcode 26.0 recipe, so a missing one is an error there). keep_signatures keeps the code signatures already on the
    host app and test bundle (for example the ad hoc ones rcodesign made on Linux); the runner and the Apple frameworks are never signed here.
    platform_dev (14.INIX-813): when given, use this platform Developer directory directly (e.g. INIX_SIM_DEVELOPER) instead of <xcode_dev>/Platforms/<Platform>/Developer."""
    pfolder, dconfig = TARGETS[target]
    config = config or dconfig
    mac = target == "macos"
    P = platform_dev if platform_dev else os.path.join(xcode_dev, "Platforms", pfolder, "Developer")
    name = os.path.basename(xctest.rstrip("/"))[:-len(".xctest")]
    runner = f"{name}-Runner"
    test_id = plistlib.load(open(os.path.join(xctest, "Contents/Info.plist" if mac else "Info.plist"), "rb"))["CFBundleIdentifier"]
    app = os.path.basename(host_app.rstrip("/"))
    app_id = plistlib.load(open(os.path.join(host_app, "Contents/Info.plist" if mac else "Info.plist"), "rb"))["CFBundleIdentifier"]
    d = os.path.join(out, config)
    shutil.rmtree(d, ignore_errors=True); os.makedirs(d)
    shutil.copytree(host_app, os.path.join(d, app), symlinks=True, ignore=no_test_bundles(keep_signatures))
    R = os.path.join(d, runner + ".app")
    T = os.path.join(P, "Library/Xcode/Agents/XCTRunner.app")
    B = os.path.join(R, "Contents") if mac else R   # bundle content root
    TB = os.path.join(T, "Contents") if mac else T
    os.makedirs(os.path.join(B, "PlugIns")); os.makedirs(os.path.join(B, "Frameworks"))
    if mac:
        os.makedirs(os.path.join(B, "MacOS"))
    thin(os.path.join(TB, "MacOS/XCTRunner" if mac else "XCTRunner"), os.path.join(B, "MacOS", runner) if mac else os.path.join(R, runner))
    with open(os.path.join(B, "Info.plist"), "wb") as f:
        plistlib.dump(runner_info(os.path.join(TB, "Info.plist"), runner, test_id + ".xctrunner"), f, fmt=plistlib.FMT_BINARY)
    if os.path.exists(os.path.join(TB, "PkgInfo")):
        shutil.copy(os.path.join(TB, "PkgInfo"), os.path.join(B, "PkgInfo"))
    ign = ["_CodeSignature"] if not keep_signatures else []
    shutil.copytree(xctest, os.path.join(B, "PlugIns", name + ".xctest"), symlinks=True, ignore=shutil.ignore_patterns(*ign))
    for sub, fw in FRAMEWORKS:  # binary, Info.plist and version.plist only, thinned to arm64 (the reference has no Headers or Modules)
        src = os.path.join(P, sub, fw + ".framework")
        if not os.path.isdir(src) and target != "ios":
            print(f"note: {target}: no {fw}.framework in {sub}", file=sys.stderr); continue
        copy_framework(src, os.path.join(B, "Frameworks", fw + ".framework"))
    lib = os.path.join(P, "usr/lib/libXCTestSwiftSupport.dylib")
    if os.path.exists(lib) or target == "ios":
        thin(lib, os.path.join(B, "Frameworks/libXCTestSwiftSupport.dylib"))
    else:
        print(f"note: {target}: no libXCTestSwiftSupport.dylib", file=sys.stderr)
    rc = os.path.join(out, name + ".xctestrun")
    with open(rc, "wb") as f:
        plistlib.dump(xctestrun(name, os.path.splitext(app)[0], app, app_id, runner + ".app", test_id + ".xctrunner", test_id, config=config, platform=pfolder, mac=mac, target_id=None if target == "ios" else app_id), f)
    return rc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host-app", required=True, help="the app under test (its PlugIns are not copied)")
    ap.add_argument("--xctest", required=True, help="the UI test bundle")
    ap.add_argument("--xcode", help="Xcode Developer folder, for the XCTRunner template and the test frameworks")
    ap.add_argument("--platform-dev", help="14.INIX-813: platform Developer folder directly (e.g. INIX_SIM_DEVELOPER), instead of --xcode")
    ap.add_argument("--out", required=True)
    ap.add_argument("--target", choices=sorted(TARGETS), default="ios", help="10.INIX-495: simulator platform or macos")
    ap.add_argument("--keep-signatures", action="store_true", help="keep the signatures on the host app and test bundle (Linux ad hoc, 10.INIX-495)")
    a = ap.parse_args()
    if not a.xcode and not a.platform_dev:
        ap.error("one of --xcode or --platform-dev is required")
    print(assemble_products(a.host_app, a.xctest, a.xcode, a.out, target=a.target, keep_signatures=a.keep_signatures, platform_dev=a.platform_dev))


if __name__ == "__main__":
    main()
