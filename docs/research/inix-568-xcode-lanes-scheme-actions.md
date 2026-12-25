# 3.INIX-568: Xcode 26 lane, Xcode 27.1 on the host, scheme actions and workspace schemes for `inix build`

Task: 3.INIX-568. Date 2026-10-30. Follows 3.INIX-555 (`inix-555-inix-build-xcodeproj.md`, #567). No claim of complete Xcode compatibility is made here.

## 1. Gaps

- **Scheme actions get a stated subset of Xcode's environment, and nothing of the host.** Xcode 26.0 and 27.0 give an action with an EnvironmentBuildable about 1600 and 1700 variables: every build setting of that target, the scheme variables, and the whole environment of the caller (the runner's `GITHUB_*`, `SSH_*`, `KUBERNETES_*`). `inix build` gives 49: the scheme variables, the settings that ingest resolves without a `$` reference, and the build locations (section 3). On both lanes every variable name it gives is also one that Xcode gives. A script that reads another setting (for example `INFOPLIST_PATH` or `CODESIGNING_FOLDER_PATH`) finds it unset.
- **Scheme actions cannot write to the sources.** They run in `sandbox.sh` like the build. The derived data folder is the only writable folder, and the sources are read only. Xcode lets an action write anywhere the user can.
- **Only the shells `/bin/sh`, `/bin/bash`, `/bin/zsh` and `/usr/bin/env` run.** An action with any other `shellToInvoke` is refused, with that reason in the result, and is not run.
- **Only the build action's pre- and post-actions run.** The pre- and post-actions of Test, Launch, Profile, Analyze and Archive are not read.
- **Post-actions after a failed build are not run.** Xcode's behaviour there was not checked: the one fixture whose build fails (`fixture-ws`) has a post-action that leaves no trace.
- **The Xcode 26 lane models one Swift Build difference: the nested `UILaunchScreen`.** That and the `DT*` keys are the only Info.plist differences between Xcode 26.0 and 27.0 across the six fixture apps (section 4). Other differences between the Swift Build of Xcode 26 (6.2) and the one used here (6.4.1) are not modelled. They did not show in these fixtures.
- **The host's `downloads/xcode-27-cirrus` now holds Xcode 27.1.** Since 5.INIX-518 (#528) every Linux cell expects the stable pin there. The tree entries now link to `downloads/xcode-27.1-cirrus`. Xcode 27.0 was moved to `downloads/xcode-27.0-cirrus`, with a README that says how to undo the change (section 5). A worker that built from this path before today built against 27.0. A worker that builds from it now builds against 27.1.
- **`darwin_bundle.py` changed, so the CI `xcode-inputs` key changes** (`xcode_images.py` changed too). The `toolchain inputs` job rebuilds and pushes the inputs bundle once. Without `--clang-include` the bundle is the same as on main.

## 2. Changes

- **Xcode lanes** (`build_project.py` `xcode_lane`):
  - The Xcode that a build reproduces is the major version in `xcode_version_plist` (26 or 27).
  - The SDK for the platform in `swift_sdks` must have the same major version. A 26 SDK with the 27 version plist is refused, and the reverse too. Other majors are refused.
  - The result records `xcode` (major, version, build and SDK version). `to_pif.py` gets `--xcode-major`.
- **Xcode 26 Info.plist rule** (`to_pif.py` `xcode26_launch_screen`). It applies to each target that generates its Info.plist with `INFOPLIST_KEY_UILaunchScreen_Generation = YES`, as ingest resolves the settings:
  - Generation of that key is turned off.
  - INFOPLIST_FILE points at a generated plist, made of the target's own Info.plist file (if any) plus `UILaunchScreen = {UILaunchScreen = {}}`.
  - Swift Build then merges every other generated key as before.
  - A target is left as it is when its INFOPLIST_FILE has a `$` reference or already sets `UILaunchScreen`. A note says why.
- **26 lane inputs:**
  - `xcode_images.py` pin `xcode-26-cirrus`: `ghcr.io/cirruslabs/macos-tahoe-xcode:26` at `sha256:49c83cf0...eaa95`, Xcode 26.0 17A324.
  - `darwin_bundle.py --tree xcode-26-cirrus --clang-include <host clang>/include` builds the base bundle from that tree.
  - With `--clang-include`, the toolchain's `usr/lib` is a folder of links. `clang/<v>/include`, and the `clang` entry of `swift` and `swift_static`, lead to the host clang's builtin headers, as in the xtool bundle. Swift Build reaches them as `$(SWIFT_RESOURCE_DIR)/clang`. The host clang 21 cannot build Apple clang 17's `arm_neon.h` (`incompatible constant for this __builtin_neon function`).
- **Two more `darwin_bundle.py` faults showed on the 26 lane. 11.INIX-559 (#582) fixed both on main first, and this branch now uses its fixes:**
  - `toolset/bin/llvm-lib` was LLVM's COFF librarian. Every static library link failed (`not a COFF object`; seen as `Greeter.o` of MultiPkgApp). It is now `llvm-libtool-darwin`.
  - The platform Info.plist lacked the xtool defaults. Without SWIFT_RESOURCE_DIR, Swift Build passed no `-resource-dir`, and the host Swift's `dispatch/module.modulemap` clashed with the SDK's (`redefinition of module 'Dispatch'`).
  - This branch first fixed the second fault in `make_developer_dir.py`. That change was dropped at the merge.
- **Workspace-level schemes** (`ingest.py` `workspace_schemes`):
  - Schemes are read from `WS/xcshareddata/xcschemes` (shared) and `WS/xcuserdata/*/xcschemes` (per user, listed as unsupported) into the plan's `workspace_schemes`.
  - Each scheme has the project of its launch target (`project`, from `ReferencedContainer`) and the target name from that project's objects.
  - `build_project.py` looks a scheme up in both lists. A name defined in a project and in the workspace is refused as ambiguous.
- **Scheme actions:**
  - `ingest.parse_scheme` records each action's `shell` (`shellToInvoke`, default `/bin/sh`) and `environment_target` (EnvironmentBuildable).
  - `build_project.py` runs the build pre-actions before swbuild and the post-actions after a successful build. Each runs in `sandbox.sh` as `env -i ... SHELL SCRIPT_FILE` in the sandbox's `/tmp`.
  - A pre-action that exits non-zero fails the build before anything is built (`stage: scheme_action`).
  - A post-action that exits non-zero fails it after the product was built. The result keeps the product's paths and Info.plist, as Xcode keeps the product.
  - Logs go to `WORK/scheme-actions/`. `swbuild_sandboxed.sh` keeps the derived data folder when `INIX_KEEP_DD` is set, so what a pre-action wrote there stays.
- **`bundle_compare.py`:**
  - The `DT*` keys are excused only when the Linux build's lane is not the oracle's Xcode.
  - `--action-env FILE --oracle-log LOG --name NAME-scheme-STAGE-env.txt` compares an action's record with Xcode's: the recorded values (paths compared below the source folder or the derived data folder), the working directory, whether the product was there, and whether every Linux variable name is one that Xcode gives.
- **`build_project.py`** always creates `--pkgs`, which is bound read only in the sandbox. Without it, bwrap failed for a target without packages.
- **Fixtures:** `examples/xcodeproj-multi/Multi.xcworkspace` has three workspace-level schemes for MultiApp:
  - `MultiAppActions`: a pre- and a post-action with MultiApp as EnvironmentBuildable. Each writes the variable names, 22 chosen values and its working directory to `$OBJROOT/scheme-STAGE-env.txt`. The post-action also writes whether the product is there.
  - `MultiAppFailPre`: a pre-action that runs `exit 3`.
  - `MultiAppFailPost`: a post-action that runs `exit 4`.
- **`oracle555.sh`** builds these three as `multiws`, `multiws-failpre` and `multiws-failpost`, and prints the action records.
- **`cmd/build.go`** help text names workspace schemes, scheme actions and the lanes.

## 3. Scheme actions: what Xcode does

From the oracle runs (section 4). Xcode 26.0 and 27.0 behave the same way:
- Xcode runs an action as `/bin/sh -c $TMPDIR/SchemeScriptAction-XXXXXX.sh`, with `$TMPDIR` as the working directory.
- It sets `SCHEME_NAME`, `SCHEME_ACTION_NAME`, `WORKSPACE_PATH` and `RUN_DESTINATION_*`. With an EnvironmentBuildable it also sets that target's build settings.
- A failing pre-action fails the build with nothing built: `Run custom shell script 'Fail'`, `** BUILD FAILED **`, rc 65.
- A failing post-action fails the build after the product was built: `Run custom shell script 'Fail after build'`, rc 65, all 18 bundle paths present.
- In run 41050038202 the scheme had a recording pre-action, a failing pre-action and a recording post-action. No post-action record was written.

What `inix build` sets:
- `SCHEME_NAME`, `SCHEME_ACTION_NAME`, `WORKSPACE_PATH` (for a workspace) and `RUN_DESTINATION_DEVICE_PLATFORM_NAME`.
- For an EnvironmentBuildable, the target's resolved settings plus:
  - `ACTION=build`, `CONFIGURATION`, `TARGET_NAME`, `PROJECT_NAME`, `PRODUCT_NAME`, `PLATFORM_NAME`, `EFFECTIVE_PLATFORM_NAME`, `SDK_NAME`, `SDKROOT`;
  - `SRCROOT`, `PROJECT_DIR`, `PROJECT_FILE_PATH`;
  - `SYMROOT`, `BUILD_DIR`, `BUILD_ROOT` (`DD/Products`), `BUILT_PRODUCTS_DIR` and `TARGET_BUILD_DIR` (`DD/Products/CONFIG-PLATFORM`), `OBJROOT` (`DD/Intermediates.noindex`);
  - `FULL_PRODUCT_NAME`, `WRAPPER_NAME`, `EXECUTABLE_NAME`, `ARCHS`, `XCODE_VERSION_MAJOR`, `XCODE_PRODUCT_BUILD_VERSION`.
- Swift Build's derived data has no `Build/` level. Xcode's has (`DD/Build/Products`), so the paths match below that level.

## 4. Gate

Mac oracle (`xcodebuild-oracle`, suite `fixtures555`, at 059d49ae):
- Run 41062580754: Xcode 26.0 (17A324), `mac-vm-apple`.
- Run 41062585823: Xcode 27.0 (27A266a), `[apple-builder, apple-xcode27]`.
- Extracts: `artifacts/inix-568-oracle-xcode26-run41062580754.txt` and `artifacts/inix-568-oracle-xcode27-run41062585823.txt`. The runner's `export` lines were left out.
- Earlier runs:
  - 41050038202 (Xcode 26.0, at 5ce06caf) had all actions in one scheme. Its failing pre-action failed the build and showed the semantics in section 3.
  - 41050042464 was my own Xcode 27 dispatch at that commit. I cancelled it while it was queued, and redispatched at 059d49ae.

Linux: `inix build` (CLI, build-request-v1) on each lane, compared with `bundle_compare.py`. All results: `artifacts/inix-568-builds.json`.

| Fixture | Lane 26 vs Xcode 26.0 | Lane 27.0 vs Xcode 27.0 |
|---|---|---|
| MultiApp (`-target`) | equal: 18 paths, Info.plist | equal: 18 paths, Info.plist except `BuildMachineOSBuild` |
| MultiPkgApp (`-target`) | equal: 6 paths, Info.plist | equal: 6 paths, Info.plist except `BuildMachineOSBuild` |
| ResApp (`-target`) | equal: 22 paths, Info.plist | equal: 22 paths, Info.plist except `BuildMachineOSBuild` |
| UIProbe (`-scheme`) | equal: 6 paths, Info.plist | equal: 6 paths, Info.plist except `BuildMachineOSBuild` |
| MultiAppActions (workspace scheme) | equal: 18 paths, Info.plist; pre and post records equal | equal: 18 paths, Info.plist; pre and post records equal |
| MultiAppFailPost | build fails at `scheme_action` (`exit 4`); product equal | the same |
| MultiAppFailPre | refused at `scheme_action` (`exit 3`), nothing built; Xcode rc 65, no product | the same |
| Fixture.xcworkspace `App` | fails: `Cannot code sign because the target does not have an Info.plist file`; Xcode rc 65, the same error | the same |

On lane 26 every Info.plist key is equal, including `UILaunchScreen = {UILaunchScreen = {}}` and the `DT*` keys:
- `DTPlatformBuild` and `DTSDKBuild` 23A339, `DTPlatformVersion` 26.0, `DTSDKName` iphonesimulator26.0, `DTXcode` 2600, `DTXcodeBuild` 17A324.
- `BuildMachineOSBuild` is excused, and it was the only key that differed.

Lane 27.0 ran on the committed code with the 27.0 tree (`downloads/xcode-27.0-cirrus`) and the xtool base bundle. After the merge of main (3255389b, which brought 11.INIX-559's `darwin_bundle.py`), both lanes were rebuilt and every fixture, both action records and ios-ipados-lab were run again. The results were the same as in the table and in `artifacts/inix-568-builds.json`.

The action records compare 22 values (`SDK_NAME` included). All are equal on both lanes. The working directory is the temporary folder on both sides, and after the build the product is present on both sides. Linux gives 49 names, all also given by Xcode, which gives 1597 on Xcode 26 and 1705 on Xcode 27.

Between Xcode 26.0 and 27.0 themselves, across MultiApp, MultiPkgApp, ResApp, UIProbe, MultiAppActions and MultiAppFailPost:
- The bundle paths are equal.
- The Info.plists differ only in the six `DT*` keys and `UILaunchScreen`.

**ios-ipados-lab:** `inix build --request` with `project examples/ios-ipados-lab`, `platform ios` and the host's `downloads` (`INIX_DOWNLOADS`, after section 5):
- stage rc 0, conclusion `partial`, which is the recipe's pass: nothing is executed;
- device, simulator and simulator-x86_64 all built and signed;
- 54 negative tests;
- inputs `Xcode 27.1 (27A9275) SDK`.

The Metal step needs `INIX_WINE`, `INIX_METAL_CACHE` and `INIX_7Z`. Without them `metal` stops with `wine not found` and the slices are false.

## 5. SDK trees on this host

Both trees come from the public Cirrus image. Neither came from the Mac or an Apple login.

**Xcode 27.1 (27A9275), `downloads/xcode-27.1-cirrus`:**
- Copied from the 27.1 extraction that 3.INIX-573 made with `lazy_xcode.py` (pin `xcode-27.1-cirrus`, manifest `sha256:2e0dce09...c9d7`; 28.8 GB downloaded).
- `xcode_images.py tree-check` passes (stable pin, 27A9275).
- `sdkextract.py inspect` recomputed every SDK tree hash, equal to the copied `inspect.json`.
- The iPhoneOS 27.1 hash `dbcfba0a...ba18` is the one in the committed evidence (`inix-024-evidence.json` and others).
- `manifest.json` was written from the registry, digest-checked.
- `downloads/xcode-27-cirrus/{sdks,meta,inspect.json,manifest.json,toolchain}` now link here. Its other files (`venv-128`, `platform-dev`, logs) are unchanged.

**Xcode 27.0 (27A266a), kept at `downloads/xcode-27.0-cirrus`:** the former `sdks`, `meta`, `inspect.json` and `manifest.json` of `xcode-27-cirrus`, plus a README that says how to undo the change.

**Xcode 26.0 (17A324), `downloads/xcode-26-cirrus`:**
- `lazy_xcode.py extract --pin xcode-26-cirrus --app Xcode_26.app --layers 48`.
- 100542 files and all nine SDKs at 26.0.
- 13.1 GB downloaded, 40 layer loads, peak RSS 22 GB.
- The in-memory layer LRU decides the cost:
  - With 8 layers, two runs (26 and 27.1) had read 130 and 158 GB after 1 to 2 hours without finishing.
  - With 16 layers, the 26 image had read 69 GB without finishing.
  - With 48 layers, it downloaded 13.1 GB in about 45 minutes.
- No layer cache was written to disk.

## 6. Reproduce

1. **Lane inputs** (`LANE` is the tree under `downloads`):
   1. For lane 26: `darwin_bundle.py --downloads DL --out BASE --tree xcode-26-cirrus --clang-include <swift-6.4.1>/usr/lib/clang/21/include`, then link `OpenAppleMacrosServer` into BASE (as `xcode-inputs.sh pull` does).
   2. For lane 27.0: use the xtool bundle as BASE.
   3. Then run `make_swift_sdk.py --bundle BASE --xcode-sdks DL/LANE/sdks`.
   4. Then run `make_developer_dir.py --standins --xcode-sdks DL/LANE/sdks --xcode-version-plist DL/LANE/meta/version.plist`.
2. **Fixtures:** for each fixture write a build-request-v1 with `swift_sdks`, `developer_dir`, `xcode_version_plist` (`DL/LANE/meta/version.plist`), `packages_dir` and `read_only`. Then run `INIX_REPO=. inix build --request REQ --out STAGE`.
3. **Compare:**
   - Bundles: `bundle_compare.py --linux W/xcode-build/result.json --oracle-log LOG --name NAME`.
   - Actions: `bundle_compare.py --linux .../multiws/xcode-build/result.json --action-env .../dd/Intermediates.noindex/scheme-pre-env.txt --oracle-log LOG --name multiws-scheme-pre-env.txt`.
4. **Mac:** dispatch `xcodebuild-oracle` with `suite=fixtures555`, once with `runner=xcode26` and once with `runner=xcode27`.
