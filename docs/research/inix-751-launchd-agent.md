# 10.INIX-751: a launchd user agent on Linux (install, run, reach the network)

Row 10.INIX-751, from consumer 35.1745/35.1746: `apple-acceptance.yml` jobs `host-agent` and `host-agent-service` install a consumer's host agent as a
launchd service with `scripts/host-agent-service.sh` and wait until it has attested to Core. Date 2026-11-14. Result: **EQ with the Mac** on
every record a script reads (`launchd751_eq.py`: 48 EQ, 1 KNOWN, 0 DIFF against Mac run 43565376965), plus one dxrun fix that the Mac
comparison found (section 3).

## 1. What the consumer needs, and the route

`host-agent-service.sh` calls `launchctl print gui/<uid>` (to choose a LaunchAgent or, headless, a LaunchDaemon with `sudo`),
`launchctl bootout`, `launchctl bootstrap`, then reads `state = ` and `pid = ` from `launchctl print <domain>/<label>` until the agent's log
says "attested and ready". The job is `KeepAlive`, `RunAtLoad`, `ThrottleInterval` 10, with `EnvironmentVariables` and one log for stdout and
stderr. All of this is launchctl's command line, called from a shell script on the runner.

Apple's own `/bin/launchctl` under dxrun is no route: it talks to launchd through private libxpc routines (the 10.INIX-706 gap). On main it
prints its usage for `print` and `bootstrap` and "Could not get manager name." for `managername`. A launchd stand-in at that level is
10.INIX-738.

The route taken: a `launchctl` for the shell, `scripts/darwinuser/launchctl.py`, written from Apple's published launchctl(1) and
launchd.plist(5) and fitted to what Apple's launchctl and launchd answer on the Mac runner. It speaks no launchd protocol. Each loaded job has
a supervisor process that starts it as launchd does (own session, cwd `/`, stdin `/dev/null`, logs appended, launchd's environment),
restarts it (`KeepAlive`, `ThrottleInterval`), signals it (`kickstart -k`, `kill`) and stops it (`bootout`: `SIGTERM`, then `SIGKILL` after
`ExitTimeOut`). A Mach-O program runs under dxrun with `DXRUN_NET=1` (`run.sh 0`: no time limit, the program keeps the pid that `print`
shows); a Linux program (the runner's `node`) runs as it is. The consumer entry gives it with `components: launchd`
(`docs/consumer-ci.md`).

## 2. The lane and the Mac record

`scripts/darwinuser/launchd751.sh` is one script for both sides. On the Mac (`xctest-oracle.yml`, runner `xcode27`, the
`apple-builder` pool a consumer's job runs on) it drives Apple's launchctl; on Linux the stand-in, with the probe job
`scripts/darwinuser/fixtures/agent751.c` under dxrun. The probe prints its environment names, cwd and stdin, connects to a TCP listener of the
script on 127.0.0.1, sends `hello <label>`, logs the reply and "attested and ready", then waits; on `SIGTERM` it logs "got SIGTERM" and
exits 0. Steps, in `gui/<uid>` (and `system` where `sudo -n` works: the Mac runner; a pod runs as a user, so Linux compares `gui` only):

- print before bootstrap; bootstrap; wait for "attested and ready"; print (the keys scripts read and the environment blocks); the job's
  start record; the listener's record; bootstrap again; `list LABEL` and the `list` line
- `kill -9` of the job: KeepAlive starts it again; `kickstart -k`; `kill BOGUS`; `kill TERM` (each restart, and the job's own SIGTERM line);
  `bootout` (the job logs SIGTERM and is gone); print and bootout after it
- bootstrap of a missing file and of a plist with no program; a job that exits 3 (`print`: not running, runs 1, last exit code 3; the
  `list` line `-  3  LABEL`); `kill` of it while not running; `kickstart -p` runs it again
- `load -w`, `load` again, `unload`, print after it, `unload` of a job not loaded, `bootstrap system` as a user
- the error answers: `print system`, `print gui/99999`, `print user/99999`, `print bogus`, `bootout bogus`, kickstart, kill, bootout and
  list of a missing service, `bootstrap gui/<uid>` with no path, an unknown subcommand

Mac runs: 43564091955 (first record), 43564967909 (error answers added), 43565376965 (the final script; its log is
`docs/research/artifacts/inix-751/mac-oracle.txt`). Linux: `docs/research/artifacts/inix-751/linux-<ci-node>.txt` (<ci-node>, dxrun of this branch,
consumer Darwin root `0.0.0-73c6ddf8201b4ae02ecd0da5a1437fc6`, qemu 11.1.3 with the iNIX patches) and the same lane in CI
(`examples/consumer-ci/check.sh` step 9).

Allowed difference (KNOWN): the job's environment under dxrun has two names of dxrun's own, `DYLD_SHARED_REGION` (dxrun's private shared
region mode for dyld) and `__CFPREFERENCES_AVOID_DAEMON` (no cfprefsd, 4.INIX-616). Not compared: launchd's bookkeeping in `print`
(coalitions, jetsam, `asid`, spawn counters), which no consumer reads; the stand-in leaves it out.

## 3. dxrun fix: `__pthread_canceled` as XNU answers it

On the first Linux run the job never logged "got SIGTERM": `kickstart -k`, `kill TERM` and `bootout` all ended it with exit code 0 before its
handler's work ran (Mac: 1, 2 and 3 SIGTERM lines). The trace shows why. `pause()` is a cancellable call: when `sigsuspend` returns `EINTR`,
libsystem asks `__pthread_canceled(0)` whether the thread was cancelled and calls `pthread_exit` if the answer is 0. dxrun answered 0 always,
so every interrupted cancellable call (`pause`, `read`, `nanosleep`, ...) ended its thread. XNU (`bsd/kern/kern_sig.c`, published source)
answers 0 only for a thread that `__pthread_markcancel` marked and that has cancellation enabled, and `EINVAL` otherwise; actions 1 and 2
enable and disable cancellation. dxrun now does the same (`scripts/darwinuser/dxrun/bsd.c`, a per-thread flag in `struct dx_thread`).

Regression: with main's dxrun (f3728caf8) the same lane has 3 more DIFFs (`kickstart-restarted`, `kill-term-restarted`, `bootout-stopped`:
"got SIGTERM lines = 0"; `docs/research/artifacts/inix-751/linux-<ci-node>-main-dxrun.txt`). With this branch's dxrun they are EQ.

## 4. What consumer changes (35.1746)

- `host-agent`: `runs-on: k3s-runners` (the consumer pool), the iNIX setup action with `components: swift dxrun launchd`. `launchctl print
  gui/$(id -u)` then answers, so the script takes the LaunchAgent path with no `sudo` and no change to its launchctl lines.
- The bundle step's `sw_vers; xcodebuild -version; xcrun simctl list runtimes` are Mac commands: record `uname -a` and the iNIX setup
  output instead on Linux.
- The idb install (`idb-companion.macos-arm64`, `fb-idb`) is for the Mac; on Linux `python3` exists, so the script would fetch it. Guard it
  with `[ "$(uname)" = Darwin ]` (the agent then serves without idb, as on a bare VM).
- `cp "$(command -v node)"` copies the runner's Linux `node`; the stand-in runs it as it is, with the pod's network. A darwin-arm64 `node`
  under dxrun is 10.INIX-750.
- The Core health check needs Core reachable from the pod (the Mac was on the tailnet).
- `host-agent-service` (`host-agent-status`, `host-agent-remove`, later dispatches): a pod does not outlive its job, so a later run finds no
  service. Status belongs in the install job (it already waits for "attested and ready"); remove is the job's end. These two tasks have no
  Linux equivalent and should be dropped with the Mac.
- `stat -f %Sm` in `status` is BSD stat; GNU stat prints a filesystem field instead. It is only the timestamp in the status line.

What this does not give: the agent's iOS Simulator backend itself (`xcrun simctl` on Linux is 10.INIX-748 and the sim rows), Apple's own
`/bin/launchctl` called by a Darwin program (10.INIX-738), `launchctl managername`/`asuser` (10.INIX-753), and launch-on-demand keys
(`Sockets`, `MachServices`, `WatchPaths`, `StartInterval`, `StartCalendarInterval`).
