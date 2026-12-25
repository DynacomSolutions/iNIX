# 4.INIX-413: visionOS sanitizer and profile runtimes, the libswiftXPC link difference, an OS below Swift 5.5

Date: 2026-10-23. Verdict: partial. The visionOS runtimes are built, link on Linux and match Xcode 26 on the visionOS 26.0 simulator. The libswiftXPC difference is explained and is not ours. An OS below the Swift 5.5 threshold cannot run on this runner: the legacy runtime installs, and CoreSimulator refuses it on macOS 26 (see section 4). Run [39905788087](https://github.com/DynacomSolutions/iNIX/actions/runs/39905788087), success, on `mac-vm-apple` (macOS 26.0 25A354, Xcode 26.0). Raw records: `docs/research/artifacts/inix-413/run-39905788087.json` (the `vm-runtime-sim-run` cell) and `oldos-39905788087.json` (the `vm-runtime-sim-oldos` cell). Simulator, not device.

## 1. visionOS runtimes in compiler-rt

`scripts/compilerrt/patches/0003-compiler-rt-add-xros-sanitizers-profile.patch` (applied by `build_compiler_rt.sh`, with `-DDARWIN_xros_ARCHS=arm64 -DDARWIN_xrossim_ARCHS=arm64`):

- `config-ix.cmake`: `xros` and `xrossim` are valid Apple platforms; SDK lookup for `xrsimulator` and `xros`; the sanitizer flags use `-mtargetos=xros1.0[-simulator]` because clang has no `-mxros-version-min`.
- `builtin-config-ix.cmake`: the device builtins use `-mtargetos=xros1.0`. Without it `libclang_rt.xros.a` was built at minos 27.0 (the SDK version); the simulator builtins already had minos 1.0 from the explicit `-target`, and `-mtargetos` together with `-target` is an error, so the simulator keeps no flag.
- `CompilerRTDarwinUtils.cmake`: `xrossim` drops the x86_64h arch probe like the other simulators.
- `sanitizer_mac.cpp`: the kernel-to-OS and OS-to-macOS version maps know `TARGET_OS_VISION` (XNU 23 is visionOS 1; visionOS 1 maps to macOS 14). Without it the file does not compile, and the runtime would misread the OS version.

Built output in `install/usr/lib/clang/21/lib/darwin`: `libclang_rt.{asan,ubsan,tsan,lsan,rtsan,tysan,stats}_{xros,xrossim}_dynamic.dylib`, `libclang_rt.profile_{xros,xrossim}.a`, `libclang_rt.{xros,xrossim}.a`, plus the `asan_abi`, `ubsan_minimal` and `cc_kext` variants. All arm64 only (`xros.a` builtins also arm64e). `LC_BUILD_VERSION`: platform `xros` or `xrsimulator`, minos 1.0, sdk 27.0.

Proof: `python3 -I scripts/compilerrt/prove.py --set 413 ...` writes `docs/research/evidence/inix-413-evidence.json` (schema ok): 3 cells (`arm64-apple-xros1.0`, `arm64-apple-xros1.0-simulator`, `arm64-apple-xros26.0-simulator`), each 10 checks (swiftc and clang ASan and UBSan link and load `@rpath/libclang_rt.*_dynamic.dylib`; Swift and C profile and coverage link, `llvm_profile` symbols and `__llvm_covmap`), 12 of 12 negative tests (the same links fail without the runtime). Link only; the runtime behaviour is the simulator run below.

`examples/vm-runtime-sim-fixtures/build.sh` now builds ASan, UBSan, C coverage and Swift coverage for `xrossim-arm64` (it built only `backdeploy` before); the sanitizer dylibs sit beside the binaries as for the other variants. `build_swift_compat.py` needed `-DCMAKE_BUILD_TYPE=Release` for its LLVM-header configure step (a fix to a script that failed from a clean work directory).

## 2. Running them on the visionOS simulator

The existing `vm-runtime-sim-run` cell (`scripts/vm-runtime-sim/run.py run`) runs every variant in `bin/`; `xrossim-arm64` now has the sanitizer and coverage binaries. Result on visionOS 26.0, Linux-built against Xcode 26-built, same sources:

| Check | Verdict |
|---|---|
| ASan | match: `heap-buffer-overflow`, `WRITE of size 1`, `1 bytes after 8-byte region`, summary function `main`, exit 134 |
| UBSan | match: `ubsan.c:6:7`, `signed integer overflow: 2147483647 + 1 cannot be represented in type 'int'`, program continues, exit 0 |
| C coverage | match: profraw v10, 224 bytes; `llvm-cov` totals (1/1 functions, 4/4 lines, 3/4 regions) equal |
| Swift coverage | match: profraw v10, 640 bytes; totals (5/5, 7/7, 7/7) equal |
| Back-deployment | runs, prints `1 24`, same output; linked libraries differ only by `libswiftXPC` (section 3) |

The first run found a real defect, fixed here. The Swift 6.4.1 clang does not count xros as iOS in its ASan shadow mapping (`getShadowMapping`: `isiOS() || isWatchOS() || isDriverKit()`), so it instrumented with the constant AArch64 shadow offset `0x1000000000`, while the runtime uses a dynamic shadow. The first instrumented load faulted: `AddressSanitizer: BUS on unknown address (pc ... in main+0x50)`, exit 134, no heap-buffer-overflow report; the Xcode build reported correctly. `build.sh` now compiles the visionOS ASan fixture with `-mllvm -asan-force-dynamic-shadow`, which gives the same report as Xcode's. This is a toolchain gap for users, not only a fixture detail: any Linux `clang -fsanitize=address` for xros needs that flag until the compiler maps xros like iOS (a one-line upstream change). Swift `-sanitize=address` for xros was linked but not run here.

## 3. libswiftXPC: not ours

Linux, Xcode 27.0 SDKs (`docs/research/artifacts/inix-413/linux-swiftxpc-autolink-sdk27.txt`; `swiftc -emit-ir` of `import <module>`): `Darwin`, `Dispatch`, `CoreFoundation` and `ObjectiveC` never ask for `swiftXPC`; `Foundation` does on iOS, tvOS, watchOS, visionOS and macOS, because the 27 `Foundation.swiftinterface` imports `XPC` and `XPC.swiftmodule` carries `-module-link-name swiftXPC -autolink-force-load`. The fixture imports Foundation, so every Linux build records `/usr/lib/swift/libswiftXPC.dylib`. No script of ours names `swiftXPC`.

Xcode 26.0 SDK on the runner (`swiftxpc` record of the run, `import <module>` through the Xcode 26 `swiftc`):

| Platform | Xcode 26 SDK ships `usr/lib/swift/libswiftXPC.tbd` | `swiftc` autolinks `swiftXPC` |
|---|---|---|
| iOS simulator | yes | yes, from `import Foundation` |
| tvOS simulator | no | no |
| watchOS simulator | no | no |
| visionOS simulator | no | no |

So the difference is the SDK: the 26 SDKs have no XPC Swift overlay on tvOS, watchOS and visionOS, the 27 SDKs have it on all of them. On iOS and macOS both link it, which is why INIX-245 saw no difference there. The 26.0 simulator runtimes ship `libswiftXPC.dylib` (all the binaries started). Nothing to fix in the toolchain: Apple's own 27 SDK builds carry the same load command. The practical consequence is for deployment: a Linux build against the 27 SDK needs a runtime that has `libswiftXPC.dylib` on those three platforms; that is not tested on an older runtime (section 4).

## 4. An OS below the Swift 5.5 threshold: cannot run on this runner

- `xcrun simctl runtime list`: four disk images, iOS, tvOS, watchOS and xrOS 26.0, all Ready (20.8 GB). `simctl list runtimes`: the same four. `xcodebuild -showsdks`: 26.0 only.
- Apple's public simulator index (`https://devimages-cdn.apple.com/downloads/xcode/simulators/index2.dvtdownloadableindex`, 434 downloadables, no login): legacy `iOS 12.4` to `iOS 15.5 Simulator` images are on `devimages-cdn.apple.com` and answer `200` to an unauthenticated request. Entries from iOS 16 on (`download.developer.apple.com/Developer_Tools/...`) redirect to `developer.apple.com/unauthorized/`, so they need a login. No tvOS, watchOS or visionOS runtime older than 26 is in the entries inspected. `xcodebuild -downloadPlatform` was not used (it needs the Apple developer download service).
- The runner did the install for iOS 14.5 (about 5 GB download, mounted, `pkgutil --expand-full`, the Payload copied to `~/Library/Developer/CoreSimulator/Profiles/Runtimes/iOS 14.5.simruntime`). CoreSimulator saw it and refused it: `iOS 14.5 (14.5 - 18E182) - com.apple.CoreSimulator.SimRuntime.iOS-14-5 (unavailable, The iOS 14.5 simulator runtime is not supported on hosts after macOS 13.3.99.)`, `isAvailable: false`. That is the exact reason: the host is macOS 26.0, and the legacy runtimes need macOS 13.3 or older. Without an Apple login the cryptex-format runtimes for iOS 16 and later cannot be fetched, and below iOS 15 only legacy ones exist, so no pre-5.5 iOS runtime can run on this runner.
- Cleanup: run 39905788087 left the bundle in place (its cleanup split the path at the space). The following `oldos` run, [39912754203](https://github.com/DynacomSolutions/iNIX/actions/runs/39912754203) with `--remove "iOS 14.5.simruntime"`, found nothing to remove and `simctl list runtimes` showed the four 26.0 runtimes only, so the runner does not keep the bundle between jobs (the install is not kept by the runner's image). The `oldos` cell no longer installs; the install step stays in `run.py oldos --install <ver>` for a host where it can work.
- What would prove it: a macOS 13.3 or older host with a legacy runtime, or a device with iOS 14 or older. Neither is available here.

## Gaps

- Back-deployment below the Swift 5.5 threshold (libswift_Concurrency from the compatibility libraries actually used at run time) is unproven; row INIX-427.
- The Xcode 26 control for libswiftXPC on macOS was not probed (the harness probes simulators); INIX-245 showed the macOS libraries match.
- Swift `-sanitize=address` and `-sanitize=undefined` binaries for xros were not run; the C fixtures were.
- TSan and LSan for xros were built and not run.
