# INIX-539: UI tests on the tvOS and watchOS 27.0 simulators, and oracle scripts that fail on a failure

Task: 2.INIX-539 (follow-up of `inix-524-tvos-watchos-tests.md` and `inix-495-uitest-runners.md`). Run date 2026-10-29. Simulator, not device. Log: `docs/research/artifacts/inix-539-run.txt`.

## 1. Verdict

Done. The Linux-built `LaunchUITests.xctest` and `UITests.xctest` run on the tvOS 27.0 and watchOS 27.0 simulators through `xcodebuild test-without-building -xctestrun`, in a runner laid out on Linux-side logic (`scripts/xctest/uitest_layout.py --target tvos|watchos`) from the Xcode 27 `XCTRunner.app` template, against the Linux-built `UIProbe` host itself (not a lab app). Run 40876167911, Xcode 27.0 (27A266a), `xctest-oracle27`, `scripts/xctest/oracle539.sh`. Nothing needed refusing: Xcode 27 supports XCUITest on watchOS.

| Target | `LaunchUITests` | `UITests` |
|---|---|---|
| tvOS 27.0 | 1 test, 0 failures | 4 tests, 0 failures |
| watchOS 27.0 | 1 test, 0 failures | 4 tests, 0 failures |

Each bundle prints `VERDICT <target> <bundle> PASS` and `** TEST EXECUTE SUCCEEDED **`. `UITests` covers `performAccessibilityAudit()` (passes on both) and the VoiceOver calls: `enable()`, `moveForward()`, `currentSpeech()` and `moveBackward()` return output on the first attempt on both platforms (tvOS reads "VoiceOver Navigation Updates...", watchOS reads "xctest host", the host's text). `moveIn`/`moveOut` are not built off iOS and macOS. The UIProbe tvOS host now foregrounds (the INIX-495 run 40679656205 did not), because it is the UIScene host of INIX-500; the watchOS host is the SwiftUI `WKWatchOnly` app of INIX-524. The runner and frameworks are signed on the VM with `codesign` (variant A of INIX-495); signing them on Linux needs the runner template, which only a host with Xcode has.

## 2. Scripts exit non-zero on a failure

`scripts/xctest/verdict.sh` (sourced) defines `verdict LABEL EXIT LOG`: PASS needs xcodebuild exit 0, `** TEST EXECUTE SUCCEEDED **`, no `TEST EXECUTE FAILED`, and at least one test that ran (`Executed N tests` or `Test run with N tests`, N above 0), so a bundle that loads and runs nothing fails (the `Executed 0 tests` trap of INIX-490). It prints a `VERDICT` line and sets `V_FAIL`. `oracle524.sh`, `oracle539.sh`, `oracle490b.sh` and `runner_oracle27.sh` call it per xcodebuild run and end with `exit $V_FAIL`; `runtime-sim.yml` passes the runner step's exit code on. `scripts/xctest/verdict_selftest.sh` checks it (pass, Swift Testing pass, zero tests, failure, timeout exit 142). Other `oracle*.sh` scripts are exploratory probes (VoiceOver style keys, spawn probes) with no pass condition and stay always-exit-0. The `runtime-sim.yml` `xctest_targets` default is now `tvos watchos`: macOS cannot activate an app on the Apple VM (INIX-495), so its verdict would always be FAIL; ask for it explicitly. Variant C of that script is a diagnostic and has no verdict.

Run 40876205534 of `oracle524.sh` with the verdicts: `VERDICT tvos hostless PASS`, `tvos hosted PASS`, `watchos hostless PASS`, `watchos hosted PASS`, job green. A failing verdict making the job red is shown by the self-test only; no real failure was provoked on the VM.

## 3. Not done

- macOS UI tests (INIX-495 follow-up: the VM session cannot foreground an app).
- Linux-side signing of the XCTRunner and Apple frameworks.
- visionOS (10.INIX-485 parked); watchOS device and arm64_32.

## 4. Reproduce

```
bash scripts/xctest/verdict_selftest.sh
gh workflow run xctest-oracle.yml -R DynacomSolutions/iNIX --ref inix-539 -f ref=inix-539 -f script=scripts/xctest/oracle539.sh -f runner=xcode27
```
