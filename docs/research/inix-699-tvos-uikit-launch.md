# 10.INIX-699: the tvOS UIKit app launch (TVLab) under dxrun, with the runtime's backboardd

This row follows 10.INIX-673 (`inix-673-tvos-runtime.md`, PR #749). There, `simctl launch` of TVLab stopped with a breakpoint trap
(signal 5) in BackBoardServices `_BKSDisplayServicesStart`, called from UIKitCore `__UIApplicationMainPreparations` under SwiftUI's
`runApp`. The terminate after it then found nothing running.

The work is black-box. No Apple binary is disassembled, decompiled, dumped or patched, on disk or in memory. The evidence is what the
programs do at run time: the bootstrap requests that reach the stand-in, their names and byte layout, dxrun's trace of traps and
messages, the crash text a program passes to its abort, and the programs' own log lines. Names of code addresses come from symbol tables
(`simsym.py`). Program paths and Mach service names come from the runtime's launchd job plists. Kernel semantics come from Apple's
open-source xnu, read as interface documentation.

## Result: TVLab launches, stays up and terminates as on the Mac

`python3 -I scripts/darwinuser/tvos673_eq.py docs/research/artifacts/inix-699/linux-tvos699.txt` gives `ok`, with **19 EQ and 0 refused**.
Under 673 it was 13 EQ and 2 refused. Launch, alive, terminate and gone are compared with a Mac run of the same steps on the same
tvOS 27.0 (24J360) runtime (`oracle699.sh`, `xctest-oracle.yml` run 42109044400, runner xcode27, macOS 26.5, Xcode 27.0;
`artifacts/inix-699/mac-oracle699.txt`).

| Step | Mac | Linux (673) | Linux (699) |
|---|---|---|---|
| launch TVLab | `uk.co.dynacom.inix.tvoslab: <PID>`, exit 0 (inix-041 `tvos-sim`; oracle699) | signal 5 in `_BKSDisplayServicesStart` | **EQ** (both) |
| TVLab still running 5 s later (`ps -p PID`) | exit 0 (oracle699) | not run | **EQ** |
| terminate TVLab | exit 0 (inix-663; oracle699) | refused: nothing running | **EQ** (both) |
| TVLab gone after terminate (`ps -p PID`) | exit 1 (oracle699) | not run | **EQ** |
| every other tvOS step (runtime, device types, lifecycle, spawn, install, XCTest) | | EQ | EQ (unchanged) |

The first dispatch of `oracle699.sh` (run 42094339434) gave only exit 127 for every step: the Mac has no `timeout(1)`. The script now
bounds its steps with a perl alarm, as `wv674.sh` does, and run 42109044400 is the capture. Without that file, `tvos673_eq.py` falls back to
the Mac's tvOS 26.0 lifecycle cell (`tvos-sim-lifecycle-api`, `--alive 5`, run 39698869647) for liveness and prints the others `NO-MAC`.

## What the trap was

dxrun now prints the text a crashing program has formatted for its abort, when x0 points at it (`dxrun/signal.c`; only data is read).
For the trap in 673 it is:

```
backboardd isn't running -- or we couldn't talk to it -- result: (ipc/send) invalid destination port (10000003)
```

So UIKit's display services start sends to `MACH_PORT_NULL`: the look-up of the service failed, because nothing answered it. On the Mac
the app's bootstrap is launchd_sim, and `com.apple.backboard.display.services` is a Mach service of the runtime's `backboardd` job
(`System/Library/LaunchDaemons/com.apple.backboardd.plist`). On Linux `simctl.py` started the app with no bootstrap server and no
backboardd.

## Three gaps on the way

1. **XPC_FLAGS.** With a bootstrap stand-in (`fixtures/lshost.c`, 10.INIX-666) as the parent, the app still sent nothing to it. A probe
   (`bsprobe`, kept in this row's notes only) printed `bootstrap_port 0x0` while `task_get_special_port(TASK_BOOTSTRAP_PORT)` gave the
   port. The probe's environment showed why: `XPC_FLAGS=0x2`, where CoreSimulator starts every process with `0x0` (oracle 41581646533).
   libxpc in the stand-in had rewritten the variable in its own environment while it started, and the child inherited it. With `0x0` in
   the child, libxpc reads the bootstrap port and the look-ups arrive. `LSHOST_XPC_FLAGS` sets the value lshost's programs start with,
   as launchd does per job.
2. **The simulator's XPC wire magic.** The simulator's libxpc writes `?cpx` where macOS writes `CPX@`, with the same little-endian
   layout after it (seen in the request bytes). lshost now reads both and answers with the magic the request used. The first name the
   app asked for was `com.apple.backboard.display.services`.
3. **A port-destroyed request on a receive right that moves (dxrun `mach.c`).** backboardd, under lshost, crashed in libdispatch
   (`_dispatch_lane_serial_drain` from `_dispatch_mach_invoke`, named with `simsym.py`, fault address 0x38) right after a libxpc
   connection's first message (`w00t`, id 0x77303074) carried a receive right out of the process. The trace showed the cause: dxrun
   destroyed the port-destroyed request armed on that right and sent its send-once right a `MACH_NOTIFY_SEND_ONCE` (id 71, 24 bytes),
   which libdispatch does not expect. In xnu a port-destroyed request stays with the port while it is in transit (`ipc_port_destroy`
   honours it there; that is what the notification is for). dxrun cannot yet hand a receive right back from another process, so the
   request now stays held, unused: the notification never comes, but no false one is sent. The no-senders request is unchanged.

## The launch now (`simctl.py launch`)

A runtime whose catalogue names `launchDaemons` (only `coresim_catalogue_tvos.json`: `com.apple.backboardd`) is launched like this:

- `simctl.py` builds lshost once for the simulator platform (`simTarget` and `sdk` in the catalogue; `LSHOST` names a prebuilt one,
  `INIX_SIM_SDK` the SDK).
- lshost is the bootstrap of the app and of backboardd. It serves exactly the Mach services of the job plists: backboardd's 21
  `MachServices`, plus those of `launchOnDemand` jobs (`com.apple.GameController.gamecontrollerd`).
- backboardd starts first, with the job's environment (`XPC_SERVICE_NAME`, `HOME`, `TMPDIR` of the device). The app starts once
  `launchAfter` (`com.apple.backboard.display.services`) has checked in. The settle time (`INIX_SIM_LAUNCH_SETTLE`, 20 s) counts from the
  app's own start.
- Everything ends with the app: terminate kills the process group, and lshost stops backboardd when the app exits.
- The device needs the CoreSimulator platform frameworks that backboardd loads: `SIMULATOR_HID_SYSTEM_MANAGER`
  (`SimulatorHID.framework`) and `SIMULATOR_FRAMEBUFFER_FRAMEWORK` (`SimFramebuffer.framework`). They are on the Cirrus image's Data volume,
  under `CoreSimulator.framework/Versions/A/Resources/Platforms/appletvos/Library`, and `root/data.txt` now reads them. Without them
  backboardd aborts at `Failed to initialize HID services: Failed to bundle`.

The launch log (`--- launch log` in the capture) shows backboardd checking in display services, `CARenderServer`,
`PurpleWorkspacePort`, `PurpleSystemEventPort` and its other services. TVLab then looks up display services, CARenderServer,
`com.apple.iohideventsystem`, `com.apple.frontboard.systemappservices` and `com.apple.runningboard`, and its main thread waits in its run
loop (`mach_msg` receive on a port set, seen in dxrun's trace). It is still there at terminate.

## What is still not the Mac

This is the observable launch the Mac jobs check (`simctl launch` prints the pid and exits 0, the process lives, terminate exits 0). It is
not a full device:

- **No FrontBoard (PineBoard) and no runningboardd.** The look-ups of `com.apple.frontboard.systemappservices` and
  `com.apple.runningboard` are answered "no such service". So the app has no scene; it waits for one in its run loop. On the Mac
  PineBoard opens the app. XCUITest (runtime-sim.yml `xctest_targets` `tvos`, INIX-495) needs that scene and stays refused.
- **No display.** backboardd's look-ups of `com.apple.CoreSimulator.SimFramebufferServer` (the host's framebuffer server inside
  CoreSimulatorService), `IndigoHIDRegistrationPort` and `com.apple.iphonesimulator.upstream` (host HID) fail, so it has no screen and no
  host input. Nothing is drawn. It logs `Failed to initialize HID services (SimHIDSystem): ... No such process` and goes on.
- **On-demand jobs are not started.** gamecontrollerd's services are served the way launchd holds an on-demand job's ports, so the look-up
  succeeds and messages wait; launchd would start the job on the first message. Without the look-up succeeding backboardd crashes in
  libdispatch.
- **Port-destroyed notifications across processes** (gap 3) are not delivered.

## Mac jobs

| Workflow | tvOS part | Now |
|---|---|---|
| `install-sim.yml` | `sim_install.py` install and launch of TVLab (the only reason it was kept) | removed (RETAINED entry and file) |
| `codesign-verify-inix-263.yml` | Apple TV simulator install and launch (the only reason it was kept; altool is INIX-592) | removed (RETAINED entry and file) |
| `runtime-sim.yml` | tvOS lifecycle cells (launch, `--alive 5`) and the tvOS XCUITest runner | kept: XCUITest is refused, and the file carries watchOS, WatchConnectivity and macOS lanes; the reason no longer names the tvOS launch |

## Files

| File | Change |
|---|---|
| `scripts/darwinuser/simctl.py` | `launch` starts the catalogue's `launchDaemons` beside the app under lshost; `lshost()` builds it; the settle time counts from the app's start |
| `scripts/darwinuser/coresim_catalogue_tvos.json` | `launchDaemons`, `launchOnDemand`, `launchAfter`, `simTarget`, `sdk` |
| `scripts/darwinuser/fixtures/lshost.c` | `?cpx`; `LSHOST_XPC_FLAGS`; per-program `NAME=VALUE` words; `LSHOST_AFTER_NAME`; `LSHOST_*` kept from its programs; builds for tvOS and watchOS simulators |
| `scripts/darwinuser/dxrun/mach.c` | a port-destroyed request stays with a receive right that leaves the process |
| `scripts/darwinuser/dxrun/signal.c` | a fatal signal also prints the text x0 points at (the abort or assertion message) |
| `scripts/darwinuser/dxrun/misc.c` | `DXRUN_TRACE=2` prints each `sysctl` name look-up |
| `scripts/darwinuser/root/data.txt` | the appletvos platform frameworks of CoreSimulator (SimulatorHID, SimFramebuffer and the rest) |
| `scripts/darwinuser/tvos673.sh` | `alive-tvlab` and `gone-tvlab` steps; `INIX_SIM_SDK`; a short launch log |
| `scripts/darwinuser/tvos673_eq.py` | no refusals; launch, alive, terminate and gone compared with oracle699 (alive falls back to the inix-259 lifecycle cell without it); self-test catches a failed launch and a dead app |
| `scripts/install/sim_install.py`, `vm_accept.py` | docstrings say their workflows are removed |
| `scripts/darwinuser/oracle699.sh` | the Mac side of those steps |
| `scripts/runner/manifest.json` | `darwinuser-tvos673-compare` reads the 699 capture |
| `scripts/capability-matrix/stages.json`, `docs/research/inix-038-capability-matrix.*` | tvOS `run` cites the 699 capture |
| `scripts/ci/no_mac_runners.py`, `.github/workflows/` | `install-sim.yml` and `codesign-verify-inix-263.yml` removed with their RETAINED entries; `runtime-sim.yml`'s reason no longer names the tvOS launch; `docs/research/inix-595-mac-switch-off.md` updated |
| `docs/research/artifacts/inix-699/` | `linux-tvos699.txt` (the lane), `mac-oracle699.txt` (the Mac run 42109044400) |

## Reproduce

```
sh scripts/darwinuser/build.sh /var/tmp/inix-699/bin/dxrun
# DXROOT with root/data.txt applied (it now includes the appletvos CoreSimulator platform frameworks), the tvOS 27.0 runtime as in 673
INIX_SIMRUNTIME=<tvOS 27.0.simruntime, by a path without spaces> SDK=<AppleTVSimulator27.0.sdk> DXRUN=/var/tmp/inix-699/bin/dxrun \
  DXROOT=<root> MACHBROKER=<broker> STEP_SECONDS=3000 \
  systemd-run --user --scope -p IOWeight=10 timeout 7200 bash scripts/darwinuser/tvos673.sh > linux-tvos699.txt
python3 -I scripts/darwinuser/tvos673_eq.py linux-tvos699.txt
```

The Mac side: dispatch `xctest-oracle.yml` with `ref=<branch>`, `script=scripts/darwinuser/oracle699.sh`, `runner=xcode27`, and keep the
lines between the `=== INIX-699` markers.
