## dxrun: no lock held across fork (10.INIX-827)

**Bug.** `fork` and `posix_spawn` in dxrun are a raw `clone` of a process with many threads. The child gets only the calling thread. If another thread holds a dxrun lock at that moment, the lock stays held in the child for ever. The child takes some of these locks before it reaches `exec`, so it blocks at zero CPU. It also keeps every descriptor it inherited, including other threads' pipe ends (close-on-exec acts only at exec), so their readers never see EOF either.

**Where it showed.** a consumer's `tools/secure-fs` adversarial suite with default test threads: about 22 of 33 tests hung for the whole 40-minute cap. Its `flock` tests set `pre_exec`, which makes Rust's `Command` fork instead of `posix_spawn`. One stuck child before `exec` held about 30 pipe ends of other tests' children, so clone, pinned-read and symlink tests hung with it. It needs the timing of a busy host: <ci-node> at load 300 to 400 hung the suite in 1 of 3 to 4 runs. The failing renames of 10.INIX-786 only change the timing.

**Evidence** (<ci-node>, black-box, own scratch):
- Snapshot of a hung suite run: a child of the test process still had the test binary's command line (it never reached `exec`), with both threads in `futex_do_wait` and about 30 pipe ends open.
- A diagnostic build that lists the locks held at each `clone`: the one fork that hung was the one where `ipc` (the Mach IPC table) was held.
- A diagnostic build that logs every lock a fork child takes before `exec`: `ipc`, `alock`, `valock`, `kql`. A hung child's last attempt was on a lock still held from the fork (state 1).

**Fix** (`spawn.c` `fork_locks`, `fork_unlocks`):
1. **Proven set, taken in the parent around the clone** and released in both parent and child, as `pthread_atfork` handlers do for a C library: `kql` (kevent tables), `ipc` (Mach IPC table), `inolock` (inode-to-path table), `alock` (allocator), `valock` (address-space cursor). These are the locks a fork child was seen to take before `exec`: libSystem's fork-child set-up makes Mach traps, maps memory and uses kevent, and the `posix_spawn` file actions open files.
2. **Lock order** (in `dx.h`): `kql` → `ipc` → `inolock` → `alock` → `valock`. A nesting analysis of every `dx_lock` critical section, including the functions called inside it, found only these nestings among the five: `kql` nests `ipc` and `alock`; `ipc` and `inolock` each nest `alock`. `ipc` and `inolock` are never held together, no path takes `kql` under another of the five, and `valock` nests none and is taken under none. Other locks nest into `ipc` (`tlock`, `wqlock`, …), but the forking thread holds none of them at the clone (fork comes straight from syscall entry), so they cannot form a cycle with this order. Taking all locks is not possible: the rest of the graph has cycles (for example `ipc` and `bk_rpc` both ways).
3. **Backstop for every other lock.** Every `dx_lock_t` is now declared with `DX_LOCK(name)` (or registered with `DX_LOCKREF`) and listed by name in the `dx_locks` section: 22 locks. In the child, after releasing the proven set, `dx_fork_reset_locks` resets any registered lock that is still held and writes `dxrun: fork: reset held lock <name>` to the trace (`DXRUN_TRACE=1`). A lock the proven set misses becomes a logged event instead of a permanent hang, and the trace line names the lock to add.
   - **Risk:** a reset lock may guard data that the vanished thread left half updated. That is why the locks the child really uses are taken in the parent, not reset. The backstop is for locks the child is not expected to need.

**Locks outside the proven set, and why the child does not need them before `exec`:**

| Lock | Guards | Why not needed between clone and exec |
|---|---|---|
| `tlock` | thread list | `dx_self` finds the thread from its signal stack header first; the list is a fallback |
| `wqlock` | workqueue | workqueue threads are not started in the child before exec |
| `psy_l`, `ulock_l`, `rw_l` | psynch, ulock and rwlock wait tables | only blocking waits use them; libSystem resets its own locks in the child without waiting |
| `iolock` | IOKit registry stand-in | no IOKit call before exec |
| `packlock` | getattrlist buffer | no getattrlist before exec |
| `necp_lock` | network policy stand-in | no socket set-up before exec |
| `bk_rpc`, `bk_evl` | machbroker connection | `dx_broker_forked` makes the child's own connection |
| `shlock` | cross-task shared memory | used only by another task's `mach_vm_remap` |
| `rtl`, `rts[0..3].gl` | debugger tasks | only under `DXRUN_TASKPORTS` debugging |
| `dx_va_prot` lock | `/proc/self/maps` buffer | only from `mach_vm_remap` copies and cross-task sharing |

The fork-child lock log above showed none of these in the child before `exec`. The backstop covers any of them that a future path does use.

**Not covered:** a fork child that keeps running Darwin code without `exec`. Its threads (kevent manager, workqueue, broker events) do not exist in the child. That is a wider gap, and nothing has needed it so far.

**Regression check:** `scripts/darwinuser/fixtures/forkrace.c`. Ten threads keep every lock family busy (files, Mach ports, kevent, contended mutex and condition variable, `os_unfair_lock`, rwlock, thread create, mmap, dispatch, getattrlist) while the main thread forks; each child does what Rust's child does (signal reset, `pre_exec`'s `fcntl`/`dup2`) and then `exec`s. It is in `examples/consumer-ci/check.sh` step 5 (lane `build`): 100 forks, a limit of 300 s. Without the fix the check fails within the first two forks, so 100 forks keep a wide margin and take about 40 s.
- main dxrun: hung within forks 0 to 3 in all three wide runs, and within forks 3 to 78 with 8 threads.
- Rebased on main of 25 Nov 2026 (after 10.INIX-907 and the psynch rewrite), 100 forks, 10 threads: main dxrun hung at fork 0, 0, 1 and 1 (4 of 4 runs, 22 to 24 s); this branch passed 3 of 3 (33 to 42 s). Records: `forkrace-verify.txt`.
- this branch: 8 of 8 runs passed, 1,000 forks each, with no lock reset (2 wide runs under the reset-logging diagnostic, 3 with 8 threads, 3 wide).
- consumer secure-fs adversarial suite (default threads, no broker, this branch with 786): 33/33 in 3 of 3 runs, 20 to 34 s. Not repeated under load (the original hang needed <ci-node> at load 300 to 400); forkrace forces the same race without load.
