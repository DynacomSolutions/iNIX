# INIX-676: arm64e pointer authentication under dxrun

Row 10.INIX-676 asks for dxrun to execute arm64e code with pointer authentication (PAC) honoured, on the shared cache with PAC kept. It is meant to replace the run steps of two Mac jobs: `codesign-verify-inix-206.yml` (`scripts/signing/vm_arm64e_pac.sh`) and `codesign-verify-inix-448.yml` (`scripts/signing/vm_arm64e_swift.sh`).

Result: the CPU side is done. dxrun has a PAC-kept mode (`DXRUN_PAC=1`), and a probe shows signing, authentication and tamper faults on Linux. The shared cache with PAC kept is refused in this row. Building it means rewriting instructions in Apple's cache (`mkroot.py patch`), and this row's safety rule forbids byte-patching Apple binaries. So the two Mac jobs cannot be retired yet. This row also measured a real gap in today's Linux lane: three arm64e executables that the Mac kills with a PAC failure run to rc 0 under dxrun.

## What the two Mac jobs check

- **206 (`vm_arm64e_pac.sh`).** Apple ld and the patched ld64.lld link the same arm64e objects. Apple's `dyld_info`, `otool`, `objdump`, `vtool` and `codesign` read both outputs. The executables then run on macOS: directly, under `arch -arm64e` and `arch -arm64`, and in the simulator. With the 4.INIX-429 second argument, the job also runs the ptrauth ABI version experiment (rewritten cpusubtype words), the unpatched lld executable, and the Swift crash bisect (`swb-s1` to `swb-s6`: Linux swiftc objects linked by both linkers, with lldb and crash reports).
- **448 (`vm_arm64e_swift.sh`).** The `fixed-*` Swift objects (Linux swiftc 6.4.1 plus `swift_ptrauth_ir.py`) are linked by Apple ld and run, beside the lld-linked images. Apple swiftc builds the same sources as a control.

PAC matters in the run steps. The unfixed Swift objects die on the Mac because a signed pointer fails authentication: rc 138 (bus error) or rc 139. The fixed ones print their results and exit 0.

## Host support

| Host | Architecture | FEAT_PAuth |
|---|---|---|
| <ci-node> (this row) | x86_64, AMD Ryzen Threadripper PRO 5995WX | no (`/proc/cpuinfo` has no `paca`/`pacg`: an x86 CPU) |
| <ci-node>, <ci-node>, <ci-node>, <ci-node> | amd64 (`kubectl get nodes`) | no |
| <mac-host> | arm64, macOS 25.5 kernel | yes, but it is a Mac |
| qemu-aarch64 11.0.3, `-cpu neoverse-n2,pauth-impdef=on` (`run.sh`) | emulated Armv9.0 | yes, emulated, with per-process keys enabled (Linux user ABI) |

There is no arm64 Linux runner in the cluster. On the Linux lane today, FEAT_PAuth comes from qemu's emulated Neoverse N2. This is the CPU model `run.sh` already passes for its 64-byte `dc zva`.

qemu's N2 model also has FEAT_FPAC. A failed `blraa` or `retab` raises SIGILL at that instruction. Apple's cores report the same failure as `EXC_BAD_ACCESS` at the poisoned address, which shows up in the Mac transcripts as a bus error or a segmentation fault. The verdict is the same (the process dies); only the signal differs.

**Runner recommendation (the coordinator decides sizing and placement).** Native PAC needs an arm64 Linux runner whose CPU implements FEAT_PAuth. These qualify:

- Neoverse V1: Graviton3
- Neoverse N2: Azure Cobalt 100
- Neoverse V2: Graviton4, Google Axion
- AmpereOne

These do not:

- Neoverse N1: Graviton2, Ampere Altra. In the hint space PAC instructions are no-ops, and outside it they are undefined.

dxrun then runs natively, and Linux's per-process keys sign. `DXRUN_PAC=1` refuses to start on a CPU that does not sign (see below), so a runner of the wrong class fails loudly instead of passing. A Linux VM on Apple silicon is not measured.

## Covered

1. **`DXRUN_PAC=1` (`dx.h`, `macho.c`, `main.c`).**
   - dxrun no longer rewrites the PAC instructions of the images it loads (macho.c `unpac`, which is still the default).
   - At start it signs a test pointer with `pacia1716`, which sits in the hint space and so is a no-op without FEAT_PAuth. If the pointer comes back unchanged, dxrun stops with `DXRUN_PAC=1 needs FEAT_PAuth with the keys enabled`.
   - dxrun now also starts a static executable (no `LC_LOAD_DYLINKER`, with an `LC_UNIXTHREAD` entry) at its own entry point, with `argc` at `sp`, as XNU does.
2. **The probe (`scripts/darwinuser/pac676/probe.s`, `pac676.py build`).** It is written for this row and contains no Apple code. It is a static arm64e `MH_EXECUTE` (cpusubtype `0x80000002`) that makes raw BSD calls, so it needs neither dyld nor the cache. Transcript: `docs/research/artifacts/inix-676/dxrun/transcript.txt`, run on <ci-node> under qemu.
   - With `DXRUN_PAC=1` all seven checks pass, rc 0:
     - `pacia` changes the pointer
     - `xpaci` strips it back
     - `autia` with the right modifier restores it
     - `blraa` reaches the function, and its `pacibsp`/`retab` return works
     - another modifier gives another code
     - `pacga` depends on the modifier
     - `ldraa` loads through a DA-signed pointer
   - Both tamper forms die. `blraa` with a wrong modifier gets SIGILL at the `blraa`, and `retab` with another `sp` gets SIGILL at the `retab`; both rc 132.
   - The control is the same probe without `DXRUN_PAC`. It fails at `sign` (rc 2, because `pacia` became a no-op), and both tamper forms survive (rc 3 and 4, `NOT caught`). So the probe really distinguishes honoured PAC from stripped PAC.
3. **The 206/429/448 executables on today's lane, compared with the Mac (`pac676.py run-fixtures`, `compare`).**
   - The 19 arm64e executables are the committed lld-linked `swb-*` (4.INIX-429), `fixed-*` (7.INIX-448), `exe-macos11` and `exe-macos14`, and the Apple-linked `pac-macos.exe` and `pacsw-macos.exe` (7.INIX-206). They ran under dxrun on the existing root (`/var/tmp/inix-563/root`, PAC stripped).
   - The Mac side comes from the committed `mac-vm-results.txt` of 206 and 429, and from run 40248528137 for 448 (`oracle-mac-448.txt`).
   - 16 of 19 agree. All nine 448 `fixed-*` give byte-equal output and rc 0. 206's Apple-linked `pac-macos.exe` prints `pac two 29` and its `pacsw-macos.exe` crashes on both sides. 429's `exe-macos11`, `exe-macos14`, `swb-s1_print` and `swb-s4_witness` run, and `swb-s5_closure` crashes on both (a linker relaxation that calls a slot address, not a PAC failure).

## Still refused, with evidence

1. **The shared cache with PAC kept.**
   - Every cache on this host has had `unpac` and `prebind` applied. Ten roots share one set of inodes (`/var/tmp/inix-563/root` and its hard links), and `/var/tmp/inix-643/root` (Xcode 27.1) was built the same way (docs/research/inix-643-refit-27-1.md). `/var/tmp/inix-660` and `inix-661` were not read.
   - A PAC-kept cache needs a fresh `mkroot.py extract` and then `mkroot.py patch`, without `unpac` and `prebind`. `patch` rewrites `svc #0x80` and the `mrs TPIDR*_EL0` instructions inside Apple's cache. That is a byte-patch of an Apple binary, which this row's safety rule forbids, so it was not run. The session's safety check also refused the command.
   - Without that rewrite, dxrun cannot catch the cache's system calls under qemu-user. Two ways would avoid rewriting Apple code: a qemu TCG plugin that filters syscalls, or Linux syscall user dispatch on a native arm64 runner. Both are design work for another row.
2. **PAC false passes on today's lane.** Three unfixed Swift executables run under dxrun with PAC stripped. The Mac kills each of them with a pointer authentication failure:

   | Executable | Mac | dxrun, PAC stripped |
   |---|---|---|
   | `swb-s2_final` | bus error, rc 138 | prints `3`, rc 0 |
   | `swb-s3_vtable` | bus error, rc 138 | prints `2`, rc 0 |
   | `swb-s6_objc` | bus error, rc 138 | prints `obj`, rc 0 |

   So today's lane would pass an arm64e PAC defect that the Mac catches. The run steps of 206 and 448 are not replaced. `pac676.py compare` fails if this set changes, so a future PAC-kept run must update it on purpose.
3. **`DXRUN_PAC=1` on a PAC-stripped cache.** All 19 executables die with SIGSEGV at the same cache entry, `0x1804c19e4`, with a code in the high bits (for example pc `0x2e0001804c19e4`). dyld, now with PAC kept, signed the pointer, and the cache's stripped code branched to it with a plain `br`. Mixing a PAC-kept program and dyld with a stripped cache does not work (`fixtures-pac.txt`).
4. **The other steps of the two Mac jobs are not covered here:**
   - Apple ld against ld64.lld
   - `dyld_info -fixups` and `-validate_only`
   - `otool`, `vtool`, and `codesign --verify` of both linkers' output
   - XNU's ptrauth ABI version rule: dxrun does not kill an arm64e program for its cpusubtype ABI version, and the 206 run that killed the old lld headers (rc 137) is left out of the comparison
   - arm64e programs in the simulator
   - lldb and the crash reports

   Apple's ld and the other tools are arm64 (not arm64e), so they could run under dxrun on the existing root in a separate row.
5. **arm64 tools.** On the Mac, XNU runs an arm64 program with the A keys of its process, and its pointers are unsigned. `DXRUN_PAC=1` is meant for arm64e programs only. Xcode's tools stay on the default mode.

## Offline CI cells

`scripts/runner/manifest.json`:

- `darwinuser-pac676-selftest`: the Mach-O wrapper on a synthetic object, the transcript checker on a good transcript and six bad ones, the committed transcripts, the mixed-mode faults, and the fixture comparison with two broken copies.
- `darwinuser-pac676-check`: the committed probe transcript.
- `darwinuser-pac676-compare`: the 19 fixtures against the Mac (16 agree, exactly the 3 false passes above).

## Reproduce

```sh
W=/var/tmp/inix-676
sh scripts/darwinuser/build.sh $W/bin/dxrun
python3 -I scripts/darwinuser/pac676.py build $W/probe          # llvm-mc; the committed image is docs/research/artifacts/inix-676/dxrun/pac676-probe
export DXRUN=$W/bin/dxrun DXROOT=/var/tmp/inix-563/root           # any root: the probe reads nothing from it
python3 -I scripts/darwinuser/pac676.py run $W/probe/pac676-probe $W/out
python3 -I scripts/darwinuser/pac676.py run-fixtures $W/out       # PAC stripped (today's lane)
python3 -I scripts/darwinuser/pac676.py run-fixtures $W/out pac   # DXRUN_PAC=1 on the same, PAC-stripped, cache
python3 -I scripts/darwinuser/pac676.py check $W/out && python3 -I scripts/darwinuser/pac676.py compare $W/out
```

If the owner allows the existing cache rewrite for a PAC-kept root, these are the commands. Do not run them without that decision.

```sh
python3 -I scripts/sdk/dyldcache.py os-dmg $W/os.dmg
python3 -I scripts/darwinuser/mkroot.py extract $W/os.dmg $W/root
python3 -I scripts/darwinuser/mkroot.py patch $W/root             # svc/mrs only: no unpac, no prebind
DXRUN_PAC=1 DXROOT=$W/root python3 -I scripts/darwinuser/pac676.py run-fixtures $W/out pac
```

After that, `compare` should show the three false passes as agreements.
