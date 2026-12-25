# INIX-500: Swift Testing `@Test` executes from a Linux-built bundle; UIScene host; VoiceOver navigation

Task: 2.INIX-500 in `TASKS.md` (follow-up of `inix-490-voiceover-testing.md`). Run date 2026-10-28 (UTC). Reference only. **Simulator and macOS, not device.** Evidence: `docs/research/evidence/inix-500-evidence.json`; logs `docs/research/artifacts/inix-500-run2.txt`, `inix-500-run3.txt`, `inix-500-run4.txt`.

## 1. Verdict

**Mostly done.** The Linux-built `SwiftTests.xctest` now runs its `@Test` functions under `xcodebuild test-without-building` on Xcode 27.0, hostless on macOS 26.5 and the iOS 27.0 simulator, and hosted by the Linux-built UIScene host app (`Test run with 2 tests in 1 suite passed`, Testing Library Version 2084). The fix is in `scripts/xctest/run.py`, so it is a Linux-side change. VoiceOver `moveIn` and `moveOut` still need the Groups navigation style, which was not set.

## 2. What Xcode adds that run.py did not (run 40708780566)

Xcode 27 built the same `SwiftTestingTests.swift` (SwiftPM package, scheme `SwiftTests`, iOS 27.0 simulator) and ran it: `Test run with 2 tests in 1 suite passed`. Diff against our bundle:

| | Xcode-built | Ours before |
|---|---|---|
| Linked libraries | `@rpath/XCTest.framework/XCTest`, `@rpath/libXCTestSwiftSupport.dylib`, `@rpath/Testing.framework/Testing` | `Testing` only |
| `__swift5_tests` section | present | present |
| Undefined `Testing` symbols | the same list (`__SourceBounds`, `__checkBinaryOperation`, ...) | the same |
| Info.plist | adds `BuildMachineOSBuild`, `DTCompiler`, `DTPlatformBuild`, `DTSDKBuild`, `DTXcode`, `DTXcodeBuild` | none of those |
| Rpaths | build dir, `/usr/lib/swift`, `@loader_path`, `@loader_path/..`, `@loader_path/Frameworks` | `@executable_path/Frameworks`, `@loader_path/Frameworks` |
| Extra | coverage sections (`__llvm_prf_*`, `__LLVM_COV`), `_CodeSignature` | none |

The difference that matters is the link: XCTest's runner finds the Swift Testing tests through the XCTest side of the bundle (it links `XCTest` and `libXCTestSwiftSupport`), so a bundle that links only `Testing` loads but runs 0 tests (runs 40653129900, 40670004022, 40672567717, 40685175672). `run.py` now links `SwiftTests` with `Testing`, `XCTest` and `-lXCTestSwiftSupport`; `verify.py` requires the same; `selftest.py` updated (passes). The Info.plist `DT*` build keys are not needed for execution.

## 3. Results (run 40711210760, Xcode 27.0 27A266a)

| Run | macOS 26.5 | iOS 27.0 simulator |
|---|---|---|
| `UnitTests`, hostless `.xctestrun` (platform `xctest` agent) | 3 tests, 0 failures | 3 tests, 0 failures |
| `SwiftTests`, hostless | 2 tests (3 cases), passed | 2 tests (3 cases), passed |
| `SwiftTests`, hosted by the UIScene host (run 40722437180, with `libXCTestBundleInject` in `DYLD_INSERT_LIBRARIES`) | n/a | 2 tests, passed; `UnitTests` 3 of 3 |

The `xctestrun` for the hosted run needs `DYLD_INSERT_LIBRARIES` in `TestingEnvironmentVariables` (`libMainThreadChecker`, `libXCTestBundleInject`, `libRPAC`). Without `libXCTestBundleInject` (run 40711210760, section HOSTED) the hosted run launched the host and timed out at 240 s with no tests; with it (run 4) it passed in 2 s.

## 4. UIScene host

`examples/xctest-probe/Host/SceneApp.swift` (app delegate with `configurationForConnecting`, a `UIWindowSceneDelegate` that shows the same probe view) and `UIApplicationSceneManifest` in the host's Info.plist (`SCENE_MANIFEST` in `run.py`, UIKit targets only). All hosts assemble (195 checks iOS/tvOS/visionOS, 204 macOS; 197 and 206 for the iOS simulator and macOS with the extra bundle checks), 0 failed. The hosted run above is the first time the Linux-built host launches under the 27.0 SDK rule.

## 5. VoiceOver (runs 40711210760 and 40722437180)

- With `moveForward` first it now returns an output: `<XCUIVoiceOverOutput: Back button>`; `currentSpeech()` and `moveBackward()` return the same. In run 40672567717 the same calls failed with `Failed to send moveForward command`, and in run 4's first pass (style int 0) too. So the result depends on the simulator state (it came after a previous test had run on the device); it is not stable on a fresh boot.
- `moveIn()` and `moveOut()` fail with "requires VoiceOver Navigation Style to be set to Groups" for every value tried (`defaults write` of `VoiceOverNavigationStyle`, `NavigationStyle` and `VoiceOverTouchNavigationStyle`, in `com.apple.VoiceOverTouch` and `com.apple.Accessibility`, ints 0 to 3 and strings `Groups` and `groups`). The real preference key was not identified; the domain after VoiceOver ran holds only the keys listed in the run 4 log. Follow-up: find the key by changing the setting in a GUI simulator and diffing `defaults read`.
- `performAccessibilityAudit` still fails (`Invalid XCUIApplication`).

## 6. Not done

- Groups navigation style (section 5).
- VoiceOver on a fresh boot stays flaky for the first call; one more run per variant would be needed to quantify.
- The `DT*` Info.plist keys of Xcode-built test bundles are not ported (not needed to execute).
- tvOS, watchOS, visionOS test bundles (2.INIX-196) were not run; the same `SwiftTests` link change applies to every target built by `run.py`.

## 7. Reproduce

```
python3 -I scripts/xctest/selftest.py
gh workflow run xctest-oracle.yml -R DynacomSolutions/iNIX --ref inix-500 -f ref=inix-500 -f script=scripts/xctest/oracle500b.sh -f runner=xcode27
```
