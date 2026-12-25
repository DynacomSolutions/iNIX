# Hosted XCTest bundle on Linux, compared with the Mac (10.INIX-662)

Follow-up to 10.INIX-622 (`inix-622-simulator-services.md`, plan item "testmanagerd and a hosted XCTest bundle compared with the Mac oracle"). Logic tests already match the Mac (4.INIX-597, `xctest_oracle.py`); this row is about a bundle that runs inside a host app, loaded by `libXCTestBundleInject.dylib`.

Method: black-box only. The Mac side is two runs of `xctest-oracle.yml` (runner xcode27, Xcode 27.0 27A266a, iOS 27.0 24A434 runtime, macOS 26.5): run 41582110305 (`oracle-run1.txt`) and run 41585067216 (`oracle-run2.txt`), both from `scripts/darwinuser/oracle662.sh` (the second version is the one committed). The Linux side is dxrun and machbroker with `DXRUN_TRACE`. Only Apple's tools (xcodebuild, simctl, launchctl, lsof, log) were run on the Mac, and on both sides only the repository's own binaries were added. Nothing was disassembled, decompiled or patched. The one new view of Apple's code is the Objective-C runtime's own reflection (`class_copyPropertyList` of `XCTestConfiguration`), which is a public API. Evidence is in `docs/research/artifacts/inix-662/`.

## Result

| item | result |
|---|---|
| Hosted XCTest bundle (`UnitTests.xctest`, XCTest) under dxrun and machbroker | Equal to the Mac: line for line with the same host, bundle and configuration on the Mac (`simctl spawn`), and with the test-result lines of Apple's chain (xcodebuild, the UIKit host UIProbe and testmanagerd). Dates and durations masked, nothing else. |
| Hosted Swift Testing bundle (`SwiftTests.xctest`) | Equal to the Mac in the same way. Against xcodebuild the lines are equal as a set: under xcodebuild Swift Testing runs the tests in parallel, so their order differs from run to run on the Mac as well. |
| Negative control | Without the launch notification no test runs, on the Mac and on Linux. |
| `XCTestConfiguration` | Its 65 declared properties and their type encodings are the same under dxrun as on the Mac (`XCCONFIG PROPS`). A configuration written by `xcconfig` on the Mac drives both the UIKit host and ToolHost there (`UIPROBE LAUNCH`, `TOOLHOST LAUNCH`). |
| Apple's testmanagerd under dxrun | Refused for this row (below). The hosted run does not need it: on the Mac too it runs equal with testmanagerd booted out (`NO TESTMANAGERD`). |
| UIKit host apps (`UIApplicationMain`) under dxrun | Refused (below): backboardd display services, plan step 6. |

`python3 -I scripts/darwinuser/hosted_oracle.py WORK` runs the comparison; its output is `hosted-oracle.txt`.

## How a hosted bundle is started

On the Mac, xcodebuild with an `IsAppHostedTestBundle` xctestrun starts the host (`oracle-run2.txt`, `HOST ENVIRONMENT`) with:

- `DYLD_INSERT_LIBRARIES` = `libXCTestBundleInject.dylib` (listed twice; xcodebuild appends the xctestrun's value to its own), `XCTestBundleInjectPath` the same;
- `XCTestBundlePath=PlugIns/UnitTests.xctest`, `XCInjectBundleInto=unused`;
- `XCTestConfigurationFilePath=` (empty) and `XCTestSessionIdentifier=<UUID>`;
- `TESTMANAGERD_SIM_SOCK` and `TESTMANAGERD_REMOTE_AUTOMATION_SIM_SOCK`, the two sockets of testmanagerd's launchd job;
- `XPC_SERVICE_NAME=UIKitApplication:<bundle id>[...]`, so FrontBoard launched it.

No `.xctestconfiguration` file exists anywhere on the Mac during the run (the first oracle searched the device, `/private/var/folders` and `TMPDIR` every 0.3 s and found none). With an empty file path the configuration comes from testmanagerd. The unified log shows the order: xcodebuild connects to testmanagerd over `com.apple.testmanagerd.unix-domain.socket` ("IDE connected over socket"), initiates a harness session for the session identifier and a control session; the host checks in on the Mach service `com.apple.testmanagerd` ("Received new test session connection from process with PID ..."), receives its configuration, runs and reports the results back over the same session, which xcodebuild writes to the result bundle.

When `XCTestConfigurationFilePath` names an archived `XCTestConfiguration` with `reportResultsToIDE` off, the same inject library reads it and runs the bundle with no session at all. The second oracle shows this is a complete path on the Mac: `simctl spawn` and `simctl launch` of ToolHost, `simctl launch` of the UIKit host, and ToolHost again after `launchctl bootout system/com.apple.testmanagerd` all print the same test output as the xcodebuild run. That is the path dxrun takes.

The run starts when the host has finished launching. A host that never posts `UIApplicationDidFinishLaunchingNotification` loads XCTest and the bundle and then waits: on the Mac (`TOOLHOST SPAWN ... NO LAUNCH NOTE`, killed by the alarm after 30 s) as under dxrun.

## The pieces

- `scripts/darwinuser/fixtures/toolhost.m`: ToolHost, a Foundation-only host. It runs the main run loop and, once it turns, posts `UIApplicationDidFinishLaunchingNotification` by name (UIKit is not linked). `TOOLHOST_NO_LAUNCH_NOTE=1` leaves the post out (the negative control). The test bundles do not link against their host (no bundle loader), so any host can carry them. Under xcodebuild on the Mac ToolHost is also accepted as the host of Apple's chain (`XCODEBUILD ToolHost ...`).
- `scripts/darwinuser/fixtures/xcconfig.m`: `xcconfig props | make OUT BUNDLE [MODULE] | dump FILE`. It loads XCTest by leaf name (`DYLD_FRAMEWORK_PATH` chooses it), finds `XCTestConfiguration` with `NSClassFromString`, sets `testBundleURL`, `reportResultsToIDE=NO`, `sessionIdentifier` and `productModuleName` by key-value coding, and archives it with `NSKeyedArchiver`. Everything else keeps XCTest's defaults (`XCCONFIG DUMP` lists them as the Mac reads them).
- `scripts/darwinuser/mkhost662.sh SDK`: builds both with clang and lld on Linux and packs `examples/xctest-oracle/toolhost.tar.gz` (ToolHost.app with `UnitTests.xctest` and `SwiftTests.xctest` from `bundles-avail.tar.gz`, and `xcconfig`). The Mac oracle signs them ad hoc and runs the same files.
- `scripts/darwinuser/hosted_oracle.py`: unpacks the tarball, writes a configuration per bundle with `xcconfig` under dxrun, and runs ToolHost through `broker.sh` and `simrun.sh` with the inject library and the configuration, then compares.
- `scripts/darwinuser/oracle662.sh`: the Mac oracle.
- `scripts/darwinuser/simsym.py`: names an address in the simulator's shared cache from a dxrun backtrace, by the images' symbol tables (`LC_SYMTAB`, the cache map) only. It is how the UIKit trap below was named.

## Refused

### Apple's testmanagerd under dxrun

Not done in this row, for three reasons, each enough on its own:

1. There is nothing on Linux to talk to it. testmanagerd serves an IDE: the harness and control sessions in the log come from xcodebuild over the unix-domain socket, in Apple's private DTX message protocol, and the results go back the same way. Linux has no xcodebuild. A stand-in IDE would mean re-implementing that protocol, which is not documented in any public header or open-source Apple project; learning it from captures alone is a project of its own, and without it testmanagerd would only be a daemon that nothing uses. The configuration-file path gives the same test output without it, as the Mac shows.
2. The runtime root used here is incomplete for it. testmanagerd maps `DTXConnectionServices`, `DVTInstrumentsFoundation`, `AutomationMode`, `SimulatorServices` and `Recap` from the runtime root as files, not from the shared cache (`TESTMANAGERD` section, lsof). On the Mac `System/Library/PrivateFrameworks/DTXConnectionServices.framework` holds a 302,480-byte binary and `_CodeSignature`; in the root unpacked by `fetchsim.sh` (7zz) it holds only `Info.plist`, and the other four binaries are missing as well. Under dxrun testmanagerd stops in dyld: "Library not loaded: /System/Library/PrivateFrameworks/DTXConnectionServices.framework/DTXConnectionServices" (`testmanagerd-dyld.txt`). The runtime's disk image is no longer cached here; unpacking it again is heavy disk work and a fix to `fetchsim.sh`, outside this row. Follow-up: find why 7zz leaves these files out (they are framework binaries outside the cache, so the shared-cache path never needed them).
3. Its job needs a launchd_sim domain: Mach services `com.apple.testmanagerd`, `.control` and `com.apple.dt.xctestd.target`, and two sockets launchd creates and passes in the environment (`launchctl print`). 10.INIX-660 (PR #691, merged) brought launchd_sim up under machbroker with one service check-in; booting testmanagerd's job in it is the next step of that work, not of this one.

None of this blocks the row's goal: the hosted bundle's results are equal without testmanagerd, as they are on the Mac when it is booted out.

### UIKit host apps

UIProbe (`UIApplicationMain`, UIScene) under dxrun stops with a breakpoint trap in `UIApplicationMain` → `__UIApplicationMainPreparations` → BackBoardServices `_BKSDisplayServicesStart+0x1b0` (named with `simsym.py`). It cannot reach backboardd's display services, which need IOKit and IOSurface (plan step 6, 4.INIX-598 and 10.INIX-663). Hosts that call `UIApplicationMain` therefore cannot be run here yet; ToolHost stands in for them. Bundles that need a running UIKit app (XCUIApplication, UI tests) are refused for the same reason.

## Reproduce

```sh
sh scripts/darwinuser/mkhost662.sh "$SDK"                      # $SDK = iPhoneSimulator.sdk (Xcode 27.0)
DXRUN=... DXROOT=... SIMROOT=... SIMHOME=... python3 -I scripts/darwinuser/hosted_oracle.py /var/tmp/hosted662
gh workflow run xctest-oracle.yml -R DynacomSolutions/iNIX --ref BRANCH -f ref=BRANCH -f script=scripts/darwinuser/oracle662.sh -f runner=xcode27
```

`DXROOT` needs the Xcode 27 iPhoneSimulator platform's XCTest trees (`root/data.txt`), `SIMROOT` the iOS 27.0 RuntimeRoot without spaces in its path (`SIM_EXTRA_ENV` is word-split).
