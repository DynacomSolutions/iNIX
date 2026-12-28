#!/usr/bin/env python3
"""Offline contracts for the same schemes, discovery records and runners used by inix-xcodebuild test."""
import contextlib
import io
import os
from pathlib import Path
import plistlib
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
DARWIN = HERE.parent / "darwinuser"
sys.path[:0] = [str(HERE), str(DARWIN)]

import ingest
import inix_xcodebuild as xc
import macxctest
import simlaunch
import to_pif

MAC = REPO / "examples/test-apps/TestApps.xcodeproj"
IOS = REPO / "examples/xctest-runner-ref/Ref.xcodeproj"
XCTEST = "Executed 1 test, with 0 failures (0 unexpected)\n"
SWIFT = "✔ Test run with 5 tests in 1 suite passed after 0.100 seconds.\n"


def macho(section=b"__swift5_tests", size=8):
    """One arm64 bundle segment with a section_64, including its on-disk payload."""
    cmd = struct.pack("<II16s4Q4I", 0x19, 72 + 80, b"__TEXT", 0, 192, 0, 192, 5, 5, 1, 0)
    cmd += struct.pack("<16s16sQQ8I", section, b"__TEXT", 184, size, 184, 3, 0, 0, 0, 0, 0, 0)
    return struct.pack("<8I", 0xfeedfacf, 0x0100000C, 0, 8, 1, len(cmd), 0, 0) + cmd + bytes(size)


class RunnerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mac = xc.scheme_of({"project": str(MAC), "scheme": "DesktopTest"})
        cls.ios = xc.scheme_of({"project": str(IOS), "scheme": "UIProbe"})

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)

    def test_selection(self):
        project, scheme = self.mac
        self.assertEqual(xc.testables(project, scheme, []),
                         ["DesktopTestTests", "DesktopTestUITests", "DesktopAutomationTests"])
        self.assertEqual(xc.testables(*self.ios, []), ["LaunchUITests"])
        self.assertEqual(xc.testables(project, scheme, ["DesktopAutomationTests"]), ["DesktopAutomationTests"])
        # A build-for-testing entry cannot override an explicit skip in TestAction.
        path = self.work / "Selected.xcscheme"
        path.write_text("""<Scheme><BuildAction><BuildActionEntries>
          <BuildActionEntry buildForTesting="YES"><BuildableReference BlueprintName="DesktopTestTests"/></BuildActionEntry>
          </BuildActionEntries></BuildAction><TestAction><Testables>
          <TestableReference skipped="YES"><BuildableReference BlueprintName="DesktopTestTests"/></TestableReference>
          </Testables></TestAction></Scheme>""")
        self.assertEqual(xc.testables(project, ingest.parse_scheme(str(path)), []), [])
        # Schemes using TestPlans often keep an empty Testables element; fall back to BuildAction.
        plan_scheme = self.work / "Plan.xcscheme"
        plan_scheme.write_text("""<Scheme><BuildAction><BuildActionEntries>
          <BuildActionEntry buildForTesting="YES"><BuildableReference BlueprintName="AppTests"/></BuildActionEntry>
          </BuildActionEntries></BuildAction><TestAction><TestPlans>
          <TestPlanReference reference="container:App.xctestplan" default="YES"/>
          </TestPlans><Testables></Testables></TestAction></Scheme>""")
        app_proj = {"targets": [{"name": "AppTests", "product_type": xc.UNIT_TEST}]}
        parsed_plan = ingest.parse_scheme(str(plan_scheme))
        self.assertIsNone(parsed_plan["testables"])
        self.assertEqual(xc.testables(app_proj, parsed_plan, []), ["AppTests"])
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as err:
            xc.testables(project, scheme, ["DesktopTest"])
        self.assertEqual(err.exception.code, 64)

    def test_discovery_and_verdict(self):
        exe = self.work / "Tests"
        for section, size, want in [(b"__swift5_tests", 8, True), (b"__swift5_tests", 0, False),
                                    (b"__swift5_types", 8, False)]:
            exe.write_bytes(macho(section, size) + b"__swift5_tests")
            self.assertEqual(macxctest.has_swift_tests(exe), want)
        exe.write_bytes(macho()[:64])
        with self.assertRaises(ValueError):
            macxctest.has_swift_tests(exe)
        for log, swift, want in [
            (XCTEST, False, True), (XCTEST, True, False), (SWIFT, True, True),
            (XCTEST + SWIFT, True, True), ("Executed 0 tests, with 0 failures\n", False, False),
            (XCTEST + "Test run with 0 tests passed", True, False),
            (XCTEST + SWIFT.replace("passed", "failed"), True, False),
            ("Test Suite 'All tests' started\n" + XCTEST + SWIFT, True, False),
            ("Test Case '-[MyTests testBad]' failed\n" + SWIFT, True, False),
        ]:
            with self.subTest(log=log, expects_swift=swift):
                self.assertEqual(macxctest.verdict(log, swift)[0], want)

    def test_darwin_entry(self):
        # Execute the public macOS runner with a substitute for darwin-run at
        # the OS boundary. A zero exit alone must never produce a pass.
        tool = self.work / "darwin-run"
        tool.write_text("""#!/bin/sh
set -eu
test "$1" = 97 && test "$2" = "$INIX_XCTEST" && test "$3" = "$BUNDLE" || exit 8
test "$DYLD_FRAMEWORK_PATH" = "/Developer/Platforms/MacOSX.platform/Developer/Library/Frameworks:/Developer/Platforms/MacOSX.platform/Developer/Library/PrivateFrameworks" || exit 9
test "$DYLD_LIBRARY_PATH" = "/Developer/Platforms/MacOSX.platform/Developer/usr/lib" || exit 10
printf '%s' "$OUTPUT"
exit "$RC"
""")
        tool.chmod(0o700)
        bundle = self.work / "Some Tests.xctest"
        contents = bundle / "Contents"
        (contents / "MacOS").mkdir(parents=True)
        (contents / "Info.plist").write_bytes(plistlib.dumps({"CFBundleExecutable": "Tests"}))
        (contents / "MacOS/Tests").write_bytes(macho())
        env = dict(os.environ, INIX_DARWIN_RUN=str(tool), INIX_XCTEST="/Developer/usr/bin/xctest",
                   TEST_RUNNER_BUNDLE=str(bundle))
        for output, rc, want in [(SWIFT, 0, 0), (XCTEST, 0, 1), (SWIFT, 3, 3)]:
            r = subprocess.run([sys.executable, "-I", DARWIN / "macxctest.py", "--timeout", "97",
                                "--xctest", bundle, "--work", self.work],
                               env=dict(env, OUTPUT=output, RC=str(rc)), capture_output=True, text=True)
            self.assertEqual(r.returncode, want, r.stderr)
            self.assertEqual((self.work / "test.log").read_text(), output)

    def test_appkit_driver_scope(self):
        name = "DesktopAutomationTests"
        pif, _, _, guid = to_pif.build_pif(str(MAC), name, "macosx", None, ["USES_XCTRUNNER=NO"])
        to_pif.appkit_driver(pif, guid, str(self.work))
        driver = self.work / "InixAppKitDriver.swift"
        self.assertEqual(driver.read_bytes(), (DARWIN / "macui/AppKitDriver.swift").read_bytes())
        targets = [o["contents"] for o in pif if o["type"] == "target"]
        refs = [(t["name"], f["fileReference"]) for t in targets for phase in t.get("buildPhases", [])
                for f in phase.get("buildFiles", []) if f.get("fileReference") == guid + ":AppKitDriver"]
        self.assertEqual(refs, [(name, guid + ":AppKitDriver")])
        app = next(t for t in targets if t["name"] == "DesktopTest")
        to_pif.appkit_driver(pif, app["guid"], str(self.work / "unused"))
        self.assertFalse((self.work / "unused").exists())

    def test_macos_dispatch(self):
        host = self.work / "DesktopTest.app"
        (host / "Contents/PlugIns").mkdir(parents=True)
        products = [self.work / "DesktopTestTests.xctest", host / "Contents/PlugIns/DesktopTestUITests.xctest",
                    self.work / "DesktopAutomationTests.xctest"]
        args = xc.parse(["-project", str(MAC), "-scheme", "DesktopTest", "-destination", "platform=macOS", "test"])
        with patch.object(xc, "build", side_effect=[{"status": "built", "product": str(p)} for p in products]) as build, \
                patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as run:
            self.assertTrue(xc.run_tests({"developer_dir": str(self.work)}, args, *self.mac, str(self.work)))
        cmds = [call.args[0] for call in run.call_args_list]
        self.assertEqual([Path(c[2]).name for c in cmds], ["macxctest.py"] * 3)
        self.assertEqual([c[c.index("--xctest") + 1] for c in cmds], list(map(str, products)))
        self.assertNotIn("--host-app", cmds[0])
        self.assertEqual(cmds[1][-2:], ["--host-app", str(host)])
        self.assertEqual(cmds[2][-2:], ["--target-app", str(host)])
        self.assertEqual([c.kwargs["settings"] for c in build.call_args_list], [[], [], ["USES_XCTRUNNER=NO"]])

    def test_simulator_dispatch(self):
        udid = "00112233-4455-6677-8899-AABBCCDDEEFF"
        dest = "platform=iOS Simulator,name=iPhone 17 Pro,id=" + udid
        args = xc.parse(["-project", str(IOS), "-scheme", "UIProbe", "-destination", dest, "test"])
        sv = self.work / "System/Library/CoreServices/SystemVersion.plist"
        sv.parent.mkdir(parents=True)
        sv.write_bytes(plistlib.dumps({"ProductVersion": "27.0"}))
        host = self.work / "UIProbe.app"
        host.mkdir()
        product = str(self.work / "LaunchUITests.xctest")
        with patch.dict(os.environ, SIMROOT=str(self.work), INIX_SIM_CATALOGUE=str(DARWIN / "coresim_catalogue.json"),
                        TEST_RUNNER_PROBE="ready"), \
                patch.object(xc, "build", return_value={"status": "built", "product": product}) as build, \
                patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 1)) as run:
            self.assertFalse(xc.run_tests({}, args, *self.ios, str(self.work)))
        self.assertEqual(run.call_count, 1)
        cmd = run.call_args.args[0]
        self.assertEqual(Path(cmd[2]).name, "xcuitest_run.py")
        self.assertIn("--springboard", cmd)
        self.assertEqual(cmd[cmd.index("--host-app") + 1], str(host))
        self.assertEqual(cmd[cmd.index("--udid") + 1], udid)
        self.assertIn("TARGET_DEVICE_IDENTIFIER=" + udid, build.call_args.kwargs["synthesized"])
        self.assertEqual(run.call_args.kwargs["env"]["SIMCTL_CHILD_PROBE"], "ready")

    def test_simulator_readiness_and_crashes(self):
        gate = simlaunch.runner_prerequisites
        self.assertEqual(gate("iOS", True, True, False, True),
                         {"LSHOST_FINAL_AFTER_NAME": "com.apple.accessibility.AXVoiceOverServer"})
        for params in [("iOS", True, True, False, False), ("iOS", False, True, False, True),
                       ("watchOS", True, True, True, True), ("iOS", True, False, False, True)]:
            self.assertEqual(gate(*params), {})
        crash = b"lshost: job UIKitApplication:org.example.App[abcd] pid 12 exited status 0x6"
        self.assertIn("signal 6", simlaunch.target_crash([crash], "org.example.App"))
        self.assertIsNone(simlaunch.target_crash([crash], "org.example"))
        for status in (b"0", b"9", b"f"):
            self.assertIsNone(simlaunch.target_crash([crash[:-1] + status], "org.example.App"))


if __name__ == "__main__":
    unittest.main()
