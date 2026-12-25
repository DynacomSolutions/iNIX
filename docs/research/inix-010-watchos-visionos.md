# INIX-010: watchOS and visionOS target support on Linux

Task: 2.INIX-010 in `TASKS.md`. Date: 2026-10-17. Everything ran on x86-64 Linux (kernel 7.1.5); nothing ran on Apple hardware and **no produced binary was executed**. Evidence: `docs/research/evidence/inix-010-evidence.json` (schema `evidence-v1`, validated; 174 commands, 20 negative tests). Harness: `scripts/watch-vision/run.py` (sources in `src/`, Mach-O and Info.plist assertions in `verify.py`). Success on iOS (INIX-007) is not used as evidence for any cell below.

## 1. Inputs

Xcode 27.0 (27A266a) `WatchOS`, `WatchSimulator`, `XROS`, `XRSimulator` (and `iPhoneOS` for wrong-SDK negatives) SDKs from the public Cirrus tart image (INIX-006 section 7; unauthenticated, trust rests on the image digest). LLVM 23.1.3 `clang`, `ld64.lld`, `llvm-readobj`; Swift 6.4.1 `swiftc`; OSXCross `ld64` (cctools, built in INIX-008) as a second linker; xtool 1.22.2. Swift uses the minimal resource directory of INIX-008 and compiles the SDK swiftinterface files directly. The evidence record was produced from a working tree with the harness uncommitted (`dirty: true`, revision is the parent commit).

## 2. Verified triples and SDK layout (from `SDKSettings.json` and `.tbd` of the 27.0 SDKs)

| Platform | SDK `Archs` | `LLVMTargetTriple` sys/env | Linked triple used | `LC_BUILD_VERSION` platform |
|---|---|---|---|---|
| watchOS device | arm64, arm64e, arm64_32, arm64e.x1 | watchos / none | `arm64_32-apple-watchos27.0`, `arm64-apple-watchos27.0`, `arm64e-apple-watchos27.0` | watchos |
| watchOS simulator | arm64, x86_64 | watchos / simulator | `arm64-apple-watchos27.0-simulator`, `x86_64-apple-watchos27.0-simulator` | watchossimulator |
| visionOS device | arm64e, arm64 | xros / none | `arm64-apple-xros27.0`, `arm64e-apple-xros27.0` | xros |
| visionOS simulator | arm64, x86_64 | xros / simulator | `arm64-apple-xros27.0-simulator`, `x86_64-apple-xros27.0-simulator` | xrsimulator |

- Deployment: `DefaultDeploymentTarget` 27.0, `MaximumDeploymentTarget` 27.0.99 in all four. The versioned triple pattern `<arch>-apple-<os>27.0` is accepted by clang and swiftc and recorded by the linker (minos 27.0, sdk 27.0).
- The `.tbd` stubs list more than `Archs`: watch device adds `armv7k` (and `arm64e.x1`), watch simulator adds `i386`. Neither is in `SDKSettings.json`; armv7k was not built.
- `arm64e.x1` is in the watchOS device SDK only (not visionOS). Not built: clang/lld 23.1.3 have no x1 target.
- Swift module slices differ from `Archs`: watch device `Swift.swiftmodule` has arm64_32, arm64e, arm64e.x1, armv7k but **no arm64** slice; visionOS device has **only arm64e**. Yet `swiftc -target arm64-apple-watchos27.0` and `arm64-apple-xros27.0` compile and link (Foundation and SwiftUI) here, so the compiler accepts an arm64 module request against arm64e interfaces; whether Apple's toolchain does the same is unverified.
- `libSystem.tbd` of the visionOS device SDK lists only `arm64e-xros`, but lld links `arm64-xros` against it.
- The Foundation, WatchKit (watch only), UIKit and SwiftUI frameworks exist in both watch and vision SDKs; RealityKit and CompositorServices only in visionOS; WebKit, MessageUI, ARKit, SafariServices are absent from watchOS; CoreTelephony is absent from visionOS.

## 3. Results

Cell = platform, arch, language, linker. Passing means compile, link and Mach-O assertions (cputype, cpusubtype, magic, LC_BUILD_VERSION platform, minos 27.0, sdk 27.0, dylibs). Languages: C (with compile-time ABI asserts), Objective-C/Foundation, Swift/Foundation, a platform framework (WatchKit or UIKit) and SwiftUI. Linker `lld` = clang + `ld64.lld`; `ld64` = OSXCross cctools (C, ObjC, Swift only).

| Platform / arch | lld | ld64 |
|---|---|---|
| watchOS device arm64_32 | all 5 pass **with `-fno-objc-msgsend-selector-stubs`** (corrected by INIX-140). Without it ObjC and WatchKit fail: `ld64.lld: error: TODO: implement this`; the harness now adds the flag for arm64_32 only | fails: cctools reads no arm64_32 slice from the tbd (all undefined) |
| watchOS device arm64 | all 5 pass | all 3 pass |
| watchOS device arm64e | all 5 pass with the patched `ld64.lld` (`INIX_LLD_ARM64E`, INIX-155), cpusubtype ARM64E. Stock 23.1.3 (original run) linked only C and Swift, with **cpusubtype 0, not 2**; ObjC, framework and SwiftUI failed (`INVALID relocation has invalid width of 8 bytes`) | all 3 pass, cpusubtype ARM64E |
| watchOS simulator arm64, x86_64 | all 5 pass | all 3 pass |
| visionOS device arm64 | all 5 pass | fails: `-platform_version passed unknown platform name 'xros'` |
| visionOS device arm64e | all 5 pass with the patched linker; stock lld failed as on watchOS | fails (same unknown platform) |
| visionOS simulator arm64, x86_64 | all 5 pass | fails (unknown platform `xros-simulator`) |

Totals (rerun 2026-10-19 with the patched arm64e linker, INIX-209): lld 45 of 45 cells, ld64 12 of 27 (33 of 45 lld cells with stock lld; the ld64 count did not change). The Mach-O assertions that passed: arm64_32 is a 32-bit Mach-O (magic 0xFEEDFACE, cputype 0x200000C ILP32, cpusubtype 1); arm64 cputype 0x100000C subtype 0; x86_64 simulators cputype 0x1000007 subtype 3; platforms `watchos`, `watchossimulator`, `xros`, `xrsimulator`; minos 27.0; sdk 27.0; `libSystem.B.dylib` plus Foundation, WatchKit or UIKit, libobjc, libswiftCore, SwiftUI as applicable. (The sdk field is correct because the clang driver gets `-isysroot`; INIX-007 found that `--sysroot` alone leaves sdk equal to minos.)

Minimal bundles: `Hello.app` (the ObjC executable plus a hand-written `Info.plist`) per platform: the harness picks the first architecture whose ObjC cell passed with lld (watchOS device arm64 when this was written because arm64_32 ObjC failed; since INIX-140 arm64_32 passes, so the harness picks it, the others their first listed architecture). The plist carries `CFBundleSupportedPlatforms` (WatchOS, WatchSimulator, XROS, XRSimulator), `UIDeviceFamily` 4 (watch) or 7 (vision), `MinimumOSVersion` 27.0, and `WKApplication`/`WKWatchOnly` on watch. `verify.py` checks them (4 of 4 pass), but the plist keys are my reading of Xcode output, not compared to a real Xcode bundle (unverified). No asset catalogue, signing or embedding of a watch app in an iOS app was attempted.

## 4. ABI notes

- arm64_32: `sizeof(void*) == sizeof(long) == 4` asserted at compile time (`_Static_assert` in `hello.c`, `-DEXPECT_PTR=4`) and the file is a 32-bit Mach-O. The Swift 6.4.1 compiler built Foundation/SwiftUI arm64_32 objects from the 27.0 interfaces.
- arm64e: present for watchOS and visionOS devices. clang compiles `arm64e-apple-*` objects with cpusubtype 2 and `__has_feature(ptrauth_calls)` true, but **stock ld64.lld 23.1.3 cannot produce a correct arm64e executable** (the patched build from `scripts/lld-arm64e/` can, INIX-155/209): stock silently writes cpusubtype 0 with legacy `LC_DYLD_INFO_ONLY` fixups instead of chained fixups, or fails on 8-byte relocations. OSXCross cctools ld64 does produce cpusubtype 2 on watchOS.
- Simulator slices: x86_64 and arm64 ship in the 27 SDKs for both watchOS and visionOS (not run).

## 5. Negative tests (all 20 behaved as expected)

Compile: WebKit import on watchOS (ObjC `'WebKit/WebKit.h' file not found`, Swift `no such module 'WebKit'`); WatchKit and CoreTelephony on visionOS (file not found); a Swift call gated at watchOS 99.0 (`only available in watchOS 99.0 or newer`); pointer-width assertion 4 on arm64, and ptrauth assertion on plain arm64. Link: watchOS triple with the iPhoneOS SDK, xros triple with the WatchOS SDK, watchOS device triple with the WatchSimulator SDK, xrsimulator triple with the device XROS SDK, arm64_32 against the simulator SDK: all `ld64.lld: error: ... libSystem.tbd is incompatible with <arch> (<platform>)`, plus a clang `-Wincompatible-sysroot` warning. Verification: `verify.py` rejects each bundle given the wrong platform or sdk 26.0.

## 6. Upstream gaps

- xtool 1.22.2: `xtool sdk build` with watchOS, watchOS Simulator, visionOS and visionOS Simulator platforms present in the Xcode tree still emits only `arm64-apple-ios`, `arm64-apple-ios-simulator`, `arm64-apple-macosx` and `x86_64-apple-*` triples and copies only the iPhoneOS, iPhoneSimulator and MacOSX platform directories. `xtool dev` has no watch or vision target; watch/vision strings in the binary are App Store Connect profile types. Support would need SDK-builder entries and `dev` packaging for these platforms.
- LLVM 23.1.3 `ld64.lld`: no arm64e output in the stock build (section 4; fixed by the patched build, `scripts/lld-arm64e/`, INIX-155, until llvm-project PR 188378 merges); no `objc_msgSend$<selector>` stub synthesis for arm64_32 (`TODO: implement this`; worked around by `-fno-objc-msgsend-selector-stubs`, see `inix-140-arm64-32-objc.md`).
- OSXCross cctools ld64: no `xros` platform; no arm64_32 reading from tbd v4 stubs; no `objc_msgSend$sel` stubs (the ld64 ObjC cells compile with `-fno-objc-msgsend-selector-stubs`).
- Not covered: armv7k, arm64e.x1, dSYM, watch app embedded in an iOS app or standalone packaging, RealityKit/CompositorServices code, runtime. These stay unverified.

## 7. Reproduce

`systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M nice ionice -c3 python3 -I scripts/watch-vision/run.py --data DATA --work WORK --repo REPO --out docs/research/evidence/inix-010-evidence.json --schema schemas/evidence-v1.schema.json`. About 40 minutes at load 100 and 3.4 GB of scratch.
