# 4.INIX-245: Linux-built sanitizer, coverage and back-deployment binaries on macOS simulators

Date: 2026-10-22. Verdict: partial. On macOS 26.0 (25A354), Xcode 26.0, arm64 (the `mac-vm-apple` VM), the Linux-built binaries behave like the same sources built by Xcode 26 for macOS x86_64 under Rosetta and for the iOS, tvOS and watchOS simulators. visionOS ran only the back-deployment binary. The x86_64 iOS simulator cannot run on this host. Simulators, not devices (owner decision); no physical device ran anything.

Workflow: the existing `.github/workflows/runtime-sim.yml` with `-f only=vm-runtime-sim-run`, dispatched from branch `inix-245`. Final run [39728130146](https://github.com/DynacomSolutions/iNIX/actions/runs/39728130146), success. An earlier run (39727215241) showed that the coverage mapping carried the build host's directory; `build.sh` now maps it away and the run above used the rebuilt binaries. Raw record: `docs/research/artifacts/inix-245/run-39728130146.json` (the `vm-runtime-sim-run` cell prints it between `=====INIX-245-BEGIN=====` and `=====INIX-245-END=====`).

## Inputs

- `examples/vm-runtime-sim-fixtures/build.sh` builds on Linux, from the sources of INIX-117 (`examples/vm-runtime-fixtures/src`), the variants `macos-x86_64`, `iossim-arm64`, `iossim-x86_64`, `tvossim-arm64`, `watchossim-arm64` and `xrossim-arm64`. Toolchain as INIX-117: Swift 6.4.1, `ld64.lld` 23.1.3, Xcode 27.0 SDKs, the compiler-rt and compatibility libraries rebuilt from `scripts/compilerrt` (INIX-090, INIX-116). The sanitizer dylibs beside each binary are our LLVM compiler-rt builds, not Apple's.
- Deployment targets: macOS 11.0, iOS 13.0 (the linker raises arm64 simulator to 14.0), tvOS 13.0 (raised to 14.0), watchOS 7.0, visionOS 1.0.
- visionOS has no sanitizer or profile runtime in `scripts/compilerrt` (INIX-090 and INIX-116 build none), so only `backdeploy` is built there.
- `scripts/vm-runtime-sim/run.py run` (runner cell `vm-runtime-sim-run`) re-signs the binaries ad hoc, builds the same sources with Xcode 26 (`xcrun --sdk ... clang|swiftc -target <same triple>`), boots one device per installed runtime (only the 26.0 runtimes exist: iOS, tvOS, watchOS, visionOS), runs both builds with `xcrun simctl spawn --arch=...`, and compares normalised results. Its comparison functions have a self-test (`vm-runtime-sim-selftest`).

## Results (run 39728130146)

"match" means the Linux-built and the Xcode-built binary gave the same normalised result.

| Variant (host) | ASan | UBSan | C coverage | Swift coverage | Back-deployment |
|---|---|---|---|---|---|
| macOS x86_64 (Rosetta, host) | match | match | match | match | runs, match, same libraries |
| iOS simulator 26.0 arm64 | match | match | match | match | runs, match, same libraries |
| tvOS simulator 26.0 arm64 | match | match | match | match | runs, match, libraries differ (below) |
| watchOS simulator 26.0 arm64 | match | match | match | match | runs, match, libraries differ (below) |
| visionOS simulator 26.0 arm64 | no runtime built | no runtime built | not built | not built | runs, output equal to Xcode's, libraries differ (below) |
| iOS simulator x86_64 | dyld refuses both builds | dyld refuses both | none | none | dyld refuses both |

What was compared:

- ASan: error class `heap-buffer-overflow`, `WRITE of size 1`, `1 bytes after 8-byte region`, summary function `main`, exit 134 (signal 6 under Rosetta). The report names `dyld_sim` frames on simulators in both builds. The dylib loaded through `@executable_path`.
- UBSan: location `ubsan.c:6:7`, message `signed integer overflow: 2147483647 + 1 cannot be represented in type 'int'`, the program continues (prints `-2147483648`), exit 0.
- Coverage: `.profraw` raw profile version 10, magic valid, same size (224 bytes C, 640 bytes Swift) for both builds; Apple `llvm-profdata merge` accepts both; Apple `llvm-cov export` gives the same totals (functions, lines, regions) and `llvm-cov report` lists the source. Only the path differs: the Xcode build stores the absolute runner path, the Linux build the relative path `../vm-runtime-fixtures/src/...`.
- Back-deployment: both start and print `1 24`. `minos` is 11.0 (macOS), 14.0 (iOS and tvOS simulators, raised from 13.0 by the arm64 simulator minimum), 7.0 (watchOS), 1.0 (visionOS); `sdk` is 27.0 for Linux builds and 26.0 for Xcode builds (the SDKs differ). Both link `@rpath/libswift_Concurrency.dylib` and the same `_swift_FORCE_LOAD_$_swiftCompatibility56` and `...Concurrency` symbols, so the compatibility libraries are linked exactly as Xcode links them. As in INIX-117, the OS is 26.0, whose runtime has concurrency built in: this shows the binary starts, not that the compatibility libraries were needed. No runtime below the Swift 5.5 threshold exists on the VM, so the "starts on an old OS" part is not proven.
- Library difference: on tvOS, watchOS and visionOS the Linux build also links `/usr/lib/swift/libswiftXPC.dylib`, which the Xcode 26 build does not. Cause not investigated; the likely cause is the Xcode 27 SDK that the Linux builds use against the Xcode 26 SDK of the control. It did not stop the binary starting.

## Gaps

- **Old OS runtimes.** Only simulator runtimes 26.0 are installed; the Swift 5.5 back-deployment threshold (iOS 15) cannot be crossed on this runner. Needs an older simulator runtime or a device with an old OS.
- **x86_64 iOS simulator.** `dyld[...]: could not use 'dyld_sim' because it is not a compatible arch`, exit 134, for both the Linux and the Xcode build: the arm64 VM's simulator runtime has no x86_64 slice. x86_64 was proven under Rosetta on macOS only.
- **visionOS sanitizers and coverage.** compiler-rt has no visionOS sanitizer or profile configuration (INIX-090, INIX-116). Follow-up INIX-413.
- watchOS arm64_32 and tvOS/watchOS devices were not run (no device, no arm64_32 simulator).
- One sanitizer check per class, as in INIX-117; leak and thread sanitizers were not run.
