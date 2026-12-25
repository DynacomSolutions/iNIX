# 10.INIX-674: the watchOS and visionOS simulator runtime lane on Linux (install, launch, XCTest)

This is the watchOS and visionOS counterpart of the tvOS lane (10.INIX-673, `inix-673-tvos-runtime.md`) and the iOS 27 dxrun lanes
(INIX-596, 597, 660 to 663). One script, `scripts/darwinuser/wv674.sh`, runs the same steps on the Mac (`xcrun simctl`) and on Linux
(`simctl.py` under dxrun). The steps cover watchOS 27.0 and visionOS 27.0 with their example apps (`WatchLab-watchsimulator.ipa`,
`VisionLab-xrsimulator.ipa`), a command-line probe app and the XCTest fixtures. `scripts/darwinuser/wv674_eq.py` compares the two
captures step by step. The Linux side needs no Mac and no Apple login.

The work is black-box. No Apple binary (runtime, CoreSimulator, SwiftUI, RealityKit, the shared cache) is disassembled, decompiled or
patched. Addresses are named from symbol tables only (`simsym.py`). Unlike the earlier lanes, this lane does not use `fetchsim.sh`'s
shared-cache rewrite (`mkroot.py simpatch`): the runtimes are fetched with `FETCHSIM_NO_PATCH=1`, so the cache file stays exactly as
Apple ships it (see "The shared cache as Apple ships it").

## Result

The Mac oracle is workflow `xctest-oracle.yml` run 41918693372 (runner xcode27, Xcode 27.0, `scripts/darwinuser/oracle674.sh`), kept as
`docs/research/artifacts/inix-674/mac-oracle674.txt`. The Linux runs ran on x86_64 (dxrun under qemu-aarch64), in a systemd user scope
with `IOWeight=10`. Their captures are `linux-watchos.txt` and `linux-xros.txt` in the same directory.

### watchOS 27.0 (Apple Watch Series 11 46mm)

`python3 -I scripts/darwinuser/wv674_eq.py watchos mac-oracle674.txt linux-watchos.txt` gives `watchos: ok`:

| Step | Mac | Linux |
|---|---|---|
| list runtimes, list device types (five Apple Watch types) | output | EQ |
| create, boot, bootstatus, list devices (shutdown and booted) | output and exit codes | EQ |
| spawn (`simprobe` through `dyld_sim`: argv and environment, `SIMULATOR_MODEL_IDENTIFIER=Watch7,18`, `SIMULATOR_PRODUCT_CLASS=N227b`) | exit 7 | EQ |
| install WatchLab, its data container, `listapps` entry | exit 0 | EQ |
| install, uninstall the probe app; uninstall WatchLab; container after uninstall | exit codes | EQ |
| launch the probe (`--console-pty`): argv and the device identity the app sees | probe lines, exit 3 | lines EQ; exit refused (below) |
| **launch WatchLab** (SwiftUI) | `<PID>`, exit 0 | **Refused** (below) |
| WatchLab alive, terminate | 1, exit 0 | Refused: follow the refused launch |
| XCTest: `Control.xctest` negative control, `WKInterfaceDevice` `watchOS 27.0` | `Executed 3 tests, with 1 failure`, exit 1 | EQ |
| XCTest: UnitTests (Linux-built, `bundles-tvwatch.tar.gz`) through `Agents/xctest` | `Executed 3 tests, with 0 failures` | EQ |
| Swift Testing: SwiftTests (Linux-built), sorted lines | 2 tests passed | EQ |
| shutdown, delete, device directory after delete | exit codes | EQ |

### visionOS 27.0 (Apple Vision Pro)

`python3 -I scripts/darwinuser/wv674_eq.py xros mac-oracle674.txt linux-xros.txt` gives `xros: ok`:

| Step | Mac | Linux |
|---|---|---|
| list runtimes, list device types (two Apple Vision Pro types) | output | EQ |
| create, boot, bootstatus, list devices | output and exit codes | EQ |
| spawn (`simprobe` through `dyld_sim`: argv and environment, `SIMULATOR_MODEL_IDENTIFIER=RealityDevice14,1`, `SIMULATOR_PRODUCT_CLASS=N301`) | exit 7 | EQ |
| install VisionLab, its data container, `listapps` entry; install, uninstall the probe; uninstall VisionLab; container after uninstall | exit 0 / exit codes | EQ |
| launch the probe, launch VisionLab, terminate | SurfBoard crashes, exit 5 (terminate 64) | **Refused: no oracle** (below) |
| XCTest: `Control.xctest` negative control, `UIDevice` `visionOS 27.0` | `Executed 3 tests, with 1 failure`, exit 1 | EQ |
| shutdown, delete, device directory after delete | exit codes | EQ |

## Pieces

| Piece | What it does |
|---|---|
| `scripts/darwinuser/wv674.sh` | The lane, `wv674.sh watchos` or `wv674.sh xros`. It builds the probe app and `Control.xctest` with clang (`xcrun clang` on the Mac; clang and lld with `--target arm64-apple-watchos10.0-simulator` or `arm64-apple-xros2.0-simulator` on Linux) and runs each step with stdout, stderr and the exit code kept apart. Every step is bounded (`perl alarm` on the Mac, `timeout` on Linux). |
| `scripts/darwinuser/oracle674.sh` | The Mac side: `wv674.sh` for both platforms in one run of `xctest-oracle.yml`. |
| `scripts/darwinuser/wv674_eq.py` | Compares a Linux capture with the Mac capture. It masks UUIDs, PIDs, times, the host directories of the device set and runtime root, launchd socket names and `XPC_FLAGS` (as `coresim_eq.py` does, 10.INIX-663). `--self-test` checks that a wrong exit code, a wrong XCTest summary and a missing step are caught and that a refused step is not counted. |
| `scripts/darwinuser/coresim_catalogue_watchos.json`, `coresim_catalogue_xros.json` | The runtime records and device types from the Mac's `simctl list` (run 41917766976), with each device's product class, screen and model identifier. |
| `scripts/darwinuser/simctl.py` | `SIMULATOR_MODEL_IDENTIFIER` comes from the device type; a catalogue with `extendedDisplay: false` leaves out the two external-display variables, which neither the Watch nor the Vision Pro simulator sets. It also carries 673's `INIX_CORESIM_CATALOGUE`, `platformDir` and `simPlatform`. |
| `scripts/darwinuser/root/data.txt` | The WatchSimulator and XRSimulator platforms' XCTest frameworks, private frameworks, `usr/lib` and `Agents`, read from the Cirrus image's Data volume. |
| `scripts/darwinuser/fixtures/Control.m` | Expects `systemName` `watchOS` (from `WKInterfaceDevice`) or `visionOS`. |
| `scripts/darwinuser/fetchsim.sh` | `FETCHSIM_NO_PATCH=1` leaves the shared cache file as Apple ships it. |

The runtimes are the simulator assets on the public Cirrus Xcode 27 image's Data volume, unpacked by `fetchsim.sh` without reassembling a
disk image:

| Platform | Asset | dmg |
|---|---|---|
| watchOS 27.0 | `com_apple_MobileAsset_watchOSSimulatorRuntime/3f39f470a745ea5cc62fc1967054b0dcf8fb0875.asset` | `043-15869-561.dmg` |
| visionOS 27.0 | `com_apple_MobileAsset_xrOSSimulatorRuntime/870e651c5b56773428623ecc15e770d0886a390b.asset` | `043-16907-552.dmg` |

Three manifest cells run the comparison offline in CI: `darwinuser-wv674-selftest`, `darwinuser-wv674-watchos-compare` and
`darwinuser-wv674-xros-compare`.

## The shared cache as Apple ships it

`fetchsim.sh` normally rewrites a few instructions in the simulator's shared cache file (`mkroot.py simpatch`). That is a byte patch of
an Apple binary, which this task does not allow. So both runtimes were fetched with `FETCHSIM_NO_PATCH=1`. `dyld_sim`, the probe app and
`Agents/xctest` with the XCTest frameworks all run under dxrun on the cache exactly as shipped. That covers spawn, the probe launch and
every XCTest step above. A dxrun-side rewrite in memory was tried and dropped: dxrun refused one of the cache's pointer-authenticated
loads (`cannot rewrite LDRA`), and the unpatched cache was enough for everything except the refused SwiftUI launch.

## Refused

### SwiftUI app launch (watchOS WatchLab)

Update (10.INIX-690, `inix-690-watchos-swiftui-launch.md`): dxrun now supplies the thread pointer for this lookup, and the probe
launch's exit code matches. WatchLab then stops in WatchKit, which finds no LaunchServices record of the app.

`simctl launch` starts WatchLab under dxrun. Unlike tvOS (10.INIX-673), it gets past `UIApplicationMain`'s display services, but it
then stops with signal 11 in its first SwiftUI update. `simsym.py` names the frames from the launch log
(`docs/research/artifacts/inix-674/launch-segv-simsym.txt`):

```
libdyld.dylib`__tlv_get_addr+0xc          fault address 0x810
SwiftUICore`__MovableLockLock+0x24
SwiftUICore`SwiftUI.UpdateGroup.begin()
SwiftUICore`SwiftUI.UpdateGroup.dispatchImmediately(...)
SwiftUI`SwiftUI.runApp
SwiftUI`SwiftUI.App.main()
```

`__tlv_get_addr` is dyld's thread-local variable lookup. The probe and the XCTest runs never read a thread-local variable from a
cache library, so they pass. This lane does not use the on-disk cache rewrite that earlier lanes depended on, so the lookup is refused
here rather than worked around. A fix belongs in dxrun, which would have to handle the cache's thread-local accesses in memory, not by
changing Apple's file. WatchLab alive and terminate follow the refused launch.

### The probe launch's exit code (watchOS)

The Mac's FrontBoard reports `FBSOpenApplicationServiceErrorDomain` code 3 ("did launch, but has since exited or crashed") when an app
exits before its launch finishes. The probe exits at once, so the Mac prints its lines and exits 3. `simctl.py` has no FrontBoard and
exits 0. The lines (argv and the device identity the app sees) are compared and equal; only the exit code is refused.

### visionOS app launch: no oracle

On the Mac VM every visionOS launch fails before the app runs: `FBSOpenApplicationServiceErrorDomain` code 5, "The system shell
(SurfBoard) probably crashed" (exit 5, terminate 64). This is the known VM limit of 10.INIX-485 (`inix-435-vm-simulator-limits.md`). On
Linux the probe prints its lines and VisionLab starts: `simctl.py` still holds it as running at terminate, after its 20 s settle window.
With no Mac result to compare, this is recorded and not claimed as a match. The lane's liveness check (`spawn launchctl list`) needs
launchd_sim on Linux (10.INIX-660, as for IOSLab in `inix-663-coresimulator.md`), so its 0 says nothing about either side.

### visionOS unit tests

Update (10.INIX-695, `inix-695-vision-unit-tests.md`): `bundles-xr.tar.gz` adds the visionOS UnitTests and SwiftTests. Both run under
dxrun and equal the Mac (run 42062326186), and the matrix records visionOS `test` as demonstrated for logic tests.

Only the negative control runs on visionOS. `bundles-tvwatch.tar.gz` has no visionOS UnitTests or SwiftTests bundle, so the matrix
records visionOS `test` as partial (owner 10.INIX-674).

### Not in this lane

- The companion pair (`scripts/install/sim_pair.py`: an iPhone simulator paired with a Watch simulator, with WatchConnectivity). There is
  no Linux pairing service.
- XCUITest on watchOS and visionOS: it needs a running UI app, and that launch is refused.
- Devices: simulators only.

## Mac jobs: none deleted

A Mac job is deleted only once its Linux replacement is shown in CI. The jobs this lane was meant to replace each still do something the
lane refuses. `RETAINED` in `scripts/ci/no_mac_runners.py` (open PR #743) is not edited here:

| Workflow | watchOS / visionOS part | Kept because |
|---|---|---|
| `runtime-sim.yml` | cells `watchos-sim-lifecycle-api`, `watchos27-sim-lifecycle-api` and `watchos-sim-probes`, the watchOS XCUITest runner (INIX-495), the WatchConnectivity order (`wc-order`) and the watch install-and-launch step | they launch the watch app, run UI tests or pair it; all three are refused |
| `codesign-verify-inix-267.yml` | `sim_watchvision.py` install **and launch** of WatchLab and VisionLab; `sim_pair.py` companion pair | install is shown on Linux; launch and the pair are not |
| `xctest-oracle.yml` | watchOS XCTest and the oracle for this lane | watchOS XCTest is now shown on Linux; the workflow is still the Mac oracle (`oracle674.sh`) and carries macOS XCTest and the Catalyst launch |

When dxrun can run SwiftUI's thread-local lookups on the unpatched cache, `wv674_eq.py` loses its watchOS `REFUSED` entries for the
launch. At that point the watchOS parts of `runtime-sim.yml` and `codesign-verify-inix-267.yml` are down to the pair.

## Reproduce

```
# the runtime, cache unpatched (Cirrus image's Data volume; needs INIX_PYDEPS, INIX_LAYER_CACHE, INIX_LIBLZFSE, ZZ)
SYSVOL_NAME=Data FETCHSIM_NO_PATCH=1 systemd-run --user --scope -p IOWeight=10 timeout 7200 \
  sh scripts/darwinuser/fetchsim.sh WORK <asset> <dmg>
ln -s "WORK/sim/Library/Developer/CoreSimulator/Profiles/Runtimes/watchOS 27.0.simruntime" RT/watchos.simruntime
# the lane
INIX_SIMRUNTIME=RT/watchos.simruntime DXRUN=<dxrun> DXROOT=<root with root/data.txt applied> MACHBROKER=<broker> \
  systemd-run --user --scope -p IOWeight=10 timeout 10800 bash scripts/darwinuser/wv674.sh watchos > linux-watchos.txt
python3 -I scripts/darwinuser/wv674_eq.py watchos docs/research/artifacts/inix-674/mac-oracle674.txt linux-watchos.txt
```

For visionOS, use `xros` and `xrOS 27.0.simruntime`. `INIX_SIMRUNTIME` must not contain spaces. On the Mac, the oracle is
`scripts/darwinuser/oracle674.sh` on the xcode27 runner (`xctest-oracle.yml`).
