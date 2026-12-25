# INIX-011: compiler, linker and debug metadata compatibility on Linux

Date: 2026-10-17 (evidence regenerated 2026-10-22 with the patched arm64e linker and the arm64e fixture cells, INIX-366). Evidence: `docs/research/evidence/inix-011-evidence.json` (valid against `schemas/evidence-v1.schema.json`; 528 commands, 121 outputs, 40 negative tests). Harness: `scripts/metadata/run.py`, assertions in `scripts/metadata/macho.py`, self-test `scripts/metadata/test_metadata.py`, fixture in `scripts/metadata/src/`. Everything ran on x86-64 Linux; **nothing was executed on Apple hardware**, so runtime, real signing and distribution are unverified.

## 1. Result

24 of 24 cells pass every assertion: five platforms, device and simulator (macOS: arm64 and x86_64, since macOS has no simulator), each at deployment target 27.0 and at a legacy target, plus four arm64e device cells (INIX-314, patched linker). All 40 negative tests failed as intended.

| Platform | Variants | 27.0 | Legacy (requested, recorded) | Fixups at legacy |
|---|---|---|---|---|
| iOS | device, simulator (arm64) | pass, pass | 13.0 pass; simulator clamped to 14.0 pass | LC_DYLD_INFO_ONLY both |
| tvOS | device, simulator (arm64) | pass, pass | 13.0 pass; simulator clamped to 14.0 pass | LC_DYLD_INFO_ONLY both |
| watchOS | device, simulator (arm64) | pass, pass | device requested 7.0, **clamped to 26.0** pass; simulator 7.0 pass | device chained, simulator LC_DYLD_INFO_ONLY |
| visionOS | device, simulator (arm64) | pass, pass | 1.0 pass, pass | chained both |
| macOS | arm64, x86_64 | pass, pass | 11.0 pass, pass | LC_DYLD_INFO_ONLY both |

Per cell, the fixture is built with `clang` 23.1.3 + `ld64.lld` and `swiftc` 6.4.1 against the Xcode 27.0 (27A266a) SDKs (third-party Cirrus extraction, see `inix-006-sdk-extraction.md`; Xcode 27.1 is not available there):

- `Core.framework`: dynamic, Swift, `-enable-library-evolution -language-mode 6 -g`, install name `@rpath/Core.framework/Core` (macOS `@rpath/Core.framework/Versions/A/Core`, versioned bundle), emitting `.swiftmodule`, `.swiftinterface`, `Core-Swift.h`. It exposes a `@objc` class, a `@frozen` struct, `hostName()` (Foundation) and `rootSize()` which calls **`System.Stat`, new in the 27 SDKs** (INIX-003 row `system-stat`, available 27.0 on every platform).
- `Hello`: Swift (`main.swift`, `Namer.swift`) with a bridging header importing an Objective-C class `ObjCThing`; `ObjCThing.m` imports the generated `Hello-Swift.h` and uses the Swift `@objc` class `SwiftNamer`. The app imports `Core` from a distribution copy that holds **only the `.swiftinterface`** (no `.swiftmodule`), so the module is rebuilt from the interface. The app links `Core.framework` and Foundation and carries `LC_RPATH` to its `Frameworks` directory.
- An unsigned `Hello.app` with `Info.plist` for the app and the embedded framework.

## 2. What is asserted, per cell

| Area | Assertion (all cells) |
|---|---|
| SDK interface use | `Core.framework` has undefined `$s6System4StatV...` symbols and loads `libswiftSystem`; the interface keeps `@available(... 27.0 ...)` on `rootSize()`; the app builds with `#available`. Negative: with the legacy target an unguarded `rootSize()` is rejected (`only available in iOS 27.0 or newer` and equivalents). |
| Objective-C interop | bridging header (`-import-objc-header`), `-emit-objc-header`, ObjC compiled with `-fmodules` against `Hello-Swift.h`, app links `libobjc`. |
| Swift ABI | `.swiftinterface` records `-enable-library-evolution`; **`swiftc -frontend -typecheck-module-from-interface` accepts it**; the app imports the framework from the interface alone. Negative: an interface with an undeclared type fails with `cannot find type 'NoSuchType'`. |
| Load commands | `LC_BUILD_VERSION` platform, minos, sdk 27.0 (and no `LC_VERSION_MIN_*`); one `LC_UUID`; `LC_FUNCTION_STARTS`; `LC_SYMTAB`; `LC_MAIN` (app) or `LC_ID_DYLIB` equal to the install name (framework); `LC_RPATH`; `LC_LOAD_DYLIB` for `Core`, Foundation, `libobjc`, `libSystem`, `libswiftCore`; header flags NOUNDEFS, DYLDLINK, TWOLEVEL; fixups format by deployment target (section 3). |
| Code signature | absent or ad-hoc, decided by parsing the `CodeDirectory` flags (0x2) in the superblob. |
| Info.plist | `CFBundlePackageType`, `CFBundleSupportedPlatforms`, `DTPlatformName`, `DTSDKName`, `UIDeviceFamily`, and the deployment key (`MinimumOSVersion`, or `LSMinimumSystemVersion` on macOS) equal to the binary's minos. |
| dSYM | `dsymutil` (LLVM 23.1.3) for the app and the framework; UUID of binary equals UUID of the dSYM; `llvm-dwarfdump --verify` reports `No errors.` |
| Symbolication inputs | `llvm-symbolizer --obj=<dSYM DWARF>` (the `atos -o` equivalent) resolves the address of `helloSwiftEntry`, `+[ObjCThing greeting]` and `coreAnswer` to `main.swift:5`, `ObjCThing.m:5`, `Core.swift:21`. |

Negative tests per platform (7): tampered `.swiftinterface`; wrong platform; wrong sdk (26.0); wrong fixups format; app binary against the framework dSYM (UUID mismatch); wrong expected symbol line; unguarded API 27 with a legacy target.

## 3. Load command and signature findings

- `ld64.lld` adds `LC_BUILD_VERSION` with tool `lld` 23.1.3. The sdk field is 27.0 because clang passes `-platform_version` from `-isysroot` (relevant to INIX-079).
- **Fixups format depends on the platform, variant and minimum OS, and lld's switch points are not uniform** (probed with a C object per triple): chained fixups from device iOS 13.4, tvOS 14.0, macOS 13.0; from simulator iOS 16.0, tvOS 15.0, watchOS 8.0; always on watchOS device and visionOS. The harness asserts these observed thresholds. Whether Apple's own linker uses the same table is not verified here (no Apple linker was available).
- **The compiler clamps arm64 minima**: iOS and tvOS simulator 13.0 becomes 14.0; watchOS device arm64 7.0 becomes **26.0**. The Info.plist deployment keys in the fixture use the recorded values.
- **Signature**: `ld64.lld` ad-hoc signs (CodeDirectory v0x20400, flags 0x20002 = ad-hoc + linker-signed) every arm64 simulator image and the macOS arm64 image. **arm64 device images (iOS, tvOS, watchOS, visionOS) and macOS x86_64 images carry no `LC_CODE_SIGNATURE`.** Device images must be signed in a later stage (rows in section 8 of `TASKS.md`).
- OSXCross cctools `ld64` links the macOS arm64 27.0 app from the same objects (ObjC compiled with `-fno-objc-msgsend-selector-stubs`) and passes the same Mach-O assertions. Its dylib list differs from lld's by one entry each way: `libswiftDarwin` (lld only) and `libswift_Builtin_float` (ld64 only).
- Universal binary: `llvm-lipo -create` of the two macOS 27.0 apps, then `dsymutil` on it yields a dSYM with the same two UUIDs. See the `lipo` finding below.
- `llvm-dwarfdump --verify` exits 0 but prints warnings (`CU ... not covered by any Name Index`; a duplicate `.debug_line` file name entry). They do not fail the check.

## 4. Unsupported or failing flags and formats

Each row was run by the harness (command ids `probe-*` in the evidence) on the iOS simulator 27.0 cell unless noted. 122 probes ran; 45 were `-Wl,` linker flags (44 accepted) and 20 were compile flags.

| Tool | Flag or format | Result and exact error |
|---|---|---|
| `swiftc` driver | `-typecheck-module-from-interface` | `error: unknown argument: '-typecheck-module-from-interface'`. Use `swiftc -frontend -typecheck-module-from-interface FILE -module-name M ...`, which works. |
| `swiftc` | `-enable-library-evolution` with `-emit-module-interface-path` and no `-language-mode` | `<unknown>:0: error: emitting module interface files requires '-language-mode'` (seen while prototyping, not logged in the evidence; the harness passes `-language-mode 6`). |
| `ld64.lld` | `-Wl,-ld_classic` | `ld64.lld: error: library not found for -ld_classic` (read as `-l d_classic`). Xcode 27 removed the classic linker too, so drop the flag. |
| `ld64.lld` | Swift object with `#available` and no Darwin compiler-rt | `undefined symbol: __isPlatformVersionAtLeast` (negative test `neg-ios-no-compiler-rt` in the evidence, command `neg-ios-device-27-no-rt`). Swift emits the reference only for iOS here; the tvOS, watchOS, visionOS and macOS objects have none, so the negative does not apply to them. The Linux LLVM archive has no `libclang_rt.<os>.a`. Fixed in the fixture by `rt_shim.c`, which has the compiler-rt body and calls libSystem `_availability_version_check`. |
| `ld64.lld` | Swift objects at a deployment target below the back-deployment thresholds, default `-runtime-compatibility-version` | `undefined symbol: _swift_FORCE_LOAD_$_swiftCompatibilityConcurrency` (and `...Compatibility56`). The Linux Swift toolchain has no `libswiftCompatibility*.a`; the Xcode 26 toolchain does. The legacy cells pass `-runtime-compatibility-version none`. |
| `clang` link | `-fsanitize=address`, `-fsanitize=undefined` | `ld64.lld: error: cannot open .../lib/clang/23/lib/darwin/libclang_rt.asan_iossim_dynamic.dylib` (ubsan likewise). Compiling with the flag succeeds. |
| `clang` link | `-fprofile-instr-generate`, `--coverage` | `cannot open .../libclang_rt.profile_iossim.a` |
| `clang` link | `-static` | `ld64.lld: error: library not found for -lcrt0.o` |
| `clang` link | `-nostdlib` | `ld64.lld: error: undefined symbol: exit` (expected; recorded for completeness) |
| `swiftc` | `-sanitize=address`, `-sanitize=thread` | `error: unsupported option '-sanitize=address' for target 'arm64-apple-ios27.0-simulator'` |
| `swiftc` | `-static-stdlib`, `-static-executable` | `error: -static-stdlib is no longer supported for Apple platforms` (same for `-static-executable`) |
| `swiftc` | `-cxx-interoperability-mode=default` | `iPhoneSimulator27.0.sdk/usr/include/c++/v1/cstddef:45:5: error: <cstddef> tried including <stddef.h> but didn't find libc++'s <stddef.h> header`. Likely the minimal resource directory of INIX-008 (it hides toolchain headers); not proven to be a Swift limit. Needs a separate test with the Swift/C++ row. |
| `clang` | `-fptrauth-calls` on arm64 | `malloc/malloc.h:136:12: error: statement expression not allowed at file scope` (arm64e flag on a plain arm64 target) |
| `ld64.lld` | arm64_32 watchOS Objective-C | `ld64.lld: error: TODO: implement this` without `-fno-objc-msgsend-selector-stubs` (as INIX-010). With it, which `scripts/lib/objc_stubs.py` now adds for arm64_32, the link passes (INIX-140; the 467-command record above predates the flag) |
| `ld64.lld` | arm64e Objective-C | Stock 23.1.3 fails: `ld64.lld: error: INVALID relocation has invalid width of 8 bytes at offset 0 of __DATA,__cfstring` (as INIX-010). With the patched linker (`INIX_LLD_ARM64E`, `scripts/lld-arm64e/`, INIX-155) the link exits 0 (probe `probe-abi-120`, rerun 2026-10-19, INIX-209); the output's cpusubtype and chained fixups are asserted by `scripts/lld-arm64e/check.py`, not by this probe. |
| `dsymutil` | universal input without `lipo` in `PATH` | `error: lipo: No such file or directory`. With `llvm-lipo` linked as `lipo` the dSYM is produced. |
| `dsymutil` | `--symbol-map`, `--dsym-hint` | `warning: ignoring unknown option: --symbol-map` and exit 1 (`--minimize` is also unknown but exits 0). |
| `.xcframework` | create, slice selection | no Linux equivalent of `xcodebuild -create-xcframework`; the format is a directory plus `Info.plist` (row INIX-015). |

Accepted by `ld64.lld` but not (fully) honoured, from the effect checks on the output: `-application_extension` (warning `using '-application_extension' with unsafe dylib`; the executable header carries no `APP_EXTENSION_SAFE` flag), `-no_compact_unwind` (undocumented, `__unwind_info` still present), `-stack_size` and `-sdk_version` (`not yet implemented`), `-mark_dead_strippable_dylib` (ignored without `-dylib`), `-bitcode_bundle` and `-fembed-bitcode` (obsolete, ignored). Honoured and checked: `-no_adhoc_codesign`, `-adhoc_codesign`, `-fixup_chains`, `-no_fixup_chains`, `-no_uuid`, `-random_uuid`, `-no_function_starts`, `-no_data_in_code_info`, `-sectcreate`, `-rename_section`, `-needed_framework`, `-weak_framework`. The other accepted flags (for example `-dead_strip`, `-ObjC`, `-order_file`) were only checked for exit 0, not for effect.

## 5. Limits

- Linux gaps for the Darwin runtime libraries (compiler-rt, sanitizers, profiling, Swift back-deployment libraries) were closed by INIX-090: `docs/research/inix-090-compiler-rt.md`. The `rt_shim.c` and `-runtime-compatibility-version none` workarounds above stay as the default for this harness; `run.py --darwin-rt` re-runs it without them.
- Not covered: arm64e simulator or macOS cells (arm64e covers the four device cells and the one-file link probe above; the patched linker is also covered by `scripts/lld-arm64e/check.py`, INIX-205 and INIX-210), arm64e.x1, a Swift module for other architectures in the same framework, Swift/C++ interop, a framework built from mixed Swift and Objective-C sources in one module, XCFramework, real code signing, and execution or symbolication against a live process.
- `atos` itself is not available; `llvm-symbolizer` is the stand-in and was not compared with `atos` output.

## 6. Reproduce

```
D=.../.data/DynacomSolutions/iNIX
systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M nice ionice -c3 \
  python3 -I scripts/metadata/run.py --data $D --work $D/scratch/inix-011/full --repo . \
  --out docs/research/evidence/inix-011-evidence.json --schema schemas/evidence-v1.schema.json
python3 -I scripts/metadata/test_metadata.py
```

The run takes about 12 minutes and 2.5 GB of scratch. It needs the INIX-008 OSXCross build under `scratch/20261017-inix-008/` for the ld64 comparison (skipped if absent) and never writes into `downloads/`.

### arm64e fixture cells (INIX-314)

With `INIX_LLD_ARM64E` set to the patched linker of INIX-155, `scripts/metadata/run.py` adds one `<platform>-arm64e-27` cell for iOS, tvOS, watchOS and visionOS (device slices, 27.0 target). Each builds the same Core.framework and app, links them with the patched linker, and asserts cpusubtype `E` (2) and `LC_DYLD_CHAINED_FIXUPS` with no `LC_DYLD_INFO`, plus the usual dSYM and symbolication checks. A negative test per cell asserts the same app as plain arm64 and must fail. Without the variable the cells are skipped. The committed evidence JSON holds these cells since INIX-366 (full run, 2026-10-22): 24 of 24 cells and 40 of 40 negative tests pass. Nothing ran on Apple hardware.
