# Swift Build for Darwin Swift SDKs on Linux (3.INIX-077)

See `docs/research/inix-077-swiftbuild-darwin.md`. Self-tests: `python3 -I make_developer_dir.py --self-test`, `python3 -I make_swift_sdk.py --self-test`.

- `make_developer_dir.py`: synthetic `DEVELOPER_DIR` from a Darwin Swift SDK bundle.
- `make_swift_sdk.py`: Swift SDK copy with clang resource headers.
- `make_compat_sdk.py`: overlays the INIX-090 Darwin compiler-rt and `libswiftCompatibility*.a` on a Swift SDK copy or resource directory.
- `patches/`: Swift Build and SwiftPM 6.4.1 patches (apply to the `swift-6.4.1-RELEASE` tags).
- `cell.sh`, `run_matrix.sh`, `verify_macho.py`: build cells and Mach-O assertions.
- `build_driver.sh`, `swift-build-driver.Package.resolved`: rebuild the patched SwiftPM `swift-build` driver (patches 0001 to 0013, with `PATCH_MAX=0013`; the installed binary is that build, `29f70fb9` since INIX-420, before it `cf16e49a` with `PATCH_MAX=0011`, identical at any WORK path, 2.INIX-407, `docs/research/inix-407-driver-repro.md`) from the pinned `swift-6.4.1-RELEASE` sources, twice, and compare sha256 (2.INIX-385, `docs/research/inix-385-swift-build-driver.md`). The result lives in `.data/.../toolchains/swift-build-patched/`.
- `build_swbuild.sh`, `swbuild.Package.resolved`: rebuild `swbuild` and `SWBBuildServiceBundle` the same way (patches 0001, 0002 and 0004 to 0017; two builds, compare sha256; INIX-420, `docs/research/inix-420-plist-order.md`). `patches/0013` writes property lists with sorted keys on Linux, so a Swift Build `.app` no longer depends on `SWIFT_DETERMINISTIC_HASHING`.
- `relocate_runpath.py`, `prove_relocatable.sh`: relocatable copies of the pinned `swbuild`, `SWBBuildServiceBundle` and `swift-build` in `toolchains/swift-build-relocatable` (RUNPATH `$ORIGIN/lib:$ORIGIN`, the Swift 6.4.1 runtime in `lib/`), so they run where the build host's `downloads/swift-6.4.1` path does not exist (INIX-653, `docs/research/inix-653-relocatable-runpath.md`). The originals are never changed.
- `make_evidence.py`: evidence-v1 record from the scratch logs.
- `sdk_floor.py`, `sdk_floor_run.py`, `make_sdk_floor_evidence.py`, `sdk-floor-fixture/`: per-triple `-Xclang-linker -isysroot` toolsets so `LC_BUILD_VERSION` records the SDK version (3.INIX-079; `docs/research/inix-079-sdk-field.md`). `make_swift_sdk.py` applies them by default; `--no-sdk-floor` is for negative tests.

## Tool stand-ins (3.INIX-078)

See `docs/research/inix-078-tool-standins.md`. `standins/` holds real Linux `actool` (viraptor/actool), `xcstringstool` (`scripts/l10n`), `ibtool` (`scripts/ib/xib2nib.py`) and `codesign` (rcodesign, ad hoc only). `make_developer_dir.py --standins --viraptor BIN [--rcodesign BIN]` installs them under `DEVELOPER_DIR/usr/bin`. Self-test: `python3 -I standins/selftest.py` (set `INIX_VIRAPTOR_ACTOOL` to include the compiler tests). `standins/e2e.sh` builds `examples/swiftpm-resources` and asserts the bundle; `make_evidence_078.py` writes the evidence record.

## CodeSign through the stand-in (3.INIX-121)

See `docs/research/inix-121-codesign.md`. `make_developer_dir.py --standins` sets `CODESIGN` (the build setting Swift Build's CodeSign task reads) to `DEVELOPER_DIR/usr/bin/codesign` in each platform's `Info.plist`, and installs a `derq` stand-in. `patches/0005` lets the DER entitlements step find it. `standins/app_pif.py` writes a PIF app target and build parameters for `swbuild build`; `standins/e2e_sign.sh` builds it for iOS device and simulator and `standins/e2e_sign_assert.py` checks the ad hoc signature with `scripts/signing/adhoc.py`. Evidence: `make_evidence_121.py`.

## swift-stdlib-tool on Linux (3.INIX-150)

See `docs/research/inix-150-stdlib-tool.md`. `patches/0006` lets Swift Build read Mach-O load commands without Darwin APIs (the `CopySwiftLibs` scan), `patches/0007` finds `bitcode_strip` on the executable search path, and `standins/bitcode_strip.py` (via `llvm-bitcode-strip -r` when a file carries bitcode) provides it. No app cell sets `DONT_RUN_SWIFT_STDLIB_TOOL` any more; `standins/e2e_sign.sh` has a `bd` cell that embeds `libswift_Concurrency.dylib`, checked by `standins/e2e_stdlib_assert.py`.

## Mach-O strip for PbxCp (3.INIX-655)

See `docs/research/inix-655-macho-strip.md`. `standins/strip.py` (`DEVELOPER_DIR/usr/bin/strip`) is the `strip [-D] -S [-no_atom_info]` that PbxCp runs for `PBXCP_STRIP_UNSIGNED_BINARIES` (default YES). It is byte-equal to Xcode 26.0 and 27.0's strip on 32 measured pairs, and it rebuilds the linker signature. Anything it does not cover is refused.

## Embedded framework and app extension (3.INIX-190)

See `docs/research/inix-190-embed.md`. `standins/embed_pif.py` writes a PIF with an app, an embedded Swift framework and an app extension (fixture: `examples/swiftbuild-embed`); `standins/e2e_embed.sh` builds five cells and `standins/e2e_embed_assert.py` checks the `CopySwiftLibs` scan, the single copy of the back-deployed library, the signing order and the ad hoc seal. `make_developer_dir.py --standins` also installs an `embeddedBinaryValidationUtility` stand-in, which Swift Build runs for every embedded app extension.

`patches/0011` (a swiftc link also passes `-Xclang-linker -isysroot <SDK>`, so `LC_BUILD_VERSION` records the SDK version at any deployment target, 3.INIX-397, `docs/research/inix-397-sdk-field.md`; `sdk_field_oracle.py`), `patches/0009` (swiftc link drops clang's `-fapplication-extension`) and `patches/0010` (`CopyTool` finds `bitcode_strip` on the executable search path) removed the three workaround settings from `embed_pif.py` (3.INIX-227, `docs/research/inix-227-swb-extensions.md`).

## Metal through Wine (4.INIX-169)

(4.INIX-199: `--xcode-sdks` on `make_swift_sdk.py` and `make_developer_dir.py` adds tvOS and visionOS, see `docs/research/inix-199-tvos-visionos-sdk.md`; `e2e_metal.sh` runs from `INIX_METAL_CACHE` alone.)

See `docs/research/inix-169-metal-pipeline.md`. `make_developer_dir.py --standins` also installs `metal` and `metallib` launchers (`standins/metal.py`, `metallib.py` over `scripts/metal-wine/standin.py`) that run Apple's `metal.exe` and `metallib.exe` under offline Wine; `--wine`, `--metal-installer`, `--metal-cache` and `--p7zip` are baked into them. Swift Build then compiles `.metal` sources of an app target or a SwiftPM package into `default.metallib`. `standins/metal_pif.py` writes a PIF app target with Metal files; `standins/e2e_metal.sh` builds `examples/metal-pipeline` for iOS, iOS simulator and macOS, through SwiftPM and with the direct harness entry (`scripts/metal-wine/pipeline.py`), and runs the negatives. Evidence: `scripts/metal-wine/make_evidence_169.py`.

## Project to PIF (3.INIX-151)

See `docs/research/inix-151-spm-sign.md`. `scripts/xcodeproj-ingest/to_pif.py` turns an `.xcodeproj` application target into the PIF and build parameters `swbuild build` takes, so no PIF is written by hand; `scripts/xcodeproj-ingest/e2e_pif.sh` builds `examples/xcodeproj-ios-app` for device and simulator and runs the signing assertions.

## macOS lab through swbuild (3.INIX-189)

See `docs/research/inix-189-maclab-swbuild.md`. `scripts/macos-lab/swbuild_pif.py` writes a six-target PIF for `examples/macos-lab`, `scripts/macos-lab/swbuild_sign.py` builds it with `swbuild`, reads the CodeSign task order and arguments from the log and asserts the `print-signature-info` properties. `patches/0008` and the `standins/lsregister.py` and `standins/embeddedBinaryValidationUtility.py` stand-ins let a macOS app and its embedded login item build.

## Mach-O fixtures through the CopySwiftLibs scan (3.INIX-229)

See `docs/research/inix-229-macho-fixtures.md`. `standins/macho_fixtures.py` builds dylibs with the pinned LLVM tools and, for armv7, i386, ppc and ppc64 (3.INIX-356), the cctools-port `as`/`ld` (`--cctools PREFIX`) (thin, `arm64_32`, armv7, i386, fat, fat64, hidden arm64 fat entry, big-endian, `llvm-objcopy`-edited, no Swift, ABI mismatch); `standins/e2e_macho.sh` embeds each in the Frameworks folder of `examples/swiftbuild-macho` (`app_pif.py --embed`), builds it with `swbuild build` and `standins/e2e_macho_assert.py` checks which Swift libraries `CopySwiftLibs` copied. Self-test: `python3 -I standins/macho_fixtures.py --self-test` (offline cell).

## Package to PIF (3.INIX-219)

See `docs/research/inix-219-package-app.md`. `standins/package_pif.py` reads a Swift package with `swift package dump-package` and writes the application PIF (executable product as `.app`, `.process` resources in the resources phase, `Bundle.module` as `Bundle.main`) and the build parameters `swbuild build` takes; `standins/e2e_package.sh` builds `examples/swiftpm-resources` for device and simulator and runs the signing assertions. Self-test: `python3 -I standins/package_pif.py --self-test`.

## DT keys in Info.plist (3.INIX-388)

See `docs/research/inix-388-dt-keys.md`. `make_developer_dir.py` writes the SDK's `CanonicalName` and build into each platform's `AdditionalInfo` (`DTSDKName`, `DTSDKBuild`, `DTPlatformBuild`) and, with `--xcode-version-plist`, `DTXcode` and `DTXcodeBuild`; every `e2e_*.sh` that builds with `swbuild` passes `$XCODE_VERSION_PLIST`. `standins/dt_assert.py` compares the keys of the built Info.plist with the Xcode 26.0 oracle `examples/xcode-dt-oracle`, and `e2e_sign_assert.py`, `e2e_embed_assert.py` and `e2e_macho_assert.py` call it. Self-test: `python3 -I standins/dt_assert.py --self-test`.

## WatchKit stub copy (3.INIX-553)

`patches/0017` (4.INIX-574) maps the Unicode text encoding names Swift Build declares (`utf-8`, `utf-16`, `utf-16be`, `utf-16le`, `utf-32`, `utf-32be`, `utf-32le`, case-insensitive) to `String.Encoding` on Linux, where CoreFoundation's IANA lookup is missing. Before it `builtin-copyStrings` failed with `failed to encode .strings file as UTF-16` for every `.strings` file (`STRINGS_FILE_OUTPUT_ENCODING` defaults to UTF-16 on macOS). The output equals Xcode 26 and 27 byte for byte on `examples/strings-fixtures` (`scripts/xcodeproj-ingest/strings574.py`, `docs/research/inix-574-corpus-blockers.md`).

`patches/0014` gives the portable Mach-O reader of 0006 the slice architecture (`cputype`, `cpusubtype`) and `LC_BUILD_VERSION` / `LC_VERSION_MIN_*`, so Swift Build on Linux can plan `CopyAndPreserveArchs` of the WatchKit stub. `standins/lipo.py` does `-extract`, `-info` and `-archs` in cctools order and refuses the rest. The fixture is `examples/xcodeproj-watch`, built and compared by `scripts/xcodeproj-ingest/watch553.py`. See `docs/research/inix-553-watchkit-stub.md`.

## watchOS follow-ups (3.INIX-567)

`patches/0015` gives the synthesized SDK of an Apple Swift SDK the `SupportedTargets.<platform>.DeviceFamilies` of its `SDKSettings.plist`, so device builds write `UIDeviceFamily` as Xcode does: equal to Xcode 26 and 27 on all nine SDKs, with the default `TARGETED_DEVICE_FAMILY` and with `1,2,3,4,6,7`. `scripts/xcodeproj-ingest/to_pif.py` refuses an ad hoc watchOS device build with Xcode's message. `standins/lipo.py -extract` writes cctools create_fat order: by alignment, then arm64 last. The actool stand-in writes no car for the image-free watchOS template catalogues, and their symbol files are byte-equal. The fixtures are `examples/xcodeproj-devfam`, `examples/xcodeproj-watch-assets` and `examples/xcodeproj-watch-ib`, built and compared by `scripts/xcodeproj-ingest/watch567.py`. See `docs/research/inix-567-watch-followups.md`.

## Simulator and device signing (3.INIX-609)

See `docs/research/inix-609-sim-device-signing.md`. `patches/0018` makes the console provisioning delegate sign an ad hoc simulator product as Xcode 26 and 27 do: no `get-task-allow` and no signed entitlements, so no `.xcent` and no `--entitlements` unless `CODE_SIGN_ENTITLEMENTS` is set (then an empty `.xcent`, which Apple's `codesign` keeps for an executable and drops for a dylib; `standins/codesign.py` does the same). The simulated entitlements name `FAKETEAMID.<bundle id>`, or the team ID with `DEVELOPMENT_TEAM`, and `$(AppIdentifierPrefix)` is that prefix and a dot. `patches/0019` (on 0012) reads `INIX_PROVISIONING_DIR/<bundle id>/inputs.json` when present, so each target of a multi-target device build gets its own profile, and signs a framework with the identity alone. `standins/embeddedBinaryValidationUtility.py` accepts a certificate SHA-1 and checks that the embedded binary's CMS holds it.

CI (3.INIX-846): `scripts/ci/swbuild-inputs.sh` builds swbuild with 0018 and 0019 (and 0021) over the pinned swift-build-relocatable, whose lock build (8d48bb7a) has neither. `scripts/xcodeproj-ingest/selftest_simsign846.py` checks the patch list (offline) and the simulated entitlements of a MultiApp simulator build (consumer-setup).
