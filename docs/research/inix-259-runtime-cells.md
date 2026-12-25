# INIX-259: apple-runtime cells for tvOS, macOS, watchOS and visionOS

Task: 10.INIX-259 in `TASKS.md`. Date: 2026-10-22. Evidence: `docs/research/evidence/inix-259-evidence.json` (`evidence-v1`), simulator results: `docs/research/artifacts/inix-259-sim-results.json`.

Verdict: **partial**. Five apple-runtime cells now exist (iOS rebuilt, tvOS, watchOS, visionOS, macOS). Four run lifecycle and API assertions and pass; visionOS passes only the API assertion because the visionOS 26.0 simulator cannot launch any app on the VM. The capability matrix was regenerated: one watchOS cell (`swiftui` runtime) moved to pass.

## 1. Cells

All cells are kind `toolchain`, class `apple-runtime`, hash-pinned to a prebuilt artefact in `examples/runtime-artefacts/` and never rebuild. Per-cell `timeout_s` is 900 and every `simctl` call has its own 300 s limit (boot status 150 s with one retry), so a hung simulator fails the cell instead of stalling the single Mac runner.

| Cell | Artefact | Target | Asserts | Result |
|---|---|---|---|---|
| `ios-sim-lifecycle-api` | `IOSLab-iphonesimulator-arm64.zip` | iOS 26.0 simulator, iPhone 17 | lifecycle, api | pass |
| `tvos-sim-lifecycle-api` | `TVLab-appletvsimulator-arm64.zip` (app and Top Shelf extension) | tvOS 26.0 simulator, Apple TV 4K (3rd generation) | lifecycle, api | pass |
| `watchos-sim-lifecycle-api` | `WatchLab-watchsimulator-arm64.zip` (standalone watch app and complication) | watchOS 26.0 simulator, Apple Watch Series 11 (46mm) | lifecycle, api | pass |
| `visionos-sim-api` | `VisionLab-xrsimulator-arm64.zip` | visionOS 26.0 simulator, Apple Vision Pro | api only | pass |
| `macos-native-lifecycle-api` | `MacLab-macos-universal.zip` (arm64 and x86_64, XPC service, login item, helper) | macOS 26.0 VM, native (VirtualMac2,1) | lifecycle, api | pass |

Assertions (`scripts/runner/runtime.py`):

- `api` (simulators): `simctl get_app_container` returns a bundle whose `Info.plist` bundle id matches, and `simctl listapps` lists it.
- `api` (macOS): `codesign --verify --deep --strict` after an ad hoc re-sign, bundle id, and a slice for the host CPU in the executable.
- `lifecycle` (simulators): `simctl launch --console` is started, the app must still be running after 5 s (a dyld or launch crash fails it and the console output and crash reports go to the log), then `terminate`, `uninstall`, and the app is gone from `listapps`.
- `lifecycle` (macOS): the executable runs for 5 s without exiting, then it is terminated.

Records name OS version, device model and artefact sha256. The macOS cell records `macOS 26.0 (25A354)`, `VirtualMac2,1 arm64 (native, VM)`.

## 2. Artefacts are built for 26.0, not patched

The first attempt rewrote `LC_BUILD_VERSION` minos in the 27.0 binaries after linking. That proves nothing about what iNIX builds, it invalidates the linker's output, and the tvOS app then exited within 5 s of launch. It was dropped.

Instead each lab now takes `INIX_DEPLOYMENT_TARGET` (default `27.0`, so the existing 27.0 evidence and runs are unchanged). With `26.0` the lab is built against the Xcode 27.0 SDK for an older OS, as Xcode does: the `-target` triple, the asset catalogue and Metal deployment targets, the bundle `MinimumOSVersion` or `LSMinimumSystemVersion` and the verifier expectations all follow it. `scripts/runner/pack_artefact.py` then zips the unsigned bundle deterministically and changes nothing inside it. Labs touched: `scripts/{ios,tvos,visionos,macos}-lab/run.py`, `scripts/macos-lab/{swbuild_pif,swbuild_sign,embed}.py`. The watchOS standalone simulator app already targets 10.0, so it was packed as built.

27-only API stays in the labs behind availability checks:

- visionOS `USDInfo.swift` uses `#available(visionOS 27.0, *)` and `USDKit` is weak linked (`-weak_framework`) below 27.0.
- macOS `AppDelegate.swift` guards `.disableScreenCornerInteractions` with `#available(macOS 27.0, *)`.

One difference from Xcode was found: the Swift Build route on Linux wrote the deployment target (26.0) into the `LC_BUILD_VERSION` sdk field of the macOS binaries, where Xcode writes 27.0. It is fixed by 3.INIX-397 (`docs/research/inix-397-sdk-field.md`, Swift Build patch 0011); the macOS lab now asserts sdk 27.0 at deployment 26.0. The evidence recorded here predates the fix. The tvOS, visionOS and iOS labs link with direct `swiftc` and keep sdk 27.0.

The earlier iOS artefact `IOSLab-iphonesimulator-arm64-min26.zip` (10.INIX-053, binary patched) is replaced by the rebuilt `IOSLab-iphonesimulator-arm64.zip`.

## 3. Runs

Host: macOS 26.0 (25A354), arm64, Xcode 26.0 (17A324). Simulator runtimes iOS, tvOS, watchOS and visionOS 26.0.

| Run | Content | Result |
|---|---|---|
| 39690797801 | tvOS cell with the patched 27.0 artefact | api pass, lifecycle fail: app gone within 5 s (`No such process`) |
| 39691274456 | tvOS and visionOS, patched artefacts | stalled in the cell step; cancelled by hand (it blocks the single runner). This is why every `simctl` call now has a timeout |
| 39694714143 | rebuilt tvOS, watchOS, patched iOS, visionOS | tvOS and watchOS pass. visionOS: app ran 5 s, then `simctl terminate` hung 300 s |
| 39695786022, 39696088343 | visionOS launch with console output and a control launch | `The system shell (SurfBoard) probably crashed` for the lab app and for `com.apple.Preferences` alike |
| 39696552930 | iOS (rebuilt), tvOS, watchOS, visionOS (api only) | all four pass |
| 39698869647 | all five cells | iOS, tvOS, watchOS, macOS pass; visionOS failed a 300 s `bootstatus` timeout |
| 39700253959 | visionOS only | pass (api) |

The last two runs are in `inix-259-sim-results.json`. The visionOS simulator boot is flaky on this VM: the api-only cell passed in 2 of its 3 runs (one bootstatus timeout) and now retries a boot once.

## 4. Gaps

- **visionOS lifecycle.** The visionOS 26.0 simulator's system shell (SurfBoard) crashes on every `simctl launch`, including a stock system app, so no visionOS app can run on this VM. This is a simulator or VM limit, not the lab. The cell asserts install and bundle identifier only. Row 10.INIX-396.
- **Per-API runtime probes.** Only the `swiftui` watchOS runtime matrix cell moved to pass (the SwiftUI app lifecycle of the watch app launched and stayed alive). The other watchOS and visionOS runtime cells still need the shared probes run on the simulators, with assertions on their results. Owner row 10.INIX-396 (the matrix runtime owner changed from 10.INIX-053).
- **iOS 27 and UI or hardware assertions** remain 10.INIX-258 and the dropped 10.INIX-257. The runtimes on the VM are 26.0.
- **The macOS cell** runs the arm64 slice natively; the x86_64 slice was asserted present but not run (Rosetta was not exercised).
- Results from the VM carry host `Darwin`, so they are a log record, not a `runner-results-v1` file. They are not authenticated beyond the log (10.INIX-183).
