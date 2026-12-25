# INIX-077: Swift Build for Darwin Swift SDK builds on Linux

Task: 3.INIX-077. Date 2026-10-17. All steps ran on x86-64 Linux (kernel 7.1.5); no Apple host. Evidence: `docs/research/evidence/inix-077-evidence.json` (`evidence-v1`, validated with the schema). Tools: `scripts/swiftbuild/`. Inputs: Swift 6.4.1 (Ubuntu 24.04 build), `swiftlang/swift-build` and `swiftlang/swift-package-manager` at tag `swift-6.4.1-RELEASE` (commits `495f7280...` and `f0065c5a...`), the xtool Darwin Swift SDK bundle (Xcode 27.0 SDKs), used read-only. Nothing ran on a device, so runtime is `unverified`.

## 1. Verdict

Partial. Swift Build 6.4.1 builds the two-target control and `examples/swiftpm-sample` for macOS arm64, iOS device and iOS simulator (debug and release) on Linux, with correct Mach-O `platform` and `minos`, after:

1. two small patches to Swift Build (a rebuilt `swift-build`; the build took 3 to 16 minutes on this host);
2. a synthetic `DEVELOPER_DIR` (configuration only, no patch);
3. a Swift SDK copy with clang resource headers (configuration only, no patch).

Resources are not really compiled: `actool` and `xcstringstool` are logging stubs that write empty outputs (3.INIX-078 owns real ones). `LC_BUILD_VERSION` `sdk` equals `minos` (fixed by 3.INIX-079, docs/research/inix-079-sdk-field.md). Binaries were not run.

## 2. Root cause per failure

| Failure (3.INIX-013 symptom) | Root cause (Swift Build 6.4.1 source) | Fix type |
|---|---|---|
| `unable to find platform for 'iphoneos'` | `Core.performInitialization` (`SWBCore/Core.swift`) looks the run destination's platform up in the platform registry, which is filled from `$DEVELOPER_DIR/Platforms/*.platform/Info.plist`. Without `DEVELOPER_DIR` on Linux the registry is empty. A Swift SDK does not carry platform specs. | Configurable today: synthetic `DEVELOPER_DIR` (`make_developer_dir.py`) |
| `actool`/`xcstringstool` missing | Platform specs ask for `actool --version` and compile asset catalogues and string catalogues with `xcstringstool`, `GeneratedAssetSymbols.swift` and `GeneratedStringSymbols_*.swift` included. Tools are resolved under `$DEVELOPER_DIR/usr/bin`. | Configurable today for stubs (`--stubs`); real tools are 3.INIX-078 |
| Simulator: `Ad Hoc code signing is not allowed with SDK` | The iPhoneSimulator `Info.plist` sets `AD_HOC_CODE_SIGNING_ALLOWED = NO`; `Settings.swift` errors once an ad hoc identity is chosen. Only reached after the other fixes. | Configurable today: generator writes a platform `Info.plist` copy with `YES` |
| C target: `_c_standard_library_obsolete requires feature found_incompatible_headers__check_search_paths` | `SWBProtocol/SwiftSDK.swift` derives the clang resource dir as `<swiftResourcesPath>/clang`. In the bundle that is `clang/17` with `lib/` and `share/` only, no `include/` (`stddef.h`, `stdint.h`, ...). The SDK modulemap then cannot build. The native backend does not hit this. Same finding as 3.INIX-020. | Configurable today: `swift-sdk.json` copy with `swiftResourcesPath` pointing to a directory whose `clang/include` is the host toolchain's (`make_swift_sdk.py`) |
| `swift-autolink-extract` runs on Mach-O (`Don't know how to extract from object fileformat`) | `SDKRegistry.synthesizedSDK` builds the SDK's `SupportedTargets` entry from the triple only and leaves out `BuildVersionPlatformID`. `Settings.swift` chooses the image format with `variant.buildVersionPlatformID != nil ? .macho : ... : .elf`, so every synthesized Apple SDK is ELF, and `PLATFORM_REQUIRES_SWIFT_AUTOLINK_EXTRACT` is `YES`. | Upstream patch (0001) |
| `Multiple commands produce LocalDep.o` and `SampleCore.o` | Same ELF classification turns on `PLATFORM_REQUIRES_SWIFT_MODULEWRAP`. Swift Build then adds `<Module>.o` (module path without suffix) as a wrapped-module output in `Objects-normal/<arch>/`. A target `SampleCore` with a source `SampleCore.swift` has an object file of the same name. `mini1` (module `Lib`, source `L.swift`) cannot collide, which is why 3.INIX-013 could not isolate it. Confirmed by fix: it disappears with patch 0001 alone and no other change. The modulewrap step itself was not seen in a log. | Upstream patch (0001) |
| `could not find module 'Lib' for target 'arm64-apple-macos'; found: arm64-apple-macosx` | `LLVMTargetTripleSys` of the synthesized SDK is `macosx` (from the triple), while Apple's SDKSettings say `macos`. That value becomes `SWIFT_PLATFORM_TARGET_PREFIX`, which names the per-architecture files in `Lib.swiftmodule/`. swiftc normalises `macosx` to `macos` when it looks them up. iOS is unaffected (`ios` both ways). | Upstream patch (0002) |

Not fixed: the `swift build --triple --sdk` route without a Swift SDK. It selects the ld64.lld from the toolchain (lld 21.0, "does not support linking for platform iOS"); with the bundle's linker it still failed at link ("must specify -platform_version"). Only `--swift-sdk` was made to work.

## 3. Patches

`scripts/swiftbuild/patches/` (`git apply` clean on the tags, checked on exported trees):

- `0001-SWBCore-give-synthesized-Apple-Swift-SDKs-a-Mach-O-B.patch`: add `BuildVersionPlatformID` (macosx 1, iphoneos 2, appletvos 3, watchos 4, iphonesimulator 7, appletvsimulator 8, watchsimulator 9, driverkit 10, xros 11, xrsimulator 12) when the triple vendor is `apple`. Fixes autolink-extract and multiple commands.
- `0002-SWBCore-use-macos-as-the-LLVM-triple-system-for-synt.patch`: `macosx` becomes `macos` in `LLVMTargetTripleSys`. Fixes the module triple mismatch.
- `0003-swiftpm-build-against-local-swift-build.patch`: build plumbing only. SwiftPM 6.4.1 pulls `swift-build` branch `release/6.4.x`; this points it at the patched checkout at `../swift-build`.

Build (3 to 16 minutes, 4 jobs, under the memory scope): clone both tags side by side, `git apply` the patches, then in the SwiftPM tree `swift build -c release -j 4 --build-system native --product swift-build`. The result is a standalone `swift-build` driver with Swift Build linked in. `scripts/swiftbuild/cell.sh` runs it through `SWIFT_BUILD_BIN`. The build scripts were not re-run end to end from a clean state after the patches were exported; the exported patches were checked to apply and to give a tree identical to the built one.

Check on 0001: with 0001 alone iOS builds (control and sample) and macOS fails with the triple error; with 0001 and 0002 all pass. Both are minimal: they do not touch non-Apple SDKs (Android, Linux, WASI paths are guarded by `vendor == "apple"`), but no non-Apple build was run.

## 4. Scripts

- `make_developer_dir.py --bundle B --out DIR [--stubs]` (self-test: `--self-test`): `Platforms/*.platform` symlinks (plus an `Info.plist` copy for the simulator), `Toolchains/XcodeDefault.xctoolchain/usr`, and with `--stubs` `usr/bin/{actool,xcstringstool,codesign}`. The actool stub answers `--version` with an XML plist and creates the `--compile` directory, a dependency file with the null-terminated format Swift Build parses, and an empty partial Info.plist and symbol files. Refuses a non-empty `DIR`. Never writes into `B`.
- `make_swift_sdk.py --bundle B --host-clang-resource-dir H --out DIR` (self-test: `--self-test`): the Swift SDK copy described above. Use `swift build --swift-sdks-path DIR/..`.
- `cell.sh`, `run_matrix.sh`: build cells under `systemd-run` (8G high, 12G max, 512M swap), `nice`, `ionice`, `-j 4`, then `verify_macho.py` assertions (`cputype`, `EXECUTE`, `LC_MAIN`, `platform`, `minos`).
- `make_evidence.py`: the evidence record. Logs hold the caller's environment and are sanitised before hashing; they are not committed.

## 5. Results

Baselines (stock Swift 6.4.1): no `DEVELOPER_DIR` fails with `unable to find platform for 'iphoneos'`; platforms only fails in `actool`/`xcstringstool`; platforms with stubs and original SDK fails in the C module; with the SDK copy, iOS fails with `Multiple commands produce`, the control iOS fails in `SwiftAutolinkExtract`, the control macOS with the module triple error.

Final (patches 0001 and 0002, stubs, SDK copy), `build_version` is `(platform, sdk, minos)`:

| Package | macOS arm64 | iOS device | iOS simulator |
|---|---|---|---|
| mini1 debug | pass, macos 12.0 12.0 | pass, ios 15.0 15.0 | pass, iossimulator 15.0 15.0 |
| swiftpm-sample debug | pass, macos 14.0 14.0 | pass, ios 17.0 17.0 | pass, iossimulator 17.0 17.0 |
| swiftpm-sample release | pass, macos 14.0 14.0 | pass, ios 17.0 17.0 | pass, iossimulator 17.0 17.0 |

Every cell: `MH_MAGIC_64 ARM64 EXECUTE`, `LC_MAIN` present, zero `SwiftAutolinkExtract` tasks. The sample's resource bundle holds `Info.plist`, `data.json`, `en.lproj` and `el.lproj` `Localizable.strings`; no `Assets.car` (stub). `mini1`'s minimum is Swift Build's default (macOS 12, iOS 15) because it declares no platforms.

## 6. Remaining

- Real `actool`, `xcstringstool`, `codesign`: 3.INIX-078. Clang resource headers in the bundle itself: 2.INIX-087. The stubs only unblock the graph; any asset catalogue or string catalogue output is missing.
- `sdk` field of `LC_BUILD_VERSION` equals `minos`: 3.INIX-079.
- Upstream: the two patches should become a Swift Build PR; the DEVELOPER_DIR requirement and the missing clang headers need discussion with swift-build and xtool.
- Not done: x86_64 slices, tvOS/watchOS/visionOS, macros and plugins (3.INIX-016), executing outputs, the `--triple` route, non-Apple regression of the patches, unit tests in the swift-build suite.

## 7. Draft upstream issues (not filed)

**swift-build: Swift SDK based Apple targets are classified as ELF** (patch 0001). `SDKRegistry.synthesizedSDK` does not set `BuildVersionPlatformID` in `SupportedTargets`, so `Settings.swift` selects `ImageFormat.elf` for `arm64-apple-ios`, `-ios-simulator` and `-macosx` Swift SDKs. Effects: `swift-autolink-extract` is planned and run on Mach-O objects (`Don't know how to extract from object fileformat`), and `PLATFORM_REQUIRES_SWIFT_MODULEWRAP` plans a `<Module>.o` output that collides with the object of a source named `<Module>.swift` (`Multiple commands produce ...`). Repro: a package with a target `X` containing `X.swift`, Darwin Swift SDK, `swift build --swift-sdk arm64-apple-ios --build-system swiftbuild`, `DEVELOPER_DIR` pointing at a directory with `Platforms/*.platform`. Proposed fix: set the ID for Apple platforms from the platform name (patch attached).

**swift-build: `LLVMTargetTripleSys` is `macosx` for synthesized macOS Swift SDKs** (patch 0002). The module files are named `arm64-apple-macosx.swiftmodule` but the compiler looks for `arm64-apple-macos`, so any two-target package fails with `could not find module 'Lib' for target 'arm64-apple-macos'; found: arm64-apple-macosx`. Apple's SDKSettings use `macos`.

**swift-build: Swift SDK builds need `DEVELOPER_DIR` on non-Apple hosts, and the platform lookup error is unhelpful.** `unable to find platform for 'iphoneos'` does not say that `$DEVELOPER_DIR/Platforms/<name>.platform/Info.plist` is required or what the minimum layout is. Request: document the layout, or synthesize the platform from the Swift SDK.

**swift-build: clang resource directory is assumed to be `<swiftResourcesPath>/clang`.** Swift SDKs whose Swift resource directory has a `clang` without `include/` fail for C targets with `found_incompatible_headers__check_search_paths`. Request: a `swift-sdk.json` field for the clang resource directory, or fall back to the toolchain's.

**xtool: Darwin Swift SDK bundle.** The bundle's `clang/17` lacks `include/`, the simulator platform sets `AD_HOC_CODE_SIGNING_ALLOWED = NO`, and the bundle lacks `actool` and `xcstringstool` stand-ins; these are the three blockers for Swift Build besides the patches above.
