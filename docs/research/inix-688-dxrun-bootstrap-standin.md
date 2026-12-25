# 10.INIX-688: dxrun's host-side launchd bootstrap stand-in; macOS and Catalyst launch still refused

Row 10.INIX-688. Date 2026-11-05; remainder 2026-11-06 (section 7). Result: **partial.** Stacks on #760 (10.INIX-678).

**Remainder (2026-11-06), in short:** Apple's own daemons now run from the macOS root as launchd jobs of lshost
(`mac688.py jobs`), from their job plists. All of them check in. Both apps then stop at the same daemon:
**coreservicesd**. The Catalyst app's secinitd, and the lsd that MacLab's LaunchServices registration needs, both abort
in CarbonCore `_CARBONCORE__ABORTING_BECAUSE_THIS_PROCESS_COULD_NOT_CHECKIN_WITH_CORESERVICESD`. So the two cells stay
**refused**, and the blocker is now one exact daemon answer. Section 2's "WindowServer" reading was off by one
frame. With each return address minus 4 (the call), MacLab aborts in HIServices `_RegisterApplication`, which is its
LaunchServices registration. See section 7.

- dxrun now answers a standalone macOS process's libxpc/bootstrap look-ups itself, on the host side, as a launchd
  stand-in. This is the mechanism 10.INIX-678 named as the next step.
- It answers the first experiment 10.INIX-678 left open: a bootstrap that replies **"no such service"** to every name
  is **not** enough. The AppKit/SwiftUI app and the Mac Catalyst app both still abort in start-up, each at a per-user
  daemon the stand-in is not: the macOS app in HIServices (CoreGraphics/WindowServer), the Catalyst app in
  `libsystem_secinit` (`com.apple.secinitd`). So the two cells from #760 stay **refused**, now with the exact daemon.

Black-box throughout: no Apple binary was disassembled, decompiled or byte-patched. The host is x86_64 Linux; dxrun
runs under `qemu-aarch64 -cpu neoverse-n2,pauth-impdef=on` with the macOS 26.6.2 + Xcode 27 Darwin root.

## 1. The host-side bootstrap stand-in (dxrun)

Before this row, a macOS process run directly under dxrun (the `runtime.py`/`mac678.py launch` path, with no broker
and no inherited bootstrap) had `TASK_BOOTSTRAP_PORT` empty. Every libxpc look-up went to a null port: dxrun logged
`mach_msg send to invalid port 0x0` for the two MIG requests libxpc makes, and libxpc asserted on the missing
bootstrap. The simulator never hit this, because a simulator's dxrun always inherits its bootstrap port from the
machbroker (10.INIX-622/659).

dxrun now, when `DXRUN_BOOTSTRAP_SELF=1` is set **and** there is no broker and no inherited bootstrap, creates its own
bootstrap port (`P_BOOTSTRAP`), owns the receive right, and sets it as the task's `TASK_BOOTSTRAP_PORT`. A message to
that port is served synchronously in `bootstrap_server` (`scripts/darwinuser/dxrun/mach.c`), the same way the task and
host kobject ports are served: it replies to every xpc_pipe look-up and check-in with launchd's **"no such service"**
(error 3), in the `"CPX@"` wire form, carrying the two keys libxpc requires of a launchd reply — `rec_execcnt` (the
requester's audit pidversion) and `req_pid` (its pid) — without which libxpc reports `Connection invalid`
(10.INIX-670). The reply bytes are exactly those `scripts/darwinuser/fixtures/lshost.c` `reply_unknown` sends; the
dictionary walk that names each look-up for the log is lshost's `dict_string`.

The feature is **opt-in** and tightly gated so nothing else moves:

- It is off unless `DXRUN_BOOTSTRAP_SELF` is set, so the byte-compared macOS XCTest cells (`darwinuser-mac678-xctest`,
  `-compare`) and every other standalone run are unchanged. Verified: the same MacLab executable run under the new
  dxrun with no env still has an empty bootstrap and aborts exactly as before (zero `bootstrap look-up` lines).
- It never fires when a broker or an inherited bootstrap is present, so the simulator and the lshost+broker paths are
  untouched. `go test ./scripts/darwinuser/machbroker/` and `scripts/runner/selftest.py` pass.

With the stand-in on, the null-port sends are gone and the run log names each service, e.g.
`dxrun: bootstrap look-up "com.apple.windowserver.active" routine 0x400000cf -> no such service (reply 0x...)`.

## 2. The macOS app lifecycle (still refused): HIServices / WindowServer

`mac688.py launch MacLab-macos-universal.zip WORK --no-entitlements` drops the entitlements first, as the Mac's
`codesign -f -s -` does (so the app sandbox is off and `libsystem_secinit` is skipped, the Mac's state), then runs the
executable under the stand-in. The app looks up, and the stand-in answers "no such service" for, eleven per-user
services — `com.apple.logd`, `...notification_center`, `...opendirectoryd.libinfo`,
`com.apple.coreservices.launchservicesd`, `com.apple.pasteboard.1`, `...tccd.system`,
**`com.apple.windowserver.active`**, `com.apple.CoreServices.coreservicesd`,
`com.apple.DiskArbitration.diskarbitrationd`, `com.apple.lsd.modifydb`, `...distributed_notifications` — and then
**aborts (SIGABRT) after ~4 s** in HIServices' start-up `dispatch_once`.

The frame-pointer backtrace (DXRUN_BT at `__pthread_kill`, addresses mapped by the shared cache `.map` only) is
unchanged from 10.INIX-678: SwiftUI `App` start-up → AppKit → **HIServices +0x2ed34 inside a `dispatch_once`** →
`libdispatch` (`BUG in libdispatch ... once`) → `abort`. HIServices is CoreGraphics/WindowServer client code; its init
once-block needs the connection it gets from the `com.apple.windowserver.active` look-up. The Mac keeps the app alive
for 5 s (run 41030117653) because its session has a live WindowServer even when the runner session is Background
(inix-526). The stand-in answering "no such service" for that name leaves HIServices with no WindowServer and it
aborts. An inert stand-in **port** instead of error 3 does not help either: the app then hangs on the first real
daemon query (`com.apple.system.opendirectoryd.libinfo`) with no reply, which is not "alive" in any useful sense.

Record: `docs/research/artifacts/inix-688/standin/lifecycle-maclab.json` (`lifecycle: refused`, 11 look-ups answered,
blocked on the WindowServer look-up).

## 3. The Catalyst launch (still refused): libsystem_secinit / com.apple.secinitd

`mac688.py launch CatalystLab-maccatalyst-adhoc-min26.zip WORK` (as signed, i.e. sandboxed) aborts even earlier, after
~4 s:

```
dxrun: bootstrap look-up "com.apple.secinitd" routine 0x40000324 -> no such service (reply 0x...)
dxrun: abort_with_payload ns=18 code=0x3 reason=Failed to look up com.apple.secinitd. Session shutting down?
```

The sandboxed app's `libsystem_secinit` must reach `com.apple.secinitd` to set up its sandbox/container; the stand-in's
"no such service" makes it call `abort_with_payload`. This is the same abort 10.INIX-678 saw with a null bootstrap, now
reached through a well-formed launchd reply rather than a dead port — confirming the service, not the reply mechanics,
is the wall. The Mac has a live `secinitd`.

Record: `docs/research/artifacts/inix-688/standin/lifecycle-catalyst.json`.

## 4. What remains, and why it is not done here (as of 2026-11-05; superseded by section 7)

For either app to stay alive, the stand-in would have to **be** the daemon behind the name, not just answer the
look-up:

- MacLab needs a CoreGraphics/WindowServer (CGS) server that HIServices can connect to. That is a display server, far
  beyond a launchd bootstrap stand-in, and reading what HIServices' once-block requires of the connection would mean
  disassembling HIServices/CoreGraphics — barred by this row's binding safety constraint.
- CatalystLab needs a `secinitd` that returns a sandbox profile/container for the check-in. Its reply contract is not
  observable from the repo, and the only ways to learn it are a Mach-level Mac oracle capture of `secinitd`'s reply
  (no such capture exists; 10.INIX-678 needed no new oracle and this row ran none) or disassembly (barred).

So both cells stay refused. The two refusals are now distinct and exact (WindowServer for the macOS app, `secinitd`
for the Catalyst app), and dxrun answering the look-ups host-side is in place for whenever those daemons can be stood
up.

## 5. Runner cells

In `scripts/runner/manifest.json`:

| Cell | Kind | Checks |
| --- | --- | --- |
| `darwinuser-mac688-selftest` | offline | the stand-in's "no such service" reply has launchd's shape and the `rec_execcnt`/`req_pid` keys; the refusal classifier; the committed records say refused and name the blocking daemon |
| `darwinuser-mac688-compare` | offline | the committed records are refused, dxrun answered the look-ups, and each names where the app stopped |
| `darwinuser-mac688-maclab-refused` | toolchain (`INIX_DXRUN`, `INIX_DXROOT`, qemu, systemd-run, `INIX_RCODESIGN`) | MacLab (entitlements dropped) under the stand-in still aborts before 40 s (the HIServices/WindowServer refusal) |
| `darwinuser-mac688-catalyst-refused` | toolchain (as above, no rcodesign) | CatalystLab under the stand-in still aborts before 40 s (the `secinitd` refusal) |

All four passed through `scripts/runner/run.py run` on 2026-11-05. `scripts/runner/selftest.py` passes. The #760 cells
(`darwinuser-mac678-*`) are unchanged and still refuse via the null-bootstrap path.

## 6. Files

- `scripts/darwinuser/dxrun/{dx.h,main.c,mach.c}`: `DXRUN_BOOTSTRAP_SELF`, the `P_BOOTSTRAP` port and `bootstrap_server`
- `scripts/darwinuser/mac688.py`: the harness (`selftest`, `launch`, `compare`)
- `docs/research/artifacts/inix-688/standin/lifecycle-{maclab,catalyst}.json`: the launch records under the stand-in
- `scripts/runner/manifest.json`: the four cells above

## 7. Remainder: Apple's daemons as launchd jobs (2026-11-06)

This is the approach 10.INIX-699 (backboardd) and 10.INIX-694 (lsd and installd) use. lshost
(`scripts/darwinuser/fixtures/lshost.c`) acts as launchd under machbroker. It runs Apple's own daemons from the
Darwin root as its jobs and the app as their client. `mac688.py jobs KIND ZIP WORK` reads each job from its plist in
the root: `Program` or `ProgramArguments`, and `MachServices`. A `LaunchDaemons` job runs as root
(`DXRUN_ROOT_PROGS`). Every MachServices name is served, and each name can be checked in only by the job whose plist
lists it first (new, additive: `LSHOST_CHECKIN`). This matters because the containermanagerd agent also tries to check
in `com.apple.containermanagerd.system`, which belongs to the privileged daemon.

| KIND | Jobs (plist in the root) |
| --- | --- |
| `catalyst` | secinitd (agent), containermanagerd (agent, `--bundle-container-mode=proxy`), containermanagerd_system (daemon), coreservicesd (daemon), dirhelper (daemon) |
| `maclab` | coreservicesd, launchservicesd, lsd (agent), dirhelper |

### What dxrun needed for the daemons (all from xnu's open-source headers and observed behaviour)

Each gap below was found from the name of a failing call or a crash message, and closed from the public interface.

- **Code-signing queries about another process.** secinitd builds the app's code identity from its pid.
  - csops `CS_OPS_PIDOFFSET` (6) and `CS_OPS_CDHASH` (5): the hash of the strongest code directory, cut to 20 bytes.
    New FIPS 180-4 SHA-1/SHA-256 in `dxrun/sha.c`. Without them: "Failed to create a code identity ... OSStatus error
    100002".
  - csops `CS_OPS_IDENTITY` (11), `CS_OPS_TEAMID` (14) and `CS_OPS_VALIDATION_CATEGORY` (17).
  - `proc_info` `PROC_PIDPATHINFO` for other dxrun pids, and `PROC_PIDPLATFORMINFO` (flavour 30, from
    `LC_BUILD_VERSION`). Without these: "AppSandbox.ASBBinaryIdentity.CodeSignatureError error 0".
- **The `/proc/self` problem.** A daemon whose main thread leaves via `dispatch_main` leaves a zombie thread-group
  leader. Linux then hides `/proc/self/fd` and `/proc/self/maps`, and qemu-user dies building its own maps view
  ("QEMU internal SIGSEGV ... addr=0x20" after `mach_vm_allocate`). Fix: dxrun reads `/proc/thread-self/{fd,maps}`
  instead (`F_GETPATH`, `vm.c maps_path`). dirhelper and secinitd lived only after this.
- **Root ownership.** For a `DXRUN_ROOT_PROGS` program, files of the host user are reported as owned by 0 (`stat`,
  `getattrlist` `ATTR_CMN_OWNERID`). coreservicesd checks that root's `/var/folders/zz/...` is root's.
- **The FSEvents device.** `/dev/fsevents` is a never-ready eventfd stand-in. It answers `FSEVENTS_CLONE` (another
  one, written to `fsevent_clone_args.fd`), accepts the filter, compact, extended-info and unmount-ack ioctls, and
  gives 0 for `FSEVENTS_GET_CURRENT_ID`. Without it, coreservicesd's file-ID tree aborts on the ENOENT.
- **pathconf.** `_PC_FILESIZEBITS` and `_PC_XATTR_SIZE_BITS` (64), `_PC_CASE_SENSITIVE` and `_PC_CASE_PRESERVING` (1).
- **Crash text.** A fatal signal prints the text x0 to x2 point at, copied through a pipe so an unmapped address gives
  EFAULT. This is how the secinitd and AppSandbox messages above were found.
- **Root contents.** `mac688.py prepare ROOT HOME` writes root's per-user folder and an `/etc/master.passwd`, `passwd`
  and `group` naming the user that runs dxrun. coreservicesd reads them because opendirectoryd does not answer. It
  writes only to a **private** root (`cp -al` of the shared one), because the user database changes what `getpwuid`
  answers for every other program in that root. `root/system.txt` fetches the daemons and their plists.

### Where it stops: coreservicesd's session check-in

With all of this, every job checks in (`checked_in` in the records). coreservicesd then:

- builds its volume list (getfsstat, the volume getattrlist, pathconf, IOKit);
- looks up `com.apple.DiskArbitration.diskarbitrationd`, which is not served;
- answers the client's check-in request. The request is MIG id 10019 and names `FileIDTreeStorage`. The answer is a
  40-byte reply, id 10119: header, NDR, return code 0 and a zero word.

The client then aborts. The frame-pointer chain is from `DXRUN_BT=328` at `__pthread_kill`, with return addresses
minus 4 named by `simsym.py`. That tool reads only the cache's `.map` and the symbol tables. The chain is:

```
libsystem_c.dylib`_abort
CarbonCore`_CARBONCORE__ABORTING_BECAUSE_THIS_PROCESS_COULD_NOT_CHECKIN_WITH_CORESERVICESD
CarbonCore`__SCSessionUniverseByUIDAcquireAndLock
CarbonCore`_FSNodeStorageGetAndLockCurrentUniverse
CarbonCore`_FileIDTreeGetAndLockVolumeEntryForDeviceID
CarbonCore`FSMount::FSMount / _FSMountPrepare
CoreServicesInternal`_MountInfoPrepare ... CFURLCopyResourcePropertiesForKeys
```

- **Catalyst** (`lifecycle-catalyst-jobs.json`): secinitd dies on this abort (wait status 0x8b) while it reads file
  attributes for the app's sandbox. The app then gets "Failed to look up com.apple.secinitd. Session shutting down?"
  and aborts after about 7 s.
- **MacLab** (`lifecycle-maclab-jobs.json`): lsd dies on the same abort before it checks in (wait status 0x86), so
  the app's LaunchServices registration has no lsd and the app is not started.

### What would be needed, and why it is not done here

The answer coreservicesd gives is not a session. Two causes would fit what was observed, but this was not proven.
coreservicesd has no DiskArbitration for the volume, and its private session protocol may expect something only a
Mac's boot provides. To go further you would need one of two things. One is a Mac oracle capture of a real
coreservicesd check-in reply; none exists. The other is reading CarbonCore's code, which is barred by this row's
black-box constraint. diskarbitrationd as a job is the next black-box step to try. It needs IOKit media objects that
dxrun does not model. So both cells stay **refused**, now with one exact, shared blocker.

### Records and checks

| Record | Lifecycle | Blocked on |
| --- | --- | --- |
| `standin/lifecycle-maclab.json` | refused (3.8 s) | HIServices `_RegisterApplication` (LaunchServices look-ups get "no such service") |
| `standin/lifecycle-catalyst.json` | refused (3.0 s) | libsystem_secinit: "Failed to look up com.apple.secinitd" |
| `standin/lifecycle-catalyst-jobs.json` | refused (7 s) | secinitd: `...COULD_NOT_CHECKIN_WITH_CORESERVICESD` |
| `standin/lifecycle-maclab-jobs.json` | refused (app not started) | lsd: `...COULD_NOT_CHECKIN_WITH_CORESERVICESD` |

The Mac (run 41030117653) keeps both apps alive for 5 s and they end on SIGTERM. Here: 0 EQ and 2 refused, unchanged.

- `mac688.py selftest` covers the plist-to-job mapping, name ownership, root programs, the log reader, the abort-site
  reading and `prepare`.
- `mac688.py compare` covers all four records.
- The stand-in cells were rerun with the new dxrun and still refuse as before, as does `darwinuser-mac678-launch-refused`.
- The jobs mode is not a runner cell. It needs a private root (see `prepare`) and an lshost built against the macOS
  SDK.


## 8. Regression runs and the next daemon (2026-11-06, later)

### The other lanes with the new dxrun

I ran each lane one at a time, each in an IOWeight=10 scope with a timeout. dxrun was this branch rebased on main
793a7db5. Every result matches the committed evidence:

| Lane | Result |
| --- | --- |
| `pair675.sh` (`pair675_eq.py`) | 61 EQ, 4 refused (as committed) |
| `tvos673.sh` with the 699 root (`tvos673_eq.py`) | 19 EQ, ok (as `inix-699/linux-tvos699.txt`) |
| `wv674.sh watchos` / `xros` | 22 EQ each, ok (as the 690 and 695 records) |
| `live697.py run` | 15 EQ, 4 refused, 0 DIFF (as committed) |
| `darwinuser-mac678-xctest` (678 root) | pass (UnitTests 16 and SwiftTests 4 lines equal the Mac's) |
| `darwinuser-mac678-launch-refused`, `-mac688-*-refused`, `-vmrt679-run` | pass |
| `live693.py run` | 3 EQ, 13 missing: securityd dies on SIGSEGV after the fourth stapler step. **Main's dxrun (793a7db5) gives the same result on the same root**, so this is not a regression from this row. |

### diskarbitrationd and configd as jobs

Record: `standin/diskarbitrationd.txt`. Black box, as before.

- **diskarbitrationd** (its plist; root) checks in. Then it looks up `com.apple.SystemConfiguration.configd`, gets
  "no such service" and exits 70. The only IOKit call it makes before that is `io_server_version`. It never asks
  about media, so there were no IOKit media look-ups to model. Run as a user rather than root, it prints "permission
  denied" and exits.
- **configd** run as its plist starts it (no arguments): its daemonised child aborts ("configd (daemon) failed to
  start, received signal=6"). With `-d`, the foreground option in the open-source configd's man page, it checks in
  `com.apple.SystemConfiguration.configd` and `.watchdog` and stays up.
- With configd `-d` and diskarbitrationd both as root jobs, lshost serves diskarbitrationd's look-up of configd. The
  root process then traps in libxpc: `brk` in `_xpc_interface_routine` (cold path), called from
  `bootstrap_look_up3` ← SystemConfiguration `__SCDynamicStoreServerPort` ← `SCDynamicStoreCopyConsoleUser`. x0 holds
  the requester's pidversion. Two rules out:
  - Encoding `rec_execcnt` sign-extended changed nothing.
  - Non-root clients take the same served look-up without trouble (secinitd's look-up of coreservicesd, and trustd's
    and syspolicyd's look-ups of SecurityServer).

  So a served look-up reply for a **root** client is the next gap. Making the stand-in reply differently would mean
  guessing launchd's private reply for a root requester. That is barred, so it stops here pending observed behaviour
  from a Mac (the oracle below).

### Mac oracle

`scripts/darwinuser/oracle688.sh` (workflow `xctest-oracle.yml`, runner xcode27) records, black box:
- `launchctl print` for the jobs;
- `diskutil info /`;
- the unified log of coreservicesd, CarbonCore, secinitd, lsd, diskarbitrationd and launchservicesd while each lab
  app starts and is terminated after 5 s;
- `fs_usage` of coreservicesd when passwordless sudo exists.

### What the Mac oracle showed: the blocker is a task identity token (run 42127545277)

Excerpt: `artifacts/inix-688/mac-oracle688.txt`. The runner is a macOS 26.5 VM in the Background session. There:
- coreservicesd, launchservicesd, diskarbitrationd and dirhelper run in the system domain;
- secinitd, lsd and containermanagerd run in `user/501`;
- the Catalyst app is alive after 5 s and ends on SIGTERM (exit 143);
- MacLab did not run (exit 126, because the extracted executable lost its mode). The script now runs `chmod +x` first.

coreservicesd logs every session request by MIG id and name. Each client goes through the same four steps:

```
10019/FindService                                   (the request our clients send, naming FileIDTreeStorage)
10054/SCSessionUniverseInitializeConnectionWithResult_rpc ... received identityToken N, upgrade to client task port M
10052/SCSessionUniverseMapSharedSegmentWithResult_rpc      _SCMapSharedSegment(... for client PID) => address
10050/ServerCheckinWithResult_rpc                   ServerCheckIn: uid=501 pid=PID mapped to session ...
```

Under dxrun the client sends 10019 and gets the reply. Its next request goes to its own task port, not to
coreservicesd: **MIG 3457**. In the SDK's `mach/task.defs` that is **`task_create_identity_token`**, and dxrun
answers "not implemented". The client then never sends 10054 and aborts in `..._COULD_NOT_CHECKIN_WITH_CORESERVICESD`.
So coreservicesd's 10119 reply was not the fault, and the earlier reading in section 7 that "the reply carries no
session" is withdrawn.

The fix is public xnu interfaces, but large:
1. `task_create_identity_token` (3457).
2. `task_identity_token_get_task_port` (3458) on the server side.
3. A **task port of another process** that can travel through machbroker. Today dxrun drops a kernel-object right
   that leaves the process ("cannot leave the process; sent as MACH_PORT_NULL").
4. Cross-process `mach_vm_map`/remap, because coreservicesd maps the shared segments **into the client** through
   that task port.

That is the remainder of this row.
