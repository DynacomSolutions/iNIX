# INIX-396: per-API runtime probes on the watchOS and visionOS simulators, and the visionOS app lifecycle

Task: 10.INIX-396 in `TASKS.md`. Date: 2026-10-22. Evidence: `docs/research/evidence/inix-396-evidence.json` (`evidence-v1`), raw results: `docs/research/artifacts/inix-396-probe-results.json`.

Verdict: **partial**. All 50 shared probe bundles of 7.INIX-215 and 7.INIX-216 that exist for the simulators were run on the watchOS 26.0 and visionOS 26.0 simulators of the macOS VM (`mac-vm-apple`, macOS 26.0 25A354, Xcode 26.0 17A324, `VirtualMac2,1`). Simulator, not device. 31 capability matrix runtime cells moved from `unverified` or `not run` to `pass` (none to `fail`). The visionOS app lifecycle is a recorded VM limit: no fix worked. The rest is owned by the new row 10.INIX-422.

## 1. What ran

`scripts/watch-vision-probes/run.py` builds the probes on Linux as before. Two changes make them runnable on the 26.0 runtimes:

- `INIX_DEPLOYMENT_TARGET=26.0` (read by `probes.py`, default stays `27.0`) builds the visionOS simulator probes for 26.0 against the Xcode 27.0 SDK, as 10.INIX-259 did for the labs. The watchOS simulator probes already target 10.0. Nothing is patched after linking.
- The watchOS probe bundles are now standalone watch apps (`WKWatchOnly`, no `WKRunsIndependentlyOfCompanionApp`), as `scripts/watchos-lab` writes them. With the old keys `simctl install` refused them: `Missing WKCompanionAppBundleIdentifier key in WatchKit 2.0 app's Info.plist`.
- The visionOS HealthKit probe bundle carries `NSHealthShareUsageDescription`: HealthKit throws `NSInvalidArgumentException` at the first authorisation request without it (found on the simulator).

`pack_sim.py` zips the 21 watchOS and 29 visionOS simulator bundles into `examples/runtime-artefacts/WatchVisionProbes-sim.zip` (hash pinned in `scripts/runner/manifest.json`). `vm_run.py` (cells `watchos-sim-probes` and `visionos-sim-probes`, class `apple-runtime`, assertion `api`) runs on the VM:

- Non-UI probes: `simctl spawn <device> Probe.app/Probe` after an ad hoc re-sign. stdout, stderr, exit status and a crash-report summary are the result. Each probe has a 25 s limit; a probe still running is killed by path.
- UI probes (SwiftUI app lifecycle, `ui-swiftui-*`, `ui-uikit-*`): install, `simctl launch --console`, the app must still run after 6 s, terminate, uninstall.
- `expect.py` turns a record into an outcome and holds the outcome the evidence expects for every probe. The cell passes only when every outcome is an expected one, so a regression or a fixed bug fails the cell until the evidence is updated. `runtime_evidence.py check` (offline cell) re-derives every stored verdict and the matrix coverage from the committed results.

## 2. Results

Runs: `https://github.com/DynacomSolutions/iNIX/actions/runs/39791607384` (watchOS and visionOS probes), `.../39789026712` (visionOS boot recipes). 50 results: 32 pass, 7 inconclusive, 4 timeout, 4 blocked, 2 skip, 1 vm_limit.

| Outcome | Meaning | Probes |
|---|---|---|
| pass (output asserted) | exit 0 and the output matches the expected pattern | `pn-sqlite` (insert returns SQLITE_DONE), `pn-cryptokit` (SHA-256 of `payload`, HMAC, tamper rejection, signature), `pn-coredata` (model loaded, store opened, context saved), `pn-swiftdata` (one `Note` fetched), `pn-filemanager` (file written with data protection, timestamp and free space read), `pn-keychain`, `pn-network`, `xs-app-groups`, `xs-universal-links`, `xs-storekit`, `ws-uikit-nstexttable`, `vs-uikit-nstexttable` (`2 4`), on watchOS where the probe exists and on visionOS |
| pass (smoke) | silent probe whose calls are unconditional: exit 0, no trap, no usage-string abort | `mh-corebluetooth`, `mh-coregraphics`, `mh-corelocation` (both platforms), `mh-coreimage`, `mh-photos` (visionOS) |
| pass (app) | the app launched and was still running after 6 s | `ui-swiftui-prog`, `ui-swiftui-res` on watchOS (standalone watch app) |
| inconclusive | exit 0, no output, and the probe can return before it calls the API | `mh-coreml`, `mh-coremotion` (both), `mh-metal`, `vs-healthkit`, `vs-watchconnectivity` (visionOS) |
| timeout | still running after 25 s | `pn-urlsession` (both), `vs-storyboard` (visionOS) |
| skip | the API is 27.0 only and the probe's `#available` guard returned before the call | `ws-system-stat`, `vs-system-stat` |
| vm_limit | `mh-avfoundation` aborts in `AURemoteIO::Initialize` after `_ReportRPCTimeout`: the audio server does not answer (the VM has no audio hardware). On visionOS it once hung instead | `mh-avfoundation` |
| blocked | visionOS app launch (see section 3) | `ui-swiftui-*`, `ui-uikit-*` on visionOS |

Notes on how far a pass reaches:

- **Pass means the documented behaviour of the API in this environment, not a success path.** The simulator apps are signed ad hoc and have no network and no entitlements. So `pn-keychain` passes with `signed without keychain-access-groups` (`errSecMissingEntitlement`), `xs-app-groups` with a `nil` container, `xs-storekit` with no products, `pn-network` with `Network is down` and a path monitor line. Those are the denied or offline branches; the entitled success paths need a signed app with a provisioning profile (8.INIX-040).
- **Smoke passes are weaker** and `inconclusive` passes nothing: the media-hw probes print nothing (they were written for compile and link). A silent exit 0 only shows that the framework loads and the unconditional calls do not trap. Only pass and fail enter the matrix; smoke passes are in it, inconclusive, timeout, skip, blocked and vm_limit are not.
- `pn-urlsession` sets `waitsForConnectivity`; a DNS failure for `example.invalid` would return at once if the simulator had a network path, so the hang means there is none. Not proven beyond that inference. `vs-storyboard` hangs in `UIStoryboard.instantiateInitialViewController` with the iOS-shaped `Main.storyboardc`; not diagnosed.
- `ws-system-stat` and `vs-system-stat` need the 27.0 runtime (10.INIX-258).
- The SwiftUI app launch on watchOS credits only the `swiftui` row; navigation stack, accessibility and the resource-backed rows (localisation, privacy manifest, asset catalogue) are not asserted by a launch.

Matrix after regeneration (`docs/research/inix-038-capability-matrix.md`): watchOS runtime cells pass 15 (was 1), visionOS pass 16 (was 0). The owner of every remaining runtime cell moved from 10.INIX-396 to 10.INIX-422. `matrix.py` now lets a pass or fail runtime result supersede the `not_run` and `unverified` placeholders the earlier evidence files record for the same cell.

## 3. visionOS app lifecycle: boot recipes

10.INIX-259 saw `simctl launch` answer `The system shell (SurfBoard) probably crashed` for every app including `com.apple.Preferences`. `scripts/runner/visionos_boot.py` (cell `visionos-boot-recipes`) tries, in order and on its own device each, at most three recipes and stops at the first one where Preferences and the lab app both launch:

1. **Different device type.** Skipped, not counted: the visionOS 26.0 runtime supports one device type only (`Apple Vision Pro`).
2. **Longer wait.** Boot, `bootstatus -b` (240 s), then a Preferences launch every 15 s for 300 s. Result (run 39789026712): booted, 6 launches, none returned in 45 s; the lab app install then returned nothing in 120 s.
3. **Erase.** Shutdown, `simctl erase`, boot, launch. Result: booted in 99 s overall; Preferences `exit 5 ... The system shell (SurfBoard:4552) probably crashed`; the lab app launch returned nothing in 45 s.

The app probes then waited up to 240 s for a stock-app launch and got none (5 attempts, each `no result after 45s`), so the four visionOS app probes are `blocked`. In an earlier run of this row (39781153580, before the wait was added) one lab app was alive for 6 s and then `simctl terminate` stalled, so the shell does come up now and then; no run produced a stable launch. Conclusion: **VM limit**. Exact error: `The system shell (SurfBoard:<pid>) probably crashed.` (`FBSOpenApplicationServiceErrorDomain` code 5), or a `simctl launch` or `install` that returns nothing within its time limit. Most likely the virtualised Mac has no GPU path for the visionOS shell; not confirmed (the simulator log excerpt in the results is empty).

`spawn` does not need the shell, which is why the visionOS API probes ran. `visionos-sim-api` (10.INIX-259) keeps asserting install and bundle identifier only; the lifecycle assertion is not added because it cannot pass.

## 4. Gaps and follow-up

Row 10.INIX-422 holds: the visionOS app runtime cells (a host where an app starts), a bounded-wait urlsession probe and the storyboard hang, the 27.0-only `system-stat`, the audio server, the silent media-hw probes (report what they did, then assert it) and the rows with no runtime probe (`appintents`, `cloudkit`, `usernotifications`, `digital-crown`, `watchkit`, packaging rows). Not run: UI and hardware assertions, 27.x runtimes, devices.

Cost on the shared runner: watchOS probes about 100 s, visionOS probes about 410 s (240 s of it the shell wait), boot recipes about 590 s.
