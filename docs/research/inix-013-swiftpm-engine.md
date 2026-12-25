# INIX-013: SwiftPM and Swift Build as the common build engine

Task: 3.INIX-013. Date 2026-10-17. All steps ran on x86-64 Linux (kernel 7.1.5); no Apple host. Evidence: `docs/research/evidence/inix-013-evidence.json` (`evidence-v1`, validated with `jsonschema`). Sample: `examples/swiftpm-sample`. Driver: `scripts/swiftpm/` (`cell.sh`, `make_evidence.py`). Nothing was run on a device, so runtime is `unverified` throughout.

## 1. Setup

- Toolchain: Swift 6.4.1 (Ubuntu 24.04 build on Arch). `swift build --help` lists `--build-system native` (marked deprecated) and `swiftbuild` (the default, Swift Build engine in-process).
- Swift SDK: the existing global `~/.swiftpm/swift-sdks/darwin.artifactbundle` (xtool 1.22.2, Xcode 27.0 SDKs), used read-only through `--swift-sdk <triple>`. Its `swift-sdk.json` defines `arm64-apple-macosx`, `arm64-apple-ios`, `arm64-apple-ios-simulator` (plus x86_64 variants) with `ld64.lld`, `llvm-lib` and `dsymutil`.
- Sample package (`swift-tools-version 6.0`): C target `CShim` (`-DCSHIM_CUSTOM=1`, `TargetConditionals.h`), Swift target `SampleCore` (resources, `#if os()`, `#if DEBUG`, `#if SAMPLE_FLAG`), executable `SampleCLI`, local package `Packages/LocalDep`, remote `swift-argument-parser` pinned `exact: "1.5.0"` (small; fetched from GitHub). Resources: `Assets.xcassets` (a colour set), `Strings.xcstrings`, `en.lproj` and `el.lproj` `Localizable.strings`, `data.json`. `SAMPLE_FLAG=1` in the environment adds `-DSAMPLE_FLAG`.
- Builds ran from a scratch copy under `scratch/inix-013` in a memory-limited `systemd-run --user --scope` (8G high, 12G max).

## 2. Results per cell

Command shape: `swift build --swift-sdk <sdk> --build-system <backend> -c <config> --scratch-path <dir> -v`. Pass means compile, link and resource copy completed; Mach-O fields come from `llvm-objdump --macho --private-headers`.

| Cell (id) | Backend | SDK | Config | Result | Notes |
|---|---|---|---|---|---|
| mac-native | native | arm64-apple-macosx | debug | **fail** | Compiles and links, dSYM made by the bundle's `dsymutil`, then `unable to spawn process 'codesign'` (SwiftPM signs debug macOS executables ad hoc with entitlements) |
| mac-native-stub | native | arm64-apple-macosx | debug | pass | Same, with a logging `codesign` stub on PATH; stub received `--force --sign - --entitlements ...` and signed nothing |
| mac-native-rel | native | arm64-apple-macosx | release | pass | No codesign call. `platform macos`, `minos 14.0`, `sdk 14.0` |
| ios-native | native | arm64-apple-ios | debug | pass | `platform ios`, `minos 17.0`, `sdk 17.0`; dSYM made |
| ios-native-rel | native | arm64-apple-ios | release | pass | same load command |
| ios-native-flag | native | arm64-apple-ios | release | pass | `SAMPLE_FLAG=1`: `-DSAMPLE_FLAG` in `description.json` (absent without) |
| sim-native | native | arm64-apple-ios-simulator | debug | pass | `platform iossimulator`, `minos 17.0`, `sdk 17.0` |
| mac-swb | swiftbuild | arm64-apple-macosx | debug | **fail** | `unable to find platform for 'macosx'` |
| ios-swb | swiftbuild | arm64-apple-ios | debug | **fail** | `unable to find platform for 'iphoneos'` |
| sim-swb | swiftbuild | arm64-apple-ios-simulator | debug | **fail** | `unable to find platform for 'iphonesimulator'` |
| ios-swb-dd | swiftbuild | arm64-apple-ios | debug | **fail** | With `DEVELOPER_DIR` set to the bundle's `Developer` directory the platform is found. Then six `actool --version --output-format xml1` launches fail (`not an executable file`) and `xcstringstool` is missing (`Could not read xcstrings file`) |
| ios-swb-stub | swiftbuild | arm64-apple-ios | debug | **fail** | `DEVELOPER_DIR` pointing to a scratch directory with symlinks to the bundle plus logging stubs for `actool`, `xcstringstool`, `codesign` at `usr/bin`. Tools are then called (`actool --version`, `xcstringstool compile --dry-run --output-directory ... Strings.xcstrings`), but the graph fails with `Multiple commands produce ...LocalDep.o` and `...SampleCore.o` |

Controls on a two-target package (`mini1`, no resources, no dependencies; logs only in scratch): Swift Build on the Linux host builds and runs (`Build complete!`). With `DEVELOPER_DIR` and the Darwin SDK it fails for iOS in `SwiftAutolinkExtract` (the Linux ELF `swift-autolink-extract` is run on Mach-O objects) and for macOS with `could not find module 'Lib' for target 'arm64-apple-macos'; found: arm64-apple-macosx`. The multiple-commands error therefore is not caused by resources or by the remote dependency alone; its trigger was not isolated.

Other observations:

- Network: SwiftPM resolved and fetched the pinned remote dependency over HTTPS with no setup (the Swift Build manifest compile of the dependency also ran).
- Configuration variants work under the native backend: the debug binary holds a `debug` string, release binaries constant-fold it away; `-DCSHIM_CUSTOM=1` reached the C compile. The C file's `TARGET_OS_SIMULATOR`/`TARGET_OS_IOS` branches resolved per SDK (the symbol `cshim_platform` links in all three).
- The `sdk` field of `LC_BUILD_VERSION` equals `minos` (17.0, 14.0), not 27.0. This is the `--sysroot` versus `-isysroot` finding of 2.INIX-007 again; fixed by 3.INIX-079 (docs/research/inix-079-sdk-field.md).
- A `swift-argument-parser` build produces many `ld64.lld: warning: This version of lld does not support linking for platform macOS` lines; they are warnings only.
- The binaries were not executed.

## 3. Apple tools: which execute, which are skipped, stubbed or fail

| Tool | Native backend | Swift Build backend |
|---|---|---|
| `actool` (asset catalogue) | not invoked. `Assets.xcassets` is copied as a directory into `swiftpm-sample_SampleCore.bundle`; no `Assets.car` is produced (resource skipped, not compiled) | invoked (`--version` probe, then compile); absent, so fail. A stub makes the probe pass only |
| `xcstringstool` | not invoked. `Strings.xcstrings` is copied raw | invoked (`compile --dry-run`); absent, fail. A stub makes the call pass |
| `.strings` handling (`copypng`, `plutil`/`compile`) | copied raw into `<lang>.lproj`; no plist conversion or validation | not reached |
| `ibtool`, `momc`, `coremlc`, `metal` | not invoked; the sample has no storyboard, model or shader | not reached; Swift Build specs name them (see 1.INIX-045) |
| `codesign` | invoked for macOS debug builds only (entitlements); missing, fail | named in specs as `/usr/bin/codesign`; not reached |
| `dsymutil`, `ld64.lld`, `llvm-lib` | from the Swift SDK bundle (LLVM based, Linux hosted); execute and pass | same toolset entries; not reached |
| `lipo`, `libtool`, `plutil`, `xcrun`, `PlistBuddy` | not invoked | not reached |
| Resource bundle `Info.plist` | written by SwiftPM itself | not reached |

All Apple executables are arm64 macOS binaries (1.INIX-045), so none ran. Only `actool`, `xcstringstool` and `codesign` were probed, and only through stubs that record arguments.

## 4. Verdict

SwiftPM is partly viable as the common engine, Swift Build is not yet.

- **Viable now:** the native backend with a Darwin Swift SDK gives platform selection by `--swift-sdk`, dependency resolution (local and pinned remote), mixed C and Swift targets, configuration and `-D` variants, and dSYM generation for macOS arm64, iOS device and iOS simulator on x86-64 Linux. It is deprecated upstream and slated for removal, so it is a stopgap.
- **Not viable now:** the Swift Build backend, the default and the future of SwiftPM, does not build any Darwin target on Linux with Swift 6.4.1. Failures are in platform discovery (needs `DEVELOPER_DIR`), tool choices that assume a Linux target (`swift-autolink-extract`), a module triple mismatch, and dependency-graph duplicate outputs. Fixing needs upstream changes or a patched build; see 3.INIX-077.
- **Must be replaced** (either backend): resource compilation (`actool`, `xcstringstool`, plus `ibtool`, `momc`, `coremlc`, Metal in later rows) because the native backend only copies resources and Swift Build calls the Apple tools; `codesign` and packaging into `.app`/`.ipa` (SwiftPM does not produce app bundles at all, xtool does); correct SDK version stamping (3.INIX-079). Linker, librarian and dSYM are already replaced by LLVM tools.
- **Still Apple-only:** nothing in these cells needed a real Apple tool to succeed, but only because the native backend skips resource compilation. Any output that needs compiled asset catalogues or string tables is a gap here.

## 5. Not done

macOS x86_64, tvOS/watchOS/visionOS, executing outputs, Swift macros and plugins (3.INIX-016), XCFramework and binary targets (3.INIX-015), Xcode project ingestion (3.INIX-014), localisation correctness (3.INIX-020), and the `--triple` flag without a Swift SDK. The `mini1` control logs are not committed.

## 6. Reproduce

```
$W/cell.sh ios-native native arm64-apple-ios debug
$W/cell.sh ios-swb-dd swiftbuild arm64-apple-ios debug DEVELOPER_DIR=<bundle>/Developer
python3 -I scripts/swiftpm/make_evidence.py <iNIX .data> <repo> docs/research/evidence/inix-013-evidence.json
```

The stub directory was created by hand in scratch (a shell script that appends its arguments to a log, linked as `actool`, `xcstringstool` and `codesign`).
