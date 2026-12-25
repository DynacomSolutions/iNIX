# 10.INIX-726: the gatekeeper.yml cells 697 left refused: attach, first launch, Rosetta, enforce.sh

Row 10.INIX-726 follows 10.INIX-723 (`inix-723-retire-five-workflows.md`, section 4). Since 693, 697, 698 and 707, `vm_check.sh`'s
steps are EQ on Linux except the ones 697 called refused for good. This row tried the feasible Linux routes for each of them, against
a **fresh Mac oracle on the same bytes**.

Black box throughout. No Apple binary was disassembled, decompiled or patched. The sources are:

- system calls, Mach look-ups, exit statuses and the programs' own output under dxrun;
- the UDIF, Apple partition map and HFS+ layouts (TN1150; Inside Macintosh: Devices);
- Apple's published Security sources, for the C signatures of the `SecTranslocate` entry points that the SDK's `Security.tbd`
  exports;
- the Mac oracle.

No Apple account or Apple service was used.

## Result

| cell (vm_check.sh / rosetta.sh / enforce.sh) | Mac (run 42808374106, or the record named) | Linux | verdict |
|---|---|---|---|
| `hdiutil attach -nobrowse -readonly` of the quarantined notarised dmg: checksum lines, devices, mount point | attached | `attach726.py`: the same lines | **EQ** |
| the mounted volume: listing (paths, modes, file sizes), owners, extended attributes, a write | as listed; owned by the attaching user; no attribute; write refused (EROFS) | the same; write refused (EACCES) | **EQ** (5 steps) |
| `hdiutil detach` | `"disk16" ejected.` | `"diskN" ejected.` | **EQ** |
| `codesign --verify` and `spctl --assess` on the app of the mounted volume | valid; accepted, Notarized Developer ID | EQ since 693 and 697, on the same volume read the same way (`dmg_read.py`) | EQ (already) |
| launch from the mounted dmg | ALIVE after 5 s, exit 143 after SIGTERM | 729: ALIVE after 5 s, exit 143 after SIGTERM (`live726.py launch`, jobs `catalyst-trustd`) | **EQ** (10.INIX-729; `inix-729-gatekeeper-launch-from-dmg.md`) |
| `SecTranslocateCreateSecureDirectoryForURL` (probe `tl726`) | EPERM (code 1) for any caller, quarantined or not | EPERM | EQ here by accident: the EPERM was dxrun's Sandbox answer; after 730 the call reaches lsd, whose server did not start until **10.INIX-734**, now EQ (EPERM from lsd) |
| `SecTranslocateURLShouldRunTranslocated` | `ok=1 value=1` | EPERM | **EQ** (10.INIX-730: dxrun's Sandbox call 2; `live730.py`) |
| `open -n -a`, translocation, the first-launch prompt, `lsappinfo` | this app: `open` fails with -10825, quarantined and user-approved (section 3); MacLab (297): translocated, prompt shown | `open` reaches `_LSLaunchWithRunningboard`, -10810: no runningboardd | 730: runningboardd runs; launchd's job-submission reply is unobservable: **proposed Mac-only for 10.INIX-682** (`inix-730-gatekeeper-open-translocation.md`) |
| the first-launch prompt *answered* (System Events click) | a click in CoreServicesUIAgent's dialog | none: there is no window server | **Mac-only** (a person's answer in a GUI dialog) |
| `log show` | syspolicyd `GK performScan` and `evaluateScanResult` lines, sandbox reports | Apple's logd stops: no `/dev/oslog`, no `kern.uuid` | **open: 10.INIX-731** |
| `rosetta.sh`: `arch -x86_64`, `open --arch x86_64`, `sysctl.proc_translated` | translated (523) | dxrun runs arm64 code only; no-Rosetta behaviour EQ since 693 | **Mac-only** (section 5) |
| `enforce.sh`: `spctl --status` | `assessments enabled` | `assessments enabled`, exit 0 | **EQ** |
| `enforce.sh`: `sudo spctl --global-enable` | exit 0, no output | exit 0, no output (after 10.INIX-728) | **EQ** (10.INIX-728) |
| `enforce.sh`: user, console user, passwordless sudo, MDM enrolment, Managed Preferences | the runner VM's own facts | no product output: these describe the Mac VM | **Mac-only** (no observable to match) |

New open finding: `scripts/bundle/assemble.py make_macos_dmg` (xorriso, Apple partition map with 2048-byte blocks) writes a dmg that
the Mac **refuses to attach** (`hdiutil: attach failed - error -192`). Row **10.INIX-732**.

Update (10.INIX-728, 10.INIX-729): `spctl --global-enable` and the launch from the mounted dmg are now EQ, and 10.INIX-731 gave `log show` a Linux lane. Open: 730. 10.INIX-733: spctl --assess of the app on the volume is EQ offline and online. The reject was the Mac's offline answer, because this job set has no network path and the app carries no stapled ticket (`inix-733-gatekeeper-assess-dmg-app.md`).

**`gatekeeper.yml` stays RETAINED.** Cells 728 to 731 were open when this row closed, so the workflow and its `scripts/ci/no_mac_runners.py` entry are kept.
The entry's reason now names them. The Mac-only cells (Rosetta, the answered prompt, the VM facts of `enforce.sh`) are recorded for
10.INIX-682.

## 1. hdiutil attach: EQ by a Linux route

`scripts/gatekeeper/attach726.py attach IMAGE MNT` uses the standard library only:

- It decodes every blkx table of the UDIF image at its sector (`udif_info.decode`) and checks hdiutil's checksums. The CRC32 of
  each table's decoded data must equal the stored UDIF checksum. The master checksum is the CRC32 of the stored checksums. A table
  that holds only free or zero chunks prints its stored value (`$00000000` for `Apple_Free`, as on the Mac).
- It reads the partition map, either an Apple partition map ("ER" and "PM" entries) or a GPT.
- It writes the HFS+ volume at MNT (`dmg_read.extract_volume`, TN1150) and removes every write bit.
- It prints hdiutil's lines in hdiutil's layout. The device is `diskN`, because there is no device node.

The Mac oracle, against what 697 assumed:

- **No quarantine on the volume.** The image was quarantined before the attach, and `xattr -lr` on the volume is empty. The lane adds
  no attribute either.
- **Owners are ignored.** Every file shows the attaching user.
- **2048-byte Apple partition maps are refused.** The Mac refused the xorriso image with `error -192`, so the lane refuses that map
  too. This is one observed case, not a documented rule.

`scripts/gatekeeper/live726.py compare` checks six step rules against `artifacts/inix-726/mac-oracle.txt`. The result is 6 EQ of 6
(`lane-transcript.txt`). The rules are:

- the hdiutil lines are equal once the device number and its padding are masked;
- paths, modes and file sizes are equal (folder sizes are each file system's own);
- the files belong to the attaching user;
- neither side has extended attributes;
- a write is refused on both;
- the detach lines are equal.

Two offline cells check this on every push:

- `gatekeeper-726-attach-selftest` runs `attach726.py selftest`, 11 checks. They include the Mac's exact lines, no attribute on the
  volume, a flipped data bit (`checksum failed`), the 2048-byte map (`-192`), a missing koly trailer and a used mount point.
- `gatekeeper-726-selftest` runs `live726.py selftest`, 10 checks. They include a fresh lane run against the Mac record, and one
  changed answer per rule, each of which must fail.

## 2. Launch from the volume, and the root-program trap

The lifecycle stand-in of 708, 711 and 713 (`mac688.py jobs`, which now also takes an `.app` directory, so an app runs from the
mount point) keeps ad hoc MacLab and Catalyst apps alive. The **notarised** app does not live
(`artifacts/inix-726/dxrun-runs.txt`):

1. With 713's job set, from the volume and also from the unstapled zip (so the mount is not the cause), the app stops on a `brk`.
   The message is "The code signature is not valid: … (OSStatus error -67061.)". A Developer ID signature carries a CMS signature, and
   checking it needs trustd. The job set has no trustd (`com.apple.trustd.agent` unknown), and an ad hoc app has no CMS.
2. With Apple's trustd daemon and agent added as jobs (plists from the system volume by `sysvol.py`), that brk is gone. launchservicesd
   then dies on SIGSEGV (0x8b), and the app aborts (0x86).
3. The same `brk` (pc `0x18020d86c`) stops each of these:
   - syspolicyd run as a root program;
   - securityd under `DXRUN_TASKTOKENS=1`;
   - `spctl --global-enable` run as a root program (`enforce.sh`);
   - the run in item 2.

   In each case x0 holds a pid with bit 31 set (`0x800f0db9`, `0x800e6d9c`, `0x800b7360`, `0x800ab80a`). That is 697's
   `DX_PIDVER_ROOT` marker, which dxrun puts in the pidversion of a `DXRUN_ROOT_PROGS` sender. A check on the audit token of a root
   program's message fails on it. The fix belongs to dxrun's token for root senders, not to the daemons. Row **10.INIX-728**. The
   notarised launch is row **10.INIX-729**: trustd in the job set, after 728.

## 3. Translocation and the first launch

`scripts/darwinuser/fixtures/tl726.c` calls the exported `SecTranslocate` entry points on the app. The same Linux-built binary ran on
the Mac and under dxrun with Apple's lsd, trustd, securityd and syspolicyd (697's service set):

- `SecTranslocateCreateSecureDirectoryForURL` answers EPERM on the **Mac too**, for a quarantined copy, an unquarantined copy and the
  app on the read-only volume. Apple keeps this entry point for its own callers (LaunchServices), so a probe cannot observe
  translocation on either host. The EPERM step is EQ.
- `SecTranslocateURLShouldRunTranslocated` says `ok=1 value=1` on the Mac and EPERM under dxrun. The dxrun trace shows the client
  deciding alone: `fstatfs64` of the app, three Quarantine reads (call 82), one Sandbox call (2), then the error. It makes no Mach
  look-up and no failing system call. So one of those answers differs from the Mac's. Row 730.
- `open -n -a` under the lifecycle job set goes through LaunchServices to `_LSLaunchWithRunningboard`. It fails with -10810
  ("Couldn't communicate with a helper application"), because no runningboardd runs. Translocation, the prompt and `lsappinfo` all
  come after this point on the Mac. Row **10.INIX-730**: runningboardd as a job, and launchd's spawn for it.
- On the Mac, `open` of **this** app fails with -10825, quarantined and user-approved alike, while a direct exec of the same app runs.
  The oracle VM is macOS 26.5. The 591 build's `LC_BUILD_VERSION` is Mac Catalyst minos 27.0 (the ad hoc `-min26` twin has 26.0), so
  LaunchServices refuses it while a direct exec runs. The 297 record (MacLab, minimum 26.0) remains the Mac reference for translocation and the prompt. A
  notarised min-26 build would make a same-bytes oracle, but notarising is not approved for this row.
- **The answered prompt is Mac-only.** On the Mac it is a click in CoreServicesUIAgent's dialog, given by System Events with the
  accessibility permission. Under dxrun there is no window server to show a dialog. Replying in CoreServicesUIAgent's place would mean
  making up a private protocol's answer. What the system records, the quarantine value, is EQ: 0083 stays 0083, and 00c3 is the
  user-approved bit, set by the test on both hosts.

## 4. log show

Apple's logd under dxrun, as a root service beside the Gatekeeper set, stops on its own `brk` at start-up:

- `/dev/oslog`, the kernel's log device, does not exist (ENOENT);
- `sysctl kern.uuid` is unknown to dxrun.

693's other blocker, the shared firehose pages, may be gone with 708's shared memory entries (`DXRUN_TASKTOKENS`). With that setting,
though, securityd hits the section 2 trap. A log sink therefore needs:

- a stand-in for the kernel log device and `kern.uuid` in dxrun;
- 728;
- a check that the firehose pages are live in logd.

Row **10.INIX-731**. The Mac's lines are in `mac-oracle.txt` (`log show syspolicyd` and `log show launch`) for that row.

## 5. Rosetta: Mac-only

`rosetta.sh` runs the x86_64 slice translated on an arm64 Mac (523). Translation is the observable: `ps` flags `P_TRANSLATED`
(0x20000), `vmmap` "X86-64 (translated)", `sysctl.proc_translated` 1. On Linux:

- dxrun is an aarch64 program (`build.sh --target=aarch64-linux-gnu`) and runs arm64 Darwin code only. Its system call, signal-frame,
  thread-state and commpage code is arm64's. The no-Rosetta answers (`Bad CPU type in executable`, EBADARCH,
  `sysctl.proc_translated` 0) are EQ since 693.
- The cryptex of the Cirrus image does carry `dyld_shared_cache_x86_64*` and Rosetta's `aot_shared_cache.*` (listed here). Running the
  x86_64 slice natively on an x86-64 host would need a second Darwin runtime, for x86_64 system calls through Linux syscall user
  dispatch, with its own signal frames, gs-based thread state and the x86_64 cache. That is a new runtime, not a step of this row.
- Even then the slice would run **natively**. `P_TRANSLATED` and `proc_translated` would be 0, where the Mac answers 1, and setting
  them to 1 would be a made-up answer. The translated observable cannot match, by definition.

So the cell is **Mac-only**: it tests Apple's translator, not iNIX's output. What iNIX produces is covered on Linux. The universal
binary's x86_64 slice, its signature, its notarisation shape and the `arch` refusals are checked by 591 and 693.

## 6. enforce.sh

- `spctl --status` under dxrun answers `assessments enabled` and exits 0, as on the Mac: **EQ**.
- `sudo spctl --global-enable` exits 0 on the Mac. Under dxrun, spctl run as a root program stops on the section 2 trap: row 728.
- The other lines describe the runner VM: `id`, the console user, passwordless sudo, MDM enrolment and Managed Preferences. They have
  no counterpart without a Mac and nothing of the product's to compare. **Mac-only**: no observable to match.

## Rows

| row | what |
|---|---|
| 10.INIX-728 | dxrun: a root program's audit token (`DX_PIDVER_ROOT`, bit 31 of the pidversion) trips a `brk` at `0x18020d86c` in its peer: `spctl --global-enable`, syspolicyd as root, securityd with task tokens, launchservicesd beside trustd |
| 10.INIX-729 | the notarised (Developer ID) app's launch from the mounted dmg under dxrun: trustd in the lifecycle job set, after 728; compare with `mac-oracle.txt` (ALIVE, 143) |
| 10.INIX-730 | LaunchServices launch under dxrun: runningboardd as a job and launchd's spawn for it (`open` -10810), then translocation, `lsappinfo`; `SecTranslocateURLShouldRunTranslocated` EPERM (Mac `ok=1 value=1`) |
| 10.INIX-731 | log sink: Apple's logd under dxrun needs `/dev/oslog` and `kern.uuid` stand-ins, after 728; then `log show` against the Mac's lines |
| 10.INIX-732 | `make_macos_dmg` (xorriso, 2048-byte Apple partition map) writes a dmg the Mac refuses to attach (`error -192`) |

## Changes

- `scripts/gatekeeper/attach726.py`: the Linux attach and detach lane, with its self-test.
- `scripts/gatekeeper/live726.py`: the attach-cell lane, the comparison and the self-test.
- `scripts/gatekeeper/oracle726.sh`: the Mac oracle, run by `gatekeeper.yml` on a carrier branch whose `vm_check.sh` calls it.
- `scripts/darwinuser/fixtures/tl726.c`: the translocation probe.
- `scripts/gatekeeper/dmg_read.py`: `extract_volume` (the same extraction, from bytes).
- `scripts/darwinuser/mac688.py`: `jobs` takes an `.app` directory and runs it where it is.
- `scripts/runner/manifest.json`: two offline cells.
- `scripts/ci/no_mac_runners.py`: the RETAINED reason.
- `docs/research/artifacts/inix-726/`:
  - `mac-oracle.txt`: the oracle's result block;
  - `lane-transcript.txt`;
  - `dxrun-runs.txt`: excerpts of the dxrun runs.

## Reproduce

The attach cell needs no Mac and no dxrun:

    python3 -I scripts/gatekeeper/live726.py lane /tmp/lane.txt
    python3 -I scripts/gatekeeper/live726.py compare /tmp/lane.txt docs/research/artifacts/inix-726/mac-oracle.txt

The Mac oracle (about 3 minutes on `mac-vm-apple`):

- Make a carrier branch from main with `gk-artefacts/` holding `CatalystLab-notarised.dmg`, the xorriso dmg and `tl726`. Build
  `tl726` with `clang --target=arm64-apple-macos15.0 -isysroot $SDK -fuse-ld=lld -O1 -framework CoreFoundation -framework Security`.
- Replace `scripts/gatekeeper/vm_check.sh` on that branch with `exec bash "$(dirname "$0")/oracle726.sh" "$@"`.
- Run `gh workflow run gatekeeper.yml -f ref=CARRIER`.

The dxrun runs:

- dxrun from `scripts/darwinuser/build.sh`, lshost and machbroker as in 713.
- The lifecycle runs use 713's root and `mac688.py jobs catalyst APP_DIR WORK` with `DXRUN_TASKTOKENS=1`.
- The Gatekeeper runs use 698's root and 697's lshost settings, with the client after the services.
