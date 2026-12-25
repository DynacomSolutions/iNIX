# INIX-495: XCUITest runners for tvOS, watchOS and macOS, assembled and signed on Linux

Task: 10.INIX-495 in `TASKS.md`. Date: 2026-10-28. Evidence: `docs/research/evidence/inix-495-evidence.json` (`evidence-v1`), run records: `docs/research/artifacts/inix-495-sim-results.json`. Follows `docs/research/inix-186-xctest-runner.md` (iOS) and `docs/research/inix-258-ios27-runtime.md`.

Verdict: **partial**. tvOS 27.0 and watchOS 27.0 pass `xcodebuild test-without-building` from a runner assembled on Linux, with the host app and test bundle signed on Linux. macOS assembles, signs and starts, but the Apple VM cannot activate any app, so no macOS UI test passes. visionOS is parked (10.INIX-485).

## 1. What was built

- `scripts/xctest/uitest_layout.py --target tvos|watchos|macos|ios` (default `ios`, output unchanged). The Xcode 27 `XCTRunner.app` template of each platform folder is thinned to arm64, its Info.plist placeholders filled, the test bundle put in `PlugIns` and the test frameworks in `Frameworks`; the `.xctestrun` uses `Debug-appletvsimulator`, `Debug-watchsimulator` or `Debug`, and the platform folder in `__PLATFORMS__`. macOS uses the `Contents` layout, deep frameworks (links kept, `Versions/A` thinned, no Headers) and drops the simulator-only `DYLD_INSERT_LIBRARIES`. A framework the platform lacks is skipped with a note. `--keep-signatures` keeps the signatures on the host app and test bundle. The target app keeps its own `PlugIns` unless they are only `.xctest` bundles.
- `INIX_TARGET_APP_ID` in the `.xctestrun` testing environment (non-iOS targets): `LaunchUITests` drives that app instead of the UIProbe host. UIProbe is not a good target off iOS (the watchOS host exits at once and has no `WKWatchOnly`; the tvOS one never reached the foreground in run 40679656205). The runs drive the lab apps: `TVLab` (tvOS), `WatchLab` (standalone watch app), `MacLab` and `UIProbeHost` (macOS).
- `scripts/xctest/run.py` gained the `tvsimulator` target (the three UI test bundles for appletvsimulator). `scripts/xctest/sim_create.sh` takes a platform.
- `scripts/xctest/linux_sign.py`: ad hoc signing with rcodesign 0.29.0 of an app, test bundle or a products layout (inside out), and a deterministic tarball. `examples/xctest-runner/inputs-{tvos,watchos,macos}.tar.gz` hold the Linux-built UIProbe (with its test bundles) and the lab app, signed on Linux (macOS also `UIProbeHost.app`, UIProbe without its PlugIns, signed alone because its seal covered them).
- `runtime-sim.yml` (both jobs, kept in step): inputs `xctest_runners` and `xctest_targets`; the cells step is skipped when `only` is empty. `scripts/xctest/runner_oracle27.sh` prints the platform template, assembles variant A (everything re-signed with `codesign`) and variant B (the Linux signatures on host app and test bundle kept; only the Apple runner, frameworks and dylib signed on the VM) and runs the `.xctestrun`.

## 2. Linux path, no Mac

`scripts/xctest/linux_layout_demo.py` assembles the layouts with the real Xcode 27 test frameworks from the Cirrus extraction and a stand-in runner template (the extraction has no `Agents`), and signs every part with rcodesign: `tvos: 11 parts signed, 11 CodeResources seals, runner CodeDirectory ad hoc: True`; `watchos` the same; `macos: 11 parts signed, 13 CodeResources seals`. `selftest_runner.py` (in the runner manifest as `xctest-runner-selftest`) covers the three targets on synthetic platform folders. Not done on Linux: the real runner template is an Apple file, only present on a host with Xcode; the Mac was the oracle for it.

## 3. Apple oracle (Xcode 27.0, macOS 26.5; runs 40679656205, 40687305759, 40692857772, 40716888777)

| Target | Variant A (all codesign) | Variant B (Linux signatures kept) |
|---|---|---|
| tvOS 27.0, TVLab | `Executed 1 test, with 0 failures`, `** TEST EXECUTE SUCCEEDED **` | same |
| watchOS 27.0, WatchLab | same | same |
| macOS, UIProbeHost / MacLab | `Failed to activate application ... (current state: Running Background)` after 60 s | UIProbeHost: same; MacLab: `Launchd job spawn failed` (runningboard error 5) |

- `codesign --verify --deep --strict` accepts the rcodesign signatures of the test bundle and apps (`xctest verify exit 0`, `target verify exit 0`) on all three platforms; the MacLab verify passes too.
- Template facts: the tvOS and watchOS `Agents/XCTRunner.app` hold `Info.plist`, `PkgInfo`, `RunnerEntitlements.plist`, `XCTRunner`, `version.plist`, the same recipe as iOS; the macOS one has `Contents`.
- The first tvOS run with UIProbe: `XCUIApplicationState(rawValue: 1)` is not `4`; the first watchOS run: `App installation failed ... WKWatchOnly`. Both are target-app problems, fixed by driving the lab apps.
- macOS: `DevToolsSecurity -enable` and `automationmodetool enable-automationmode-without-authentication` work through `sudo -n`; the first run without them ended `Timed out while enabling automation mode`. With them (and `aqua=true`) the runner starts and launches the app, but activation never completes. Variant C ran the same runner against stock `com.apple.TextEdit`: the same `Running Background` failure, so it is the VM session (console user `admin`, WindowServer apps present, still no foreground), not the lab apps or the layout.
- MacLab (universal arm64 + x86_64, with XPC service, login item and helper) signed by rcodesign does not spawn (direct exec exit 137); signed by `codesign --deep` it runs (exit 142 = still running at the limit). The thin UIProbeHost signed by rcodesign runs. The cause (fat slice, nested items) was not isolated.

## 4. Gaps

- macOS UI test pass: needs a VM session that can foreground an app; follow-up row.
- rcodesign on the universal MacLab (cause not isolated; see 3.INIX-355 for known fat shapes).
- The Linux-side signing of the runner and Apple frameworks themselves is shown offline (section 2) and on the VM only for the test bundle and apps; the runner template is an Apple file only present with Xcode, so the runner itself was signed by `codesign` on the VM.
- visionOS parked (10.INIX-485); a physical device runner needs real signing (8.INIX-040).
