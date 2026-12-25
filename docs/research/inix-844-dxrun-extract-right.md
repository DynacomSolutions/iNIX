# 10.INIX-844: mach_port_extract_right under dxrun (MIG 3215)

## Symptom
R3 run 41: 33 calls of MIG 3215 on the caller's own task port in 5 processes (SpringBoard 28, InputUI 2), all "not implemented" (MIG_BAD_ID,
-303). Both crashes come directly after one:
- SpringBoard: SIGTRAP in BaseBoard `-[_BSActionResponder action_encode:]` (a BSAction with a response handler, encoded for FrontBoard's
  scene client), after `MIG 3215 on task port 0x103 args 0x17503 0x15`.
- InputUI: CoreAnimation `(scheduled)` assertion in `commit_transaction` on its main thread, after `MIG 3215 … args 0x5103 0x15`.

3215 is `mach_port_extract_right(task, name, msgt_name)`: the test calls it by name through libsystem, and on main every call gives
-303. Arguments 0x15 = `MACH_MSG_TYPE_MAKE_SEND_ONCE`.

## What the Mac does (tests/extract_right.rs, Mac oracle run 43691208381 on xcode27)
The task is the caller's own, so the right comes back in the reply into the same name space.

| Name | MAKE_SEND_ONCE | MAKE_SEND | COPY_SEND | MOVE_SEND | MOVE_RECEIVE |
|---|---|---|---|---|---|
| receive right | a new name, send-once (type 0x12) | the same name, now send + receive | KERN_INVALID_RIGHT | KERN_INVALID_RIGHT | the name is freed; a new name with the receive right (type 0x10) |
| receive + send | a new name, send-once | the same name, send refs +1 | the same name, send refs +1 | the same name, refs unchanged | the same name (type 0x10) |
| send only (host port) | KERN_INVALID_RIGHT | KERN_INVALID_RIGHT | the same name, refs +1 | the same name, refs unchanged | KERN_INVALID_RIGHT |
| dead name | KERN_INVALID_RIGHT | KERN_INVALID_RIGHT | MACH_PORT_DEAD; the dead name stays | MACH_PORT_DEAD; the dead name is freed | KERN_INVALID_RIGHT |
| no such name | KERN_INVALID_NAME (all) | | | | |

`mach_port_type(MACH_PORT_DEAD)` is a dead name (0x100000); `mach_port_get_refs(MACH_PORT_DEAD)` is 1 for send and send-once, else
KERN_INVALID_NAME.

## Fix
`scripts/darwinuser/dxrun/mach.c`, MIG 3215, on dxrun's port table: the checks above, then the reply carries the right with the Mac's
disposition (`reply_port1`, which applies it to the same name space as a received message does). MIG 3201, trap 76 (`mach_port_type`)
and MIG 3207 (`mach_port_get_refs`) answer MACH_PORT_DEAD as XNU does. With dxrun's trace on, each call writes
`dxrun: mach_port_extract_right name … msgt … -> kr … name …`.

## Differences from the Mac
These come from dxrun's port table, not from 3215. The test accepts dxrun's form for these cases only.
- **MAKE_SEND_ONCE returns the port's own name.** dxrun keeps a send-once right as a count on the port's name, for every send-once right
  (received reply ports too). The Mac gives a new name. A caller that sends to the returned name with MOVE_SEND_ONCE gets the same result.
- **MOVE_RECEIVE of a receive-only right keeps its name.** On the Mac the name is freed and the right comes back under a new name.
- **A freed name can be reused at once.** dxrun's names have no generation number, so after MOVE_SEND frees a dead name, the next
  allocation can take the same name. On the Mac the old name stays invalid.
