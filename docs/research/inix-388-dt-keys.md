# INIX-388: DTSDKName and the other DT keys of swbuild-built bundles

Task: 3.INIX-388. Date 2026-10-22. x86-64 Linux build, Apple's `codesign` on `mac-vm-apple`. Follows 3.INIX-151 and 3.INIX-219.

## 1. Root cause

Swift Build copies the `AdditionalInfo` dictionary of the platform `Info.plist` into the app's `Info.plist`, expanding build settings. Two things differ from Xcode when the SDK is a Swift SDK (`swift-sdk.json`) and the Developer directory is the stand-in:

- `DTSDKName` is `$(SDK_NAME)`, which is the SDK's canonical name. `SDKRegistry.synthesizedSDK` registers a Swift SDK with `CanonicalName` = the manifest path (`swiftSDK.manifestPath.str`), and `RunDestinationInfo.sdk` returns the same path. So the bundle got `/…/darwin.artifactbundle/swift-sdk.json`. `SDKSettings.json` of the Apple SDK was never read, and its `CanonicalName` (`iphoneos27.0`) is right. The PIF and `params.json` are not involved (`SDKROOT = iphoneos` selects the platform only).
- `DTXcode` and `DTXcodeBuild` come from `Core.xcodeVersion`, which is the placeholder 99.99.99 / `99T999` when there is no `Xcode.app/Contents/version.plist` (`DTXcode` 10989). `DTPlatformBuild` was empty because the platform has no `version.plist`. `DTSDKBuild` was already right (`SystemVersion.plist` of the SDK).

## 2. Fix, once at the source

`scripts/swiftbuild/make_developer_dir.py` writes the platform `Info.plist` of the stand-in Developer directory anyway. `dt_keys()` now sets, for keys the platform already declares: `DTSDKName` = `CanonicalName` of the platform's versioned SDK, `DTSDKBuild` and `DTPlatformBuild` = the SDK `ProductBuildVersion`, and with `--xcode-version-plist FILE` (a real Xcode `version.plist`; the Xcode 27.0 one of the Cirrus image is on disk) `DTXcode` (`2700`) and `DTXcodeBuild` (`27A266a`). No Swift Build patch was needed. `DTPlatformBuild` uses the SDK build (Xcode 26.0 writes the same value for both on iOS); a platform build number is not on disk.

Callers of `make_developer_dir.py` checked: `e2e_package.sh`, `e2e_embed.sh`, `e2e_macho.sh`, `e2e_sign.sh`, `scripts/xcodeproj-ingest/e2e_pif.sh` and `scripts/macos-lab/swbuild_sign.py` now pass the version plist. `e2e_metal.sh`, `scripts/macro-plugin-load`, `scripts/offline-rebuild`, `sdk_floor_run.py` and `scripts/metal-wine/pipeline.py` do not (they build no bundle that is compared, or use `--stubs`); `e2e_metal.sh` would still write the placeholders and was not rerun.

## 3. Assertions

`examples/xcode-dt-oracle/xcode-26.0-dt-keys.json` holds the DT keys of the Xcode 26.0 (17A324) Release `ExtensionHost.app` for iphoneos and iphonesimulator, from `xcode-bundles-oracle.yml` run 39164991935 (3.INIX-247). `standins/dt_assert.py` checks a built Info.plist against it: `DTPlatformName`, `DTCompiler` exact; `DTSDKName` = `DTPlatformName` + `DTPlatformVersion`; `DTSDKBuild` = `DTPlatformBuild`; all build keys of build-number shape and not `99T999`; `DTXcode` four digits and not 10989; with the version plist `DTXcode` and `DTXcodeBuild` equal to it. Our SDK is 27.0 and Xcode's oracle is 26.0, so values are compared by rule. The existing asserters `e2e_sign_assert.py` (package, project, sign cells), `e2e_embed_assert.py` (app and extension) and `e2e_macho_assert.py` call it. Self-test `dt_assert.py --self-test` is manifest cell `swiftbuild-dt-assert-selftest`; `make_developer_dir.py --self-test` covers the generator.

## 4. Results

| Check | Result |
|---|---|
| `make_developer_dir.py --self-test`, `dt_assert.py --self-test`, `scripts/runner/selftest.py`, `swbuild_sign.py --self-test` | ok |
| `e2e_package.sh` (device, simulator) | build rc 0, resources, stdlib and assertions ok; Info.plist `iphoneos27.0` / `iphonesimulator27.0`, `DTXcode` 2700, `DTXcodeBuild` 27A266a, `DTSDKBuild` 24A430 |
| `e2e_sign.sh`, `e2e_embed.sh` (five cells), `e2e_macho.sh` (11 cells, `abimismatch` refused as designed), `e2e_pif.sh` (3.INIX-151) | all assertions ok, including the new DT check |
| `swbuild_sign.py` (macOS lab) | `build_ok` true, no problems; `DTSDKName` macosx27.0, `DTXcode` 2700, `DTXcodeBuild` 27A266a, `DTPlatformBuild` 26A425 (was empty) |

Evidence refreshed with its generator (the build): `docs/research/artifacts/inix-219-ResApp-iphoneos.zip` and `-iphonesimulator.zip` (from `e2e_package.sh`) and `inix-357-MacLab.app.zip` (from `swbuild_sign.py`), because the old bundles carried the wrong keys and Info.plist is sealed by the signature. Apple's `codesign` on the new bundles: see section 5.

## 5. Apple's codesign on the rebuilt bundles

`codesign-verify.yml` on `mac-vm-apple` (macOS 26.0, Xcode 26.0), branch `inix-388`, both conclusion success:

- scope `package-inix-219`, run 39692327265: both `ResApp.app` bundles `valid on disk` and `satisfies its Designated Requirement`, `Signature=adhoc`; `plutil -p` shows `DTSDKName` `iphoneos27.0` / `iphonesimulator27.0`, `DTSDKBuild` and `DTPlatformBuild` `24A430`, `DTXcode` `2700`, `DTXcodeBuild` `27A266a`.
- scope `lab-inix-357`, run 39692358981: `MacLab.app` and `LabPlugIn.bundle` `valid on disk`, `satisfies its Designated Requirement`.

## 6. App Store Connect validation: not run

A validate without upload needs either `altool --validate-app` / `xcrun altool` on a Mac with a distribution-signed archive of an app record, or a build upload through the API (`buildUploads`), which is an upload. The ad hoc signed bundles here have no distribution identity or provisioning profile (8.INIX-220), so Apple would reject them for signing before it looked at `DT*`. The ASC key in `~/.secrets` is read-only for the API and exposes no validation endpoint that takes a bundle. Not run. The owner-run upload path of 8.INIX-273 (`scripts/asc-upload`, signed with a real identity) is where Apple's check on `DTSDKName`, `DTPlatformName`, `DTPlatformVersion`, `DTSDKBuild`, `DTXcode*` will happen; its `build_artefacts.py` already sets those keys from the pinned SDK.

## 7. Limits

- The oracle is Xcode 26.0 iOS only. tvOS, visionOS, watchOS and macOS bundles are not asserted against an Xcode oracle (the workflow output has tvOS, visionOS and watchOS; they were not extracted). The macOS lab was checked by hand, not by `dt_assert.py`.
- `DTXcode` 2700 and `DTXcodeBuild` 27A266a come from the Xcode 27.0 `version.plist`; no Xcode 27 built a bundle to compare.
- `e2e_metal.sh` was not rerun.

## 3.INIX-390: other platforms and the Metal e2e

- `e2e_metal.sh` now passes `--xcode-version-plist` and runs `dt_assert.py` on every MetalApp.app (ios, sim, mac, tv, vision): all five `dt keys ok`.
- `examples/xcode-dt-oracle/xcode-26.0-dt-keys.json` (renamed from `-ios-`) holds iOS, tvOS, visionOS and watchOS from run 39164991935 and macOS from `xcode-dt-macos-oracle.yml` run 39699813026 (Xcode 26.0 17A324, `macosx26.0`, SDK and platform build 25A352).
- `swbuild_sign.py` runs `dt_assert.py` on the macOS lab app: `dt keys ok`, `build_ok` true, no problems.
- Rerun: `e2e_package.sh`, `e2e_sign.sh`, `e2e_macho.sh` and `e2e_pif.sh` pass. `e2e_embed.sh` could not build in this session: every cell fails at the extension link with `error: unknown argument: '-fapplication-extension'` (the link is run by the host `swiftc`, which does not know the clang flag; cause not investigated, the change touches nothing on that path). The DT check of the embed cells was not exercised in this rerun.
- The SwiftPM legs of `e2e_metal.sh` skip until 2.INIX-385.

## 3.INIX-438: the `-fapplication-extension` link failure of `e2e_embed.sh`

Cause: no layer passes the flag wrongly. Patch 0009 (`LdLinkerSpec` drops the clang-only `-fapplication-extension` from a swiftc link) already fixes it, and the swbuild pinned in `toolchains/swift-build-patched` carries it. The 3.INIX-390 run used `SWBUILD=scratch/inix-221-222/swb-build/.../swbuild`, a stale build of 21 October without patch 0009, so Swift Build wrote the spec's `-fapplication-extension` into the `swiftc` link. The host `swiftc`, the Swift SDK bundle and the standins were not involved. Xcode's split (`-application-extension` to swiftc, `-fapplication-extension` to clang only) is what patch 0009 reproduces.

Fix: none in the code. Use `SWBUILD=<.data>/toolchains/swift-build-patched/swbuild`. Second finding: the default Swift SDK bundle in `~/.swiftpm/swift-sdks/darwin.artifactbundle` (reinstalled 23 October) has no `Toolchains/XcodeDefault.xctoolchain/usr/lib/swift-5.0`, `swift-5.5` or `swift-6.2` folders, so `CopySwiftLibs` finds no back-deployment `libswift_Concurrency.dylib` and the `fw`, `ext`, `all` and `sim` cells fail with `Swift libraries in the app: []`. `~/.swiftpm/swift-sdks/darwin.pre-clang-headers` still has them, but as a whole it breaks the simulator cell (`module '_c_standard_library_obsolete' requires feature 'found_incompatible_headers__check_search_paths'`). The cells pass with a `BUNDLE` whose `Developer/Platforms` and `usr/lib` entries link to the default bundle and whose three `swift-5.x`/`swift-6.2` folders link to `darwin.pre-clang-headers`.

Result: all five cells (`none`, `fw`, `ext`, `all`, `sim`) print `assertions ok` with the pinned swbuild and that bundle. The old swbuild fails the `ext` cell with the original `unknown argument: '-fapplication-extension'`.
