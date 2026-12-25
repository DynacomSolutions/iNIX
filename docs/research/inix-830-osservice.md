# 14.INIX-830: launchd's attrs for the daemons lshost starts, so RunningBoard names them osservice<label>

Row 14.INIX-830, from R3 (14.INIX-809): the CoreSimulator bridge stand-in sends SpringBoard an open-application request, and SpringBoard
refuses it ("Request is not trusted", sender `anon<simbridge>`); on the Mac the sender is `osservice<com.apple.CoreSimulator.bridge>`.
runningboardd asks launchd for the bridge's attrs (`0x2c8 {pid}`), and lshost answered that only for the jobs runningboardd submitted (R2,
14.INIX-808). Date 2026-11-14. Branch `inix-830-osservice`, stacked on `inix-738-r2`.

**Result:** a launchd job lshost starts itself (a `launchDaemons` service, or a `clientJobs` client) is `osservice<label>` with the Mac's
attrs: `osservice830_eq.py` **41 EQ, 0 DIFF** against Mac runs 43595112374 and 43595689122 (<ci-node>, lane `osservice830_linux.sh`). With the R2
branch's lshost the same lane fails (section 4).

## 1. The Mac record (`scripts/darwinuser/osservice830.sh`, `fixtures/osprobe.m`)

- Another process's attrs are not given to an unentitled caller: `0x2c8` for SpringBoard's, the bridge's, backboardd's, runningboardd's and
  lsd's pids answers `{error: 144}`; RunningBoard's handle look-up answers "Client not entitled" (`com.apple.runningboard.process-state`).
  An ad hoc probe that claims `com.apple.private.xpc.launchd.job-manager` is not spawned ("Security policy issue", run 43593929149).
- So the probe runs as a launchd daemon of the device itself (bootstrapped into `user/501`, as the bridge is) and asks about its own pid.
  Two details of launchd_sim: `RootedSimulatorPath: true` makes `Program` a host path (without it the runtime root is put in front: run
  43594297202), and `StandardOutPath` is rooted too (the probe writes its own file, `-o`: run 43594705097).
- The daemon is `osservice<dev.inix.osprobe830.mach>`. launchd's `0x2c8` reply is `{attrs}` with 12 keys (run 43595112374):
  `run-at-load`, `keep-alive`, `enable-transactions` (the plist's; no `EnableTransactions` key: true), `program`, `path` (the plist's
  path), `label`, `XPCExtensionPID` int64, `service-type` uint64 1, `process-type` uint64, `extension` false, `XPCExtensionXPCBundle`
  false, and `XPCServiceEndpoints`: one dictionary per MachServices name (`Active`, `NeedsActivation`, `NonLaunching` false, `Name`,
  `Event` false). No `bundle-id`, no `additional-properties` (those are the app job's: R2).
- `process-type` is launchd's spawn type << 8: adaptive (6) 1536 here, app (1) 256 for the app job (43577666804). `launchctl print`
  (run 43595689122): SpringBoard app (1), backboardd interactive (4), runningboardd, lsd and the bridge adaptive (6); a plist's
  `POSIXSpawnType` gives it, no key is adaptive.
- An endpoint before check-in: Active false, NeedsActivation true; after the daemon has checked in its service: Active true, NeedsActivation
  true (43595689122).

## 2. What lshost and sim-launch do

- sim-launch writes one `LSHOST_JOB=PLIST|RUNATLOAD|KEEPALIVE|TRANSACTIONS|PROCESS_TYPE|ENDPOINTS` word per job from the job's plist, for
  each `launchDaemons` job and for each `clientJobs` plist (new catalogue key: job plists started as lshost clients before the app, with
  their Label as `XPC_SERVICE_NAME`; R3 lists the bridge's plist there). lshost takes the word out of the program's environment and records
  the job with the pid it spawned.
- `0x2c8 {pid}` for a recorded job: the Mac's daemon reply above, from the record (endpoints' Active from lshost's own check-in registry).
- Spawn types only as the Mac shows them: Adaptive 6, App 1, Interactive 4. A job with another `POSIXSpawnType` (Background, Standard) gets
  no word, and lshost answers nothing for it, as before.
- `0x2c8` for another process's pid from a caller without `com.apple.private.xpc.launchd.job-manager`: `{error: 144}`, as the Mac (the
  826 entitlement check; runningboardd holds the key). A caller's own pid is answered.

## 3. The comparison (`osservice830_linux.sh`, `osservice830_eq.py`, check.sh step 11)

The probe runs twice as a `clientJobs` job beside backboardd and runningboardd (MachServices and RootedSimulatorPath as on the Mac; the
second checks in its service first). EQ for each daemon: `currentProcess`, `handle`, `identity` (`osservice<label>`), every
`LASSProperties4RB` property (processType 1536, serviceType 1, path, endpoints, ...), and the `0x2c8` reply's keys, types and values (paths
and pids normalised); no crash. lshost records backboardd (1024) and runningboardd (1536) and answers runningboardd's own `0x2c8` for
them. Records: `docs/research/artifacts/inix-830/`.

## 4. Regression

With the R2 branch's lshost (`inix-738-r2`, 7f032c5b8) the same lane: **1 EQ, 40 DIFF**: both probe daemons are `anon<osprobe>`, `0x2c8` is dropped, and LASSProperties4RB has no properties (`linux-<ci-node>-lane-r2-lshost.txt`).

## 5. Not in this slice

What SpringBoard does with a trusted `osservice<com.apple.CoreSimulator.bridge>` request (R3, 14.INIX-809); SpringBoard's own attrs as a
daemon of spawn type app (the Mac does not let an unentitled process read them: its process-type 256 follows the << 8 rule shown for the
app job); Background and Standard spawn types.

## 6. Job routines, the monitor port and the exit message

Each answer comes from lshost's own job record (pid, exit status, label, program, endpoints). Shapes come from the Mac records in
`artifacts/inix-830/` (`mac-oracle-rb-*`). OBSERVED = seen on the Mac; INFERRED = not seen, so lshost does not answer it.

- `0x2cf {label}` (OBSERVED): unknown label `{error: 113}`; known job, caller without the job-manager key `{error: 144}`; running job,
  entitled caller `{termination-state: 0}`. An exited job keeps `{error: 3}`: the Mac record has no entitled answer after exit, so lshost
  gives no value for it.
- `0x3f0` (handle by pid), `0x3f1` (attrs by handle), `0x3eb` (`{}`), `0x3ee` (info: job-state, pid, program, removing,
  additional-properties): OBSERVED shapes; job-state 3 for an exited job.
- `0x3e9` (info plus monitor), OBSERVED: the reply carries a new port as a receive right (wire type 0x15000). launchd_sim keeps one send
  right (srights 1 before and after the exit message). An earlier reading (dead-name notification on a send right) was wrong.
- The exit message (OBSERVED in 43609574933 and 43610575975, for `kill -9` and for exit 0): one message on the monitor port with
  job-state 3, wait4-status, os-reason-ns (2 when signalled, else 0), os-reason-code (the signal, else 0), os-reason-flags 0, program,
  removing false, additional-properties. lshost sends it at the real exit with COPY_SEND, then releases its send right.
- Exit with a nonzero code: no Mac record, so lshost sends nothing and logs it (INFERRED gap).
- dxrun has no `mach_port_extract_right`, so lshost makes the kept right with `mach_port_insert_right(MAKE_SEND)`.

## 7. The intermittent runningboardd trap

runningboardd sometimes stops in libdispatch (pc 0x1e6454020, lr 0x1e6437bc4, x28 = 0x10004004 MACH_RCV_TOO_LARGE, x0 = port 0x1403,
x6 = 0x4000). The same registers every time. Rates on <ci-node> (crashes / runs):

| lshost | R2 lane (`rbs738`) | 830 lane |
| --- | --- | --- |
| R2 lshost, before the new routines | 1/6 | 0/6 |
| with the job routines, no monitor | 0/6 | 1/6 |
| with the monitor and the exit message (0a1cf5cd4) | 3/12 | 1/12 |

The routines and the monitor do not cause or fix it (it is in the R2 base too). A dxrun that sets the kevent data to the port name on
TOO_LARGE did not fix it (1 trap in 2 runs). A dxrun that logs each MACH_RCV_TOO_LARGE in msg_recv: 0 traps in 8 runs, 43 TOO_LARGE
receives per run, all with MACH_RCV_LARGE (message kept), none dropped. So the logging changes the timing, or the trapping receive does not
go through that branch. Next step: find port 0x1403 and the 16 KB receive.

## 8. 0x3f0 and 0x3ec for R3 (Mac record `mac-oracle-br-43640213052.txt`, `osservice830_bridge.sh`)

runningboardd restarted with the plain logger, then SpringBoard and the bridge restarted (kickstart -k). OBSERVED:

- `0x400003f0 {pid}`: every pid of a launchd_sim job gets `{job-handle: uuid}` (79 of 92: daemons, SpringBoard, the bridge 2215,
  PosterBoard, ...). The handle is the job's, not the process's: SpringBoard's old pid 2184 and new pid 2954 get the same uuid. A pid that
  is no job of launchd_sim (13 host macOS widget processes) gets `{error: 113}`.
- `0x400003ec {manager: com.apple.runningboard}`: `{handles: [uuid, ...]}`; in the earlier records these are app extension jobs
  (service-type 6, process-type 512).
- `0x2cf` for a job that `kickstart -k` restarted (runningboardd, SpringBoard): `{termination-state: 128, os-namespace: 2, os-code: 15}`.

lshost: `0x3f0` answers the handle of each job it recorded (LSHOST_JOB word, or a 0x3e8 job), `{error: 113}` for a pid it never spawned,
and keeps the old answer (logged) for a process it spawned without a job record. `0x3ec`: `{handles: []}`, since lshost starts no
extension jobs (its real table).

## 9. SpringBoard's launch request for osservice<com.apple.CoreSimulator.bridge> (Mac `mac-oracle-op-43642805594.txt`, `osservice830_open.sh`)

OBSERVED on the Mac (runningboardd with the plain logger, bridge restarted, then `simctl launch com.apple.Preferences`): the open makes
SpringBoard ask for `osservice<com.apple.CoreSimulator.bridge>` (FBProcess) with requiredExistingProcess = the bridge. Within ~10 ms
runningboardd sends, all about the bridge's new pid 2879: `0x2c8 {pid}` four times (one per "Resolved pid 2879" line; the first comes before
"Executing launch request"), then `0x3f0 {pid}` → its job handle and `0x3e9 {job-handle}` → `{monitor (receive right), program, job-state 1,
pid 2879, removing false}` ("Now tracking process", "reported to RB as running"); then `0x3e8` for the app. launchd_sim sends runningboardd
nothing else that names the bridge in that window. The bridge's earlier instance had been removed by launchd's exit message on its
monitor port ("termination reported by launchd (2, 9, 9)", after kickstart -k).

The check (RunningBoard.framework, `-[RBProcessManager _executeLaunchRequest:withError:]` block): `process = [processIndex
processForIdentity:identity]`; with a requiredExistingProcess, `[process identifier] isEqual:` it, else "already running as <process>
which doesn't match requiredExistingProcess" and `rbs_errorClientNotAuthorized`. "(null)" there means runningboardd tracks no process for
the bridge's identity: it is not job state but a missing RBProcess, which on the Mac exists because runningboardd resolved the bridge's pid
(the 0x2c8 calls) and tracked it (0x3f0, 0x3e9) when the request came.

The bridge's 0x2c8 attrs on the Mac (2108 bytes): run-at-load false, keep-alive true, enable-transactions true, service-type 1,
process-type 1536, extension false, XPCExtensionXPCBundle false, XPCExtensionPID = pid, label, program, path (the device's
LaunchDaemons plist); 6 endpoints: host_support and CoreSimulatorBridge.lifecycle_support Active, accessibility, SimPasteboardInterface,
darwin_notification_bridge inactive, and `com.apple.notifyd.matching` with XPCServiceEndpointEvent true (from the plist's LaunchEvents,
which lshost does not list: lshost sends the 5 MachServices only). Key order differs from lshost's (a dictionary; not compared).

## 10. runningboardd's debug log for the bridge (Mac `mac-oracle-db-43645778548.txt`, `osservice830_dbg.sh`)

OBSERVED (runningboard subsystem at debug level, bridge restarted with kickstart -k at 14:03:42.7, open at 14:04:05.7): the launch request
for `osservice<com.apple.CoreSimulator.bridge>` came 5 s after the restart, not at the open, and **the Mac refuses it the same way**:
`14:03:47.609 osservice<com.apple.CoreSimulator.bridge> is already running as (null) which doesn't match requiredExistingProcess of 2406`.
In order, all within 4 ms:

1. 14:03:43.984 the old instance (pid 2145) ends: libxpc OSLaunchdJob "monitor: got an update with info exited" (the monitor-port exit
   message), "termination reported by launchd (2, 9, 9)", "Removing process", "Ended tracking state for process identity".
2. 14:03:47.608 (thread 2d5b) "no additional launch properties found for com.apple.CoreSimulator.bridge", "_resolveProcessWithIdentifier
   pid 2406 euid 501 auid 501", "Resolved pid 2406", "Full encoding handle ... with data 57c71cde00000966", "query resolved to" for
   SpringBoard's query.
3. 14:03:47.609 (thread 2d59) "Executing launch request", then the "(null)" refusal: no RBProcess exists for the identity yet.
4. Two more resolves of pid 2406 (2d59), a fourth (2d5b), then 14:03:47.611 (2d5b) "Now tracking process: [osservice<...bridge>:2406]",
   a state update task:running, "reported to RB as running". The 43642805594 record puts 0x2c8 x4, 0x3f0 and 0x3e9 for the pid here: the
   process entry is made by runningboardd's own job tracking of the pid (the 0x3e9 reply carries pid and job-state 1), on another thread,
   right after the refused request.

So "(null)" is not the Linux defect: the Mac hits it too, at the same point. What differs is what follows on Linux (whether runningboardd
reaches "Now tracking process" for the bridge, and what SpringBoard does after the refusal).

"Full encoding handle ... with data": low 32 bits 0x966 = the pid (2406); high 32 bits differ on every resolve (57c71cde, 5496dab6,
521ef616, 400ea1eb), so INFERRED a per-encoding value, not the pid version.

## 11. SpringBoard after the refused request, to the app's scene (Mac `mac-oracle-sb-43666055669.txt`, `osservice830_sb.sh`)

OBSERVED (SpringBoard and runningboardd at debug level; bridge restarted, then `simctl launch uk.co.dynacom.inix.rbsprobe`):
- "Client not authorized" (RBSPermanent=false) is routine on the Mac: SpringBoard gets it for maild, remindd, the bridge and about 20
  more launch requests in 40 s and carries on.
- At the open (SpringBoard, FrontBoard:Process), in order: "Asked to bootstrap a new process for handle [osservice<...bridge>:2762]",
  "Creating process (sync=true)", "Created FBWorkspace ... FBProcess ... (v18F5)", "Bootstrapping osservice<com.apple.CoreSimulator.bridge>",
  "Sending launch request: <RBSLaunchRequest| osservice<...bridge>; FBProcess>", then the refusal; runningboardd "Now tracking"
  (18:08:59.850); SpringBoard "Bootstrap success!", "Starting death monitoring for handle", "Adding: <FBProcess ...bridge>", runningboardd
  "Sending state ... to SpringBoard"; SpringBoard "[FBSystemService] Received request to open uk.co.dynacom.inix.rbsprobe from
  CoreSimulatorBr:2762", "will wait 10.00s for app availability, with retry every 2.00s", "Received trusted open application request ...
  from <FBProcess ... bridge>", "Hit the server for a process handle ... resolved to [osservice<...bridge>:2762]", "Received state update
  for 2762 ... running-NotVisible".
- Then, 50 ms later: "Bootstrapping app<uk.co.dynacom.inix.rbsprobe> with intent foreground-interactive", "Sending launch request:
  <RBSLaunchRequest| app<uk.co.dynacom.inix.rbsprobe((null))>; FBApplicationProcess>", "Now tracking: <FBScene ... sceneID
  uk.co.dynacom.inix.rbsprobe-default>", runningboardd "Now tracking process: [app<uk.co.dynacom.inix.rbsprobe((null))>:2859]".
- So the bridge's FBProcess bootstrap succeeds although the launch request was refused: FrontBoard goes on once runningboardd tracks the
  pid (INFERRED: the state update / handle resolve). The open request is only handled after "Bootstrap success!" and "Adding".

## 12. SpringBoard's thread on an os_unfair_lock that no thread owns (R3 run 29; dxrun `__ulock_wait`, `fixtures/ulock830.c`)

R3 run 29: 60 s and 120 s after the bridge's open, SpringBoard thread 3033992 sits in `dx_ulock_wait` with op 0x01000002
(UL_UNFAIR_LOCK | ULF_NO_ERRNO), address 0x7fd6706fac30, value 0xa6a32f4c; the main thread and a second run-loop thread are idle in
mach_msg, and on the Mac "will wait 10.00s for app availability" runs on the main thread within 1 ms of "Trusting entitled client".

- The value is not a lock owner. os_unfair_lock stores the owner's thread port name (mach_thread_self, from TSD slot 3) and a waiter
  clears bit 0; the owner is value | 3. Every dxrun thread port name is `index << 8 | 3` (`mkname`, mach.c), so an owner name ends in
  0x03; 0xa6a32f4c | 3 = 0xa6a32f4f is no port of the task. OBSERVED (code). The lock word holds something else: the struct around
  the lock was written over or reused (INFERRED; the low half of a pointer would fit), not a lost wake.
- dxrun's wait and wake paths, read for a lost wake with a real owner: the waiter is counted before it reads the word, futex_wait
  compares the word again in the kernel, and a wake with no futex sleeper but a counted waiter wakes again; no path loses a wake for a
  real owner. `ulock830` cases 5 and 6 (a held lock times out; os_unfair_lock_lock is handed over at unlock) pass before and after.
  ULF_WAKE_THREAD (wake one named thread) wakes any one waiter; os_unfair_lock does not use it.
- XNU (bsd/kern/sys_ulock.c): for UL_UNFAIR_LOCK, when the value is still current and value | 3 is not a thread of the task (and not
  MACH_PORT_DEAD, the anonymous owner), ulock_wait returns EOWNERDEAD at once; libplatform then aborts ("BUG IN CLIENT OF LIBPLATFORM:
  os_unfair_lock is corrupt"). dxrun slept on it until a wake that never comes: the hang in run 29.
- Fix: `dx_ulock_wait` returns EOWNERDEAD (105) for UL_UNFAIR_LOCK when value | 3 is neither MACH_PORT_DEAD nor the port of a live
  dxrun thread; a value that has changed still returns 0 first, as in XNU. DXRUN_TRACE=1 logs "ulock_wait ADDR value V: owner O is not a
  thread of the task, EOWNERDEAD".
- `ulock830` (7 cases, each wait with a 1 s timeout): before the fix cases 1 (no port), 2 (a receive right) and 7 (an exited thread)
  give -60 (ETIMEDOUT) for -105; after it all 7 pass. The Mac oracle run of the same source (`mac-oracle-ul-43669936531.txt`, macOS 26.5
  xnu-12377.121.6, and the iOS 27.0 simulator) gives the same 7 values: OBSERVED.
- With the fix SpringBoard no longer hangs there: it aborts as on a Mac with that lock state, and the abort's backtrace names the
  lock's caller. Hypothesis (b), a lost main-queue wake, is then INFERRED to follow from (a): the main thread waits for work that the
  thread on the lock was to post. The cause of the bad lock word (an earlier dxrun divergence that frees or writes over SpringBoard
  memory) is still open; R3 run 30 with this dxrun and DXRUN_TRACE=1 on SpringBoard shows the abort and the calls before it.

## 13. On-demand jobs: copyJobWithLabel (0x3ed) and the start (0x3ee)

OBSERVED (Mac oracles 43675478332, 43675922611): runningboardd looks an on-demand job up with `0x3ed {handle 0, type 7, label}` and gets
`{job-handle}` (InputUI, AccessibilityUIServer, PosterBoard). It then sends `0x3f1` (attrs: XPCExtensionPID 0, the job is not running) and
`0x3ee {job-handle}`; the `0x3ee` reply already has job-state 1 and the new pid (InputUI pid 2590, 0.3 ms later, no other message to launchd
in between). So `0x3ee` starts a loaded job that is not running. `0x3e9` (monitor) follows.

A LaunchAngel job's attrs differ from a daemon's: service-type 3, process-type from `ProcessType` (App: 256), `additional-properties`
from `_AdditionalProperties`, endpoints `NonLaunching: true` from `_ExperimentalNonLaunching`.

lshost: sim-launch writes a record of every loaded job it does not start (`LSHOST_LOADED`: all LaunchAngels and the other LaunchDaemons
plists, Disabled left out; catalogue `loadedJobs` adds test plists). lshost answers `0x3ed` for a loaded label with the
job's handle, starts the job on `0x3ee` when it is not running, and answers `0x3f1`/`0x3ee`/`0x3e9` in the Mac's shape. A label that is not
loaded keeps the old answer (no Mac record). `LSHOST_SUBMIT_INSERT` (shared with R3's 0x3e8 change) goes first in the started job's
`DYLD_INSERT_LIBRARIES`. Not done: a look-up of a loaded job's MachServices does not start it.

Lane (<ci-node>, one round): 830 lane 47 EQ, 0 DIFF (new case: an entitled probe looks the on-demand probe up and starts it: 0x3ed handle,
0x3f1 XPCExtensionPID 0, 0x3ee job-state 1 with its pid, 0x3e9 monitor); R2 lane 30 EQ, 2 KNOWN, 0 DIFF; no crash. 339 loaded jobs.

## 14. Loaded jobs' MachServices, demand launch, and the end of lshost's jobs

R3 run 36: InputUI (started by 0x3ee) checked in `com.apple.UIKit.KeyboardManagement.hosted` and got "unknown" (exit 0x85). lshost now
registers the MachServices of a loaded job when it loads it, as launchd does: a look-up before the job runs gets a send right, and the job's
own check-in gets the receive right (a check-in of that name from another process is refused and logged). This is for LaunchAngels and the
catalogue's `loadedJobs` only: with every LaunchDaemon's names served, a look-up demand-started the runtime's logd and notifyd under dxrun
and the 830 lane hung for 900 s (R2 lane 28 DIFF). LaunchDaemons stay loaded for 0x3ed/0x3ee; their names keep the old answer.

Demand launch, INFERRED, NOT OBSERVED: a loaded job that is not running starts when a message waits on one of its ports that lshost holds
(not `_ExperimentalNonLaunching`); lshost reads the queue count each loop pass (1 s or less, launchd starts at the message) and starts a job
again no sooner than 10 s after its last start (launchd's ThrottleInterval default). After a loaded job exits lshost makes new ports for its
names; on the Mac the receive right goes back to launchd and clients' send rights stay good (a gap: here they are dead names, logged).

lshost ends every process it spawned when it ends (R3: 20 jobs from runs 34 and 35, made with setsid, kept their runs' systemd scopes up):
SIGTERM to each and its process group, SIGKILL after 5 s, or after 2 s when lshost is stopped by a signal (sim-launch SIGKILLs lshost's
process group 5 s after its SIGTERM; with lshost's own 5 s the job, not in that group, outlived the run).

Lane (<ci-node>, fixtures/ms830.c: a client looks a loaded job's name up and sends to it before the job runs; the job then ignores SIGTERM):
830 lane 49 EQ, 0 DIFF (look-up, demand launch, check-in, message id 830; "still up after SIGTERM: SIGKILL", 0 processes left);
R2 lane 30 EQ, 2 KNOWN, 0 DIFF; no crash.
