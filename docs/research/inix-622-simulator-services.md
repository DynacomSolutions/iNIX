# Simulator services on Linux: the Mach IPC broker (10.INIX-622)

Goal of the row: the services a booted iOS simulator has (`launchd_sim`, `logd_sim`, `testmanagerd`, `CoreSimulatorService`), so that `NSLog` prints and hosted XCTest bundles run as on the Mac. Gate: an `NSLog` line from a trivial iOS 27 simulator process, and a hosted XCTest bundle equal to the Mac oracle.

This PR is the first slice: step 3 of the INIX-596 plan, the cross-process Mach IPC broker that every one of those services needs. It does not meet the gate. It builds on `dxrun` (`inix-596-darwin-userland.md`) and the simulator launch of INIX-597 (`inix-597-simulator-runtime.md`, PR #638, merged into this branch).

## Status

No Mac and no Apple hardware were used. Evidence is in `docs/research/artifacts/inix-622/`.

| check | result |
|---|---|
| Broker unit tests (`go test ./scripts/darwinuser/machbroker/`, run in CI) | Pass, also under `-race` (`results-broker-go-test.txt`): routing and replies, per-sender order, bad destinations and rights, moving a receive right, dead names on destroy and on exit, a wrong attach cookie. |
| Three Darwin processes under `dxrun` pass messages through the broker | Pass (`results-ipcpair.txt`, fixture `scripts/darwinuser/fixtures/ipcpair.c`): bootstrap port inherited over two `posix_spawn`s, a send right plus 100000 bytes of out-of-line memory in one message, a send-once reply, a receive right moved to another process with a later message routed to it, and a dead name after the owner exits. |
| `dxrun` without `DXRUN_BROKER` | Unchanged: the in-process port space of INIX-596, no socket opened. |

## Design

Each `dxrun` process keeps its own Mach port name space (`mach.c`). A port becomes global the first time one of its rights leaves its process: it gets a broker id (gid). The receive right stays in the process that holds it, and so does the message queue; the broker only knows which task owns each gid and which tasks hold send rights to it.

- **`machbroker`** (`scripts/darwinuser/machbroker/`, Go, no dependencies) serves one simulator on a Unix socket. `scripts/darwinuser/broker.sh CMD...` builds it, starts it on a private socket, runs `CMD` with `DXRUN_BROKER` set, and kills it by PID afterwards. `simrun.sh` and `run.sh` pass `DXRUN_BROKER` through.
- **Connections.** A task opens two stream connections. The request connection starts with `HELLO(pid)`, answered by a task id and a cookie, then carries `EXPORT`, `ADOPT(gid)`, `SEND`, `DESTROY(gid)`, each answered by a frame that starts with a status word (`KERN_SUCCESS`, `MACH_SEND_INVALID_DEST`, `MACH_SEND_INVALID_RIGHT`). The event connection starts with `ATTACH(id, cookie)` and then receives `DELIVER` and `DEAD(gid)` frames, in order, from a writer goroutine per task.
- **Frames.** Little endian: u32 length of what follows, u32 op, payload. Ops: HELLO 1, ATTACH 2, EXPORT 3, ADOPT 4, SEND 5, DESTROY 6, DELIVER 64, DEAD 65.
- **SEND payload.** u64 destination gid, u32 count, u32 pad, then count entries of {u64 gid, u32 disposition, u32 pad} for the header reply port and every port descriptor, then what `dxrun` encoded, which the broker does not read: u32 message size, u32 out-of-line size, the message with the header's reply port and each descriptor's name replaced by its table index + 1 and each out-of-line address by its offset, then the out-of-line bytes (each region padded to 8). The broker delivers the same payload to the owner of the destination. A `MOVE_RECEIVE` entry is accepted only from the owner, and makes the receiver the owner.
- **Receiving.** A reader thread in `dxrun` (cloned with all signals blocked) turns `DELIVER` into a local message: it imports each right (a new remote entry, or more references on an existing one), rewrites names, maps the out-of-line bytes, and queues the message on the local receive port, so `mach_msg` receive, port sets and timeouts work as before. `DEAD` turns the remote entry into a dead name.
- **Remote entries** hold only send or send-once rights. `mach_msg` to one goes to the broker; the send returns the broker's status. Moving a receive right away turns the local entry into a remote one and resends any messages already queued on it.
- **Destroying.** Dropping a global receive right sends `DESTROY`; a task's connection closing destroys all the gids it owns. Holders get `DEAD`.
- **Bootstrap port.** `task_set_special_port(TASK_BOOTSTRAP_PORT)` (MIG 3410) now records the port and exports it; `task_get_special_port` (3409) returns it. `posix_spawn` passes the gid to the child as `DXRUN_BOOTSTRAP`, and the child `ADOPT`s it at start, which is how `launchd` hands the bootstrap port to its jobs.

## What remains

For the broker itself: done or refused with reasons in 10.INIX-659 (`inix-659-broker-completeness.md`): notifications, special and registered ports through spawn, exec and fork, fork children as new tasks, out-of-line memory, right-move ordering, vouchers. Still open: the gid lookup in `dxrun` is a linear search of the port table.

For the row's gate, nothing is done yet:

- `launchd_sim` under the broker, with the bootstrap and XPC check-in protocol (plan step 4).
- `logd_sim` and the `NSLog` gate. INIX-597 found `NSLog` returning after `csops` 7 (entitlements) before it reaches any IPC; that has to be answered first, then logd's XPC service has to be reachable.
- `testmanagerd` and a hosted XCTest bundle compared with the Mac oracle.
- `CoreSimulatorService` / a `simctl` equivalent (device sets, boot, spawn, install), and IOSurface/IOKit for UI tests (plan step 6).

## Licences

As in `inix-596-darwin-userland.md`. The broker and the fixture are new code; nothing Apple-made is committed.

## Reproduce

```sh
W=/var/tmp/inix-622
# the Darwin root as in inix-596-darwin-userland.md, at $DXROOT
sh scripts/darwinuser/build.sh $W/bin/dxrun
clang --target=arm64-apple-macos15.0 -isysroot $MACOSX_SDK -fuse-ld=lld -O1 -o $W/t/ipcpair scripts/darwinuser/fixtures/ipcpair.c
DXRUN=$W/bin/dxrun DXROOT=... MACHBROKER_LOG=$W/t/broker.log \
  sh scripts/darwinuser/broker.sh sh scripts/darwinuser/run.sh 120 $W/t/ipcpair   # prints "ipcpair: ok"
go test -race ./scripts/darwinuser/machbroker/
```

The macOS SDK is the one from the public Cirrus Xcode 27.0 image. A run takes about a minute under qemu-user on <ci-node>.
