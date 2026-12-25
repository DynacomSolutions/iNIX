# 10.INIX-739: drop the watch app launch and WatchConnectivity checks from CI

The owner decided this in 10.INIX-737 (2026-11-11). CI no longer checks the watch app launch or iPhone-Watch WatchConnectivity
traffic. These checks are retired with the Mac runners. 10.INIX-706 found no black-box route for them
(`inix-706-watch-launch-verdict.md`), and no other repository ships a watchOS app. A launchd stand-in may come later (10.INIX-738,
deferred).

Each Mac cell of the five workflows in the row is given one of these verdicts:

- **dropped**: dropped with the Macs (10.INIX-737).
- **EQ**: a Linux (dxrun) lane gives the Mac's answer. The lane was run again on the current main dxrun (main `ba8a4c63`,
  `/var/tmp/inix-739/bin/dxrun`).
- **open**: a non-watch cell with no EQ lane, with the row that owns it.

## Result

| Workflow | Result | Reason |
| --- | --- | --- |
| `codesign-verify-inix-178.yml` | **deleted** | Each cell is dropped, EQ, or the same `sim_pair.py --late-pair --control` iPhone launch that 179 carries. |
| `codesign-verify-inix-435.yml` | **deleted** | Each cell is dropped (traffic, activation order, wcd log, the Xcode-built control pair) or the same as in 179. |
| `codesign-verify-inix-179.yml` | kept, narrowed | It now runs `sim_pair.py --no-watch-launch`. It carries the iPhone UIKit/SwiftUI app launch (open, new row 10.INIX-770). |
| `codesign-verify-inix-267.yml` | kept, narrowed | The WatchLab case and the companion pair step are removed. It carries the visionOS launch (10.INIX-691/485) and the install-side log lines (10.INIX-725). |
| `runtime-sim.yml` | kept, narrowed | The `wc-order` job, the watch install-and-launch steps and the watchOS lifecycle default cell are removed, and the default `xctest_targets` is now `tvos`. |

After this change, `RETAINED` in `scripts/ci/no_mac_runners.py` holds 4 entries: 179, 267, runtime-sim and xctest-oracle
(10.INIX-736 deleted gatekeeper.yml in #884). `mac-vm-apple` stays in `.github/actionlint.yaml`, because 179, 267,
runtime-sim and xctest-oracle still use it.

## New Linux lane: `pair739.sh` (cells of 178/179/435)

`scripts/darwinuser/pair739.sh` runs the same steps on both sides. The Mac side is `xcrun simctl` and `codesign`, through
`oracle739.sh` in `xctest-oracle.yml` (runner xcode27). The Linux side is `simctl.py` with Apple's codesign under dxrun. The two
Linux-built pair IPAs are those of the 178/179 draft releases, now committed as `examples/install-artefacts/pair-standin*.ipa`
(ad hoc, no entitlements).

- Mac oracle: run 42896850791 (macOS 26.5, Xcode 27.0, iOS 27.0 and watchOS 27.0), kept as `artifacts/inix-739/mac-oracle739.txt`.
- Linux capture: `artifacts/inix-739/linux-pair739.txt`.
- Comparison: `python3 -I scripts/darwinuser/pair739_eq.py MAC OURS` gives **38 EQ, 5 open, ok**.
- CI cells: `darwinuser-pair739-selftest` and `darwinuser-pair739-compare`.
- `pair675.sh`, run again on the same dxrun, gives **61 EQ, 4 refused** as before. The 4 refused steps are the WatchLab launch and
  terminate (now dropped) and `pair_activate` with the phone booted. For that step the Mac gives no answer, and the state change
  it makes is compared.

## Cells per workflow

### `codesign-verify-inix-178.yml`, `-179.yml`, `-435.yml` (`scripts/install/sim_pair.py`)

| Mac cell | Linux lane | Verdict |
| --- | --- | --- |
| `codesign --verify --deep --strict` of the iPhone app and the watch app (both pairs) | pair739 `codesign-*`: Apple codesign under dxrun, "valid on disk / satisfies its Designated Requirement" | EQ (4) |
| create, `pair`, boot, `bootstatus`; the pair states and refusals | pair739 `pair`, `boot-*`; pair675 (61 steps) | EQ |
| `simctl install` of the iPhone app, `listapps` | pair739 `install-phone-*`, `listapps-phone-*` | EQ |
| companion push: is the watch app on the paired watch after the install, after the iPhone app launch, after the uninstall (absent on the Mac) | pair739 `watch-app-after-*` | EQ |
| `--late-pair`: iPhone app first, fresh watch paired later (absent) | pair739 `late-*` | EQ |
| watch app installed on the watch directly, `listapps` | pair739 `install-watch-directly-*`, `listapps-watch-*`; pair675 `install-lab` | EQ |
| IOSLab control: install, launch, uninstall | pair739 `control-*` | EQ |
| IOSLab control still running 3 s later (terminate 0) | pair739 `control-terminate`: under dxrun IOSLab traps about 20 s after launch with "backboardd isn't running", so terminate sometimes finds nothing (exit 3: 1 in 3 lane runs, 1 in 4 repeats) | **open, 10.INIX-770** |
| launch of the pair's iPhone app (SwiftUI), alive 3 s, terminate | pair739 `launch-phone-*`: under dxrun CompanionPhone traps at launch (signal 5, "backboardd isn't running ... invalid destination port"), FBSOpenApplicationServiceErrorDomain 3 | **open, 10.INIX-770** (carried by 179) |
| watch app launch, alive 3 s, terminate | none (706) | dropped |
| WatchConnectivity traffic: `sendMessage`, `updateApplicationContext`, `transferUserInfo`, `transferFile`, `wc_summary`, `wcd` log | none | dropped |
| 435 `--order-test` (queued transfers, receiver started late) | none | dropped |
| 178/435 Xcode-built control pair (`xcode_pair.py`): the control for the traffic | none | dropped with the traffic |
| Apple re-sign diagnostics after a failed iPhone launch (`apple_resigned_launch_phone`, `apple_entitled_launch_phone`) | runs only when the iPhone launch fails on the Mac; it did not fail in run 42896850791 | follows the iPhone launch (10.INIX-770) |

Starting backboardd beside an iOS app, as 10.INIX-699 does for tvOS (catalogue `launchDaemons`), was tried once in a probe and
not committed. backboardd aborted on iOS (signal 6, after repeated `com.apple.diagnosticd` look-ups), and IOSLab then failed too.
That is 10.INIX-770's work.

### `codesign-verify-inix-267.yml` (`sim_watchvision.py`, `sim_pair.py`)

| Mac cell | Linux lane | Verdict |
| --- | --- | --- |
| watchOS-only WatchLab: codesign verify, install, `listapps`, container, uninstall | 674 (`wv674`), 690 | EQ |
| WatchLab `simctl launch`, alive 3 s, terminate | none (706) | dropped |
| visionOS VisionLab: install, uninstall, spawn | 674 | EQ |
| visionOS launch, alive, terminate, and the stock Preferences control | no Mac oracle: the VM's SurfBoard crashes | **open, 10.INIX-691 / 485** |
| companion pair step: pairing, install, companion push | 675, pair739 | EQ |
| companion pair step: iPhone app launch | as in 179 | open, 10.INIX-770 (carried by 179) |
| companion pair step: watch app launch and traffic | none | dropped |
| install-side log lines (`log show` of installd/amfid) | none | **open, 10.INIX-725** (narrowed) |

### `runtime-sim.yml`

| Mac cell | Linux lane | Verdict |
| --- | --- | --- |
| `watchos-sim-lifecycle-api`, `watchos27-sim-lifecycle-api` (launch, `--alive 5`) | none (706) | dropped (removed from the default `only`) |
| `watchos-sim-probes`, launch probes (SwiftUI/UIKit probe apps) | none (706) | dropped |
| `watchos-sim-probes`, spawn probes (API results through `simctl spawn`) | none yet: 674 ran Control, UnitTests and SwiftTests, not these probes | **open, new row 10.INIX-771** |
| `wc-order` job (8.INIX-435 activation order) | none | dropped (job removed) |
| watch install-and-launch step (`sim_watchvision.py` WatchLab) | install EQ (674); launch none | dropped (step removed) |
| `xctest_runners` target `watchos` | needs the watch app launch | dropped (default is now `tvos`) |
| `tvos-sim-lifecycle-api`, `tvos27-*` | 673, 699 (19 EQ) | EQ |
| `ios-sim-lifecycle-api`, `ios27-*`, `ios271-*`, `ios27-sim-multiapp-537` | 663 gives install, launch and terminate EQ, but IOSLab traps about 20 s after launch (above), so liveness is not proven | **open, 10.INIX-770** |
| `macos-native-lifecycle-api` (`api` and `lifecycle`); `sign508` MacLab spawn | 678 (`api`), 713 (lifecycle EQ under `DXRUN_TASKTOKENS=1`) | EQ |
| `xctest`: iOS XCUITest runner and bundles (`runner_oracle.sh`, `oracle_run.sh`) | 727 | open, 10.INIX-727 |
| `xctest_runners` `tvos` | 727 (no FrontBoard scene, 699) | open, 10.INIX-727 |
| `xctest_runners` `macos` | 507 | open, 10.INIX-507 |
| `vm-runtime-sim-run` (Linux-built sanitizer, coverage and back-deployment binaries against Xcode builds on the simulators; macOS x86_64 under Rosetta) | none | **open, new row 10.INIX-772** |
| `diag466` (VM audio and network probes) | a diagnostic of the Mac VM's simulators, not a product cell | stays with 10.INIX-485 |

## Files

| File | Change |
| --- | --- |
| `.github/workflows/codesign-verify-inix-178.yml`, `-435.yml` | deleted |
| `.github/workflows/codesign-verify-inix-179.yml` | `--no-watch-launch`; the header names 10.INIX-770 |
| `.github/workflows/codesign-verify-inix-267.yml` | the WatchLab case and the pair step removed |
| `.github/workflows/runtime-sim.yml` | `wc-order`, `wc_order`, the watch install-and-launch steps and the watchOS lifecycle default removed; `xctest_targets` default is `tvos` |
| `scripts/install/sim_pair.py` | `--no-watch-launch` |
| `scripts/darwinuser/pair739.sh`, `oracle739.sh`, `pair739_eq.py` | the lane, the Mac oracle and the comparison (`--self-test`) |
| `scripts/runner/manifest.json` | cells `darwinuser-pair739-selftest`, `darwinuser-pair739-compare` |
| `scripts/ci/no_mac_runners.py` | 178 and 435 removed; the reasons for 179, 267 and runtime-sim rewritten; 6 to 4 entries |
| `examples/install-artefacts/pair-standin.ipa`, `pair-standin-independent.ipa` | the Linux-built pair (sha256 `3cb2bac6…`, `37ed142e…`) |
| `docs/research/artifacts/inix-739/` | `mac-oracle739.txt` (run 42896850791), `linux-pair739.txt` |

## Reproduce

On <ci-node>, with the runtimes of 675 and the codesign root of 723:

```sh
sh scripts/darwinuser/build.sh /var/tmp/inix-739/bin/dxrun && sh scripts/darwinuser/dxtrap/build.sh /var/tmp/inix-739/bin/dxtrap.so
go build -o /var/tmp/inix-739/bin/machbroker ./scripts/darwinuser/machbroker
DXRUN=/var/tmp/inix-739/bin/dxrun DXROOT=/var/tmp/inix-674/root MACHBROKER=/var/tmp/inix-739/bin/machbroker \
INIX_SIMRUNTIME_IOS=/var/tmp/inix-675/rt/ios.simruntime INIX_SIMRUNTIME_WATCHOS=/var/tmp/inix-675/rt/watchos.simruntime \
CS_DXROOT=/var/tmp/inix-723/troot CS_DXTRAP=/var/tmp/inix-739/bin/dxtrap.so CS_QEMU=<toolchains>/qemu-11.1.3-inix/bin/qemu-aarch64 \
  systemd-run --user --scope -p IOWeight=10 timeout 7000 bash scripts/darwinuser/pair739.sh > linux-pair739.txt
python3 -I scripts/darwinuser/pair739_eq.py docs/research/artifacts/inix-739/mac-oracle739.txt linux-pair739.txt
```

On the Mac: `gh workflow run xctest-oracle.yml -f ref=<branch> -f script=scripts/darwinuser/oracle739.sh -f runner=xcode27`.

## Safety

No Apple binary was disassembled, decompiled or byte-patched. Apple's `simctl` and `codesign` ran unchanged on the Mac, and Apple's
`codesign` and the simulator runtimes ran unchanged under dxrun. Only their output was compared.
