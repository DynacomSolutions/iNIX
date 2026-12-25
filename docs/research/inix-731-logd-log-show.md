# 10.INIX-731: Apple's logd under dxrun, and the log show cell of gatekeeper.yml

Row 10.INIX-731 follows 10.INIX-726 (`inix-726-gatekeeper-attach-launch-rosetta.md`, section 4) and 10.INIX-728
(`inix-728-dxrun-root-audit-token.md`). 726 left `log show` refused: logd, run as a root service beside the Gatekeeper set, stopped on its
own `brk` at start-up.

Black box throughout. No Apple binary was disassembled, decompiled or patched. The sources are exit statuses, signals, the programs'
own output and logs (logd and logd_helper write `var/db/diagnostics/logd.0.log` and `logd_helper.0.log`), dxrun's syscall trace, and
public interfaces: xnu's `proc_info` structures and `mach_vm_allocate`, the fileport calls, and dyld's open-source SPI headers.

## Result

`log show` works under dxrun. logd and logd_helper run as root services beside lsd, trustd, securityd and syspolicyd. The services log
through live firehose pages, logd writes its store, logd_helper harvests the images' strings, including the dyld shared cache's, and
Apple's `log` reads the store and prints the lines with their format strings resolved.

The lane is `scripts/gatekeeper/live731.py`. Its block uses the Mac's command and pipeline (oracle726.sh's `log show syspolicyd`). The
compare against the Mac record (`artifacts/inix-726/mac-oracle.txt`, run 42808374106):

| class | Mac | Linux | verdict |
|---|---|---|---|
| `A  syspolicyd (Security) SecTrustEvaluateIfNecessary` | 21 lines | 12 lines | **EQ**: same text |
| `Df syspolicyd [com.apple.securityd:SecError] Error checking with notarization daemon: 3` | 3 lines | 1 line | **EQ**: same text |
| GK performScan, GK evaluateScanResult, Clearing Gatekeeper denial breadcrumb, GatekeeperPolicyScanError | 6 lines | none | **Mac-only**: the exec-time scan |
| syspolicyd start-up lines, notarization daemon error 51 | none | 7 lines | Linux-only: allowed, see the rule |

`live731: 2 EQ of 2 shared line classes, 4 Mac-only, 2 Linux-only, 4 launch classes, 0 DIFF, 0 missing`.

The Mac's `log show launch` block, which logs the app run from the volume, is classified line by line. It is not produced by this lane:

| class | Mac lines | why not here |
|---|---|---|
| kernel Sandbox reports (`kernel[0:…] [com.apple.sandbox.reporting:violation]`, `IOUC … failed MACF`) | 16 | **Mac-only**: the kernel's Sandbox (MACF) denies and reports; dxrun's Sandbox stand-in does neither |
| `launchservicesd … [com.apple.launchservices:cas] CHECKIN:…` | 1 | EQ in 10.INIX-730's lane (`live730.py`: logd beside 729's launch) |
| `runningboardd … Acquiring assertion …` (2 messages, 8 lines) | 8 | EQ in 10.INIX-730's lane (runningboardd as a job) |

## The rule

Both transcripts use oracle726.sh's format. The Linux steps are `spctl --assess -vv` of the notarised IOSLab on the attached volume
(attach726, as 726), then `log show --last 3m --predicate 'process == "syspolicyd"' --style compact`. The output goes through the same
`grep -iE 'IOSLab|prompt|translocat|GK |evaluat|notari|scan'`, `sed`, `cut -c1-240` and `tail -n 30`. The selftest reads them from
oracle726.sh.

- Normalised: the `[pid:tid]` after the process name is dropped. Both sides print it for some lines only: the Mac's sed takes out
  `[digits:digits]`, and a hex thread id keeps it.
- SHARED: each class must show on both sides with the same full text. Counts are not compared. The Mac's 3-minute window spans the
  launch, translocation and open steps, and Linux's spans one assessment.
- MAC_ONLY: the classes of Gatekeeper's exec-time scan. On the Mac, the kernel's AppleSystemPolicy asks syspolicyd for them when
  quarantined code runs. dxrun has no exec hook, and the kext's interface to syspolicyd is private. Each class must be absent on Linux.
  If one shows, the rule fails, so the class is moved to SHARED.
- LINUX_ONLY: syspolicyd's start-up lines (`nw_path_evaluator_start`, `Starting kext evaluation queue.`, `Global YARA scan aggregation`,
  `GK Migration Compatibility Date`, `GK Skip Seen Software`, `GK Is MDM System`). syspolicyd starts inside the window here; on the Mac
  it started at boot. Also the notarisation daemon's error 51 (ENETUNREACH): there is no network route under dxrun, as in 697.
- Any other line on either side is a DIFF, so a new line on either side must be classified. The same holds for the Mac's launch block.

On Linux, `spctl` says `rejected` / `source=Unnotarized Developer ID`, where the Mac says `accepted` (726 section 2 and 728). 10.INIX-733 explains this: the job set has no network path, and the Mac gives the same reject offline (`inix-733-gatekeeper-assess-dmg-app.md`). The trust and
notarisation lines are the same on both sides all the same.

## What logd needed

Each step below was found from logd's or logd_helper's own log, or from the trace, and fixed in turn
(`artifacts/inix-731/dxrun-runs.txt`).

1. **The store directory, not /dev/oslog or kern.uuid.** 726 and 728 named `/dev/oslog` ENOENT and `kern.uuid` unknown as the cause.
   Under main's dxrun the trace shows the `brk` straight after `mkdirat("/private/var/db/diagnostics", 0750)` returned EACCES:
   x0 0xd is EACCES and x2 0x1e8 is the mode, at the same pc 0x1000160ac as 728's run. 726's root has no `var/db/diagnostics`, so dxrun
   serves the host's path. With the directory in the root, logd starts, asks `kern.uuid`, opens `/dev/oslog` and carries on after both
   errors. libdispatch's firehose server (open source) treats ENOENT on `/dev/oslog` as "no kernel buffer". dxrun now answers
   `kern.uuid` with a fixed UUID of its own. `/dev/oslog` stays ENOENT: dxrun has no kernel log producer, and a device that answered
   LOGBUFFERMAP would have to serve a firehose kernel buffer.
2. **The reader's identity.** logd checks a reader that is not root for admin group membership through opendirectoryd, which is not
   here (logd + 56968, 0x5), and refuses with EPERM. The lane runs `log` as a root program (DXRUN_ROOT_PROGS). The store it reads is the same.
3. **Fileports** (`fileport_makeport`, `fileport_makefd`; xnu `kern_descrip.c`). logd hands `log` its store (`/var/db/diagnostics`,
   `timesync`, `/var/db/uuidtext`) as XPC file descriptors. `log` hands logd a temporary file the same way, for the live buffers. dxrun
   answered ENOSYS. With DXRUN_TASKTOKENS, a fileport is now a port that holds dxrun's own duplicate of the descriptor. It leaves the
   process as 708's task ports do. `fileport_makefd` in another process asks the owner (DXK_FILE) for a thread id and the descriptor, and
   opens `/proc/TID/fd/N` with the same access mode. It uses a thread id, not the pid: logd's main thread ends in `dispatch_main`, and
   Linux then makes `/proc/PID` of the group leader root's. Polled while logd started, the owner of `/proc/<logd>/fd` turned from the user
   to root at its main thread's `bsdthread_terminate`, and the reopen was EACCES. A reopened descriptor has a file offset of its own.
   xnu shares the fileglob, but no reader here depends on that.
4. **logd_helper.** logd's log: "Error connecting to logd_helper". `/usr/libexec/logd_helper` comes from the same system volume
   (`sysvol.py get`; logd's sha256 from that volume matches the root's) and runs as a root service.
5. **proc_info flavour 18** (`PROC_PIDT_BSDINFOWITHUNIQID`: `proc_bsdinfo`, then `proc_uniqidentifierinfo`). logd asks for it for every
   process that registers its firehose buffer. dxrun did not answer it, and every sender showed as `00000000-…` with
   `<compose failure>`. Flavours 18 and 17 now carry `p_uuid`, the executable's LC_UUID, with DXRUN_TASKTOKENS. Flavour 18 also carries
   `pbi_flags` PROC_FLAG_LP64. Without it, `log show` sized a `%ld` argument as 32-bit: `<decode: mismatch for [%ld] got [SCALAR sz:8]>`.
6. **mach_vm_allocate with VM_FLAGS_ANYWHERE.** logd_helper harvests the dyld shared cache's strings into
   `/var/db/uuidtext/dsc/<cache UUID>`. Each harvest failed with 0x3 (KERN_NO_SPACE), then "Harvest Complete …: 12", straight after a
   `mach_vm_allocate` of 0x1b0000 bytes. xnu ignores the address passed in when VM_FLAGS_ANYWHERE is set: `mach_vm_allocate_kernel`
   searches from the map's minimum. dxrun used it as a search hint, so a stale value made the search start above the free range. Both the
   trap and MIG 4800 now ignore it. The harvest completes with 0 and writes the 157 MB dsc file, and the shared cache's strings resolve.
   The probes `fixtures/dsc731.c`, `dsc731b.c` and `dsc731c.c` (dyld SPI and dyld introspection, from dyld's open-source headers) first
   ruled out dyld: under dxrun they read the same cache, all 3649 images and their `__TEXT`.

Not kept: a copy of the cache at `/System/Volumes/Preboot/Cryptexes/OS/System/Library/dyld` in the root. Through that path logd_helper
found the cache, but lsd and trustd then aborted at start-up. The harvest needs only the cache in `/System/Library/dyld`.

## Regression lanes

The lanes ran with this row's dxrun, against the counts 728 recorded. 10.INIX-729's launch-compare is not on main yet, so it is not in this table:

| lane | recorded (728) | now |
|---|---|---|
| live693 | 13 EQ, 1 gap, 3 refused, 0 DIFF | 13 EQ, 1 gap, 3 refused, 0 DIFF |
| live697 | 15 EQ, 4 refused, 0 DIFF | 15 EQ, 4 refused, 0 DIFF |
| live698 | 18 EQ, 1 refused, 0 DIFF | 18 EQ, 1 refused, 0 DIFF |
| 713 Catalyst lifecycle (`mac688.py jobs catalyst`, task tokens) | pass: alive 40 s, SIGTERM 0xf | pass: alive 40 s, SIGTERM 0xf |
| 713 MacLab lifecycle | pass: alive 40 s, SIGTERM 0xf | pass: alive 40 s, SIGTERM 0xf |
| live726 attach | 6 EQ of 6 | 6 EQ of 6 |
| live731 (this row) | | 2 EQ of 2 shared classes, 0 DIFF |

## For 10.INIX-682

`gatekeeper.yml`'s `log show` cell has a Linux lane now. What stays with the Mac, with reasons:

- The exec-time Gatekeeper scan lines (performScan, evaluateScanResult, the denial breadcrumb, GatekeeperPolicyScanError). They need the
  kernel's AppleSystemPolicy hook on exec, whose interface to syspolicyd is private.
- The kernel's Sandbox violation reports. dxrun has no MACF sandbox.
- runningboardd's assertion lines wait on 10.INIX-730, and launchservicesd's CHECKIN line on 10.INIX-729's launch lane.

## Changes

- `scripts/darwinuser/dxrun/mach.c`: fileports (P_FILEPORT, DXK_FILE, `dx_fileport_makeport`, `dx_fileport_makefd`), and
  mach_vm_allocate ANYWHERE without the address hint.
- `scripts/darwinuser/dxrun/bsd.c`: fileport syscalls with DXRUN_TASKTOKENS (ENOSYS without, as before), and `proc_info` flavour 18 plus
  `p_uuid` in flavour 17 (with task tokens).
- `scripts/darwinuser/dxrun/misc.c`: `kern.uuid`.
- `scripts/gatekeeper/live731.py`: the lane, the rule, the selftest. `scripts/runner/manifest.json`: `gatekeeper-731-selftest` and
  `gatekeeper-731-compare` (offline).
- `scripts/darwinuser/fixtures/dsc731*.c`: the dyld probes.
- `docs/research/artifacts/inix-731/`: `transcript.txt` (the lane's output) and `dxrun-runs.txt` (excerpts of the runs above).

## Reproduce

About 12 minutes on <ci-node> for the lane, inside run.sh's IOWeight=10 scope:

    sh scripts/darwinuser/build.sh $S/bin/dxrun
    # ROOT: 726's root with /usr/libexec/logd_helper (INIX_PYDEPS=... INIX_LAYER_CACHE=... sysvol.py get /usr/libexec/logd_helper OUT)
    DXRUN=$S/bin/dxrun MACHBROKER=.../machbroker LSHOST=.../lshost TMPDIR=/var/tmp/short \
      python3 -I scripts/gatekeeper/live731.py run ROOT OUT
    python3 -I scripts/gatekeeper/live731.py compare OUT/transcript.txt docs/research/artifacts/inix-726/mac-oracle.txt

`run` empties ROOT/var/db/diagnostics, which gives a fresh store. It keeps ROOT/var/db/uuidtext, logd_helper's cache: the first run
writes the 157 MB dsc file in about 7 seconds. Keep TMPDIR short, because machbroker's socket path must fit a unix socket address.
