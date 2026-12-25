# Memory entries across the Mach broker, and LaunchServices clients that see lsd (10.INIX-670)

INIX-666 (`inix-666-launchservices.md`) got Apple's `lsd` to boot and serve under `dxrun` + `machbroker`, but every
client still showed an empty in-process database: LaunchServices hands its store to clients as a **memory-entry
port**, which `dxrun` did not model and the broker could not carry. This row builds the snapshot-copy design from
that document, then follows the clients as far as they go.

All of it is black-box. Behaviour was learnt from running the Apple binaries, from `DXRUN_TRACE` message and
syscall traces, from public headers and SDK `.tbd` files, and from a macOS machine used as an oracle for syscall
results. No Apple binary was disassembled, decompiled or byte-patched.

## Results

| Step | Before (INIX-666) | Now |
| --- | --- | --- |
| Client sees `lsd`'s store (`lsregister -dump`) | empty seed, `Path: NOT FOUND!`, 0 Type units | `lsd`'s store: `Path: …/com.apple.LaunchServices-20971545-v2.csstore`, seeded `26.6.2 (25G83)`, 1201 Type units |
| `lsregister -f "Icon Composer.app"` | `-50` on the scan | exit 0; the next client sees 2 Bundle units, 1202 Type units and `com.apple.iconcomposer.icon` (exported, conforms to `com.apple.package`, tag `.icon`) |
| `icrtool` opens `AppIcon.icon` | `The file "AppIcon.icon" couldn't be opened.` | opens the package and reads its entries; stops creating a Metal device (below) |
| `actool --compile` of the `.icon` | not reached | see "actool" below |

Evidence: `artifacts/inix-670/client-db-populated.txt`, `register-icon-composer.txt`, `icrtool-metal.txt`,
`getattrlist-oracle.txt`, `regression.txt`.

## Memory entries (`scripts/darwinuser/dxrun/mach.c`)

- **The routine is MIG 4817, not 4822.** The traces show `mach_make_memory_entry_64` arriving on the task port as
  message id 4817 (`_mach_make_memory_entry`, `mach_vm` subsystem 4800 + 17). The INIX-666 design named 4822; that
  was wrong.
- **New port kind `P_MEMENTRY`.** `make_memory_entry` returns a send right to a port that owns a private copy of
  the requested range, taken when the entry is made. `MAP_MEM_NAMED_CREATE` makes a zeroed entry of the given
  size; a parent entry is honoured (offsets relative to it); `MAP_MEM_USE_DATA_ADDR`/`MAP_MEM_4K_DATA_ADDR` keep the
  sub-page offset so the reply size and later maps line up. `MAP_MEM_ONLY` (changing an existing entry's cache
  mode) is refused: nothing has asked for it.
- **`mach_vm_map` (MIG 4811) with an object port** maps a new private region and copies the entry's bytes from
  the requested offset, honouring `VM_FLAGS_RETURN_DATA_ADDR` and the requested protection. Before, any object
  port returned `KERN_INVALID_ARGUMENT`.
- **Across processes.** When an entry's send right first leaves the process in a message, its bytes go to the
  broker once (`MEMPUT`, keyed by the port's gid). A process that maps an entry it received fetches them
  (`MEMGET`) and keeps the copy. The snapshot outlives the maker, as a VM object outlives the task that made it.

### Limits of the copy

It is a **snapshot, not shared memory**. It is right for LaunchServices' read path: the client maps the store `lsd` sends in
its `mapdb` reply and only reads it. Two processes that both write an entry, and expect to see
each other's writes, would each see their own copy. No service so far does that. `modifydb` (registration) goes
through ordinary messages, which is why `lsregister -f` works without shared writes. A writable shared entry would
need host shared memory (`memfd`) passed through the broker, and is deferred until something needs it.

## Broker additions (`scripts/darwinuser/machbroker/broker.go`)

Strictly additive. A task that never sends the new ops sees exactly the INIX-659 broker, and the 659 fixtures
are unchanged.

| op | direction | payload | meaning |
| --- | --- | --- | --- |
| 12 `IDENTIFY` | request | u32 pid, u32 pidversion, u32 flags | the audit identity this task's messages carry; flag 1 asks for `DELIVERFROM` |
| 13 `FORWARDFROM` | request | u32 pid, u32 pidversion, then a `FORWARD` payload | a forward that keeps the original sender's identity |
| 14 `MEMPUT` | request | u64 gid, then bytes | the snapshot behind a memory-entry port the task owns |
| 15 `MEMGET` | request | u64 gid | answers status, u32 0, u64 size, then the bytes; owner or holder only |
| 68 `DELIVERFROM` | event | u32 pid, u32 pidversion, then a `DELIVER` payload | sent instead of `DELIVER` to a task that asked |

Go tests: `broker670_test.go` (`TestIdentifyDeliverFrom`, `TestForwardFrom`, `TestMemPutGet`).

## Why clients needed more than the memory entry

With entries in place the client still saw the empty seed. The traces showed the client's `xpc_pipe` look-up
reply being refused, then retried. Three things were missing. All were found from message shapes and replies,
not from code.

1. **The audit trailer must name the real sender.** `dxrun` stamped every received message with the receiver's
   own pid. Now each `dxrun` sends `IDENTIFY` at connect, the broker passes the sender's identity on
   (`DELIVERFROM`), and `dxrun` writes it into the trailer: `audit_token_t` `val[5]` (pid) and `val[7]`
   (pidversion). `proc_info` reports the same pidversion. `dxrun` models pidversion as the pid.
2. **A bootstrap reply must come from launchd and name the requester.** libxpc accepts a check-in or look-up
   reply only when its trailer says pid 1, uid 0 and auid `0xffffffff`. The reply dictionary must also carry
   `rec_execcnt` (the requester's audit pidversion) and `req_pid` (its pid). Without them every connection reports
   `Connection invalid`. `DXRUN_LAUNCHD=<program path>` makes the `dxrun` running that program speak as launchd.
   `lshost` copies both keys from the request's trailer. **`lshost` must run with
   `DXRUN_LAUNCHD=<path to lshost>`**: a run without it behaves exactly like INIX-666 (empty database).

   The intermittent "wrong identity" failures seen during this row were runs without it, or runs of a stale
   `dxrun` binary that predated `IDENTIFY`. With the current binary and the variable set, every run (traced or
   not) reached `lsd`'s store.
3. **Unknown names and the connection check.**
   - `lshost` now answers a look-up of a name it does not serve with error 3 in a simple reply, as `launchd` does
     on macOS, instead of destroying the request. The client then fails that name at once, instead of waiting.
   - `mach_port_is_connection_for_service` (MIG 3240) answers `KERN_INVALID_CAPABILITY`, so libxpc skips the
     service-filter check.
   - `os_log`/`syslog` output from the Apple daemons is captured into the `dxrun` log (`bsd.c`), which is how the
     `Connection invalid` reasons were read.

Other `dxrun` support added for the clients:

- `sigsuspend`.
- `DXRUN_LOG` accepts `%p` (one log per process).
- `lshost` waits `LSHOST_DELAY` seconds after the service's check-ins before it starts the first client.

## Registration: `getattrlist` and `/.nofollow`

`lsregister -f` failed with `-50` after the scan reached the bundle. Bisecting four `getattrlist` differences
against a macOS 26 oracle (`ga.c` probe, `getattrlist-oracle.txt`) found the cause: **`ATTR_DIR_MOUNTSTATUS`**.
macOS reports `DIR_MNTSTATUS_MNTPOINT` (1) for `/`; `dxrun` reported 0, and LaunchServices then rejected the
volume. Reverting only that change brings `-50` back; reverting the other three does not. The other three were
kept because they also match the oracle:

| attribute | macOS 26 | `dxrun` before | `dxrun` now |
| --- | --- | --- | --- |
| `ATTR_DIR_MOUNTSTATUS` for `/` | 1 | 0 | 1 |
| `ATTR_CMN_ACCESSMASK` | mode with type bits (`0x41ed`) | permission bits only | `st_mode` |
| `ATTR_CMN_GEN_COUNT` | 1 | 0 | 1 |
| `ATTR_CMN_NAME` of `/` | `Macintosh HD` | `/` | `Macintosh HD` |

Then `icrtool` (via Foundation's file wrappers) opened the package's entries as `/.nofollow/<path>`. This is
Darwin's prefix for a lookup that must not follow symbolic links. `dxrun` returned `ENOENT`, and `icrtool` said
*The "icon.json" entry must be a regular file*. `path.c` now drops the prefix. The Darwin root's package trees
contain no links a lookup could be redirected through.

## What still fails, and why

- **`icrtool` stops at Metal.** With the package open, IconComposerKit creates a Metal device. There is no IOKit
  accelerator under `dxrun`, so it hits `IconComposerKit/SwiftAdditions.swift:15: Assertion Failure: Unreachable
  code has been reached` (SIGTRAP, status `0x85`). This is the GPU runtime, owned by INIX-596..598, not
  LaunchServices.
- **`actool` stops in `ibtoold`, before any `.car`.** Run with `lsd` up and Icon Composer registered
  (`artifacts/inix-670/actool-ibtoold.txt`), `actool` starts `ibtoold`. `ibtoold` reports CoreSimulatorService as
  unavailable, which is expected and not fatal, and then dies with SIGTRAP (status `0x85`). It does so after
  `psynch_rw_rdlock` (BSD syscall 306) returns `ENOTSUP`. That is a contended pthread read-write lock. Supporting it
  means implementing XNU's rwlock sequence-word protocol in `dxrun`, which is a row of its own. It is not done here,
  because the next step, `icrtool`, would stop at the same Metal wall anyway. No render-tree output
  (`RB_PRINT_TREE`) and no `.car` are produced.
- **MIG 4822 is a different routine.** It still appears once per process as unimplemented, and nothing fails on
  it. It is not `make_memory_entry`, which is 4817.
- **`lsd`'s own boot seed still skips nested apps.** It does not descend into `Xcode_27.app/Contents/Applications`
  (INIX-666). `lsregister -f` registers Icon Composer explicitly, and that registration persists in `lsd`'s store
  for the clients that follow.

## Regression

- `go test ./scripts/darwinuser/machbroker/`: ok. Includes the new `broker670_test.go`.
- INIX-659 fixtures under the broker with the final `dxrun`: `brokerfeat: ok`, `ipcpair: ok`.
- `flags666: ok`.

## Reproduce

```sh
# as INIX-666, plus DXRUN_LAUNCHD naming lshost's path
LS=/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister
IC="/Applications/Xcode_27.app/Contents/Applications/Icon Composer.app"
DXRUN=$W/bin/dxrun DXROOT=$DXROOT DXRUN_LAUNCHD=$W/t/lshost LSHOST_QUIET=1 LSHOST_AFTER=6 \
  sh scripts/darwinuser/broker.sh sh scripts/darwinuser/run.sh 900 \
    $W/t/lshost /usr/libexec/lsd -- "$LS" -v -f "$IC" -- "$LS" -dump   # 1202 Type units, com.apple.iconcomposer.icon
```
