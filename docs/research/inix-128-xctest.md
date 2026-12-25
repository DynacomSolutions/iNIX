# INIX-128: XCTest, XCUIAutomation and Swift Testing from Xcode 27 on Linux

Task: 5.INIX-128 in `TASKS.md`. Access date: **2026-10-18**. Everything ran on x86-64 Linux. Evidence record: `docs/research/evidence/inix-128-evidence.json` (schema `evidence-v1`). No Apple binary is committed. The frameworks live under `downloads/xcode-27-cirrus/platform-dev/` in the untracked data area.

## 1. Verdict

**Partial.** XCTest, XCUIAutomation and Testing were obtained from Xcode 27.0 (27A266a) and a test bundle of each kind compiled, linked and assembled for all four platforms. Nothing ran: XCTest needs an Apple platform, and `XCUIVoiceOverService` needs a device.

## 2. What was obtained

Route and provenance: `docs/research/inix-006-sdk-extraction.md` section 8. The source is a third-party repackaging of Xcode 27.0 (the Cirrus Labs image), not an Apple-primary download; trust rests on the image digests (all 261 layers re-verified).

| Framework | Where | Version | Architectures |
|---|---|---|---|
| `XCTest.framework` | `Platforms/<P>.platform/Developer/Library/Frameworks` | 16.0 (25228) | arm64, arm64e; plus x86_64 on macOS |
| `XCUIAutomation.framework` | same | 16.0 (25228) | same |
| `Testing.framework` | same | 1.0 (2084) | same |
| `XCTestCore`, `XCUnit`, `XCTAutomationSupport`, `XCTestSupport` | `.../Developer/Library/PrivateFrameworks` | 16.0 (25228) | same |
| `libXCTestSwiftSupport.dylib`, `lib_TestingInterop.dylib`, `libXCTestBundleInject.dylib`, `XCTest.swiftmodule` | `.../Developer/usr/lib` | 25228 | same |

Notes:

- XCTest's Swift overlay is `usr/lib/XCTest.swiftmodule` (swiftinterface only, `-module-link-name XCTestSwiftSupport`), not part of the framework. A test target therefore needs `-F <P>/Developer/Library/Frameworks -I <P>/usr/lib` to compile and `-L <P>/usr/lib` to link, which is why the SDKs alone never had them.
- **XCUIVoiceOverService is in XCUIAutomation, not XCTest.** It is declared in the ObjC header `XCUIVoiceOverService.h`; the swiftinterface has no VoiceOver entry. `XCUIDevice.voiceOverService` is `API_AVAILABLE(ios(27.0), macos(27.0), tvos(27.0), watchos(27.0), visionos(27.0))`. `moveIn()` and `moveOut()` are inside `#if TARGET_OS_OSX || TARGET_OS_IOS` and unavailable on tvOS, watchOS and visionOS. Mac Catalyst is not named in the header: unverified. The inventory row `xctest-voiceover` now records 27.0 for the six platforms (framework column corrected to XCUIAutomation).
- The platform folders also hold `StoreKitTest`, `AppIntentsTesting`, `Evaluations` and the `_Testing_*` overlays (for example `_Testing_UIKit`). They were extracted and are not exercised here.
- Per-platform hashes of the framework binaries are in the evidence output `frameworks-inventory` (`frameworks.json`: version, build, architectures and sha256 for every platform).

## 3. What links

`examples/xctest-probe/Tests` holds three sources: `UnitTests.swift` (XCTestCase, expectation, throwing), `SwiftTestingTests.swift` (`@Suite`, `@Test`, `#expect`, `#require`, parameterised) and `UITests.swift` (`XCUIApplication`, `performAccessibilityAudit`, and the VoiceOver calls `enable`, `moveForward`, `moveBackward`, `currentSpeech`, `moveIn`, `moveOut`, `disable` behind `#available(... 27.0, *)`). `scripts/xctest/run.py` builds them for iOS (`arm64-apple-ios17.0`), iOS simulator, tvOS (17.0) and macOS (14.0) against the 27.0 SDKs, with `swiftc` 6.4.1 and `clang`/`ld64.lld` 23.1.3, `-bundle`.

| Platform | Host app | `UnitTests.xctest` | `SwiftTests.xctest` | `UITests.xctest` | Assertions |
|---|---|---|---|---|---|
| iOS | pass | pass | pass | pass | 150 |
| iOS simulator | pass | pass | pass | pass | 150 |
| tvOS | pass | pass | pass | pass | 150 |
| macOS | pass | pass | pass | pass | 157 |

Each test bundle is MH_BUNDLE, arm64, with the LC_BUILD_VERSION platform, minos (17.0, macOS 14.0) and sdk 27.0 of its target (checked twice: by `llvm-objdump` and by the Python Mach-O reader). Dependencies are `@rpath/XCTest.framework/...`, `@rpath/XCUIAutomation.framework/...`, `@rpath/Testing.framework/Testing` and `@rpath/libXCTestSwiftSupport.dylib`; none is embedded, because the test host or the platform developer folder supplies them at run time. Rpaths are `@loader_path/Frameworks` and `@executable_path/Frameworks` (macOS: `../Frameworks`).

The INIX-022 assembler gained a `xctest` kind (`CFBundlePackageType` `BNDL`, extension `.xctest`) that may sit in an app's `PlugIns` (macOS `Contents/PlugIns`); `check.py` accepts it only there and does not demand embedding of the test frameworks. `scripts/xctest/verify.py` asserts: the INIX-022 rules; `BNDL`; `CFBundleSupportedPlatforms`; MH_BUNDLE; arm64; platform, minos, sdk; the linked frameworks per kind; and no embedded test framework. The host app is the INIX-025 UIKit or AppKit programmatic probe, rebuilt (section 6).

## 4. Negative tests (17, all pass)

| Test | Result observed |
|---|---|
| `neg-missing-module-*` (4) | `import XCTest` without the platform developer folder: `no such module 'XCTest'` |
| `neg-missing-framework-*` (4) | compile ok but link without `-F`: `ld64.lld: error: framework not found for -framework XCTest` |
| `neg-voiceover-availability-*` (4) | `voiceOverService` below 27.0: `is only available in ... 27.0 or newer` |
| `neg-movein-tvos` | `moveIn` on tvOS: `has no member 'moveIn'` |
| `neg-wrong-platform-link` | iOS objects linked against the macOS XCTest: `ld64.lld: error: ... XCTest has platform macOS/macCatalyst, which is different from target platform iOS` |
| `neg-wrong-platform-{tvos,macos}-bundle-in-ios-host` | a tvOS or macOS test executable placed in an iOS host's `PlugIns` fails `LC_BUILD_VERSION platform iphoneos` |
| `neg-ios-host-asserted-as-simulator` | fails `LC_BUILD_VERSION platform iphonesimulator` |

`scripts/xctest/selftest.py` (offline, in `ci.yml`) adds 26 checks on synthetic Mach-O fixtures: good hosts on four platforms, wrong platform, minos and sdk, executable instead of bundle, missing XCTest, Testing or XCUIAutomation link, package type `APPL`, bundle outside `PlugIns`, embedded `XCTest.framework`, host without tests.

## 5. Findings

1. **The Swift Testing macros expand with the Linux toolchain's `libTestingMacros.so`** (swift-testing from 6.4.1), against Apple's Testing 1.0 (2084) swiftinterface built by Apple Swift 6.4. It compiled and linked. Expansion output was not compared with Apple's, and the Apple macro-plugin version differs; a future runtime mismatch is possible and untested.
2. **Apple's swiftinterface files compile with the open Swift 6.4.1** (the interface compiler version is 6.4). XCTest, Testing and XCUIAutomation interfaces for all four targets built without a workaround.
3. **Availability checks need the 3.INIX-028 shim** (`__isPlatformVersionAtLeast`), linked into each test bundle as for the 025 probes; it returns 0, so a real run would take the old-OS branch. The Darwin compiler-rt rows (2.INIX-090, 2.INIX-116) supply the real one.
4. **Only the host-embedded layout was assembled.** Real UI tests run from a separate `*-Runner.app` that injects the bundle and drives the target app; that layout, the `.xctestrun` file and `libXCTestBundleInject` are not built here (INIX-186).

## 6. Rebuild of the 025 accessibility probe

`scripts/ui-probes/run.py` was run again unchanged against the same SDKs on 2026-10-18: all 16 probe builds (SwiftUI and UIKit/AppKit, programmatic and resource-backed, four targets) compiled, linked and passed the bundle assertions, and all 22 negatives passed (`ALL OK`, schema valid). The committed 025 record is unchanged. The accessibility probe itself (`UIProbesCore` and its views) still has no run-time check; what changed is that its UI-test counterpart (`UITests.swift`, hosted by the same UIKit/AppKit probe app) now compiles and links.

## 7. Not done

Nothing ran on a device or simulator: no XCTest run, no Swift Testing run, no VoiceOver. watchOS and visionOS test bundles were not built here (added by 2.INIX-196, section 9). Signing of test bundles, the runner app layout and `.xctestrun` generation are not covered. New rows: INIX-186 (UI-test runner app and `.xctestrun`), INIX-195 (run the test bundles on a Mac or simulator oracle), INIX-196 (watchOS and visionOS test bundles). The numbers 184 and 185 were already taken on the board by other work, so the follow-ups use 186, 195 and 196.

## 8. Reproduce

```
python3 -I scripts/xctest/selftest.py
systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M nice -n19 \
  python3 -I scripts/xctest/run.py --downloads DL --work WORK --repo . --out docs/research/evidence/inix-128-evidence.json --schema schemas/evidence-v1.schema.json
```

## 9. watchOS and visionOS (2.INIX-196)

`scripts/xctest/run.py` now also builds the three test bundles for watchOS arm64_32 (minos 10.0), watchOS arm64 (minos 26.0, the compiler clamp of 7.INIX-035), watchOS simulator (arm64, 10.0), visionOS device and visionOS simulator (27.0), against the same Xcode 27.0 frameworks. The host is the UIKit probe on visionOS and `examples/xctest-probe/Host/Host.swift` on watchOS, which has no UIKit. Each of the five new targets compiled, linked as MH_BUNDLE with the right platform, minos, sdk and cputype (arm64_32 is asserted as `0x0200000C`), assembled into `PlugIns` and passed 150 assertions. The full nine-target record is `docs/research/evidence/inix-196-evidence.json` (schema valid, 38 negatives pass, conclusion `partial` because nothing ran).

- `XCUIVoiceOverService` is 27.0 on both families; `moveIn` and `moveOut` are absent on watchOS and visionOS (`neg-movein-<target>`: `has no member 'moveIn'`), so `UITests.swift` keeps them under `#if os(iOS) || os(macOS)` and its runtime guard now names watchOS and visionOS.
- `neg-voiceover-availability-*` runs on the targets that deploy below 27.0; visionOS deploys at 27.0, so the guard is already met and the check is skipped there.
- New packaging negatives: a visionOS bundle in a watchOS host, a watchOS device host asserted as simulator, and an arm64_32 host asserted as arm64 are all rejected.
- Still not run: nothing executes on any Apple platform (2.INIX-195); a watchOS or visionOS UI-test runner app is covered by 2.INIX-186.

Reproduce with the command in section 8, writing `inix-196-evidence.json`.
