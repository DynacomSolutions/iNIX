# INIX-090: Darwin compiler-rt and Swift back-deployment libraries on Linux

Date: 2026-10-17. Evidence: `docs/research/evidence/inix-090-evidence.json` (link proofs and build commands) and `docs/research/evidence/inix-090-matrix-evidence.json` (the INIX-011 matrix re-run), both valid against `schemas/evidence-v1.schema.json` and generated from a clean checkout by `scripts/compilerrt/prove.py` and `scripts/metadata/run.py`. Everything ran on x86-64 Linux. **Nothing was executed on Apple hardware, a simulator or a hosted Mac, so the runtime behaviour of the sanitizers, coverage and back-deployment libraries is unverified.** Only linking and the shape of the resulting Mach-O files were checked.

## 1. Result

Both gaps recorded by INIX-011 are closed by building the open-source sources, with no file taken from an Apple toolchain:

- **Darwin compiler-rt** (`libclang_rt.*`) is cross-built from swiftlang/llvm-project against the Xcode 27.0 SDKs. `#available` and `__builtin_available` code now links, ASan, UBSan and the profile runtime link for macOS, iOS device and iOS simulator, and the `rt_shim.c` workaround of INIX-011 is no longer needed.
- **Swift back-deployment libraries** (`libswiftCompatibility50/51/56/Concurrency/DynamicReplacements/Packs.a`) are built from swiftlang/swift for the nine Darwin platform directories, so Swift code with a deployment target below the Swift 5.x runtime thresholds links without `-runtime-compatibility-version none`.

Counts: 22 link cells (availability 8, back-deployment 9, sanitizers and profiling 4, SDK bundle copy 1) pass every assertion, 33 of 33 negative tests failed as intended with the original error, and all 20 cells of the INIX-011 matrix pass again with the shim and the opt-out removed (36 of 36 negatives there too).

| Item | Result |
|---|---|
| `#available` (Swift) iOS 15 device and simulator | object references `__isPlatformVersionAtLeast`; linked code does `bl ___isPlatformVersionAtLeast`; the compiler-rt body forwards to libSystem `_availability_version_check`; minos 15.0, sdk 27.0 |
| `#available` (Swift) macOS 12, arm64 and x86_64 | links; the object has **no** reference (the Swift runtime answers the check itself, as INIX-011 observed) |
| `__builtin_available` (C) macOS 12, iOS 15 | clang emits the call; links; same assertions as the iOS Swift cell. This is the macOS proof for compiler-rt |
| Swift app, deployment iOS 15 / 13 / 12.2, macOS 11 / 10.15 / 10.14.4, tvOS 13, watchOS 7 (arm64_32) | links **without** `-runtime-compatibility-version none`; every library the frontend lists for the target (`swiftc -print-target-info`) is linked in (its `_swift_FORCE_LOAD_$_<name>` symbol is defined) |
| `swiftc -sanitize=address`, `-sanitize=undefined` | links for iOS simulator, iOS device, macOS arm64 and x86_64; binary loads `@rpath/libclang_rt.{asan,ubsan}_{iossim,ios,osx}_dynamic.dylib` |
| `clang -fsanitize=address`, `-fsanitize=undefined` | links for the same four targets |
| `swiftc -profile-generate -profile-coverage-mapping`, `clang -fprofile-instr-generate -fcoverage-mapping` | links for the same four targets; binary defines `llvm_profile` symbols and a `__llvm_covmap` section |
| Copy of the Darwin Swift SDK bundle | `make_compat_sdk.py` writes a copy whose `resources/swift/<platform>` and `resources/swift/clang/lib/darwin` hold the built files; the original `swift-sdk.json` hash is unchanged; `swiftc -resource-dir <copy>/resources/swift` links a concurrency app for iOS 15 simulator and macOS 12 |

## 2. Sources and pins

- Swift 6.4.1 toolchain clang prints `clang version 21.0.0 (https://github.com/swiftlang/llvm-project.git 51091bd668a61591b761afe08e2776476e20ff1c)`. That commit is `refs/tags/swift-6.4.1-RELEASE` of github.com/swiftlang/llvm-project (`git ls-remote --tags https://github.com/swiftlang/llvm-project 'swift-6.4.1*'`), so compiler-rt is built from exactly the toolchain's clang commit.
- Swift sources: github.com/swiftlang/swift tag `swift-6.4.1-RELEASE`, commit `6e2c19458fdccc3257f9abdad2cfeacf27c6c1a4`, directories `stdlib/toolchain/Compatibility*` and `lib/Threading`.
- Driver code that decides where files must be (github.com/swiftlang/swift-driver tag `swift-6.4.1-RELEASE`, commit `174567a5681a9a949bcd52f821deb8fa65105434`, file `Sources/SwiftDriver/Jobs/Toolchain+LinkerSupport.swift`):
  - lines 130 to 159: `addArgsForBackDeployLib` looks for `<runtimeResourcePath>/<platformName>/lib<name>.a` for each entry of `target.compatibilityLibraries` (from `swiftc -print-target-info`) and adds it with `-force_load` unless the entry says `forceLoad: false` (Packs);
  - lines 27 to 40: `clangLibraryPath` is `<runtimeResourcePath>/clang/lib/darwin`, and `Driver/Driver.swift` line 2820 calls `runtimeLibraryExists` there for `-sanitize=`, which is why `-sanitize=address` is refused (`unsupported option ... for target`) while the runtime is missing.
- Pins live in `scripts/compilerrt/pins.env`; the build scripts refuse any other commit. Checkouts are shallow (`--depth 1 --branch`) in the work directory and are not committed.

## 3. How it is built

`scripts/compilerrt/build_compiler_rt.sh DATA WORK` (73 s on this host, 16 jobs, 233 MB build tree):

- CMake/ninja on `compiler-rt/` standalone with `-DCMAKE_SYSTEM_NAME=Darwin`, the Swift toolchain clang 21 as compiler (`--target=arm64-apple-darwin`, Darwin `-arch` and `-isysroot` come from compiler-rt's own Darwin logic), `COMPILER_RT_ENABLE_{IOS,TVOS,WATCHOS,XROS}=ON`, and the Xcode 27.0 SDKs through the `DARWIN_<sdk>_CACHED_SYSROOT` and `DARWIN_<sdk>_OVERRIDE_SDK_VERSION` cache variables (they replace `xcrun`).
- Linker and archive tools come from LLVM 23.1.3 (`ld64.lld`, `llvm-libtool-darwin`, `llvm-lipo`): the Swift 6.4.1 `ld64.lld` is version 21 and cannot parse the `arm64e.x1` targets in the 27 SDK `.tbd` files (`error: unknown target` in `libc++.tbd`).
- Workarounds for the configure step, all in the script with their reasons: `-mlinker-version=1000` (otherwise clang 21 emits the old `-iphoneos_version_min`, which lld rejects with `must specify -platform_version`); `COMPILER_RT_HAS_Z_TEXT=OFF` and the `COMPILER_RT_HAS_<lib>=OFF` list (the host probes pass and add `-z text`, `-lrt`, `-lgcc_s`, which `ld64.lld` cannot satisfy); a `lipo` symlink on `PATH` (the Darwin driver runs it for multi-`-arch` compiles); preset `DARWIN_<os>_BUILTIN_ARCHS` (compiler-rt reads macOS arm64 support from `SDKSettings.plist` through `/usr/libexec/PlistBuddy`, absent here, so macOS would get no arm64 slice, and the defaults add dead armv7 slices); preset sanitizer `DARWIN_{osx,ios,iossim}_ARCHS`.
- Output: 51 entries in `install/usr/lib/clang/21/lib/darwin/` (32 MB with the Swift files). Builtins: `osx` (x86_64, x86_64h, arm64, arm64e), `ios` (arm64, arm64e), `iossim` (x86_64, arm64), `tvos` (arm64), `tvossim` (x86_64, arm64), `watchos` (arm64), `watchossim` (arm64), `xros` (arm64, arm64e), `xrossim` (arm64). Sanitizers as dynamic libraries for `osx`, `ios`, `iossim`: asan, ubsan, lsan, tsan, tysan, rtsan, stats, plus `asan_abi` and `ubsan_minimal` statics. Profile (`libclang_rt.profile_{osx,ios,iossim}.a`, x86_64 and arm64 for macOS and simulator).

`scripts/compilerrt/build_swift_compat.py --data DATA --work WORK` (35 s, 348 objects, 1.9 MB):

- The six libraries are ordinary C++ translation units, so each is compiled directly with the toolchain clang against the SDK instead of building Swift with its CMake. The source lists, defines (`SWIFT_COMPATIBILITY56`, `SWIFT_COMPATIBILITY_PACKS`, `SWIFT_THREADING_IS_COMPATIBILITY_LIBRARY`, `SWIFT_COMPATIBILITY_LIBRARY`), include directories, the incorporated `lib/Threading` objects and the minimum deployment targets (macOS 10.9, iOS 7.0, tvOS 9.0, watchOS 2.0, visionOS 1.0) follow the CMakeLists.txt files of those directories and `swift/CMakeLists.txt` line 647.
- Needed beyond the CMake files: LLVM headers `llvm/Config/llvm-config.h` and `abi-breaking.h` (from a configure-only run of llvm-project, no LLVM build), `swift/Runtime/CMakeConfig.h` (from its `.in`), and `-DLLVM_DISABLE_ABI_BREAKING_CHECKS_ENFORCING=1` (otherwise the objects reference `llvm::DisableABIBreakingChecks`).
- Architectures: macOS x86_64, arm64, arm64e; iOS arm64, arm64e; iOS simulator x86_64, arm64; tvOS arm64; tvOS simulator x86_64, arm64; watchOS arm64_32 and arm64 (arm64 without 50 and 51, as upstream); watchOS simulator x86_64, arm64; visionOS arm64; visionOS simulator arm64. They are joined with `llvm-lipo`. watchOS armv7k is not built.

`scripts/swiftbuild/make_compat_sdk.py` installs both into a copy: `usr/lib/swift/<platform>/*.a` to `<resource>/<platform>/`, `usr/lib/clang/21/lib/darwin/*` to `<resource>/clang/lib/darwin/`. With `--bundle` it wraps `make_swift_sdk.generate()` (INIX-077) and overlays the result; with `--overlay-resource-dir` it overlays a caller-owned directory (the INIX-011 harness). Entries that were symlinks to directories become real directories of symlinks, and files named `libswiftCompatibility*` or `libclang_rt.*` in the original are dropped from the copy, so the built ones are the ones used. `~/.swiftpm` is only read.

Link recipe that the proofs use (no special swift flag for the back-deployment libraries):

```
swiftc -target arm64-apple-ios15.0-simulator -sdk <iPhoneSimulator27.0.sdk> -resource-dir <overlaid resource dir> \
  -use-ld=<ld64.lld> -Xclang-linker -mlinker-version=1000 -Xclang-linker -isysroot -Xclang-linker <sdk> \
  -Xclang-linker -resource-dir -Xclang-linker <overlaid resource dir>/clang app.swift -o app
```

`-Xclang-linker -resource-dir` is needed because the Swift driver runs the toolchain `clang`, which otherwise looks in its own `lib/clang/21` (no Darwin runtime) for `libclang_rt.*`; `-isysroot` (the driver passes only `--sysroot`) makes `LC_BUILD_VERSION` carry sdk 27.0 instead of the deployment target.

## 4. Verification against a reference

`scripts/compilerrt/compare_symbols.py` compared the defined external symbols (arm64) with the Xcode 26 toolchain extraction behind the INIX-077 bundle, used read-only as an oracle (not copied, not redistributed):

- `libswiftCompatibility50`, `Concurrency`, `DynamicReplacements`, `Packs`: identical symbol sets.
- `51`: one symbol differs only in the mangled `llvm::StringRef` namespace (`__swift::__runtime::llvm` against `llvm`).
- `56`: differences are libc++ template instantiation names and one extra `swift::VoucherManager::restoreVoucher` in the 6.4.1 sources.
- `libclang_rt.osx.a` and `.iossim.a`: built has 285 and 284 symbols, reference 284 and 283. Built lacks `___chkstk_darwin`, `____chkstk_darwin`, `___chkstk_darwin_probe` and `___aarch64_features_apple`, which exist only in Apple's builds; built adds `___emupac_*` and `___extendhfdf2` from newer upstream. `libclang_rt.profile_*.a`: built lacks 15 Apple additions (`___llvm_orderfile_*`, incremental writer) and has three newer upstream ones.

## 5. Negative tests

Each cell is also linked against the plain Linux Swift 6.4.1 resource directory (no libraries). All fail with the original error:

| Case | Error without the libraries |
|---|---|
| Swift `#available`, iOS; C `__builtin_available`, iOS and macOS | `ld64.lld: error: undefined symbol: __isPlatformVersionAtLeast` |
| Swift app below the thresholds (every back-deployment cell) | `undefined symbol: _swift_FORCE_LOAD_$_swiftCompatibility56` (and `...Concurrency`, `...Compatibility51`) |
| `swiftc -sanitize=address`, `-sanitize=undefined` | `error: unsupported option '-sanitize=address' for target 'arm64-apple-ios15.0-simulator'` |
| `clang -fsanitize=address` | `ld64.lld: error: cannot open .../clang/lib/darwin/libclang_rt.asan_iossim_dynamic.dylib` |
| `swiftc -profile-generate -profile-coverage-mapping` | `cannot open .../libclang_rt.profile_iossim.a` |
| iOS 12.2 and macOS 10.14.4 with `@_dynamicReplacement` and `-runtime-compatibility-version none` | `undefined symbol: swift_getFunctionReplacement50`: the INIX-011 opt-out is **not** enough for code that uses dynamic replacements; `libswiftCompatibilityDynamicReplacements` is required |

Where the INIX-011 opt-out is enough (no dynamic replacement), the harness also checks that `-runtime-compatibility-version none` without the libraries still links, to show the old workaround and the new route are both visible.

## 6. INIX-011 matrix re-run

`python3 -I scripts/metadata/run.py ... --darwin-rt WORK/install --investigation INIX-090 --skip-probes` runs the 20 cells of INIX-011 with `rt_shim.c` not compiled or linked and `-runtime-compatibility-version none` not passed. The overlay supplies compiler-rt (`-resource-dir <overlay>/clang` on the clang link) and `libswiftCompatibility*.a` (`-L <overlay>/<platform>`). Result: 20 of 20 cells pass every assertion (Mach-O load commands, Info.plist keys, `.swiftinterface` typecheck, dSYM, symbolication), 36 of 36 negatives fail as intended, and the legacy cells link the force-loaded compatibility libraries (6 to 9 `_swift_FORCE_LOAD_$_swiftCompat*` symbols per image). The 122 flag probes of INIX-011 were not repeated (`--skip-probes`); the sanitizer and profile probes of section 4 there are superseded by the cells above. The default `run.py` behaviour (shim) is unchanged.

## 7. Gaps and limits

- **tvOS and watchOS sanitizers and profile runtimes are not built.** compiler-rt's architecture probe compiles a program that calls `fork()`, which the tvOS and watchOS 27 SDKs mark `unavailable`; forcing the architecture lists makes `sanitizer_mac.cpp` and `GCDAProfiling.c` fail with `'fork' is unavailable: not available on watchOS` (also `posix_spawn*`, `thread_get_state`). Apple's own toolchain ships these libraries. visionOS has no sanitizer configuration in this compiler-rt. Builtins for all platforms are built. Closed by INIX-116 (docs/research/inix-116-compilerrt-rest.md).
- **watchOS arm64_32 builtins are not built**: `ALL_BUILTIN_SUPPORTED_ARCH` in `builtin-config-ix.cmake` has no `arm64_32`, although the SDK and the Swift compat libraries have it. Closed by INIX-116 (a 4-line patch). Still missing: Apple-only `___chkstk_darwin` and the orderfile functions.
- **Runtime not verified.** No sanitizer, coverage or back-deployment code ran. The sanitizer dylibs were linked, not loaded; ASan shadow memory, interposition and symbolisation on a real OS are unknown. The `@rpath` entry of a sanitized binary points into the work directory on the build host; it needs `@executable_path` or a copy of the dylib for a real app. Tracked in INIX-117 (needs an Apple device or simulator).
- **Compiler skew.** compiler-rt is built with clang 21 (the Swift toolchain); the INIX-011 harness compiles C and Objective-C with LLVM 23.1.3 and links against the clang 21 runtime. Linking works; whether instrumentation emitted by clang 23 matches the clang 21 sanitizer runtime at run time is not tested.
- The `libswiftCompatibility*` objects are compiled with `-O2` and default flags rather than Swift's CMake flag set (`-Wglobal-constructors` etc. only warn); their symbol sets match the reference (section 4) but the code is not byte-identical to an official build.
- arm64e is built but not linked (lld cannot link arm64e correctly, INIX-010). macCatalyst and DriverKit were not built.
- Swift on macOS does not call `__isPlatformVersionAtLeast` for `#available`; that is a Swift runtime property, not a gap.

## 8. Reproduce

```
D=.../.data/DynacomSolutions/iNIX
# sources are cloned shallow into WORK/src by the build script (llvm-project) or by hand (swift, tag swift-6.4.1-RELEASE)
git clone --depth 1 --branch swift-6.4.1-RELEASE https://github.com/swiftlang/swift $D/scratch/inix-090/src/swift
python3 -I scripts/compilerrt/prove.py --data $D --work $D/scratch/inix-090 --repo . \
  --out docs/research/evidence/inix-090-evidence.json --schema schemas/evidence-v1.schema.json --build
python3 -I scripts/metadata/run.py --data $D --work $D/scratch/inix-090/matrix --repo . --out docs/research/evidence/inix-090-matrix-evidence.json \
  --schema schemas/evidence-v1.schema.json --darwin-rt $D/scratch/inix-090/install --investigation INIX-090 --skip-probes
```

Run both under `systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M nice -n19`. `prove.py --build` takes about 4 minutes, the matrix about 10; scratch use is 1.3 GB (2.9 GB of it the two shallow source trees). Built binaries and libraries are not committed.
