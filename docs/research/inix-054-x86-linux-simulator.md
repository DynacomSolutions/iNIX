# INIX-054: simulator execution on x86-64 Linux

Task: 10.INIX-054 in `TASKS.md`. Date: **2026-10-23**. Evidence (raw probe record, not evidence-v1): `docs/research/artifacts/inix-054-probe.json`, produced by `scripts/sim-x86-linux/probe.py` (self-test: runner cell `sim-x86-linux-selftest`; probe cell `sim-x86-linux-probe`, needs `INIX_DOWNLOADS`). The probe only reads files; nothing from the Xcode material was executed. This is a negative result for running simulators. It is not a pass for any platform gate.

## 1. Verdict

**Building simulator slices works on x86-64 Linux. Running simulator services does not, and no route exists.** Simulator validation stays on the `mac-vm-apple` runner (macOS 26.0, Xcode 26.0 simulators, `xcrun simctl`), with devices as a separate last resort (the owner's iPhone).

## 2. Two different questions

| Question | Answer | Evidence |
|---|---|---|
| Can Linux build `*-simulator` Mach-O and bundles? | Yes. iNIX builds `arm64` and `x86_64` simulator slices for iOS, tvOS, watchOS and visionOS with Swift, `ld64.lld` and the Xcode 27.0 SDKs. | `inix-002-platform-matrix.md` section 3; `inix-245-vm-runtime-sim.md` (`iossim-arm64`, `iossim-x86_64`, `tvossim-arm64`, `watchossim-arm64`, `xrossim-arm64` built on Linux and run on the Mac VM) |
| Can Linux run the simulator that loads them? | No. | sections 3 to 5 |

A simulator slice is an ordinary Mach-O for a macOS-hosted process. The `x86_64` in `x86_64-apple-ios27.0-simulator` names the CPU of the Mac that hosts the simulator, not an x86 iPhone. Running one needs the simulator services on a macOS kernel.

## 3. What is on disk (Xcode 27.0 SDKs, Cirrus image)

Source: `downloads/xcode-27-cirrus` (`sdks/*Simulator.platform`, `platform-dev/Platforms/*Simulator.platform`), read only. Probe results in the evidence JSON.

| Platform | `libSystem.tbd` targets | `sbin/launchd_sim_trampoline` slices | Mach-O in SDK (4 files) | Mach-O in platform dev dir |
|---|---|---|---|---|
| iPhoneSimulator | x86_64, arm64 | arm64, arm64e | 2 fat arm64+x86_64, 1 fat arm64+arm64e, 1 Metal AIR | 19, all arm64+x86_64 |
| AppleTVSimulator | x86_64, arm64 | arm64, arm64e | same shape | 18, all arm64+x86_64 |
| WatchSimulator | i386, x86_64, arm64 | arm64 | 1 arm64, 3 arm64+x86_64 | 18, all arm64+x86_64 |
| XRSimulator | x86_64, arm64 | arm64, arm64e | same shape as iOS | 19, all arm64+x86_64 |

Findings:

- The SDK text stubs still list `x86_64` simulator targets, and the testing frameworks in the platform dev dirs are fat arm64+x86_64. That is link-time support for Intel Macs. It is not a runtime.
- The one simulator service binary in the SDK, `launchd_sim_trampoline`, has **no x86_64 slice on any of the four platforms** (`x86_64_slice_in_any_service_binary: false`).
- **No runtime image is in this material.** No file named `dyld_sim`, `launchd_sim`, `CoreSimulator`, `SimulatorKit`, `SpringBoard`, `*.simruntime` or `RuntimeRoot` exists, other than the trampoline (`runtime_images_on_disk: false`). The SDK has stubs and headers; the runtime (RuntimeRoot with `dyld_sim`, `launchd_sim`, SpringBoard) is a separate cryptex-style image that this extraction does not contain. So "do iOS 26/27 runtimes carry x86_64 slices" cannot be answered from these files.
- What does answer it is a run on the Mac VM (INIX-245): an `x86_64` iOS simulator binary fails with `dyld[...]: could not use 'dyld_sim' because it is not a compatible arch`, exit 134, for the Linux and the Xcode builds, on the installed iOS 26.0 runtime. That runtime's `dyld_sim` has no x86_64 slice. x86_64 simulators worked there only under Rosetta on macOS (macOS 27 and later are Apple silicon only per `inix-002-platform-matrix.md`). The iOS 27 runtime was not inspected there; section 9 covers it.

## 4. Which services hard-require macOS

From `strings` over the arm64 slice of `launchd_sim_trampoline` (project `libxpc-3298.2.1`; imports listed in the evidence):

- Mach bootstrap and XPC: `_bootstrap_check_in`, `_bootstrap_check_in2`, `_bootstrap_look_up2`, `_bootstrap_port`, `_mach_msg`, `_voucher_mach_msg_set`, `_xpc_pipe_try_receive`, `_xpc_create_from_plist`. Strings: `com.apple.xpc.sim.launchd.rendezvous`, `XPC_SIMULATOR_LAUNCHD_NAME`, `No path to launchd_sim specified.`, `Bogus bootstrap.plist specified.`
- It links `/usr/lib/dyld`, `/usr/lib/libSystem.B.dylib` and `/usr/lib/libobjc.A.dylib`.

So the simulated `launchd_sim` is a child process of the host's `CoreSimulator` service. It borrows the host kernel's Mach ports, host `launchd` bootstrap namespace and XPC, and the host's `dyld_sim` redirects system calls to the host `libSystem`. The simulated OS has no kernel of its own. Therefore:

| Component | Needs | Linux status |
|---|---|---|
| `launchd_sim`, `launchd_sim_trampoline` | Mach IPC, bootstrap namespace, host launchd, XPC | arm64 only; no Mach on Linux kernel |
| `dyld_sim` | Host dyld and `libSystem` on a Darwin kernel (the 26.0 copy is arm64 only on the VM) | no Darwin syscalls |
| CoreSimulator, `simctl` | private arm64 framework, XPC to `com.apple.CoreSimulator.CoreSimulatorService` | not in any image; `simctl` is a script (`inix-045`) |
| SpringBoard and the UI stack | WindowServer-like display, Metal, IOSurface from the host | not on disk, not runnable |

(The Mach port and `dyld_sim` roles above come from the strings and imports quoted; Apple documents none of this. Treat it as inference.)

## 5. Linux Mach-O loaders and emulation

| Route | Result on this host | Why |
|---|---|---|
| Darling | Not installed (`which darling` empty, recorded in the evidence). Not tried. | Ships x86_64 and i386 only (`inix-046-darling-evaluation.md`); `launchd_sim_trampoline` is arm64. Darling has no CoreSimulator, no XPC to it and no virtual device. |
| `qemu-user` (`/usr/bin/qemu-aarch64` present) | Not tried. | Loads ELF only (`inix-047`). Would add an arm64 CPU, not Mach, bootstrap or XPC. |
| `qemu-system-aarch64` with `/dev/kvm` present | Not tried. | No Apple Silicon macOS guest boots on non-Apple hosts (`inix-047`, `inix-048`, `inix-050`); KVM does not help because the guest is Darwin. |
| Rosetta-style x86_64 simulator on Linux | Not available. | Even on macOS the runtime lacks x86_64 slices (section 3). |

## 6. Supported path

- **Simulator validation:** `mac-vm-apple` (`.github/workflows/runtime-sim.yml`, `simctl` and `xcodebuild test-without-building`). Evidence must say "simulator, not device".
- **Not covered by simulators:** an ad hoc OTA install, hardware, push and similar; those remain device steps for the owner's iPhone (`inix-050` and the brief).
- **Prebuilt artefacts only:** Linux builds, the Mac VM runs; no rebuild on the runner (10.INIX-053).

## 7. Not checked

- Real `dyld_sim`/`launchd_sim` Mach-O inside an iOS 26.0 or 27.0 simulator runtime image: not on disk when this note was written. Closed by section 9 (INIX-441).
- Darling, QEMU and a guest were not run. Their blockers rest on INIX-046 to 048.
- Section 4 roles are inferred from strings, not from disassembly.

## 8. Follow-up

Reserved row **INIX-441** (not added to `TASKS.md` by this task): "Inspect the simulator runtime images. Fetch the iOS 26.0 and 27.x simulator runtime layer from the public Cirrus image with oras, in a memory-limited scope, and record the architecture slices of `dyld_sim`, `launchd_sim`, SpringBoard and CoreSimulator in an evidence JSON. Closes the 'runtime binaries not on disk' gap in 10.INIX-054 and feeds 10.INIX-258. No Linux execution is expected."

## 9. Runtime images inspected (INIX-441, 2026-10-23)

Evidence: `docs/research/artifacts/inix-441-runtime-slices.json`; reader: `scripts/sim-x86-linux/runtime_slices.py` (self-test: runner cell `sim-x86-runtime-slices-selftest`) with `scripts/sim-x86-linux/apfs_sealed.py`. The runtime layer **is** in the public Cirrus images: each `/System/Library/AssetsV2/com_apple_MobileAsset_iOSSimulatorRuntime/<hash>.asset/AssetData/Restore/*.dmg` on the `Data` volume is the simulator runtime (UDIF, one sealed APFS volume with `RuntimeRoot`). Images: `macos-tahoe-xcode:26` (manifest `49c83cf0...`, iOS 26.0, 8.0 GB dmg), `:27.1` (manifest `2e0dce09...`, iOS 27.1 and iOS 27.0, 7.9 and 8.1 GB dmgs) and `:27` (manifest `71d9dc1d...`, host side only; its iOS 27.0 dmg is the same asset as in `:27.1`). Only Mach-O headers were read, with Python under `-I`; nothing was executed.

| Runtime | `dyld_sim` | `launchd_sim` | `launchd_sim_trampoline` | SpringBoard (`SpringBoard.app`) | Mach-O files, any x86_64 or i386 |
|---|---|---|---|---|---|
| iOS 26.0 | arm64 | arm64 | arm64, arm64e | arm64 | 5188, none |
| iOS 27.0 | arm64 | arm64 | arm64, arm64e, arm64 (second arm64-family slice) | arm64 | 3883, none |
| iOS 27.1 | arm64 | arm64 | arm64, arm64e, arm64 (second arm64-family slice) | arm64 | 3830, none |

Findings:

- **No x86_64 slice exists in any simulator runtime Mach-O**, 26.0 to 27.1 (every `*.dylib`, daemon and app in the 12,901 files scanned is arm64 or arm64e). The dyld shared caches of 27.0 and 27.1 are `dyld_sim_shared_cache_arm64` only; the 26.0 volume holds none that this scan could name. This confirms the INIX-245 result (`dyld_sim` is not x86_64-compatible) for 26.0 and extends it to 27.x, so an x86_64 simulator binary cannot run even on Intel macOS under these runtimes. It closes the "runtime binaries not on disk" gap of section 3 and feeds 10.INIX-258.
- **CoreSimulator is host software, not part of the runtime.** It sits in `/Library/Developer/PrivateFrameworks/CoreSimulator.framework`. In the Xcode 26 image its binaries are fat `x86_64` + `arm64e` (46 files with an x86_64 slice, including `CoreSimulator` and `SimulatorTrampoline`). In the Xcode 27.0 and 27.1 images `CoreSimulator` and `SimulatorTrampoline` are arm64 only; the only x86_64 file left is `XPCServices/SimLaunchHost.x86.xpc/.../SimLaunchHost.x86`, the Rosetta launch host. `SimulatorKit` is arm64 only in 26 and 27. So the host stack followed macOS 27 to Apple silicon only; this is still a macOS stack and does not change the Linux verdict.
- Caveats: the sealed APFS volume is read by a small purpose-written reader (libfsapfs cannot open sealed volumes), cross-checked by finding the known paths (`usr/lib/dyld_sim`, `sbin/launchd_sim`, `System/Library/CoreServices/SpringBoard.app`) and by 0 files left undecoded. Only the first 4 KiB of each file was parsed, so a Mach-O hidden behind a non-Mach-O header would not be seen. The Cirrus images are third-party repackagings of Apple's Xcode, not Apple-primary downloads. watchOS, tvOS and visionOS runtimes were listed (assets and sizes are in the JSON) but not scanned.
- Work files and the fetched layers were deleted after the evidence was written.
