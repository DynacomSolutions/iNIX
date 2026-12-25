# 3.INIX-079: LC_BUILD_VERSION sdk field for SwiftPM Darwin builds

Result: fixed. SwiftPM native and Swift Build (the 3.INIX-077 path) record `sdk 27.0` and keep `minos` for iOS, iOS simulator, macOS arm64 and x86_64, tvOS and tvOS simulator, with no per-build flags. The fix lives in the generated Swift SDK copies. Evidence: `docs/research/evidence/inix-079-evidence.json`.

## 1. Cause

- `swift-driver` (tag `swift-6.4.1-RELEASE`) links Apple targets through clang with `--sysroot <sdk>`: `Sources/SwiftDriver/Jobs/DarwinToolchain+LinkerSupport.swift:225-226` (`commandLine.appendFlag("--sysroot")`). `GenericUnixToolchain+LinkerSupport.swift:245-250` does the same. The tree has no `-isysroot` for the link step.
- Clang reads `SDKSettings.json` (the SDK version) only for `-isysroot`. With `--sysroot` it has no SDK version, so the `-platform_version <os> <minos> <sdk>` it gives `ld64.lld` repeats minos. This is the 2.INIX-007 finding.
- SwiftPM passes the SDK as `-sdk <sdkRootPath>` (`Sources/PackageModel/UserToolchain.swift:723`, swift-package-manager 6.4.1), so `-sdk` alone never fixes it.
- SwiftPM appends a toolset's `swiftCompiler.extraCLIOptions` to every swiftc call, including the link (`UserToolchain.swift:593`, `Sources/Build/BuildDescription/ProductBuildDescription.swift:376`). `-Xclang-linker` ("Pass <arg> to Clang when it is used for linking", swift-driver `Options.swift:1038`) forwards `-isysroot <sdk>` to the clang link. A `linker.extraCLIOptions` entry would only reach `ld64.lld`, so it is not the right place.
- Swift Build reads the same toolset files through the Swift SDK, so one mechanism serves both backends (checked, section 3).

## 2. Fix

`scripts/swiftbuild/sdk_floor.py` reads a Swift SDK bundle copy's `swift-sdk.json`. For each triple it writes `toolset-sdkfloor-<triple>.json`, the triple's current toolset plus `swiftCompiler.extraCLIOptions += ["-Xclang-linker","-isysroot","-Xclang-linker","<absolute sdkRootPath of this copy>"]`, and points `toolsetPaths` at it. The SDK differs per triple, so one shared toolset cannot work. The absolute path is fine because the copy is machine specific. Re-running replaces the flag, so a copy made from a copy points at its own SDK.

Both generators call it by default: `make_swift_sdk.py` (Swift Build clang headers) and `make_macro_bundle.py` (macro plugin). `--no-sdk-floor` skips it for negative tests only. `~/.swiftpm` is never written; the original bundle is read through symlinks. `ingest.py` (xcodeproj ingest) emits only a `swiftc ... -c` compile vector, no link command, so nothing changes there.

## 3. Proof

`scripts/swiftbuild/sdk_floor_run.py` builds `scripts/swiftbuild/sdk-floor-fixture` (release, offline) with both backends for six triples, from a fixed and a `--no-sdk-floor` bundle chain (global bundle plus tvOS triples, then `make_swift_sdk.py`, then `make_macro_bundle.py`). `scripts/swiftbuild/make_sdk_floor_evidence.py` writes the evidence JSON from the committed HEAD. Cell values are `platform sdk minos`:

| cell | native fixed | native without fix | Swift Build fixed | Swift Build without fix |
|---|---|---|---|---|
| ios | ios 27.0 17.0 | ios 17.0 17.0 | ios 27.0 17.0 | ios 17.0 17.0 |
| ios-sim | iossimulator 27.0 17.0 | iossimulator 17.0 17.0 | iossimulator 27.0 17.0 | iossimulator 17.0 17.0 |
| macos-arm64 | macos 27.0 14.0 | macos 14.0 14.0 | macos 27.0 14.0 | macos 14.0 14.0 |
| macos-x86_64 | macos 27.0 14.0 | macos 14.0 14.0 | macos 27.0 14.0 | macos 14.0 14.0 |
| tvos | tvos 27.0 17.0 | tvos 17.0 17.0 | tvos 27.0 17.0 | tvos 17.0 17.0 |
| tvos-sim | tvossimulator 27.0 17.0 | tvossimulator 17.0 17.0 | tvossimulator 27.0 17.0 (codesign gap) | tvossimulator 17.0 17.0 (codesign gap) |

All 24 fixed cells record `sdk 27.0` and the declared minos (macOS 14.0, iOS and tvOS 17.0). All 24 `--no-sdk-floor` cells record `sdk == minos`.

Notes:

- tvOS is not in the xtool bundle. The harness adds `arm64-apple-tvos` and `arm64-apple-tvos-simulator` to a scratch copy over the Cirrus-image AppleTV SDKs. Swift Build and SwiftPM accept them.
- Swift Build, tvOS simulator: the link completes and the product is asserted, then Swift Build calls a hard-coded `/usr/bin/codesign` and exits 1 (`unable to spawn process '/usr/bin/codesign'`). The iOS simulator does not hit this. The runner records it as `codesign_gap`. Signing is 3.INIX-078 territory; not fixed here.
- Release configuration is used, because native macOS debug needs a codesign stand-in (3.INIX-013).
- Nothing was run or signed.

## 4. Global install

Not needed: the supported route is the generated copies with `--swift-sdks-path`, which the macro bundle needs anyway. To make a plain `swift build --swift-sdk <triple>` against the global bundle also record 27.0, the owner would run this, which edits `~/.swiftpm` in place (agents do not):

```
python3 -I scripts/swiftbuild/sdk_floor.py --bundle ~/.swiftpm/swift-sdks/darwin.artifactbundle
```

The row is done without it. The durable alternative is for xtool's `sdk build` to emit these toolsets; that is an upstream change and not filed.
