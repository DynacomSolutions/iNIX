# INIX-009: tvOS SDK and target support on Linux

Date: 2026-10-17. Evidence: `docs/research/evidence/inix-009-evidence.json` (valid against `schemas/evidence-v1.schema.json`). Harness: `scripts/tvos/run.py`, sources in `scripts/tvos/src/`, assertions by `scripts/ios-xtool/verify_app.py` (parametrised, not duplicated).

## Result

Linked on x86-64 Linux, never executed, unsigned. SDKs: Xcode 27.0 (27A266a) AppleTVOS and AppleTVSimulator from the third-party public Cirrus image (see `inix-006-sdk-extraction.md`); Xcode 27.1 is not available there. Tools: clang and ld64.lld 23.1.3, Swift 6.4.1.

| Target | Triple used | C | Objective-C (UIKit) | Swift (UIKit) | .app (ObjC, Swift) |
|---|---|---|---|---|---|
| tvOS device arm64 | `arm64-apple-tvos17.0` | pass | pass | pass | pass |
| tvOS simulator arm64 | `arm64-apple-tvos17.0-simulator` | pass | pass | pass | pass |
| tvOS simulator x86_64 | `x86_64-apple-tvos17.0-simulator` | pass | pass | pass | pass |

Asserted per cell: Mach-O arch (ARM64 / X86_64), EXECUTE, LC_MAIN, LC_BUILD_VERSION platform `tvos` (device) or `tvossimulator`, minos 17.0, sdk 27.0, linked dylibs (libSystem; UIKit.framework, Foundation.framework, libobjc for ObjC; libswiftCore for Swift). Apps also assert Info.plist `UIDeviceFamily` [3], `CFBundleSupportedPlatforms` [AppleTVOS | AppleTVSimulator], `MinimumOSVersion`, `CFBundleIdentifier`, `CFBundlePackageType` APPL, `UIRequiredDeviceCapabilities`.

SDK facts (SDKSettings.json): AppleTVOS archs `arm64e, arm64`, BuildVersionPlatformID 3, DefaultDeploymentTarget 27.0, RecommendedDeploymentTarget 17.0, DeviceFamily 3. AppleTVSimulator archs `arm64, x86_64`, platform id 8, environment `simulator`. arm64e was not built.

## Triples and flags

- clang: `-target <arch>-apple-tvos<min>[-simulator] -isysroot <SDK>`; link with `--ld-path=ld64.lld -mlinker-version=1000`. The `-isysroot` also makes LC_BUILD_VERSION sdk read 27.0 (the INIX-007 finding holds for clang; swiftc needs the same via `-Xclang-linker -isysroot`).
- swiftc: `-target <same triple> -sdk <SDK> -parse-as-library` with the minimal resource directory from INIX-008 (Linux `lib/swift` without CoreFoundation, dispatch, os, Block shims); link `-L<SDK>/usr/lib/swift`.

## Negative tests (all pass)

- tvOS object linked against the iPhoneOS SDK: ld64.lld "UIKit.tbd ... is incompatible with arm64 (tvOS17.0.0)".
- Device object linked against the AppleTVSimulator SDK: fails.
- `UIDevice.batteryLevel` (API_UNAVAILABLE(tvos)): ObjC "not available on tvOS", Swift "unavailable in tvOS".
- Assertions reject platform `tvossimulator` on a device binary, sdk 26.0, and UIDeviceFamily 1.

Finding (not a negative): compiling a tvOS target against the iPhoneOS SDK is accepted by clang (only a `-Wincompatible-sysroot` warning); the wrong SDK is caught at link time only.

## Upstream changes required (xtool 1.22.2 / SwiftPM)

- `xtool sdk build` copies only the iPhoneOS, iPhoneSimulator and MacOSX platforms. Given a synthetic Xcode.app holding all five platforms, the output `Developer/Platforms` held no AppleTV platform. It also fails if `MacOSX.platform/Info.plist` is absent. A second, fuller run exited 1 and its error text was not captured, so completeness of that run is unverified. Needed: add AppleTVOS and AppleTVSimulator to the platform list.
- `xtool dev build` is documented as building an iOS app and takes `--triple` (default `arm64-apple-ios`). Not tried with a tvOS triple because that needs `xtool sdk install` (global write, forbidden here). Needed: tvOS-aware Info.plist (UIDeviceFamily 3, AppleTVOS supported platform), the tvOS SDK sysroot, and the `-isysroot` link flag for the sdk field. The xtool binary has tvOS App Store Connect profile types only (TVOS_APP_*), no tvOS build path.
- SwiftPM: not exercised; a `.tvOS` platform and a `*-apple-tvos*` triple need the SDK layout above in the Swift SDK bundle. Unverified.
- The Epic 12 probes (`scripts/app-probes`) used `arm64-apple-tvos17.0` triples; those still apply.

## Not demonstrated

Execution, signing, asset catalogues and the App Icon & Top Shelf image stacks, xtool/SwiftPM tvOS build, arm64e, Xcode 27.1, the Xcode 27 toolchain (Swift is the Linux 6.4.1 toolchain).
