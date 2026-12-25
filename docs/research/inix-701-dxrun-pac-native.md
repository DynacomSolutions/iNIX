# INIX-701: dxrun PAC failures as the Mac reports them, syscall user dispatch, and Apple's Mac-side tools

Row 10.INIX-701 follows 10.INIX-676 and 10.INIX-686. Under qemu, an unpatched shared cache with PAC kept already ran with the dxtrap plugin, and all 19 arm64e fixtures matched the Mac's verdict. The exit code did not match: a PAC failure gave SIGILL (rc 132) where the Mac gives 138. The row had three goals:

1. Give a PAC failure the Mac's signal and exit code under dxrun.
2. Build the no-patch trap path for native arm64 hosts, using Linux syscall user dispatch and a TPIDR strategy that rewrites no Apple byte.
3. Compare Apple's Mac-side tools (`dyld_info`, `codesign`, lldb) under dxrun with the Mac, and refuse the rest with reasons.

Result:

1. **Done.** 18 of the 19 fixtures now give the Mac's exit code and first line exactly. This includes the three former PAC false passes, which now exit 138. The 19th, `swb-s5_closure`, gives 138 where the Mac gives 139. The cause is known and explained below.
2. **Done for system calls; refused for TPIDR.** `DXRUN_NOPATCH=sud` traps Darwin's `svc` with syscall user dispatch, without the plugin. It was tested under qemu-user, which emulates the prctl. No mainline arm64 kernel has syscall user dispatch. No Linux ABI lets user code set `TPIDRRO_EL0`, so the TPIDR half needs a kernel change. The org pool has no arm64 Linux runner.
3. **codesign done; dyld_info, vtool and lldb refused.** Apple's arm64e `codesign` runs under dxrun on the PAC-kept, never-patched cache. All 30 calls of the 206 job give the Mac's output and exit code exactly. `dyld_info`, `vtool` and lldb are arm64 programs. They are refused, for the reasons given under point 3.

## 1. A PAC failure gives SIGBUS and rc 138

**What the Mac does.** The Mac's crash reports for `swb-*-s2_final`, `s3_vtable` and `s6_objc` (`artifacts/inix-429/mac-vm-results.txt`) say:

- `EXC_BAD_ACCESS`, subtype `EXC_ARM_PAC_FAIL`, codes `0x105, 0xdac11a30`
- signal SIGBUS

XNU's open source says the same:

- `osfmk/arm64/sleh.c`: on exception class `ESR_EC_PAC_FAIL`, `handle_pac_fail` raises `EXC_BAD_ACCESS | EXC_PTRAUTH_BIT` with code `EXC_ARM_PAC_FAIL`. The second code is the instruction word, so the Mac's `0xdac11a30` is the same word dxrun reports at the same cache address.
- `bsd/uxkern/ux_exception.c` turns any `EXC_BAD_ACCESS` whose code is not `KERN_INVALID_ADDRESS` into SIGBUS. The shell reports that as 128 + 10.

So the Mac's CPU has FEAT_FPAC, as qemu's Neoverse N2 does. The two differ only in the signal the kernel chooses.

**How dxrun now sees it (`signal.c`).** dxrun reads the exception syndrome, not the instruction:

- Linux (`arm64_notify_die` sets `thread.fault_code` to the ESR) and qemu-user (`signal_for_exception`) both put an `esr_context` record (`ESR_MAGIC`) in the signal frame of a synchronous fault.
- When a SIGILL's ESR has exception class 0x1c (FPAC), dxrun treats it as XNU does. A Darwin SIGBUS handler, if the program has one, gets Darwin signal 10 with `BUS_ADRALN` and the fault address. Otherwise dxrun prints `pointer authentication failure (ESR ..., FPAC): Darwin EXC_BAD_ACCESS EXC_ARM_PAC_FAIL, SIGBUS` and the process dies.
- No instruction is read or decoded to make this decision.

**The process now dies with the Darwin signal number.** dxrun's `wait4` hands statuses to Darwin parents unchanged, so a status has to carry Darwin's numbering. For SIGTRAP, SIGILL, SIGFPE and SIGSEGV the two numberings are the same. For SIGBUS they differ: Darwin uses 10 and Linux uses 7. dxrun now ends the process with signal 10, which is SIGUSR1 on Linux and also terminates by default. A Darwin parent sees SIGBUS, and the shell sees 138, as on the Mac. This also applies to genuine bus errors: before this row they ended with rc 135. On the PAC-stripped lane, the rerun of the 19 fixtures gives the same rows as 676: 16 agree and 3 are PAC false passes.

**Results (`docs/research/artifacts/inix-701/dxrun/fixtures-nopatch.txt`, `pac676.py compare DIR exact`):**

| Fixture | Mac | dxrun before (686) | dxrun now |
|---|---|---|---|
| `swb-s2_final`, `swb-s3_vtable`, `swb-s6_objc` (former false passes) | 138 | 132 | **138** |
| `pacsw-macos.exe` (Apple ld) | 138 | 132 | **138** |
| 14 fixtures that run | rc 0 and the Mac's first line | same | same |
| `swb-s5_closure` | 139 | 132 | 138 (known difference) |

**Why `swb-s5_closure` still differs.** Its failure is a combined authenticate-and-branch (`blraa`) in its own code, linked by lld. The two CPUs handle that case differently:

- **The Mac's CPU** has FEAT_FPAC but not FEAT_FPACCOMBINE. XNU's `user_fault_matches_pac_error_code` says so in its comment: on FPAC devices without FPACCOMBINE, a combined instruction does not trap. It poisons the pointer and branches. The fetch then faults at the poisoned address (`KERN_INVALID_ADDRESS at 0x3813000104628048 ... possible pointer authentication failure` in the Mac report), so the result is SIGSEGV, rc 139.
- **qemu's Neoverse N2** has FPACCOMBINE (`ID_AA64ISAR1.APA = 5`). No qemu CPU model has FPAC without it: Neoverse V1 is 3 and N2 is 5, and the `pauth*` properties do not change the level.

The ESR does not say whether the trapped instruction was combined. Telling the two cases apart would mean classifying the trapped instruction, and this row does not do that. `compare exact` therefore records this one fixture as a known difference, expecting dxrun 138 and Mac 139. It fails if anything else changes. The two PAC probe tamper forms (`blraa`, `retab`) are also combined instructions. dxrun gives them 138. On the Mac's CPU they would be fetch faults (139); the probe has not been run on the Mac.

## 2. Native arm64 hosts: syscall user dispatch and TPIDR

**`DXRUN_NOPATCH=sud` (`main.c`, `trap.c`, `thread.c`, `signal.c`, `run.sh`).**

- At start, and again on every thread that runs Darwin code (`bsdthread_create`, workqueue threads), dxrun calls `prctl(PR_SET_SYSCALL_USER_DISPATCH, PR_SYS_DISPATCH_ON, start, length, NULL)`. The allowed range is dxrun's own image (`__ehdr_start` to `_end`).
- Every system call made from outside that range then raises SIGSYS with `si_code` `SYS_USER_DISPATCH`. The kernel skips the call and leaves pc just after the `svc`. dxrun's handler serves it as a Darwin call, through the same path a rewritten `svc` or the dxtrap trampoline uses.
- dxrun's own system calls and its signal restorer lie inside its image, so they are not dispatched.
- SIGSYS is never blocked for Darwin code, and a Darwin `sigaction` on Darwin SIGSYS (Linux 31) is recorded but not installed.
- Nothing reads, decodes or rewrites the `svc`.
- If the prctl fails, dxrun refuses to start: `DXRUN_NOPATCH=sud needs syscall user dispatch ...: this kernel answered ...`.

**Tested under qemu-user.** qemu 11.1 emulates the prctl for every target (`linux-user/syscall.c`, `sys_dispatch`), so the arm64 code paths of dxrun ran on <ci-node> without the plugin (`transcript.txt`, lanes `sud-*`):

- `sud-pac`: the 676 PAC probe passes all seven checks, with no plugin and nothing rewritten. dxrun reports its first dispatched Darwin `svc`.
- `sud-pac-call` and `sud-pac-ret`: both tamper forms die with the PAC failure as SIGBUS, rc 138.
- `sud-trap`: the 686 probe's two system call checks pass (`getpid` with its registers kept and carry clear, `close(-1)` giving EBADF with carry set). Its `tsd` check then fails, rc 2: `mrs TPIDRRO_EL0` reads 0.
- `sud-cache`: `swb-s1_print` on the PAC-kept cache dies in dyld at its first TSD read, with SIGSEGV at fault address 0x8. This is the same gap on Apple code.

**Native kernels do not have it.** In Linux v7.4-rc1 (master) and in linux-next, only x86 selects `ARCH_SUPPORTS_SYSCALL_USER_DISPATCH`. `SYSCALL_USER_DISPATCH` also depends on `GENERIC_ENTRY`, and arm64 selects only `GENERIC_IRQ_ENTRY` (`arch/arm64/Kconfig`). On every released arm64 kernel, the prctl answers EINVAL and dxrun refuses. That is the refusal path; it could not be run on <ci-node>, because qemu emulates the call.

**TPIDR: no strategy without a rewrite.** Darwin reads its TSD base from `TPIDRRO_EL0` and its CPU number from `TPIDR_EL0`. On AArch64 Linux:

- `TPIDRRO_EL0` is held at 0 for user tasks. `tls_thread_switch` writes 0 for every non-compat task.
- A user write to `TPIDRRO_EL0` is undefined.
- No prctl or ptrace regset sets it.
- The ways around this all touch Apple code, so this row does not use them:
  - Rewriting the `mrs` (686's patch) is a byte-patch.
  - Emulating the faulting TSD load would mean decoding Apple's instruction to find its base register.
  - Mapping a TSD page at address 0 would serve only one thread, and would break Darwin's `__PAGEZERO`.
- A native no-patch lane therefore needs a kernel change that lets dxrun set a thread's `TPIDRRO_EL0`, as XNU does for its threads. Arm64 syscall user dispatch also needs a kernel change. Until then, an arm64 host runs the same qemu-aarch64 TCG lane with the dxtrap plugin. `run.sh` now prefers `DXTRAP` on aarch64 too.

**Hosts.** No PAuth-capable arm64 Linux host is reachable from <ci-node> CI:

- `kubectl get nodes`: <ci-node>, <ci-node>, <ci-node>, <ci-node> and <ci-node> are amd64. `<mac-host>` is arm64 but runs Darwin (a virtual-kubelet node).
- `kubectl get autoscalingrunnersets -n arc-runners`: every org-runner set uses the amd64 `org-runner` image. Only the three `mac-vm-apple*` sets pin to `<mac-host>`, and they are Mac VMs.

The coordinator decides sizing and placement. A native no-patch lane would need an arm64 Linux host with:

- FEAT_PAuth and FEAT_FPAC. Without FEAT_FPACCOMBINE, `swb-s5_closure` would also be exact.
- A kernel carrying two patches: syscall user dispatch for arm64, and a way to set a thread's `TPIDRRO_EL0` from user space.
- `PR_PAC_SET_ENABLED_KEYS`, which mainline has had since 5.13 (see point 3).

Without those kernel patches, an arm64 host gains nothing over <ci-node>'s qemu lane.

## 3. Apple's Mac-side tools

**codesign: 30 of 30 exact (`pac701.py tools`, `compare-tools`, `tools.txt`).**

- What ran: Apple's `/usr/bin/codesign`, the arm64e slice, taken from the macOS system volume of the public tart image by 4.INIX-677's `sysvol.py` closure.
- How: under dxrun with the dxtrap plugin, on the extract-only shared cache with PAC kept. Nothing was rewritten, on disk or in memory.
- What it ran on: the 206 job's ten executables (Apple ld and lld; `pac` and `pacsw`; iOS, iOS simulator and macOS).
- The calls: the job's own three calls on each executable, `codesign -dv`, `codesign -s - -f` and `codesign --verify --strict --verbose=2`.
- Result: every call gives the Mac's exit code and output line for line. This covers "code object is not signed at all" (rc 1) for the unsigned lld iOS images, the full `-dv` description (CodeDirectory size, hash count, flags) for the linker-signed ones, and "valid on disk / satisfies its Designated Requirement" after re-signing. The only normalisation is `/private$TMP` to `$TMP`.

**dyld_info, vtool and lldb: refused.** These three are arm64 programs, not arm64e (`file`).

- **The keys rule.** XNU runs a program whose cpusubtype does not use pointer authentication with user JOP disabled (`bsd/kern/kern_exec.c`: `IMGPF_NOJOP`, `ml_task_set_disable_user_jop`). The arm64e shared cache's PAC instructions then neither sign nor fail in that process.
- **What dxrun did before this row.** Under `DXRUN_NOPATCH`, dxrun kept the keys on. `dyld_info -fixups` died with a PAC failure at `0x1803b47d8` in the cache (a `blraa` on a pointer it never signed). `lldb --version` died at `0x1800a4c08`, the same libobjc spot as `swb-s2_final`. Both failures are artefacts of the emulation. The Mac runs both tools.
- **What dxrun does now.** dxrun follows XNU's rule. For a non-arm64e main executable under `DXRUN_NOPATCH`, it calls `prctl(PR_PAC_SET_ENABLED_KEYS, APIA|APIB|APDA|APDB, 0)`. On a native arm64 kernel, this gives XNU's behaviour with no rewrite.
- **Why that does not help under qemu.** qemu-user does not implement `PR_PAC_SET_ENABLED_KEYS`; it answers EINVAL. The plugin cannot do it either: a test plugin wrote `SCTLR_EL1` through `qemu_plugin_write_register`, the write returned false, and the value was unchanged, because the system registers are read-only to the gdb stub. dxrun therefore refuses with `DXRUN_NOPATCH: ... is arm64, not arm64e; XNU runs it with its PAC keys disabled, and this kernel cannot disable them`.
- **Why the default lane does not help.** The default lane would run these tools, but it rewrites Apple's instructions in memory (`dx_patch_text`, `unpac`) on a cache that `mkroot.py` patched. This row's rule forbids that.
- **lldb has a second reason.** Even with the keys right, debugging a process needs debugserver to control another task: `task_for_pid`, exception ports, thread state, and memory. dxrun answers `task_for_pid` only for the caller itself (`mach.c`). Each Darwin process is its own Linux process, with no cross-process task port.
- **Not tried.** The 206 job's `otool`, `objdump` and `lipo` are the same kind of arm64 Xcode tools. They fall under the same rule and were not run.

**What would unlock dyld_info, vtool and otool.** A one-function qemu linux-user patch that implements `PR_PAC_SET_ENABLED_KEYS` by clearing `SCTLR_EL1.EnIA/EnIB/EnDA/EnDB`, or a native arm64 host as in point 2. lldb would need cross-process task ports in dxrun as well.

## The dxtrap plugin on qemu 11.1

<ci-node>'s qemu is now 11.1.3 (plugin API 7). API 7 drops the plugin id from the vCPU callbacks and adds a userdata pointer to each, so 686's plugin no longer built. `dxtrap.c` now builds against both API 6 and API 7, through the `DXCB_*` macros. On 11.1.3 the trap686 probe gives the same three lanes, 11 Darwin `svc` and 3 `mrs`. `trap686.py check` passes, and the only differences from 686's transcript are addresses (`artifacts/inix-701/dxrun/trap686-qemu11.1.txt`).

## Covered: commands and counts

- `pac676.py compare docs/research/artifacts/inix-701/dxrun exact`: 18 of 19 exact, 1 known. `compare ... nopatch` (686's verdict rule) still gives 19 of 19.
- `pac701.py check docs/research/artifacts/inix-701/dxrun`: 10 lanes. The last is `arm64-tool`: `dyld_info` refused with rc 127 for its PAC keys.
- `pac701.py compare-tools docs/research/artifacts/inix-701/dxrun`: 30 of 30.
- `pac701.py selftest`: the checker against a good transcript and 10 broken ones, the committed lanes, and the exact comparison with 4 broken copies caught. It also checks the Mac crash reports the mapping follows, and the tools comparison with 4 broken copies.
- New offline CI cells: `darwinuser-pac701-selftest`, `darwinuser-pac701-check`, `darwinuser-pac676-compare-exact` and `darwinuser-pac701-compare-tools`.

## Safety

No Apple binary was disassembled, decompiled or byte-patched. `/var/tmp/inix-660` and `inix-661` were not read; this row's files are under `/var/tmp/inix-701`.

- **The roots are unchanged Apple bytes.** The shared cache is 686's `mkroot.py extract` output, hard-linked unchanged. `codesign`, `dyld_info`, `vtool` and lldb were copied unchanged from the tart image's volumes. Every run used `DXRUN_NOPATCH`, so `dx_patch_text` rewrote nothing in memory.
- **The PAC failure is identified from the CPU's syndrome, not the instruction.** The ESR exception class is the CPU's own classification, delivered by the kernel or by qemu.
- **Arm64 tools are classified by their header.** The arm64 rule reads only the Mach-O header's cpusubtype, as XNU's `kern_exec.c` does.
- **Syscall user dispatch classifies by address.** The kernel or qemu decides from the caller's address. Nothing reads the `svc`.
- **Instruction words in the transcripts are as dxrun printed them.** dxrun's fault report prints the faulting pc and instruction word, as in 676 and 686. The Mac crash report prints the same word as its second exception code. These words were compared as numbers, not decoded.
- **Open-source references only.** The sources read were XNU (`sleh.c`, `ux_exception.c`, `unix_signal.c`, `kern_exec.c`, `machine_routines.c`), Linux (`kernel/entry`, `arch/*/Kconfig`) and qemu (`linux-user`, `target/arm`), all open source.

## Reproduce

On <ci-node> (x86_64, qemu-aarch64 11.1, `qemu-plugin.h`), with 686's extract-only root:

```sh
W=/var/tmp/inix-701
sh scripts/darwinuser/build.sh $W/bin/dxrun
sh scripts/darwinuser/dxtrap/build.sh $W/bin/dxtrap.so
cp -al /var/tmp/inix-686/proot $W/proot                      # 686's extract-only cache, hard links
# Apple's tools from the tart image (INIX_PYDEPS, INIX_LIBLZFSE, INIX_LAYER_CACHE as in 10.INIX-643)
X=/Applications/Xcode_27.app/Contents/Developer
printf "closure\t$X/Toolchains/XcodeDefault.xctoolchain/usr/bin/dyld_info\t$W/xroot\nclosure\t$X/usr/bin/lldb\t$W/xroot\n" | SYSVOL_NAME=Data python3 -I scripts/darwinuser/sysvol.py many
cp -al $W/proot $W/troot && cp -a --remove-destination $W/xroot/. $W/troot/ && mkdir -p $W/troot/usr/bin && cp /var/tmp/inix-677/root/usr/bin/codesign $W/troot/usr/bin/
DXRUN=$W/bin/dxrun DXTRAP=$W/bin/dxtrap.so,verbose=on DXROOT=$W/proot python3 -I scripts/darwinuser/pac676.py run-fixtures $W/out nopatch
DXRUN=$W/bin/dxrun DXTRAP=$W/bin/dxtrap.so DXROOT=$W/troot python3 -I scripts/darwinuser/pac701.py run $W/out
DXRUN=$W/bin/dxrun DXTRAP=$W/bin/dxtrap.so DXROOT=$W/troot python3 -I scripts/darwinuser/pac701.py tools $W/out
python3 -I scripts/darwinuser/pac676.py compare $W/out exact && python3 -I scripts/darwinuser/pac701.py check $W/out && python3 -I scripts/darwinuser/pac701.py compare-tools $W/out
```

`run.sh` wraps each run in a `systemd-run --user --scope` with `IOWeight=10` and a time limit.
