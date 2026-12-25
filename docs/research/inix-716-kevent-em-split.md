# INIX-716: one event manager thread at a time (the 692 kevent split and lsd's brk)

Row 10.INIX-716 follows 10.INIX-712. 712 found that since #830 (10.INIX-692), lsd stops on a `brk` (wait status 0x85) under dxrun before it
checks in `com.apple.lsd.*`. That costs live693/697/698, mac688 MacLab, lldb705 and wv674's `xctest-unittests`. A dxrun with 692's
event-manager split taken out ("nomgr") passed those lanes but lost reality692, which needs the split for libdispatch's timers. This row
finds what the split got wrong and fixes it in one dxrun that passes every lane, with no environment variable.

## Result

1. **The split was right about where manager knotes go, but dxrun let more than one thread be the event manager at once.**
   692 made `dx_kq_take_events` (`kevent.c`) hand the workq kqueue's knotes registered with the event manager's priority
   (`_PTHREAD_PRIORITY_EVENT_MANAGER_FLAG`, 0x02000000) to a thread started with `WQ_FLAG_THREAD_EVENT_MANAGER`. That part matches XNU's
   kqworkq: those knotes sit in the manager's own bucket, and only the manager thread services them. But dxrun gave them to whichever
   parked workqueue thread asked first, even while another thread was still running as the manager. The manager request count
   (`wq_pending_mgr`) also added up. Each `WQOPS_QUEUE_REQTHREADS` at manager priority started one more manager.

   XNU never does this. The workqueue keeps one event manager thread request (`wq_event_manager_threadreq`), and the manager bucket admits
   one scheduled thread. libdispatch's open source depends on that rule. A thread started at the manager priority enters
   `_dispatch_wlh_worker_thread_init`, which takes `_dispatch_mgr_q`'s drain lock with `_dispatch_queue_mgr_lock`. If the lock is already
   held, it calls `DISPATCH_INTERNAL_CRASH(..., "Locking the manager should not fail")`. That is a `brk`, a SIGTRAP: wait status 0x85,
   at the same place every time. lsd's start-up registers many sources and timers, so its manager wake-ups (EVFILT_USER ident 1) and timer
   knotes fire while its manager thread is still draining. A second thread then took them as a second manager and stopped.

   Before #830 the same flaw existed only through `wq_pending_mgr`, and it rarely fired. 692's routing of every manager knote to "a
   manager" made it happen in each lsd run.
2. **The fix keeps the split and adds XNU's rule: one manager at a time.**
   - `thread.c`: `wq_mgr` records the thread running as the event manager. A thread becomes the manager only if no other thread is,
     either by taking manager knotes or by serving the manager request. It stops being the manager when it parks again
     (`THREAD_RETURN` / `KEVENT_RETURN` into `wq_wait_work`). It then takes any manager knotes that fired meanwhile itself, as XNU's manager
     does when it returns to the kernel. The manager request is now one flag (coalesced), as XNU's single thread request is. A thread that
     becomes the manager by taking knotes also serves a pending request.
   - `kevent.c`: `dx_kq_take_events` gains `mgr_ok`. While another thread is the manager it returns no manager knotes; they stay fired
     for the manager. `mgr_main`, the poller that kicks workqueue threads, no longer kicks for a manager knote held back that way. It polls
     every 2 ms until the manager parks, so it neither spins nor wakes threads that could not take the knote.

   Nothing else about the split changes: which knotes qualify (the priority's manager flag), the kqueue (the workq kqueue only; workloops
   from `kevent_id` are untouched), the thread flags delivered (`NEWSPI | EVENT_MANAGER | KEVENT | PRIO_QOS`), and 692's rule that a
   later change keeps a knote's priority. No `KEVENT_FLAG` handling changes.
3. **One dxrun passes every lane** (table: `docs/research/artifacts/inix-716/lanes.txt`). lsd checks in all five `com.apple.lsd.*`
   services in each of 4 MacLab runs, and reality692's timers still fire: 2 EQ in each of 3 runs.

| lane | committed | 716 |
| --- | --- | --- |
| reality692 | 2 EQ | 2 EQ, 0 DIFF (3 of 3) |
| metal-dxrun710 | 53/53, render 2 refused | 53 same, 0 different; render 2 refused |
| live693 | 13 EQ, 1 gap, 3 refused, 0 DIFF | 13 EQ, 1 gap, 3 refused, 0 DIFF |
| live697 | 15 EQ, 4 refused | 15 EQ, 4 refused, 0 DIFF |
| live698 (DXRUN_NET) | 18 EQ, 1 refused | 18 EQ, 1 refused, 0 DIFF |
| mac688 maclab (DXRUN_TASKTOKENS=1) | EQ | EQ in 4 of 4: alive 40 s, app 0xf, no service died |
| mac688 catalyst | refused (SIGTRAP) | refused at the same stop (app 0x85) |
| lldb705 | 24/24 | 24/24 |
| pac703 tools / probe / lanes | 220/220; 1 exact, 2 known; 127/0/0/1 | the same |
| wv674 watchOS, xros | 22 EQ, 3 refused each | 22 EQ, 3 refused each; `xctest-unittests` EQ |
| pair675 | 61 EQ, 4 refused | 61 EQ, 4 refused |
| tvos673 | 19 EQ | 19 EQ |
| mac678-xctest | pass | pass |

## Why no environment variable

The fix is XNU's own invariant, so no lane needs the old behaviour. The rule is general: every libdispatch client on the kqworkq path
takes the manager lock, and none of them can live with two managers. A gate would only keep the crash available.

## Black box

Apple's binaries ran as shipped. Nothing was disassembled, decompiled, patched or symbolicated, and no crash address was mapped to a
symbol. The sources were:
- libdispatch's open source (`event_kevent.c`'s `_dispatch_kevent_worker_thread` / `_dispatch_wlh_worker_thread`, `queue.c`'s
  manager lock);
- XNU's open-source workqueue and kqworkq design (one event manager thread request, the manager bucket);
- dxrun's own code;
- the lanes' transcripts and exit statuses.

## Commands

```
sh scripts/darwinuser/build.sh /var/tmp/inix-716/bin/dxrun
# 712's lanes.sh with R = this worktree and DXRUN = the dxrun above (/var/tmp/inix-716/reg/lanes.sh); two streams, as 712's runA/runB
STREAM=a ONLY="wv-watchos wv-xros wv-eq pair tv" timeout 30000 systemd-run --user --scope -q -p IOWeight=10 /var/tmp/inix-716/reg/lanes.sh
STREAM=b ONLY="xct live693 live697 live698 j-maclab j-catalyst lldb pac reality" timeout 20000 systemd-run --user --scope -q -p IOWeight=10 /var/tmp/inix-716/reg/lanes.sh
DXRUN=/var/tmp/inix-716/bin/dxrun DXROOT=/var/tmp/inix-692/root XV=27 timeout 4000 systemd-run --user --scope -q -p IOWeight=10 \
    sh scripts/reality/run710.sh /var/tmp/inix-716/m710 /var/tmp/inix-710/mac27
```
