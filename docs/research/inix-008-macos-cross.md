# INIX-008: macOS cross-compilation with xtool-style and OSXCross toolchains

Task: 2.INIX-008 in `TASKS.md`. Date: 2026-10-17. Everything ran on x86-64 Linux (kernel 7.1.5); nothing ran on Apple hardware and **no produced binary was executed**. Evidence: `docs/research/evidence/inix-008-evidence.json` (schema `evidence-v1`, validated). Harness: `scripts/macos-cross/run.py` with sources in `scripts/macos-cross/src/`. No SDK content or download is committed.

## 1. Inputs

| Input | Value |
|---|---|
| SDK | macOS 27.0 SDK extracted in INIX-006 (tree sha256 `3008c618...1cdd3f`, archive `d5535182...30575`) |
| LLVM | 23.1.3 `clang` and `ld64.lld` (Linux X64 release) |
| Swift | 6.4.1 Linux `swiftc` |
| xtool | 1.22.2 AppImage |
| OSXCross | commit `27d21e4977c9751d01199c7a226a6faf494c3dd9`, built with system clang 22.1.8; SDK repacked from the extracted tree as `MacOSX27.0.sdk.tar.gz` (sha256 `b2e3b8eb...ccafd`). Build log: exit 0, wrappers `aarch64|x86_64-apple-darwin27-*` tested. OSXCross already special-cases SDK 27 (libc++ `math.h` patch). |
| Swift SDK | Xcode 27.0 (build 27A266a) `MacOSX.sdk`, extracted on Linux from the public Cirrus Labs tart image `ghcr.io/cirruslabs/macos-tahoe-xcode` (tree sha256 `0fe6f5a3...b6ab55`, OCI manifest sha256 `71d9dc1d...f6601`, INIX-006 pipeline). Swift cells compile its `.swiftinterface` files directly; no Xcode 26 content is used. |
| Xcode 26 SDK | Used only by one negative test (`--sdk26`), the xtool-built `MacOSX26.sdk` from the earlier Linux probes |

## 2. What "xtool path" means here

`xtool sdk build` only accepts `Xcode.xip` or `Xcode.app`. Run against the extracted SDK it exits 1 ("does not appear to be a version of Xcode"). The Command Line Tools SDK therefore cannot be turned into an xtool Darwin Swift SDK bundle, and **the xtool binary itself did not build anything**. The "xtool" column is the same layout xtool uses (its `toolset.json`): LLVM `clang` / Linux `swiftc`, `ld64.lld`, and the SDK as sysroot. Treat it as "xtool-style", not as an xtool run. A real xtool run needs the Xcode 27.1 xip (owner download, see INIX-006).

## 3. Matrix and results

Per cell: compile (`-c`), link, then `llvm-readobj --file-headers --macho-version-min` and `llvm-objdump --macho --dylibs-used`. Assertions: Mach-O CPU type, `LC_BUILD_VERSION` platform `macos`, minos 27.0, SDK 27.0, and the expected dylibs (`libSystem`, plus Foundation/AppKit/`libobjc`/`libswiftCore` where used).

| Cell | xtool-style arm64 | xtool-style x86_64 | OSXCross arm64 | OSXCross x86_64 |
|---|---|---|---|---|
| C | pass | pass | pass | pass |
| Objective-C Foundation | pass | pass | pass | pass |
| Objective-C AppKit | pass | pass | pass | pass |
| Swift (AppKit + Foundation) | pass | pass | pass | pass |
| Swift (Foundation only) | pass | pass | pass | pass |
| Swift, macOS 27-only API (`System.Stat`) | pass | pass | pass | pass |

"pass" means compile, link and the Mach-O assertions only. Runtime is `unverified` in the evidence record. arm64 is the required target; x86_64 was also built and passes the same assertions.

Negative tests (all observed failing as expected): linking `-framework NoSuchFrameworkInINIX` (link stage) and compiling Objective-C that uses an undeclared class `NSNoSuchClassInINIX` (compile stage), both per toolchain; and `bad_system27.swift`, an unguarded `System.Stat` use, which fails with `'Stat' is only available in macOS 27.0 or newer` when the deployment target is 26.0 and with `cannot find 'Stat' in scope` against the Xcode 26 SDK.

The Swift cells use the Xcode 27.0 SDK for compile and link. The C and Objective-C cells still use the macOS 27.0 Command Line Tools SDK from INIX-006 (same marketing version, different SDK tree).

## 4. Comparison and findings

- **Same assertions, different binaries.** Both toolchains produce 27.0/27.0 Mach-O executables with the same dylib set for C, Objective-C and AppKit. Sizes and hashes differ (linker and compiler versions differ: lld 23 vs cctools `ld64-711`, clang 23.1.3 vs 22.1.8). The Swift binaries autolink a set of weak `libswift*` overlay dylibs from the Xcode 27 SDK stubs; the xtool-style binary also lists `libswiftDarwin`, the OSXCross one `libswift_Builtin_float` instead.
- **Deployment target must be explicit.** Without `-mmacosx-version-min=27.0` OSXCross links `minos 11.0` (its default), and then `ld64` aborts on the Swift object (`dylib not assigned ordinal`). With the flag it links.
- **lld needs `-mlinker-version=1000`.** With `--ld-path=ld64.lld`, clang 23 does not recognise the linker and passes the legacy `-macosx_version_min`, which `ld64.lld` rejects (`must specify -platform_version`).
- **Swift now builds against the real macOS 27 modules (supersedes the earlier caveat).** The first PR used Xcode 26 Swift modules as `-resource-dir` because Swift 6.4.1 rejected the CLT SDK's interfaces. With the Xcode 27.0 SDK and no overlay, `swiftc` 6.4.1 rebuilds `Swift`, `Foundation`, `AppKit`, `System` and the rest from their `.swiftinterface` files and the cells link. The first error seen without the fixes below was `error: no such module 'SwiftShims'` at `Swift.swiftmodule/arm64e-apple-macos.swiftinterface:5:8`, followed by `failed to build module 'Swift'; this SDK is not supported by the compiler (the SDK is built with 'Apple Swift version 6.4 effective-5.10 (swiftlang-6.4.0.31.4 clang-2100.3.31.1)', while this compiler is 'Swift version 6.4.1 (swift-6.4.1-RELEASE)')`. The version text is only the generic trailer of a failed interface build; the cause was the resource directory, not the compiler version. Two fixes, both generated by `run.py` into `$WORK/swift-res/lib/swift` (nothing vendored, no scratch overlay):
  1. The Linux toolchain keeps its `SwiftShims` modulemap in `lib/swift/shims/`, where an Apple-target interface build does not look. `run.py` exposes it as `lib/swift/module.modulemap` with `shims/`-prefixed headers.
  2. The Linux `lib/swift/CoreFoundation`, `dispatch`, `os` and `Block` directories (swift-corelibs headers) shadow the SDK's Darwin headers once the resource directory is an include root, which broke `CoreGraphics` (`CFCGTypes.h: expected ';' after top level declarator`, because `CF_SWIFT_SENDABLE` came from the wrong `CFBase.h`). They are left out of the generated resource directory.
- **Compiler version finding.** The Xcode 27.0 SDK interfaces carry `swift-compiler-version: Apple Swift version 6.4 effective-5.10 (swiftlang-6.4.0.31.4 clang-2100.3.31.1)` and `interface-compiler-version 6.4`. The OSS compiler used here is 6.4.1, which is newer, not older. Open-source tags `swift-6.4.0-RELEASE` and `swift-6.4.1-RELEASE` both exist in `swiftlang/swift`, so no other toolchain was needed; the 6.4.0 tag was not tried because 6.4.1 already works. The macOS arm64 slice has only an `arm64e-apple-macos.swiftinterface`; `swiftc` falls back to it for `arm64`. The interface rebuild takes about 45 s per architecture on a cold module cache.
- **macOS 27 API proof.** `hello_system27.swift` calls `System.Stat(FilePath("/"))` (INIX-003 row `system-stat`, new in 27.0, `@available(anyAppleOS 27.0, *)`), links `libswiftSystem`, and passes on both toolchains and both architectures. The same API in `bad_system27.swift` is rejected for a 26.0 target and against the Xcode 26 SDK. That shows the 27 interfaces are really in use. Only `System.Stat` was exercised, not SwiftUI or AppKit-specific 27 additions.
- **OSXCross Swift link.** The Swift objects are linked by the OSXCross clang wrapper and `ld64` with `-isysroot` pointing at the Xcode 27 SDK so that the `libswift*.tbd` stubs resolve. Both toolchains now link Swift through the same clang driver; only the linker differs.
- **OSXCross covers C and Objective-C natively; Swift uses `swiftc -c` plus the OSXCross clang/ld64 as linker.** OSXCross ships no Swift compiler.
- No C++ source, SwiftUI, resources, packaging or signing was tried.

## 5. Not demonstrated

Runtime of any output; signing; packaging into `.app`; SwiftUI; other macOS 27 Swift APIs than `System.Stat`; dSYM; an actual `xtool sdk build` (needs the Xcode xip); `arm64e`. The record's conclusion is `partial`; `dirty` is `true` because the record was generated before the evidence file was committed.

## 6. Reproduce

```
systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M timeout 1500 \
  python3 -I scripts/macos-cross/run.py --data <iNIX .data folder> --work <empty dir> --repo . \
  --out docs/research/evidence/inix-008-evidence.json --schema schemas/evidence-v1.schema.json \
  --sdk26 <Xcode 26 MacOSX.sdk, optional, for the SDK 26 negative test>
```

Use an absolute `--repo`; the log sanitiser replaces the repo path and a relative `.` corrupts the logs. The Xcode 27.0 SDK is expected at `<data>/downloads/xcode-27-cirrus/sdks/MacOSX.platform/Developer/SDKs/MacOSX.sdk` (INIX-006 extraction of the Cirrus tart image).

OSXCross is built beforehand with `UNATTENDED=1 TARGET_DIR=<dir> ./build.sh` after placing `MacOSX27.0.sdk.tar.gz` in `tarballs/`. Paths inside `run.py` follow the iNIX `.data` layout.
