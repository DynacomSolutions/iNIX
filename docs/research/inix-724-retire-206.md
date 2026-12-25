# INIX-724: `codesign-verify-inix-206.yml` retired, the arm64e PAC job on Linux

Row 10.INIX-724 asked to delete `codesign-verify-inix-206.yml` (7.INIX-206 and 7.INIX-429: `scripts/signing/vm_arm64e_pac.sh` on the
Mac) once each of its cells has a Linux (dxrun) lane that gives the Mac's answer. 10.INIX-723 section 2 listed the cells that were still
open: the Apple ld links, `objdump --macho --chained-fixups`, the Apple clang and swiftc builds, `arch`, the ptrauth ABI-version kill,
the simulator runs, lldb on the crashing images and the crash reports.

Result: **every cell that the job compares is EQ, and the workflow is deleted.** The host probes are Mac-only (section 4) and are listed
for 10.INIX-682.

## 1. The lane: the Mac's own script on Linux

`scripts/darwinuser/pac724.py run` runs `scripts/signing/vm_arm64e_pac.sh` itself, with bash on Linux. Nothing of the job is
written again. The script's tools are on `PATH` as shims, and each shim runs Apple's own binary from the Xcode 27 tart image (pin
`xcode-27-cirrus`) under dxrun:

| Name the script calls | What runs |
| --- | --- |
| `xcrun ld`, `clang`, `swiftc`, `otool`, `objdump`, `dyld_info`, `vtool`, `lipo` | the Xcode tool, under dxrun (`SDKROOT` as `xcrun` sets it) |
| `xcrun --find`, `--show-sdk-path`, `--show-sdk-version` | answered from the root's Xcode and its `SDKSettings.json` |
| `codesign`, `arch` | `/usr/bin/codesign`, `/usr/bin/arch`, under dxrun |
| `lldb` (through `tmo`) | Xcode's lldb and debugserver, under dxrun with task ports (10.INIX-705) |
| `xcrun simctl` | `scripts/darwinuser/simctl.py` (10.INIX-663) |
| an image that `run()` is given | the image under dxrun (`INIX_EXEC`, the one change to the script) |
| `nvram`, `sysctl`, `csrutil`, `sudo`, `DevToolsSecurity` | not run: properties of the Mac VM (section 4) |

The programs run on the extract-only, PAC-kept shared cache (`DXRUN_NOPATCH`, 10.INIX-686), under the pinned qemu. When a process
dies of a signal, `reportcrash` writes its `.ips` report in `$HOME/Library/Logs/DiagnosticReports`, which is ReportCrash's part on
the Mac. The script's own Python then reads the report as it does on the Mac.

**Mac oracle.** Run 42805867888 (`runner=xcode27`, Xcode 27.0 27A266a, macOS 26.5 25F71), taken for this row. The normalised
transcript is `artifacts/inix-724/mac-206-x27.txt.gz`. Run 42806089211 (`runner=xcode26`) was taken as well. The root has Xcode 27,
so the xcode27 run is the reference.

## 2. What changed on the Mac since 723

Today's Mac runs answer three of 723's open cells differently than the older runs that 723 read:

- **The ptrauth ABI-version kill is gone.** On macOS 26.0, XNU killed an image re-tagged with cpusubtype `0x80000002` (rc 137). On
  26.5 the same image runs and prints `pac two 29`, rc 0. dxrun runs it too, so the cell is EQ without a kill rule. The one rc 137 left
  in the job is the static PAC probe of 10.INIX-676, which `pac703.py` covers.
- **lldb never debugs the crashing images.** The images are signed ad hoc without `get-task-allow`. In the runner's non-interactive
  session debugserver cannot take their task port, and lldb's `run` ends with `error: process exited with status -1 (this is a
  non-interactive debug session, cannot get permission to debug processes.)`, rc 1. `bt 12`, `register read` and `disassemble -p`
  never run. So no Apple code is disassembled on the Mac either, and the black-box question that 723 raised for this cell does not
  come up.
- **No arm64e image runs in the iOS simulator.** Each `simctl spawn` of an arm64e executable (Apple-linked or lld-linked, simulator
  or iOS platform, and Apple clang's own arm64e simulator build) fails with `SimXPCErrorDomain code=111`, `Invalid or missing
  Program/ProgramArguments`, rc 111. The arm64 control prints `plain arm64`, rc 0.

## 3. Changes made for the open cells

| Cell | Change | Where |
| --- | --- | --- |
| `arch -arm64e` / `-arm64` | dxrun reads the cpu subtype preferences of `posix_spawnattr` (`psa_subcpuprefs`, offset 112). `arch -arm64e` asks for subtype `CPU_SUBTYPE_ARM64E` only, so an arm64 image fails with EBADARCH: `Bad CPU type in executable`, rc 1, as on the Mac. `arch -arm64` runs an arm64e image. | `dxrun/spawn.c`, `macho.c` |
| PAC failure of a combined instruction (`swb-*-s5_closure`) | The Mac's CPU has FEAT_FPAC without FEAT_FPACCOMBINE: `AUT*` traps (EXC_ARM_PAC_FAIL, SIGBUS), but a failed `BRAA` branches to the corrupted pointer, which then faults (SIGSEGV, translation fault). qemu patch 0002 adds a CPU property `pauth-fpac-combined`. The lane runs with `pauth-fpac-combined=off`, and `s5_closure` gives SIGSEGV, rc 139, as on the Mac (10.INIX-701 had mapped 138 against 139). | `qemu/patches/0002-...`, `run.sh` (`DXRUN_QEMU_CPU`) |
| crash reports | dxrun writes a crash record at a fatal signal: the syndrome, fault address, pc, lr, frame chain, instruction word of a PAC failure, and where the program and dyld are mapped. `pac724.py reportcrash` turns it into the `.ips` fields that the job prints: `exception` (codes `0x105` and the instruction word for EXC_ARM_PAC_FAIL, from XNU's `handle_pac_fail`; `KERN_INVALID_ADDRESS` otherwise), `termination`, the frames with image offsets and symbols (the images' nlist tables, and the shared cache's nlist through `simsym.py`, demangled), and `threadState` esr/pc/far. | `dxrun/signal.c`, `pac724.py` |
| lldb on the swb images | debugserver gets a task port only for a program signed with `get-task-allow`, as on the Mac (lldb705's `dbg705` is signed with it, and is still debugged). `kern.proc.all` lists the Darwin processes, and `kinfo_proc` carries `cr_uid`, so debugserver's diagnosis after the refusal follows the Mac's path. `DXRUN_NOGUI=1` gives a session without graphic access, the runner's. lldb's `run` needs a Darwin shell: `/bin/zsh` is in the root, and `SHELL=/bin/zsh`. | `dxrun/bsd.c`, `dbg.c`, `misc.c` |
| arm64e in the simulator | `simctl.py spawn` refuses an arm64e executable with the Mac's code-111 error (`coresim_errors.json`, `spawn-arm64e`). | `simctl.py` |
| `simctl list runtimes` | The Mac image has iOS, tvOS, watchOS and visionOS 27.0. iOS, watchOS and visionOS are the unpacked runtimes of 675 and 674. <ci-node> holds no unpacked tvOS runtime (no 7-Zip on the host), and the job runs nothing on tvOS. `pac724.py listing-runtime` makes a list-only bundle from the tvOS asset's own `Info.plist` on the image (`MobileAssetProperties`: 27.0, 24J360). | `pac724.py` |
| `objdump --macho --chained-fixups` | `llvm-objdump` (and the `objdump` link) are in the root. | `root/data.txt` |
| `run.sh` | On <ci-node>, user-systemd reloads made `systemd-run` fail to start a scope before the program ran ("Transport endpoint is not connected", "Connection timed out"), and three calls failed in early runs. `run.sh` now writes a marker inside the scope and retries only a scope that never started (up to 5 times, silently), so a program never runs twice. Its output, exit code and wait status (death by signal included) are as before; checked by hand against main's `run.sh` for a normal exit, rc 1, SIGBUS and SIGSEGV, and with a stand-in `systemd-run` that fails twice. | `run.sh` |
| root | `otool` (the link to `llvm-otool`, the name the script uses), `/usr/bin/arch`, `/bin/zsh`, `/bin/bash`, `/bin/sh`, Xcode's Python standard library and `/usr/share/terminfo` (lldb). | `root/data.txt`, `root/system.txt` |

No Apple binary is changed. The cpusubtype rewrite of the ABI-version experiment is the job's own step on its own test images, on both
sides.

## 4. Compare

`pac724.py compare` checks each call in order: the command after normalisation, its exit code, and every output line. It also checks
the text lines between calls, the crash-report section, and the bytes of the ten Apple-linked images that the job prints in base64.

Masked on both sides: the mktemp directory, the checkout prefix, the Xcode path, `$HOME`, NSLog time stamps and pid:tid, the date and
owner of `ls -l` lines, simulator UDIDs, and in crash reports the pid, the report's time stamp, the absolute pc, and the value of a
pointer that failed authentication (its PAC bits come from per-process keys; two Mac runs differ there too). Frames in dyld are
compared by symbol, not by offset: the root's `/usr/lib/dyld` is macOS 26.6.2 (25G83), the runner's 26.5 (25F71). Frames in the
shared cache keep their offsets (libobjc `readClass` +0x18c08 on both sides).

Dropped, each from one side only and each because it is the host shell or the emulator, not the program:

- Mac: bash's own line for a death by signal (`line 8: PID Bus error: 10`), only after its signal is checked against the call's rc.
- Mac: bash 3.2's notice of the end of the job's `tmo` watchdog (`Terminated: 15 ( sleep 90; kill -9 $p ... )`). Linux bash 5 does
  not print it.
- Linux: qemu-user's `uncaught target signal 11` line and coreutils timeout's `the monitored command dumped core` (`run.sh`).

One value is corrected in the report rather than masked. qemu-user reports every missing mapping as a level-3 translation fault
(`target/arm/tcg/tlb_helper.c`). An address outside the 48-bit range (the corrupted pointer of `s5_closure`) faults at level 0 on the
CPU, and the report says so (ESR `0x82000004`, as on the Mac).

| Section | Calls | Verdict |
| --- | --- | --- |
| host: `xcrun ld -version_details`, `xcrun --find`, the SDK lines | 2 | EQ |
| Apple ld link of the 206 objects (10 links) | 10 | EQ |
| Apple clang `pac.m`, `plain.c` arm64/arm64e, `pac-native.o`, its Apple ld link | 5 | EQ |
| `otool -hv` of the objects (ptrauth ABI version) | text | EQ |
| inspect: `lipo`, `otool` (7 forms), `vtool`, `dyld_info` (2), `objdump --macho --chained-fixups` on 24 images | 264 | EQ |
| codesign (`-dv`, `-s - -f`, `--verify`), run, `arch -arm64e`, `arch -arm64` | 66 | EQ |
| ABI-version experiment (cpusubtype rewritten, re-signed, run) | 9 | EQ |
| 429: unpatched lld-linked run | 3 | EQ |
| 429: ABI rule per output kind and platform (Apple ld, incl. kext and the refused preload) | 13 | EQ |
| 429: Swift bisect (Apple ld link, runs of 6 Apple-linked and 6 lld-linked images, 6 Apple swiftc builds and runs) | 30 | EQ |
| 429: crash detail (lldb refusal, `otool -l`, `dyld_info`), `ls` of DiagnosticReports, 4 crash reports | 11 + text | EQ |
| 429: compiler comparison (Apple swiftc objects against the Linux ones, `otool -rv`/`-tvV`/`-s`, lldb refusal) | 25 | EQ |
| simulator: `simctl list runtimes`, boot, arm64 control, `otool -hv` and spawn of Apple clang's arm64e simulator build, 4 arm64e spawns (code 111), shutdown | 10 | EQ |
| the ten Apple-linked images (base64) | 10 | EQ (byte for byte) |

`compare` result on the committed transcripts (`artifacts/inix-724/dx-206.txt.gz`, Linux run of 10 November 2026, against
`mac-206-x27.txt.gz`): **458 calls and images EQ, 0 DIFF.**

Not compared here:

| Cells | Why |
| --- | --- |
| `##### INIX-703` section (10 calls) | compared by `pac703.py` (10.INIX-703) |
| `##### INIX-705 lldb` section | compared by `lldb705.py` (10.INIX-705) |
| host probes: `nvram boot-args`, `sysctl kern.bootargs hw.*`, `csrutil status`, `sudo -n true`, the unified log through `sudo log show`, and `xcodebuild -version`, `sw_vers`, `uname -a`, `DevToolsSecurity -status` | **Mac-only.** They print properties of the Mac VM (boot arguments, SIP, sudo rights, the kernel's own log), not of a tool or a program. There is nothing on Linux to give the same answer. Listed for 10.INIX-682. |

lldb `disassemble -p` at a pc in Apple code: the call is in the script, but on the Mac lldb never gets to it (section 2). So there is
no output to compare, and nothing is disassembled on either side.

## 5. The workflow

`codesign-verify-inix-206.yml` is deleted, and its entry leaves `RETAINED` in `scripts/ci/no_mac_runners.py`. While the Mac runners
are up, a fresh Mac oracle is `gh workflow run xctest-oracle.yml -f ref=<branch> -f script=scripts/signing/oracle206.sh -f runner=xcode27`.
It uses the same markers, so `pac724.py extract` reads it. `pac703.py extract` and `lldb705.py extract` read the same log, as before.

Offline CI cells (`scripts/runner/manifest.json`): `darwinuser-pac724-selftest` and `darwinuser-pac724-compare`. They check the
committed transcripts, and the checker against broken copies (a changed output, rc, crash frame, signal, simulator code, lldb answer,
image byte, and a cut transcript). The live lane is run by hand (section 6).

## 6. Reproduce

On <ci-node> (x86_64), with the root of 723 hard-linked:

```sh
W=/var/tmp/inix-724; T=<data-dir>/toolchains
QEMU_TARBALL=... sh scripts/darwinuser/qemu/build.sh $T/qemu-11.1.3-inix-0002      # patches 0001 and 0002
sh scripts/darwinuser/build.sh $W/bin/dxrun && sh scripts/darwinuser/dxtrap/build.sh $W/bin/dxtrap.so
cp -al /var/tmp/inix-723/troot $W/troot
export INIX_PYDEPS=/var/tmp/inix-643/pydeps INIX_LIBLZFSE=/var/tmp/inix-643/lib/liblzfse.so INIX_LAYER_CACHE=/var/tmp/inix-723/layers
tail -4 scripts/darwinuser/root/data.txt | sed "s#\$ROOT#$W/troot#g" | SYSVOL_NAME=Data python3 -I scripts/darwinuser/sysvol.py many
grep -P '^tree\t\S*Python3' scripts/darwinuser/root/data.txt | sed "s#\$ROOT#$W/troot#g" | SYSVOL_NAME=Data python3 -I scripts/darwinuser/sysvol.py many
tail -5 scripts/darwinuser/root/system.txt | sed "s#\$ROOT#$W/troot#g" | python3 -I scripts/darwinuser/sysvol.py many
A=com_apple_MobileAsset_appleTVOSSimulatorRuntime/f6a3a9321156c52c0d245f50953d9867b2b139ab.asset
printf 'get\t/System/Library/AssetsV2/%s/Info.plist\t%s\n' $A $W/tv-Info.plist | SYSVOL_NAME=Data python3 -I scripts/darwinuser/sysvol.py many
python3 -I scripts/darwinuser/pac724.py listing-runtime $W/tv-Info.plist tvOS $W/rt/tvos.simruntime
C=$PWD/scripts/darwinuser
export INIX_SIMRUNTIMES="/var/tmp/inix-675/rt/ios.simruntime=$C/coresim_catalogue.json:$W/rt/tvos.simruntime=$C/coresim_catalogue_tvos.json:/var/tmp/inix-675/rt/watchos.simruntime=$C/coresim_catalogue_watchos.json:/var/tmp/inix-674/rt/xros.simruntime=$C/coresim_catalogue_xros.json"
gh run view 42805867888 --log > $W/mac.log && python3 -I scripts/darwinuser/pac724.py extract $W/mac.log $W/mac-206-x27.txt
DXRUN=$W/bin/dxrun DXTRAP=$W/bin/dxtrap.so DXROOT=$W/troot QEMU=$T/qemu-11.1.3-inix-0002/bin/qemu-aarch64 \
  systemd-run --user --scope -p RuntimeMaxSec=14400 -p IOWeight=10 python3 -I scripts/darwinuser/pac724.py run $W/out
python3 -I scripts/darwinuser/pac724.py compare $W/out/dx-206.txt $W/mac-206-x27.txt
```

A run takes about 90 minutes (the Apple swiftc builds take most of it under qemu). Run it on a quiet host. lldb's `run` expands its arguments through `$SHELL -c lldb-argdumper` with a fixed time limit (Xcode 27's
lldb has no `platform.shell-expand-timeout` setting). Under dxrun that takes about 3.3 s, but during a host load spike (load average
near 480) one of the six lldb calls ran out of time ("shell expansion failed (reason: timed out ...)"), and that run was discarded.

## Safety

No Apple binary was disassembled, decompiled or byte-patched. Apple's tools and the job's images ran unchanged, and only their outputs
were read. Crash reports are made from register state, the frame chain and symbol tables (nlist). The added root files come from the
public Xcode 27 tart image (pin `xcode-27-cirrus`). qemu patch 0002 is local, as 0001 is, and is not posted upstream.
