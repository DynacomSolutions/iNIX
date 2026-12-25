# 4.INIX-199: tvOS and visionOS in the Swift SDK bundle

Date 2026-10-22. Linux x86-64 only; nothing ran on a device or simulator. Builds are metallib container checks, so runtime stays `unverified`.

The xtool Darwin bundle of 3.INIX-077 has MacOSX, iPhoneOS and iPhoneSimulator only. The Xcode 27.0 SDK extraction (Cirrus image) also holds AppleTVOS, AppleTVSimulator, XROS and XRSimulator, and the bundle's Swift resources already carry `appletvos` and `xros`.

- `make_swift_sdk.py --xcode-sdks DIR` adds `arm64-apple-tvos[-simulator]` and `arm64-apple-xros[-simulator]` to the copy. Each reuses the toolset and Swift resources of the matching iOS triple; the SDK Developer folders are linked under `extra-platforms/`. The original bundle is never written.
- `make_developer_dir.py --xcode-sdks DIR` adds the four platforms to `DEVELOPER_DIR/Platforms`, with the xtool defaults their `Info.plist` lacks (`ALTERNATE_LINKER=lld`, `SWIFT_RESOURCE_DIR`, `CLANG_RESOURCE_DIR`), `CODESIGN` and, for simulators, ad hoc signing allowed.
- `metal_pif.py` knows `tvos` and `visionos`; `e2e_metal.sh` builds both with `swbuild` (cells `tv`, `vision`) next to iOS, iOS simulator and macOS.
- `e2e_metal.sh` no longer needs `INIX_METAL_INSTALLER`: `INIX_METAL_CACHE` with the verified unpack (3.INIX-384) is enough. The SwiftPM legs are skipped with a printed notice when `SWIFT_BUILD_BIN` is unset.

Result (`e2e_metal.sh`, installer unset, cache `toolchains/metal-wine-cache`): the `tv` build gives `default.metallib` with OS byte 0x83, AIR triple `air64_v26-apple-tvos17.0.0`; the `vision` build gives OS byte 0x8b, `air64_v28-apple-xros26.0.0`; both ran `CompileMetalFile` and `MetalLink`, all 10 Wine runs were offline, and the four negatives and five direct-route cells pass.

Not run: the SwiftPM legs (the patched `swift-build` binary is no longer on the host); simulator-platform Metal cells (`pipeline_assert.py` has no tvOS or visionOS simulator byte).
