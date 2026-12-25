# 10.INIX-850: pid_suspend, pid_resume and the suspend count under dxrun

R3 run 44: runningboardd's `pid_resume` of the app it spawned with `POSIX_SPAWN_START_SUSPENDED` returned ENOSYS (FrontBoard: "pid_resume() returned unexpected error 78"), and SpringBoard's `task_info` flavour 18 on the app's task was KERN_INVALID_ARGUMENT.

## The Mac

xctest oracle runs 43700031334 (`tests/pid_resume.rs`, an ordinary user) and 43700645176 (`scripts/darwinuser/pidresume850_mac.sh`, user and root), macOS 26.5:

| Call | darwin, user | darwin, root; iOS simulator |
|---|---|---|
| child spawned suspended | stays stopped, suspend count 1 | same |
| `pid_resume` of that child | EPERM, stays stopped | EPERM, stays stopped |
| SIGCONT to that child | runs, count 0 | runs, count 0 |
| `pid_suspend` of a running child | EPERM | 0, count 1; again EPERM |
| `pid_resume` after `pid_suspend` | EPERM | 0, count 0; again EPERM |
| pid 0, pid 1 / no such pid | EPERM / ESRCH | EPERM / ESRCH |
| parent's `waitpid(WUNTRACED)` on the held child | "stopped 0" | "stopped 0" |
| child's SIGCONT handler after a suspend and resume | not run | not run |

runningboardd's `pid_resume` gets EPERM even as root: that is the error FrontBoard expects. SIGCONT starts the app.

## dxrun

- `POSIX_SPAWN_START_SUSPENDED`: the child's dxrun maps the program and dyld and waits for SIGCONT (blocked from its start, so none is lost). `posix_spawn` returns once the child is held: one byte on a pipe the child's dxrun names in `DXRUN_SUSPEND` (written in the child after the clone; written in the parent, two threads spawning at once could cross their pipes and one `posix_spawn` waited for ever).
- The suspend state (spawn hold, `pid_suspend`) is a shared page, a memfd on descriptor 1013 (`ctl.c`). Another process opens it through `/proc/PID/fd/1013`. `pid_suspend` sets its flag and sends real-time signal 41; a thread that takes it in Darwin code, outside a system call, holds every other thread (10.INIX-843's thread hold), then itself, every signal blocked, until `pid_resume` clears the flag. A thread that takes it in a system call or in dxrun's own code (a dxrun lock may be held) sets `pending` in the page and returns: the next thread that returns to Darwin code makes the hold (14.INIX-914), and the asker sends the signal again every 10 ms until the answer. XNU returns from `pid_suspend` when no thread runs user code, and a blocked thread does not: a thread that takes the signal in a system call (or a workqueue thread that has not run Darwin code) stamps the round in the page (`incall`), the handler of the asker's `kill` (it reaches one thread, often the main thread in `mach_msg`) signals every thread not stamped, and the asker succeeds on the answer or when `incall` reaches the thread count that the target publishes in the page. A thread that returns to Darwin code later makes the hold (`pending`). A thread made during or after the hold (`bsdthread_create`, workqueue) waits in `dx_ctl_gate` before it runs Darwin code, as XNU gives a new thread the task's suspend count. A `pid_suspend` right after a `pid_resume` keeps the hold that has not left yet (`holding` and `ack` stay set). The page keeps the round and the stamp count in one 64-bit word, so a stamp never lands in the wrong round. After 5 s without an answer the suspend stays (`pidsusp` and `pending` set), the call returns 0 as XNU's does (it never gives EAGAIN, and never waits for blocked threads) and dxrun logs one line; a thread not held yet stops at its next system call exit, at the gate, in `dx_thread_before_run` or before a Darwin signal handler. No host stop, so no stop or continue reaches `waitpid` or a SIGCONT handler.
- No thread serves the page: under qemu-user, the first thread a forked child creates takes the CPU index of a parent thread the fork dropped, and qemu's plugin aborts on the duplicate (`plugins/core.c` `qemu_plugin_vcpu_init__async`: assertion failed). A control thread in every process made every forked child that creates a thread abort (`tests/process.rs`: `sh` and the pty session).
- `task_info` flavour 18 (and 5): suspend count from the page (spawn hold + `pid_suspend`), sizes and CPU times from `/proc`, policy 1.
- dxrun follows the root column for darwin too (runningboardd runs as root).

## Differences from the Mac

- **`pid_suspend` works where SpringBoard runs (14.INIX-914).** runningboardd `pid_suspend`s an app that holds no FrontBoard assertion. A device with no SpringBoard (`sim-launch` without `--springboard`, the rbs738 lane) has none: a working `pid_suspend` held RBSProbe and the lane lost all 26 probe lines (10.INIX-850, PR #938, sample consumer run 44130424045). `sim-launch` gives such a device (runningboardd spawned, SpringBoard not) `DXRUN_PIDSUSPEND=0` and `pid_suspend` answers ENOSYS there, as before 850; a caller's value wins. Everywhere else `pid_suspend` works as the rows above say. `pid_resume` is unchanged: EPERM for a spawn hold and for a process that is not suspended.
- The parent's `waitpid(WUNTRACED)` reports nothing for the held child; the Mac reports "stopped 0". A host stop would show it, but also a SIGCONT to the program and a continue to the parent.
- darwin, ordinary user: `pid_suspend` and `pid_resume` work as for root (the Mac: EPERM).
- A process whose descriptor 1013 a program closed answers `pid_suspend` with EPERM and has suspend count 0.
