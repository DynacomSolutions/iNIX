# iOS simulator runtime and XCTest on Linux (4.INIX-597)

Goal: run the iOS 27.0 simulator runtime and XCTest on Linux with no Mac, on top of `dxrun` (`inix-596-darwin-userland.md`).

## Status

No Mac and no Apple hardware were used. Evidence is in `docs/research/artifacts/inix-597/`.

| gate | result |
|---|---|
| 1. actool for tvOS, watchOS and visionOS | Met: see "actool for tvOS, watchOS and visionOS" (`results-actool.txt`). No simulator is involved: on the Mac these platforms compile through the same `AssetCatalogAgent-AssetRuntime` as iOS and macOS, and the assertion came from files missing from the root. |
| 2. A trivial iOS 27 simulator process launches and logs | Met for stdout and stderr: a C `hello` and a Foundation program built with the iPhoneSimulator SDK run on the runtime's `dyld_sim` and cache, and print. `NSLog` and `os_log` print nothing; see "Gaps". |
| 3. XCTest logic tests in the iOS 27 simulator runtime | Met: `UnitTests`, `SwiftTests` and `UITests` of `examples/xctest-oracle/bundles.tar.gz` give the same output lines as `simctl spawn xctest` on the Mac (`results-xctest.txt`). A negative control fails as it should. |

**What this is not.** The simulator is not booted: no `launchd_sim`, no `CoreSimulatorService`, no `testmanagerd`, no `logd`, no bootstrap port. The program starts the way `simctl spawn` starts it, but no system service is there to answer. A logic test needs none of them. The Mach IPC broker of the INIX-596 plan was not needed for this gate, and is still needed for hosted tests and for anything that looks up a service.

## actool for tvOS, watchOS and visionOS

INIX-596 left these three platforms asserting in `-[IBPlatformToolDVTTaskExecutionContext launchAndConnectToToolWithLaunchContext:...]`, and the plan assumed they need the simulator. They do not. The Mac's process trace (`inix-528/oracle-xcode27/trace/ps-unique.txt`) shows `AssetCatalogAgent-AssetRuntime` for `appletvos`, `watchos` and `xros`, as for `iphoneos` and `macosx`. `+[IBICLARToolCARCompiler catalogToolForPlatformWithIdentifier:...]` describes the tool from the platform and launches that agent, and the agent loads the platform's own image frameworks from `Platforms/<P>.platform/System/AssetRuntime`. The root had that tree only for macOS and iOS. Two things were missing:

- `Platforms/{AppleTVOS,WatchOS,XROS}.platform/System/AssetRuntime` (ColorSync, CoreGraphics, CoreImage, ImageIO, CoreUI and the rest, 720, 156 and 127 files). Without it, ibtoold crashed in CoreFoundation for tvOS.
- `Platforms/{WatchOS,WatchSimulator,XROS}.platform/Developer/Library/Xcode/PrivatePlugIns`. Without `IDEInterfaceBuilderWatchKitIntegration`, the tool description for watchOS has no target runtime and DVT asserts (`+[IBPlatformToolDescription descriptionForTargetRuntime:role:deviceTypeDescription:]` from `catalogToolForPlatformWithIdentifier`). ibtoold's own message went to its stderr, which actool does not pass on; dxrun now copies stderr writes into the trace log when `DXRUN_TRACE` and `DXRUN_LOG` are set.

`root/data.txt` now fetches both. `actool_batch.py` runs the 14 probe catalogues of `inix-528/oracle-xcode27/probe/actool` for each platform (42 runs; the Mac ran the `v-`, `w-` and `x-` catalogues for iOS and macOS only, and the `y-` catalogues hold TextureConverter output that is not committed). Only the catalogues' `Contents.json` files are committed, so it puts the images back as `texture_probe_mac.sh` did, from `texture_fixtures.py` and the committed `half.png`. The car is compared block by block (`oracle_eq.py car`), the partial plist and the log byte for byte. The log comparison drops the agent's `IOMainPort failed` lines, which have no Mac counterpart; the car's `IR-120(sw)` string has the same cause (no Metal device, INIX-598).

iOS and macOS still pass with these changes: 78 of 78 equal (`results-actool-regression.txt`), 4 of them on the second run, which the batch labels. Under qemu-user a run now and then stops early, as INIX-596 also saw.

## How a simulator process starts

An iOS simulator process is a macOS process, as the INIX-596 plan says. What was found on the way:

- **The host dyld hands over early.** The macOS dyld sees the platform of the main program, loads `$DYLD_ROOT_PATH/usr/lib/dyld_sim` and jumps to it. It does this before it would load a shared cache: `ProcessConfig::DyldCache` skips `getDyldCache()` for a simulator platform, and halts with "dyld private shared cache could not be found" when `DYLD_SHARED_REGION=private` is set. dxrun therefore leaves that variable out when `DYLD_ROOT_PATH` is set.
- **`F_ADDFILESIGS_FOR_DYLD_SIM` (fcntl 83)** must report full coverage, as `F_ADDFILESIGS_RETURN` does. The host dyld checks it ("dyld_sim code signature does not cover all of dyld_sim").
- **The runtime's cache** is `System/Library/Caches/com.apple.dyld/dyld_sim_shared_cache_arm64` and `.01` (3.8 GB, 1826 images). `dyld_sim` maps it itself. `mkroot.py simpatch` finds only 1 `svc` and 1 `mrs` in it, because the kernel interface lives elsewhere.
- **Three libraries come from macOS.** The cache's `libsystem_sim_kernel_host`, `libsystem_sim_platform_host` and `libsystem_sim_pthread_host` link `/usr/lib/system/libsystem_kernel.dylib`, `libsystem_platform.dylib` and `libsystem_pthread.dylib`, loaded from the host. `mach_o::Header::loadableIntoProcess` lets exactly these into a simulator process. They are real files on the macOS system volume, although every other system library lives only in the cache. They are the ones that hold the `svc` instructions, and dxrun patches them when they are mapped.
- **XCTest** comes from Xcode, not from the runtime: `Platforms/iPhoneSimulator.platform/Developer/Library/Frameworks/XCTest.framework` and `Library/Xcode/Agents/xctest`, found through `DYLD_FRAMEWORK_PATH` and `DYLD_LIBRARY_PATH` as `scripts/xctest/oracle_run.sh` does on the Mac.

## XCTest results

`scripts/darwinuser/xctest_oracle.py` runs each bundle and compares the output with the `simctl spawn xctest` section of `inix-386-oracle27-run1.txt` (Xcode 27.0, iOS 27.0 runtime, on a Mac). Dates, durations and the build's source path are masked; nothing else is.

The bundles are the Linux-built ones, unchanged. The negative control (`scripts/darwinuser/fixtures/Control.m`) has three tests: one passes, one fails on purpose, and one reads the runtime. It exits 1 with "Executed 3 tests, with 1 failure" and reports `Version 27.0 (Build 24A434)`, `libobjc` from the runtime root, and `UIDevice` `iOS 27.0 iPhone`.

## Gaps

- **`NSLog` and `os_log`.** In the simulator process both return without any write, with `OS_ACTIVITY_DT_MODE`, `CFLOG_FORCE_STDERR`, `OS_ACTIVITY_MODE=debug` or a terminal on stderr. Each call reads the program's own Mach-O header and asks for its entitlements (`csops` 7, through `libsystem_sim_kernel`), then gives up. Why it gives up was not established. On a Mac the simulator's `logd_sim`, started by `launchd_sim`, receives these messages; neither runs here. This needs the broker and `launchd_sim` of the INIX-596 plan (steps 3 and 4).
- **A booted simulator.** No `launchd_sim`, `CoreSimulatorService`, `testmanagerd` or bootstrap port: hosted-app and UI tests, and anything that looks up a service, remain for the broker (plan steps 3, 4 and 6). The broker (step 3) is in `inix-622-simulator-services.md`.

## Licences

The table of `inix-596-darwin-userland.md` applies. The runtime is read from the public Cirrus image at run time and nothing Apple-made is committed. Running it on non-Apple hardware is outside Apple's licence terms; the owner has accepted this risk for the project, as for Metal Wine (4.INIX-288).

## Reproduce

```sh
W=/var/tmp/inix-597; export INIX_PYDEPS=... INIX_LAYER_CACHE=$W/layers ZZ=.../7zz
# the root as in inix-596-darwin-userland.md; fetchroot.sh now also fetches the three host libraries and XCTest
sh scripts/darwinuser/fetchsim.sh $W
sh scripts/darwinuser/build.sh $W/bin/dxrun
tar -C $W/x -xzf examples/xctest-oracle/bundles.tar.gz
python3 -I scripts/darwinuser/xctest_oracle.py $W $W/x $W/x/ctl/Control.xctest
DXRUN=$W/bin/dxrun DXROOT=$W/root python3 -I scripts/darwinuser/actool_batch.py > results-actool.txt
```

`fetchroot.sh` gives the `Data` volume part 6 hours: on <ci-node> it took more than the 2 hours it had before, with other workers reading the same image.
