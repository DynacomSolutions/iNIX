# 10.INIX-842: work_interval_ctl under dxrun (SpringBoard's 'Failed to create work interval')

## Symptom
R3 run 39: SpringBoard aborted with NSInternalInconsistencyException 'Failed to create work interval'. The stack was UIKitCore
`_UIQOSProcessingBegin` ← `schedulerStepScheduledMainSectionBegin` ← UpdateCycle `UC::DriverCore::continueProcessing`, on the main run
loop. The traced call was `work_interval_ctl` (BSD 499), op 0x4 (CREATE2), id argument 0, a 16-byte parameter block. It returned
ENOSYS, because dxrun returned -78 for `DS_work_interval_ctl`.

## Fix
`scripts/darwinuser/dxrun/workint.c`. **No scheduler effect; results match the Mac.** dxrun has no scheduler, so a work interval is only
a record: its id, flags, port and the threads that joined it. Operation and flag names are from XNU `bsd/sys/work_interval.h`. Every
result comes from Mac oracle runs on xcode27 (43686088283, 43686615791, 43687081802, 43687502699, 43688403294, 43689624930), in
`examples/cargo-apple-probe/tests/work_interval.rs`.

| Op | Block | Mac (and dxrun) |
|---|---|---|
| CREATE2 (4) | `work_interval_create_params` {u64 id, u32 port, u32 flags}, 16 bytes; id, port and flags out | Without the `com.apple.private.kernel.work-interval` entitlement and without `UNRESTRICTED` (0x4): EPERM, except type CA_CLIENT (UIKit's interval), which needs neither. `UNRESTRICTED` without `GROUP` (0x2), or a type other than DEFAULT, COREAUDIO or CA_CLIENT: EINVAL. Unknown flags, or `ENABLE_AUTO_JOIN` (0x8): EINVAL. CA_CLIENT with `GROUP`, or a second CA_CLIENT interval in the task: EALREADY. Not joinable while the thread is already in one: EALREADY. Other lengths or no block: EINVAL. Success: a nonzero id, flags out as passed. A joinable interval returns a port (a send right); one that is not joinable has no port, and the creating thread is in it. |
| JOIN (5) | port name in the id argument; 0 leaves | 0. A bad port: EINVAL. A COREAUDIO interval: EINVAL, because XNU takes realtime threads only and dxrun has none. |
| NOTIFY (3) | `work_interval_notification`, 40 bytes | 0 from a thread in the interval; otherwise, or with a short block: EINVAL |
| DESTROY (2) | id; no block | 0 from a thread in the interval named (it leaves); otherwise, or id 0: EINVAL |
| GET_FLAGS (9) | port name in the id argument; the 16-byte create block, `wicp_create_flags` out | 0. A bad port, the port in the block instead, or a 4-byte block: EINVAL |
| SET_NAME (0xa) | name | EINVAL for a 64-byte name, the only form recorded |
| CREATE (1, deprecated), unknown ops | | ENOTSUP |

dxrun reads the entitlement from the program's code signature (`dx_cs_entitled`, bsd.c: the slot 5 blob only, not a simulator binary's `__TEXT,__entitlements` section; no caller needs that now, see below). A joinable interval's port is a new
kernel-object port kind (`P_WORKINTERVAL`, mach.c), destroyed with its last send right, like a fileport.

## SpringBoard's flags (observed)
R3 run 40, with the trace dxrun writes for every CREATE2 block (SpringBoard pid 3783588, the only `work_interval_ctl` call in the run):
```
[3783588] work_interval_ctl(499) 0x4 0x0 0x7fb47ce5f4d0 0x10 lr 0x30c318d98
dxrun: work_interval_ctl CREATE2 flags 0x30000000 (type 3) id-in 0x0 port-in 0x0
[3783588]   -> errno 1
```
Flags 0x30000000: type 3, `WORK_INTERVAL_TYPE_CA_CLIENT`, with no other flag (not joinable, no group, not unrestricted). dxrun gave
EPERM, so SpringBoard aborted.

It is not an entitlement. SpringBoard in the simulator runtime carries 543 entitlement keys in its `__TEXT,__entitlements` section; the
code signature's entitlements blob (slot 5) has none, and the DER blob (slot 7) none. Neither form has
`com.apple.private.kernel.work-interval`. The Mac record shows why it does not need it: from an unentitled test binary, CA_CLIENT on its
own is created (Mac run 43689624930: id, no port, flags out 0x30000000, the creating thread is in it), and a second CA_CLIENT in the same
process is EALREADY. The Mac's own simulator SpringBoard could not be read on the xcode27 runner (no simulator runtime at
`/Library/Developer/CoreSimulator/Volumes/*/…/SpringBoard.app`); the CA_CLIENT record makes it unnecessary. dxrun now allows CA_CLIENT
without the entitlement when `UNRESTRICTED` is not set (with it, the unrestricted rules apply).

Confirmed in R3 run 41 with this fix: SpringBoard's CREATE2 flags 0x30000000 -> id 0x1 port 0x0 (the trace line
`dxrun: work_interval_ctl CREATE2 -> id 0x1 port 0x0`), and "Failed to create work interval" is gone.

## Other calls R3 run 39 saw unimplemented (no failure)
| BSD | Call, as run 39 made it | Mac | dxrun | Callers |
|---|---|---|---|---|
| 38 | `crossarch_trap(0)`, 3 times, from dyld | ENOTSUP | ENOSYS | Both are a failure; dyld goes on. Not implemented. |
| 186 | `thread_selfcounts(1 = THSC_CPI, buf, 16)`, twice, from libsystem | -1, ENOTSUP (no counts) | ENOSYS | Both are a failure. Not implemented. |
| 545 | `proc_info_extended_id(PIDINFO, pid, PROC_PIDPATHINFO, by pid version)`, 22 times (`proc_pidpath_audittoken`) | 0, the program's path | ENOSYS | The Mac returns something callers can use (the path of a process by its audit token). Nothing failed yet, so it is not implemented here. It is the first to implement if a caller fails. |
