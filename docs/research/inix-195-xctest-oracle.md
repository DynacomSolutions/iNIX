# INIX-195: running the Linux-built test bundles on an Apple oracle

Task: 2.INIX-195 in `TASKS.md`. Run date: **2026-10-21 (UTC)**. Reference only: nothing here is an input to a build. **Simulator, not device.** Evidence: `docs/research/evidence/inix-195-evidence.json` (schema `evidence-v1`); log `docs/research/artifacts/inix-195-oracle-log.txt`.

## 1. Verdict

**Partial.** Of the three bundle kinds from 2.INIX-128, the XCTest bundle loads and passes, the XCUITest bundle loads but its only test skips, and the Swift Testing bundle does not load, and cannot be rebuilt for Xcode 26 with the open macros. The same results came from macOS 26.0 and from the iOS 26.0 simulator.

## 2. Setup

- Workflow `.github/workflows/xctest-oracle.yml` (manual) runs `scripts/xctest/oracle_run.sh` on `mac-vm-apple`: macOS 26.0 (25A354), arm64, Xcode 26.0 (17A324), simulator runtimes iOS, tvOS, watchOS and visionOS 26.0.
- Bundles: `examples/xctest-oracle/bundles.tar.gz`, the iOS simulator and macOS `UIProbe.app` hosts with their three `.xctest` bundles, built on Linux by `scripts/xctest/run.py --only iossimulator,macos` (150 and 157 assertions, 6 negatives, `ALL OK`). The VM only re-signs them ad hoc.
- macOS: `xcrun xctest <bundle>`. iOS simulator: an iPhone 17 device of the iOS 26.0 runtime, `simctl install` of the host (exit 0), then the simulator's `Agents/xctest` through `simctl spawn` on each bundle.
- The runner has Xcode 26.0, not 27.0. The bundles are built against the 27.0 SDKs (minos 17.0, macOS 14.0), so the frameworks they load are the 26.0 ones, not the 27.0 ones they were linked against.
- Run 39650868057 gave the macOS results; its simulator part failed because the script chose an iPhone device type the runtime cannot create. Run 39657386001 (after the fix) gave the simulator results. Both are joined in the log file.

## 3. Results

| Bundle | macOS 26.0 | iOS 26.0 simulator |
|---|---|---|
| `UnitTests.xctest` (XCTest) | loads, 3 tests, 0 failures | loads, 3 tests, 0 failures |
| `UITests.xctest` (XCUITest) | loads, 1 test skipped | loads, 1 test skipped |
| `SwiftTests.xctest` (Swift Testing) | does not load (exit 83) | does not load (exit 83) |

1. **Do the Linux-built bundles load?** XCTest and XCUITest bundles do: a Linux-built MH_BUNDLE (ld64.lld, ad hoc signed) is accepted by `dlopen`, resolves `@rpath/XCTest.framework` and `libXCTestSwiftSupport.dylib` against Xcode 26.0, and its tests run. Availability checks work too: `UITests` took the old-OS branch (`XCTSkip`), as predicted for the 3.INIX-028 shim, which returns 0 (the 26.0 OS also fails the 27.0 check on its own, so this does not isolate the shim).
2. **Is the open TestingMacros expansion accepted by Testing 1.0 (2084)?** Not answered, but the load failure is now explained (section 3a). The bundle fails to load with `Symbol not found: _$s7Testing14__SourceBoundsVMa`, expected in Xcode 26's `Testing.framework` (macOS) and its simulator copy. The expansion from the open `libTestingMacros.so` (swift-testing 6.4.1) uses `Testing.__SourceBounds`, which exists in the Xcode 27 Testing (30 symbols with that name, including `_$s7Testing14__SourceBoundsVMa`) and not in the Xcode 26 one (0). Testing 2084 itself was not available to load.
3. **What does `XCUIVoiceOverService` return?** Nothing was observed. `testVoiceOverNavigation` is guarded by `#available(... 27.0 ...)` and skipped with "XCUIVoiceOverService needs the 27.0 OS" on both 26.0 systems. Neither `enable`, `moveForward`, `moveIn` nor `currentSpeech` was called.

## 3a. Rebuild against Xcode 26.0 (the coordinator's isolation step)

The Xcode 26.0 SDKs and platform developer folder were already on disk (`downloads/xcode-disk-26/sdk-hfstar`), so nothing was fetched from the Cirrus image. `scripts/xctest/run.py` gained `--xcode-dir` and `--sdkv` to build against them (macOS and iOS simulator). `UnitTests` builds and links; `SwiftTests` does **not compile** with the open 6.4.1 macros, on either platform, against Xcode 26's Testing 1.0:

- `module 'Testing' has no member named '__SourceBounds'`
- `incorrect argument label in call (have '_:displayName:traits:sourceBounds:', expected '_:displayName:traits:sourceLocation:')`
- `incorrect argument label in call (have '__uncheckedFileID:filePath:line:column:', expected 'fileID:filePath:line:column:')`
- `extra argument 'arguments' in call`, `macro implementation type 'SuiteDeclarationMacro' doesn't conform to required protocol 'MemberMacro'`

Diagnosis: the open macros (swift-testing from Swift 6.4.1) generate calls to the newer Testing API (`__SourceBounds`, `arguments:`), while Xcode 26's Testing still takes `sourceLocation:`. So the earlier load failure is a macro-version against Testing-version mismatch, and the open macros are matched to Testing 2084 (Xcode 27) only. The two cannot both be exercised on the Xcode 26 runner: the Linux-built 27 bundle will not load there, and no 26-compatible bundle can be built with the open macros. Nothing was dispatched for this step, because there was no bundle to run. `UITests` was not rebuilt for 26: `XCUIDevice.voiceOverService` does not exist before 27.0 (`has no member 'voiceOverService'`). Log: `docs/research/artifacts/inix-195-testing26-build.txt`.

Whether Testing 2084 accepts the open expansion is the remaining question; it needs an Xcode 27 runner (2.INIX-386).

## 4. Gaps

- XCUIVoiceOverService and Testing 2084 need a 27.0 OS and Xcode 27 frameworks. The runner has Xcode 26.0 only; no 27.0 runtime exists. These need a Mac or VM with Xcode 27.
- The XCUITest runner-app layout and `.xctestrun` (2.INIX-186) were not used, and `app.launch()` and `performAccessibilityAudit` were never reached.
- tvOS, watchOS and visionOS bundles were not run.
- A 26-compatible Swift Testing bundle would need Swift 6.2-era open macros, which are not on disk; not tried. Follow-up: 2.INIX-386.

## 5. Update (2.INIX-386, Xcode 27.0)

Run on an Xcode 27.0 runner: `SwiftTests.xctest` loads (the 26.0 failure was the Testing version mismatch), and `XCUIVoiceOverService` is still unobserved (the audit call fails first). See `inix-386-xctest-27.md`.
