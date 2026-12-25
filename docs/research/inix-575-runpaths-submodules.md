# INIX-575: Release and device run paths, SwiftPM in CI, corpus submodules

Task: 4.INIX-575, follow-up of 4.INIX-561 (`inix-561-corpus-followups.md`, PR #576). Date 2026-10-30. Main at 2b505819.

New Mac oracle runs (all uncapped, none cancelled or reordered):
- **41034642827**, suite `runpath575`: the fixture App's run paths on Xcode 26.0 (17A324) and Xcode 27.0 (27A266a), in two jobs.
- **41035330242**, suite `corpus`, Xcode 26: every corpus pin, ReactiveSwift now with its submodules.
- **41035334691**, suite `corpus`, runner `xcode27`: the same on Xcode 27.

Each corpus run has 3206 captures, and all 13 jobs of each passed. The results below come from these two runs alone. An interim comparison had used run 40879111237 for the 12 projects whose pins did not change, with ReactiveSwift's captures from 41035334691; the counts were the same.

The Xcode 27 SDK data is `downloads/xcode-27.0-cirrus/sdks` (27A266a's SDKs, with DriverKit). The tree `downloads/xcode-27-cirrus/sdks` that INIX-561 used now holds iPhoneOS 27.1 and has no DriverKit.

## 1. Gaps left (refusals with a stated reason)

The gate is met. On Xcode 26 and on Xcode 27:
- the run paths of the fixture App match xcodebuild in all 12 Release and device cells, plus the 2 Debug simulator cells of INIX-561;
- 0 settings differ and 0 are missing in every compared corpus cell;
- 0 built-in settings differ and 0 are missing.

Every other setting is refused with a reason.

| Refusal (reason in `REFUSED`, `builtins_compare.py`) | Xcode 26 | Xcode 27 |
|---|---|---|
| `PACKAGE_TYPE`: set by Xcode's closed build system | 64 | 64 |
| `LINK_FILE_LIST_*`, `LM_AUX_CONST_METADATA_LIST_PATH_*`, `SWIFT_RESPONSE_FILE_PATH_*`: per-architecture tool files, a FIXME in swift-build (`SWBCore/ShellScript.swift:170-175`) | 312 | 300 |
| `SUPPORTED_PLATFORMS` on Mac Catalyst: swift-build gives `macosx macosx` | 4 | 4 |
| Xcode 27's build service is newer than swift-build 495f7280 | 0 | 580 |
| **Total refused, 66 cells** | **380** | **948** |

Refused, before and after:

| Cell set | Main (2b505819) | This branch |
|---|---|---|
| The 46 INIX-561 cells | 262 refused (Xcode 26), 662 (Xcode 27), 0 differ, 0 missing | the same |
| The 20 new ReactiveSwift cells (with submodules) | 118 refused, 2 differ (Xcode 26); 286 refused, 4 differ (Xcode 27); 0 missing | 118 and 286 refused, 0 differ, 0 missing |

No new refusal reason was added. The ReactiveSwift cells only add settings to the existing reasons. Main's ingest already gives 0 corpus differences for ReactiveSwift on Xcode 26 once its submodules are present. On Xcode 27 it gives 6, all `ARCHS` on watchOS (section 5). Main's built-in differences were `CLANG_COVERAGE_MAPPING` on Mac Catalyst (both Xcodes) and `ARCHS_BASE` on watchOS (Xcode 27).

Still open:
- **Fixture build.** Every `runpath575` build ends at rc 65 with `error: Build input file cannot be found: '…/App.app/Info.plist'`. The fixture App has no `Info.plist` and no `GENERATE_INFOPLIST_FILE`. The error comes after the link, so the binary and its LC_RPATH are complete, and the link line is in the log.
- **Xcode 26's SwiftPM.** It imparts no `@loader_path` in Debug or Release. This is known only from the oracle, because its source is not public.
- **Xcode 26 and `armv7`, `armv7s`, `i386`.** No corpus project asks for them, so their removal on Xcode 26 is from swift-build's spec only (section 5).
- **`CLANG_COVERAGE_MAPPING` override.** It comes from Xcode's closed side (section 4). The rule is checked against every `-scheme` capture of the corpus, but no source can be cited.
- **ReactiveSwift run-path cells.** ReactiveSwift has no package products, so its targets check none of the SwiftPM run-path rules.

## 2. Release and device run paths (item 1)

`scripts/xcodeproj-ingest/oracle575.sh` builds the fixture App, unsigned, arm64. It covers iphonesimulator and iphoneos, Debug and Release, in three variants:
- `main`: `App/main.swift`;
- `lib`: an `@main` `Entry.swift`, as the run-path suite;
- `dt26`: `main` with `IPHONEOS_DEPLOYMENT_TARGET=26.0`, where Swift, concurrency and Span are all in the OS.

For each cell it prints the LC_RPATH list (`otool -l`), the `-rpath` arguments of the App link, the settings that decide them, the exit status and the errors. The decoded lists, with the build directory written as `$(BUILT_PRODUCTS_DIR)`, are in `docs/research/evidence/inix-575/runpath-xcode26.json` and `runpath-xcode27.json`.

| Cell (both SDKs: device equals simulator) | Xcode 26.0 | Xcode 27.0 |
|---|---|---|
| main, lib Debug | `/usr/lib/swift`, `$(BUILT_PRODUCTS_DIR)/PackageFrameworks` | `/usr/lib/swift`, `@loader_path`, `$(BUILT_PRODUCTS_DIR)/PackageFrameworks` |
| main, lib Release | `/usr/lib/swift` | `/usr/lib/swift` |
| dt26 Debug | `$(BUILT_PRODUCTS_DIR)/PackageFrameworks` | `@loader_path`, `$(BUILT_PRODUCTS_DIR)/PackageFrameworks` |
| dt26 Release | none | none |

What this settles:
- **`/usr/lib/swift`** (swift-build `computeRPaths`, `LinkerTools.swift:411-430`) is the same in Release, Debug, on device and in the simulator. It goes away at deployment target 26.0. The rule ported in INIX-561 stands.
- **`@loader_path` is Debug only on Xcode 27.** INIX-561 followed the SwiftPM initialiser's default `addLocalRpaths: .always` (`PackagePIFBuilder.swift:239`). Under that default, `$(RPATH_ORIGIN)` would also be imparted in Release (`PackagePIFProjectBuilder+Modules.swift:899-902`). Xcode 27's Release links have neither run path. That matches `.debugOnly` (`PackagePIFBuilder.swift:194-195`): `$(RPATH_ORIGIN)` and `PackageFrameworks` are imparted to the Debug configuration only (`:906-910`). `ingest.Project.linked_run_paths` now adds both in Debug only. The rule is renamed `package_rpath_origin_debug`. So the INIX-561 Release rule is refused by the oracle and replaced.
- **`PackageFrameworks`** is Debug only on both Xcodes, as ported.

`runpath_check.py` reads both evidence formats. In the INIX-575 format, the cells are keyed `VARIANT/SDK/CONFIGURATION`. The `dt26` variant sets the deployment target in the copied fixture's `Config/Common.xcconfig`. The self-test output:
- `runpath_check: Xcode 26.0 Build version 17A324 (run 39635991919), 2 cells, 0 differences`
- `runpath_check: Xcode 27.0 Build version 27A266a (run 40913990366), 2 cells, 0 differences`
- `runpath_check: Xcode 26.0 Build version 17A324 (run 41034642827), 12 cells, 0 differences`
- `runpath_check: Xcode 27.0 Build version 27A266a (run 41034642827), 12 cells, 0 differences`

## 3. SwiftPM 6.4.1 in CI (item 2)

CI's "swift-build rules check" step now fetches two sources, each by hash with `git fetch --depth 1 --no-recurse-submodules` and a `HEAD` check:
- swift-build 495f7280b7d9a2eba9230d016c1b3d97bd10b2a6;
- swift-package-manager `swift-6.4.1-RELEASE`, f0065c5a061542acce0f3aa6394cc77c726c6577 (checked with `git ls-remote`).

The step then runs `swb_rules_check.py /tmp/ci/swift-build --swiftpm /tmp/ci/swiftpm`. `SWIFTPM_CITES` holds 9 lines:
- `PackagePIFProjectBuilder+Modules.swift` 897, 899, 900, 901, 908 and 909;
- `PackagePIFBuilder.swift` 239, 194 and 195 (the `.debugOnly` case).

Three swift-build lines for deprecated architectures were added to `CITES` (section 5). Result:
- `swb_rules_check: 78 source lines, 20 spec lines, 9 SwiftPM lines, 0 missing`

The self-test adds three cases: a SwiftPM pass, a SwiftPM checkout at the wrong `HEAD`, and a changed SwiftPM line.

## 4. Corpus submodules and ReactiveSwift (item 3)

`scripts/xcodeproj-ingest/corpus_clone.py` clones a pin and the submodules its pin entry lists. It follows the owner's rules:
- It uses git only, at the commit the parent records (its gitlink), with `--depth 1` and `--no-recurse-submodules`.
- It allows https only (`protocol.allow=never`, `protocol.https.allow=always`) and runs no hooks (`core.hooksPath=/dev/null`).
- A clone is refused unless the parent's gitlink and its `.gitmodules` URL are exactly the pin's.
- A submodule path that is absolute or contains `..` is refused, and so is a destination that is not empty.

Nothing of the project runs: the host only parses it (`python3 -I`, cwd `/`). `--record` prints a pin's `submodules` entry from a clone. `corpus_oracle.py`, the Mac oracle, clones the same way, loading `corpus_clone.py` by its path because `-I` leaves the script directory off `sys.path`.

ReactiveSwift's pin now records:

| Path | URL | Commit |
|---|---|---|
| `Carthage/Checkouts/Nimble` | https://github.com/Quick/Nimble.git | efe11bbca024b57115260709b5c05e01131470d0 |
| `Carthage/Checkouts/Quick` | https://github.com/Quick/Quick.git | 6d01974d236f598633cac58280372c0c8cfea5bc |
| `Carthage/Checkouts/xcconfigs` | https://github.com/xcconfigs/xcconfigs.git | 4ced0ad5a971220917994a4edfa6abf9702e3818 |

With `xcconfigs`, the project is no longer refused. Its corpus result: 72 cells, 24 by destination, 7902 settings compared, 0 differences on both Xcodes. Destination choice agrees 8/8 and destination refusals agree 76/76.

Before the submodules, the Xcode 27 capture of run 40879111237 had 5178 differences. All of them were ReactiveSwift's settings from the missing xcconfigs.

`builtins_compare.py` adds ReactiveSwift's five framework targets: iOS (iphoneos, iphonesimulator and Mac Catalyst), macOS, tvOS, watchOS and xrOS, each with its device and simulator SDK. That makes 20 cells, Debug and Release. They brought two rules:
- **`CLANG_COVERAGE_MAPPING = YES` for a `-scheme` build** (Mac Catalyst cells, both Xcodes). swift-build 495f7280 names the setting only in its tests. Xcode passes it as an override for every target of a `-scheme` build when the scheme's tests gather coverage. With a test plan, that is the default `TestPlanReference`'s `defaultOptions.codeCoverage`, on unless `false`. Without one, it is the `TestAction`'s `codeCoverageEnabled`. `ingest.scheme_coverage` gives each scheme `build_overrides`. A test plan that is not in the checkout is reported as `scheme_code_coverage`, unsupported. The rule agrees with every `-scheme -destination` capture of the corpus: 520 on Xcode 26.0 and 520 on Xcode 27.0, 0 disagree. That includes Alamofire's visionOS scheme, which turns coverage on through a test plan without `codeCoverage`, and its iOS scheme, whose test plan turns it off.
- **Deprecated architectures** (section 5).

## 5. Deprecated architectures leave ARCHS

On Xcode 27 the ReactiveSwift watchOS target (deployment target 4.0) shows `ARCHS_STANDARD = arm64 armv7k arm64_32` and `ARCHS = ARCHS_BASE = arm64 arm64_32`. swift-build drops an architecture whose spec has `DeprecatedError` (or `ErrorOutsideDeploymentTargetRange`, outside its `DeploymentTargetRange`) when `__DIAGNOSE_DEPRECATED_ARCHS` is on (`Settings.swift:4412-4441`, default YES, `CoreBuildSystem.xcspec:1014-1016`). armv7k has `DeprecatedError = YES` (`watchOSDevice.xcspec:48-51`).

`ingest.archs_layer` now does the same. The two spec fields are vendored in `swb_specs.json`, and `swb_specs.py check` passes.

Xcode 26.0 keeps armv7k: its 60 watchos captures show it in `ARCHS`, because its own (not public) watchOS spec has no `DeprecatedError` there. So with `--xcode-version 26`, armv7k is kept. armv7, armv7s and i386 are dropped on both Xcodes, from the source only (section 1).

## 6. Results

| | Xcode 26.0 | Xcode 27.0 |
|---|---|---|
| Corpus cells | 1378 | 1378 |
| Cells by destination | 462 | 462 |
| Settings compared | 98624 | 98624 |
| Differences | 0 | 0 |
| Destination choice agreeing | 178/178 | 178/178 |
| Destination refusals agreeing | 862/862 | 862/862 |
| Built-in cells | 66 | 66 |
| Built-ins compared | 25665 | 27332 |
| Built-ins matching | 25285 | 26384 |
| Built-ins differ / missing | 0 / 0 | 0 / 0 |
| Built-ins refused | 380 | 948 |
| Run-path cells (INIX-561 + INIX-575) | 2 + 12, 0 differences | 2 + 12, 0 differences |

Artefacts (`docs/research/artifacts/`):
- `inix-575-compare-xcode26.json` and `inix-575-compare-xcode27.json`;
- `inix-575-builtins-xcode26.json` and `inix-575-builtins-xcode27.json`;
- `inix-575-builtins-before-xcode26.json` and `inix-575-builtins-before-xcode27.json`.

Evidence: `docs/research/evidence/inix-575/runpath-xcode26.json` and `runpath-xcode27.json`.
