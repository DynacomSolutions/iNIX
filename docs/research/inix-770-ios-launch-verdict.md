# 10.INIX-770: the iOS UIKit/SwiftUI app launch under dxrun, with the runtime's backboardd

Under 10.INIX-739 the pair's SwiftUI iPhone app (CompanionPhone) trapped at launch under dxrun, and IOSLab some 20 s after it, with
"backboardd isn't running -- or we couldn't talk to it -- result: (ipc/send) invalid destination port". The Mac keeps both running
(run 42896850791). Starting the runtime's backboardd beside the app, as 10.INIX-699 does for tvOS, made backboardd abort on iOS.

The work is black-box, as in 699. No Apple binary is disassembled, decompiled or patched. The evidence is the bootstrap requests that reach
the stand-in (`fixtures/lshost.c`), dxrun's trace of system calls and their paths, the crash text a program passes to its abort, the
programs' own log lines, symbol names from symbol tables (`simsym.py`), and the answers of public and published class methods called by
our own probe program. No launchd reply format was invented (10.INIX-738 stays deferred).

## Result: the iPhone app launches, stays up and terminates as on the Mac

`python3 -I scripts/darwinuser/pair739_eq.py docs/research/artifacts/inix-770/mac-oracle770.txt docs/research/artifacts/inix-770/linux-pair770.txt`
gives **49 EQ, ok**. Under 739 it was 38 EQ and 5 open. The Mac side is a fresh run of the same script (`oracle739.sh`,
`xctest-oracle.yml` run 42976890115, runner xcode27, macOS 26.5, Xcode 27.0, iOS 27.0 and watchOS 27.0). The script now also checks
`ps -p PID` 5 s after each iPhone app launch (as runtime-sim's `--alive 5`) and again after the terminate.

| Step | Mac | Linux (739) | Linux (770) |
|---|---|---|---|
| IOSLab control: launch | `uk.co.dynacom.inix.ioslab: <PID>`, exit 0 | EQ | EQ |
| IOSLab still running 5 s later (`control-alive`) | exit 0 | not run (it trapped about 20 s after launch) | **EQ** |
| IOSLab terminate | exit 0 | open (exit 3 in some runs) | **EQ** |
| IOSLab gone after terminate (`control-gone`) | exit 1 | not run | **EQ** |
| the pair's SwiftUI iPhone app (both IPAs): launch, alive 5 s, terminate, gone | exit 0, 0, 0, 1 | open (signal 5 at launch) | **EQ** (8 steps) |
| every other step (codesign, pairing, boot, install, listapps, companion push, late pair, uninstall, delete) | | EQ | EQ |

`pair675.sh` on the same dxrun and root: 61 EQ, 4 refused, as before (the refusals are the watch app launch, dropped, and
`pair_activate` with the phone booted). `coresim663.sh` (the iOS CoreSimulator lane of 663): EQ 50, refused 4, as before. Its refused
`ioslab-alive` step reads `launchctl list` inside the device (launchd_sim, 10.INIX-738 deferred); the liveness itself is the `ps -p` step
above. `launch --console-pty` prints only the app's output, as on the Mac (lshost's `LSHOST_LOG`, below).

## Routes, in the order tried

| # | Route | Where it stopped |
|---|---|---|
| 1 | Launch with no backboardd (main before this row) | The app traps in BackBoardServices `_BKSDisplayServicesStart`: `backboardd isn't running ... invalid destination port`. The look-up of `com.apple.backboard.display.services` has no answer. |
| 2 | 699's route for iOS: the runtime's `com.apple.backboardd` job (21 Mach services, from its launchd plist) beside the app under lshost | backboardd aborts (signal 6) after `Failed to initialize HID services: Failed to bundle, .../CoreSimulator.framework/Resources/Platforms/iphoneos/Library/Frameworks/SimulatorHID.framework`. The Darwin root had CoreSimulator's appletvos platform frameworks (699) but not the iphoneos ones. The repeated `com.apple.diagnosticd` look-ups that 739 saw are libtrace retrying its log daemon; they are harmless. |
| 3 | + the iphoneos platform frameworks (SimulatorHID, SimFramebuffer and the rest, from the Cirrus image's Data volume, `root/data.txt`) | backboardd crashes in libdispatch (signal 11, fault 0x38) right after the look-up of `com.apple.GameController.gamecontrollerd.driver` fails. That is the same crash as on tvOS in 699. |
| 4 | + gamecontrollerd's services served as an on-demand job's (`launchOnDemand`, as for tvOS) | backboardd comes up and checks in display services, `CARenderServer`, `PurpleWorkspacePort` and its other services. The app starts and then traps in `__BKSHIDEvent__BUNDLE_IDENTIFIER_FOR_CURRENT_PROCESS_IS_NIL__` (BackBoardServices, from `BKSHIDEventRegisterEventCallbackOnQueue`). |
| 5 | Probe: our own program in the app's place prints `[NSBundle mainBundle]`, BaseBoard's `BSProcessHandle` and RunningBoardServices' `RBSProcessHandle` answers | The main bundle was the app's *container directory*, not `IOSLab.app`, and the process name was `IO`. dxrun put `executable_path=` in a 256-byte slot of the apple[] strings, so a deep path (254 bytes in the scratch device set) lost its tail. dxrun now gives it room for a whole path (XNU: MAXPATHLEN). After that the probe gets `uk.co.dynacom.inix.ioslab` from NSBundle and BSProcessHandle. RBS answers `anon<IOSLab>` (no runningboardd), which UIKit does not need for the launch. |
| 6 | IOSLab and CompanionPhone with routes 2 to 5 | **Both launch, are alive 5 s later (and still at 120 s), and terminate with exit 0.** |

With the short device-set paths of the CI lanes (`$TMPDIR/inix-739.XXXXXX/home`), route 5 does not arise: the 739 failures were routes 1 to 4.

## backboardd ended by itself after about 60 s (fixed in 10.INIX-790)

backboardd crashed in libdispatch (`_dispatch_source_invoke`, fault 0x2c, on a dispatch worker thread that had just run a timer source)
about 60 s after it started, with a do-nothing program in the app's place too. 10.INIX-790 found the cause in dxrun. backboardd makes
dispatch workloops with a scheduler priority. libdispatch asks the kernel for such a workloop with `kqueue_workloop_ctl(KQ_WORKLOOP_CREATE)`
(syscall 530, through libpthread's `_pthread_workloop_create`), and dxrun did not implement that call. libdispatch then used its simulator
fallback: it serves the workloop from a pthread root queue (`__dispatch_worker_thread`). On that path `_dispatch_source_invoke` reads the
workloop's timer heap through `DISPATCH_WLH_ANON` (`~3`), so the first timer event on a queue of such a workloop reads address
`-4 + 0x30 = 0x2c` (libdispatch's open source, `source.c` and `queue.c`). backboardd's first such timer fires after 60 s. dxrun now
implements `kqueue_workloop_ctl` (`kevent.c`), the workloop is a kernel workloop as on a Mac, and a 120 s `sim-launch` run has no crash.
Reproducer: `scripts/darwinuser/fixtures/dtimer790.c`, checked in `examples/consumer-ci/check.sh`.

## What is still not the Mac

As for tvOS in 699: no FrontBoard (SpringBoard) and no runningboardd, so the app has no scene and waits for one in its run loop; no
display (backboardd's look-ups of `com.apple.CoreSimulator.SimFramebufferServer` and `IndigoHIDRegistrationPort` fail); on-demand jobs are
not started. XCUITest (10.INIX-727) needs the scene.

## Mac jobs

| Workflow | iPhone part | Now |
|---|---|---|
| `codesign-verify-inix-179.yml` | `sim_pair.py --late-pair --no-watch-launch --control IOSLab`: the iPhone app launch (the only reason it was kept) | **removed** with its RETAINED entry: every cell is EQ (pair739.sh, pair675.sh) or dropped with the Macs (10.INIX-737). The Apple re-sign diagnostics run only after a failed iPhone launch on the Mac, which does not fail. |
| `runtime-sim.yml` | `ios-sim-lifecycle-api`, `ios27-*`, `ios271-*`, `ios27-sim-multiapp-537` | kept (727, 507, 771, 772, 485). Its reason no longer names the backboardd launch: iOS 27.0 launch, alive 5 s and terminate are EQ; the iOS 26.x and 27.1 runtimes and the multi-app cell have no Linux run yet. |
| `codesign-verify-inix-267.yml` | none since 739 | header updated |

Consumers (consumer 10.INIX-748, LayoutDemo 10.INIX-754) launch through the consumer root of 10.INIX-760/761 (`scripts/ci/dxroot-inputs.sh`,
`root/consumer-data.txt`). That root does not hold CoreSimulator's iphoneos platform frameworks yet, so an app launch there stops at
route 2. Adding the two `tree` lines to `consumer-data.txt` changes the root's key and rebuilds it in `consumer-setup.yml`; that is left to
its own row, as a CI sizing decision. Done in 10.INIX-778: `sim-launch` of the consumer entry (`docs/consumer-ci.md`).

## Files

| File | Change |
|---|---|
| `scripts/darwinuser/coresim_catalogue.json` | `launchDaemons` (backboardd), `launchOnDemand` (gamecontrollerd), `launchAfter`, `simTarget`, `sdk`, as the tvOS catalogue |
| `scripts/darwinuser/root/data.txt` | CoreSimulator's iphoneos platform frameworks (Library/Frameworks, Library/PrivateFrameworks) |
| `scripts/darwinuser/dxrun/main.c` | `executable_path=` of any length up to 4096 bytes |
| `scripts/darwinuser/dxrun/trap.c` | `DXRUN_TRACE=2` prints the path of open, access, stat, getattrlist and their `*at` forms |
| `scripts/darwinuser/pair739.sh`, `pair739_eq.py` | alive 5 s after each iPhone app launch and gone after its terminate (`ps -p`); no open steps |
| `scripts/darwinuser/fixtures/lshost.c` | `LSHOST_LOG`: lshost's lines and the services' output to a file, clients keep stdout and stderr |
| `scripts/darwinuser/simctl.py` | `launch --console-pty` with launch daemons sets `LSHOST_LOG` to the device's launch log |
| `scripts/runner/manifest.json` | `darwinuser-pair739-selftest`, `-compare` read `docs/research/artifacts/inix-770/` |
| `docs/research/artifacts/inix-770/` | `mac-oracle770.txt` (run 42976890115), `linux-pair770.txt` |
| `.github/workflows/codesign-verify-inix-179.yml`, `scripts/ci/no_mac_runners.py` | the workflow and its RETAINED entry removed (4 to 3 entries); runtime-sim's reason rewritten |
| `.github/workflows/codesign-verify-inix-267.yml`, `scripts/install/sim_pair.py`, `docs/research/inix-595-mac-switch-off.md` | references to 179 updated |

## Reproduce

```
sh scripts/darwinuser/build.sh /var/tmp/inix-770/bin/dxrun && sh scripts/darwinuser/dxtrap/build.sh /var/tmp/inix-770/bin/dxtrap.so
go build -o /var/tmp/inix-770/bin/machbroker ./scripts/darwinuser/machbroker
# DXROOT: the 674 root with root/data.txt's two new iphoneos lines applied (sysvol.py many, SYSVOL_NAME=Data)
DXRUN=/var/tmp/inix-770/bin/dxrun DXROOT=<root> MACHBROKER=/var/tmp/inix-770/bin/machbroker \
INIX_SIMRUNTIME_IOS=<iOS 27.0.simruntime> INIX_SIMRUNTIME_WATCHOS=<watchOS 27.0.simruntime> \
CS_DXROOT=<codesign root of 723> CS_DXTRAP=/var/tmp/inix-770/bin/dxtrap.so CS_QEMU=<toolchains>/qemu-11.1.3-inix/bin/qemu-aarch64 \
  systemd-run --user --scope -p IOWeight=10 timeout 7000 bash scripts/darwinuser/pair739.sh > linux-pair739.txt
python3 -I scripts/darwinuser/pair739_eq.py docs/research/artifacts/inix-770/mac-oracle770.txt linux-pair739.txt
```

On the Mac: `gh workflow run xctest-oracle.yml -f ref=<branch> -f script=scripts/darwinuser/oracle739.sh -f runner=xcode27`.

## Safety

No Apple binary was disassembled, decompiled or byte-patched. The runtime's backboardd and the apps ran unchanged under dxrun; the probe is
our own program and only calls class methods by name.
