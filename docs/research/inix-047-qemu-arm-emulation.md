# INIX-047: QEMU ARM CPU emulation and Apple machine support

Task: 9.INIX-047 in `TASKS.md`. Access date for every source below: **2026-10-17**. Host: x86-64 Linux (kernel 7.1.5-arch1-2). No guest was booted, nothing was installed, no Apple binary was executed.

## 1. Verdict for INIX-048 and INIX-049

**Blocked for the upstream `vmapple` path, unknown for any TCG path.**

- Upstream QEMU `vmapple` cannot be built or run on x86-64 Linux. The machine is compiled only when the HVF accelerator exists, and HVF exists only on macOS. TCG is not an alternative inside upstream code (section 2).
- Nothing found shows an Apple Silicon macOS guest booting under TCG, on any host. The only non-Apple-host result found (section 4.3) uses ARM KVM, which the task excludes as proof for x86.
- TCG itself is a mature Arm CPU emulator and already implements the architectural features Apple cores use, including pointer authentication (section 5). So "TCG cannot emulate the CPU" is not the blocker. The unknowns are Apple-specific: implementation-defined system registers, the Apple platform devices, and speed.
- `qemu-user` cannot run an arm64 Mach-O binary (section 3).

What would be needed to turn this into "feasible" (each is an unproven research step, not an assumption):

1. A `vmapple` (or equivalent) machine that builds without HVF and tolerates `-cpu max` under TCG. This is a QEMU patch: drop `depends on HVF` in `hw/vmapple/Kconfig`, change `default_cpu_type` from `host`, and replace the `apple-gfx-mmio` device (macOS-only) with a null or Linux-side stand-in.
2. A firmware image. The documented flow uses `AVPBooter.vmapple2.bin` from a macOS install. Whether that image runs under TCG, and whether a Linux-extracted copy is obtainable, is untested.
3. An aux/NVRAM image and VM identity (UUID, ECID-style data) created without a Mac. The upstream doc assumes a VM installed by `macosvm` on a Mac. That is INIX-048's question.
4. Evidence that XNU boots on TCG, which needs the Apple system registers it touches to be handled. No source found documents the list.
5. Measured speed. A build step through emulated arm64 tools must finish in a tolerable time (section 6).

INIX-048 should therefore start from "does a Mac-free guest bootstrap exist at all" and treat "QEMU vmapple on x86" as a research branch with the five items above, not as a working base.

## 2. QEMU `vmapple` machine

Sources:

- Machine doc: <https://www.qemu.org/docs/master/system/arm/vmapple.html> (source `docs/system/arm/vmapple.rst`, blob sha `35c329ea5a81`).
- Source tree: <https://github.com/qemu/qemu/tree/master/hw/vmapple>, read at master commit `a19f59a72d96056d9a8f48cf6c77f5787491e414` (committed 2026-10-16T05:50:02Z).

Findings:

| Question | Answer | Evidence |
|---|---|---|
| Which version added it? | **QEMU 10.0.0.** Machine commit `59f4d65584` "hw/vmapple/vmapple: Add vmapple machine type", committed 2025-03-04. `hw/vmapple/vmapple.c` and `docs/system/arm/vmapple.rst` exist at tag `v10.0.0` and the file does not exist at tag `v9.2.0` (GitHub contents API returned 404). | git log of `hw/vmapple/vmapple.c`; contents API per tag |
| Host requirement | "Run on Apple Silicon", "Run on macOS 12.0 or above". | `vmapple.rst`, Prerequisites |
| Accelerator | Example command line uses `-accel hvf`. | `vmapple.rst`, How to run |
| Is HVF a build dependency? | **Yes.** `config VMAPPLE` has `depends on ARM` and `depends on HVF`. With HVF absent the machine is not compiled. | `hw/vmapple/Kconfig` |
| Is HVF available on Linux? | No. `HVF` is enabled in `meson.build` only when `dependency('appleframeworks', modules: 'Hypervisor')` is found. | `meson.build` lines 906 to 913 |
| Default CPU | `mc->default_cpu_type = ARM_CPU_TYPE_NAME("host")`. In `aarch64_host_initfn` the `host` CPU is filled from KVM, HVF or WHPX only; there is no TCG branch. | `hw/vmapple/vmapple.c` line 586; `target/arm/cpu64.c` lines 809 to 822 |
| Graphics | The machine instantiates `apple-gfx-mmio`, built from `apple-gfx.m` only when `ParavirtualizedGraphics` and `Metal` frameworks are found. `CONFIG_MAC_PVG` is set only for targets with HVF. | `vmapple.c` line 212; `hw/display/meson.build` lines 68 and 69; `meson.build` lines 860 and 3407 to 3410 |
| Firmware and ROM | `-bios AVPBooter.vmapple2.bin`, taken from `/System/Library/Frameworks/Virtualization.framework/Resources/` on a Mac. Not part of QEMU. | `vmapple.rst` |
| Aux storage | Required. `aux.img` from the macOS VM, first 0x4000 bytes trimmed with `dd`, attached twice: as pflash and as `vmapple-virtio-blk-pci,variant=aux`. The root disk is attached the same way. | `vmapple.rst` |
| VM identity | `uuid` property taken from the `macosvm.json` of a VM installed by [macosvm](https://github.com/s-u/macosvm) (a macOS tool). | `vmapple.rst` |
| Guest OS | Doc says guests newer than macOS 12.x are "currently NOT supported on the guest side". The doc has not been revised for later releases; it does not say macOS 26 or 27 fails, only that it is unsupported. | `vmapple.rst` |
| Works with TCG on x86-64? | **No in upstream.** The unit is not built without HVF, so `-machine help` on a TCG-only binary lacks it. Confirmed locally (section 4). | Kconfig, local run |

Conclusion: `vmapple` in upstream QEMU is a macOS-on-Apple-Silicon feature that reimplements the device model, not a general ARM macOS emulator. Its doc contains no TCG claim in either direction; the build gating is the evidence.

## 3. qemu-user and Mach-O

Question: can `qemu-aarch64` run a single arm64 Mach-O tool from Xcode (all 63 inspected tools are arm64 only, per INIX-045, PR 16)?

**No.**

- QEMU user-mode supports Linux and BSD only: "The following OS are supported in user space emulation: Linux (qemu-linux-user), BSD (qemu-bsd-user)". Source: <https://www.qemu.org/docs/master/user/main.html> (`docs/user/main.rst`).
- The Linux loader accepts ELF only: `linux-user/elfload.c` validates `ELFMAG0..3`, and `linux-user/linuxload.c` returns `-ENOEXEC` for anything it cannot load (lines 156 and 171). There is no Mach-O or `LC_*` handling.
- QEMU once had a Mach-O user-mode target, `darwin-user`. It was removed by commit `0adb124659` "Drop darwin-user", 2012-04-30: "orphaned, not compiling for a long time". It targeted Mac OS X on x86/ppc, not arm64 macOS.
- Even with a loader, the binary would issue XNU syscalls and Mach traps and need `dyld`, a shared cache and `libSystem`. `qemu-user` translates Linux syscalls only.
- Other projects: [Darling](https://github.com/darlinghq/darling) (13 494 stars, pushed 2026-10-12, "Darwin/macOS emulation layer for Linux") loads Mach-O and implements XNU interfaces on Linux, but its repository README (grepped for arm, x86, aarch) states no arm64 support. This document did not establish which CPU architectures Darling supports; treat arm64-on-x86 translation in Darling as not found. That is INIX-046's scope. No standalone "Mach-O loader for qemu-user" project was found in a GitHub repository search or in the QEMU tree; absence of results is not proof none exists.

Combined result: arm64 Mach-O tools on x86-64 Linux need full-system emulation (a booted macOS guest) or a new user-mode layer that does not exist.

## 4. Local check and related project

### 4.1 Installed QEMU

```
$ command -v qemu-system-aarch64
/usr/bin/qemu-system-aarch64
$ qemu-system-aarch64 --version
QEMU emulator version 11.0.3
Copyright (c) 2003-2026 Fabrice Bellard and the QEMU Project developers
$ qemu-system-aarch64 -machine help | grep -i apple
(no output, exit 1)
$ qemu-system-aarch64 -machine help | grep -i vmapple
(no output, exit 1)
$ qemu-system-aarch64 -accel help
Accelerators supported in QEMU binary:
tcg
```

- 11.0.3 is newer than 10.0.0, so the absence is not a version issue. It matches the HVF-gated Kconfig: this Linux build has `tcg` only.
- `-cpu help` lists Arm Cortex, Neoverse, A64FX and `max`. There is no Apple core model (no `apple-*`). A source search for an Apple CPU in `target/arm/tcg/cpu64.c` found none.
- `qemu-aarch64`, `qemu-arm` (and big-endian forms) are installed. They are ELF-only (section 3). They were not executed.

### 4.2 Machine list

The machines listed are Arm development boards, `virt`, `sbsa-ref` and similar. Apple Silicon is not among them.

### 4.3 apple-silicon-anyos-project

Source: <https://github.com/medfa12/apple-silicon-anyos-project> (GPL-2.0, 8 stars, last push 2026-08-17). README read 2026-10-17.

- It claims the macOS 26 Welcome and Language screens rendered on a non-Apple ARM host, using QEMU plus **KVM** on Google Cloud Axion bare metal (Ubuntu 24.04 arm64). Other ARM64 KVM hosts "have not been validated". It describes itself as research software.
- It adds, on top of upstream `vmapple`: AVPBooter to XNU handoff, Apple vendor hypercalls, "exact compatibility handling for privileged instructions and debug state expected by XNU", pointer-authentication key sharing across secondaries, GIC access workarounds, and a Metal-to-Vulkan paravirtual GPU.
- It says no Apple software is included: the user must provide a licensed macOS image, firmware and VM identity files.
- Its README does not mention TCG or x86. This is a claim by the repository author; not independently reproduced here. Per the task it is not evidence for x86.
- Useful as a list of what XNU needs beyond upstream `vmapple`, which supports unknown item 4 in section 1.

## 5. CPU features a macOS guest expects, and TCG coverage

Evidence for what Apple cores implement: LLVM `AArch64Processors.td` (<https://github.com/llvm/llvm-project/blob/main/llvm/lib/Target/AArch64/AArch64Processors.td>), the compiler's own definition of Apple cores. `apple-m1` is an alias of `apple-a14`.

| Core | Architecture level in LLVM | Notable features listed |
|---|---|---|
| apple-a14 / apple-m1 | Armv8.4-A plus some 8.5 | FP16, FHM, SHA3, SHA2, AES, LSE, RDM, DotProd, FCMA (`ComplxNum`), JSCVT, RCPC, PAuth, RAS, SSBS, SB, PredRes, DPB, FRINT3264, AltFP; BTI excluded |
| apple-a15 / a16 / a17 (m2, m3) | Armv8.6-A | adds FPAC, BF16, MatMulInt8 |
| apple-m4 | closest LLVM level v8.7-A ("technically v9.2a") | adds SME, SME2, SMEF64F64, SMEI16I64 |

TCG coverage, from the QEMU doc <https://www.qemu.org/docs/master/system/arm/emulation.html> (`docs/system/arm/emulation.rst`): lists FEAT_AES, AFP, BTI, DotProd, FCMA, FHM, FP16, FlagM and FlagM2, JSCVT, LRCPC and LRCPC2, LSE and LSE2, PAuth, PAuth2, PMULL, RDM, RNG, RPRES, SB, SHA3, SHA512, SSBS, TLBIOS, TLBIRANGE, WFxT and the SME family up to SME2p2. The features in the table above that were checked against the list (AES, SHA3, FP16, FHM, DotProd, FCMA, JSCVT, LSE, LRCPC, RDM, PAuth, SB, SSBS, DPB, FlagM, SME, SME2) all appear; FRINT3264, PredRes, BF16 and MatMulInt8 were not checked. Reached through `-cpu max`.

Pointer authentication (arm64e):

- INIX-045 found some Platform helpers are `arm64 arm64e`; macOS system code on Apple Silicon is arm64e with PAC, so PAC must behave correctly, including key setup across CPUs.
- TCG implements it. `docs/system/arm/cpu-features.rst`: properties `pauth`, `pauth-impdef`, `pauth-qarma3`, `pauth-qarma5`; "The architected QARMA5 and QARMA3 algorithms ... can be quite slow to emulate. The impdef algorithm used by QEMU is non-cryptographic but significantly faster."
- `target/arm/cpu64.c` (master): PAuth defaults on, with the architected algorithm, under TCG. These options are not offered for KVM or HVF.
- Open point: guest code does not depend on which algorithm is used, only that signing and authentication agree, so impdef should be enough for a guest alone. Not tested here.

Not covered by any source found: Apple-specific (non-architected) system registers and instructions XNU uses, such as vendor `HID` and similar registers. QEMU has no Apple core model. The anyos project reports needing "compatibility handling for privileged instructions" on KVM, which suggests this is real work. Status under TCG: **unknown**.

## 6. TCG performance expectations

No primary benchmark of aarch64-on-x86-64 TCG was found for this task, and none was measured (the rules forbid booting a guest and no workload was run). The statements below are therefore qualitative, with their source:

- TCG is a dynamic binary translator, not hardware virtualisation; the doc itself separates it from KVM and HVF.
- The easy direction: the guest (Arm, weakly ordered) runs on an x86-64 host (strongly ordered). QEMU's multi-thread TCG design doc (`docs/devel/multi-thread-tcg.rst`) says the "scope for a heavy performance impact is quite high" when a strongly ordered guest is run on a weakly ordered host; the reverse needs no extra fences in the common case. So the memory model does not add a large cost here.
- PAuth: use `pauth-impdef=on` unless the architected algorithm is needed (doc quote above).
- Large builds are CPU bound and multi-process. Whether a macOS guest can run `clang`-sized workloads under TCG without a timeout is unmeasured. Expect a large slowdown versus native; the factor is **unverified** and should be measured in INIX-049 with a small arm64 Linux guest as a calibration baseline before any macOS guest exists.
- Practical consequence: INIX-045 found that the Apple `clang`, `ld`, `lipo` and friends are small, so they can be replaced by LLVM natively on x86. Emulation should be reserved for tools with no replacement (for example the asset and interface compilers).

## 7. Source list

Each accessed 2026-10-17.

- <https://www.qemu.org/docs/master/system/arm/vmapple.html>
- <https://github.com/qemu/qemu/blob/master/hw/vmapple/Kconfig>
- <https://github.com/qemu/qemu/blob/master/hw/vmapple/vmapple.c>
- <https://github.com/qemu/qemu/blob/master/hw/display/meson.build>
- <https://github.com/qemu/qemu/blob/master/meson.build>
- <https://github.com/qemu/qemu/blob/master/target/arm/cpu64.c>
- <https://github.com/qemu/qemu/commit/59f4d65584> (vmapple machine)
- <https://github.com/qemu/qemu/commit/0adb124659> (darwin-user removal)
- <https://www.qemu.org/docs/master/user/main.html>
- <https://github.com/qemu/qemu/blob/master/linux-user/elfload.c> and `linuxload.c`
- <https://www.qemu.org/docs/master/system/arm/emulation.html>
- <https://www.qemu.org/docs/master/system/arm/cpu-features.html>
- <https://github.com/qemu/qemu/blob/master/docs/devel/multi-thread-tcg.rst>
- <https://github.com/llvm/llvm-project/blob/main/llvm/lib/Target/AArch64/AArch64Processors.td>
- <https://github.com/medfa12/apple-silicon-anyos-project>
- <https://github.com/darlinghq/darling>
- INIX-045 dependency note (PR 16): <https://github.com/DynacomSolutions/iNIX/pull/16>
- Local: `qemu-system-aarch64` 11.0.3 at `/usr/bin/qemu-system-aarch64`.

Not checked: Apple documentation for Virtualization.framework guest limits, and Asahi or XNU source for the vendor system register list.
