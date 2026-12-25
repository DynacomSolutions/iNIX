# 10.INIX-673: the tvOS simulator runtime lane on Linux (install, launch, XCTest)

This is the tvOS counterpart of the iOS 27 dxrun lanes: INIX-596 (dxrun), INIX-597 (simulator runtime), INIX-660 to 663 (launchd_sim,
logd_sim, hosted XCTest and the simctl stand-in). The lane runs the tvOS example app (`examples/install-artefacts/TVLab-appletvsimulator.ipa`)
and the XCTest fixtures under dxrun with the tvOS 27.0 (24J360) simulator runtime. It needs no Mac and no Apple login. The work is
black-box: no Apple binary (runtime, CoreSimulator, UIKit, BackBoardServices) is disassembled, decompiled or patched. Addresses are
named from symbol tables only (`simsym.py`).

## Result

Run on Linux x86_64 (dxrun under qemu-aarch64), in a systemd user scope with `IOWeight=10`. The capture is
`docs/research/artifacts/inix-673/linux-tvos673.txt`. `scripts/darwinuser/tvos673_eq.py` compares it with the Mac evidence:

| Step | Mac evidence | Linux |
|---|---|---|
| runtime `tvOS 27.0 (27.0 - 24J360)` | `inix-524-run.txt` | EQ |
| Apple TV 4K device types | `inix-119/oracle/diag/51-simctl.txt` | EQ |
| create, boot, shutdown, delete, uninstall, container after uninstall (exit codes) | `inix-663/oracle-41581646533.txt` | EQ |
| spawn (`simprobe` through `dyld_sim`, exit 7, argv and environment) | as above | EQ |
| install TVLab (exit 0, empty output) | `inix-041-sim-results.json`, case `tvos-sim` | EQ |
| device-signed `appletvos` build refused | `inix-041-sim-results.json`, case `tvos-device-dev` | EQ |
| device directory removed after delete | `inix-663` capture | EQ |
| XCTest: hostless UnitTests (AppleTVSimulator `Agents/xctest`), 15 lines | `inix-524-run.txt`, `--- tvos HOSTLESS` | EQ |
| XCTest: hosted UnitTests (ToolHost, `libXCTestBundleInject`), 15 lines | `inix-524-run.txt`, `--- tvos HOSTED` | EQ |
| Swift Testing: hosted SwiftTests, 16 lines, `arm64-apple-tvos17.0-simulator` | as above | EQ (sorted lines) |
| negative control (`Control.xctest`): exit 1, `Executed 3 tests, with 1 failure`, `UIDevice tvOS 27.0` | expected failure | EQ |
| **launch TVLab** | `uk.co.dynacom.inix.tvoslab: <PID>`, exit 0 | **Refused** (below) |
| terminate TVLab | exit 0 | Refused: follows the refused launch, nothing is running |

Two manifest cells run this offline in CI: `darwinuser-tvos673-compare` (the capture against the Mac evidence) and
`darwinuser-tvos673-selftest` (the comparer on one passing and three failing synthetic captures).

## Pieces

| Piece | What it does |
|---|---|
| `scripts/darwinuser/tvos673.sh` | The lane. It builds the tvOS-simulator fixtures with clang and lld (`arm64-apple-tvos18.0-simulator`), then runs each step with stdout, stderr and the exit code kept apart, each bounded by `timeout`. |
| `scripts/darwinuser/tvos_oracle.py` | The XCTest step: the bundles from `bundles-tvwatch.tar.gz` (INIX-524), hostless through `Agents/xctest`, hosted through ToolHost and the inject library under the broker, compared with the Mac's output. |
| `scripts/darwinuser/tvos673_eq.py` | Compares a capture with the Mac evidence; `--self-test` checks it. |
| `scripts/darwinuser/coresim_catalogue_tvos.json` | The tvOS runtime record and seven Apple TV device types, from the Mac's `simctl list`. |
| `scripts/darwinuser/simctl.py` | `INIX_CORESIM_CATALOGUE` picks the catalogue; the catalogue's `platformDir` and `simPlatform` pick the device platform and the Mach-O platform an install accepts. iOS keeps its defaults. |
| `scripts/darwinuser/simrun.sh` | `SIM_VERSION`, `SIM_BUILD`, `SIM_PRODUCT_CLASS`, `SIM_DEVICE_NAME`, `SIM_MODEL` override the iOS defaults of the simulator environment. |
| `scripts/darwinuser/root/data.txt` | The AppleTVSimulator platform's XCTest frameworks, private frameworks, `usr/lib` and `Agents`, read from the Cirrus image's Data volume. |
| `scripts/darwinuser/fixtures/Control.m` | Expects `systemName` `tvOS` when built for tvOS. |

The runtime is the Apple TV simulator asset on the public Cirrus Xcode 27 image's Data volume, unpacked by
`scripts/darwinuser/fetchsim.sh` (INIX-597) with asset `com_apple_MobileAsset_appleTVOSSimulatorRuntime/f6a3a9321156c52c0d245f50953d9867b2b139ab.asset`
and dmg `043-16887-522.dmg`. Its step that rewrites the shared cache reported 0 rewrites for this cache.

## Refused: UIKit app launch

`simctl launch` starts TVLab under dxrun and the process stops with a breakpoint trap (`brk`, signal 5) before it reaches its run loop.
The Mac prints the PID and exits 0. `simsym.py` names the frames from the launch log
(`docs/research/artifacts/inix-673/launch-trap-simsym.txt`):

```
BackBoardServices`_BKSDisplayServicesStart+0x1b0
UIKitCore`__UIApplicationMainPreparations+0x150
UIKitCore`_UIApplicationMain+0x68
SwiftUI runApp -> App.main
```

This is the refusal that 10.INIX-662 found for iOS UIKit hosts (`inix-662-hosted-xctest.md`, "Refused"): `UIApplicationMain` cannot
reach backboardd's display services, which need IOKit and IOSurface (plan step 6, 4.INIX-598, 10.INIX-663). The tvOS runtime takes the
same path. XCUITest bundles (runtime-sim.yml `xctest_targets` `tvos`, INIX-495) need a running UIKit app and are refused for the same
reason.

## Mac jobs: none deleted

The task's rule is to delete a Mac job only once its Linux replacement is shown in CI. Install and XCTest are shown; app launch is not.
So:

| Workflow | tvOS part | Kept because |
|---|---|---|
| `install-sim.yml` | `sim_install.py` install **and launch** of TVLab | launch is refused |
| `codesign-verify-inix-263.yml` | Apple TV simulator install and launch | launch is refused |
| `runtime-sim.yml` | cells `tvos-sim-lifecycle-api` and `tvos27-sim-lifecycle-api` (launch with `--alive 5`) and the tvOS XCUITest runner (INIX-495) | launch and UI tests are refused |
| `xctest-oracle.yml` | no tvOS-only job; it carries watchOS and macOS XCTest and the Catalyst launch | other lanes |

`RETAINED` in `scripts/ci/no_mac_runners.py` keeps all four; the reasons for `install-sim.yml` and `codesign-verify-inix-263.yml` now
name the launch refusal instead of "Linux runtime is iOS only". When UIKit app launch works under dxrun (backboardd display services),
`tvos673_eq.py` loses its two `REFUSED` entries and these jobs can go.

10.INIX-699 (`inix-699-tvos-uikit-launch.md`) did that: `simctl.py launch` runs the runtime's backboardd beside the app, the launch, alive
and terminate steps equal the Mac, and `install-sim.yml` and `codesign-verify-inix-263.yml` are removed.

## Reproduce

```
INIX_SIMRUNTIME=<tvOS 27.0.simruntime, by a symlink without spaces> \
SDK=<AppleTVSimulator27.0.sdk> DXRUN=<dxrun> DXROOT=<root with root/data.txt applied> MACHBROKER=<broker, optional> \
STEP_SECONDS=3000 systemd-run --user --scope -p IOWeight=10 timeout 7200 scripts/darwinuser/tvos673.sh > ours.txt
python3 -I scripts/darwinuser/tvos673_eq.py ours.txt
```

`INIX_SIMRUNTIME` must not contain spaces because `simrun.sh` word-splits `SIM_EXTRA_ENV`. Reading `root/data.txt` with `sysvol.py many`
needs `SYSVOL_NAME=Data` and `INIX_LIBLZFSE`.
