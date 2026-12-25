# 10.INIX-931: the forkrace hang (26 Nov 2026)

Main CI run 45633033372 on 695f59e65: forkrace HANG at fork 99.

## Cause
A stuck fork child waits before exec on a lock of qemu-user itself (util/path.c, taken in each openat that names a path). Another guest thread held it at the fork. These are the stack dumps of two stuck children (host pids, read as the parent of the loop):

```
thread 1037565 pc _end @ ??:0:0
  futex object: lock 6091424 48 ??:?
  [sp+32] qemu_mutex_lock_impl @ util/qemu-thread-posix.c:110:8
  [sp+64] path @ util/path.c:47:9
  [sp+144] do_guest_openat @ linux-user/syscall.c:695:1
  [sp+192] do_syscall1.isra.0 @ linux-user/syscall.c:9904:15
  [sp+224] tcg_optimize @ tcg/optimize.c:192:5
  [sp+288] tcg_emit_op @ tcg/tcg.c:3520:16
  [sp+304] tcg_gen_op3 @ tcg/tcg-op.c:61:20
  [sp+392] tcg_out_movi_int @ tcg/tcg.c:321:24
  [sp+464] tcg_out_pool_finalize @ tcg/tcg.c:820:12
  [sp+928] tb_link_page @ accel/tcg/tb-maint.c:1004:8
```

The first dump (qemu without symbols) shows the same state: main thread in futex wait on a qemu lock, only the RCU thread besides.

## Fix
QEMU_LD_PREFIX=/ makes path() return before the lock. gdb on the lock line during one forkrace run: 158 hits without the variable, 0 with it. The default prefix directory does not exist here, so no name changes.

## Proof
- Before the fix: hangs at fork 85, 224, 68 and 189 in four runs (in all, about 1 hang per 10000 to 25000 forks, with a private darwin session).
- After the fix: forkrace 2000 forks, 10 busy threads, private darwin session, 8 loops in parallel:
    e run 1 rc=0 wall=3460 forkrace: ok 2000 forks, 10 busy threads, 3457.0 s
    c run 1 rc=0 wall=3805 forkrace: ok 2000 forks, 10 busy threads, 3801.5 s
    g run 1 rc=0 wall=3818 forkrace: ok 2000 forks, 10 busy threads, 3815.1 s
    b run 1 rc=0 wall=3795 forkrace: ok 2000 forks, 10 busy threads, 3791.3 s
    d run 1 rc=0 wall=3797 forkrace: ok 2000 forks, 10 busy threads, 3793.6 s
    f run 1 rc=0 wall=3795 forkrace: ok 2000 forks, 10 busy threads, 3791.6 s
    h run 1 rc=0 wall=3465 forkrace: ok 2000 forks, 10 busy threads, 3460.8 s
    a run 1 rc=0 wall=3818 forkrace: ok 2000 forks, 10 busy threads, 3814.4 s
- Opus 5.5 review: no blocking finding; qemu 11.1.3 linux-user: path() is the only global lock of syscall emulation that fork does not take.
