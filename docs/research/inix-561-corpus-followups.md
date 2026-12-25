# INIX-561: closing the INIX-550 follow-ups

Task: 4.INIX-561, follow-up of 4.INIX-550 (`inix-550-corpus-gaps.md`, PR #569). Date 2026-10-30. Main at ea1c5c84, which has both #556 (INIX-537) and #569 (INIX-550). There were no new Mac runs. The oracle is again the INIX-538 captures, refetched from the job logs with `corpus_fetch.py`:
- run 40879092557: Xcode 26.0, 17A324;
- run 40879111237: Xcode 27.0, 27A266a.

Each run has 3202 captures.

## 1. Gaps left (refusals with a stated reason)

The gate is met. 0 settings differ and 0 are missing, on Xcode 26 and on Xcode 27, in every compared cell. The refused settings are those of INIX-550 less two groups:
- the platform `Info.plist` group, closed by Apple's Xcode 27 plists (section 2);
- `DRIVERKIT_DEPLOYMENT_TARGET`, closed by swift-build's platform deployment target defaults (section 5).

| Refusal (reason in `REFUSED`, `builtins_compare.py`) | Xcode 26 | Xcode 27 |
|---|---|---|
| `PACKAGE_TYPE`: Xcode's closed build system | 44 | 44 |
| `LINK_FILE_LIST_*`, `LM_AUX_CONST_METADATA_LIST_PATH_*`, `SWIFT_RESPONSE_FILE_PATH_*`: per-architecture tool files, a FIXME in swift-build (`SWBCore/ShellScript.swift:170-175`) | 216 | 210 |
| `SUPPORTED_PLATFORMS` on Mac Catalyst: swift-build gives `macosx macosx` | 2 | 2 |
| Xcode 27's build service is newer than swift-build 495f7280: `AVAILABLE_PLATFORMS`, `SWIFT_EMIT_CONST_VALUE_PROTOCOLS`, `VALID_ARCHS`, `ARCH_COHORT_*`, `EFFECTIVE_SWIFT_VERSION` and others | 0 | 406 |
| **Total refused, 46 cells** | **262** | **662** |

Refused, before and after:

| Cell set | Before | After |
|---|---|---|
| The 20 INIX-550 cells (Alamofire) | 138 (Xcode 26), 404 (Xcode 27) | 118, 288 |
| All 46 cells of this row, with main's ingest and Apple's Xcode 27 plists | 250 refused, 4 differ, 44 missing (Xcode 26); 632, 4, 44 (Xcode 27) | 262, 0, 0; 662, 0, 0 |

On the 20 Alamofire cells, Apple's Xcode 27 plists alone take main from 404 to 308 refused, so the plists close 96 refusals. The DriverKit rule then closes 20 refusals on each Xcode. The 46-cell "before" row counts the DriverKit settings as missing, not refused, because this row removes that refusal.

Still not modelled:
- Host inputs are not compared: 4246 on Xcode 26, 4250 on Xcode 27.
- 54 project values on `-sdk` captures reference a setting the oracle does not show, so they are not compared, as in INIX-550.
- Nuke's `platform=macOS` capture is its own macOS, so Nuke has no Mac Catalyst cell. Kingfisher-Demo is the second Mac Catalyst target instead.
- ReactiveSwift's targets would be a cleaner per-platform set, but ingest refuses the project: it needs `Carthage/Checkouts/xcconfigs`, a submodule, and the sandbox rules clone without submodules.
- Linked run paths (section 6) match both run-path oracles, which cover Debug, iphonesimulator only.
  - Release: `@loader_path` without PackageFrameworks follows SwiftPM 6.4.1's source and is not checked against an oracle.
  - Xcode 26's SwiftPM: that it imparts no `@loader_path` comes from the Xcode 26.0 oracle; its source is not public.
  - CI: `swb_rules_check.py` checks the swift-build lines of this rule, but not the SwiftPM lines, because CI fetches swift-build only.

## 2. Xcode 27 platform Info.plists on Linux (item 1)

`scripts/sdk/lazy_xcode.py plists --out DIR --pin xcode-27.1-cirrus --app Xcode_27.1.app` reads the public Cirrus tart image lazily. The pin is `xcode_images.STABLE`, build 27A9275, manifest `sha256:2e0dce09…`. It writes only `<Platform>.platform/Info.plist` for the 9 platforms, plus `meta/version.plist`. It downloaded 13.6 GB into memory (38 layer loads) and wrote 10 files. Nothing came from the Mac.

The tree `downloads/xcode-27-cirrus/sdks` is not Apple's for three platforms:
- Its iPhoneOS, iPhoneSimulator and MacOSX `Info.plist` files carry `ALTERNATE_LINKER = lld`, `CODESIGN = true`, `CLANG_RESOURCE_DIR` and `SWIFT_RESOURCE_DIR`. These were written for the Linux toolchain, not by Apple.
- Its other six platform plists are the same as Apple's.

Apple's 27.1 plists and the 27.0 ones (`--pin xcode-27-cirrus`, 27A266a, the oracle's build) have the same `DefaultProperties` on all 9 platforms. Only `Version`, `CFBundleVersion`, `MinimumSDKVersion` and `DTPlatformVersion` differ, and only on iPhoneOS and iPhoneSimulator. So the stable pin's plists stand for the Xcode 27.0 oracle; a run with the 27.0 plists gives the same counts.

Hashes and the `DefaultProperties` are in `artifacts/inix-561-xcode27-platform-plists.json`. The plists are in `.data/DynacomSolutions/iNIX/inix-561/platform-plists-27.1`.

## 3. Built-ins beyond Alamofire (item 2)

`builtins_compare.py` now compares 46 cells, Debug and Release:
- Alamofire's 5 framework targets (10 SDK cells, as in INIX-550);
- Nuke's multiplatform framework `Nuke`, on 9 SDKs: iOS, iOS Simulator, macOS, tvOS, tvOS Simulator, watchOS, watchOS Simulator, visionOS and visionOS Simulator;
- Kingfisher-Demo, an iOS application, on iphoneos, iphonesimulator and Mac Catalyst;
- SwiftLint, the aggregate target of SwiftyJSON, on macosx.

That is a second target for every platform and for Mac Catalyst. It adds an application product type and an aggregate target.

Two rules came from the new cells:
- **A setting that names itself.** `__IS_NOT_SIMULATOR = "$(__IS_NOT_SIMULATOR$(LLVM_TARGET_TRIPLE_SUFFIX:identifier):default=YES)"` (`DarwinProductTypes.xcspec:51`) names itself on a device, where the suffix is empty. In swift-build a reference to the setting being evaluated is an inheritance lookup (`SWBMacro/MacroEvaluationScope.swift:385-386`). `resolve_layers` now records the value below for such a setting (`Env.inherited`), and `fold` reads it. On the Kingfisher-Demo device cells, this closed `__IS_NOT_SIMULATOR` and `PROVISIONING_PROFILE_REQUIRED` (4 differences per Xcode).
- **Every platform's deployment target default.** swift-build pushes the default of every platform it knows on a target's platform table (`Settings.swift:2486-2492`, `PlatformRegistry.defaultDeploymentTargets`, `PlatformRegistry.swift:375-384`): the default SDK variant's `DefaultDeploymentTarget` for each `DeploymentTargetSettingName` the platforms agree on, in canonical form. `swb_builtins.deployment_target_defaults` gives this from the `--sdk-data` SDKs. It closes `TVOS_`, `WATCHOS_` and `XROS_DEPLOYMENT_TARGET` on SwiftLint. It also closes `DRIVERKIT_DEPLOYMENT_TARGET` everywhere, which INIX-550 had refused as closed Xcode behaviour.

## 4. PBXAggregateTarget (item 3)

`ingest.py` now plans aggregate targets as well as native ones. swift-build gives an aggregate target the same layers with these differences:
- It has no product type (`addTargetProductSettings` returns when the target is not a `StandardTarget`, `Settings.swift:3211-3213`).
- It has no `$(BUILT_PRODUCTS_DIR)` on the search paths (`:4972`).
- `EAGER_COMPILATION_ALLOW_SCRIPTS` is NO (`:2372-2375`).

An aggregate target has no compile or link step. Its phases are reported as for a native target: a Run Script is `needs_migration`. Plan targets now carry `isa`.

The 4 SwiftLint `platform=macOS` captures (Debug and Release, generic and host) are now destination choices that agree with xcodebuild. The scheme's other destinations are refusals that agree. SwiftLint's `-sdk` captures now compare, which also brings `no_oracle_target` to 0.

`to_pif.py` already wrote aggregate targets (`type: aggregate`). Its results on the corpus are unchanged: `corpus-linux.json` differs from main only in SwiftyJSON's SwiftLint, which is now `mapped`.

## 5. to_pif.py and corpus_build.py on main (item 4)

On ea1c5c84 plus this branch:
- `to_pif.py --self-test`: `self-test ok`.
- `corpus_build.py --only stats` uses the INIX-537 recipe (`make_swift_sdk.py`, `make_developer_dir.py --standins`, `swbuild_sandboxed.sh`, no network, unprivileged). It gives `stats__Stats.xcodeproj LaunchAtLogin built`. `Stats` fails at its PlistBuddy Run Script, as in INIX-537.
- The `examples/xcodeproj-multi` fixture gives `MultiApp built` and `MultiPkgApp built`.

## 6. Linked run paths (INIX-546 finding)

INIX-546 (PR #560) found three run paths in Xcode 27's capture of the fixture `App` that `ingest.py` did not model:
- `-Xlinker -rpath -Xlinker @loader_path`, new in Xcode 27;
- `LC_RPATH /usr/lib/swift`;
- `<build>/PackageFrameworks`.

All three are now ported. A link step's new `linked_run_paths` is the LC_RPATH list in order, and `linked_run_paths_rules` says which rule gave each entry. `run_paths` stays `LD_RUNPATH_SEARCH_PATHS`. The model has three parts:
1. **`/usr/lib/swift`** comes from swift-build, not from swiftc as INIX-301 assumed. The link uses `clang` as the driver and passes it explicitly. `computeRPaths` (`LinkerTools.swift:411-430`) puts it first when the link uses Swift and the platform has Swift in the OS (`SwiftOSRuntimeMinimumDeploymentTarget`). One of these must also hold:
   - the deployment target is below Swift in the OS (10.15 for macOS, `PlatformRegistry.swift:266-274`);
   - it is below `SwiftConcurrencyMinimumDeploymentTarget` (the user default is on, `UserDefaults.swift:291-292`);
   - it is below `SwiftSpanMinimumDeploymentTarget`, unless `DISABLE_SWIFT_SPAN_COMPATIBILITY_RPATH` is set. swift-build sets it only for Xcode builds up to 17A1 (`Settings.swift:150-151`).

   The fixture targets iOS 17.0 and the Span minimum is 26.0, so on both Xcodes the rule that fires is `swift_span`. The thresholds come from `--sdk-data`.
2. **`@loader_path`** is `$(RPATH_ORIGIN)` (`SWBUtil/ProcessInfo.swift:409-413`). SwiftPM's PIF imparts it to the clients of a package module (swift-package-manager 6.4.1, `SwiftBuildSupport/PackagePIFProjectBuilder+Modules.swift:897-910`, `addLocalRpaths` default `.always`, `PackagePIFBuilder.swift:239`). Xcode 26's SwiftPM does not impart it: the Xcode 26.0 oracle has no `@loader_path`. So ingest adds it for `--xcode-version` 27 and later, and also when no version is given (the stable lane).
3. **`$(BUILT_PRODUCTS_DIR)/PackageFrameworks`** is imparted by the same SwiftPM code, in Debug only. It is on both Xcodes.

`scripts/xcodeproj-ingest/runpath_check.py` builds the workflow's two variants of the fixture: `main.swift`, and an `@main` `Entry.swift`. It compares their `linked_run_paths` with the decoded oracle lists in `docs/research/evidence/inix-561/runpath-xcode26.json` (run 39635991919) and `runpath-xcode27.json` (run 40913990366):
- `runpath_check: Xcode 26.0 Build version 17A324 (run 39635991919), 2 variants, 0 differences`
- `runpath_check: Xcode 27.0 Build version 27A266a (run 40913990366), 2 variants, 0 differences`

The oracle link lines carry the same three `-Xlinker -rpath` arguments, in the same order. `selftest.py` checks the same lists offline with stub SDK data.

## 7. Corpus result

`corpus_compare.py`, on both Xcodes:

| | Main (ea1c5c84) | This branch |
|---|---|---|
| Cells | 1298 | 1306 |
| Cells by destination | 434 | 438 |
| Settings compared | 90310 | 90722 |
| Differences | 0 | 0 |
| Destination choice agreeing | 166/166 | 170/170 |
| Destination refusals agreeing | 770/770 | 786/786 |
| Choices of unplanned targets | 4 | 0 |
| `no_oracle_target` | 24 | 0 |

`swb_rules_check.py` now checks 75 source lines and 20 spec lines, with 0 missing, against the checkout and against the installed bundles.

Artefacts (`docs/research/artifacts/`):
- `inix-561-compare-xcode26.json` and `inix-561-compare-xcode27.json`;
- `inix-561-builtins-xcode26.json` and `inix-561-builtins-xcode27.json`;
- `inix-561-builtins-before-xcode26.json` and `inix-561-builtins-before-xcode27.json`;
- `inix-561-corpus-linux.json`;
- `inix-561-xcode27-platform-plists.json`.
