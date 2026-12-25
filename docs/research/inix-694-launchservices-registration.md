# 10.INIX-694: LaunchServices registration for simulator apps under dxrun

This row follows 10.INIX-690 (`inix-690-watchos-swiftui-launch.md`). There, WatchLab got past its thread-local reads and then aborted in
WatchKit:

```
Unexpected app type 0. Can't launch. currentBundleRecord: (null)
```

`+[LSBundleRecord bundleRecordForCurrentProcess]` returns nil because no LaunchServices database knows the app. On the Mac that record
comes from the runtime's `lsd`. `installd` tells `lsd` about the app when it is installed, and both run under launchd_sim. The goal of
this row was to run the runtime's own daemons under dxrun, register the app with them, and make WatchLab's launch, liveness check and
terminate match the Mac oracle (run 41918693372).

The work is black-box. No Apple binary was disassembled, decompiled, dumped or patched, and the LaunchServices database format was not
studied. The evidence is what the daemons do: Mach look-ups, files, syscalls, and their own log messages (`OS_ACTIVITY_DT_MODE=YES`,
the switch Xcode uses to send `os_log` to stderr). The protocol knowledge comes from open-source launchd/libxpc behaviour and from
10.INIX-660/666.

## Result (2026-11-14): gate met

Under dxrun, on the iOS 27.0 simulator runtime, and with the Mac oracles as the reference:

- `lsd` writes its first database and answers `com.apple.lsd.mapdb`. The database holds the system apps: a mapdb look-up of
  `com.apple.springboard` gives SpringBoard's record.
- An app installed through installd keeps its bundle container. installd logs "Made container live". The container holds
  `.com.apple.mobile_container_manager.metadata.plist`, `BundleMetadata.plist` and the full bundle.
- `register` for RBSProbe gives **YES (1)**. `LSApplicationRecord` gives the installed record.
- RBSProbe's own record (`+[LSBundleRecord bundleRecordForCurrentProcess]`) is not nil. It is the installed bundle in its container, the
  same as on the Mac (run 43579508197).

The route, the fixes and the evidence are in "2026-11-14: result" at the end of this document. The text below up to that section is the
state before this work.

## Before 2026-11-14: partial

- **Done.** The runtime's `containermanagerd`, `installd` and `lsd` now start under dxrun. They share one bootstrap port through a
  per-device launchd stand-in, check in their Mach services, find each other by name, and pass each other's code-signature checks.
  `lsd` starts building its first database. It asks `installd` for the built-in content, and asks `containermanagerd` for each
  bundle's container. `installd` creates the system app containers.
- **Not done.** `lsd` does not finish that first database under dxrun. After 2 h 8 min on one device, it had read all 249 bundle
  `Info.plist` files of the runtime and written no `com.apple.LaunchServices-*.csstore`. A client's
  `-[LSApplicationWorkspace registerApplication:]` returns NO after about 10 minutes, so WatchLab still has no record. The three
  watchOS steps stay refused (`launch-lab`, `lab-alive`, `terminate-lab`). The lane result is unchanged from 690.
- **Mac oracle (run 42109098709).** The Mac logs the same `Error -50` and still builds the store in about 2.5 s, during boot data
  migration. Under dxrun, `lsd` never starts the first store write. `MobileInstallationHelperService` is a launchd XPC service that
  `launchd_sim` starts on demand. Details and next steps are under "Mac oracle".
- Because a booted device would keep a core busy for hours to no effect, the stand-in is **opt-in** (`INIX_SIM_LAUNCHD=1`). Without
  that switch, `simctl.py` behaves exactly as before.

## How the registration is meant to work

```
simctl.py boot
  ├─ machbroker unit (as before)
  └─ inix-sim-<udid>-launchd unit: dxrun lshost (fixtures/lshost.c, built for the simulator), LSHOST_SPOOL=<device>/launchd
        ├─ containermanagerd --runmode=normal ...   (from RuntimeRoot/System/Library/LaunchDaemons/*.plist:
        ├─ installd                                   program, arguments, EnvironmentVariables, MachServices)
        └─ lsd
simctl.py install  → copy the bundle (as before), then lsregister register <app>   (fixtures/lsregister.m, through the stand-in)
simctl.py launch   → the app is started by the stand-in, so it shares the daemons' bootstrap port; pid from the spool
simctl.py terminate→ kill that pid; the stand-in reaps it
```

The stand-in is `lshost`, the bootstrap fixture from 10.INIX-666/677, extended in this row:

| Change | Why (observed) |
|---|---|
| Built for the watchOS simulator (asm labels for `mach_msg`, `posix_spawn` and friends that the watchOS SDK marks unavailable) | The 674 Darwin root has no macOS libSystem, so a macOS `lshost` cannot run beside simulator daemons |
| Children get `XPC_FLAGS=0x0` | libxpc in a process that started with no bootstrap port puts `XPC_FLAGS=0x2` in its environment. A child that inherits it skips `task_get_special_port(TASK_BOOTSTRAP_PORT)`, and every look-up then fails with "Reentrancy avoided" (141). launchd gives its jobs `0x0` |
| The simulator's wire magic `?cpx` is accepted, and replies use the magic the request used | The watchOS 27 libxpc writes `?cpx`, not macOS's `CPX@`. Names parsed empty before this |
| `LSHOST_ROUTINE_ERR=0x388=0`: an empty success reply to routine `0x40000388` | `lsd` first asks for the user sessions (`XPC_CONTROL_USER_SESSIONS_INFO`) and stops if that fails. With an empty reply it goes on |
| `LSHOST_SINK=com.apple.diagnosticd`: a port lshost keeps, whose messages it keeps unanswered | With the name unknown, each log message looked `diagnosticd` up again (over 500 000 look-ups from `lsd`). The sink port gives one look-up. Destroying the messages would send a send-once notification and cause the look-ups again |
| `LSHOST_SPOOL=DIR`: a spool of programs to start (`N.req`: argv, environment, output file), with `N.pid` and `N.exit` written back | `simctl.py` starts the daemons at boot, and later each launched app, under the same bootstrap port |

dxrun gained what the daemons check (`dxrun/bsd.c`; the last row is `dxrun/mach.c`, now main's). Each item follows xnu's open-source `csops_internal` and
`proc_info` semantics:

| Call | Before | Now | Who needs it |
|---|---|---|---|
| `csops_audittoken` `CS_OPS_IDENTITY` (11), `CS_OPS_TEAMID` (14) | not answered | the code signature's identifier and team, read from the executable's CodeDirectory, of the peer named by the audit token | `containermanagerd` refused `lsd` as `NOT_CODESIGNED` |
| `CS_OPS_CDHASH` (5) | not answered | the first 20 bytes of the SHA-256 of the CodeDirectory | then `INVALID_CODE_SIGNATURE` |
| `proc_info` `PROC_PIDPLATFORMINFO` (30); `PIDPATHINFO`, `BSDINFO`, `SHORTBSDINFO` for other dxrun pids | missing / own pid only | the `LC_BUILD_VERSION` platform; the peer's path and name | `containermanagerd`'s client checks |
| `open_dprotected_np`, `openat_dprotected_np` | ENOSYS | `open` with the protection class ignored | `containermanagerd`'s `WRITE_METADATA_DICTIONARY` and `lsd`'s files in `var/db/lsd` |
| Messages queued on a receive right that moves | forwarded with the forwarding task's identity (`BK_FORWARD`) | with the sender's (`BK_FORWARD_FROM`) | `lsd` looked `containermanagerd` up before it had checked in, so its first message was queued at lshost. Forwarded as lshost (pid 1), it failed the signature check. 12.INIX-697 landed the same fix on main for trustd; the merge keeps main's form |

With these, all three daemons check in their services. Evidence: `artifacts/inix-694/launchd-standin.txt` and
`artifacts/inix-694/lsd-first-boot.txt`.

## Where it stops: lsd's first database

`lsd` reads every built-in bundle: all `/Applications`, `CoreServices`, the `PlugIns` of the frameworks and `ExtensionKit`
(`artifacts/inix-694/seeding-progress.txt`). It never writes the store. Its own log shows the cycle
(`artifacts/inix-694/lsd-first-boot.txt`):

```
[db] _LSDatabaseCreateFromPersistentStoreIgnoringRecoveryFile failed ... com.apple.LaunchServices-33554481-v2.csstore ... no such file
[default] LSStringLocalizer development region English not found in localizations available for bundle .../MobileCoreTypes.bundle/
[db] Error -50 registering path .../RuntimeRoot/System/Library/CoreServices/MobileCoreTypes.bundle
[db] _LSDatabaseCreateFromPersistentStoreIgnoringRecoveryFile failed ...        (again, a few seconds later)
```

The store is missing, so each new database is seeded again with the core types. Registering `MobileCoreTypes.bundle` takes about
50 s of emulated CPU (1.7 s on the Mac) and logs `-50` (`paramErr`), as the Mac does. It then starts over. The traced run shows many worker threads doing this in
parallel. Each writes its temporary `data/tmp/ls-*` store and drops it. At 02:51, the thread that walks the bundles had used 11.6 s
of CPU, and the 36 threads 4409 s in all. `data/var/db/lsd` only ever held `com.apple.LaunchServices.error`, rewritten about every
10 minutes.

Ruled out:

- **A symlink in the runtime path.** The lanes reach the runtime through `/var/tmp/inix-674/rt/watchos.simruntime`, a symlink that
  avoids the space in `watchOS 27.0.simruntime`. A hard-linked copy at a path with no symlink gives the same `-50`.
- **`/var` in the paths.** On Darwin `/var` is `/private/var`. With the runtime and the device under `$HOME`, `-50` stays.
- **Logging cost.** With `OS_ACTIVITY_MODE=disable`, the walk goes no faster.
- **The `objc` cache collector's `thread_get_state` (MIG 3603, not implemented).** It shows up as bursts of `task_threads`, but it
  is a small part of the time.

The Mac oracle (run 42109098709, below) shows the same `-50` and the same `/private/preboot` line on the Mac, so neither is the
fault. The Mac writes its first store before the `-50`. Under dxrun that write never happens, and `lsd` goes back to
`_LSDatabaseCreateFromPersistentStore`. See "Mac oracle" for the comparison and the next steps.

## The LaunchServices client while lsd is still seeding

Under the same bootstrap, `lsprobe register WatchLab.app` got `NO` after about 10 minutes. The next client, `lsprobe lookup`, died
with SIGSEGV right after looking up `com.apple.lsd.mapdb` (`artifacts/inix-694/client-during-seeding.txt`). Both calls went to an
`lsd` that had no database yet, so neither result says anything about registration itself.

## Two more gaps in the opt-in path

Both were found in the last short runs (`simctl.py install` and then `launch`, with `INIX_SIM_LAUNCHD=1`):

- **The app's bundle container disappears.** `simctl.py install` makes `Containers/Bundle/Application/<UUID>` itself, by copying
  the bundle, as it did before. On one device, that directory was gone by the time of the launch, a minute later. With the
  runtime's `containermanagerd` running, a container that it did not create is not safe. On the Mac, `installd` creates the
  containers through `containermanagerd`. The full fix is to install through `installd`. `installd` currently logs "Failed to setup
  remote proxy": it needs `com.apple.MobileInstallationHelperService`, an XPC service bundle in `MobileInstallation.framework`
  (`XPCService` `ServiceType` `System`, so launchd offers it under its bundle identifier). Started by the stand-in with
  `XPC_SERVICE_NAME` set, the helper gets as far as its last bootstrap request and then aborts with "An XPC service cannot be
  launched directly" (`artifacts/inix-694/helper-service-checkin.txt`). That request is routine `0x400002ce`, a `?cpx` dictionary
  `{self: true, type: 6}`, which asks launchd about the caller's own job. Neither an empty success reply nor an error reply
  satisfies it. The answer's contents come from launchd's job state, so the stand-in would have to make them up. That is guesswork
  about a private protocol, so it was not attempted. The faithful route is the runtime's own `launchd_sim`: 10.INIX-660 ran it
  under dxrun as far as the trampoline rendezvous. It would also serve `launchctl list` for `lab-alive`.
- **The executable bit.** `WatchLab.app/WatchLab` from the lane's `unzip` has mode 0644. A direct dxrun launch does not check this.
  A `posix_spawn` through the stand-in does: dxrun's `faccessat(X_OK)` fails and the spawn returns ENOENT (`N.exit`). `launch` now
  reports that at once, instead of waiting a minute.

## The other refused steps

- `lab-alive` runs `simctl spawn <udid> launchctl list | grep -c <bundle id>`. That needs a launchd that answers `launchctl`'s job
  list. `lshost` does not implement launchd's job protocol, and this row did not add it. The step stays refused even with a database.
- `terminate-lab` follows the launch.

## Files

| File | Change |
|---|---|
| `scripts/darwinuser/simctl.py` | Opt-in launchd stand-in (`INIX_SIM_LAUNCHD=1`): `start_launchd` (unit `inix-sim-<udid>-launchd`, `RuntimeMaxSec`, `IOWeight=10`, `CPUWeight=20`) starts the daemons from the runtime's LaunchDaemons plists through the spool. `install` registers the app with `lsregister`. `launch` and `terminate` go through the spool. `shutdown` stops the unit. Fixtures are built with clang and lld from `fixtures/`, or taken from `INIX_SIM_LSHOST` / `INIX_SIM_LSREGISTER` |
| `scripts/darwinuser/coresim_catalogue_watchos.json` | `fixtureTriple`, `fixtureSdk`: how the watchOS fixtures are built |
| `scripts/darwinuser/fixtures/lshost.c` | simulator build, `XPC_FLAGS=0x0`, `?cpx`, `LSHOST_ROUTINE_ERR`, `LSHOST_SINK` (with out-of-line memory freed), `LSHOST_SPOOL`; `LSHOST_SINK_DUMP` for debugging |
| `scripts/darwinuser/fixtures/lsregister.m` | new: `register`, `lookup`, `all`, `self` through LaunchServices' own client classes |
| `scripts/darwinuser/dxrun/bsd.c` | `csops` 5/11/14, `proc_info` 30 and other-pid path and name, `open_dprotected_np`, `openat_dprotected_np`, SHA-256 and CodeDirectory readers |
| `scripts/darwinuser/oracle674.sh` | 10.INIX-694 section before the 674 lanes: watchOS device boot, store wait, `lsd`/`installd` log, store listing, `launchctl print` of the helper service |
| `docs/research/artifacts/inix-694/` | `mac-oracle-42109098709.txt` (Mac oracle, trimmed), `helper-service-checkin.txt`, `launchd-standin.txt`, `lsd-first-boot.txt`, `seeding-progress.txt`, `client-during-seeding.txt`, `linux-watchos.txt` (regression lane) |

No `stages.json`, manifest or evidence entry changed: the watchOS cells still cite the 690 capture, and their refusals are the same.

## Regression

The watchOS lane, run again with this row's dxrun and with the stand-in off (`artifacts/inix-694/linux-watchos.txt`), gives
`watchos: ok` with **22 EQ and 3 refused**, the same as 690. Also run: `go test` (machbroker),
`scripts/darwinuser/selftest.py`, `wv674_eq.py --self-test`, `scripts/runner/selftest.py` and `scripts/ci/no_mac_runners.py`, all
ok. `ipcpair` and `brokerfeat` (10.INIX-622/659) were not run: they need the macOS Darwin root (`/var/tmp/inix-596/root`), which is
not on this host, and they cannot be built for the watchOS simulator (`mach_msg` is unavailable there). The iOS lane was not run
again. Its catalogue has none of the new keys, and with the stand-in off `simctl.py` takes the same paths as before. The dxrun
changes only add answers to calls that used to fail, apart from the sender identity of queued forwarded messages.

## Reproduce

```
sh scripts/darwinuser/build.sh /var/tmp/inix-694/bin/dxrun
export INIX_SIMRUNTIME=<watchOS 27.0 .simruntime> DXRUN=... DXROOT=... MACHBROKER=...
export INIX_CORESIM_CATALOGUE=scripts/darwinuser/coresim_catalogue_watchos.json INIX_SIM_LAUNCHD=1 SIMCTL_CHILD_OS_ACTIVITY_DT_MODE=YES
U=$(python3 -I scripts/darwinuser/simctl.py create t com.apple.CoreSimulator.SimDeviceType.Apple-Watch-Series-11-46mm)
python3 -I scripts/darwinuser/simctl.py boot $U
# logs: $INIX_CORESIM_HOME/Library/Logs/CoreSimulator/$U/{launchd,com.apple.lsd,com.apple.mobile.installd,com.apple.containermanagerd}.log
python3 -I scripts/darwinuser/simctl.py shutdown $U
```

## Mac oracle: run 42109098709

`oracle674.sh` now runs a 10.INIX-694 section before the 674 lanes. It creates a watchOS 27.0 device (Apple Watch Series 11 46 mm),
boots it, waits for the store, and captures `lsd`'s and `installd`'s log, the store directory and `launchctl print` for the helper
service. Dispatched from `main` with `ref=inix-694` and `runner=xcode27`. The trimmed capture is
`artifacts/inix-694/mac-oracle-42109098709.txt`.

What the Mac shows:

- **`Error -50` is harmless.** The Mac logs the same `Error -50 registering path .../MobileCoreTypes.bundle`, the same
  `Secured device number is zero for /private/preboot` and the same `LSStringLocalizer development region English not found`.
  It still writes the store. These three lines are not the fault.
- **The store is built during boot, before the device reports booted.** `bootstatus` waits on "Data Migration", running
  `com.apple.-0LaunchServicesMigrator` (`00LaunchServicesMigrator.migrator`), then `MCProfile`, `AddressBookLegacy` and
  `MCCleanup`. `lsd` starts at 13:32:14.5. The whole build takes about 2.5 s:

  ```
  14.672 _LSDatabaseCreateRecoveryFile: created .../var/db/lsd/com.apple.LaunchServices.error
  14.677 _LSDatabaseCreateFromPersistentStoreIgnoringRecoveryFile failed ... no such file     (once only)
  16.400 com.apple.mobilecoretypes: Building bundle record for app
  16.558 [coreservicesstore:GC] GCing and writing store
  16.681 Error -50 registering path .../MobileCoreTypes.bundle
  16.716 Done reregistering extension points
  16.728 #LSDatabaseBuilder Seeding database with UID: 501, EUID 501
  16.935 installd: rebuildBuiltInContentMapping requested by client lsd
  17.051 ... 46 "registering app bundle" lines, about one second
  ```

  The device directory then holds `SystemDataOnly-com.apple.LaunchServices-33554481-v2.csstore` (4444248 bytes),
  `com.apple.LaunchServices-33554481-v2.csstore` (4489216 bytes) and `com.apple.LaunchServices.unregisteredtypes-501.db`. The
  recovery file `com.apple.LaunchServices.error` is gone. `bootstatus` returned, and the store was there 32 s after `create`.
- **The lproj-only bundles are runtime content.** Under dxrun, `installd` and `lsd`'s gatherer log `Info.plist missing` for about
  50 `/Applications` bundles (NanoTimer, NanoMail, Podcasts and others) that hold only `.lproj` folders. They are like that in the
  runtime image. The Mac registers 46 apps and extensions, and none of those are among them.
- **`MobileInstallationHelperService` is a launchd XPC service, started on demand.** `installd` opens it with
  `xpc_connection_create` (`mach=false`), and `launchd_sim` starts it. `launchctl print system/com.apple.MobileInstallationHelperService`
  shows `type = XPCService`, `path` = the `.xpc` bundle in `MobileInstallation.framework/XPCServices`, `environment` =
  `XPC_SERVICE_NAME`, and one endpoint `M A com.apple.MobileInstallationHelperService`. The helper then opens a
  `listener=true, mach=false` connection (the `xpc_main` listener), and `installd` connects three times. This is the service launchd
  answers routine `0x2ce` for. The stand-in has no such job state.

Compared with dxrun, the order is the same up to the extension points, with two differences:

1. **Speed.** Registering `MobileCoreTypes.bundle` takes 1.7 s on the Mac and about 50 s under qemu.
2. **No store write.** On the Mac, "GCing and writing store" comes before the `-50`, and the next step is "Seeding database". Under
   dxrun, a few seconds after the `-50` `lsd` calls `_LSDatabaseCreateFromPersistentStoreIgnoringRecoveryFile` again, and that
   call fails because no `SystemDataOnly-` or main store was written. On the Mac this second call never happens. The gatherer
   then starts and asks `installd` to rebuild its content mapping, which needs the helper service, and a new cycle begins about
   50 s later. The divergence is therefore at the first store write, not at `-50`.

A traced boot after the oracle (`DXRUN_TRACE=1`, 260 s, `lsd` pid's log only) confirms the store write never starts. `lsd` probes
`var/db/lsd/SystemDataOnly-com.apple.LaunchServices-33554481-v2.csstore` (`getattrlist`, ENOENT), then in each cycle writes a
temporary `data/tmp/ls-*` file, calls `F_FULLFSYNC`, maps it and unlinks it. It never opens, renames or clones anything into
`var/db/lsd`. Apart from look-ups of host-absolute framework paths that the Mac also reports as missing (`PrintKitUI`, `UIKitCore`,
`/System/Library/ExtensionKit/ExtensionPointDefinitions.sysexpt`), no syscall in the cycle fails. So the decision not to write is
made inside `lsd`, on an answer dxrun or the stand-in gives without an error. Finding which answer is the next step.

One lead from the same trace: in 260 s, `lsd`'s main thread sent about 256,000 one-way Mach messages of about 1.1 KB to one port,
each after `gettimeofday` and `geteuid`. The port is the one that `lshost` hands out for `com.apple.diagnosticd` (the sink). That is
`os_log` traffic. On the Mac, the same traffic goes to a shared-memory buffer unless a log client is streaming. Each message
passes through `machbroker` under emulation, so it may explain much of the 25-fold slowdown. It does not explain the missing write.
(An earlier test with `OS_ACTIVITY_MODE=disable` did not speed up the walk. That test was made before the sink existed.)

Next black-box steps, in order:

1. Answer `com.apple.diagnosticd` look-ups with "not found" again, but without the storm of repeated look-ups that the sink was
   added to stop. Then time the CoreTypes registration again.
2. Compare, call by call, what `lsd` sees between "GCing and writing store" on the Mac and the second
   `_LSDatabaseCreateFromPersistentStore` under dxrun. Candidates are `getattrlist` volume capabilities on `data/var/db/lsd`
   (`vol 0x80020000`), `statfs`, the sandbox `__mac_syscall`, and `iopolicysys`. The Mac half needs `fs_usage` or `dtruss` on the
   oracle runner, which is a second oracle run.
3. For `MobileInstallationHelperService`, run the runtime's own `launchd_sim` (10.INIX-660 route) instead of answering routine
   `0x2ce` in the stand-in.

### Step 1 tried: "not found" for `com.apple.diagnosticd`, cached per process

`lshost` was changed to answer repeat look-ups of a name it does not serve with "not found", without logging them. The answer is cached
per process and name. On the same watchOS device and the same host, timed from boot to the first `data/tmp/ls-*` store (the end of
one CoreTypes registration):

| `com.apple.diagnosticd` | first `ls-*` store | cycle | look-ups by `lsd` |
|---|---|---|---|
| sink (current) | 57 s | about 53 s (57, 109, 162, 216 s) | 3 |
| "not found", cached per process | 117 s | about 117 s (117, 234 s) | over 90,000 in 4 min |

Both runs lasted 300 s. Neither wrote a store. With "not found", `lsd` looks the name up again for every log message, and each
look-up is a round trip through `machbroker`. That costs more than the sink's one-way message. The change was dropped and the sink
stays. A third run, with `OS_ACTIVITY_MODE=disable` as well as the sink, was stopped before it finished.

## Second Mac oracle: run 42116990730 (fs_usage)

`scripts/darwinuser/oracle694.sh` traced the device `lsd`'s file-system calls with `fs_usage` during first boot. `sudo -n` works on
the runner. The trimmed capture is `artifacts/inix-694/mac-oracle-42116990730.txt`, and the store was there 35 s after create.

- **"GCing and writing store" is not the store write.** On the Mac it also writes and unlinks a `data/tmp/ls-*` file, the same as
  dxrun: the first one at 13.25 s, right after the CoreTypes registration. dxrun gets this far in every cycle.
- **Then the Mac removes the recovery file.** At 13.43 s, `lsd` unlinks `var/db/lsd/com.apple.LaunchServices.error`. Under dxrun
  that file stays, and `lsd` later starts again from `_LSDatabaseCreateFromPersistentStore`.
- **The real write comes after the system content scan.** `lsd`'s info log shows the order: registering every built-in app and
  extension (about 2 s), "Garbage collecting database after system content scan", "finished enumerating system content", "begin
  sanitize system content database". Only then, at 15.70 s, comes `getattrlist` + `setattrlist` on
  `var/db/lsd/com.apple.LaunchServices-33554481-v2(e108c8a7~).csstore` and `rename` to the final name.
- **Under dxrun the scan stops after one bundle.** The thread that walks the bundles (installd's
  `MILaunchServicesDatabaseGatherer`, inside `lsd`) logs:

  ```
  MICreateCFBundleEnforcingInfoPlistSize: 319: Info.plist missing at .../MobileSMS.app/PlugIns/NanoMessagesOfferWidgetExtension.appex/Info.plist
  +[MILaunchServicesDatabaseGatherer enumerateAppExtensionsInBundle:...]: Failed to get app extension bundles for bundle com.apple.MobileSMS
  ```

  After that line the thread logs nothing more. About 50 s later the main thread clears the icon cache and registers CoreTypes again.
  In the runtime as unpacked here, that `.appex` holds only `.lproj` folders. The runtime volume reports 93,032 directories, and the
  unpacked tree has 93,033. A third oracle run checks what the Mac has in the same folder, and whether the Mac logs the same
  failure.

The capture's `fs-lsd-window` ends before these two stretches, and the `launchd_sim` steps found no pid (the process is named
`launchd_sim`, not by its path). The third run (`42121059577`) captures every call from the first `ls-*` unlink to the recovery file
unlink and before the csstore rename, finds `launchd_sim` by name, and lists the two bundles in the Mac's runtime.

## launchd_sim through its trampoline (step 3)

On the Mac, the host launchd job runs `simulator-trampoline launchd_sim_trampoline launchd_sim <data>/var/run/launchd_bootstrap.plist`
(10.INIX-660 oracle). Here, `lshost` plays the host launchd and runs `launchd_sim_trampoline launchd_sim <plist>` through a small
fixture, `envexec`. `envexec` gives the trampoline a launchd job's environment (`XPC_SERVICE_NAME` = the device's launchd name,
`XPC_FLAGS=0x0`, `HOME`, `PATH`) and not the simulator one: the trampoline is a macOS binary (platform 1) and runs on the macOS
shared cache in the Darwin root. The bootstrap plist follows the shape of the Mac's, with `Paths` limited to `containermanagerd`,
`installd` and `lsd`. Evidence: `artifacts/inix-694/trampoline-under-dxrun.txt`.

What it does under dxrun:

1. It checks in the device's launchd name (`0xce`), and `lshost` hands over the receive right.
2. It spawns itself as the holding tank, with `argv[0]` only, and reads 4 bytes from a pipe.
3. The holding tank sets its `TASK_DEBUG_CONTROL_PORT` (special port 10), waits on that port with a timeout, and gets nothing. It
   then logs `No path to launchd_sim specified.` through ASL and exits 1. `lshost` showed the text: `LSHOST_SINK_DUMP` now also
   prints a sink message's out-of-line memory.
4. The parent looks up `com.apple.xpc.sim.launchd.rendezvous` and sends it message id `0x2c3`, then waits for the reply.

On the Mac, `com.apple.xpc.sim.launchd.rendezvous` is the host launchd's own service for trampolined jobs. The holding tank gets the
path to `launchd_sim` through that rendezvous. Answering `0x2c3` would mean inventing the reply to a private host-launchd protocol,
which this row does not do. So the trampoline route is blocked at the same kind of point as routine `0x2ce`. Both are replies that
only the real launchd can give.

## Third Mac oracle: run 42121059577, and the call-by-call comparison

Capture: `artifacts/inix-694/mac-oracle-42121059577.txt`. The store was there 35 s after create.

**The runtime is the same.** On the Mac, `MobileSMS.app/PlugIns/NanoMessagesOfferWidgetExtension.appex` also holds only `.lproj`
folders. The Mac's installd logs the same `Info.plist missing` lines for the same `/Applications` bundles. So the unpacked runtime
is not the fault, and neither are those lines.

**The calls match up to the recovery file.** The Mac and dxrun make the same calls through these steps:

1. CoreTypes registration and the first `tmp/ls-*` write, then its unlink.
2. IconServices, `ExtensionFoundation`, `xpc/extensions.plist` and the `ExtensionKit/ExtensionPoints` walk.
3. The `CoreServices.framework` `*.lproj/Localized.strings` reads ("Registered 24 new canonical strings"). Linux reads the folders
   in a different order, because directory order differs between file systems.
4. `mkdirat var/db/lsd` (EEXIST), `lstat` and **`unlink com.apple.LaunchServices.error`**.

**After the unlink they part.**

- **Mac** (`lsd-log-scan`, `fs-before-rename`):
  1. "Successfully removed recovery file", then "#LSDatabaseBuilder Seeding database".
  2. installd's `rebuildBuiltInContentMapping`. installd queries containermanagerd for each app (`identifier = [com.apple.MobileSMS]`
     and so on).
  3. The gatherer walks all built-in content in about 1 s, followed by "Garbage collecting database after system content scan",
     "finished enumerating system content" and "begin sanitize system content database".
  4. The `...-v2(xxxxxxxx~).csstore` write, then `setattrlist` and `rename`, 0.8 s after the unlink.
- **dxrun** (DXRUN_TRACE=1 of `lsd`, plus the stand-in's log):
  1. Look-ups: `iconservices` (not served), `distributed_notifications@1v3` (not served), `com.apple.mobile.installd` (found).
  2. `lsd` checks in its own services.
  3. installd logs "Rebuild built-in content mapping requested by client lsd".
  4. The gatherer starts and logs the MobileSMS `Info.plist` line, which the Mac also logs.
  5. The gatherer thread logs nothing more. The main thread runs `access` (ENOENT) twice and `open_dprotected_np` of a new
     `com.apple.LaunchServices.error`. It then opens the csstore (ENOENT) and starts a new database, about 50 s later.

**What differs at that point is installd.** On the Mac, `MobileInstallationHelperService` is running when the rebuild is asked for:
`launchd_sim` started it for installd at boot, and installd holds three connections to it. Under dxrun, installd failed to reach
it when it started:

```
-[MIHelperServiceClient wipeStagingRootAndSetUpPerUserDataDirWithError:]_block_invoke: Failed to setup remote proxy
main: Failed to get staging root for system content: Error Domain=NSCocoaErrorDomain Code=4099 "The connection to service named com.apple.MobileInstallationHelperService was invalidated ..."
```

installd gets its staging root for system content through the helper service. Without it, the rebuild that `lsd`'s seeding waits
for never completes, so `lsd` gives up and starts over. That is the best reading of the evidence. It is not proven, because
installd's reply to `lsd` cannot be seen from outside without the helper. If it holds, the two gaps of this row are one gap: the
helper service. The helper service needs launchd's answer to routine `0x2ce` (or the real `launchd_sim`), and the trampoline needs
the host launchd's rendezvous reply `0x2c3`. Both are private launchd replies that are not made up here.

The Mac also shows how `launchd_sim` runs. Its parent is the host `/sbin/launchd`. Its environment has
`XPC_SIMULATOR_HOLDING_TANK_HACK=<pid>` and `XPC_SIMULATOR_HOLDING_TANK_FD_HACK=5`. Its fd 4 is the device's `syslogsock`
listener and fd 5 a socket connected to it. It starts `containermanagerd` with the arguments from the plist (unchanged), and it
starts `lsd`, `installd` and `MobileInstallationHelperService` as its own children.

## 2026-11-14: the 0x2ce route, Mac captures and fix plan

The coordinator approved a new route (10.INIX-737 rules): lshost answers routine `0x2ce` from the state of a job that it really
holds, in the shape that a Mac capture shows. No value is guessed. The gate also includes what 14.INIX-809 (R3) needs: SpringBoard stops
with `Got nil for _systemAppInfo` because every look-up of `com.apple.lsd.mapdb` gets "unknown".

Gate: `lsd` answers `com.apple.lsd.mapdb` and writes its first database with the system apps (`com.apple.springboard` at least), as on the
Mac. `lsregister register RBSProbe.app` gives YES. The record for RBSProbe is not nil.

### Mac captures (iOS 27.0 24A434, Xcode 27.0, macOS 26.5)

Script: `scripts/darwinuser/oracle694c.sh`, with fixtures `fixtures/xpc694.c` (an XPC service, `ServiceType System`) and
`fixtures/xpcclient694.c`. Run 43578027156 built its fixtures for macOS by mistake (`step` runs through perl `exec`, which does not see a
shell function). Run 43579508197 is the install flow. Run 43581973670 is the XPC service. Trimmed: `artifacts/inix-694/mac-oracle-43579508197.txt`,
`artifacts/inix-694/mac-oracle-43581973670.txt`.

| What | Mac |
|---|---|
| Helper's `Info.plist` | `CFBundleIdentifier` `com.apple.MobileInstallationHelperService`, `CFBundlePackageType` `XPC!`, `XPCService` `{RunLoopType: NSRunLoop, ServiceType: System}`, flat bundle (executable at the bundle root) |
| Helper's job (`launchctl print`) | `user/501/com.apple.MobileInstallationHelperService` (on iOS 27 the `system` specifier maps to `user/foreground`), `type = XPCService`, `path` = the `.xpc` bundle, `program` = its executable, `bundle id` = the identifier, one endpoint with the same name, `immediate reason = ipc (mach)`, `properties = partial import \| xpc bundle \| supports transactions \| exponential throttling \| tle system` |
| Helper's process | parent `launchd_sim`; environment = the device environment that every job gets, plus `XPC_SERVICE_NAME=<identifier>`; `XPC_FLAGS=8009` in the exec environment (`ps eww`). In the process, libxpc's own start-up has already changed it: `getenv` gives `0x0` |
| An XPC service's own 0x2ce `{self: true, type: 6}` (fixtures/xpc694.c, started by launchd through `kickstart`) | rc 0, `{identifier: "<CFBundleIdentifier>", xpcservice-dict: {EnableTransactions: true, EnablePressuredExit: true, ServiceType: "System"}}`. The bundle's `XPCService` held only `ServiceType`; launchd added the two booleans |
| An app job's own 0x2ce (14.INIX-808 run 43577666804) | `{error: 113}` |
| Clients | a Mach-service client gets the service's reply; a plain `xpc_connection_create(name)` from a `simctl spawn` process gets "Connection invalid" (installd's own connection works on the Mac) |
| Install (`simctl install RBSProbe.app`) | installd `MIClientConnection _doInstallationForURL` from InstallCoordination's promise staging, containermanagerd queries, `var/db/lsd/com.apple.LaunchServices.InstallJournal` created, the main store rewritten |
| Gate values | `lookup` gives `{ bundleID: uk.co.dynacom.inix.rbsprobe, URL: .../RBSProbe.app/ }`; `register` gives 1; the app's own `bundleRecordForCurrentProcess` is the same record |

`0x2c3` (the trampoline's host rendezvous) was not captured. Its request body was never dumped under dxrun, so sending it from a probe
would mean guessing the request. The route below does not need `0x2c3`.

### Under dxrun now (read-only)

- installd looks the helper up by name (routine `0x324`, `com.apple.MobileInstallationHelperService`). lshost answers "unknown", so
  installd logs "Failed to setup remote proxy" and cannot get its staging root. lsd's first database then never finishes (see above).
- lshost on 14.INIX-808's branch (`inix-738-r2`) has job state only for jobs that `0x3e8` submits (`struct sjob`: label, program, pid,
  handle, `_AdditionalProperties`). It has no job for an XPC service bundle. `launchOnDemand` (10.INIX-770) only holds the names: it
  starts nothing.
- `scripts/darwinuser/launchctl.py` (10.INIX-751) runs plist jobs for the macOS host. It has no XPC service bundles. So there is no second path
  to reuse there, and the work goes into lshost's job table.

### Fix plan (lshost edit after 14.INIX-808 is on main)

1. **XPC service jobs from bundles.** A new setting, `LSHOST_XPC_SERVICES=PATH.xpc,...`, which sim-launch fills from a new catalogue key
   (`xpcServices`, the bundle paths in the runtime: first `MobileInstallation.framework/XPCServices/com.apple.MobileInstallationHelperService.xpc`).
   For each bundle, lshost reads `Info.plist` (with CoreFoundation, as the fixture already links it) and adds an `sjob` entry that is not
   started: label = `CFBundleIdentifier`, program = bundle path + `CFBundleExecutable`, path = the bundle, the `XPCService` dictionary
   kept as it is, and the endpoint name = the label (a served name, so `entry()` gives it a receive right that lshost holds).
2. **Start on demand.** When a look-up (`0x324`/`0xcf`) asks for an XPC service job's endpoint that is not running, lshost starts it with
   R2's `sjob_spawn` and answers the look-up through the existing path (a send right to the held port; messages wait in the queue). The
   environment is the device environment, the same as for the other jobs, with `XPC_SERVICE_NAME=<label>` and `XPC_FLAGS=8009` (the
   Mac's exec value). The pid comes from the spawn. When the service checks in its endpoint, the existing check-in path moves the receive
   right to it.
3. **Answer 0x2ce.** For a request `{self: true, type: 6}` whose audit pid is a running XPC service job: `{identifier: label,
   xpcservice-dict: <the bundle's XPCService dictionary>}`, with the same key order and types as the Mac. For a caller that has no XPC
   service job, answer `{error: 113}`, as the Mac answers an app job. A request of another `type` keeps the old answer.
4. **Catalogue and sim-launch.** A 694 job set: `containermanagerd`, `installd` and `lsd` as services (from the runtime's LaunchDaemons
   plists), the helper as an XPC service, the sink for `com.apple.diagnosticd` and the empty `0x388` answer from the watchOS work.
   sim-launch then runs `lsregister register` and `lookup` against them, and RBSProbe for its own record.
5. **Check, in order.** (a) The helper passes `xpc_main` (no "cannot be launched directly"). (b) installd logs no "Failed to setup remote
   proxy". (c) `lsd` checks in `com.apple.lsd.mapdb` and answers it; I report this to the coordinator at once for 14.INIX-809. (d)
   `var/db/lsd` gets `com.apple.LaunchServices-*.csstore` with `com.apple.springboard`. (e) `register` gives YES, `lookup` and the app's own
   record are as on the Mac. Speed is the known risk: the CoreTypes registration took about 50 s per cycle under qemu (1.7 s on the Mac).

### Decision on the open point (rule 3)

The coordinator chose (b): one more Mac run, so that the reply shape comes only from a capture. Run 43599862276 (`oracle694d.sh`) gives
the merge rule: the bundle's keys pass unchanged; `EnableTransactions` is true when the bundle does not set it; `EnablePressuredExit`, when
the bundle does not set it, takes the value of `EnableTransactions`. The added keys come first, then the bundle's keys in their order.
lshost's `xsvc_dict` follows this rule.

## 2026-11-14: result

Branch `inix-694-lshost`, stacked on 14.INIX-808 (R2, `inix-738-r2` at 7f032c5b8). Each change below comes from a Mac capture. No value
is guessed.

### The route

The install that `simctl install` makes on the Mac (run 43600963675, `oracle694e.sh`) does not come from the host. Inside the device,
CoreSimulatorBridge calls `+[IXAppInstallCoordinator _beginInstallForURL:forPersonaUniqueString:consumeSource:options:progressBlock:
completionWithIdentity:]` (persona nil, consumeSource NO). installcoordinationd takes the request. It makes a placeholder, takes a
termination assertion from runningboardd, and gives the install to installd. installd gives the staging to
MobileInstallationHelperService, and then makes the containers live and tells lsd.

The options are an `MIInstallOptions` object, not a dictionary: the simple installer sends it `-installTargetType`. The object is
`[[MIInstallOptions alloc] initWithLegacyOptionsDictionary:@{IsUserInitiated: @YES, PackageType: @"Developer"}]`. Its description is
the same as the Mac log line, byte for byte: the dictionary, then `installationRequestorAuditToken: NULL`.

### Changes

| Where | Change | Evidence |
|---|---|---|
| lshost | XPC service jobs from bundles (`LSHOST_XPC_SERVICES`, from the catalogue key `xpcServices`), started on demand when a client looks up the endpoint | Mac 43581973670: `immediate reason = ipc (mach)` |
| lshost | 0x2ce `{self: true, type: 6}`: for an XPC service job, `{identifier, xpcservice-dict}` by the merge rule; for any other caller, `{error: 113}` | Mac 43581973670, 43599862276; app job 43577666804 |
| lshost | an XPC service job starts with `XPC_FLAGS=8009`, and with `HOME`, `CFFIXED_USER_HOME` and `TMPDIR` (`DATA/tmp/`) of the device, as the daemons get them (`LSHOST_XPC_HOME`, from sim-launch) | Mac 43581973670 (`ps eww` of the service) |
| lshost | `LSHOST_XPC_ENV="KEY=VALUE,..."`: a diagnosis switch for the XPC service jobs only (for example `DXRUN_TRACE=2` on the helper alone) | — |
| catalogue | job set `launchservices` (`INIX_SIM_JOBSET`): containermanagerd.system, containermanagerd, installd, runningboardd, installcoordinationd, lsd; the helper as an XPC service | installcoordinationd stops without runningboardd's termination assertion |
| dxrun `setattrlist` | `ATTR_CMN_FLAGS` go to dxrun's BSD-flags xattr (before: accepted and dropped). `ATTR_CMN_EXTENDED_SECURITY` is taken when it removes the ACL (`kauth_filesec` with `KAUTH_FILESEC_NOACL`); any ACL to set stays EINVAL | Mac 43609628500 (`oracle694f.sh`) |
| dxrun `getattrlist` | `ATTR_DIR_ENTRYCOUNT` is the number of entries in the host directory, without `.` and `..` (before: `nlink - 2`, which is 0 for a bundle of files on Linux) | Mac 43611733142 (`oracle694g.sh`) |
| lsregister | `ixinstall APP [WAIT]`: the bridge's call with the Mac's options, then the record, the bundle after WAIT seconds, `register`, and the installed app started with `self`. Init calls through declared selectors (ARC) | Mac 43600963675 |
| rbs738_eq.py | 0x2ce is compared (error 113 on both), not KNOWN | lane 31 EQ, 1 KNOWN, 0 DIFF |

The helper's staging call, as dxrun saw it (run h2p): `setattrlist(RBSProbe.app, {count 5, common 0x470000}, buf, 64,
FSOPT_NOFOLLOW)`. Common `0x470000` is GRPID, ACCESSMASK, FLAGS and EXTENDED_SECURITY. The buffer holds the caller's own group, mode
0755, flags 0, and a `kauth_filesec` with entry count `0xffffffff`. On the Mac this succeeds with the caller's own group (also as root).
With a group that the caller is not in, it fails with EPERM and changes nothing. Linux also refuses a foreign group with EPERM before any
change, so no fallback is needed.

### Mac captures added

| Run | Script | Shows |
|---|---|---|
| 43578027156, 43579508197, 43581973670 | `oracle694c.sh` | the helper's job; the install flow and the gate values; an XPC service's own 0x2ce |
| 43599862276 | `oracle694d.sh` | the merge rule of `xpcservice-dict` |
| 43600963675 | `oracle694e.sh` | who asks installcoordinationd for `simctl install` |
| 43609628500 | `oracle694f.sh`, `fixtures/setattr694.c` | the helper's staging `setattrlist`, as the simulator, the host user and root |
| 43611733142 | `oracle694g.sh`, `fixtures/entrycount694.c` | `ATTR_DIR_ENTRYCOUNT` by path and by descriptor |

### Known differences from the Mac

- **Who starts the app.** In the test, `lsregister ixinstall` starts the installed RBSProbe with `posix_spawn`. On the Mac, launchd
  starts it (`simctl launch`). The record is the same, because it comes from the app's bundle container. For an app launch through
  RunningBoard, 14.INIX-809 (R3) uses the bridge's "open".
- **Who asks for the install.** On the Mac, CoreSimulatorBridge asks. In the test, an app (`lsregister ixinstall`, as `Installer.app`)
  asks. The client stages the bundle in its own home, so in the test it runs with the device home (`HOME=DATA`), as the bridge does. A
  client with an app data container from sim-launch fails: sim-launch makes that container without metadata, and containermanagerd
  removes it as orphaned data. The final place of the install call is R3's bridge stand-in (`simbridge.m`): sim-launch asks the bridge to
  install, then to open, as `simctl` does.
- **0x2c3** (the trampoline's host rendezvous) is not answered. The route does not need it.

### Trap: a dxrun must be named `dxrun`

dxrun finds the Darwin program of a peer process from the peer's command line. Before 10.INIX-823, it took the word after the first word
that ends in `dxrun` (`bsd.c`, the argv search). A dxrun at another path (here `bin/dxrun-diag`) is not found. containermanagerd then
cannot check the code signature of its clients, every group-container look-up fails, and lsd and installcoordinationd stop at start-up
("Failed to fetch system container URL"). Runs h2i, h2j, h2k and h2n stopped for this reason, not because of device state (each run has a
new device folder, and the runtime roots had no change). 10.INIX-823 (branch `inix-823`) makes dxrun find itself by an ELF note or by
device and inode.

### Checks

- Gate (run h2t): completion with no error; installed record; bundle and container kept after 60 s; `register` 1; own record (`self`)
  is the installed bundle; lsd's csstore files in `var/db/lsd`.
- R2 lane (`rbs738_linux.sh`, `rbs738_eq.py`, HEAD builds): 31 EQ, 1 KNOWN, 0 DIFF (R2's baseline: 30 EQ, 2 KNOWN; the 0x2ce rule is now
  EQ). A changed error code gives DIFF.
- 10.INIX-730 CI cells (`live730.py selftest`, `compare`): 25 checks OK; 9 EQ, 1 Mac-only, 0 DIFF.
- 10.INIX-730 live lane (`live730.py run`, dxrun and lshost built from this branch, local on <ci-node>): 9 EQ of 9, 1 Mac-only, 0 DIFF,
  0 missing, the committed baseline. So the `setattrlist` FLAGS change and the `ATTR_DIR_ENTRYCOUNT` change break nothing in that lane.
  The local root needed three additions that do not come from dxrun: exec bits on 10 daemons that are 0444 in DXROOT, the
  `coreservicesd` symbolic link (a 0-byte file in DXROOT), and an empty `/Volumes` (without it diskarbitrationd exits 70).
  With the same root before the `/Volumes` fix, the original dxrun and this branch failed in the same way.

### Reproduce

```
# inputs: SIMROOT, DXROOT, DXRUN, QEMU, INIX_LSHOST (fixtures/lshost.c for arm64-apple-ios18.0-simulator), INIX_MACHBROKER, as for sim-launch
# lsregister.m built as Installer.app/Installer (bundle id uk.co.dynacom.inix.installer694) and as RBSProbe.app/RBSProbe
INIX_SIM_JOBSET=launchservices SIMCTL_CHILD_OS_ACTIVITY_DT_MODE=YES \
  python3 -I scripts/darwinuser/simlaunch.py --until-exit --timeout 1300 Installer.app ixinstall RBSProbe.app 60
```

The h2 runs used a scratch copy of `simlaunch.py` with two test-only changes that are not on this branch: (1) the client app is put in
`<device>/apps694/`, not in a bundle container (containermanagerd removes a bundle container that it did not make), and (2) the client
gets the device home: `HOME`, `CFFIXED_USER_HOME` and `TMPDIR` set to the device's data path, as CoreSimulatorBridge has. Without (2),
the helper stages into the client's data container, which containermanagerd removes as orphaned data, and the install fails with ENOENT.
These changes belong to the bridge route of 14.INIX-809, not to sim-launch.
