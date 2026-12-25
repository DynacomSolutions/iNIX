# launchd_sim under machbroker, with a simulator service check-in (10.INIX-660)

Step 4 of the INIX-596 plan (`inix-622-simulator-services.md`, "what remains"): Apple's `launchd_sim` from
the iOS simulator runtime running under `dxrun` with the Mach IPC broker on Linux, and a simulator service
checking in and being looked up by name. It builds on the broker of INIX-622 (PR #658, merged) and the
simulator launch of INIX-597. No Mac and no Apple hardware were used; the runtime comes from the public
Cirrus Xcode 27.0 image, as in INIX-597.

## Status

Evidence is in `docs/research/artifacts/inix-660/`. The runs are on <ci-node> (x86_64) under `qemu-aarch64`.

| check | result |
|---|---|
| A simulator service checks in a name and a client looks it up by name, over the broker under `dxrun` | Pass (`service-checkin-lookup.txt`, fixtures `fixtures/simsvc.c` + `fixtures/simhost.c`): the service registers `com.inix.svc660` with a receive port, the client looks the name up, gets a send right the broker forwarded, sends `ping` to the service by that name and gets `pong`. Both exit 0. |
| Apple's `launchd_sim` (iOS 27.0 runtime) runs under `dxrun` + machbroker and boots to its own service-port check-in | Pass up to the trampoline rendezvous (`launchd-sim-boot.txt`): it initialises libmalloc, maps the simulator shared cache, reads the bootstrap plist, retrieves its simulator launchd name, creates its temp state directory, logs `hello, launchd`, and performs its service-port check-in (CoreSimulator sim-launchd MIG `0x2c4`), which the host stand-in answers. Run directly it then stops at `no child pid` — the holding-tank rendezvous that only `launchd_sim_trampoline` sets up. |
| `launchd_sim_trampoline` (the normal macOS parent) under `dxrun` | Loads and runs as a macOS `arm64e` binary against the macOS shared cache in the Darwin root, reads the plist, and reaches its bootstrap check-in. The full holding-tank rendezvous and the `xpcproxy_sim` job path are the rest of plan steps 4–6 (see "What remains"). |

## What `launchd_sim` needed from `dxrun`

Three gaps stopped the iOS 27 `launchd_sim` before any IPC. The fixes are in `scripts/darwinuser/dxrun/`
and are minimal and additive; `dxrun` without `DXRUN_BROKER` or a simulator root is unchanged.

- **`executable_boothash` apple string** (`main.c`). The iOS 27 `libsystem_malloc` aborts at start-up
  (`BUG IN LIBMALLOC: couldn't find executable_boothash`, `SIGTRAP` in `malloc` init) unless the kernel
  passes an `executable_boothash=` entry in the apple[] array. `dxrun` now adds one (two non-zero 16-hex
  words). The macOS `libsystem_malloc` did not require it, so earlier fixtures never hit it.
- **`/private/var` and `/private/tmp` path mapping** (`path.c`). On Darwin `/var` and `/tmp` are symlinks
  into `/private`, so `launchd_sim` builds its temp state directory as `/private/var/tmp/<name>`. A Linux
  host has no `/private`; `dxrun` now serves `/private/var/...` and `/private/tmp/...` as `/var/...` and
  `/tmp/...` (which are already mapped out of the Darwin root), guarded on the host not having a real
  `/private`.
- **`posix_spawn` bootstrap special-port inheritance.** `launchd_sim` starts each of its jobs with
  `posix_spawnattr_setspecialport_np(TASK_BOOTSTRAP_PORT, ...)`, a `PSPA_SPECIAL` port action with
  `which == 4`, so the job's bootstrap is the service's own port. This row first added a minimal reader for
  that action in `spawn.c`; INIX-659 (#688) has since landed the general form (`dx_ports_prepare` in
  `mach.c`: special and registered ports and the port actions, gifted over the broker before the clone), so
  the merge with main drops this row's copy and uses 659's. Re-verified after the merge:
  `service-checkin-lookup.txt` (the two `simsvc` children adopt `simhost`'s bootstrap port), the
  `launchd_sim` boot to its check-in, and 659's `brokerfeat` and `ipcpair` fixtures (`ok`).

## The host stand-in (`fixtures/simhost.c`)

In a full simulator the bootstrap server is the host `launchd` plus `CoreSimulatorService`. `simhost` is a
minimal stand-in, built for the simulator platform and run under `scripts/darwinuser/simrun.sh`: it owns the
bootstrap port, registers it as `TASK_BOOTSTRAP_PORT` so the simulator children it spawns inherit it, and
serves the few bootstrap MIG routines the demonstration needs —

- the `simsvc` register (`0x7201`) / look-up (`0x7202`) protocol, a small name registry over the bootstrap
  port; and
- `launchd_sim`'s own service-port check-in (CoreSimulator sim-launchd subsystem, request id `0x2c4`,
  reply `0x328`): a 40-byte complex reply carrying one `MACH_MSG_TYPE_MOVE_RECEIVE` port, the shape
  `launchd_sim` parses (header + body + one port descriptor, no trailing NDR/return code).

## Why the service fixtures do not use Apple's `bootstrap_check_in`

Apple's `libxpc` `bootstrap_check_in` is gated on a `launchd` XPC domain: for a process that was not started
by `launchd_sim` it returns `0x8d` (141) before sending anything. The iOS 27 `libxpc`
`bootstrap_check_in` wrapper loads its cached bootstrap domain, finds none, and bails with that code (seen
in the simulator `libxpc` disassembly). So a standalone simulator process under `simhost` cannot use the
real check-in; `simsvc` therefore uses the bootstrap port directly with the tiny register/look-up protocol
above. This exercises the mechanism the row gates — a service checking a name in, a client finding it by
name, and a message delivered to the service by that name — over the broker, under `dxrun`, on Linux. The
Apple check-in path becomes reachable once `launchd_sim` boots far enough to own the domain, which is the
remaining work below.

## What remains

- `launchd_sim_trampoline`'s holding-tank rendezvous: the trampoline checks the launchd name in, spawns
  itself as a holding tank that checks `com.apple.xpc.sim.launchd.rendezvous` in (`bootstrap_check_in2`,
  per-PID), the parent looks that up (`bootstrap_look_up2` with the tank pid) and spawns `launchd_sim` with
  the holding-tank fd/port and a special bootstrap port. `simhost` serves the service-port check-in but not
  yet the per-PID `check_in2`/`look_up2` rendezvous; run directly, `launchd_sim` stops at `no child pid`.
- `xpcproxy_sim`: `launchd_sim` execs each job through `/usr/libexec/xpcproxy_sim`, so a booted job (the
  real check-in and lookup through `launchd_sim`) depends on that path.
- Mach port-right *notifications* (no-senders, dead-name) that `launchd_sim` and `libxpc` rely on — the
  INIX-659 gap.
- Mac oracle comparison. `scripts/darwinuser/oracle660.sh` (dispatched through `xctest-oracle.yml`, runner
  `xcode27`) captures, black-box, how CoreSimulator starts `launchd_sim` for a booted iOS 27 simulator: the
  host `launchd` job (program, arguments, Mach services, environment), the `launchd_sim`/trampoline process
  tree and environment, their Mach port spaces (`lsmp`), the `launchd_bootstrap.plist` CoreSimulator writes,
  and `launchd_sim`'s log. The capture is in `artifacts/inix-660/oracle-<run>.txt`; the generated
  `artifacts/inix-660/launchd_bootstrap.plist` follows its bootstrap/self shape and `launchd_sim` boots on it
  to the check-in. (`inix-435-vm-diag.json` previously held only a few `launchd_sim` log lines.)

## Reproduce

```sh
W=/var/tmp/inix-660
# dxrun, the iOS 27.0 runtime root ($SIMROOT) and a Darwin root with the three host libs ($DXROOT) as in
# inix-597-simulator-runtime.md; the macOS and iPhoneSimulator SDKs from the public Cirrus Xcode 27.0 image.
sh scripts/darwinuser/build.sh $W/bin/dxrun
clang --target=arm64-apple-ios18.0-simulator -isysroot $IPHONESIMULATOR_SDK -fuse-ld=lld -O1 -o $W/t/simhost scripts/darwinuser/fixtures/simhost.c
clang --target=arm64-apple-ios18.0-simulator -isysroot $IPHONESIMULATOR_SDK -fuse-ld=lld -O1 -o $W/t/simsvc  scripts/darwinuser/fixtures/simsvc.c

# a simulator service checks in and is looked up by name
DXRUN=$W/bin/dxrun DXROOT=... SIMROOT=... SIMHOME=$W/device/data \
  sh scripts/darwinuser/broker.sh sh scripts/darwinuser/simrun.sh 120 \
    $W/t/simhost $W/t/simsvc server com.inix.svc660 -- $W/t/simsvc client com.inix.svc660
# prints "simsvc client: ok" and "simsvc server: ok"

# Apple's launchd_sim boots to its service-port check-in
SIM_EXTRA_ENV="XPC_SIMULATOR_LAUNCHD_NAME=com.apple.CoreSimulator.SimDevice.<UDID>" \
  DXRUN=$W/bin/dxrun DXROOT=... SIMROOT=... SIMHOME=$W/device/data \
  sh scripts/darwinuser/broker.sh sh scripts/darwinuser/simrun.sh 120 \
    $W/t/simhost "$SIMROOT/sbin/launchd_sim" $W/run/launchd_bootstrap.plist
# simhost logs the 0x2c4 check-in; launchd_sim logs "hello, launchd" then stops at "no child pid"
```

A run takes about a minute under `qemu-user` on <ci-node>.

## Mac oracle comparison (run 41549587210)

Capture: `docs/research/artifacts/inix-660/oracle-41549587210.txt` (macOS 26.5 25F71, Xcode 27.0 27A266a, iOS 27.0 runtime 24A434, `oracle660.sh` on the xcode27 runner).

- Start chain on the Mac: host launchd job `user/501/com.apple.CoreSimulator.SimDevice.<UDID>` (submitted by CoreSimulatorService, `trampolined = 1`, `immediate reason = ipc (mach)`) runs `simulator-trampoline launchd_sim_trampoline launchd_sim <data>/var/run/launchd_bootstrap.plist`. This matches the chain the doc names as the remainder; the dxrun run starts `launchd_sim` directly under `simhost` instead.
- `launchd_sim` environment carries `XPC_SIMULATOR_HOLDING_TANK_HACK=<trampoline pid>` and `XPC_SIMULATOR_HOLDING_TANK_FD_HACK=5`, plus `XPC_SIMULATOR_LAUNCHD_NAME`, `DYLD_ROOT_PATH`, `SIMULATOR_*`. Confirms the dxrun stop point: without the holding-tank pair `launchd_sim` ends with "no child pid".
- Mac `launchd.log` opens with `hello, launchd UUID: C45095EE-...`, then `launchd logging initialized`, `entering bootstrap mode` for `system` and `user/501`. The dxrun run reaches the same `hello, launchd` line, after the 0x2c4 service-port check-in, and stops before domain creation.
- Port-space listing (`lsmp`) failed on the runner (`sudo: to: command not found`, script bug in the timeout wrapper); not needed for this comparison and left for the follow-on row.
