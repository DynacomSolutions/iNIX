# INIX-520: real-project corpus for `.xcodeproj` ingestion (gap G5)

Task: 4.INIX-520 (gap G5 of `inix-059-architecture.md`). Date 2026-10-29. Depends on 3.INIX-014 and 3.INIX-100. Owner approval 2026-10-29, "Allow, sandboxed". No claim of complete Xcode compatibility is made here.

## 1. Corpus

13 public projects, 23 `.xcodeproj`, pinned in `examples/xcodeproj-corpus/pins.json` (URL, commit, licence; the sources are not vendored). All MIT or Apache-2.0 (checked against the repository LICENSE file and the GitHub licence field). Coverage: iOS, macOS, tvOS, watchOS and visionOS targets; app extensions (NetNewsWire, Stats, Kingfisher/Alamofire watch extensions); remote SwiftPM dependencies (Charts, Lottie, Maccy, NetNewsWire), Carthage (Lottie, ReactiveSwift), Xcode 16 synchronized folders (NetNewsWire, Nuke) and `SDKROOT = auto` (Lottie).

Sandbox, as approved: each project cloned at its pin into `/var/tmp/inix-520/src/<name>` (shallow, no submodules, no hooks). On Linux only `python3 -I scripts/xcodeproj-ingest/ingest.py` and `to_pif.py` ran, as separate processes with the path as an argument and `/` as working directory (`corpus.py`). Nothing of the projects was built, so no container was needed: **no application target got as far as a PIF** (section 3). On the Mac only `xcodebuild -list` and `-showBuildSettings -alltargets -json` ran (`corpus_oracle.py`, workflow `xcodebuild-oracle`, suite `corpus`, run 40821724589, Xcode 26.0 on `mac-vm-apple`), with package resolution, macro validation and plugin validation disabled. `/var/tmp/inix-520` was deleted at the end.

## 2. Result per project

Linux columns: `ingest.py` (pass or refused), `to_pif.py` for the application targets, the `unsupported` kinds `ingest.py` reports (never skipped silently). Oracle column: cells compared (target, configuration, SDK present on both sides), settings `ingest.py` resolves fully, and how many differ from `-showBuildSettings`.

| Project / xcodeproj | Linux ingest | to_pif | Reported as unsupported | Settings vs oracle |
|---|---|---|---|---|
| Alamofire / Alamofire.xcodeproj | ingest ok: 10 targets (framework, unit-test); SDKs iOS, macOS, tvOS, visionOS, watchOS | no application target | unresolved_variable | 40 cells, 3016 settings, 4 differ (DEBUG_INFORMATION_FORMAT 4) |
| Alamofire / Example_iOS_Example.xcodeproj | ingest ok: 1 targets (application); SDKs iOS | 1 app target(s) refused | phase, unresolved_variable | 8 cells, 436 settings, 0 differ |
| Alamofire / watchOS_Example_watchOS_Example.xcodeproj | ingest ok: 3 targets (watchapp2, watchapp2-container, watchkit2-extension); SDKs iOS, watchOS | no application target | phase | 16 cells, 932 settings, 2 differ (ENABLE_PREVIEWS 2) |
| Charts / Charts.xcodeproj | ingest ok: 2 targets (framework, unit-test); SDKs macOS | no application target | phase, remote_package, unresolved_variable | no oracle output |
| Charts / ChartsDemo-iOS_ChartsDemo-iOS.xcodeproj | ingest ok: 2 targets (application); SDKs iOS | 2 app target(s) refused | phase, unresolved_variable | no oracle output |
| Charts / ChartsDemo-macOS_ChartsDemo-macOS.xcodeproj | ingest ok: 1 targets (application); SDKs macOS | 1 app target(s) refused | phase | no oracle output |
| Eureka / Eureka.xcodeproj | ingest ok: 2 targets (framework, unit-test); SDKs iOS | no application target | phase, unresolved_variable | 12 cells, 746 settings, 1 differ (DEBUG_INFORMATION_FORMAT 1) |
| Eureka / Example.xcodeproj | ingest ok: 2 targets (application, ui-testing); SDKs iOS | 1 app target(s) refused | phase | 12 cells, 652 settings, 1 differ (DEBUG_INFORMATION_FORMAT 1) |
| Kingfisher / Demo_Kingfisher-Demo.xcodeproj | ingest ok: 5 targets (application, watchapp2, watchkit2-extension); SDKs iOS, macOS, tvOS, watchOS | 3 app target(s) refused | phase | 24 cells, 1526 settings, 0 differ |
| Kingfisher / Kingfisher.xcodeproj | ingest ok: 2 targets (framework, unit-test); SDKs macOS | no application target | phase, unknown_modifier, unresolved_variable | 12 cells, 1056 settings, 0 differ |
| lottie-ios / Example_Example.xcodeproj | ingest ok: 1 targets (application); SDKs iOS, macOS, tvOS, visionOS | 1 app target(s) refused |  | 16 cells, 1200 settings, 8 differ (ENABLE_PREVIEWS 8) |
| lottie-ios / Lottie.xcodeproj | ingest ok: 5 targets (framework, unit-test); SDKs iOS, macOS, tvOS, visionOS | no application target | expansion_depth, phase, remote_package, unresolved_variable | 22 cells, 1541 settings, 1 differ (DEBUG_INFORMATION_FORMAT 1) |
| lottie-ios / script_SizeTest_SizeTest.xcodeproj | ingest ok: 1 targets (application); SDKs iOS | 1 app target(s) refused | no_shared_scheme, phase | no oracle output |
| lottie-ios / script_test-carthage_CarthageTest.xcodeproj | ingest ok: 1 targets (application); SDKs iOS, macOS, tvOS, visionOS | 1 app target(s) refused | no_shared_scheme, phase | 16 cells, 1160 settings, 8 differ (ENABLE_PREVIEWS 8) |
| Maccy / Maccy.xcodeproj | ingest ok: 3 targets (application, ui-testing, unit-test); SDKs macOS | 1 app target(s) refused | phase, remote_package, unresolved_variable | 16 cells, 1056 settings, 0 differ |
| NetNewsWire / NetNewsWire.xcodeproj | ingest ok: 8 targets (app-extension, application, unit-test); SDKs iOS, macOS | 2 app target(s) refused | optional_include_missing, phase, remote_package, scheme_action, synchronized_group, unresolved_variable | 36 cells, 2946 settings, 13 differ (DEBUG_INFORMATION_FORMAT 1, LD_RUNPATH_SEARCH_PATHS 4, OTHER_SWIFT_FLAGS 8) |
| Nuke / Nuke.xcodeproj | ingest ok: 12 targets (application, framework, unit-test); SDKs macOS | 2 app target(s) refused | phase, synchronized_group, unresolved_variable | 52 cells, 3270 settings, 12 differ (ENABLE_PREVIEWS 2, LD_RUNPATH_SEARCH_PATHS 4, OTHER_SWIFT_FLAGS 6) |
| ReactiveSwift / ReactiveSwift.xcodeproj | refused: a file the project needs is not there: ReactiveSwift/Carthage/Checkouts/xcconfigs/Base/Configurations/Debug.xcconfig | n/a | n/a | n/a |
| SnapKit / Example-iOS_Example-iOS.xcodeproj | ingest ok: 1 targets (application); SDKs iOS | 1 app target(s) refused | no_shared_scheme, phase | 8 cells, 500 settings, 8 differ (LIBRARY_SEARCH_PATHS 8) |
| stats / Stats.xcodeproj | ingest ok: 17 targets (app-extension, application, framework, tool, unit-test); SDKs macOS | 2 app target(s) refused | phase, unresolved_variable | 72 cells, 5396 settings, 6 differ (ENABLE_PREVIEWS 2, LIBRARY_SEARCH_PATHS 4) |
| SwiftyJSON / Example_Example.xcodeproj | ingest ok: 1 targets (application); SDKs iOS | 1 app target(s) refused | no_shared_scheme, phase | 8 cells, 408 settings, 0 differ |
| SwiftyJSON / SwiftyJSON.xcodeproj | ingest ok: 8 targets (?, framework, unit-test); SDKs iOS, macOS, tvOS, watchOS | no application target | phase, target, unresolved_variable | 32 cells, 1932 settings, 5 differ (DEBUG_INFORMATION_FORMAT 1, FRAMEWORK_SEARCH_PATHS 4) |
| wikipedia-ios / Wikipedia.xcodeproj | refused: a file the project needs is not there: wikipedia-ios/Configurations/OpenSourceDebug.xcconfig | n/a | n/a | n/a |

Pins: Alamofire `bda9ed57d729` (MIT); Charts `1bad5469f576` (Apache-2.0); Eureka `028ef8e3191a` (MIT); Kingfisher `7406a9957103` (MIT); lottie-ios `1fb4d7d5b45b` (Apache-2.0); Maccy `f0b571e32e40` (MIT); NetNewsWire `70c5dce65648` (MIT); Nuke `138d64dbe1c2` (MIT); ReactiveSwift `a44317ce38b5` (MIT); SnapKit `250529bec615` (MIT); stats `21f866bb3e8b` (MIT); SwiftyJSON `3d2544101a03` (MIT); wikipedia-ios `293abeeb7c55` (MIT)

## 3. Refusals (every one has a message)

- `ingest.py` refuses a missing required file, with the path: ReactiveSwift (Carthage submodule `xcconfigs` not fetched) and Wikipedia (`Configurations/OpenSourceDebug.xcconfig` is generated, not in the repository). Xcode itself goes on with a warning (the oracle ran both), so this is stricter than Xcode on purpose: a silently empty layer would give wrong settings.
- `to_pif.py`, 20 application targets, 0 produced a PIF: 9 are macOS, tvOS or watchOS applications (`no iphoneos configuration`; the PIF path is iOS device only); 7 have a Frameworks or Embed Frameworks phase (`a frameworks phase with files`, `PBXCopyFilesBuildPhase Embed Frameworks needs migration`); 4 depend on another target or package product (`has target or package dependencies`). The real corpus therefore shows the current PIF path covers single-target, dependency-free iOS apps only, which no real project in the corpus is.
- Reported, not resolved: synchronized folders (NetNewsWire, Nuke; the target's file list is not enumerated, so `to_pif.py` refuses these targets), remote packages (need network and the SwiftPM resolver), Run Script and scheme actions (never run; migrate), `[arch=]`, unresolved `$(...)` built-ins.
- Build with the patched Swift Build in a rootless container (`--network none`, source read-only, `--cap-drop ALL`): **not run**, because no target reached a PIF. No build-phase script was run anywhere.

## 4. Fixes made in `ingest.py` / `to_pif.py`

Found by running the corpus; all keep `selftest.py`, `compare_xcodebuild.py` (370 comparisons) and `oracle_diff.py` (3324) at 0 differences.

1. Crash on `SDKROOT` values other than iphoneos/macosx (`appletvos`, `watchos`, `xros`, `auto`, empty): now resolved per platform (device + simulator SDK; `auto` from `SUPPORTED_PLATFORMS`; empty is macosx). `swiftc` vectors exist for all platforms.
2. Unreadable required files raised a traceback; now `ingest: refused: a file the project needs is not there: <path>`.
3. Xcode 16 `baseConfigurationReferenceAnchor` / `RelativePath` (xcconfig in a synchronized folder) was ignored, which dropped every setting of NetNewsWire; now read.
4. Targets that take files from synchronized folders are reported as `synchronized_group` and `to_pif.py` refuses them.
5. Oracle-derived rules: test bundles' `$(inherited)` in `LD_RUNPATH_SEARCH_PATHS` is `@loader_path/Frameworks` (`../Frameworks` on macOS); a pbxproj `SWIFT_OPTIMIZATION_LEVEL = -Owholemodule` reads back as `-O` when no layer sets `SWIFT_COMPILATION_MODE`, but stays from an xcconfig (fitted to Eureka, Kingfisher, NetNewsWire; marked `shortcut:` in the code).

## 5. Open differences against Xcode (not fixed)

Closed by 4.INIX-538 (`inix-538-settings-rules.md`): every row below now follows a cited swift-build rule, with 0 differences on Xcode 26 and 27. The Charts and SizeTest oracle gaps are closed too.

| Setting | Where | Cause as far as known |
|---|---|---|
| `DEBUG_INFORMATION_FORMAT` | test bundles on device SDKs (Alamofire, Eureka, NetNewsWire, SwiftyJSON) | the oracle gives `dwarf-with-dsym` on device SDKs and `dwarf` on simulators, over the project's `dwarf`; a product-type or platform default above the project layer, rule unknown |
| `ENABLE_PREVIEWS` | Release, 3 projects | explicit `YES` in the project, oracle `NO`; Xcode forces it off outside Debug |
| `LIBRARY_SEARCH_PATHS`, `FRAMEWORK_SEARCH_PATHS` | `$(inherited)` | built-in defaults: `-alltargets` uses the legacy `build/<config>` products directory, and iOS adds the SDK platform path; not modelled |
| `OTHER_SWIFT_FLAGS` | test targets | Xcode appends `-plugin-path <Xcode>/.../swift/host/plugins/testing` (swift-testing); an absolute path of the Xcode install |
| `LD_RUNPATH_SEARCH_PATHS` | NetNewsWire-iOSTests | Xcode appends `@executable_path/Frameworks`; the rule behind it is unclear |

Oracle gaps: Charts has a remote package and no committed `Package.resolved`, so every `xcodebuild` call failed with "a resolved file is required" (package resolution was left off on purpose because it evaluates third-party manifests); The three oracle gaps are Charts (3 projects, no `Package.resolved`) and Lottie `SizeTest` (out-of-date `Package.resolved`); the other 19 projects have oracle output. `-arch` was not varied; `-showBuildSettings -alltargets` was used, so values depending on a scheme or destination are not covered.

## 6. Follow-ups

- A multi-target PIF writer (target dependencies, Frameworks and Embed Frameworks phases, extensions, synchronized folders, macOS and tvOS/watchOS platforms). Without it no real project builds from the Linux path.
- A source for the open settings rules in section 5 (read them from swift-build's product-type and platform specs instead of fitting).
- Resolve SwiftPM packages offline for the oracle (a committed or generated `Package.resolved`).

## 7. Reproduce

`python3 -I scripts/xcodeproj-ingest/corpus.py examples/xcodeproj-corpus/pins.json SRC OUT [--sdk-manifest swift-sdk.json --host-swift-bin DIR]` with the pins cloned under `SRC/<name>`; dispatch `xcodebuild-oracle` with `suite=corpus`; `corpus_compare.py OUT/plans ORACLE_DIR cmp.json`. Evidence: `docs/research/artifacts/inix-520-corpus-linux.json`, `inix-520-oracle-compare.json`.
