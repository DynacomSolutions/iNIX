# 3.INIX-397: LC_BUILD_VERSION sdk field on the Swift Build route

Result: fixed at the source. Swift Build (`swbuild`, and the SwiftPM `swift-build` driver) now records the SDK version in the `sdk` field of `LC_BUILD_VERSION` at any deployment target, on macOS, iOS, iOS simulator, tvOS and visionOS. Patch: `scripts/swiftbuild/patches/0011-SWBUniversalPlatform-pass-isysroot-to-the-clang-behi.patch`.

## 1. Cause

10.INIX-259 built the macOS lab at deployment 26.0 against the 27.0 SDK and got `minos 26.0 sdk 26.0`. The sdk value is not read from Swift Build's SDK model:

- Swift Build links through `swiftc` (`LINKER_DRIVER = swiftc`). The link line has `-target arm64-apple-macos26.0 -sdk <SDK>` and no `-platform_version`; `-platform_version <os> <minos> <sdk>` is built by clang for `ld64.lld`. Only `PrelinkedObjectLink.swift` (`-r` links) writes it from `sdk.version`.
- swift-driver turns `-sdk` into `clang --sysroot <SDK>`. Clang reads `SDKSettings.json` only for `-isysroot`, so with `--sysroot` it repeats minos as the sdk value. This is the 3.INIX-079 finding, which fixed SwiftPM through the Swift SDK toolsets (`sdk_floor.py`) but not Swift Build builds of a PIF: the macOS lab bundle has no such toolset.
- Not the cause: `make_developer_dir.py` (it only edits `Info.plist` DT keys and adds platforms); the Swift SDK bundle (its SDK is 27.0, `SDKSettings.json` `Version` 27.0).
- Every Apple platform is affected on the PIF route: the 26.0 builds in section 3 show the wrong value on iOS, the iOS simulator, tvOS and visionOS too. Why 10.INIX-259 saw 27.0 on iOS, tvOS and visionOS was not traced; those labs build with their own `swiftc` and `clang` command lines, not the PIF route.

## 2. Fix

`Ld.xcspec` gets a `SWIFTC_ISYSROOT_LINKER_INPUT` option next to `SWIFTC_SDKROOT_LINKER_INPUT`, under the same condition (`LINKER_DRIVER == swiftc` and `SWIFTC_PASS_SDKROOT == YES`). It adds `-Xclang-linker -isysroot -Xclang-linker $(SDKROOT)` to the swiftc link. The condition covers every Apple platform and leaves the generic Unix, Android and Windows platforms (`SWIFTC_PASS_SDKROOT = NO`) alone. A bundle that already carries the 3.INIX-079 toolset flag gets the option twice, which clang accepts.

The spec is a resource read at run time. The shared toolchain `.data/DynacomSolutions/iNIX/toolchains/swift-build-patched/` has the patched `Ld.xcspec` in `SwiftBuild_SWBUniversalPlatform.{bundle,resources}` (SHA256SUMS and README updated); `swbuild` and `swift-build` need no rebuild. `build_driver.sh` applies patch 0011 to a fresh build.

## 3. Proof

Matrix: `examples/metal-pipeline/main.swift` (no shaders) as a PIF app target at deployment 26.0, one build per platform, against a Swift SDK copy made with `make_swift_sdk.py --no-sdk-floor`, so the 3.INIX-079 toolsets cannot help. Cell values are `platform sdk minos` from `llvm-objdump --macho --private-headers`:

| platform | shipped toolchain (before) | patched (after) |
|---|---|---|
| ios | ios 26.0 26.0 | ios 27.0 26.0 |
| iOS simulator | iossimulator 26.0 26.0 | iossimulator 27.0 26.0 |
| macOS | macos 26.0 26.0 | macos 27.0 26.0 |
| tvOS | tvos 26.0 26.0 | tvos 27.0 26.0 |
| visionOS | xros 26.0 26.0 | xros 27.0 26.0 |

The macOS lab (`scripts/macos-lab/run.py`, `INIX_DEPLOYMENT_TARGET=26.0`) now passes with sdk 27.0 asserted in `run.py` (`SDKF = SDKV`: the 028 gate floor, the app and the signed-app assertions, the mutants) and in `swbuild_sign.py`, both universal slices and all five nested products: "ALL OK".

## 4. Xcode oracle

`docs/research/artifacts/inix-397/xcode-oracle.json` holds the `LC_BUILD_VERSION` records of Xcode 26.0 builds (run 39164991935 of `xcode-bundles-oracle.yml`): macOS, tvOS, visionOS, iOS and watchOS, device and simulator. Every record has `sdk 26.0`, the Xcode SDK version, with minos 17.0, 10.0 or 1.0. So Xcode writes the SDK version, never the deployment target, and a build at 27.0 against the 27.0 SDK writes `sdk 27.0`. `scripts/swiftbuild/sdk_field_oracle.py --self-test` (runner cell `swiftbuild-sdk_field_oracle-selftest`) asserts the oracle and the rule that a built record passes only with the SDK version.

macOS: `xcode-dt-macos-oracle.yml` (run 39718176908, Xcode 26.0, `--ref inix-397`) builds `MacProbe` at `MACOSX_DEPLOYMENT_TARGET` 14.0 and prints `otool -l`: both slices, Release and Debug, record `platform 1 minos 14.0 sdk 26.0`. Same rule as the other platforms.
