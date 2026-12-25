# 10.INIX-730: `open`, app translocation, `lsappinfo` and the launch lines of `log show` (gatekeeper.yml) on Linux

Row 10.INIX-730 closes the cells of `gatekeeper.yml` that 726 left open: `open -n -a` of the quarantined app, app translocation,
`lsappinfo`, and the two `log show launch` lines that 10.INIX-729 filed here (runningboardd's assertion and launchservicesd's check-in
of the app). Black-box only: Apple binaries ran unchanged under dxrun; the only Apple source read is Apple's published
open source (Security's `libsecurity_translocate`, `DiskArbitration`'s `DAMain.c`). No Apple account or Apple service was used, and
nothing was notarised.

## The Mac record (no new notarisation)

726's record (`oracle726.sh`) has `open` of the 591 IOSLab fail with -10825: its deployment target is 27.0 and the Mac runners are macOS
26.5 (`apple-xcode27` too: docs 058, 106, 297). 8.INIX-297's MacLab is notarised with the same Developer ID and has deployment target
26.0. Its artefacts (`MacLab.zip`, `MacLab.dmg`, the zip `oracle730.sh` unpacks) came back unchanged from 297's carrier commit
`740ab55c` and are committed in `docs/research/artifacts/inix-730/`. `scripts/gatekeeper/oracle730.sh` ran on the Mac runner (run
42862099611, macOS 26.5 25F71 arm64, SIP on, assessments enabled): `docs/research/artifacts/inix-730/mac-oracle.txt`.

The Mac:
- `open -n -a` of a quarantined (0083) and a user-approved (00c3) copy: the app runs **translocated**
  (`.../T/AppTranslocation/<UUID>/d/MacLab.app/Contents/MacOS/MacLab`); a plain copy runs from its own path. CoreServicesUIAgent
  (the first-launch prompt) runs after the quarantined `open`.
- `lsappinfo list` filtered for MacLab printed nothing, for both runs.
- `log show` (launchservicesd, runningboardd, "MacLab"): runningboardd's `Checking PreventLaunch` per launch, nothing else.
- dtrace: `system integrity protection is on`; the trace of runningboardd's messages to launchd is empty.

## Result

| cell | Mac | Linux (`live730.py`, `docs/research/artifacts/inix-730/transcript.txt`) | verdict |
|---|---|---|---|
| `SecTranslocateURLShouldRunTranslocated`: quarantined, user-approved, plain copy, the app on the attached quarantined dmg (tl726) | `ok=1 value=1`, `value=1`, `value=0`, `value=1` | the same | **EQ** (4 steps) |
| its inputs (probe `sbx730`): fstatfs, the quarantine flags, the Sandbox approval policy, on the copies, the volume, an Apple `ditto` copy of the volume's app, the 591 IOSLab on its volume and its copy | as recorded | the same lines | **EQ** (3 steps) |
| `SecTranslocateCreateSecureDirectoryForURL` on a quarantined copy and on the volume (tl726, 2nd line) | EPERM (lsd refuses a caller without `com.apple.private.app-translocation.create`) | EPERM since 10.INIX-734 (configd, diskarbitrationd and a notifyd stand-in as jobs; lsd's server starts and refuses) | **EQ** (10.INIX-734) |
| `log show launch`: launchservicesd's `CHECKIN` of the app, runningboardd's `Acquiring assertion` | 726 record: 1 and 2 lines | 1 and 1 lines, with runningboardd and logd beside 729's launch from the volume | **EQ** (2 classes) |
| `log show launch`: the kernel's Sandbox reports | 16 lines | none | Mac-only (731: dxrun's Sandbox reports nothing) |
| `open -n -a` of the quarantined / user-approved app: translocated run; the plain copy run from its path | as above | `open` reaches runningboardd, which submits the app to launchd as a job; lshost (the launchd stand-in) cannot answer that submission (section 2) | **proposed Mac-only for 10.INIX-682** |
| `lsappinfo` of the app launched by `open` | nothing printed for MacLab | depends on the `open` launch | **proposed Mac-only for 10.INIX-682** (with `open`) |

`live730.py selftest` and `live730.py compare` are offline CI cells (`gatekeeper-730-selftest`, `gatekeeper-730-compare` in
`scripts/runner/manifest.json`).

## 1. Translocation decision (`SecTranslocateURLShouldRunTranslocated` EPERM, 726)

726 traced the decision to the client alone: fstatfs of the app, Quarantine call 82, Sandbox call 2, no Mach look-up. Apple's
published `libsecurity_translocate` names the inputs; `scripts/darwinuser/fixtures/sbx730.c` asks each directly (the quarantine through
`_qtn_file_init_with_fd`, the policy through `sandbox_query_approval_policy_for_path("file-read-data", path)`). The same Linux-built
probe ran on the Mac and under dxrun.

- **Sandbox call 2** was the wrong answer. The Mac gives `rv 0, no approval` for every path. dxrun answered 0 but left the caller's
  output (a pointer and a length) as it was, so the library read "approval set": a protected path, which translocation refuses with
  EPERM. dxrun now writes a zero length (`fs.c`, the approval-policy query of call 2).
- **Quarantined mount.** On the Mac the files of a volume attached from a quarantined image carry no attribute (`xattr -l` lists
  none, 726), yet the Quarantine policy reports the image's value for each (0083), the volume's fstatfs says `hfs, read-only,
  MNT_QUARANTINE`, and `ditto` copies the quarantine to its copy. `attach726.py` now records the image's quarantine on the mount
  folder (`user.dxrun.mount.quarantine`, a name Darwin cannot list); dxrun reads it for a file with no value of its own (Quarantine
  calls 80 and 82) and reports the mount as the Mac does in statfs and fstatfs.
- **Apple's `ditto`** (copying the app off the volume) needed `lchown`, `setattrlist` / `fsetattrlist` (times, owner, mode; dates and
  Finder info with no host counterpart are accepted) and a correct `O_SYMLINK`: Darwin opens a file that is not a link normally,
  while dxrun gave every `O_SYMLINK` open a Linux `O_PATH` descriptor, which `read` refuses (EBADF).

## 2. `open -n -a`: LaunchServices, runningboardd and launchd

`open` failed in `_LSLaunchWithRunningboard` (-10810) because no runningboardd ran. With runningboardd as a job
(`/System/Library/LaunchDaemons/com.apple.runningboardd.plist`, root) it starts and serves `com.apple.runningboard` after these dxrun
changes:
- a path with trailing slashes names the same entry: `mkdir(".../C/com.apple.runningboard/")` (runningboardd's cache folder) took the
  missing leaf as its own parent and went to the host (`path.c`);
- `task_info(TASK_AUDIT_TOKEN)` on another process's task name port, with the root bit for the programs in `DXRUN_ROOT_PROGS`
  (runningboardd identifies launchservicesd and its clients that way; `mach.c`, `bsd.c`'s program path of a pid);
- workloop knotes with `NOTE_WL_SYNC_IPC` (libdispatch's synchronous IPC on a Mach port: EINVAL stopped runningboardd on a `brk`;
  `kevent.c`).

The launch then reaches launchd: runningboardd submits the app as a launchd job (XPC routine 0x3e8 on the bootstrap port with
`monitor`, `handle`, `type` 8 and the job's plist) and reads the job's handle from launchd's reply; with any reply lshost tried, it
stops on `assertion failure: "xhandle != NULL"` and `open` gives -10810. It also asks launchd for process attributes by pid
(routines 0x2c8, 0x3f0) and for a manager (0x3ec). launchd is not open source, its reply is not visible from the Mac either (dtrace is
refused under SIP on the runner, run 42862099611), and the reply keys cannot be read out of Apple's binaries under the black-box rule.
So the job submission, the spawn that follows it, and everything that depends on an app started by `open` (the translocated path, the
first-launch prompt, `lsappinfo` of that app) are **proposed Mac-only for 10.INIX-682**. A launch from the volume without `open` is
EQ (729), and LaunchServices' check-in of such an app is EQ here.

## 3. The secure directory (row 10.INIX-734)

**Closed by 10.INIX-734** (docs/research/inix-734-diskarbitration-translocation.md): EQ, EPERM on both sides. The text below is 730's state.

726 recorded `SecTranslocateCreateSecureDirectoryForURL` as EQ (EPERM on both). Under dxrun that EPERM was the local Sandbox answer
above, before any message. With the decision fixed, the call goes on to lsd's translocation service
(`com.apple.security.translocation`, one of lsd's MachServices). On the Mac lsd refuses the probe for lack of the
`com.apple.private.app-translocation.create` entitlement (published `SecTranslocateXPCServer.cpp`): EPERM. Under dxrun lsd logs
`Failed to start translocation service. Apps will not be translocated. Error: ... NSPOSIXErrorDomain Code=12` and never checks the
name in: the server opens a DiskArbitration session at start (`SecTranslocateDANotification.cpp`: `DASessionCreate` NULL -> ENOMEM),
and there is no diskarbitrationd. diskarbitrationd as a job exits 70: dxrun now answers `kext_request` (no kext loaded, an empty
dictionary), and it stops next at its SystemConfiguration notification port (no configd), with IOKit media notifications after that
(published `DAMain.c`). Served from lshost's own port, a look-up of the name waits forever; unserved (as here and in 726's lane), the
client fails to connect: EINVAL. The lane keeps the name unserved and its rule reports the step BLOCKED (every other line EQ); when
734 lands the selftest fails until the step is EQ.

## Regression

`live693`, `live697`, `live698`, `live726` (lane and `launch-compare`), `live731` and the 713 Catalyst / MacLab lifecycle lanes were
run with this dxrun: see `docs/research/artifacts/inix-730/dxrun-runs.txt`.

## Files

- `scripts/gatekeeper/live730.py`: the lane (`run`), its rules (`compare`) and the offline `selftest`.
- `scripts/gatekeeper/oracle730.sh`: the Mac oracle (one-off; run 42862099611).
- `scripts/darwinuser/fixtures/sbx730.c`: the probe of the translocation decision's inputs.
- `scripts/darwinuser/fixtures/lshost.c`: `LSHOST_GAP` and `LSHOST_CLIENT_TIMEOUT` (steps run one after another, a running app ended).
- `scripts/gatekeeper/attach726.py`: the quarantined mount.
- dxrun: `path.c`, `mach.c`, `main.c`, `dx.h`, `bsd.c`, `fs.c`, `kevent.c` as above.
- `docs/research/artifacts/inix-730/`: MacLab.zip, MacLab.dmg (297's notarised artefacts), mac-oracle.txt, transcript.txt,
  dxrun-runs.txt.
