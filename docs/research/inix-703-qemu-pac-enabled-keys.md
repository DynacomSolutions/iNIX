# INIX-703: PR_PAC_SET_ENABLED_KEYS in a pinned qemu, so Xcode's arm64 tools run with their PAC keys off

Row 10.INIX-703 follows 10.INIX-701. XNU runs a program whose cpusubtype is plain arm64 (not arm64e) with user JOP disabled (`bsd/kern/kern_exec.c`: `IMGPF_NOJOP`). The arm64e shared cache's PAC instructions then neither sign nor fail in that process. dxrun asks Linux for the same thing with `prctl(PR_PAC_SET_ENABLED_KEYS, APIA|APIB|APDA|APDB, 0)`. Stock qemu-user 11.1.3 does not implement that prctl, so 701 had to refuse `dyld_info`, `vtool`, `otool` and lldb with rc 127.

Result:

1. **qemu patched and pinned.** A local patch, `scripts/darwinuser/qemu/patches/0001-linux-user-aarch64-PR_PAC_SET_ENABLED_KEYS.patch`, adds the prctl to qemu's linux-user. It has not been posted upstream. `scripts/darwinuser/qemu/build.sh` builds qemu 11.1.3 from the pinned tarball (sha256 `5a8289c7...`) with the patch applied. The build is installed at `.data/DynacomSolutions/iNIX/toolchains/qemu-11.1.3-inix/`.
2. **dyld_info, vtool, otool and lipo: 220 of 220 calls match the Mac exactly.** These are Xcode 27's own tools, unchanged. They ran under dxrun (`DXRUN_NOPATCH`, the dxtrap plugin) on the PAC-kept, never-patched shared cache, on the inputs the Mac used (Xcode 27, run 42119281946).
3. **lldb: `--version` matches; launching and attaching are refused.** `lldb --version` prints the Mac's two lines. `process launch` fails with `error: failed to send the handshake ack`, because debugserver needs another task's port. dxrun does not provide that.
4. **The PAC probe tamper forms, on the Mac.** The committed static probe is refused on the Mac: codesign fails strict validation and the kernel kills it (rc 137). The same `probe.s`, linked dynamically by Apple clang on the Mac, gives:
   - its seven checks: pass on both;
   - the tamper forms: SIGSEGV (rc 139) on the Mac, and 138 under dxrun.

   This confirms 701's FPACCOMBINE explanation.

## 1. The qemu patch

**What Linux does** (`arch/arm64/kernel/pointer_auth.c`, `ptrauth_set_enabled_keys`, `ptrauth_get_enabled_keys`; `kernel/sys.c`):

- `PR_PAC_SET_ENABLED_KEYS` (60) takes `keys` and `enabled`. For each key in `keys`, it sets or clears that key's SCTLR_EL1 enable bit for the calling thread (EnIA, EnIB, EnDA, EnDB).
- It answers EINVAL when:
  - `keys` has a bit outside the four address keys;
  - `enabled` is not a subset of `keys`;
  - `arg4` or `arg5` is nonzero;
  - the CPU has no address authentication.
- `PR_PAC_GET_ENABLED_KEYS` (61) returns the mask of the keys that are on. It answers EINVAL if any argument is nonzero.
- A new thread inherits the setting. Exec turns every key back on.

**What patch 0001 does.**

- `linux-user/aarch64/target_prctl.h` gains `do_prctl_set_enabled_keys` and `do_prctl_get_enabled_keys`. They work on `env->cp15.sctlr_el[1]`, which is the SCTLR that qemu's pauth helpers read for EL0 in user mode (`pauth_key_enabled`).
- After a change, the patch calls `arm_rebuild_hflags`, because the A64 `PAUTH_ACTIVE` translation flag depends on those bits.
- `linux-user/syscall.c` gains the two `case` arms with Linux's argument checks, and EINVAL stubs for the other targets.
- New threads inherit the bits through `cpu_copy`, which copies the whole `CPUArchState`. Exec starts a new qemu, so every key is on again, as on Linux.

**The patch's own test.** `scripts/darwinuser/qemu/pacprctl.S` is a Linux aarch64 program with no C library and no Apple code. It makes 11 checks:

- GET answers 0xf at start, and PACIA signs;
- SET 0xf/0 answers 0, and GET then answers 0;
- with the IA key off, PACIA leaves the pointer unchanged, and AUTIA returns it unchanged;
- turning only IA back on makes GET answer 1, and PACIA signs again;
- APGA in `keys`, `enabled` outside `keys`, and GET with a nonzero argument each answer EINVAL.

`pac703.py prctl` builds it and runs it (`artifacts/inix-703/prctl.txt`):

| qemu | `-cpu neoverse-n2,pauth-impdef=on` | `-cpu cortex-a57` (no PAuth) |
|---|---|---|
| pinned (patch 0001) | rc 0, all 11 checks | rc 1 (EINVAL, as Linux without PAuth) |
| host `/usr/bin/qemu-aarch64` 11.1.3 | rc 1 (EINVAL) | rc 1 |

**Using it.** `run.sh` now takes `QEMU=path` (default `/usr/bin/qemu-aarch64`). It passes the same binary to dxrun as `DXRUN_QEMU`, so children spawned by a Darwin process run under it too. Under the host qemu, dxrun still refuses an arm64 program (`artifacts/inix-703/lanes.txt`, lane `keys-host`, rc 127). Its message now names the pinned build.

## 2. dyld_info, vtool, otool and lipo against the Mac

**The Mac side.** Workflow `codesign-verify-inix-206` (runner `xcode27`, `[apple-builder, apple-xcode27]`) ran `scripts/signing/vm_arm64e_pac.sh` from this branch, run 42119281946 (Xcode 27.0, 27A266a). Its `##### inspect` section runs 12 calls on each image:

- `lipo -info`, `otool -hv`, `vtool -show-build`;
- `dyld_info -fixups`, `dyld_info -validate_only`;
- `objdump --macho --chained-fixups`;
- `otool -l`, `otool -tv -s __TEXT __auth_stubs`;
- `otool -s` on `__DATA_CONST __auth_got`, `__DATA_CONST __auth_ptr`, `__DATA __auth_ptr` and `__DATA_CONST __cfstring`.

It runs them on:

- the ten committed lld-linked images, `artifacts/inix-206/lld/`;
- the ten images Apple ld links there from the same objects. These come back in base64 and are committed as `artifacts/inix-703/apple-x27/`.

The new `##### INIX-703` section records each tool's identity on the Mac:

- `dyld_info`, `vtool`, `lipo` and `lldb` are `Mach-O 64-bit executable arm64`.
- `otool` is a symlink to `llvm-otool`, also arm64.

**The dxrun side** (`pac703.py tools`):

- The same 11 calls (all but `objdump`, see below) run on the same 20 images under dxrun.
- The tools are the Xcode 27 binaries from 701's tart-image root, unchanged: `dyld_info`, `vtool`, `lipo`, and `llvm-otool` for `otool`.
- The run used `DXRUN_NOPATCH` with the dxtrap plugin, `QEMU` set to the pinned build, and 8 calls at a time.
- Inputs sit at the Mac's paths: `docs/research/...` relative to the working directory, and `$TMP/apple/...`.
- `TZ=PST8PDT` is set because that is the Mac runner's zone, and `otool -l` prints `LC_LOAD_DYLIB` time stamps in local time.
- Normalisation, on both sides:
  - the Mac runner's checkout prefix is removed;
  - its `mktemp -d` path becomes `$TMP`;
  - the Xcode path becomes `$XCODE.app`.

  Trailing spaces are kept.

**Result** (`pac703.py compare-tools docs/research/artifacts/inix-703 docs/research/artifacts/inix-703/mac-results.txt`):

| tool | calls | exact (rc and every line) |
|---|---|---|
| dyld_info (`-fixups`, `-validate_only`) | 40 | 40 |
| vtool (`-show-build`) | 20 | 20 |
| otool (`-hv`, `-l`, `-tv -s`, 4 `-s`) | 140 | 140 |
| lipo (`-info`) | 20 | 20 |
| total | 220 | 220 |

This includes the full chained-fixup listings: `auth-rebase` and `auth-bind` with diversity, address diversity and key. It also includes every load command, and the raw `__auth_got`, `__auth_ptr` and `__cfstring` words.

`llvm-otool` runs `otool-classic` for some flags (an error names it), so these calls also cover spawning an arm64 child: the child gets its own qemu and asks for the keys off itself.

**Not compared: `objdump`.** Xcode's `objdump` (`llvm-objdump`) is not in the root. Adding it is a `sysvol.py closure` away; this row did not do that.

**Against the Xcode 26 transcript.** For the record, the same run against 206's Xcode 26.0 transcript gives 174 exact. Every difference has a known cause:

- 40 calls are missing from that transcript, which is cut short.
- 6 calls use `lld/pac-macos.exe` and `pacsw-macos.exe`. 7.INIX-429 rewrote their cpusubtype to USR01 after 206 ran, so dyld_info prints `[arm64e.v1]` where 206 printed `[arm64e]`.

The Xcode 27 run above is the comparison that counts.

## 3. lldb

- **`lldb --version`** (`lanes.txt`, lane `lldb-version`): rc 0. Standard output is the Mac's two lines, `lldb-2103.0.34.103` and `Apple Swift version 6.4 (swiftlang-6.4.0.34.1 clang-2100.3.34.1)`. Before this row, under 701, lldb died with a PAC failure at `0x1800a4c08`. On standard error, lldb's embedded Python complains that `/Applications/Xcode.app/.../Python3.framework` is missing: the root holds only lldb's closure, without the Python framework.
- **`process launch`** (lane `lldb-launch`): `target create` works. `process launch` then fails with `error: failed to send the handshake ack`. lldb starts debugserver, and debugserver has to control another task: `task_for_pid`, exception ports, thread state and memory. dxrun answers `task_for_pid` only for the caller itself (`mach.c`), and each Darwin process is its own Linux process. Adding cross-process task ports to dxrun (a Mach port broker between the processes) is not small, so lldb launch and attach stay refused, with that as the blocker.
- **A dxrun path leak, seen on the way.** lldb reports `Current executable set to '<host path of the root>/...'`. Some path call (realpath or `F_GETPATH`) hands back the host path, not the Darwin path. This row does not fix it.

## 4. The PAC probe tamper forms on the Mac

- **The static probe (`artifacts/inix-676/dxrun/pac676-probe`)** is refused on the Mac:
  - `codesign -s - -f` answers `main executable failed strict validation` (rc 1);
  - each of its three forms is killed (rc 137);
  - so it cannot serve as a Mac oracle.
- **The dynamic probe.** The Mac job derives `pac703-dyn.s` from `probe.s` with `sed`: the entry is `_main`, and argc comes from x0, not `[sp]`. Apple clang links it for arm64e and codesign ad hoc signs it. The image comes back as `artifacts/inix-703/pac703-dyn`.

Results (`pac703.py compare-probe`; standard output equal in all three):

| form | Mac (Xcode 27, macOS 26.5 VM) | dxrun (pinned qemu, PAC-kept cache) |
|---|---|---|
| no argument | the 7 checks, `pac676 ok`, rc 0 | same, rc 0 |
| `x` (blraa, wrong modifier) | SIGSEGV, rc 139; report: `KERN_INVALID_ADDRESS at 0xe345000102b24434 -> 0x0000000102b24434 (possible pointer authentication failure)`, ESR Instruction Abort | EXC_ARM_PAC_FAIL / SIGBUS, rc 138 (ESR class 0x1c) |
| `x y` (retab, other sp) | SIGSEGV, rc 139, the same kind of report | rc 138 |

This is 701's FPACCOMBINE difference, now observed on the Mac:

- On the Mac's CPU, which has FEAT_FPAC but not FEAT_FPACCOMBINE, a failed combined instruction poisons the pointer, and the fetch faults.
- qemu's Neoverse N2 has FPACCOMBINE, so the instruction traps.

`compare-probe` records the two forms as known (dxrun 138, Mac 139) and fails on any other change.

**PAC code collisions under qemu.** With 48-bit user addresses and TBI, the PAC field of an instruction pointer is 7 bits, and qemu draws the keys at random for each process. So a wrong signature matches about once in 128 runs:

- One of this row's first probe runs gave `pac676 tamper return NOT caught` (rc 4). Six reruns of that form gave 138 each.
- The same cause made dxrun's own start-up check refuse about 1 run in 128. That check signs one pointer and treats an unchanged result as "no keys". It hit 3 to 4 of the 220 tool calls, as `DXRUN_PAC=1 needs FEAT_PAuth` in a spawned `otool-classic`.
- The fix: dxrun now tries eight modifiers, and decides "no keys" only if all eight leave the pointer unchanged (`main.c`).
- The probe's tamper forms keep the 1-in-128 chance; that is a property of the emulated key size.

## Commands and counts

- `pac703.py selftest` (cell `darwinuser-pac703-selftest`) checks:
  - 220 of 220 calls exact, and 6 broken copies caught (a fixup, an exit code, a dropped call, a time stamp in another zone, a lost trailing space, a truncated transcript);
  - the path normalisation;
  - the probe: 1 exact and 2 known, with 3 broken copies caught;
  - the Mac tool identities, and the refused static probe;
  - the lanes: host qemu refused, pinned qemu runs, lldb version equal, launch refused;
  - `prctl.txt`.
- `pac703.py compare-tools ...` (cell `darwinuser-pac703-compare-tools`): 220 of 220.
- `pac703.py compare-probe ...` (cell `darwinuser-pac703-compare-probe`): 1 exact, 2 known.
- `pac701.py selftest` and `pac676.py selftest` still pass. 701's committed `arm64-tool` lane (refused under the host qemu) is unchanged and still true for that qemu.

## Safety

- **Black-box only.** No Apple binary was disassembled, decompiled or byte-patched. `dyld_info`, `vtool`, `llvm-otool`, `otool-classic`, `lipo` and lldb ran unchanged from 701's tart-image root, a hard-linked copy at `/var/tmp/inix-703/troot`.
- **Nothing rewritten.** The shared cache is 686's extract-only cache, with PAC kept. Every run used `DXRUN_NOPATCH`, so dxrun rewrote nothing in memory.
- **Only qemu was patched.** qemu is open source. The patch follows Linux's open-source `pointer_auth.c` and `sys.c`.
- **Headers only.** dxrun still reads only the Mach-O header's cpusubtype to classify a program, as XNU does.
- **Open-source references only.** The sources read were qemu (`linux-user`, `target/arm`), Linux (`arch/arm64/kernel/pointer_auth.c`, `kernel/sys.c`) and XNU (`kern_exec.c`).
- **Our own code on the Mac.** The PAC probe is this repo's own code, assembled by Apple clang on the Mac.
- **Off-limits paths.** `/var/tmp/inix-660` and `/var/tmp/inix-661` were not read; this row's files are under `/var/tmp/inix-703`.
- **Nothing upstream.** Nothing was posted to qemu or any other project.

## Reproduce

On <ci-node> (x86_64), with 701's root (`/var/tmp/inix-701/troot`):

```sh
T=<data-dir>/toolchains/qemu-11.1.3-inix
systemd-run --user --scope -p IOWeight=10 -p CPUWeight=20 -p RuntimeMaxSec=3000 sh scripts/darwinuser/qemu/build.sh $T
W=/var/tmp/inix-703; E=docs/research/artifacts/inix-703
sh scripts/darwinuser/build.sh $W/bin/dxrun && sh scripts/darwinuser/dxtrap/build.sh $W/bin/dxtrap.so && cp -al /var/tmp/inix-701/troot $W/troot
export DXRUN=$W/bin/dxrun DXTRAP=$W/bin/dxtrap.so DXROOT=$W/troot QEMU=$T/bin/qemu-aarch64
python3 -I scripts/darwinuser/pac703.py prctl $W/prctl $QEMU /usr/bin/qemu-aarch64
gh run view 42119281946 --log > $W/run.log && python3 -I scripts/darwinuser/pac703.py extract $W/run.log $W/mac
python3 -I scripts/darwinuser/pac703.py tools $W/out $E/apple-x27 && python3 -I scripts/darwinuser/pac703.py compare-tools $W/out $E/mac-results.txt
python3 -I scripts/darwinuser/pac703.py probe $W/out $E/pac703-dyn && python3 -I scripts/darwinuser/pac703.py compare-probe $W/out $E/mac-results.txt
python3 -I scripts/darwinuser/pac703.py lanes $W/out
```

The Mac side: `gh workflow run codesign-verify-inix-206.yml -f ref=<branch> -f runner=xcode27`.
