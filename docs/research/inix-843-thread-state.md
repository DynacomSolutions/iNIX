# 10.INIX-843: thread_suspend, thread_get_state and thread_resume under dxrun

From R3 run 40 (14.INIX-809): 12,884 MIG 3603 `thread_get_state` calls, all ARM_THREAD_STATE64 with count 68, that dxrun answered
MIG_BAD_ID (SpringBoard's crash-report thread walk among them). dxrun also answered `thread_suspend` and `thread_resume` (3605, 3606)
with success and did not stop the thread.

## Mac record

`fixtures/tstate843.c`, run by `tstate843_mac.sh` on the Mac's macOS 26.5 host and in its iOS 27.0 simulator
(`artifacts/inix-843/mac-oracle-ts-43690277165.txt`; a second run, `mac-oracle-ts-43690686154.txt`, shows which values change from run
to run). OBSERVED:

- ARM_THREAD_STATE64 (6) of a suspended thread: count 68, x0-x28, fp, lr, sp, pc as the thread had them; cpsr its NZCV with SSBS (bit 12,
  0x1000) set; flags 0x1 (`__DARWIN_ARM_THREAD_STATE64_FLAGS_NO_PTRAUTH`, an arm64 process). A count over 68 answers 68 and leaves the
  rest of the buffer; a count under 68, a count 0, THREAD_STATE_NONE and an unknown flavour: KERN_INVALID_ARGUMENT (4), count untouched.
- ARM_UNIFIED_THREAD_STATE (1): count 70, header {6, 68}, then the 64-bit state. ARM_NEON_STATE64 (17): count 132, q0-q31, fpsr, fpcr.
  ARM_DEBUG_STATE64 (15): count 130, zeros. ARM_EXCEPTION_STATE64 (7): count 4, the thread's last exception, a stale value that changes
  between runs: an svc (esr 0x56000080), a data abort (0x9200004f), an instruction abort (0x82000007).
- A running thread, not suspended: the read succeeds (the kernel stops it for the read), and it runs on.
- Suspend counts: two suspends need two resumes; a resume at count 0: KERN_FAILURE (5).
- A thread blocked in a mach_msg receive: its state is the call's (x16 -47, x0 the message buffer); suspending it does not interrupt the
  receive: a message sent while it is suspended is received (kr 0) once it is resumed.
- A workqueue thread: running a block it stops and reads like any thread; idle in the pool, x16 368 (workq_kernreturn) or -27, host and
  simulator swapping between the two runs.
- A task_threads walk (suspend, read, resume each other thread): all 0. The calling thread: its own state, x16 -47.
- A thread that has exited: MACH_SEND_INVALID_DEST (0x10000003) for thread_get_state and thread_suspend (its port is dead).

## dxrun

- `thread_suspend` sends the thread a Linux real-time signal (40) that no guest mask can block (signal.c maps Darwin signals 1-31 only).
  In Darwin code the handler holds the thread, every signal blocked, until its count is 0; its interrupted context is the guest's
  registers. Inside a Darwin system call the handler publishes the call's entry context and returns; the call holds the thread at its exit
  if it is still suspended (as XNU stops a thread at its return to user mode). A blocked call stays blocked and is not interrupted.
- Each Darwin system call records its guest context in the thread (trap.c), found from the signal frame's `uc_stack` (dxrun's aligned
  altstack; a guest sigaltstack is only recorded), without a system call of its own.
- A workqueue thread enters Darwin code by a jump out of `workq_kernreturn` that does not return through trap.c: `wq_run` holds it there
  if suspended and clears that call's context. A workqueue thread that has not run Darwin code yet has no Darwin context; it cannot start
  without passing that point, so it counts as stopped and its state is zeros (INFERRED, NOT OBSERVED: XNU zeroes a new thread's saved state).
- In dxrun's own code outside a call (thread start, guest-signal delivery) the signal is sent again every 2 ms. `thread_suspend` waits
  until the thread is held, however long, and after 3 s logs one line every 3 s: `dxrun: thread_suspend: tid N (port P) not stopped after S
  s; its last call C; last in dxrun code at pc X`.
- `thread_get_state` of another thread that is not suspended suspends it for the read, as XNU does. NEON from the frame's FPSIMD record.
  ARM_EXCEPTION_STATE64: the svc (0x56000080) for a thread that has made a Darwin call, else zeros (INFERRED: a stale value on the Mac).
- A thread's tid is set at clone time, so one created and not started yet is found.

KNOWN differences (`tstate843_eq.py`): the instruction before a stopped call's pc is `brk` under dxrun (it rewrites svc), `svc #0x80` on
the Mac. Not compared, as they change between two Mac runs: the esr value and an idle workqueue thread's x16 (dxrun gives the svc and 368).
The second run's "running after the read no" was the fixture's 50 ms sample on a busy Mac VM; the fixture now waits up to 1 s.

## Test

`tstate843_linux.sh OUT`: the fixture as a macOS program (darwin-run) and an iOS simulator program (sim-run), compared with the Mac
record. On main's dxrun: host 1 EQ, 36 DIFF; sim 1 EQ, 36 DIFF. With this change: host 35 EQ, 2 KNOWN, 0 DIFF; sim 33 EQ, 4 KNOWN, 0 DIFF (against 43690277165).

Lane (<ci-node>): R2 lane (rbs738, backboardd and runningboardd) with this dxrun and lshost from main's source: 31 EQ, 1 KNOWN, 0 DIFF, no
crash, no "not stopped" line. (With the older installed lshost both main's dxrun and this one give the same 1 DIFF, 0x2ce unanswered.)
