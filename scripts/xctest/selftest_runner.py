#!/usr/bin/env python3 -I
"""Offline self-test for uitest_layout.py (2.INIX-186).

  python3 -I scripts/xctest/selftest_runner.py
The generated .xctestrun must equal the one Xcode 26.0 wrote for the reference project (examples/xctest-runner-ref/expected.xctestrun). A synthetic Xcode folder
(a fat XCTRunner template with placeholders, fake frameworks) then goes through assemble_products and the layout is checked; a template without an arm64 slice is rejected.
Scratch goes under $INIX_TEST_TMPDIR and is removed afterwards.
"""
import os, plistlib, shutil, struct, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import uitest_layout as runner

T = tempfile.mkdtemp(prefix="inix186-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
fails = []


def expect(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


def fat(path, cpus):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    slices = [b"S%d" % c + b"\0" * 6 for c in range(len(cpus))]
    hdr = b"\xca\xfe\xba\xbe" + struct.pack(">I", len(cpus)); off = 8 + 20 * len(cpus)
    for c, s in zip(cpus, slices):
        hdr += struct.pack(">5I", c, 0, off, len(s), 0); off += len(s)
    open(path, "wb").write(hdr + b"".join(slices)); return slices


def write_plist(path, d):
    os.makedirs(os.path.dirname(path), exist_ok=True); plistlib.dump(d, open(path, "wb"), fmt=plistlib.FMT_BINARY)


try:
    want = plistlib.load(open(os.path.join(HERE, "..", "..", "examples", "xctest-runner-ref", "expected.xctestrun"), "rb"))
    got = runner.xctestrun("LaunchUITests", "UIProbe", "UIProbe.app", "uk.co.dynacom.inix.uiprobe", "LaunchUITests-Runner.app",
                           "uk.co.dynacom.inix.uiprobe.LaunchUITests.xctrunner", "uk.co.dynacom.inix.uiprobe.LaunchUITests")
    expect(got == want, "generated .xctestrun equals the Xcode 26.0 reference")
    other = runner.xctestrun("Other", "UIProbe", "UIProbe.app", "a.b", "Other-Runner.app", "a.b.Other.xctrunner", "a.b.Other")
    expect(other != want and other["Other"]["TestHostPath"] == "__TESTROOT__/Debug-iphonesimulator/Other-Runner.app", "another test name changes the paths")

    X = f"{T}/xcode"; P = f"{X}/{runner.PLAT}"; A = f"{P}/Library/Xcode/Agents/XCTRunner.app"
    slices = fat(f"{A}/XCTRunner", [0x01000007, runner.ARM64])
    write_plist(f"{A}/Info.plist", {"CFBundleName": "$(WRAPPEDPRODUCTNAME)", "CFBundleExecutable": "$(WRAPPEDPRODUCTNAME)", "CFBundleIdentifier": "$(WRAPPEDPRODUCTBUNDLEIDENTIFIER)", "MinimumOSVersion": "13.0"})
    open(f"{A}/PkgInfo", "w").write("APPL????")
    for sub, fw in runner.FRAMEWORKS:
        os.makedirs(f"{P}/{sub}/{fw}.framework/Headers")
        for f in (fw, "Info.plist", "version.plist", "Headers/x.h"):
            open(f"{P}/{sub}/{fw}.framework/{f}", "w").write(fw)
    os.makedirs(f"{P}/usr/lib"); open(f"{P}/usr/lib/libXCTestSwiftSupport.dylib", "w").write("x")
    write_plist(f"{T}/in/App.app/Info.plist", {"CFBundleIdentifier": "a.b"}); os.makedirs(f"{T}/in/App.app/PlugIns/Old.xctest")
    write_plist(f"{T}/in/Tests.xctest/Info.plist", {"CFBundleIdentifier": "a.b.Tests"}); open(f"{T}/in/Tests.xctest/Tests", "w").write("t")
    rc = runner.assemble_products(f"{T}/in/App.app", f"{T}/in/Tests.xctest", X, f"{T}/out")
    D = f"{T}/out/Debug-iphonesimulator"; R = f"{D}/Tests-Runner.app"
    info = plistlib.load(open(f"{R}/Info.plist", "rb"))
    expect(info["CFBundleExecutable"] == "Tests-Runner" and info["CFBundleName"] == "Tests-Runner" and info["CFBundleIdentifier"] == "a.b.Tests.xctrunner", "Info.plist placeholders are filled")
    expect(not any("$(" in str(v) for v in info.values()), "no placeholder is left in the runner Info.plist")
    expect(open(f"{R}/Tests-Runner", "rb").read() == slices[1] and os.access(f"{R}/Tests-Runner", os.X_OK), "runner executable is the executable arm64 slice")
    expect(open(f"{R}/PkgInfo").read() == "APPL????", "PkgInfo is APPL????")
    expect(os.path.isfile(f"{R}/PlugIns/Tests.xctest/Tests"), "test bundle sits in the runner PlugIns")
    expect(all(os.path.isfile(f"{R}/Frameworks/{fw}.framework/{fw}") for _, fw in runner.FRAMEWORKS) and os.path.isfile(f"{R}/Frameworks/libXCTestSwiftSupport.dylib"), "test frameworks and libXCTestSwiftSupport are embedded")
    expect(not os.path.exists(f"{R}/Frameworks/XCTest.framework/Headers"), "framework Headers are not copied")
    expect(os.path.isfile(f"{D}/App.app/Info.plist") and not os.path.exists(f"{D}/App.app/PlugIns"), "target app sits next to the runner without PlugIns")
    expect(os.path.basename(rc) == "Tests.xctestrun" and plistlib.load(open(rc, "rb"))["Tests"]["UITargetAppPath"] == "__TESTROOT__/Debug-iphonesimulator/App.app", ".xctestrun points at the target app")

    # 10.INIX-495: tvOS, watchOS (simulator) and macOS (Contents layout, deep frameworks) from synthetic platform folders
    for tgt, pf, cfg in (("tvos", "AppleTVSimulator.platform", "Debug-appletvsimulator"), ("watchos", "WatchSimulator.platform", "Debug-watchsimulator"), ("macos", "MacOSX.platform", "Debug")):
        mac = tgt == "macos"; X2 = f"{T}/x-{tgt}"; P2 = f"{X2}/Platforms/{pf}/Developer"; A2 = f"{P2}/Library/Xcode/Agents/XCTRunner.app"; C = f"{A2}/Contents" if mac else A2
        sl = fat(f"{C}/MacOS/XCTRunner" if mac else f"{A2}/XCTRunner", [0x01000007, runner.ARM64])
        write_plist(f"{C}/Info.plist", {"CFBundleName": "$(WRAPPEDPRODUCTNAME)", "CFBundleExecutable": "$(WRAPPEDPRODUCTNAME)", "CFBundleIdentifier": "$(WRAPPEDPRODUCTBUNDLEIDENTIFIER)"})
        for sub, fw in runner.FRAMEWORKS:
            f0 = f"{P2}/{sub}/{fw}.framework"
            if mac:  # deep bundle: Versions/A/<fw>, Current -> A, <fw> -> Versions/Current/<fw>
                fat(f"{f0}/Versions/A/{fw}", [0x01000007, runner.ARM64]); os.makedirs(f"{f0}/Versions/A/Headers")
                os.symlink("A", f"{f0}/Versions/Current"); os.symlink(f"Versions/Current/{fw}", f"{f0}/{fw}"); os.symlink("Versions/Current/Headers", f"{f0}/Headers")
            else:
                for f in (fw, "Info.plist", "version.plist"):
                    os.makedirs(f0, exist_ok=True); open(f"{f0}/{f}", "w").write(fw)
        os.makedirs(f"{P2}/usr/lib"); fat(f"{P2}/usr/lib/libXCTestSwiftSupport.dylib", [runner.ARM64])
        hi = f"{T}/in-{tgt}/App.app" + ("/Contents" if mac else ""); ti = f"{T}/in-{tgt}/Tests.xctest" + ("/Contents" if mac else "")
        write_plist(f"{hi}/Info.plist", {"CFBundleIdentifier": "a.b"}); write_plist(f"{ti}/Info.plist", {"CFBundleIdentifier": "a.b.Tests"})
        os.makedirs(f"{hi}/PlugIns/Old.xctest"); os.makedirs(f"{hi}/_CodeSignature"); os.makedirs(f"{ti}/_CodeSignature")
        for keep in (False, True):
            rc2 = runner.assemble_products(f"{T}/in-{tgt}/App.app", f"{T}/in-{tgt}/Tests.xctest", X2, f"{T}/o-{tgt}-{keep}", target=tgt, keep_signatures=keep)
            D2 = f"{T}/o-{tgt}-{keep}/{cfg}"; R2 = f"{D2}/Tests-Runner.app"; B2 = f"{R2}/Contents" if mac else R2
            if keep:
                expect(os.path.isdir(f"{D2}/App.app{'/Contents' if mac else ''}/_CodeSignature") and os.path.isdir(f"{B2}/PlugIns/Tests.xctest{'/Contents' if mac else ''}/_CodeSignature"), f"{tgt}: --keep-signatures keeps host app and test bundle signatures")
                continue
            exe = f"{B2}/MacOS/Tests-Runner" if mac else f"{R2}/Tests-Runner"
            expect(open(exe, "rb").read() == sl[1] and os.access(exe, os.X_OK), f"{tgt}: runner executable is the arm64 slice at the platform's path")
            expect(plistlib.load(open(f"{B2}/Info.plist", "rb"))["CFBundleIdentifier"] == "a.b.Tests.xctrunner", f"{tgt}: runner Info.plist filled")
            expect(os.path.isdir(f"{B2}/PlugIns/Tests.xctest") and not os.path.exists(f"{D2}/App.app/PlugIns") and not os.path.exists(f"{D2}/App.app/Contents/PlugIns"), f"{tgt}: test bundle in the runner, none in the target app")
            expect(not os.path.exists(f"{D2}/App.app{'/Contents' if mac else ''}/_CodeSignature") and not os.path.exists(f"{B2}/PlugIns/Tests.xctest{'/Contents' if mac else ''}/_CodeSignature"), f"{tgt}: signatures are dropped by default")
            xt = plistlib.load(open(rc2, "rb"))["Tests"]
            expect(xt["TestHostPath"] == f"__TESTROOT__/{cfg}/Tests-Runner.app" and pf in xt["TestingEnvironmentVariables"]["DYLD_FRAMEWORK_PATH"], f"{tgt}: .xctestrun uses {cfg} and {pf}")
            expect(("DYLD_INSERT_LIBRARIES" not in xt["TestingEnvironmentVariables"]) == mac and xt["TestBundlePath"].startswith("__TESTHOST__/Contents/") == mac, f"{tgt}: simulator-only inserts only off macOS, Contents bundle path only on macOS")
            if mac:
                real = os.path.realpath(f"{B2}/Frameworks/XCTest.framework/XCTest")
                expect(os.path.islink(f"{B2}/Frameworks/XCTest.framework/XCTest") and open(real, "rb").read() == b"S1" + b"\0" * 6 and not os.path.exists(f"{B2}/Frameworks/XCTest.framework/Versions/A/Headers"), "macos: deep framework keeps its links, is thinned to arm64 and has no Headers")

    # 10.INIX-508: restricted entitlements are found in a Mach-O signature and dropped before rcodesign signs (a fake rcodesign records its calls)
    import linux_sign as LS
    def blob(d):
        x = plistlib.dumps(d); return b"\xfa\xde\x71\x71" + struct.pack(">I", len(x) + 8) + x
    ent = {"application-identifier": "a.b", "com.apple.security.app-sandbox": True, "com.apple.developer.team-identifier": "T", "com.apple.security.network.client": True}
    os.makedirs(f"{T}/sg/A.app/Contents/MacOS"); os.makedirs(f"{T}/sg/A.app/Contents/Resources")
    open(f"{T}/sg/A.app/Contents/MacOS/A", "wb").write(struct.pack(">I", 0xCAFEBABE) + b"\0" * 20 + blob(ent) + b"tail")
    open(f"{T}/sg/A.app/Contents/MacOS/Clean", "wb").write(struct.pack(">I", 0xCFFAEDFE) + b"\0" * 20 + blob({"com.apple.security.app-sandbox": True}))
    open(f"{T}/sg/A.app/Contents/Resources/data", "wb").write(b"not macho")
    expect(LS.entitlements_of(f"{T}/sg/A.app/Contents/MacOS/A") == ent and LS.entitlements_of(f"{T}/sg/A.app/Contents/Resources/data") is None, "entitlements are read from the Mach-O signature blob")
    expect([k for k in ent if LS.restricted(k)] == ["application-identifier", "com.apple.developer.team-identifier"], "restricted keys: application-identifier and com.apple.developer.*, not sandbox or network")
    fake = f"{T}/fake-rcodesign"
    open(fake, "w").write("#!/bin/sh\necho \"$@\" >> " + T + "/calls\n[ \"$1\" = sign ] && [ \"$2\" = -e ] && cp \"$3\" " + T + "/last-ent\nexit 0\n"); os.chmod(fake, 0o755)
    fixed = LS.drop_restricted(fake, f"{T}/sg/A.app")
    expect([os.path.basename(f) for f in fixed] == ["A"] and plistlib.load(open(f"{T}/last-ent", "rb")) == {"com.apple.security.app-sandbox": True, "com.apple.security.network.client": True},
           "only the file with restricted entitlements is re-signed, with them removed")
    LS.sign(fake, f"{T}/sg/A.app")
    expect(open(f"{T}/calls").read().strip().split("\n")[-1].endswith("sign " + f"{T}/sg/A.app"), "the bundle sign follows the cleaning pass")
    # 14.INIX-813: --platform-dev (direct Developer folder) and read-only (0555) framework binaries as in INIX_SIM_DEVELOPER
    ro_fw = f"{P}/Library/Frameworks/XCTest.framework/XCTest"
    os.chmod(ro_fw, 0o555)
    try:
        rc_pd = runner.assemble_products(f"{T}/in/App.app", f"{T}/in/Tests.xctest", None, f"{T}/out-pd", platform_dev=P)
        expect(os.path.isfile(rc_pd) and os.path.isfile(f"{T}/out-pd/Debug-iphonesimulator/Tests-Runner.app/Frameworks/XCTest.framework/XCTest"),
               "platform_dev assembles from a direct Developer folder with read-only (0555) framework binaries")
    finally:
        os.chmod(ro_fw, 0o755)
    fat(f"{A}/XCTRunner", [0x01000007])
    try:
        runner.assemble_products(f"{T}/in/App.app", f"{T}/in/Tests.xctest", X, f"{T}/out2"); expect(False, "template without arm64 slice is rejected")
    except ValueError:
        expect(True, "template without arm64 slice is rejected")
finally:
    shutil.rmtree(T, ignore_errors=True)
print("ALL OK" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
