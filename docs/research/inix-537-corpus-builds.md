# INIX-537: building the public corpus apps on Linux (multi-target PIF writer)

Task: 3.INIX-537. Date 2026-10-30. Follows 3.INIX-520 (`inix-520-xcodeproj-corpus.md`, #531), where every one of the 20 corpus application targets was refused before a PIF existed. No claim of complete Xcode compatibility is made here.

## 1. Gaps first

- **One corpus application target builds on Linux: `LaunchAtLogin` of stats (macOS).** The other corpus app targets fail at a named step or are refused (section 4). No corpus iOS app builds, so no corpus app ran on the iOS 27 simulator.
- The multi-target fixture `examples/xcodeproj-multi` builds on Linux in the sandbox: MultiApp (framework, app extension, synchronized folder, Run Script, template asset catalogue) and MultiPkgApp (local package product). The Linux-built MultiApp runs on the iOS 27.0 simulator (section 5).
- Six targets (Charts ×3, Eureka, SnapKit, SwiftyJSON) first stop where Xcode 27 also stops: their deployment target (8.0 to 12.0, macOS 10.13) is below the SDK's range. Section 5 shows that this is an error in Xcode 27. The last column of the table gives where each one stopped when that check was only a warning.
- Most failures are tool coverage, not the PIF writer: the Linux ibtool stand-in compiles only the 4.INIX-019 subset of storyboards and XIBs (Alamofire, SnapKit, Eureka, Charts, Kingfisher macOS); actool lacks `--launch-image`, tvOS brand assets (`--leaderboard-identifier-prefix`) and verified `--generate-swift-asset-symbol-extensions YES`; Swift Build on Linux cannot read Mach-O, so it cannot copy the WatchKit stub of a watchOS app (`can't determine architectures of binary`); the OpenAppleMacros plugin has no `PreviewsMacros.KitViewMacro` (UIKit `#Preview`, Nuke).
- Some failures need what the sandbox forbids or the pin lacks: SwiftPM binary artefacts are downloads (Sparkle for Maccy and NetNewsWire, SwiftFormat for the lottie Example), Carthage output is not in the pin (lottie CarthageTest), and xcconfig files come from Carthage checkouts or are not in the repository (ReactiveSwift, wikipedia-ios). lottie SizeTest's `airbnb/swift` manifest stops on Linux with `#error`.
- stats `Stats` now compiles and links all its targets; it stops at a Run Script that calls `/usr/libexec/PlistBuddy`, a macOS host tool. Charts `ChartsDemo-macOS` stops in Charts itself: `BarChartDataSet.swift` uses `UIRectCorner` without a UIKit guard. This was not checked on the Mac, because corpus code is never built there.
- `inix build` is not used. Its recipes (`internal/stages.go`, `buildRecipes`) only know `ios-ipados-lab`. A generic `.xcodeproj` recipe needs the Swift SDK copy, the developer directory, the patched Swift Build and the sandbox as inputs. That is follow-up 1. `corpus_build.py` calls `ingest.ingest()`, which is the same code that `inix ingest` runs.
- `LINKER_DRIVER = swiftc` is a Linux override. Apple clang driving ld64.lld does not find the Swift compatibility libraries on Linux (`undefined symbol: _swift_FORCE_LOAD_$_swiftCompatibility56`). So `to_pif.py` passes clang-only linker options through `-Xlinker` (`LD_ONLY`), maps `-w` to `-suppress-warnings`, and sets `CLANG_CXX_LIBRARY = compiler-default`, because swiftc rejects `-stdlib=libc++`. Options outside `LD_ONLY` still fail.
- `to_pif.py` adds a target dependency for each linked or embedded product of the same workspace. That is the behaviour of a scheme build with implicit dependencies. `xcodebuild -target` does not do this: the first Xcode 27 run failed `Unable to resolve module dependency: 'MultiKit'`, and the fixture now has an explicit dependency.

## 2. Sandbox (as approved)

- Pins: `examples/xcodeproj-corpus/pins.json`, re-cloned shallow with no submodules and no hooks under `/var/tmp/inix-537/src`. On the host they were only parsed, by `python3 -I` run from `/` (`ingest.py`, `to_pif.py`, `corpus_build.py`).
- Remote SwiftPM packages were pre-fetched on the host with `git` only, at the revision in `Package.resolved` (`git init`, `fetch --depth 1 <revision>`, `checkout`, plus a tag for the pinned version), with `core.hooksPath=/dev/null` and no submodules. No manifest was evaluated on the host. Version 1 `Package.resolved` files (`object.pins`) are read too.
- **Builds ran in bubblewrap 0.11.2** (`scripts/xcodeproj-ingest/sandbox.sh`): `--unshare-all` with an unprivileged user namespace, so there is no root, `CapEff` is 0 and the network namespace has only `lo`. `/usr` and `/etc` are read-only, `/tmp` and `$HOME` are empty tmpfs, and the only writable directory is the build's own. Docker was not used: its daemon runs as root. Manifest evaluation (SwiftPM's PIF of a wrapper package with every local and pinned package as a path dependency), Run Script phases and every compiler ran inside bubblewrap. Around it is `systemd-run --user --scope` with `IOWeight=10`, `MemoryHigh=8G`, `MemoryMax=12G`, plus `nice -n19`, `timeout 5400` and `taskset` to 12 CPUs. Without the CPU cap, Swift Build starts one compiler per CPU (128 here), the 8G scope throttles, and stats ran into the timeout.
- Only our own fixture was built on the Mac.

## 3. What changed

- `scripts/xcodeproj-ingest/to_pif.py` is now a multi-target workspace writer. It covers:
  - every target of the project and of referenced projects, with target dependencies;
  - product references as `targetReference` build files;
  - Sources, Frameworks, Headers, Resources, Copy Files (Embed Frameworks, Embed App Extensions, any `dstSubfolderSpec`) and Run Script phases;
  - Xcode 16 synchronized folders, with membership exceptions;
  - package products, read from SwiftPM's PIF (`--packages`; the targets of the `INIXPackages` wrapper are dropped);
  - raw build settings and xcconfig base configurations;
  - iOS, macOS, tvOS and watchOS triples.

  A target that cannot be written is dropped unless the built target depends on it. The self-test covers the iOS fixture and the multi fixture: dependencies, the embed phases, synchronized membership, refusal without packages, and package PIF filtering.
- `corpus_build.py` builds every application target of a pin set and writes `corpus-build.json`. `sandbox.sh` and `swbuild_sandboxed.sh` are the sandbox.
- `scripts/swiftbuild`:
  - watchOS and watch simulator platforms in `make_swift_sdk.py` and `make_developer_dir.py`;
  - `ld64-relocatable.sh` turns `-r` prelinks of package targets into `llvm-lib -static`, because ld64.lld cannot write `-r`;
  - a `copypng` stand-in (copy or strip text chunks, no CgBI);
  - the two-step storyboard form of ibtool (`--compilation-directory`, then `--link`);
  - actool: a template AccentColor or AppIcon with no content adds nothing.
- Overrides in `to_pif.py` `DEFAULTS`, each with its reason in the code:
  - `EAGER_LINKING` and `GENERATE_INTERMEDIATE_TEXT_BASED_STUBS` are NO: there is no tapi;
  - `COMPRESS_PNG_FILES` is NO;
  - `ENABLE_USER_SCRIPT_SANDBOXING` is NO: Xcode's `sandbox-exec`; the whole build is already in bubblewrap;
  - `CLANG_CXX_LIBRARY` and `LINKER_DRIVER`, as in section 1.

  The 3.INIX-537 work in progress had set `__DIAGNOSE_INVALID_DEPLOYMENT_TARGET_AS_ERROR = NO`. It is removed: Xcode 27 also stops on a deployment target below the SDK's range (section 5).

## 4. Result per application target (Linux, sandboxed)

Evidence: `docs/research/artifacts/inix-537-corpus-build.json` (schema `xcodeproj-corpus-build-v1`). 24 rows, 22 application targets and 2 projects refused at ingest.

| Project | Target | Platform | Result | First stop (Linux) | Next stop with the deployment check as a warning |
|---|---|---|---|---|---|
| Alamofire | iOS Example | iOS sim | failed | ibtool stand-in: ValueError: only plain view controllers are supported inside a tab bar or split view controller |  |
| Alamofire | watchOS Example WatchKit App | watchOS sim | failed | unable to create tasks to copy stub binary: can't determine architectures of binary: $W/dev/Platforms/WatchSimulator.platform/Developer/SDKs/WatchSimulator27.0.sdk/Librar |  |
| Charts | ChartsDemo-iOS | iOS sim | failed | The iOS Simulator deployment target 'IPHONEOS_DEPLOYMENT_TARGET' is set to 12.0, but the range of supported deployment target versions is 15.0 to 27.0.x. | ibtool stand-in: ValueError: unsupported button type None |
| Charts | ChartsDemo-iOS-Swift | iOS sim | failed | The iOS Simulator deployment target 'IPHONEOS_DEPLOYMENT_TARGET' is set to 12.0, but the range of supported deployment target versions is 15.0 to 27.0.x. | ibtool stand-in: ValueError: unsupported element <slider> |
| Charts | ChartsDemo-macOS | macOS | failed | The macOS deployment target 'MACOSX_DEPLOYMENT_TARGET' is set to 10.13, but the range of supported deployment target versions is 12.0 to 27.0.x. | cannot find type 'UIRectCorner' in scope |
| Eureka | Example | iOS sim | failed | The iOS Simulator deployment target 'IPHONEOS_DEPLOYMENT_TARGET' is set to 11.0, but the range of supported deployment target versions is 15.0 to 27.0.x. | ibtool stand-in: ValueError: no top-level view |
| Kingfisher | Kingfisher-Demo | iOS sim | failed | unsupported --generate-swift-asset-symbol-extensions (absent, the tool default is YES): only NO (the Swift Build default) is verified against Xcode 26.0 (INIX-122) |  |
| Kingfisher | Kingfisher-tvOS-Demo | tvOS sim | failed | unsupported option --leaderboard-identifier-prefix (INIX-078 stand-in) |  |
| Kingfisher | Kingfisher-macOS-Demo | macOS | failed | unsupported app icon for platform macosx: only the legacy iOS .appiconset is supported |  |
| Kingfisher | Kingfisher-watchOS-Demo | watchOS sim | failed | unable to create tasks to copy stub binary: can't determine architectures of binary: $W/dev/Platforms/WatchSimulator.platform/Developer/SDKs/WatchSimulator27.0.sdk/Librar |  |
| lottie-ios | Example (Multiplatform) | iOS sim | failed | SwiftPM did not write a PIF: error: failed downloading 'https://github.com/calda/SwiftFormat-nightly/releases/download/2025-12-20/SwiftFormat.artifactbundle.zip' which is |  |
| lottie-ios | SizeTest | iOS sim | failed | SwiftPM did not write a PIF: error: Invalid manifest (compiled with: ["<data-dir>/downloads/swift-6.4.1/swift-6.4.1-R |  |
| lottie-ios | CarthageTest | iOS sim | failed | There is no XCFramework found at '$W/src/lottie-ios/script/test-carthage/Carthage/Build/Lottie.xcframework'. |  |
| Maccy | Maccy | macOS | failed | SwiftPM did not write a PIF: error: failed downloading 'https://github.com/sparkle-project/Sparkle/releases/download/2.10.0/Sparkle-for-Swift-Package-Manager.zip' which i |  |
| NetNewsWire | NetNewsWire | macOS | failed | SwiftPM did not write a PIF: error: failed downloading 'https://github.com/sparkle-project/Sparkle/releases/download/2.9.5/Sparkle-for-Swift-Package-Manager.zip' which is |  |
| NetNewsWire | NetNewsWire-iOS | iOS sim | failed | SwiftPM did not write a PIF: error: failed downloading 'https://github.com/sparkle-project/Sparkle/releases/download/2.9.5/Sparkle-for-Swift-Package-Manager.zip' which is |  |
| Nuke | NukeTestsHost | iOS sim | failed | OpenAppleMacros: Could not find macro 'KitViewMacro' in module 'PreviewsMacros' (from macro 'Preview') |  |
| Nuke | NukeDemo | iOS sim | failed | OpenAppleMacros: Could not find macro 'KitViewMacro' in module 'PreviewsMacros' (from macro 'Preview') |  |
| ReactiveSwift | (project) | - | refused | ingest: a file the project needs is not there: $W/src/ReactiveSwift/Carthage/Checkouts/xcconfigs/Base/Configurations/Debug.xcconfig |  |
| SnapKit | Example-iOS | iOS sim | failed | The iOS Simulator deployment target 'IPHONEOS_DEPLOYMENT_TARGET' is set to 11.0, but the range of supported deployment target versions is 15.0 to 27.0.x. | ibtool stand-in: ValueError: only custom generic grey colours are supported |
| stats | Stats | macOS | failed | Run Script: /usr/libexec/PlistBuddy: No such file or directory |  |
| stats | LaunchAtLogin | macOS | built | - |  |
| SwiftyJSON | Example | iOS sim | failed | The iOS Simulator deployment target 'IPHONEOS_DEPLOYMENT_TARGET' is set to 8.0, but the range of supported deployment target versions is 15.0 to 27.0.x. | unsupported option --launch-image (INIX-078 stand-in) |
| wikipedia-ios | (project) | - | refused | ingest: a file the project needs is not there: $W/src/wikipedia-ios/Configurations/OpenSourceDebug.xcconfig |  |

## 5. Mac oracles (our fixture only)

- `xcodebuild-oracle`, suite `multi537`, Xcode 27.0 (27A266a), `[apple-builder, apple-xcode27]`.
  - Run 40882724845 used the first fixture. MultiPkgApp stopped with `The iOS Simulator deployment target 'IPHONEOS_DEPLOYMENT_TARGET' is set to 12.0, but the range of supported deployment target versions is 15.0 to 27.0.x`, so the override is removed and the fixture uses 15.0. MultiApp stopped at `Unable to resolve module dependency: 'MultiKit'`, because `-target` builds no implicit dependencies; the fixture now has an explicit one.
  - Run 40882724845 also ran actool on the template catalogue (an empty AccentColor and an AppIcon with no images): no `Assets.car` and partial plist `{}`, with `--generate-swift-asset-symbol-extensions` NO and YES alike. The stand-in now passes no `--app-icon` for an icon set without images. Before that, viraptor wrote `CFBundleIcons` that Xcode does not write.
  - Run 40920604391 used the fixed fixture. Both apps build (`rc=0`), and the Run Script ran (`run script ran for MultiApp`).
    - Xcode's `MultiApp.app` has the same 17 paths as the Linux build: `Frameworks/MultiKit.framework`, `PlugIns/MultiExt.appex`, each with `_CodeSignature`, and no `Assets.car`.
    - `otool -L` gives `@rpath/MultiKit.framework/MultiKit` in both.
    - The `Info.plist` keys and values are equal, except `BuildMachineOSBuild`, which Xcode alone writes because it is the macOS host build.
    - The run showed that the Linux build also wrote `NSAccentColorName` for the empty template colour set, which Xcode does not. That is fixed in the stand-in. The committed runtime artefact predates that fix and still carries the key.
- `runtime-sim`, runner `xcode27`, cell `ios27-sim-multiapp-537`: the Linux-built `MultiApp.app` (`examples/runtime-artefacts/MultiApp-iphonesimulator-arm64.zip`) on the iOS 27.0 simulator, with assertions api and lifecycle, `--alive 5`.
  - Run 40896548402: dyld `Library not loaded: /Library/Frameworks/MultiKit.framework/MultiKit`. The fixture framework lacked the template's `DYLIB_INSTALL_NAME_BASE = @rpath`.
  - Run 40909277049: the app exited at once with no crash report. It had no UIScene lifecycle, which iOS 27 requires, so the fixture now uses a scene delegate. Run 40909277049 also tried a `runtime.py` host-pid check, which showed the process was really gone; that change was reverted.
  - Run 40920561938, artefact sha256 `bde9b1b5b0d749d2f4e325157e2b28a906eaefac875327ca591095c74d3ef10e`: **pass**. The record is `{"os_version": "iOS 27.0 27.0", "device_model": "iPhone 17 (simulator)", "asserts": {"lifecycle": "pass", "api": "pass"}}`. The app launched with MultiKit.framework from `@rpath` and was still running after 5 s.

## 6. Follow-ups

1. An `inix build` recipe for a generic `.xcodeproj`, wrapping `corpus_build.py` and its inputs. Done in 3.INIX-555 (`inix-555-inix-build-xcodeproj.md`).
2. ibtool stand-in coverage for the corpus storyboards and XIBs: tab bar and split view controllers with custom children, custom colours, button types, sliders, image catalogue references, and macOS XIBs.
3. actool: `--launch-image`, tvOS brand assets, macOS app icons, and `--generate-swift-asset-symbol-extensions YES` checked against Xcode 27 on a non-empty catalogue.
4. A Mach-O reader for Swift Build on Linux (patch), for the WatchKit stub copy of watchOS apps. Done in 3.INIX-553 (`inix-553-watchkit-stub.md`): the corpus watchOS targets now stop at actool or at the deployment target.
5. `PreviewsMacros.KitViewMacro` in OpenAppleMacros (UIKit `#Preview`).
6. Offline SwiftPM binary artefacts: pre-fetch the `binaryTarget` zip by URL and checksum on the host, as is done for git pins.
7. A PlistBuddy stand-in bound at `/usr/libexec/PlistBuddy` inside the sandbox.
8. The clang linker driver on Linux, with the Swift compatibility libraries on its search path, so the `LD_ONLY` mapping can go.

## 7. Reproduce

1. Run `scripts/swiftbuild/make_swift_sdk.py` and then `make_developer_dir.py --standins` (the Xcode 27 SDKs from the Cirrus image).
2. Clone the pins under `SRC/<name>`.
3. Run `python3 -I scripts/xcodeproj-ingest/corpus_build.py examples/xcodeproj-corpus/pins.json SRC OUT --sdks SDKS --pkgs PKGS --ro DIR ...` from `/`. It needs the environment of `swbuild_sandboxed.sh` and `SWIFT_BUILD_BIN` set to the patched `swift-build`.
4. For the fixture, run the same command with `examples/xcodeproj-multi/pins.json examples`.
5. Mac: dispatch `xcodebuild-oracle` with `suite=multi537`, and `runtime-sim` with `runner=xcode27 only=ios27-sim-multiapp-537`.
