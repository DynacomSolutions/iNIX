# INIX-007: xtool iOS compilation on x86-64 Linux

Task: 2.INIX-007 in `TASKS.md`. Run date: **2026-10-17**. Everything ran on x86-64 Linux (kernel 7.1.5-arch1-2); no Apple hardware, hosted Mac or Mac-prepared input was used. Evidence: `docs/research/evidence/inix-007-evidence.json` (`evidence-v1`, validated with `jsonschema` 4.26.0). Scripts: `scripts/ios-xtool/`.

## 1. Scope and the SDK used

Rerun on **2026-10-17** against the **Xcode 27.0 (build 27A266a) iPhoneOS and iPhoneSimulator 27.0 SDKs**, extracted on Linux from the public third-party Cirrus Labs image `ghcr.io/cirruslabs/macos-tahoe-xcode:27` (manifest sha256 `71d9dc1d6c46...`; see `docs/research/inix-006-sdk-extraction.md` section 7). This replaces the earlier Xcode 26.0 stand-in. Board rule: the row floor is iOS 27.1 stable; **27.0 is the newest SDK obtainable without an Apple login** and 27.1 is not published in that image. The row is therefore done on the 27.0 SDK, not on 27.1. Provenance is third-party: trust rests on the image digest, not on an Apple signature. The evidence record has `compile`, `link` and `packaging` as `pass`; the conclusion stays `partial` for the reasons in section 7.

One input is still from Xcode 26.0: the Cirrus extraction holds the platform SDKs only, so `xtool sdk build` is given a synthetic `Xcode.app` made of copies of the 27.0 platform directories plus the `Toolchains/` directory of the Xcode 26.0 tree (clang headers, Swift runtime libraries, `swift_static`). It is recorded as input `xcode-26-toolchains-borrowed`. The Swift stdlib and framework modules the app imports come from the 27.0 SDKs.

## 2. Pinned inputs

| Input | Version | SHA-256 |
|---|---|---|
| xtool AppImage (extracted, run without FUSE) | 1.22.2 | `e3176cdf861f58b7f135c755c7bfaec92d0568ef826027b4e5e3d82b3219ddfe` |
| Swift toolchain, Ubuntu 24.04 build run on Arch | 6.4.1 (`swift-6.4.1-RELEASE`) | tarball `7d246c711407...` (full hash in the evidence record) |
| `ld64.lld` fetched by `xtool sdk build` | LLD 21.1.6 | `cb5a764c2cc5...` |
| `OpenAppleMacrosServer` fetched by `xtool sdk build` | xtool-org release | `bc804ac517a4...` |
| LLVM 23.1.3 (`llvm-objdump` for assertions only) | 23.1.3 | archive `14d2f701eb68...` |
| iPhoneOS 27.0 / iPhoneSimulator 27.0 SDK trees (Xcode 27.0 27A266a) | 27.0 | tree hashes `73e9eb2119b5...` / `96e4735d4f60...` (equal to INIX-006 `inspect`) |
| Borrowed Xcode 26.0 `Toolchains/` tree | 26.0 | `3691dcb6cf8c...` |

Swift 6.4.1 matches the requirement noted in the SDKBuilder source (Swift 6.4 or later) from the earlier Linux probes. `xtool sdk build` downloads `ld64.lld`, `dsymutil`, `llvm-lib` and `OpenAppleMacrosServer` from xtool-org GitHub releases; these are non-Apple, unauthenticated upstream inputs and are recorded as such.

## 3. What runs (`scripts/ios-xtool/run.py`)

| Step | Command | Wall time on this run |
|---|---|---|
| SDK build | `xtool sdk build <Xcode.app> <out> --arch x86_64` | 555 s |
| SDK install | `xtool sdk remove`, `xtool sdk install <darwin.xtoolsdk> --slim` | 0 s + 37 s |
| Device build | `xtool dev build --triple arm64-apple-ios` | 68 s |
| Simulator build | `xtool dev build --triple arm64-apple-ios-simulator` | 65 s |
| Negative build | same, with a source file holding a type error | 63 s (exit 1) |
| No-flag build | device build without the `-isysroot` link flag (section 4) | 62 s |
| Assertions | `verify_app.py` (6 invocations) | under 1 s each |

Times are for a host with load average about 70. Run the script under `systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M`. The app is `scripts/ios-xtool/app` (the `xtool new` SwiftUI template, bundle id `uk.co.dynacom.inix.hello`, iOS 17 deployment target), built from a clean copy for each run. Swift 6.4.1 compiled the app against the iOS 27.0 SDK Swift interfaces (SwiftUI included) with no error or warning, unlike the macOS 27 SDK interfaces in 2.INIX-008; no module-interface flag was needed.

## 4. Results

| Property | Device build | Simulator build |
|---|---|---|
| Mach-O | `ARM64`, `EXECUTE`, flags `NOUNDEFS DYLDLINK TWOLEVEL PIE`, `LC_MAIN` present | same |
| `LC_BUILD_VERSION` platform | `ios` | `iossimulator` |
| `minos` | 17.0 | 17.0 |
| `sdk` | **27.0** | **27.0** |
| Linker tool recorded in the load command | `lld` 21.1.6 | same |
| `Info.plist` | `CFBundleSupportedPlatforms` `[iPhoneOS]`, `MinimumOSVersion` 17.0, `CFBundlePackageType` `APPL`, `UIRequiredDeviceCapabilities` has `arm64` | `[iPhoneSimulator]`, otherwise same |
| Bundle contents | `Hello`, `Info.plist` | same |

**The `sdk` field.** On the stand-in run the field read 17.0 (equal to `minos`). Cause, found with `swiftc -driver-print-jobs` and `clang -###`: the Swift driver links through clang with `--sysroot <SDK>`, and clang reads `SDKSettings.json` (hence the SDK version) only for `-isysroot` or `SDKROOT`. With `--sysroot` clang emits `-platform_version ios 17.0.0 17.0.0` to `ld64.lld`; with `-isysroot <SDK>` it emits `-platform_version ios 17.0.0 27.0`. Setting `SDKROOT` in the environment of `xtool dev build` did not change the result. The fix used is a linker flag in the app package: `linkerSettings: [.unsafeFlags(["-Xclang-linker", "-isysroot", "-Xclang-linker", "<installed SDK path>"])]`, which `run.py` injects into each clean copy (the path is the installed SDK, so it is not committed in `app/Package.swift`). The same app built without the flag still records `sdk 17.0` (command `build-device-noflag`), and the assertion `LC_BUILD_VERSION sdk 27.0` rejects it. A durable fix belongs upstream in the Swift driver or in xtool (pass `-isysroot`, or `-platform_version` with the SDK version).

Host and linker flags: host `x86_64` Linux. The Swift driver links with `-target arm64-apple-ios17.0 -emit-executable -sdk <iPhoneOS27.0.sdk> -Xclang-linker -resource-dir ... -Xlinker -dead_strip -Xlinker -no_deduplicate -Xlinker -rpath -Xlinker @executable_path/Frameworks -use-ld=lld -ld-path=<xtoolsdk>/toolset/bin/ld64.lld` (read from the SwiftBuild manifest of a manual run). Object files and executables are hashed in the evidence record.

## 5. Negative tests

| Test | Expected | Observed |
|---|---|---|
| Source with `let broken: Int = "not an int"` | `xtool dev build` fails, no `.app` | exit 1, `cannot convert value of type 'String' to specified type 'Int'`, no `Hello.app` |
| Device binary asserted as `iossimulator` | assertion fails | `verify_app.py` exit 1 |
| Device binary asserted with `sdk 26.0` | assertion fails | `verify_app.py` exit 1 |
| Device binary built without the `-isysroot` flag, asserted with `sdk 27.0` | assertion fails (field is 17.0) | `verify_app.py` exit 1 |
| Simulator `Info.plist` asserted with a wrong bundle id | assertion fails | `verify_app.py` exit 1 |

## 6. Problems met

- **Host dependency**: the Ubuntu Swift 6.4.1 `swiftc` needs `libncurses.so.6`, which this Arch host does not ship. Setting `LD_LIBRARY_PATH` in the shell was not enough: SwiftPM Build spawns `swiftc` for the link step with a cleaned environment, and the link failed with `error while loading shared libraries: libncurses.so.6`. The script adds a symlink to the matching Ubuntu `libncurses.so.6` (from the `libncurses6` package already in the downloads folder) inside the toolchain's `usr/lib/swift/linux`, which is on the executables' runpath. This edits the downloaded toolchain directory.
- **SDK build mutates its input**: `xtool sdk build` adds symlinks (`XCTest.framework`, `XCTestCore.framework`, `Testing.framework`, `XCUIAutomation.framework`) inside the `System/Library/Frameworks` of every SDK it finalises (iPhoneOS, iPhoneSimulator, MacOSX), changing the SDK tree hash. A first manual attempt through symlinks did this to the extracted SDKs; the symlinks were deleted and the hashes were rechecked against `inspect.json`. The script now builds from a copy of the platform directories.
- **Global install**: `xtool sdk install` writes `~/.swiftpm/swift-sdks/darwin.artifactbundle` and ignores `HOME`; setting `HOME` to another directory did not isolate it. The manual attempt therefore replaced the Xcode 26.0 stand-in bundle with the 27.0 one. The script refuses to replace an existing install without `--replace-installed-sdk`.

## 7. Not demonstrated

The iOS 27.1 SDK (only 27.0 is available via the public image); an Xcode 27 `Toolchains/` tree (borrowed from Xcode 26.0); signing (builds are unsigned, `--sign` needs Apple Developer authentication); resource compilers (the app has no asset catalogue or storyboard); `.ipa` packaging; execution on a device or simulator; arm64e or x86_64 simulator slices; tvOS, watchOS and visionOS (rows 2.INIX-009 and 2.INIX-010). A simulator-targeted binary is not a working Linux simulator.
