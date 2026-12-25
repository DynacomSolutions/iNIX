# 12.INIX-697: notarised ticket registration, the dmg type and trustdFileHelper

Row 697 takes the three items 12.INIX-693 left open (`inix-693-gatekeeper-remainder.md`):

- `SecAssessmentTicketRegister` failed with -1 after MIG request 1102 to securityd, which answered 1202.
- `stapler` said the dmg was a Document file.
- trustd stopped on a SIGSEGV when trustdFileHelper ran beside it.

Everything is black-box. No Apple binary was disassembled, decompiled or patched, the dyld cache included. The findings come from:

- Mach message bodies, system calls, files, exit codes and the programs' own output;
- symbol names from the cache's symbol table (`simsym.py`; no code was read);
- Apple's published open-source Security sources (`ucsp.defs`, `transition.cpp`, `ssclient.cpp`, `sstransit.h`), to name a MIG id.

No Apple account was used, and nothing was sent to Apple's notarisation service (see item 1, stapler).

## Result

`python3 -I scripts/gatekeeper/live697.py run ROOT OUT` runs five services under dxrun: Apple's `lsd`, `trustd`, `trustdFileHelper`,
`securityd` and `syspolicyd`. Against them it runs the 17 client steps of live693.py and the two unquarantined spctl steps of live677.py.
The committed transcript gives **15 EQ, 0 gaps, 4 refused, 0 DIFF over 19 steps**. In 693 it was 11 EQ, 5 gaps and 1 refused.

| step | Mac (recorded) | Linux, dxrun | was (677/693) | now |
|---|---|---|---|---|
| `spctl --assess --type execute -vv`, quarantined notarised app | accepted, Notarized Developer ID, origin Dynacom (297) | same | GAP | EQ |
| `spctl --assess --type open -vv`, quarantined notarised dmg | accepted, Notarized Developer ID (270, 297) | same, with the same origin line | GAP | EQ |
| `spctl --assess --verbose=4 --type execute`, both notarised apps | accepted, source=Notarized Developer ID (526) | same | GAP (677) | EQ ×2 |
| `stapler validate`, two notarised apps | `The validate action worked!` (526) | online ticket look-up fails, exit 68 | GAP | REFUSED ×2 |
| `stapler validate`, the dmg | worked (270, 297) | now a disk image; then the same online look-up, exit 68 | GAP | REFUSED |
| `hdiutil attach` | mounts | `Device not configured` | REFUSED | REFUSED |
| the other 11 steps | | | EQ | EQ |

Evidence is in `docs/research/artifacts/inix-697/`:

- `transcript.txt` and `lshost.log`: the run.
- `ticket-register.txt`: the 1102/1202 exchange and each later stage.
- `dmg-type.txt`: the disk image declarations and stapler's view of the dmg.
- `trustdfilehelper.txt`: the crash, how it came about, and the run after the fix.

Two offline cells check this on every push:

- `gatekeeper-697-compare` compares the committed transcript with the Mac's answers.
- `gatekeeper-697-selftest` checks the rules. A refusal must show its recorded head and tail lines and its exit code. A notarised app
  rejected again, stapler back to "Document files", a changed attach refusal or a missing step each fail.

## 1. The notarised accept: EQ

### What the 1202 reply said

- A per-process trace file (`DXRUN_LOG=…/dx-%p.log`) showed securityd's own sends. Before this row they went to /dev/null: securityd
  points its stderr there when it starts.
- syspolicyd's request 1102 is 40 bytes: a complex message with one make-send port and no other argument.
- securityd's reply 1202 is `NDR, RetCode 0, rcode 0, 1`.
- In Apple's public `ucsp.defs`, the routine with only `UCSP_PORTS` and one `uint32` out is `queryServerVersion`. The reply says
  version 1, with no error.

### What the client did not accept

`UCSP_PORTS` asks for the sender's security token. Security's securityd client checks it after every call:

- `IPC_CHECK_VALIDITY` in `sstransit.h` requires `securitydCreds.val[0] == 0`, a root sender. Otherwise it throws
  `CSSM_ERRCODE_VERIFICATION_FAILURE`.
- dxrun wrote the receiver's Linux uid (1000) into every trailer. A reply from securityd, which runs as root under
  `DXRUN_ROOT_PROGS`, therefore read as a reply from a user. syspolicyd loaded its error strings at once and returned -1.

**Fix 1** (`dx.h`, `mach.c`):

- A `DXRUN_ROOT_PROGS` program sets bit 31 (`DX_PIDVER_ROOT`) in its pidversion. Linux pids stay below 2^22, so the value remains unique.
- The broker already carries the pid and pidversion with each message (10.INIX-670).
- The receiver writes euid and egid 0 into the security and audit tokens of a message from such a sender.
- `TASK_AUDIT_TOKEN` of a root program also names uid 0.

### The next two blocks

With fix 1 the client goes on and sends `verifyPrivileged2` (1089) and `setupWithBootstrap` (1099). securityd answered 1099 with rcode 1:

- securityd asked `task_name_for_pid` (Mach trap 44) for the pid in the client's audit token. Its published `transition.cpp` does the
  same.
- dxrun answered only for the caller's own pid.

**Fix 2** (`mach.c`):

- `task_name_for_pid` of another live pid (checked with `kill(pid, 0)`) gives a task name port for that pid, one name per pid.
- The port is an identity only. MIG on it fails, and `pid_for_task` answers the pid.
- `task_for_pid` of another process still fails.

Then securityd set up the client's session and crashed (SIGSEGV, fault address 0):

- It makes `/private/var/db/mds/messages/<uid>/se_SecurityMessages`.
- The root had no `/var/db/mds`, and dxrun sent the `mkdir` to the host's `/var/db`, which gave EACCES.
- A Mac has that directory.

**Fix 3** (root setup): `live697.py run` creates `var/db/mds/messages` in the root.

### The result

- `SecAssessmentTicketRegister` returns 1 with no error.
- syspolicyd's `Tickets` database holds the ticket, with the app's CDHash `ec8bd11b…ea5a`.
- spctl accepts the notarised app and the dmg as a Notarized Developer ID. That closes the GAP rows of 677 and 693.
- The two quarantine steps that were GAP use `-vv`, so they also print the origin line. 8.INIX-297 recorded that line on the Mac:
  `origin=Developer ID Application: Dynacom Solutions Ltd (EXAMPLE001)`.

### stapler on the notarised apps: refused

With the ticket registered, stapler goes past `Processing:`. It then asks Apple's CloudKit ticket service for the CDHash
(`https://api.apple-cloudkit.com/database/1/com.apple.gk.ticket-delivery/production/public/records/lookup`, record `2/2/<cdhash>`). It only
says "The validate action worked!" when that answer comes back.

That is a network call to Apple's notarisation service, which this row may not make. Under dxrun it also cannot happen:

- there is no mDNSResponder, so lshost answers the `com.apple.dnssd.service` look-up as unknown;
- the resolver reports no network route, and stapler exits 68 (`CloudKit's response is inconsistent with expections: (null)`).

No packet left the host. **Refused**, black-box, by the no-network rule. Replaying a made-up CloudKit answer would mean forging Apple's
service, so it was not done.

## 2. The dmg document type: fixed; stapler on the dmg refused

- stapler decides from the LaunchServices type. In 693's root the only disk image type was `public.disk-image` (CoreTypes.bundle), with
  no `.dmg` tag, so the dmg came out as a Document.
- On a Mac, `/System/Library/CoreServices/DiskImageMounter.app` exports `com.apple.disk-image-udif` with the tags `dmg`, `udif` and `img`.
- That bundle was taken from the system volume with `sysvol.py tree` (no Mac) and put into the root.
- Apple's `lsd` registers it at start-up. The first stapler call, before any `lsregister`, already treats the dmg as a disk image.
- `lsregister -f` on the bundle, run under dxrun as the run's first client, exits 0.
- `stapler validate -v` reports `NSURLTypeIdentifierKey = "com.apple.disk-image-udif"`, `NSURLLocalizedTypeDescriptionKey = "Disk Image"`.
  It then reads the dmg's code signature (4 blobs) and goes on to the same CloudKit look-up as the apps.

So the "Document files" message is gone. The step still cannot match the Mac's "worked" without that look-up: **refused**, for the reason
in item 1.

## 3. trustd with trustdFileHelper: fixed, and in the live run

### The crash

- Darwin signal 11 at pc `0x1801d8628`, fault address `0x28`, `x0=0x1 x1=0x0`.
- The frames, by symbol table:
  - `libxpc.dylib __xpc_connection_unpack_message+0xc4`;
  - `__xpc_connection_mach_event+0x5bc`;
  - `libdispatch __dispatch_mach_msg_invoke`, on a workqueue thread.
- trustd was unpacking a 5732-byte XPC request from syspolicyd.

### What went before

1. trustd sent trustdFileHelper a `fixFiles:` request before the helper had checked in.
2. lshost held the message on the name's port. When the helper checked in and the receive right moved, lshost's dxrun passed the queued
   message on with `BK_FORWARD`. The broker then named the forwarder, lshost (audit pid 1), as the sender.
3. trustdFileHelper read the code signature of pid 1 (`csops_audittoken` pid 1 failed with ESRCH). Its syslog said "Peer connection was
   rejected by the listener".
4. trustd's request ended with a send-once notification instead of a reply. trustd then crashed on the next request.

### The fix

**Fix 4** (`mach.c`): a queued message that another process sent keeps its sender's pid and pidversion when its receive right moves.
dxrun forwards it with `BK_FORWARD_FROM`, which the broker already had (10.INIX-670).

After the fix:

- the helper checks trustd's own pid and accepts it;
- trustd stays up;
- `live697.py` runs trustdFileHelper as its third service, and all five services live to the last client (`lshost.log`).

## gatekeeper.yml stays RETAINED, with a shorter reason

The ticket and spctl steps no longer need a Mac, so `scripts/ci/no_mac_runners.py` drops "notarised accept (stapled ticket not
registered)". The reason now reads "stapler validate (online CloudKit ticket look-up), first launch, Rosetta translation, dmg attach".

| still on the Mac | why |
|---|---|
| `stapler validate`, notarised app or dmg | Apple's online ticket look-up; no network call to Apple here |
| `hdiutil attach`, launch from the mounted dmg | no kernel disk image driver or mount (693) |
| `open`, translocation, the first-launch prompt, `log show` | no window server, CoreServicesUIAgent, kernel mount or logd (693) |
| `arch -x86_64` translated, `open --arch x86_64` | no Rosetta (693) |

## Changes

- `scripts/darwinuser/dxrun/dx.h`: `DX_PIDVER_ROOT` in the pidversion of a root program.
- `scripts/darwinuser/dxrun/mach.c`:
  - uid 0 in the trailers of a root sender's messages, and in a root program's `TASK_AUDIT_TOKEN`;
  - `task_name_for_pid` of another live process, `pid_for_task` on it, and no MIG on it;
  - `BK_FORWARD_FROM` for forwarded queued messages.
- `scripts/darwinuser/simsym.py`: reads the macOS cache's subcaches (`.01`, `.02.dylddata`, `.04.dyldlinkedit`…), not only the
  simulator's.
- `scripts/gatekeeper/live697.py`: the run, the comparison and the self-test.
- `scripts/runner/manifest.json`: two offline cells.
- `scripts/ci/no_mac_runners.py`: the RETAINED reason.

## Reproduce

About 25 minutes on <ci-node>, inside run.sh's IOWeight=10 scope:

    sh scripts/darwinuser/build.sh /var/tmp/inix-697/bin/dxrun
    # root: the 693 root (hard links), plus, from the system volume with sysvol.py (INIX_LAYER_CACHE set):
    #   tree /System/Library/CoreServices/DiskImageMounter.app
    DXRUN=/var/tmp/inix-697/bin/dxrun MACHBROKER=… LSHOST=…/lshost python3 -I scripts/gatekeeper/live697.py run ROOT docs/research/artifacts/inix-697
