# Mach IPC broker completeness (10.INIX-659)

Follow-up to 10.INIX-622 (`inix-622-simulator-services.md`, PR #658). The row covers the broker items listed under "What remains" in that document: port notifications, special ports through spawn, fork children, out-of-line memory, right-move ordering and vouchers. Each one is either implemented, with tests checked against the Mach semantics in the XNU sources (apple-oss-distributions/xnu, read online, nothing cloned or committed), or refused below with a reason.

No Mac and no Apple hardware were used. Evidence is in `docs/research/artifacts/inix-659/`.

## Status

| feature | result |
|---|---|
| Port notifications (`mach_port_request_notification`, MIG 3213 and trap 77) | Done: no-senders, send-once, dead-name, port-deleted, port-destroyed, send-possible (immediate form), in one process and across processes. |
| Special ports through spawn | Done: `task_get/set_special_port` for host, bootstrap, access, debug-control and resource-notify; registered ports (`mach_ports_register/lookup`); `posix_spawn` port actions `PSPA_SPECIAL` and `PSPA_REGISTERED_PORTS`; inheritance over `posix_spawn`, `execve` and `fork`. Other port actions refused (below). |
| Fork children | Done in broker mode: the child is a new task with an empty name space plus the inherited ports, connected to the broker as its own task. |
| Out-of-line memory | Refused as a change: the socket copy already has XNU's semantics (below). Fixed on the way: `MACH_MSG_VIRTUAL_COPY`/dealloc bits on forwarded messages, OOL regions of destroyed messages are unmapped. |
| Right-move ordering | Done: messages queued before a receive right moves are received first by the new owner, also over a chain of moves and when the old owner dies. |
| Vouchers | Refused (below). |
| 10.INIX-622 gate | Unchanged and passing: the six tests in `broker_test.go`, and the `ipcpair` E2E. |

| check | result |
|---|---|
| `go test -race -count=3 ./scripts/darwinuser/machbroker/` | Pass (`machbroker-go-test.txt`): the six 622 tests unchanged, nine new ones in `broker659_test.go`. |
| `brokerfeat` E2E (new fixture `scripts/darwinuser/fixtures/brokerfeat.c`), three runs | Pass, prints `brokerfeat: ok` (`brokerfeat-e2e.txt`). |
| `ipcpair` E2E (622 fixture, unchanged) | Pass (`ipcpair-e2e.txt`). |
| `dxrun` without `DXRUN_BROKER` | The in-process half of `brokerfeat` (notifications in one task) passes; nothing else changes. |

## Notifications

`mach_port_request_notification` follows `osfmk/ipc/mach_port.c` and `ipc_right.c` (`ipc_right_request_alloc`, `ipc_port_request_notification`):

- argument checks: notify == `IP_DEAD` gives `KERN_INVALID_CAPABILITY`, an invalid name `KERN_INVALID_ARGUMENT`, an unknown msgid `KERN_INVALID_VALUE`, the wrong right `KERN_INVALID_RIGHT`;
- `MACH_NOTIFY_PORT_DESTROYED`: sync must be 0 (`KERN_INVALID_VALUE`), a second request `KERN_FAILURE`; destroying the receive right sends it, with `MOVE_RECEIVE`, to the notify port (`ipc_port_destroy`);
- `MACH_NOTIFY_NO_SENDERS`: the previous request comes back as `previous`; it fires at once when there are no send rights and sync <= mscount (`ipc_port_nsrequest`), and otherwise when the last send right goes, also when the last one was in another process;
- `MACH_NOTIFY_DEAD_NAME` and `SEND_POSSIBLE`: on a dead name with sync set the dead-name notification is sent at once and a user reference added (`ipc_right_request_alloc`); a dead-name request on a port whose receive right dies, here or in another process, sends `MACH_NOTIFY_DEAD_NAME`; deallocating a name with a request sends `MACH_NOTIFY_PORT_DELETED`;
- a send-once right destroyed unused sends `MACH_NOTIFY_SEND_ONCE` (`ipc_notify_send_once`), also when the task holding it dies or the right is in a destroyed message.

Messages are built as `ipc_notify.c` does: receiver-form bits 0x1200, 36 bytes for the word notifications, 24 for send-once, 40 (complex, one port descriptor) for port-destroyed; msgids 65 port-deleted, 66 send-possible, 69 port-destroyed, 70 no-senders, 71 send-once, 72 dead-name. `mach_port_get_refs` (MIG 3207) was added so the fixture can check user references.

Across processes the broker counts the send and send-once rights each task holds for a gid (a right in a message in flight counts, a dying task's rights are released by its exit). A task tells it with `RELEASE` when it drops them; the owner asks with `ARM` to be told `NOSENDERS` when no other task holds a send right. A send-once right dropped in another task comes back as a send-once notification.

## Special and registered ports, spawn, exec, fork

As `osfmk/kern/ipc_tt.c` (`ipc_task_init`, `task_get_special_port`, `task_set_special_port`, `mach_ports_register/lookup`) and `bsd/kern/kern_exec.c` (`exec_handle_port_actions`):

- MIG 3409/3410: kernel, task-name, read and inspect ports (1, 3, 5, 6) are the task's own name for get, and `KERN_NO_ACCESS` for set; host (2), bootstrap (4), access (9), debug-control (10) and resource-notify (11) are a table (host defaults to the host name port); an unknown number is `KERN_INVALID_ARGUMENT`; setting the access port twice is `KERN_NO_ACCESS`.
- `mach_ports_register/lookup` are libsyscall's `_kernelrpc_mach_ports_register3/lookup3` (MIG 3403/3404, three port descriptors).
- A new task inherits host, bootstrap, access and the registered ports, after the `posix_spawn` port actions. The parent exports each port and gifts one send right per child to the broker (`GIFT`), so the port never looks sender-less in between; the child adopts each gift. A spawned or exec'd `dxrun` gets the list in `DXRUN_BOOTSTRAP=gid` (the 622 form) and `DXRUN_PORTS=which:gid,rK:gid`; a fork child reads it from memory. If the child never starts, the parent takes the gifts back.
- Fork: the child closes the parent's connections, empties its name space (receive rights, sets, dead names, semaphores and timers stay with the parent, as `task_create_internal` gives the child a new space), connects as a new task and adopts its ports. libSystem's own `fork()` calls `mach_ports_register(mach_task_self(), NULL, 0)` in the parent first (seen in the trace as register3 with three null ports right before `fork(2)`), so neither task has registered ports afterwards; the fixture checks that.

## Right-move ordering

A port is one object in XNU: messages queued on it before its receive right moves are received by the new owner first. With a broker the queue is in the old owner. When a message carries `MOVE_RECEIVE`, the broker holds every later message for that gid; the old owner forwards what it had (`FORWARD`, ahead of anything newer), the broker tells it `MOVED` after the last message it will get for the gid, it answers `FLUSHED`, and only then are the held messages released to the new owner. A chain A to B to C waits for each flush in turn; an old owner that dies counts as flushed. A `DELIVER` that reaches a task which no longer has the receive right is passed on unread (`FORWARD` with the raw flag).

## Protocol additions

All additive; a client that does not set the HELLO flag sees the 622 protocol. Requests: `RELEASE` 7 (u64 gid, u32 send, u32 send-once), `ARM` 8 (u64 gid; answers status and the current count), `FORWARD` 9 (as `SEND`; pad flag 0x100 for a raw DELIVER), `FLUSHED` 10, `GIFT` 11. Events: `MOVED` 66, `NOSENDERS` 67. `HELLO` gains u32 flags (1: forwards). The low byte of the `SEND` pad is the destination disposition in receiver form. A `MOVE_RECEIVE` entry's flags say what the sender keeps: bit 0 a send right, the rest the number of send-once rights.

## Refused, with reasons

- **Out-of-line memory through shared memory.** XNU gives the receiver a copy-on-write copy (`vm_map_copyin`); the receiver never sees later writes by the sender, which is exactly what copying the bytes through the socket gives. A memfd would only save a copy for large regions, needs both ends to agree on mapping lifetimes and is not observable by a Darwin program; no simulator service so far moves enough out-of-line data to matter.
- **Vouchers.** `dxrun` creates none (`host_create_mach_voucher`, trap 70, returns `MACH_PORT_NULL`), so there is nothing to carry; voucher bits in a message are dropped. Vouchers only carry importance and activity attributes, which have no effect on Linux scheduling here.
- **Exception ports and the other port actions** (`PSPA_EXCEPTION`, `PSPA_AU_SESSION`, `PSPA_IMP_WATCHPORTS`, ptrauth) are traced and ignored: exceptions are Linux signals in `dxrun`, and the rest have no Linux counterpart.
- **Kernel-object rights** (task, thread, host ports) still go as `MACH_PORT_NULL`: another process's task port would mean `dxrun` serving MIG for a task it is not.
- **Notification requests on a receive right that moves** do not travel with it; each is destroyed with a send-once notification, as when a request is cancelled.
- **Special and registered ports are names in the task's own space**, sharing the user references of that name, where XNU keeps a separate kernel reference. A program sees the difference only by counting references to a port it also registered.
- **A no-senders request with sync above mscount** and no remote senders is not armed for senders that appear later in other processes.
- **Without a broker** a fork child still keeps a copy of the table (no name-space split without a broker task).
- **Threads in a fork child under qemu-user.** qemu-user 11.0.3 aborts (`qemu_plugin_vcpu_init__async: assertion failed`) when the fork child of a multi-threaded process creates a thread; this happens without any broker (a plain `pthread_create` after `fork`). So a fork child under qemu (`DXRUN_QEMU` set) reads its broker events from `mach_msg` receive instead of a reader thread. A Darwin fork child that calls `pthread_create` itself still hits the qemu bug; a native arm64 host is not affected.
- **A failed send** does not give back rights already exported for it (as in 622).

## Reproduce

```sh
W=/var/tmp/inix-659
sh scripts/darwinuser/build.sh $W/bin/dxrun
for f in brokerfeat ipcpair; do
  clang --target=arm64-apple-macos15.0 -isysroot $MACOSX_SDK -fuse-ld=lld -O1 -o $W/t/$f scripts/darwinuser/fixtures/$f.c
  DXRUN=$W/bin/dxrun DXROOT=... sh scripts/darwinuser/broker.sh sh scripts/darwinuser/run.sh 150 $W/t/$f   # "<fixture>: ok"
done
go test -race ./scripts/darwinuser/machbroker/
```

The SDK and Darwin root are as in `inix-622-simulator-services.md`. `brokerfeat` takes about two minutes under qemu-user on <ci-node>.
