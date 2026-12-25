# 14.INIX-808 (render plan R2): runningboardd launches an app through launchd's job routines

Rows: 14.INIX-808 (R2), a slice of 10.INIX-738. Date 2026-11-14. Branch `inix-738-r2`, stacked on `inix-751-738` (10.INIX-751: the
`__pthread_canceled` fix in dxrun is what keeps runningboardd up at all, see section 1).

**Result: gate met.** runningboardd stays up under sim-launch with launchd's attrs answer sent. It launches the app on a
`RBSLaunchRequest`, and RunningBoard's view of the app's process equals the Mac's: `rbs738_eq.py` **30 EQ, 2 KNOWN, 0 DIFF** (with 14.INIX-826, section 8) against Mac
run 43577666804 (<ci-node>, lane `scripts/darwinuser/rbs738_linux.sh`). With main's lshost the same lane fails: the launch request ends in
`OSLaunchdErrorDomain 5` (section 6). The app's task state (Mac: running-active with the `com.apple.frontboard.visibility` endowment,
Linux: running-suspended) comes from FrontBoard's assertions, and is 14.INIX-809's gate (R3).

Method: black box only. The routines and keys come from the requests runningboardd sends (lshost's dump, decoded by
`scripts/darwinuser/xpcwire.py`), from string data in the simulator's shared cache (libxpc's AppServerSupport: key names, assertion texts,
Objective-C method names; read as data, no disassembly), from the Objective-C runtime (ivar type encodings), and from what launchd answers
on the Mac (the probe app's own requests, through libxpc's exported `_xpc_pipe_interface_routine`).

## 1. Where E4 stopped, and the dxrun fix it needed

The render plan's E4: runningboardd died under sim-launch after four unanswered routines. With the 751 branch's dxrun
(`__pthread_canceled` answers as XNU does: a `pause`/`read` interrupted by a signal no longer ends its thread) runningboardd stays up, checks
in `com.apple.runningboard` and `com.apple.runningboard.resource_notify`, and answers a probe app launched directly: as `anon<RBSProbe>`,
task state 2. On the Mac (run 43566631026) the app is `app<uk.co.dynacom.inix.rbsprobe>`, because runningboardd itself submitted its
launchd job (`launchctl print`: `type = Submitted`, `managed_by = com.apple.runningboard`, label `UIKitApplication:<bundle id>[xxxx][rb-legacy]`).

## 2. The launch request

`fixtures/rblaunch.m` asks runningboardd to launch RBSProbe as FrontBoard does (`RBSLaunchRequest`, the executable given with
`_setOverrideExecutablePath:`). runningboardd checks the caller: without entitlements "Client not authorized". RBLaunch carries
SpringBoard's launch and runningboard entitlements (22 of 530; read from SpringBoard's binary in the runtime, in the `__entitlements`
section and the ad hoc signature). runningboardd then submits the app's job: routine `0x3e8`.

## 3. The routines (libxpc AppServerSupport: OSLaunchdJob, LASSProperties4RB)

| id | request | what it is | lshost's answer |
|---|---|---|---|
| 0x3e8 | `{plist, type 7, handle 0, monitor false}` | `-[OSLaunchdJob submitAndStart:]` | spawns `Program`/`ProgramArguments` with the plist's environment and `XPC_SERVICE_NAME`; `{job-handle: uuid, job-state: 1, pid}` |
| 0x2c8 | `{pid}` | `+[LASSProperties4RB propertiesForPid:error:]` | for a pid lshost started as a job: `{attrs: {...}}` as the Mac (section 4); other pids: dropped, as before |
| 0x3f1 | `{job-handle}` | the job's attrs | `{attrs: {...}}` as for 0x2c8 (Mac oracle 43599358090; 10.INIX-908) |
| 0x3eb | `{job-handle}` | not known (no oracle log names it) | `{}`, as the Mac's launchd answers (oracles 43599358090, 43675478332; 10.INIX-908) |
| 0x3f0 | `{pid}` | | caller without `com.apple.private.xpc.launchd.job-manager`: `{error: 144}` as the Mac (14.INIX-826); entitled caller: dropped, as before |
| 0x3ec | `{manager}` | `copyJobsManagedBy:` | as 0x3f0 (14.INIX-826) |
| 0x2cf | `{name, type 7, handle 0}` | runningboardd's own job | dropped (runningboardd goes on) |
| 0x2ce | `{self: true, type: 6}` | the caller's own job | dropped (Mac, app job: `{error: 113}`; service jobs: 10.INIX-694) |

How the submit reply was found, one run at a time (runs e to m, runningboardd's own assertions):

- empty reply: `xhandle != NULL`. `OSLaunchdJob`'s `_handle` is an `NSUUID` (ivar type encoding, Mac run 43574415156): the handle is an
  XPC uuid, read by type, under `job-handle` (runningboardd sends it back in the later requests).
- with the handle: `unexpected state after SUBMIT_AND_START: 1`. `job-state` 2 and 3: `pid == 0` (states with no process); 4:
  `unexpected state 4`; **1: running** (with `pid`).

## 4. The attrs reply: the Mac's, key for key

With the first attrs reply (keys from the key list, int64 numbers) runningboardd crashed: SIGSEGV on a nil object in libobjc, called from
RunningBoard on a dispatch queue (frames mapped with the cache's `.map`). Leaving the request unanswered kept it up (run r), so the reply was
at fault. The Mac's launchd answer to the probe's own `0x2c8 {pid}` (run 43577666804) is `{attrs}` with 12 keys:
`label`, `program`, `bundle-id` (the plist's `CFBundleIdentifier`), `process-type` uint64 256, `service-type` uint64 4,
`XPCExtensionPID` int64 (the pid), `additional-properties` (the plist's `_AdditionalProperties`), and `run-at-load`, `keep-alive`,
`enable-transactions`, `extension`, `XPCExtensionXPCBundle` false. No `rec_execcnt`/`req_pid` in these replies (count 1); look-up replies
keep them (10.INIX-670). lshost now sends exactly that, and runningboardd stays up.

## 5. The comparison (lane `rbs738_linux.sh`, comparer `rbs738_eq.py`, check.sh step 10)

EQ: runningboardd up (0 crashes, 0 service exits), attrs answer sent, `execute ok handle [app<uk.co.dynacom.inix.rbsprobe>:PID]`;
`currentProcess`, `handleForIdentifier`, `identity`, `bundle identifier`, `pid is self`; every `LASSProperties4RB` property (label,
instance, program, processType 256, keepAlive, runAtLoad, enableTransactions, enablePressuredExit, serviceType 4, path, hostPID,
requestedJetsamPriority, additionalProperties, endpoints, xpcBundle); the attrs reply's keys and types.
EQ too (14.INIX-826): runningboardd's own `0x3ec`/`0x3f0` calls entitled and never refused, 0 entitlement-read failures, the app's `copyJobsManagedBy` and `0x3f0` refused with 144. KNOWN: task state (14.INIX-809); `0x2ce` (Mac 113; 10.INIX-694), which lshost drops.

Records: `docs/research/artifacts/inix-738/` (Mac runs 43566631026, 43573556540, 43574415156, 43577666804; Linux `linux-<ci-node>-run-r.txt`,
`linux-<ci-node>-lane.txt`, `linux-<ci-node>-lane-main-lshost.txt`).

## 6. Regression

`examples/consumer-ci/check.sh` step 10 (sim-launch's inputs set: `INIX_LSHOST`, `SIMROOT`) runs the lane and the comparer. With main's
lshost (no job routines) the lane fails: `rblaunch: execute failed ... OSLaunchdErrorDomain Code=5`, DIFF on the launch, identity and
properties (`linux-<ci-node>-lane-main-lshost.txt`).

## 7. Not in this slice

The app's foreground state and SpringBoard (14.INIX-809); `0x2ce` for service
jobs and lsd's database (10.INIX-694); `launchctl` from a Darwin program (10.INIX-738).

## 8. 14.INIX-826: launchd's refusals to callers without the entitlement

On the Mac an app gets `{error: 144}` ("Requestor lacks required entitlement") for `copyJobsManagedBy` (0x3ec) and 0x3f0. runningboardd,
which asks both, holds `com.apple.private.xpc.launchd.job-manager` (its `__entitlements` plist in the runtime; SpringBoard and the app do
not). lshost now fails closed: a caller gets the old answer only when its entitlements are read (the signature's blob through `csops`,
or the `__entitlements` plist in its binary through `proc_pidpath`) and hold that key. Every other caller is refused with 144 and gets no
job data: key absent, no entitlements at all (an ad hoc app; `csops` succeeds with nothing copied), or nothing readable, which is
logged with the pid and path. Lane: runningboardd 4 entitled calls, 0 refused, 0 read failures; the app refused 3 times, as the Mac.
