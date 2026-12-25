# INIX-705: cross-process task ports in dxrun, so debugserver can launch and attach

Row 10.INIX-705 follows 10.INIX-703, which refused lldb `process launch`: debugserver needs another process's task port, and dxrun had none. Each Darwin process under dxrun is its own Linux process (its own qemu-aarch64), so one dxrun cannot reach another's threads or memory by itself.

Result:

1. **lldb debugs a program under dxrun as on the Mac.** Xcode 27's lldb (lldb-2103.0.34.103, unchanged) runs these batch commands on the committed test program `docs/research/artifacts/inix-705/dbg705` (arm64, with its dSYM and source):
   - `b main`, `process launch`, `register read pc`, `next`, `frame variable value`, `next`, `frame variable value argc`, `si`, `register read pc`, `process continue`.

   Every command's output equals the Mac's, as do the "target create" lines: **22 of 22** outputs over the 2 committed runs (`dx-lldb705.txt` against `mac-lldb705.txt`, Mac run 42130746849, xcode27 runner), and 88 of 88 over 8 more local runs. This covers the breakpoint stop with the `com.apple.main-thread` queue, the source listing, the register and variable values, both step-overs, the instruction step, the program's own output (`value=42 sq=1764`) and the exit status. The rc is 0 on both.
2. **Opt-in.** Everything is behind `DXRUN_TASKPORTS=1`. Without it, dxrun behaves as before: lldb's `process launch` still ends with `error: failed to send the handshake ack`.
3. **One module.** The task-port layer is `scripts/darwinuser/dxrun/dbg.c`. 10.INIX-708 can build on it (section 5).
4. **stderr equal too, since 10.INIX-709.** Under 705's root, lldb's embedded Python printed its path configuration and `NameError` lines on stderr: the root's `Python3.framework` had no standard library. The Mac's stderr is empty. 10.INIX-709 added the standard library and `/usr/share/terminfo` to the root lists, and the comparison now counts stderr: **24 of 24** outputs over the 2 committed runs (`docs/research/inix-709-lldb-python-stdlib.md`).

Black-box: lldb, debugserver, dyld and the libraries run as Apple ships them. Nothing of Apple's was disassembled, decompiled or patched. The design comes from XNU's open-source `osfmk` and `bsd` trees, the public Mach headers and MIG definitions (`mach/task.defs`, `thread_act.defs`, `mach_vm.defs`, `mach_exc.defs`, `mach/arm/thread_status.h`), LLVM's open-source lldb and debugserver (`tools/debugserver/source/MacOSX/*`), dyld's open-source `libdyld/dyld_process_info.cpp`, and qemu's gdbstub. debugserver's own log (`LLDB_DEBUGSERVER_LOG_FILE`) showed each call it made, on both sides.

## 1. How lldb launches a program on macOS

These steps were read from LLVM's sources and seen in debugserver's log on the Mac:

1. lldb posix_spawns the program with `POSIX_SPAWN_START_SUSPENDED`, then starts debugserver (`--native-regs --setsid --fd=N`, over a socketpair) and sends it `vAttach;<pid>`.
2. debugserver (`MachTask::StartExceptionThread`, `MachProcess::AttachForDebug`) calls, in order:
   - `task_for_pid`;
   - `task_info(TASK_BASIC_INFO)`;
   - `task_get_exception_ports`, then `task_set_exception_ports` with `EXCEPTION_DEFAULT | MACH_EXCEPTION_CODES` on a port of its own;
   - `ptrace(PT_ATTACHEXC)`.
3. XNU (`bsd/kern/mach_process.c`): a task that is stopped gets `SIGSTOP` and a `task_resume`. The first exception is therefore `EXC_SOFTWARE`/`EXC_SOFT_SIGNAL` with signal 17.
4. On each exception, debugserver suspends the task and reads the threads, their states and memory. It writes breakpoints (`mach_vm_protect`, `mach_vm_write`, `vm_machine_attribute`, then a read-back to verify). To resume it calls `ptrace(PT_THUPDATE)`, replies to the exception and calls `task_resume`.
5. lldb finds the images through debugserver's `jGetLoadedDynamicLibrariesInfos`. That uses dyld's `_dyld_process_info_create` in debugserver's own process. For a task that has not run yet, it walks the target's regions with `mach_vm_region` and maps headers with `mach_vm_remap_new`.
6. lldb then sets its breakpoint on dyld's `lldb_image_notifier`.

## 2. The design

**The inferior.** When the parent has `DXRUN_TASKPORTS=1`, a `START_SUSPENDED` child runs under qemu's gdb stub (`spawn.c`):

- qemu gets `-g $DXRUN_TMP/gdb.<pid>` (10.INIX-902: `DXRUN_TMP` is the run folder, `$TMPDIR/dxrun.<pid>` or the caller's; when that path is too long for a socket name, a short link to the folder, `$XDG_RUNTIME_DIR/dxrun-sun/<hash>/gdb.<pid>`). Without `TMPDIR` and `DXRUN_TMP` it is `/tmp/dxrun-gdb.<pid>` as before;
- the child's dxrun gets `DXRUN_GDBSTOP=1`, which is not passed on further.

When dyld and the program are mapped, just before entering dyld, that dxrun records the entry pc and sp, and `dyld_all_image_infos`, in a global (`dx_dbginfo`). It then raises SIGTRAP on itself (`dx_dbg_entry_stop`). This is the suspended task of XNU's `posix_spawn` (`kern_exec.c`: `SSTOP`, `task_suspend_internal`).

**The debugger.** `task_for_pid` of that pid connects to the stub and runs the inferior to its entry stop. It then hands out a task port of a new kernel-object kind (`P_RTASK`; thread ports are `P_RTHREAD`, exception reply ports `P_EXCREPLY`). Mach messages to these ports go to `dx_dbg_server` in the caller's own dxrun, which answers them through the gdb remote protocol:

| Mach call (MIG id) | gdb remote packets |
|---|---|
| `task_threads` (3402), `thread_info` (3612) | memory reads of the inferior dxrun's thread list. dxrun is one fixed-address image, so `dx_threads_head` is at the same address in every process. |
| `thread_get_state` / `thread_set_state` (3603/3604) | `Hg`, `g`, `P`. ARM_THREAD_STATE64 with `NO_PTRAUTH`; NEON from SVE z0-z31 and fpsr/fpcr (regs 34-67). The debug state (MDSCR_EL1.SS) is kept and becomes a `vCont;s`. |
| THREAD_IDENTIFIER_INFO | the thread pointer, from TPIDR_EL0 (`org.gnu.gdb.aarch64.tls`), plus the dispatch queue offset that libpthread registered (`bsdthread_register`), as `thread_dispatchqaddr` does. |
| `mach_vm_read`, `_overwrite`, `_write` (4804/4808/4806) | `m` / `M` in 1 KiB pieces. qemu writes read-only text and drops stale translations. |
| `mach_vm_region`, `_recurse` (4816/4815) | `vFile:open/pread` of the guest's `/proc/self/maps`, with dxrun's own image left out. |
| `task_suspend`/`resume` (3407/3408), the exception reply (2505) | `vCont` once the task's suspend count is 0 and no exception is waiting for its reply. A stop of a running task is a host SIGINT to the qemu, because qemu-user ignores 0x03. |
| `task_info`, exception ports, `vm_machine_attribute`, policy calls | answered locally. |

**Exceptions.** A stop becomes a `mach_exception_raise` message (id 2405, or 2401 without `MACH_EXCEPTION_CODES`) on the task's exception port, delivered by `dx_kmsg_send`:

- a `brk` gives `EXC_BREAKPOINT` with codes `{EXC_ARM_BREAKPOINT, pc}`;
- a single step gives `{EXC_ARM_BREAKPOINT, 0}`;
- other signals give `EXC_SOFTWARE`/`EXC_SOFT_SIGNAL`.

The inferior's own dxrun signals go straight back to the thread with `vCont;C`: Darwin svc on the trampoline (SIGTRAP), syscall user dispatch (SIGSYS), SIGPWR dumps. qemu's stub has no `QPassSignals`, so each of these costs a round trip. A debugged program runs at about 9 s per lldb session here.

**ptrace and wait** (`bsd.c`, `kevent.c`):

- `PT_ATTACHEXC` posts the SIGSTOP exception;
- `PT_THUPDATE` names the signal a thread gets when it runs again;
- `PT_KILL` and `PT_DETACH` are served;
- `wait4` and `EVFILT_PROC` of the debugged pid give the stub's exit status. debugserver is not the inferior's parent under Linux.

**Supporting calls, also only under `DXRUN_TASKPORTS=1`:**

- AF_UNIX `sendto`/`recvfrom`/`get`/`setsockopt` (`SO_NOSIGPIPE`)/`getsockname`/`getpeername`: lldb's socketpair to debugserver;
- `TIOCPTYGRANT`/`TIOCPTYUNLK`/`TIOCPTYGNAME`: lldb gives the program a terminal and prints its output;
- `sysctl.proc_cputype`: debugserver's pointer size, needed for the queue name;
- `pid_for_task` of a remote task port;
- `mach_vm_remap` / `mach_vm_remap_new` (4813/4821) from a remote task, as a copy.

## 3. Measurement

- `python3 -I scripts/darwinuser/lldb705.py compare docs/research/artifacts/inix-705/mac-lldb705.txt docs/research/artifacts/inix-705/dx-lldb705.txt`: **22/22 equal** on 705's root; 24/24 with stderr since 10.INIX-709.
- `lldb705.py selftest`: the normaliser keeps register values; four broken copies are caught (queue name, variable value, program output, stop pc).
- Normalised before comparing:
  - the pid;
  - the program's directory (the Mac job's `mktemp -d` against dxrun's `/tmp/w705`);
  - the argv address in frame lines (the Mac's stack is at `0x16fdf...`; dxrun's stack is mmapped high);
  - carriage returns.
- The harness clears `LANG`, as on the Mac runner. With a UTF-8 `LANG`, lldb indents frame lines one column more for its hidden-frame marker (`Terminal::SupportsUnicode` in LLVM's lldb). That is a host setting, not a dxrun difference.
- The test program is rebuilt byte for byte by `lldb705.py build` (clang 23.1.4, ld64.lld, dsymutil, the root's MacOSX27.0.sdk). Its debug map names `/var/tmp/inix-705/src/dbg705.o`, so the build works there by default.

## 4. Limits

- **One stopped thread at a time.** qemu-user's stub is all-stop. A thread that debugserver suspends with `thread_suspend` still runs when the task runs. The test program is single-threaded.
- **Stepping over a Darwin svc** runs on to the next stop: the trap is passed back with a continue, not a step.
- **No interrupt of a running task from lldb** (`process interrupt`). It was not exercised. `task_suspend` of a running task works by SIGINT.
- **Attach to a process that was not started suspended** (`process attach --pid`) is refused: only a `START_SUSPENDED` child runs under the stub.
- **stderr:** equal since 10.INIX-709 (result 4).
- **The stack address differs from the Mac's.** The comparison normalises it.

## 5. For 10.INIX-708

`dbg.c` is the one place where another process's task port lives. Reusable entry points:

- `dx_dbg_task_for_pid(pid, &name)`;
- `dx_dbg_pid(task)`, behind `pid_for_task`;
- `dx_dbg_read(task, addr, buf, n)`, a copy from the task's memory, which stops and resumes a running task around the read. `mach_vm_remap(_new)` from a remote task already uses it.
- In `mach.c`:
  - `dx_kport_new(kind, obj)` and `dx_kport_obj(name, kind)` for kernel-object ports of the new kinds;
  - `dx_port_addref`, `dx_port_take` and `dx_port_release` for rights;
  - `dx_kmsg_send` to send a kernel-made message with descriptors.

Not done here:

- a task port travelling through machbroker (dxrun still drops kernel-object rights to `MACH_PORT_NULL` there);
- shared (not copied) cross-process `mach_vm_map`;
- `task_create_identity_token` (MIG 3457) and `task_identity_token_get_task_port` (3458).

## Files

- `scripts/darwinuser/dxrun/dbg.c`: the module.
- Hooks in:
  - `mach.c`: the port kinds, `task_for_pid`, `pid_for_task`, remap, `dx_kmsg_send`;
  - `spawn.c`: the stub for START_SUSPENDED children;
  - `main.c`: `DXRUN_TASKPORTS`, `DXRUN_GDBSTOP`, the entry stop;
  - `bsd.c`: ptrace, wait4, AF_UNIX, pty ioctls;
  - `kevent.c`: `EVFILT_PROC`;
  - `misc.c`: `sysctl.proc_cputype`;
  - `thread.c`: the thread list head and the dispatch queue offset.
- `scripts/darwinuser/lldb705.py` (build, run, extract, compare, selftest) and `scripts/darwinuser/lldb705_mac.sh` (the Mac half, from `scripts/signing/vm_arm64e_pac.sh`).
- Evidence in `docs/research/artifacts/inix-705/`:
  - `mac-lldb705.txt`: Mac run 42130746849;
  - `dx-lldb705.txt`: dxrun, 2 runs (re-run by 10.INIX-709 on the root with Python's standard library);
  - `dbg705`, its dSYM and `dbg705.c`.
- Also fixed on this row, with the default unchanged: lldb's "Current executable set to" line showed the host root path. dxrun now hands a `PWD` under the root to Darwin as a Darwin path (`main.c`). It also fixed lost psynch and ulock wake-ups that hung or crashed lldb's start-up (`thread.c`).
