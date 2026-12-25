# INIX-490: XCUIVoiceOverService calls and Swift Testing execution on Xcode 27

Task: 2.INIX-490 (follow-up of `inix-386-xctest-27.md`). Run date 2026-10-28 (UTC). Reference only. **Simulator, not device.** Evidence: `docs/research/evidence/inix-490-evidence.json`; logs `docs/research/artifacts/inix-490-run1.txt` and `inix-490-run2.txt`.

## Verdict

**Partial.** The VoiceOver service answers on the iOS 27.0 simulator but does not navigate; `@Test` execution was not reached.

## Setup

`UITests.swift` now launches by bundle id (`XCUIApplication(bundleIdentifier:)`), treats `performAccessibilityAudit` as best effort and prints each VoiceOver call on its own (`INIX490 ...` lines). Bundles were rebuilt with `run.py --shim-yes` (`examples/xctest-oracle/bundles-avail.tar.gz`). `scripts/xctest/oracle490.sh` runs the Linux-assembled runner (VoiceOver) and a hosted `.xctestrun` (UnitTests, SwiftTests). Runs 40670004022 and 40672567717 (job `xctest-oracle27`, Xcode 27.0 27A266a, macOS 26.5, iOS 27.0).

## Results (run 40672567717)

| Call | Result |
|---|---|
| `performAccessibilityAudit` | fails: `Code=-51 "Invalid XCUIApplication."` (run 1: `Code=-902 "Invalid target app"`) |
| `voiceOverService.enable()` | works |
| `moveForward()`, `moveBackward()` | fail: `AXVoiceOverAutomationErrorDomain Code=3 "Failed to send moveForward command"` |
| `currentSpeech()` | fails: `"No speech available"` |
| `moveIn()`, `moveOut()` | fail: `requires VoiceOver Navigation Style to be set to Groups` |

The test itself passes (each call is caught). Run 1 showed the same `moveForward` failure when it was the first call. Reading: the service connects, but the headless simulator VM produces no VoiceOver speech or focus movement, so nothing returns an utterance. Not shown: that a real device or a GUI simulator differs, and whether setting the Groups navigation style makes `moveIn` work.

## Swift Testing

Not executed. A hosted `.xctestrun` for `SwiftTests` and `UnitTests` needs `DYLD_INSERT_LIBRARIES` in the testing environment (run 1: exit 70); after adding it (run 2) the Linux-built `UIProbe` host aborted at launch with "UIScene life cycle is required for apps built with this SDK", and the 600 s timeout ended the run (exit 142). So `xcodebuild` never started the tests.

Run 3 (40685175672, `scripts/xctest/oracle490b.sh`, hostless `.xctestrun` files with the platform `xctest` agent as host, macOS and iOS 27.0 simulator): `UnitTests` runs (3 tests, 0 failures, both), `SwiftTests` loads but `xcodebuild` reports `Executed 0 tests`. So `@Test` functions are still not executed; the Linux-built bundle is not enumerated by XCTest's Swift Testing hook (a bundle Xcode builds has something this one lacks; not found). Open question for a follow-up: what Xcode adds to a Swift Testing bundle (entry symbol, Info.plist key or linked `Testing` runner) that `run.py` does not.

## Gaps and follow-ups

- Make the probe host adopt the UIScene life cycle (scene delegate and `UIApplicationSceneManifest` in the Info.plist from `INIX-022`'s assembler), or use a logic-test `.xctestrun` without a host app, then run SwiftTests. One dispatch.
- Set the VoiceOver navigation style (Groups) and test on a GUI simulator or a device; Thomas has an iPhone (last resort).
- Audit `Invalid XCUIApplication` with a Linux-built host is unexplained.
