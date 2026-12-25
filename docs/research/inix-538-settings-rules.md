# INIX-538: closing the corpus settings differences with swift-build's rules

Task: 4.INIX-538, follow-up of 3.INIX-520 (`inix-520-xcodeproj-corpus.md`, PR #531). Date 2026-10-29. The Mac is an oracle only: every rule below runs in `ingest.py` on Linux with no macOS present.

## 1. Rules now in `ingest.py`

INIX-520 left five open differences and two oracle-fitted `shortcut:` rules. Each rule now cites the line of swiftlang/swift-build that it implements, at `495f7280b7d9a2eba9230d016c1b3d97bd10b2a6` (tag `swift-6.4.1-RELEASE`, the source of `toolchains/swift-build-patched`). `scripts/xcodeproj-ingest/swb_rules_check.py` checks 29 source lines and 15 spec lines against a checkout of that commit, and the 15 spec lines also against the spec bundles installed in `toolchains/swift-build-patched`: `swb_rules_check: 29 source lines, 15 spec lines (also in the installed bundles), 0 missing`.

The derived settings are a new `derived` map per cell, beside `settings`. They hold what swift-build's overriding layers change, which is what `-showBuildSettings` prints. `to_pif.py` keeps writing `settings` only, because swift-build applies those layers itself, and a PIF that carried them would get them twice. References to built-in paths (`$(BUILT_PRODUCTS_DIR)`, `$(SDKROOT)`, `$(TOOLCHAIN_DIR)`, `$(TEST_LIBRARY_SEARCH_PATHS)`) stay in the plan, because only the build machine knows them.

| Setting | Rule (swift-build source) | INIX-520 difference it closes |
|---|---|---|
| `DEBUG_INFORMATION_FORMAT` | Test bundles (`PBXXCTestBundleProductType`) push `dwarf-with-dsym` on a deployment platform that is not `HOST_PLATFORM` (`ProductTypes.swift:700-707`). `IsDeploymentPlatform` is YES when absent (`PlatformRegistry.swift:556`), and the simulator platforms' `Info.plist` set it to NO (checked in the Xcode 27 platforms). | test bundles on device SDKs (9 cells) |
| `ENABLE_PREVIEWS`, `ENABLE_XOJIT_PREVIEWS`, `ENABLE_DEBUG_DYLIB` | With exactly one previews style on, all three are forced to NO when `SWIFT_VERSION` is empty or `SWIFT_OPTIMIZATION_LEVEL` (default `-O`, `Swift.xcspec:348`) is not `-Onone` (`Settings.swift:3423`, `:3502-3545`, `:5807-5818`). This rule depends on the optimisation level, not on the name Release. | Release, 5 xcodeproj (22 cells) |
| `LIBRARY_SEARCH_PATHS`, `FRAMEWORK_SEARCH_PATHS` (also `HEADER_`, `REZ_`, `SWIFT_INCLUDE_PATHS`) | `$(BUILT_PRODUCTS_DIR)` (with `/include` for headers) goes before `$(inherited)` when `ENABLE_DEFAULT_SEARCH_PATHS` is on. Its default is `$(ENABLE_DEFAULT_HEADER_SEARCH_PATHS)`, which defaults to YES (`Settings.swift:4971-4995`, `CoreBuildSystem.xcspec:147-154`). `$(SDKROOT)` is no longer expanded to the SDK name, because swift-build rebinds it to the SDK path above every layer (`Settings.swift:2980-2983`). | SnapKit, stats, SwiftyJSON (16 cells) |
| `OTHER_SWIFT_FLAGS`, `LIBRARY_SEARCH_PATHS`, `SYSTEM_FRAMEWORK_SEARCH_PATHS`, `SWIFT_SYSTEM_INCLUDE_PATHS` | `ENABLE_TESTING_SEARCH_PATHS` (YES for test bundles, `ProductTypes.xcspec:353`; NO otherwise, `CoreBuildSystem.xcspec:3675-3677`) appends the testing search paths and `-plugin-path $(TOOLCHAIN_DIR)/usr/lib/swift/host/plugins/testing` (`Settings.swift:4659-4680`, `:4742-4749`). | NetNewsWire, Nuke test targets (14 cells) |
| `LD_RUNPATH_SEARCH_PATHS` | The product type default `$(inherited) $(LD_RUNPATH_SEARCH_PATHS_SHALLOW_BUNDLE_$(SHALLOW_BUNDLE))` (`ProductTypes.xcspec:359-361`; ui-testing is BasedOn unit-test, `DarwinProductTypes.xcspec:115`) replaces the INIX-520 shortcut. A unit test bundle with `TEST_HOST` (no XCTRunner, no `DEPLOYMENT_LOCATION`) gets the host application's `@executable_path/Frameworks` (or `../Frameworks` on macOS) appended unless present (`ProductTypes.swift:664-666`, `:67-73`, `:776-782`). | NetNewsWire-iOSTests, NukePerformanceTests (8 cells) |

Two inputs are not in swift-build's open source, and the doc says so where they are used.
- `SHALLOW_BUNDLE` is YES on iOS, tvOS, watchOS and visionOS. swift-build's default is NO (`NativeBuildSystem.xcspec:81-83`), which macOS keeps. The YES comes from Xcode's own platform specs, which are in neither swift-build nor the cached Xcode 27 platform folders. The Xcode 26 oracle shows YES for every bundle product on those platforms (table in section 3).
- The `-Owholemodule` rewrite. In swift-build, `-Owholemodule` is the pair `-O` plus `-whole-module-optimization` (`Swift.xcspec:350`), and `SWIFT_COMPILATION_MODE` is ignored beside it (`:383`). No swift-build code rewrites the setting. The only other match for `Owholemodule` in `Sources/` is `SwiftCompiler.swift:2576-2577`, which treats the value as whole-module compilation (apart from the strings file). The rewrite to `SWIFT_OPTIMIZATION_LEVEL = -O`, `SWIFT_COMPILATION_MODE = wholemodule` happens in Xcode's project loader. It applies to a pbxproj value when no layer sets the mode, and not to an xcconfig value. The corpus has each case: Eureka and SwiftyJSON (pbxproj, no mode: rewritten), Kingfisher (pbxproj, mode set at project level: kept), NetNewsWire (xcconfig: kept). `ingest.py` now also reports the `SWIFT_COMPILATION_MODE` it implies. This rule stays an Xcode-oracle rule: swift-build has no source for it.

## 2. Oracle

`corpus_oracle.py` now captures, per pinned project and configuration:
- `-showBuildSettings -alltargets` with no `-sdk` and with each of the 9 Apple SDKs (INIX-520 had 4);
- `-showBuildSettings -scheme S` for each of the project's own schemes (shared, or created per target) with the 9 `generic/platform=` destinations and the concrete host destination `platform=macOS`.

`corpus_compare.py` now compares `settings` with `derived` on top. A reference to a built-in path that ingest leaves is replaced by the oracle's own value of that built-in, so these values are compared too (`substituted`). Before, they were skipped.

The suite runs on Xcode 26 (job `corpus`, `mac-vm-apple`) and on Xcode 27 (job `corpus27`, `[apple-builder, apple-xcode27]`, input `runner=xcode27`; literal labels, no `inputs` in `runs-on`). Packages and DerivedData stay under the job's `RUNNER_TEMP` and are removed at the end, because the Xcode 27 runner is not an ephemeral VM.

Charts and lottie-ios SizeTest: `pins.json` now names a committed `Package.resolved` per project (`resolved`). `corpus_oracle.py` copies it to `<xcodeproj>/project.xcworkspace/xcshareddata/swiftpm/Package.resolved` as data, and package resolution stays disabled.
- Charts: `Charts.xcworkspace/xcshareddata/swiftpm/Package.resolved` (swift-snapshot-testing 1.11.0 at `cef5b3f6`), for all three Charts projects.
- SizeTest: its own resolved file pins airbnb/swift 1.0.4, but the local Lottie package it uses now asks for `from: "1.2.0"`. The repository root `Package.resolved` (airbnb/swift 1.2.0, swift-argument-parser 1.1.3) is the pinned file that matches.

Our scripts evaluate no manifest. xcodebuild fetches the pinned dependencies and loads their manifests itself, in its manifest sandbox. It already did this in INIX-520 for every project with a committed resolved file (Maccy, NetNewsWire, Lottie).

## 3. Result

The oracle runs were run 40879092557 (Xcode 26.0, 17A324, `mac-vm-apple`) and run 40879111237 (Xcode 27.0, 27A266a, `apple-xcode27`). All 13 jobs of each run succeeded, and each run made 3202 captures. The Linux plans are from `corpus.py` on this branch.

| | Xcode 26 | Xcode 27 |
|---|---|---|
| xcodeproj with oracle output and a Linux plan | 21 of 21 | 21 of 21 |
| cells (target, configuration, SDK, capture) | 856 | 856 |
| cells from `-scheme -destination` | 276 | 276 |
| settings compared | 59980 | 59980 |
| of them through a built-in path from the oracle | 491 | 491 |
| **differing** | **0** | **0** |
| `ingest.py` of main (9cedecc3) on the same captures | 268 differing | 268 differing |

Main's 268 differences on the same captures, by setting: ONLY_ACTIVE_ARCH 102, ENABLE_PREVIEWS 57, FRAMEWORK_SEARCH_PATHS 40, LIBRARY_SEARCH_PATHS 24, DEBUG_INFORMATION_FORMAT 18, OTHER_SWIFT_FLAGS 16, LD_RUNPATH_SEARCH_PATHS 10, ARCHS 1 (`artifacts/inix-538-control-main.json`). On the INIX-520 captures (run 40821724589) the branch also gives 0 differences: 402 cells, 28039 settings.

Charts (3 xcodeproj) and SizeTest now have oracle output on both Xcode versions, and they compare with 0 differences. Their INIX-520 cells read "no oracle output".

Destination-dependent values: the scheme captures showed two rules that the `-sdk` captures cannot show. `ingest.py` now reports them as `destination` per cell (`generic` and `concrete:arm64`):
- With a generic destination, ONLY_ACTIVE_ARCH becomes NO (`Settings.swift:3861-3884`; 102 cells on main).
- With a concrete one and ONLY_ACTIVE_ARCH = YES, ARCHS is cut to the destination's architecture (`Settings.swift:4300-4410`; Maccy).

The concrete destination modelled is arm64, the architecture of both Mac runners. An ARCHS left to `$(ARCHS_STANDARD)` is taken to hold arm64 (a marked `shortcut:` in `ingest.py`).

Not compared, and why:
- ReactiveSwift and Wikipedia: `ingest.py` refuses them, because a file the project needs is missing (Carthage submodule; generated xcconfig). This is unchanged from INIX-520 and deliberately stricter than Xcode.
- Scheme captures of targets on a platform the target has no Linux plan for: for example, the host destination `platform=macOS` on an iOS-only target. Xcode picks Mac Catalyst or "Designed for iPad" there, and `ingest.py` models neither. These count as `no_oracle_target`, not as differences.
- Settings that only swift-build's built-in table defines and the project never names. `ingest.py` reports the derived value only for settings that the project or the product type names.
- Values with a reference to a setting the oracle does not print either.
- swift-build's SDK remapping of absolute search paths that exist inside the SDK (`getSDKSpecificPathOverrides`, `Settings.swift:5003`) depends on the SDK's file tree, so it is not modelled. No corpus cell needs it.

Evidence: `artifacts/inix-538-compare-xcode26.json`, `artifacts/inix-538-compare-xcode27.json`, `artifacts/inix-538-corpus-linux.json`, `artifacts/inix-538-control-main.json`.

## 4. Sandbox

As approved for INIX-520. The pins were cloned shallow, with no submodules and no hooks, under `/var/tmp/inix-538/src` (swift-build under `/var/tmp/inix-538/swift-build`). On Linux only `python3 -I` ran, from `/`, with the project paths as arguments. On the Mac only `git` (clone), `xcodebuild -list` and `-showBuildSettings` ran. No project script, build phase or package manifest was run by us. `/var/tmp/inix-538` was deleted at the end.

## 5. Reproduce

1. `python3 -I scripts/xcodeproj-ingest/corpus.py examples/xcodeproj-corpus/pins.json SRC OUT`, with the pins cloned under `SRC/<name>`.
2. Dispatch `xcodebuild-oracle` with `suite=corpus`, once with `runner=xcode26` and once with `runner=xcode27`.
3. `python3 -I scripts/xcodeproj-ingest/corpus_fetch.py RUN ORACLE_DIR`.
4. `python3 -I scripts/xcodeproj-ingest/corpus_compare.py OUT/plans ORACLE_DIR cmp.json`.
5. `python3 -I scripts/xcodeproj-ingest/swb_rules_check.py SWIFT_BUILD_CHECKOUT toolchains/swift-build-patched`.
