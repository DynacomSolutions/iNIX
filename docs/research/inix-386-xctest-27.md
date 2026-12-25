# INIX-386: the XCTest oracle on Xcode 27

Task: 2.INIX-386 in `TASKS.md`. Run date: **2026-10-28 (UTC)**. Reference only: nothing here is an input to a build. **Simulator, not device.** Evidence: `docs/research/evidence/inix-386-evidence.json` (schema `evidence-v1`); logs `docs/research/artifacts/inix-386-oracle27-run1.txt` and `inix-386-oracle27-run2.txt`.

## 1. Verdict

**Partial.** On Xcode 27.0 the Swift Testing bundle now loads, and the Linux-assembled UI-test runner works with the Xcode 27 template and frameworks. `XCUIVoiceOverService` was still not reached: the test passed its 27.0 guard and failed one call earlier, in `performAccessibilityAudit`.

## 2. Setup

- Workflow `.github/workflows/xctest-oracle.yml` gained a `runner` input (`xcode26` default, `xcode27` = a second job on `[apple-builder, apple-xcode27]`; the two dispatches ran an equivalent `runs-on` expression that the org "No GitHub-hosted runners" scan rejects, so it was split into two static jobs afterwards). Two dispatches, both `runner=xcode27`:
  - Run 40652077019, `scripts/xctest/oracle27.sh`: the 2.INIX-195 script (`oracle_run.sh`, unchanged) plus the 2.INIX-186 runner layout for `UITests.xctest` and `LaunchUITests.xctest`.
  - Run 40653129900, `scripts/xctest/oracle27b.sh`: the Swift Testing library switch, and the VoiceOver test from `examples/xctest-oracle/bundles-avail.tar.gz`.
- Host: macOS 26.5 (25F71), arm64, Xcode 27.0 (27A266a), simulator runtimes iOS 27.0 (24A434), tvOS, watchOS and visionOS 27.0. Only iOS and macOS were used; no visionOS simulator was started (10.INIX-485).
- `Platforms/iPhoneSimulator.platform/Developer/Library/Xcode/Agents` of this Xcode holds `XCTRunner.app`, so `uitest_layout.py` ran unchanged on the real Xcode 27 template and frameworks. The Linux-side gap of 2.INIX-186 (the Cirrus extraction has no `Agents/XCTRunner.app`) remains for the Linux disk copy, but the VM supplies it.

## 3. Results (Xcode 27.0, iOS 27.0 simulator)

| Bundle | macOS 26.5 | iOS 27.0 simulator |
|---|---|---|
| `UnitTests.xctest` | 3 tests, 0 failures | 3 tests, 0 failures |
| `SwiftTests.xctest` (Swift Testing) | loads, exit 0 (Xcode 26: exit 83) | loads, exit 0 |
| `UITests.xctest` via `xctest` | 1 skipped (shim returns 0) | 1 skipped |
| `UITests.xctest` via Linux-assembled runner, shim 0 | n/a | 1 skipped, `TEST EXECUTE SUCCEEDED` |
| `LaunchUITests.xctest` via runner | n/a | 1 test, 0 failures, app launched and idle-wait reached |
| `UITests.xctest` via runner, shim 1 (`bundles-avail`) | n/a | 1 failure: `performAccessibilityAudit`, `Code=-51 "Invalid XCUIApplication."` |

1. **Does Testing 2084 accept the open macro expansion?** At link and load time, yes. The bundle built by Swift 6.4.1 with the open `libTestingMacros.so` resolves `Testing.__SourceBounds` against Xcode 27's Testing and loads with no dlopen error, where Xcode 26 failed with `Symbol not found: _$s7Testing14__SourceBoundsVMa`. This confirms the 2.INIX-195 diagnosis (macro and Testing version mismatch). Not shown: that the `@Test` functions run. `xcrun xctest` and the simulator `xctest` agent are XCTest runners; they print `Executed 0 tests` for the bundle, and `--testing-library swift-testing` is not an accepted option of Xcode 27's `xctest` as the first argument (`No test bundle found`; with `-XCTest None` it falls back to All and runs 0). Running them needs `xcodebuild test` or `swift test` style entry with a test plan, not tried (two dispatches).
2. **What does `XCUIVoiceOverService` return?** Nothing observed. The 2.INIX-028 shim `__isPlatformVersionAtLeast` returns 0, so on a 27.0 OS the `#available(27.0)` guard still takes the skip branch. `run.py --shim-yes` (new) compiles the shim with `-DINIX_AVAIL_YES` so it returns 1. With those bundles the test launched the app and failed at `app.performAccessibilityAudit()` with `Invalid XCUIApplication` (the audit service rejected the `XCUIApplication()` for the Linux-built host), then `xcodebuild` spent 10 minutes collecting diagnostics (timeout, exit 65). `enable`, `moveForward`, `moveIn` and `currentSpeech` were never called.
3. **Does the Linux-assembled runner work with the 27.0 template?** Yes: `LaunchUITests` passes (1 test, 0 failures), as on Xcode 26 (2.INIX-186). The runner layout needed no change for Xcode 27.

## 4. Linux side changes

- `scripts/xctest/run.py --shim-yes` and `examples/api-canaries/src/compiler_rt_shim.c` (`INIX_AVAIL_YES`) build oracle bundles whose availability checks are true. Default output is unchanged. Not a general fix: the real compiler-rt (2.INIX-090, 2.INIX-116) is the proper `__isPlatformVersionAtLeast`.
- `examples/xctest-oracle/bundles-avail.tar.gz`: iOS simulator and macOS bundles built with `--shim-yes` (Linux-built, no Apple binary).

## 5. Gaps

- XCUIVoiceOverService return values: blocked by the `performAccessibilityAudit` failure. Follow-up: call the audit under `try?` (or drop it) in `UITests.swift`, or launch by bundle id as `LaunchUITests` does, rebuild with `--shim-yes`, and rerun; one dispatch.
- Swift Testing `@Test` execution (needs a Swift Testing entry point, section 3 item 1).
- tvOS, watchOS, macOS runners and device runners not exercised; the 27.0 tvOS and watchOS runtimes exist on the runner.
- The VM's `xctest` shim answers 0 in the default bundles: the default `UITests` still skips on 27.0.

## 6. Reproduce

```
gh workflow run xctest-oracle.yml -R DynacomSolutions/iNIX --ref inix-386 -f ref=inix-386 -f script=scripts/xctest/oracle27.sh -f runner=xcode27
gh workflow run xctest-oracle.yml -R DynacomSolutions/iNIX --ref inix-386 -f ref=inix-386 -f script=scripts/xctest/oracle27b.sh -f runner=xcode27
```
