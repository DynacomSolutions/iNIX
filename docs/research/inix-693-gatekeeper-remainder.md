# 12.INIX-693: the rest of gatekeeper.yml on Linux

Row 693 follows 12.INIX-677 (`inix-677-gatekeeper-live.md`, PR #756), which runs Apple's `syspolicyd`, `trustd` and `securityd` under dxrun
and gets the live Gatekeeper decision on Linux. This row takes the seven items 677 left open: the logd/os_log sink, `stapler`, the
quarantine attribute, disk images, the LaunchServices first launch, Rosetta and the `trustdFileHelper` SIGSEGV.

Everything is black-box. No Apple binary was disassembled, decompiled or patched, the dyld cache included. The findings come from
system calls, Mach messages, extended attributes, the files written, exit codes and the programs' own output. No Apple account or Apple
service was used. The Mac answers are the recorded oracle artefacts listed per step. No new Mac run was made.

> **Since 12.INIX-707:** this transcript records main as it was at 693. 697's dxrun fixes close the ticket gaps below, and `live693.py`
> now expects main's behaviour (13 EQ, 1 gap, 3 refused). `gatekeeper-remainder-compare` therefore reads
> `docs/research/artifacts/inix-707/transcript.txt`. See `inix-707-live693-securityd-mds.md`.

## Result

`python3 -I scripts/gatekeeper/live693.py run ROOT OUT` runs Apple's `lsd`, `trustd`, `securityd` and `syspolicyd` as lshost services
and the gatekeeper.yml clients against them. The clients run on the five Catalyst zips of 10.INIX-526 and on the notarised dmg of
10.INIX-591. The committed transcript gives **11 EQ, 5 known gaps and 1 refusal over 17 steps**, with 0 differences:

| step | Mac (recorded) | Linux, dxrun | |
|---|---|---|---|
| `stapler validate`, three ad hoc apps | `IOSLab.app does not have a ticket stapled to it.` (526 logs, all three) | same | EQ ×3 |
| `stapler validate`, two notarised apps | `The validate action worked!` (526 logs) | `Processing:` only, exit 65 | GAP (ticket) ×2 |
| `xattr -w -r com.apple.quarantine`, then `xattr -p` | value set, read back | same | EQ ×2 |
| `spctl --assess --type execute`, quarantined ad hoc app | rejected, exit 3 (523) | same; syspolicyd now reads the flag | EQ |
| quarantine on the notarised app, the dmg | no output, exit 0 | same | EQ ×2 |
| `spctl --assess --type execute`, quarantined notarised app | accepted, Notarized Developer ID (297, 523) | rejected, Unnotarized Developer ID | GAP (ticket) |
| `stapler validate` on the dmg | worked (270, 297) | `Stapler is incapable of working with Document files.`, exit 66 | GAP |
| `spctl --assess --type open` on the quarantined dmg | accepted, Notarized Developer ID (270, 297) | rejected, Unnotarized Developer ID | GAP (ticket) |
| `hdiutil verify` | checksum VALID (270, 297) | same, through Apple's DiskImages code | EQ |
| `hdiutil attach -readonly` | mounts (270, 297) | `hdiutil: attach failed - Device not configured` | REFUSED |
| `codesign --verify --deep --strict` on the app inside the dmg | valid, satisfies its DR (270, 297) | same (app read out of the HFS+ volume by `dmg_read.py`) | EQ |
| `arch -x86_64` on a Mac without Rosetta | `Bad CPU type in executable` (523) | same | EQ |

Evidence is in `docs/research/artifacts/inix-693/`:

- `transcript.txt` and `lshost.log`: the run, with the temporary directory written as `$TMP`.
- `quarantine.txt`: the Quarantine policy calls and the probe results.
- `trustdfilehelper.txt`: the crash before the fix, the trace that locates it, and the runs after it.
- `ticket-register.txt`: the last Mach exchange before the ticket registration fails.

Two offline cells check the comparison on every push:

- `gatekeeper-remainder-compare` compares the committed transcript with the Mac's answers.
- `gatekeeper-remainder-selftest` checks the rules. Each known gap and refusal must show its recorded text. If a gap closes, the cell
  fails until the gap is taken out of `KNOWN`. An accepted ad hoc app, a lost quarantine flag, a changed refusal or a missing step each fail.

The Mac answers for the dmg and the Rosetta steps were recorded on MacLab (8.INIX-270, 297 and 523), not on these bytes. MacLab was never
committed (10.INIX-591, gap 1). The rule carries over: the same signing path, a stapled Developer ID dmg. A byte-for-byte oracle would
need the run described under "Oracle run".

## Per item

### 1. logd/os_log sink: refused

- Every daemon and client asks for `com.apple.logd` at start-up: look-up routine 0x400000cf (`lshost.log`, five times per run). lshost
  does not serve it.
- A sink must receive the firehose: libdispatch's `firehose_send_register` hands logd a shared memory buffer. The client keeps writing
  into that buffer, and logd reads it while the client runs (public libdispatch `firehose.defs` and `firehose_buffer_internal.h`).
- dxrun's memory entries are copies, taken once when the entry is made (10.INIX-670). The broker carries that copy. A logd stand-in would
  see the buffer as it was at registration time, which is empty. Live shared pages between two qemu-user processes do not exist in dxrun.
- `OS_ACTIVITY_DT_MODE` does not help either. 10.INIX-661 showed that libsystem_trace writes nothing to stderr under dxrun in that mode.
  677 saw the same for syspolicyd.
- **Refused:** a sink needs shared memory across processes under qemu-user, which is a dxrun change of its own. The ticket gap was
  traced without it instead (item 2).

### 2. stapler: EQ on the ad hoc apps, GAP on the notarised ones

- `stapler` (`Xcode_27.app/Contents/Developer/usr/bin/stapler`, taken from the Data volume of the public Cirrus image by `sysvol.py`)
  needs LaunchServices. Without `lsd` it says the app "does not exist" (`kLSDataUnavailableErr`, -10813).
- With Apple's `lsd` as a service (10.INIX-666 and 670), stapler gives the Mac's text on the three ad hoc apps. One root change made that
  possible: lsd stopped with `-[_LSDefaults systemContentDatabaseStoreFileURLWithUID:]: nil argument` until the root had
  `/var/folders/zz/zyxvpxvq6csfxvn_n0000000000000/{0,T,C}`. `live693.py run` creates those directories.
- On the notarised apps, stapler asks `com.apple.security.syspolicy` and exits 65 after `Processing:`. This is the 677 ticket gap
  again: syspolicyd's `SecAssessmentTicketRegister` returns -1.
- `ticket-register.txt` traces that call again at `DXRUN_TRACE=2`:
  - trustd accepts the chain, as in 677.
  - The last Mach exchange before the error is MIG request 1102 to a port held by securityd. The reply is 1202, 44 bytes.
  - That service thread then loads `SecErrorMessages.loctable` and `SecDebugErrorMessages.strings` and the client gets -1.
  - The reply's body (`DXRUN_TRACE=3`) has not been read yet. It is the next step on the ticket.
- On the dmg, stapler answers `Stapler is incapable of working with Document files.` (exit 66). The LaunchServices database built here
  classes the image as a document, which suggests that no disk image type was registered. The Mac registers it from bundles that are not
  in this root (for example DiskImageMounter.app).

### 3. Quarantine attribute: EQ

Before this row, dxrun dropped every `setxattr`, answered ENOATTR to every `getxattr`, and answered "no quarantine information" to
every Quarantine policy call. Now:

- **Extended attributes** (`bsd.c`, `do_xattr`), as xnu's `getxattr(2)` family:
  - A Darwin attribute NAME is stored as the host user attribute `user.darwin.NAME`, so a later Darwin process reads it back.
  - XATTR_NOFOLLOW, XATTR_CREATE and XATTR_REPLACE are honoured, and `listxattr` lists only Darwin names.
  - Where the host file system has no user attributes, the old behaviour stays: a set is dropped and a get gives ENOATTR.
- **The Quarantine policy** (`fs.c`, `dx_quarantine`). The argument shapes were read from the calls and from the answers the callers
  accept:

  | call | arguments | action |
  |---|---|---|
  | 80 | `{path, size_t *len, char *buf}` | read |
  | 82 | `{fd, size_t *len, char *buf}` | read |
  | 81 | `{path, size_t len, char *buf}` | write |
  | 83 | `{fd, size_t len, char *buf}` | write |

  - The serialised form is `q/` followed by the attribute value. `_qtn_file_apply_to_path` sent `q/0001;00000000;;`.
  - Values live in the same attribute that `xattr -w com.apple.quarantine` writes, so the two ways of setting the flag agree, as on a
    Mac.
- **The probe** `scripts/darwinuser/fixtures/qtn693.c` calls the `_qtn_file_*` entry points that libSystem exports (SDK
  `libquarantine.tbd`). The results are in `quarantine.txt`:
  - `xattr -w` followed by `_qtn_file_init_with_path` gives flags 0x83 and `q/0083;69a00000;Safari;`.
  - `_qtn_file_apply_to_path` followed by `xattr -p` gives `0081;69a00000;Safari;`.
  - A file without the flag gives -1.
- **Under Gatekeeper**, syspolicyd and spctl make call 80 on the quarantined app and get the flag. The ad hoc app is still rejected
  (exit 3), as on the Mac.

### 4. Disk images: verify EQ, attach refused

- `hdiutil verify` runs Apple's DiskImages code in user space. It prints the per-partition CRC32 lines and `checksum ... is VALID`.
  With one bit flipped in the HFS+ partition it gives `checksum failed with error 1000` and `INVALID`, exit 1.
- `hdiutil attach` and `imageinfo` fail with `Device not configured`. Attaching needs the kernel's disk image driver, diskarbitrationd
  and an HFS+ mount. dxrun has no kernel side for any of these.
- The Mac step that follows the mount, `codesign --verify --deep --strict` of the app on the volume, runs on the app that `dmg_read.py`
  (10.INIX-591, TN1150) reads out of the image. It gives EQ.
- `spctl --type open` on the dmg is the ticket gap (item 2).
- **Refused:** attach and the launch from the mounted volume.

### 5. LaunchServices first launch: refused

The Mac steps are:

- `open -n -a` on a quarantined copy.
- AppTranslocation, a randomised read-only nullfs mount made by the kernel.
- The first-launch prompt, shown by CoreServicesUIAgent and answered through System Events.
- `lsappinfo`.
- `log show`.

Each needs a WindowServer, CoreServicesUIAgent, a kernel mount and logd. None exists under dxrun: no window server, no kernel and no
log sink (item 1). The Catalyst app itself does not launch under dxrun either: 10.INIX-526 and 507 need AppKit with a window server.
**Refused.**

### 6. Rosetta: no-Rosetta behaviour EQ, translation refused

- A Mac without Rosetta answers `arch -x86_64 /usr/bin/true` with `Bad CPU type in executable` (523, on both runner images before
  `softwareupdate --install-rosetta`). dxrun now does the same:
  - `posix_spawn` reads the binary preferences (`psa_binprefs[4]` at offset 16 of `struct _posix_spawnattr`, public
    `bsd/sys/spawn_internal.h`).
  - A list that names neither arm64 nor `CPU_TYPE_ANY` fails with EBADARCH (86). So does a Mach-O with no arm64 code. It was ENOEXEC.
  - `POSIX_SPAWN_SETEXEC`, which `arch` uses, now replaces the caller as `execve` does. Before, `arch -arm64 PROG` failed with
    `Undefined error: 0`. It now runs PROG.
  - `sysctl.proc_translated` stays 0, as for a native process.
- The Mac steps after the install run the x86_64 slice translated:
  - `ps` flags 0x20000 (P_TRANSLATED), and `vmmap` Code Type X86-64.
  - `open --arch x86_64`.
- **Refused:** dxrun executes arm64 code only, and Rosetta is Apple's translator. It is installed from Apple's servers, is not in the
  Cirrus image, and relies on kernel support (TSO, translated process state) that qemu-user does not give.

### 7. trustdFileHelper SIGSEGV: the crash is fixed; trustd crashes beside it, so it is not run

- **Cause:** not Apple code. `trustdFileHelper` makes the read-only map of `/usr/share/icu/icudt78l.dat` (35 MB). Under qemu-user
  11.0.3 the process stopped with `QEMU internal SIGSEGV {code=MAPERR, addr=0x20}`. That is a fault in qemu's own code, not in the guest.
- **What the trace shows:** dxrun's first `MAP_FIXED_NOREPLACE` try was occupied (EEXIST). dxrun then read `/proc/self/maps` to find a
  gap, and qemu-user builds that file itself. The same map in trustd and syspolicyd succeeds at the first try.
- **The fix** (`vm.c`): under qemu-user, an occupied first try moves to the next aligned range before it reads `/proc/self/maps`.
- **After the fix:** trustdFileHelper starts as an lshost service, checks in `com.apple.trustdFileHelper`, trustd looks it up, and both
  run to the end (`trustdfilehelper.txt`).
- **Still open:** with trustdFileHelper added to the full gatekeeper set, trustd stopped on a guest SIGSEGV (Darwin signal 11, fault
  address 0x28) before the first client. That is one run, recorded in the same file. It has not been traced further, so `live693.py`
  runs without trustdFileHelper, as 677 did. trustd works without it for every step here.

## gatekeeper.yml stays RETAINED

These checks have no Linux equivalent yet, so `scripts/ci/no_mac_runners.py` keeps `gatekeeper.yml`. Its reason now reads "notarised
accept (stapled ticket not registered), first launch, Rosetta translation, dmg attach".

| still on the Mac | why |
|---|---|
| spctl and stapler accept a notarised app or dmg | the ticket gap (677; item 2 narrows it to an exchange with securityd) |
| stapler on the dmg | no disk image type in the LaunchServices database here |
| `hdiutil attach`, launch from the mounted dmg | no kernel disk image driver or mount |
| `open`, translocation, the first-launch prompt, `log show` | no window server, CoreServicesUIAgent, kernel mount or logd |
| `arch -x86_64` translated, `open --arch x86_64` | no Rosetta |
| `enforce.sh` | concerns the Mac runner's own setting (677) |

## Changes

- `scripts/darwinuser/dxrun/bsd.c`: extended attributes (`do_xattr`).
- `scripts/darwinuser/dxrun/fs.c`: the Quarantine policy (`dx_quarantine`).
- `scripts/darwinuser/dxrun/spawn.c`:
  - binary preferences and EBADARCH;
  - `POSIX_SPAWN_SETEXEC`.
- `scripts/darwinuser/dxrun/macho.c`:
  - EBADARCH for Mach-O files with no arm64 code;
  - `dx_macho_arm64`.
- `scripts/darwinuser/dxrun/vm.c`: the qemu-user `/proc/self/maps` crash.
- `scripts/darwinuser/dxrun/dx.h`: the xattr syscall numbers.
- `scripts/darwinuser/fixtures/qtn693.c`: the quarantine probe.
- `scripts/gatekeeper/live693.py`: the run, the comparison and the self-test.
- `scripts/runner/manifest.json`: two offline cells.
- `scripts/ci/no_mac_runners.py`: the RETAINED reason.

## Oracle run

None is needed for the verdicts above. One optional dispatch would turn the rule-level dmg and Rosetta rows into a byte-level
comparison:

- workflow `gatekeeper.yml` with `gk-artefacts/` holding `CatalystLab-notarised.dmg` (from `docs/research/artifacts/inix-591/`);
- `vm_check.sh` steps 'stapler validate dmg', 'hdiutil verify', 'spctl open dmg';
- plus `arch -x86_64 /usr/bin/true` before any Rosetta install.

## Reproduce

About 30 minutes on <ci-node>, inside run.sh's IOWeight=10 scope:

    sh scripts/darwinuser/build.sh /var/tmp/inix-693/bin/dxrun
    # root: the 677 root plus these files, taken with sysvol.py (INIX_LAYER_CACHE set):
    #   SYSVOL_NAME=Data: closure /Applications/Xcode_27.app/Contents/Developer/usr/bin/stapler
    #   system volume:    closure /usr/bin/hdiutil, /usr/libexec/lsd (as in 666)
    DXRUN=/var/tmp/inix-693/bin/dxrun MACHBROKER=… LSHOST=…/lshost python3 -I scripts/gatekeeper/live693.py run ROOT docs/research/artifacts/inix-693
