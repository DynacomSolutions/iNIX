# INIX-550: closing the INIX-538 gaps in corpus settings

Task: 4.INIX-550, follow-up of 4.INIX-538 (`inix-538-settings-rules.md`, PR #549). Date 2026-10-30. The Mac is an oracle only. Every rule below runs in `ingest.py` on Linux with no macOS present. No new Mac runs: the oracle is the INIX-538 captures, run 40879092557 (Xcode 26.0, 17A324, `mac-vm-apple`) and run 40879111237 (Xcode 27.0, 27A266a, `apple-xcode27`).

## 1. Gaps left (refusals with a stated reason)

The gate is met: 0 settings differ on Xcode 26 and on Xcode 27 in every compared cell. Built-in settings that are not modelled are refused, each for one of these reasons (`REFUSED` in `scripts/xcodeproj-ingest/builtins_compare.py`). Counts are over the 20 built-in cells of section 5.

| Settings | Xcode 26 | Xcode 27 | Reason |
|---|---|---|---|
| `PACKAGE_TYPE` | 20 | 20 | Set by Xcode's own (closed) build system. No swift-build spec or code at 495f7280 names it. |
| `LINK_FILE_LIST_*`, `LM_AUX_CONST_METADATA_LIST_PATH_*`, `SWIFT_RESPONSE_FILE_PATH_*` | 96 | 90 | Per-variant, per-architecture tool files that `-showBuildSettings` lists. swift-build's script environment leaves them as a FIXME (`SWBCore/ShellScript.swift:170-175`). |
| `DRIVERKIT_DEPLOYMENT_TARGET` | 20 | 20 | Xcode shows the DriverKit SDK's default on every platform. swift-build gives it to DriverKit builds only and drops other platforms' deployment targets from the script environment (`SWBCore/ShellScript.swift:202-208`). |
| `SUPPORTED_PLATFORMS` (Mac Catalyst) | 2 | 2 | swift-build appends `macosx` to the macOS platform's `SUPPORTED_PLATFORMS` (`Settings.swift:1520-1527`), which gives `macosx macosx`. xcodebuild shows `macosx` once. ingest keeps swift-build's value. |
| `AVAILABLE_PLATFORMS`, `SWIFT_EMIT_CONST_VALUE_PROTOCOLS`, `VALID_ARCHS` (`arm64e.x1`), `ARCH_COHORT_*`, `EFFECTIVE_SWIFT_VERSION`, `ENABLE_HARDWARE_CHECKED_POINTER_ARITHMETIC_SLICE`, `ONLY_ARCH`, `SCANNING_PCM_KEEP_CACHE_DIRECTORY`, `SKIP_COPYING_TEST_FRAMEWORKS`, `__ARCHS__` | 0 | 176 | Xcode 27's build service is newer than swift-build 495f7280, the pinned source. The setting or its value is not in that source. These match on Xcode 26. |
| `INFOPLIST_OUTPUT_FORMAT`, `PLIST_FILE_OUTPUT_FORMAT`, `STRINGS_FILE_OUTPUT_ENCODING`, `GCC_OBJC_LEGACY_DISPATCH`, `COMPRESS_PNG_FILES`, `STRIP_PNG_TEXT`, `CODE_SIGN_CONTEXT_CLASS`, `OBJC_ABI_VERSION`, `TARGETED_DEVICE_FAMILY` | 0 | 96 | They come from the platform's `Info.plist` `DefaultProperties`. Xcode 27's platform `Info.plist` is not on Linux: the cirrus copy under `downloads/xcode-27-cirrus/sdks` is xtool's, not Apple's. Xcode 26's own is read with `--platform-data`, and these match there. |
| **Total refused** | **138** | **404** | |

Other limits, impossible as asked or not in scope:
- Host inputs are not compared: 1852 on Xcode 26, 1854 on Xcode 27. They are `swb_builtins.HOST_INPUTS` (user, home, paths of the Mac, its Xcode or its derived data) and values made from them. Only the build machine knows them. A reference to one is replaced by the oracle's value before the rest of the value is compared.
- 54 project values on `-sdk` captures are not compared (`not_compared` in `inix-550-compare-xcode*.json`). They are `SWIFT_OBJC_INTERFACE_HEADER_NAME` and `MACOSX_DEPLOYMENT_TARGET` values that reference a setting the oracle does not show for that capture.
- 4 scheme captures for `platform=macOS` are of schemes whose only target is an aggregate target (SwiftLint). PBXAggregateTarget is not planned, so ingest makes no destination choice for them (`not_planned`).
- An Xcode 27 `.err` capture keeps only its last 4000 characters. The "Unable to find a destination matching" line is cut off, so a refusal is found from exit status 64 and the `{ platform:` destination list.
- The source-line check runs against a checkout of the pinned commit only. Xcode 27's build service has no public source, so the newer-service refusals above cannot be checked against source.

## 2. swift-build rules check in CI (item 1)

`.github/workflows/ci.yml` has a new step, "swift-build rules check", before "Python self-tests". It fetches swiftlang/swift-build by commit hash, the only network use: `git init`, `git fetch --depth 1 <url> 495f7280b7d9a2eba9230d016c1b3d97bd10b2a6`, `checkout FETCH_HEAD`, and a test that `rev-parse HEAD` is the pin. Then it runs:
- `swb_rules_check.py`. It checks that the checkout's HEAD is the pin, then checks every cited source and spec line. A missing file or line fails the step. It now checks 58 source lines and 19 spec lines (INIX-538: 29 and 15).
- `swb_specs.py check`. It fails unless the vendored `swb_specs.json` (setting names, defaults and the spec fields that place them, from `Sources/*/Specs/*.xcspec`) is exactly what the checkout gives.

`swb_rules_check.py --self-test` (manifest cell `xcodeproj-ingest-swb_rules_check-selftest`) builds a fake checkout and checks that a pass passes, and that a wrong HEAD, a changed line and a missing file each fail.

## 3. Scheme destinations with no Linux plan (item 2)

`platform=macOS` on an iOS-only target is now planned. The scheme's LaunchAction runnable target (by BlueprintIdentifier, `launch_target`) decides the destinations, else the targets it builds for running, as xcodebuild does.
- Mac Catalyst: a target with `SUPPORTS_MACCATALYST` gets a `maccatalyst` plan cell. It is the macOS SDK with the `iosmac` variant: `CATALYST_OVERRIDES`, the SDK's iosmac variant settings from `--sdk-data`, `TARGETED_DEVICE_FAMILY` (`catalyst_family`), and the deployment targets (`catalyst_deployment`, `bindDeploymentTarget`, `Settings.swift:5180-5240`). `IPHONEOS_DEPLOYMENT_TARGET` is clamped to the variant's `MinimumDeploymentTarget` and last `ValidDeploymentTargets`. `MACOSX_DEPLOYMENT_TARGET` comes from the SDK's `iOSMac_macOS` map, unless `IS_ZIPPERED`.
- Designed for iPad: offered only for an application whose own SDK is iphoneos, on the concrete host destination. It is compared under the iphoneos plan cell.
- A destination no target supports is refused, and the refusal is checked against xcodebuild's.

Result on both Xcodes: destination choice 166 of 166 agree, refusals 770 of 770 agree. 20 cells compare under `maccatalyst`, and 36 Designed for iPad host captures compare under iphoneos, with 0 differences.

## 4. ARCHS from the platform specs (item 3)

The `shortcut:` ARCHS rule is gone. `archs_layer` derives `ARCHS_STANDARD` from the platform's Architecture specs (`swb_builtins.Registry.archs_standard`, vendored in `swb_specs.json`), less those whose `DeploymentTargetRange` misses the deployment target (`addStandardArchitecturesOverride`, `Settings.swift:4253-4274`). Then `getCommonTargetTaskOverrides` (`:4282-4545`) applies: `VALID_ARCHS` when `ENFORCE_VALID_ARCHS`, `EXCLUDED_ARCHS`, and `ONLY_ACTIVE_ARCH` with the preferred architecture (`getPreferredArch`, `:4349-4396`). The platform's preferred architecture comes from `PLATFORM_PREFERRED_ARCH`.

## 5. Built-in settings the project never names (item 4)

`ingest.py --builtins TARGET` adds `builtins` to that target's plan cells. It holds every setting, folded, plus `@destination`. The built-in layers are swift-build's, lowest first:
1. `XCODE_VERSION*` (`--xcode-version`);
2. tool, universal, internal and build-system defaults, from `swb_specs.json`;
3. the added built-ins;
4. the platform (`--platform-data`, the platform's `Info.plist`);
5. the SDK (`--sdk-data`, its `SDKSettings.json`);
6. the product type;
7. the project and target dynamic settings.

Above the project come the SDK's CustomProperties, the derived settings, Catalyst deployment, ARCHS, the task overrides (`ACTION`, `BUILD_COMPONENTS`, `OBJECT_FILE_DIR_<variant>`, testability), and the script environment.

The data comes from:
- Xcode 26: `downloads/xcode-disk-26/sdk-hfstar/Xcode.app/Contents/Developer/Platforms/<P>.platform`, which has the real platform `Info.plist` files and SDKs.
- Xcode 27: `downloads/xcode-27-cirrus/sdks/<P>.platform`. Only its `SDKSettings.json` files are used (see section 1).

`builtins_compare.py` compares one target per platform: Alamofire iOS (iphoneos, iphonesimulator, Mac Catalyst), macOS, tvOS, watchOS and visionOS, each with its device and simulator SDK, in Debug and Release. That is 20 cells. A setting the project names belongs to `corpus_compare.py`.

| | Xcode 26 | Xcode 27 |
|---|---|---|
| before (main's ingest, no built-ins; 18 cells, no Catalyst plan) | 7111 of 7111 differ (6965 missing, 146 later refused) | 7543 of 7543 differ (7121 missing, 422 later refused) |
| after: compared | 7826 | 8326 |
| after: match | 7688 | 7922 |
| after: differ | **0** | **0** |
| after: missing | **0** | **0** |
| after: refused (section 1) | 138 | 404 |
| host inputs, not compared | 1852 | 1854 |

## 6. Corpus result

`corpus_compare.py` on both Xcodes compares 1298 cells, 434 of them from destinations, and 90310 settings, with 0 differences (INIX-538: 856 cells, 59980 settings). Of these, 961 values on Xcode 26 and 965 on Xcode 27 are compared through a built-in reference that is replaced by the oracle's value. There are 1296 `sdk_not_supported` cells and 24 `no_oracle_target` cells. By plan cell: appletvos 18, appletvsimulator 18, iphoneos 58, iphonesimulator 44, maccatalyst 20, macosx 228, watchos 10, watchsimulator 10, xros 14, xrsimulator 14.

`settings` keeps its meaning (to_pif.py writes it). The new data is in `derived`, `destination` and `builtins`.

Artefacts (`docs/research/artifacts/`):
- `inix-550-compare-xcode26.json` and `inix-550-compare-xcode27.json`;
- `inix-550-builtins-xcode26.json` and `inix-550-builtins-xcode27.json`;
- `inix-550-builtins-before-xcode26.json` and `inix-550-builtins-before-xcode27.json`;
- `inix-550-corpus-linux.json`.
