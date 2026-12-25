# INIX-555: `inix build` for any .xcodeproj or .xcworkspace

Task: 3.INIX-555. Date 2026-10-30. Follows 3.INIX-537 (`inix-537-corpus-builds.md`, #556), whose section 6 follow-up 1 this is. The work started on `inix-537`, before #556 merged; after #556 merged, `origin/main` was merged into the branch. No claim of complete Xcode compatibility is made here.

## 1. Gaps first

- **Against Xcode 26.0 the Info.plist of every fixture app differs in one key besides the version keys: `UILaunchScreen`.** For `INFOPLIST_KEY_UILaunchScreen_Generation = YES`, Xcode 26.0 (17A324) writes `UILaunchScreen = {UILaunchScreen = {}}`, a nested dictionary. Xcode 27.0 (27A266a) and the Linux build both write `UILaunchScreen = {}`. The Linux path builds against the Xcode 27 SDKs and the Swift Build that matches them, so it reproduces Xcode 27. It has no Xcode 26 mode. Bundle paths are equal with both Xcode versions. The other keys that differ from Xcode 26 name the Xcode and the SDK of the build (`DT*`), and `BuildMachineOSBuild` is written by Xcode alone (section 4). An Xcode 26 lane (the 26 SDKs plus the nested key) would be a follow-up row. Done in 3.INIX-568 (`inix-568-xcode-lanes-scheme-actions.md`).
- **The lab scaffolds have no Xcode project.** `examples/ios-ipados-lab`, `macos-lab`, `tvos-lab`, `watchos-lab` and `visionos-lab` are built by their own `scripts/*/run.py`, which call swiftc and clang directly. The generic recipe needs an `.xcodeproj` or `.xcworkspace`, so it was run on every Xcode project fixture instead: `xcodeproj-multi` (both apps), `xcodeproj-ios-app`, `xcodeproj-fixtures` (through its workspace and scheme) and `xctest-runner-ref` (scheme). The `ios-ipados-lab` recipe is unchanged and is still chosen for that project.
- **`inix build` of `ios-ipados-lab` did not pass here, and this row did not cause that.** Run through the same CLI, `run.py` compiled and linked every slice. Then it stopped at `assert ver["ProductBuildVersion"] == "27A9275"`. Since 5.INIX-518 (#528) the recipe pins the Xcode 27.1 image, and this host's `downloads/xcode-27-cirrus` is still 27.0 (27A266a). 3.INIX-537 and this row both build against 27.0. Since 3.INIX-568 the host tree is 27.1 and the recipe passes.
- **The `xcodeproj-fixtures` workspace scheme `App` fails on Linux**: `Cannot code sign because the target does not have an Info.plist file and one is not being generated automatically`. The fixture's `App` target has no `INFOPLIST_FILE` and no `GENERATE_INFOPLIST_FILE`. That is a fixture property: the 3.INIX-301 oracle built this target only with `CODE_SIGNING_ALLOWED=NO`. Xcode 26.0 and Xcode 27.0 stop with the same error (section 4), and they report it for `Core` too. So the Linux result matches Xcode.
- **One target per build.** A scheme builds its launch target (`LaunchAction` `BuildableProductRunnable`, read by `ingest.py` as `launch_target`), or its only application build entry. Other build entries are built only when the launch target depends on them, and the result names them in `notes`. Scheme pre and post actions do not run, because ingest lists them as `needs_migration`. Workspace-level schemes (`X.xcworkspace/xcshareddata/xcschemes`) are not read. Only shared schemes are used.
- **Signing is ad hoc in the build.** Swift Build's CodeSign task signs with identity `-` through the developer directory's rcodesign stand-in. `adhoc.py` then checks the signature inside the sandbox. With `ipa_dir` (device `ios` or `tvos`) the `.app` is zipped and goes to the existing `sign` stage, which accepts `p12_file`, `provisioning_profile` and `entitlements`. This row did not sign a generic build with a real identity.
- The 3.INIX-537 gaps (section 1 there) still apply: tool coverage of ibtool and actool, Mach-O reading for watchOS stubs, SwiftPM binary artefacts, the PlistBuddy stand-in, and `LINKER_DRIVER = swiftc`.

## 2. What changed

- `inix build --request FILE [--out FILE]` (build-request-v1) is the CLI shape that the other stages use. A request whose `project` ends in `.xcodeproj` or `.xcworkspace` takes the generic recipe. It needs exactly one of `scheme` and `target`. It also takes `platform` and an optional `configuration` (default: the scheme's `LaunchAction` configuration, else Debug). The platforms are `ios`, `ios-simulator`, `macos`, `tvos[-simulator]`, `watchos[-simulator]` and `visionos[-simulator]`. The tool paths (`swift_sdks`, `developer_dir`, `swbuild`, `swift_build`, `host_swift_bin`, `rcodesign`, `bitcode_strip`, `viraptor_actool`, `xcode_version_plist`, `work`) default to `INIX_*` environment variables. `read_only` lists more directories the sandbox may read. Planner: `internal/stages.go` `planXcodeBuild`. Any other project still needs a named recipe.
- `scripts/xcodeproj-ingest/build_project.py` runs the steps:
  1. ingest: `ingest.ingest()` writes `plan.json`;
  2. plan: it selects the scheme or target, the project, the configuration and the triple, and refuses a target whose SDKs do not include the platform;
  3. packages: it writes the SwiftPM PIF in the sandbox;
  4. `to_pif.py`;
  5. `swbuild_sandboxed.sh`;
  6. signing: it runs `adhoc.py` in the sandbox, and with `--ipa-dir` it writes an unsigned `.ipa` for the `sign` stage.

  It writes `result.json` (xcodeproj-build-v1), which holds the product, its sorted bundle paths and its Info.plist.
- `scripts/xcodeproj-ingest/sandboxed_build.py` holds the steps shared with `corpus_build.py`: package PIF, pre-fetch, error extraction, product lookup and target SDKs. `corpus_build.py` now imports them, and its behaviour is unchanged (section 3: the 3.INIX-537 baseline was rebuilt with the `inix-537` snapshot).
- `internal/stage.go`: a chained stage can build its request after the steps ran (`followUp.reqFn`). The `sign` stage reads the `.ipa` name from `result.json`.
- `scripts/xcodeproj-ingest/bundle_compare.py` compares bundle paths and Info.plist with the 3.INIX-537 product or with an oracle job log.
- Mac oracle: `xcodebuild-oracle` suite `fixtures555`, with `runner` `xcode26` (`mac-vm-apple`) or `xcode27` (`[apple-builder, apple-xcode27]`). It runs `scripts/xcodeproj-ingest/oracle555.sh`, which builds the same five fixture apps with `-target` or `-scheme`, for the simulator, arm64, Debug, `CODE_SIGN_IDENTITY=-`.
- `examples/xcodeproj-fixtures/Scripts/gen.sh` is now executable (mode 100755). Its Run Script phase calls it directly. Before, the 3.INIX-301 oracle had to `chmod +x` it.

## 3. Gate: the same bundles as 3.INIX-537

The 3.INIX-537 bundles were rebuilt as the baseline. The baseline used `corpus_build.py` from a snapshot of `origin/inix-537` (`e38ae62b`), with the same SDK bundle, developer directory and sandbox. The `inix build` results were then compared with it using `bundle_compare.py --bundle`.

| Build | `inix build` request | Result | Paths | Info.plist |
|---|---|---|---|---|
| xcodeproj-multi MultiApp | target, ios-simulator, Debug | built | equal (18) | equal |
| xcodeproj-multi MultiPkgApp | target, ios-simulator, Debug | built | equal (6) | equal |
| stats LaunchAtLogin (corpus, in sandbox.sh) | target, macos, Debug | built | equal (8) | equal |

The baseline also reproduced the 3.INIX-537 stats result: `Stats` failed at `/usr/libexec/PlistBuddy`, and `LaunchAtLogin` was built. The stats pin was cloned shallow with git only (`core.hooksPath=/dev/null`, no submodules). On the host it was only parsed (`python3 -I`, cwd `/`). The package PIF, the build and the signature check ran in `sandbox.sh`.

Other `inix build` runs:

| Build | Request | Result |
|---|---|---|
| xcodeproj-ios-app ResApp | target, ios-simulator | built, 22 paths, ad hoc signature checked |
| xctest-runner-ref UIProbe | scheme `UIProbe`, ios-simulator | built, 6 paths |
| xcodeproj-fixtures App | workspace, scheme `App`, ios-simulator | failed: no Info.plist (section 1) |
| xcodeproj-multi MultiApp | target, `ios` (device), `ipa_dir` | built, then the `sign` stage wrote `MultiApp.ipa` (ad hoc) |

## 4. Mac oracles (fixtures only)

Only our fixtures were built on the Mac: `xcodebuild-oracle` with suite `fixtures555`, through `oracle555.sh`. Extracts: `docs/research/artifacts/inix-555-oracle-xcode26-run40974299627.txt` and `inix-555-oracle-xcode27-run40974303582.txt`. Comparisons: `docs/research/artifacts/inix-555-builds.json` (`comparisons`).

- Run 40970423011, Xcode 26.0 (17A324), `mac-vm-apple`. The three `-target` builds passed. The two `-scheme` builds failed with `xcodebuild: error: destination implies architecture, architecture must not also be specified`, so `oracle555.sh` now sets `ARCHS=arm64` for a scheme build.
- Run 40974299627, Xcode 26.0 (17A324), `mac-vm-apple`, with the fixed script. `multiapp`, `multipkgapp`, `resapp` and `uiprobe` built (`rc=0`). `fixture-ws` stopped with `rc=65`: `Cannot code sign because the target does not have an Info.plist file` for `App` and for `Core`.
- Run 40974303582, Xcode 27.0 (27A266a), `[apple-builder, apple-xcode27]`. The results are the same as with Xcode 26: four apps built, and `fixture-ws` stopped with `rc=65` and the same two errors.
- Run 40970429027 (Xcode 27, first script) was cancelled while queued. Run 40974303582 replaced it.

| App | Linux paths | Xcode 27.0 | Xcode 26.0 |
|---|---|---|---|
| MultiApp | 18 | paths equal, Info.plist equal except `BuildMachineOSBuild` | paths equal; Info.plist: `UILaunchScreen` plus the version keys |
| MultiPkgApp | 6 | equal, as above | as above |
| ResApp | 22 | equal, as above | as above |
| UIProbe (scheme) | 6 | equal, as above | as above |
| App (workspace scheme) | - | same failure: no Info.plist | same failure |

The Xcode 26 version keys are `DTPlatformBuild`, `DTPlatformVersion`, `DTSDKBuild`, `DTSDKName`, `DTXcode` and `DTXcodeBuild`. They are 24A430, 27.0, `iphonesimulator27.0`, 2700 and 27A266a on Linux, and 23A339, 26.0, `iphonesimulator26.0`, 2600 and 17A324 in Xcode 26. With Xcode 27 they are equal.

## 5. Reproduce

1. Make the SDK bundle and the developer directory: `make_swift_sdk.py` and then `make_developer_dir.py --standins`, with the Xcode 27 SDKs from the Cirrus image, as in 3.INIX-537 section 7.
2. Write a build-request-v1 file, for example `{"schema": "build-request-v1", "project": "examples/xcodeproj-multi/Multi.xcodeproj", "target": "MultiApp", "platform": "ios-simulator", "work": "W", "swift_sdks": "SDKS", "developer_dir": "DEV", "read_only": ["~/.swiftpm/swift-sdks", "downloads", "toolchains"]}`. Set the other tool paths through `INIX_*`.
3. Run `INIX_REPO=. inix build --request req.json --out stage.json`, then `python3 -I scripts/xcodeproj-ingest/bundle_compare.py --linux W/xcode-build/result.json --bundle REF.app`.
4. Mac: dispatch `xcodebuild-oracle` with `suite=fixtures555` and `runner=xcode26`, then again with `runner=xcode27`. Then run `bundle_compare.py --oracle-log LOG --name multiapp`.
