# Start-up timing of many threads under qemu-user (10.INIX-788)

From 10.INIX-757: the consumer app test `transport::tests::pending_websocket_send_is_bounded_by_decoder_health_deadline` passes with 1 to 4
test threads and fails with 8 or more. It needs two 10 ms sleeps inside a 60 ms window while the other network tests start. This row
finds where the time goes. Result: the cause is not in dxrun. qemu-user translates new guest code for one thread at a time. When many
threads run new code at the same moment, each thread waits for the translations of all the others.

## Result

| Possible cause | Result | Evidence |
| --- | --- | --- |
| dxrun timer or wake-up path | not the cause | two 10 ms sleeps take 20.7 to 22.2 ms at N = 1, 4, 8 and 16 (`nanosleep` and `kevent` timeout) |
| dxrun Darwin call path (trap, locks) | not the cause | 300 `getppid` calls between the sleeps, code already translated: window 22.4 to 23.9 ms at every N |
| dxrun thread start-up blocks other threads | not the cause | thread 0 sleeps while the main thread creates 15 more threads (34 ms): its window stays at about 21 ms |
| qemu translation of new code | the cause | each thread runs its own 1/N slice of 4000 new functions: the slice takes as long as all 4000 on one thread, with and without dxrun |

The dxrun thread create costs about 2.1 ms on the creating thread (16 threads: the last starts 34 ms after the first). That cost is serial
on the creator only. While other threads translate code, it goes up to 13 ms: dxrun calls `mmap` for the thread stack and the altstack,
and that `mmap` waits for the same qemu lock as the translations.

## Measurements

<ci-node> (16 CPUs), inix toolset, `$QEMU` (pinned qemu 11.1.3), `-cpu neoverse-n2,pauth-impdef=on`, 21 November 2026. Raw lines are in
`artifacts/inix-788/`. "Window" is from the start of the first sleep to the end of the second. "Middle" is the code between the sleeps.

Darwin program `win788b` under dxrun (`run2-code-dxrun.txt`), maximum over the threads, in ms:

| Middle part | N = 1 | N = 4 | N = 8 | N = 16 |
| --- | --- | --- | --- | --- |
| 4000 new functions, the same on each thread (mode 3) | 77 | 82 to 87 | 92 to 101 | 88 to 94 |
| the same 4000, run once by main first (mode 4) | 1.5 to 1.7 | 1.7 | 1.5 to 2.0 | 1.5 to 2.1 |
| 300 `getppid`, warm (mode 5) | 1.5 | 1.5 to 2.0 | 1.8 to 2.0 | 2.0 to 2.7 |
| own 1/N slice of the 4000 new functions (mode 6) | 67 to 92 | 87 to 97 | 84 to 87 | 34 |

With perfect parallel translation, mode 6 would take about 20 ms at N = 4 and 10 ms at N = 8. At N = 16 the slices are short and the
thread starts spread over about 100 ms, so few slices overlap.

Plain aarch64 Linux program `lnx788` (no dxrun, no libc, raw `clone`) under the same qemu (`run3-linux-no-dxrun.txt`), middle part in ms:

| Middle part | N = 1 | N = 4 | N = 8 | N = 16 |
| --- | --- | --- | --- | --- |
| own 1/N slice (mode 6) | 83 to 110 | 173 to 742 | 128 to 420 | 118 to 1084 |
| all 4000 on each thread (mode 3) | 83 to 95 | 105 to 145 | 114 to 130 | 167 to 420 |

The host had other load during this run, so the spread is wide. In each case the 1/N slice at N = 4 and 8 is never shorter than the
whole set on one thread. The serialisation is in qemu, not in dxrun.

## Why the consumer app test fails

Each tokio test runs a large amount of new code when it starts (runtime build, I/O driver, test body). With 8 or more tests starting
together, this translation queues behind one lock. The test thread wakes from its first sleep, needs code it has not run before (the
timer and send paths), and waits in that queue. The window then exceeds 60 ms. With 1 to 4 test threads the queue is short enough.

In qemu-user the translator runs under the process-wide `mmap_lock`, which the guest's `mmap`, `munmap` and `mprotect` also take. The
measurements agree with this (translation does not scale with threads, and `mmap` in thread create waits during translation). Confirm
the exact lock in the qemu 11.1.3 source before a patch is written. 10.INIX-883 confirms it: see "Lock confirmed (10.INIX-883)" below.

## Options (none in dxrun)

1. A patch to the pinned qemu (`scripts/darwinuser/qemu/patches`) that shortens or splits the time the translator holds the lock.
   This is a large change to TCG locking. 10.INIX-883 found no safe patch (see below).
2. Consumers: run timing-sensitive tests with fewer test threads, or translate the code first (one untimed run of the same path).
3. Accept: the steady-state timer latency is good (10.INIX-757: 11.3 ms median for a 10 ms sleep with 15 runtimes).

## Reproduce

Sources and scripts are in `artifacts/inix-788/`. Set `D` to an empty scratch folder, copy the `.c` files there, run
`python3 -I gen788.py "$D"`, then run each script through
`agent-run --exec --toolset inix --repo DynacomSolutions/iNIX --task <task> -- env D="$D" bash docs/research/artifacts/inix-788/run1.sh`
(the same for `run2.sh` and `run3.sh`).

## Lock confirmed (10.INIX-883)

Result: the lock is `mmap_mutex` in `linux-user/mmap.c` (`mmap_lock()`). qemu 11.1.3 holds it for each translation. No small, safe patch
removes this serialisation. The project does not change the pinned qemu for this row.

### Source (qemu 11.1.3, the sha256-pinned tarball of `scripts/darwinuser/qemu/build.sh`)

| Place | What it does |
| --- | --- |
| `accel/tcg/cpu-exec.c:581` and `:974` | `mmap_lock(); tb = tb_gen_code(cpu, s); mmap_unlock();` on each TB lookup miss |
| `linux-user/mmap.c:37` | `mmap_mutex` is one process-wide mutex. Guest `mmap`, `munmap` and `mprotect` take it too. |
| `tcg/tcg.c:1255` | user mode: `tcg_register_thread()` points every thread at the one shared `tcg_init_ctx` |
| `tcg/tcg.c:1803` | user mode: `tcg_max_ctxs = 1` |
| `tcg/region.c:745` | user mode uses a single code region. Upstream says more regions are "not supported" in user mode. |
| `accel/tcg/tb-maint.c` | user mode: the TB page tree and SMC page protection use `assert_memory_lock()`, that is `mmap_lock` |

Thus three parts serialise translation: the mutex, the one `TCGContext` and the one code region. Removing only the mutex is not safe,
because all threads would then write the same `TCGContext`.

### Measurement

<ci-node> inix toolset pod (4 CPUs, cgroup quota 4), 22 November 2026 09:20 ICT (02:20 GMT). Program `lnx788` from 10.INIX-788 (no dxrun, no
libc). Two qemu binaries: the stock pinned build, and the same build with the diagnostic patch
`artifacts/inix-883/0900-diag-mmap-lockstat.patch`. That patch is not in `scripts/darwinuser/qemu/patches` and does not ship. It counts
`mmap_lock` acquisitions, contended acquisitions, total wait time and total hold time. Raw lines: `artifacts/inix-883/run1-lockstat.txt`.

Mean of 3 runs. Times in ms.

| Mode, N | stock middle | diag middle | lock acquisitions | contended | total wait | total hold |
| --- | --- | --- | --- | --- | --- | --- |
| own 1/N slice (6), N = 1 | 73.2 | 69.9 | 4144 | 2 | 0.1 | 70.4 |
| own 1/N slice (6), N = 2 | 77.0 | 71.7 | 4147 | 8 | 58.6 | 67.8 |
| own 1/N slice (6), N = 4 | 79.0 | 75.5 | 4147 | 14 | 169.7 | 72.2 |
| own 1/N slice (6), N = 8 | 73.5 | 69.8 | 4148 | 19 | 344.2 | 70.9 |
| all 4000 on each thread (3), N = 1 | 71.9 | 70.4 | 4144 | 1 | 0.0 | 69.6 |
| all 4000 on each thread (3), N = 8 | 83.8 | 79.6 | 4212 | 71 | 497.6 | 72.8 |

What the numbers show:

- There is one lock acquisition for each new TB (4000 functions and about 144 others). The lock hold time (about 70 ms) is equal to the
  middle part at N = 1. Translation is almost all of the middle part.
- The hold time does not change with N. The total wait time increases with N. At N = 8, the threads wait 344 ms in total for 71 ms of
  translation. The middle part of the slowest thread is always about the full 70 ms.
- In mode 3, each function is also translated only once (4144 to 4212 acquisitions). The other threads wait for that one translation. They
  do not translate in parallel. This is why mode 3 and mode 6 take the same time.
- The diagnostic patch adds no measurable cost (diag middle is not longer than stock middle).

### Why no patch

A patch that lets threads translate in parallel needs all of these changes in TCG core code:

1. A pool of `TCGContext`s in user mode (`tcg_register_thread`, `tcg_max_ctxs`), with the guest's thread count bounded to the pool size
   or threads that share a context under a lock.
2. More code regions in user mode (`tcg_region_init`, region allocation and flush), which upstream does not support.
3. Translation outside `mmap_mutex`, or under a read lock. The translator reads guest code pages while it runs. A concurrent `munmap`
   or `mprotect` must not change them during that time.
4. A separate lock for the TB link step (`tb_link_page`, the page interval tree and `page_protect`, which removes host write access for
   self-modifying-code detection).

Each item changes lock rules that upstream qemu relies on. An error gives rare races (lost SMC invalidation, a TB for unmapped code), not a
clean failure. The gain is also limited: the code that runs at test start is about the same for each tokio test, so parallel
translation would mostly translate the same code twice. A patch of this size is not safe to carry in `scripts/darwinuser/qemu/patches`.

### Proposed next step

1. Consumers (consumer app, row 10.INIX-887): warm the translation cache before the timed part, or run the 60 ms timing test in its own
   test binary or with at most 4 test threads. This removes the failure without a qemu change.
2. If parallel translation is necessary later, start from upstream qemu: ask on qemu-devel whether user-mode multi-region translation
   is planned, before the project carries a TCG lock patch.

### Reproduce

In the inix toolset pod, with `S` a scratch folder: put `scripts/darwinuser/qemu/build.sh` in `$S/bld/qemu/`, put
`scripts/darwinuser/qemu/patches/*.patch` and `0900-diag-mmap-lockstat.patch` in `$S/bld/qemu/patches/`, put the pinned
`qemu-11.1.3.tar.xz` in `$S/src/`, then from the repository root run `sh $S/scripts/build-diag.sh && bash $S/scripts/run-lockstat.sh`
(both scripts are in `artifacts/inix-883/`, copy them to `$S/scripts/`). Set `QEMU_INIX_LOCKSTAT=1` to print the lock statistics.

