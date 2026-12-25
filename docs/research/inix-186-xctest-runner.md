# INIX-186: UI-test runner app and .xctestrun, assembled on Linux

Task: 2.INIX-186 in `TASKS.md`. Run date: **2026-10-21 (UTC)**. Reference only: nothing here is an input to a build. **Simulator, not device.** Evidence: `docs/research/evidence/inix-186-evidence.json` (schema `evidence-v1`); logs `docs/research/artifacts/inix-186-reference-log.txt` (Xcode-built reference) and `docs/research/artifacts/inix-186-runner-log.txt` (Linux-assembled runner).

## 1. Verdict

**Partial.** A Linux-built UI test now runs from a Linux-assembled `*-Runner.app`, launched through a generated `.xctestrun` with `xcodebuild test-without-building` on an iOS 26.0 simulator, and reaches `app.launch()` (1 test, 0 failures; the target app was in the foreground). Only the iOS simulator layout is covered, on Xcode 26.0 frameworks. The Xcode 27 frameworks and a 27.0 OS are 2.INIX-386.

## 2. Reference: what Xcode builds

`examples/xctest-runner-ref` is a two-target Xcode project (an app `UIProbe` with bundle id `uk.co.dynacom.inix.uiprobe`, and the UI-testing bundle `LaunchUITests`, which shares `examples/xctest-probe/Tests/LaunchUITests.swift`). `scripts/xctest/runner_reference.sh` runs `xcodebuild build-for-testing` on it on `mac-vm-apple` (Xcode 26.0, run 39680240474), prints the products, and runs the generated `.xctestrun` (1 test passed). Findings:

- **Runner app** `LaunchUITests-Runner.app` (`CFBundlePackageType` APPL, id `<test bundle id>.xctrunner`, executable `<Name>-Runner`) is a copy of the template `Platforms/iPhoneSimulator.platform/Developer/Library/Xcode/Agents/XCTRunner.app` (`XCTRunner`, `Info.plist`, `PkgInfo`, `RunnerEntitlements.plist`, `version.plist`). Xcode keeps the arm64 slice of the fat template (minos 14.0, platform iossimulator, `LC_LOAD_DYLIB @rpath/XCTest.framework/XCTest`), renames it, and fills the template Info.plist placeholders `$(WRAPPEDPRODUCTNAME)` (name and executable) and `$(WRAPPEDPRODUCTBUNDLEIDENTIFIER)` (the id). The resulting Info.plist is otherwise the template (27 `NS*UsageDescription` keys, `UIBackgroundModes` continuous, scene delegate `_XCTRunnerAppDelegate`, `MinimumOSVersion` 13.0).
- **Rpaths** of the runner: `@executable_path/Frameworks`, `/System/Developer/Library/Frameworks`, `/System/Developer/usr/lib`, `/Developer/Library/Frameworks`, `/Developer/usr/lib`. This is why the runner carries its frameworks: `Frameworks/` holds `Testing`, `XCTAutomationSupport`, `XCTest`, `XCTestCore`, `XCTestSupport`, `XCUIAutomation`, `XCUnit` (`.framework` with binary, `Info.plist`, `version.plist`) and `libXCTestSwiftSupport.dylib`, all copied from the platform developer folder and thinned to arm64. The test bundle is not given its own copies.
- **Test bundle** in `PlugIns/<Name>.xctest`: Info.plist `XCTContainsUITests` true; rpaths `/usr/lib/swift` and `@loader_path/Frameworks` (the Linux link uses `@loader_path/Frameworks` and `@executable_path/Frameworks`; the second resolves to the runner's `Frameworks`, see section 4).
- **Target app** `UIProbe.app` sits next to the runner in the products folder (`UITargetAppPath`); it is not copied into the runner.
- **`.xctestrun`** (`UIProbe_iphonesimulator26.0-arm64.xctestrun`, FormatVersion 1, plist root key `<TestName>` plus `__xctestrun_metadata__`) is checked in as `examples/xctest-runner-ref/expected.xctestrun`. Keys that matter: `IsUITestBundle`, `IsXCTRunnerHostedTestBundle`, `TestHostPath` and `DependentProductPaths` (runner app, its test bundle, the target app, all under `__TESTROOT__/Debug-iphonesimulator`), `TestBundlePath` `__TESTHOST__/PlugIns/<Name>.xctest`, `TestHostBundleIdentifier` (runner id), `UITargetAppPath`, `TestingEnvironmentVariables` (`DYLD_FRAMEWORK_PATH` with `__PLATFORMS__/iPhoneSimulator.platform/Developer/Library/Frameworks`, `DYLD_INSERT_LIBRARIES` with `__SIMRUNTIMEROOT__/usr/lib/libMainThreadChecker.dylib`), `UITargetAppEnvironmentVariables`. The `__TESTROOT__`, `__TESTHOST__`, `__PLATFORMS__` and `__SIMRUNTIMEROOT__` placeholders are expanded by `xcodebuild`.
- Xcode adds `_CodeSignature` (ad hoc) and `.dSYM` folders; the dSYMs are not needed to run.

## 3. What Linux assembles

`scripts/xctest/uitest_layout.py` (`assemble_products`) builds the same products folder without Xcode:

1. takes the arm64 slice of `XCTRunner` from the Xcode platform developer folder (`--xcode`; Apple files, never committed) and names it `<Name>-Runner`;
2. fills the two placeholders in the template Info.plist (written as a binary plist);
3. copies `PkgInfo`, the test bundle into `PlugIns`, and the seven frameworks (binary, `Info.plist`, `version.plist`, arm64 slice only) and `libXCTestSwiftSupport.dylib` into `Frameworks`;
4. copies the target app next to the runner (without `PlugIns`);
5. writes `<Name>.xctestrun` from `xctestrun()`, which reproduces the Xcode 26.0 file key for key.

Checks without a Mac: `scripts/xctest/selftest_runner.py` (11 checks, in `scripts/runner/manifest.json` as `xctest-runner-selftest`) compares the generated `.xctestrun` with `examples/xctest-runner-ref/expected.xctestrun` and runs the assembler on a synthetic Xcode folder (fat template, placeholders filled, arm64 slice, PlugIns, Frameworks without `Headers`, target app without `PlugIns`, template without arm64 slice rejected). With the real Xcode 26.0 template (`downloads/xcode-disk-26`) the assembled runner Info.plist equals the Xcode-written one (parsed dictionaries equal, 0 differing keys), and the runner executable has platform iossimulator, sdk 26.0, minos 14.0, as in the reference.

The UI test is `examples/xctest-probe/Tests/LaunchUITests.swift` (`XCUIApplication(bundleIdentifier:)`, `app.launch()`, state check, `terminate()`), a fourth bundle of `scripts/xctest/run.py`, which now sets `XCTContainsUITests` on UI test bundles. `run.py --only iossimulator` built it with the host (195 hosted-layout assertions, `ALL OK`). `examples/xctest-runner/inputs.tar.gz` holds that host app with its bundles (66 KB, Linux-built, no Apple binary).

## 4. Oracle run

`scripts/xctest/runner_oracle.sh` (workflow `xctest-oracle.yml`, new `script` input) runs `uitest_layout.py` on the VM against its Xcode 26.0, re-signs inside out ad hoc (frameworks, dylib, test bundle, runner, target app; `codesign --verify --deep --strict` exit 0), creates an iPhone 17 simulator of the iOS 26.0 runtime and runs `xcodebuild test-without-building -xctestrun`.

Run 39688417115:

```
Test Case '-[LaunchUITests.LaunchUITests testLaunchByBundleId]' started.
    t =     1.03s Open uk.co.dynacom.inix.uiprobe
    t =     1.03s     Launch uk.co.dynacom.inix.uiprobe
    t =     3.66s         Setting up automation session
    t =     4.16s         Wait for uk.co.dynacom.inix.uiprobe to idle
Test Case '-[LaunchUITests.LaunchUITests testLaunchByBundleId]' passed (6.589 seconds).
	 Executed 1 test, with 0 failures (0 unexpected) in 6.589 (6.594) seconds
** TEST EXECUTE SUCCEEDED **
```

So the runner starts, loads the Linux-built `LaunchUITests.xctest` from its `PlugIns`, resolves `@rpath/libXCTestSwiftSupport.dylib` through the bundle's `@executable_path/Frameworks` rpath (the runner's own `Frameworks`; XCTest itself is already loaded by the runner), launches the Linux-built Probe by bundle id, sets up the automation session and waits for it to idle. The first attempt (run 39686167594) failed only because `simctl bootstatus` of a new device did not return in 300 s; the repeat on the same commit passed, so that is a simulator flake of the VM, not the layout. A first script (run 39681627578) had no timeouts and was cancelled.

## 5. Gaps

- Xcode 26.0 frameworks and runner template and the iOS 26.0 simulator only. The Xcode 27 frameworks, a 27.0 OS, `XCUIVoiceOverService` and Testing 2084 are 2.INIX-386.
- iOS simulator arm64 only. The tvOS, watchOS, visionOS and macOS runners differ (a macOS runner is a `Contents/` layout and tvOS and visionOS have their own `XCTRunner.app` templates under their platform folders); not assembled. Device runners need real signing and a provisioning profile; not attempted.
- The runner template and frameworks are Apple files taken from the VM's Xcode, not from the Xcode 27.0 material on Linux: the Cirrus extraction (`downloads/xcode-27-cirrus/platform-dev`) holds the frameworks but no `Agents/XCTRunner.app` (checked: the folder has `Library/Frameworks`, `Library/PrivateFrameworks` and `usr/lib` only). The Xcode 26 template was on disk (`downloads/xcode-disk-26`). A 27 run therefore needs the template from an Xcode 27 install.
- The ad hoc signature is made on the VM. The Linux-side signing of this layout (rcodesign) was not tried.
- Only one UI test, one app launch: no element query, screenshot or accessibility audit.

## 6. Reproduce

```
python3 -I scripts/xctest/selftest_runner.py
gh workflow run xctest-oracle.yml -R DynacomSolutions/iNIX --ref inix-186 -f ref=inix-186 -f script=scripts/xctest/runner_reference.sh
gh workflow run xctest-oracle.yml -R DynacomSolutions/iNIX --ref inix-186 -f ref=inix-186 -f script=scripts/xctest/runner_oracle.sh
```

## Update (2.INIX-386)

The same layout assembled from the Xcode 27.0 VM's `XCTRunner.app` template and frameworks passes `xcodebuild test-without-building` on an iOS 27.0 simulator (`LaunchUITests`: 1 test, 0 failures; run 40652077019). See `inix-386-xctest-27.md`.
