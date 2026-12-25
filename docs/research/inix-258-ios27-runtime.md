# INIX-258: simulator cells on the 27.0 runtimes, unpatched artefacts, XCTest bundles

Task: 10.INIX-258 in `TASKS.md`. Date: 2026-10-28. Evidence: `docs/research/evidence/inix-258-evidence.json` (`evidence-v1`), run records: `docs/research/artifacts/inix-258-sim-results.json`.

Verdict: **partial**. The iOS, tvOS and watchOS simulator cells pass on the 27.0 runtimes with unpatched Linux-built artefacts, and the XCUITest runner and XCTest bundles run on the iOS 27.0 simulator. visionOS is parked (10.INIX-485); UI and hardware assertions and physical devices are not run.

## 1. Host and workflow

`runtime-sim.yml` gained `runner` (`xcode26` default, or `xcode27`, which uses `runs-on: [apple-builder, apple-xcode27]`, 4.INIX-106) and `xctest` (also runs `scripts/xctest/runner_oracle.sh` and `oracle_run.sh`). The host of the runs: macOS 26.5 (25F71), arm64, Xcode 27.0 (27A266a), simulator runtimes iOS, tvOS and watchOS 27.0 only. `runtime.py` takes `--runtime-version 27`, so a cell only uses a 27.x runtime. Three cells were added to the manifest: `ios27-sim-lifecycle-api`, `tvos27-sim-lifecycle-api`, `watchos27-sim-lifecycle-api`.

## 2. Artefacts (not patched)

| Artefact | sha256 | Min OS |
|---|---|---|
| `IOSLab-iphonesimulator-arm64-min27.zip` | `10b3c361...ee6f` | 27.0 |
| `TVLab-appletvsimulator-arm64-min27.zip` | `5a2c467a...730a` | 27.0 |
| `WatchLab-watchsimulator-arm64.zip` (existing) | `eaed930a...50a0` | 10.0 (standalone watch app) |

The iOS and tvOS bundles are the default (deployment 27.0) Linux builds of 10.INIX-433, packed with `pack_artefact.py`; no Mach-O or plist was edited. The runner only re-signs the unpacked copy ad hoc.

## 3. Runs (two dispatches)

| Run | Content | Result |
|---|---|---|
| 40652298765 | three 27 cells, `watchos-sim-probes`, `xctest=true` | iOS pass; tvOS and watchOS: api pass, lifecycle fail |
| 40657526030 | three 27 cells | iOS, tvOS and watchOS all pass: lifecycle and API, records `iOS 27.0 27.0` / iPhone 17, `tvOS 27.0 27.0` / Apple TV 4K (3rd generation), `watchOS 27.0 27.0` / Apple Watch Series 11 (46mm) |

The first-run failure was a harness bug, not the OS: this runner prints `Malformed bundle does not contain an identifier at /Library/Developer/CoreSimulator/Profiles/Runtimes/*.simruntime` on stderr of every `simctl` call (a stray directory on the runner), and `runtime.py` read the pid from the first output line. It now matches `BUNDLE: PID` (`pid_of`). The warning is harmless; it is a runner image issue, not fixed here.

## 4. XCTest bundles on iOS 27.0 (run 40652298765)

- Linux-assembled XCUITest runner (`runner_oracle.sh`): the Xcode 27.0 platform folder does hold `Agents/XCTRunner.app`, so the layout was assembled from the Xcode 27 template (this closes the "27 template missing" gap of 2.INIX-128, whose Cirrus extraction lacked it). `xcodebuild test-without-building` on an iPhone 27.0 simulator: `Test Case '-[LaunchUITests.LaunchUITests testLaunchByBundleId]' passed (8.748 seconds)`, `Executed 1 test, with 0 failures (0 unexpected)`, `** TEST EXECUTE SUCCEEDED **`. Log notes `Unable to monitor event loop` and `Unable to monitor animations`.
- Bundles on macOS and the iOS simulator (`oracle_run.sh`): UnitTests `Executed 3 tests, with 0 failures`; SwiftTests: 0 XCTest cases (Swift Testing is not run by `xctest`); UITests: `Executed 1 test, with 1 test skipped` (the XCUIVoiceOverService test is skipped). Same numbers on the iOS 27.0 simulator through `simctl spawn xctest`.

## 5. Probes on watchOS 27.0

`watchos-sim-probes` on the 27.0 runtime: `ws-system-stat-watch-sim` **pass** (the 27-only System.Stat API that 10.INIX-396 skipped on 26.0); the capability matrix watchOS `system-stat` runtime cell moved from unverified to pass (matrix regenerated). Other probes: 17 pass or launch pass, `mh-avfoundation` `vm_limit` (backboardd audio RPC timeout, 10.INIX-466), `mh-coreml` and `mh-coremotion` inconclusive as on 26.0. The cell exits 1 because of that audio probe, as it did on 26.0. The matrix visionOS `system-stat` runtime cell stays unverified (10.INIX-485).

## 6. Gaps

- visionOS 27.0 runtime: parked, 10.INIX-485.
- Only the iOS XCUITest runner layout is assembled; tvOS, watchOS, visionOS and macOS runners are not.
- The runtime result is not authenticated beyond the CI log (10.INIX-183).
- UI and hardware assertions and physical devices: not run.
