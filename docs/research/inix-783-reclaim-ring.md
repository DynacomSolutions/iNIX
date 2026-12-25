# 10.INIX-783: the mach_vm deferred reclamation ring under dxrun

## The gap

With isatty right (10.INIX-777), each macOS program whose stderr is a terminal printed

    malloc: xzm: failed to initialize deferred reclamation buffer [16081] (ipc/mig) bad request message ID

libmalloc's xzm asks for a deferred reclamation ring at start-up, through `mach_vm_reclaim_ring_allocate` in libsystem_kernel, which
sends MIG `mach_vm` 4822 (`mach_vm_deferred_reclamation_buffer_allocate`) with `initial_capacity` 0x3f8 and `max_capacity` 0x4003f8.
dxrun answered MIG_BAD_ID. Without a ring xzm frees at once; behaviour was unaffected, the output was not as on a Mac.

## What the Mac shows

Fixture `scripts/darwinuser/fixtures/reclaim783.c` (raw MIG messages, so no private prototypes), script
`scripts/darwinuser/reclaim783_mac.sh`, records in `docs/research/artifacts/inix-783/` (macOS 26.5, xnu-12377.121.6, iOS 27.0
simulator):

| Case | macOS host | iOS simulator |
|---|---|---|
| accounting trap (-63) on the own task | 0, 0 bytes reclaimed, a deadline set | 0x38 (KERN_NOT_FOUND), outputs untouched |
| accounting trap on another task's port (root, task_for_pid) | 0x10000003 (MACH_SEND_INVALID_DEST) | |
| 4822 from a forked child | killed (SIGKILL) | killed |
| 4822 directly in the process, no fork | killed | killed |
| 4822 on another task's port (root) | the caller is killed | |
| a malloc program on a terminal | no xzm notice | |

The simulator's libmalloc asks for no ring (no 4822 under dxrun's sim-run either), and its trap answers "no ring"; still, any 4822
from a simulator process kills it. On the macOS host every 4822 after libmalloc's own kills the task. So a successful 4822 cannot be
recorded from a test program: the reply layout and the ring protocol come from the code instead.

## The protocol, from libsystem_kernel (macOS 26.5, read under dxrun)

The MIG stubs and the `mach_vm_reclaim_*` library were dumped from the running cache and disassembled (llvm-mc); libmalloc calls the
library through its arm64e auth stubs (`mach_vm_reclaim_ring_allocate`, `try_enter`, `try_cancel`, `query_state`, `ring_flush`,
`ring_resize`, `update_kernel_accounting`).

- MIG ids: 4822 allocate (request 40 bytes: two u32), 4823 flush (36: u32 count), 4826 resize (36: u32 capacity), 4828 query (24:
  no argument). Each success reply is 52 bytes: return code, then two u64. Allocate: the ring address and the first accounting
  deadline. Flush, resize and the trap: bytes reclaimed and the next deadline.
- `mach_vm_reclaim_ring_allocate` checks its arguments before it asks: initial 0 or above max, or max above 0x7ffff8, is refused.
- The ring: +16 u32 capacity and +20 u32 max (the library writes them), +56 last sample, +64 next deadline (the library keeps the
  largest it is given), +72 reclaimable bytes (the library adds each entry's size and takes off what the kernel reclaims), +80 their
  low mark, +88 head, +96 busy, +104 tail (u64 indices), +128 entries of 16 bytes `{u64 address, u32 size, u32 action}`.
  `try_enter` writes at tail and advances it; to take an entry back the library moves tail back to it and checks busy; a cancelled
  entry is zeroed. The kernel reclaims from head: it sets busy, re-reads tail, reclaims the entries below busy and sets head.
- `try_enter` asks for an accounting update once the deadline at +64 has passed.
- libmalloc passes action 1 or 2.

## What dxrun does

`scripts/darwinuser/dxrun/mach.c` (`rr_*`):

- 4822 on the own task: a private anonymous mapping for the max capacity (128 + 16 × max, rounded to 16 KiB), the 52-byte reply.
  A second 4822, or any 4822 from an iOS simulator program (`DYLD_ROOT_PATH`), kills the process (SIGKILL), as on the Mac.
- 4823: reclaims up to N entries from head with the head/busy/tail protocol above; 4826: reclaims all pending entries, then takes
  the new capacity; both reply with the bytes and a deadline.
- Trap -63: MACH_SEND_INVALID_DEST for another task's port, KERN_NOT_FOUND with no ring, else 0, the bytes it reclaimed and a deadline.
- 4828 (query) stays MIG_BAD_ID: nothing in a process asks it.

Inferred, not observed (marked so in the code):

- the kernel reserves the ring for its max capacity (resize returns no address);
- 4822 with initial 0, initial above max or max above 0x7ffff8 is KERN_INVALID_ARGUMENT (the library never sends it);
- action 1 is `VM_RECLAIM_FREE` (contents dropped, range kept: `MADV_DONTNEED`), 2 is `VM_RECLAIM_DEALLOCATE` (unmapped);
- the sampling period is 1 s;
- the kernel reclaims on its own only from the accounting trap: all pending entries once the ring counts more than 64 MiB (XNU trims
  under memory pressure, which dxrun does not see); resize reclaims every pending entry first;
- a ring is inherited across fork with the process's memory.

## Test

`bash scripts/darwinuser/reclaim783_linux.sh OUT` (macOS program under darwin-run, iOS simulator program under sim-run), against
`mac-oracle-rc-43696727286.txt`; exit 1 on any difference:

| dxrun | Result |
|---|---|
| main | 1 EQ, 5 DIFF (4822 MIG_BAD_ID, trap 0x2e, the xzm notice on a terminal, no kill) |
| this change | 6 EQ, 0 DIFF |

The sixth check, `fixtures/reclaim783_stress.c` (4 threads, 16,000 blocks of 16 KiB to 16 MiB with pressure relief), keeps every byte;
under trace it entered about 20 entries, made 3 accounting traps and dxrun reclaimed twice (69 MB, 71 MB).

Not compared: the root child case (dxrun's task_for_pid of a suspended child is refused, 0x5).
