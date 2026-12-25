# 15.813: UnrealBuildTool for Mac under dxrun

Date: 6 Dec 2026, 17:00 ICT (10:00 GMT). Scope: board row 15.813. Follows 15.812 (`inix-unreal-measure-15-812.md`) and the engine supply row 15.827.

Verdict (pass 2, 6 Dec 2026, 12:40 ICT / 05:40 GMT): UBT for Mac builds both a Game target and an Editor target in a cluster pod, with exit code 0. The Game build ends with a signed `.app` that holds a 470 MB arm64 Mach-O. Nothing ran on a Mac. The `.app` step uses stand-ins for `PlistBuddy` and `xcodebuild`, because no real Apple copy of either tool exists in our inputs (see section 6).

Pass 1 (6 Dec 2026, 17:00 ICT) stopped at the `.app` step. Sections 1 to 5 hold pass 1. Section 6 holds pass 2.

## 1. Set-up

- Pod: `agent-run --exec --toolset unreal-5.9 --node <ci-node> --memory 12Gi` (class graphics, 8 CPUs). Scripts: `artifacts/inix-ubt-mac-15-813/scripts/`.
- Engine: Mac UE 5.9 CL 60738873, profile `build`, from the private HoardDB bucket. It holds the Mac third-party libraries, the Mac .NET 10 runtime and the engine source.
- dxrun: built from this branch. It holds the three clean patches from 15.812 (`bsd.c`, `mach.c`, `misc.c`).
- Darwin root: a copy of the iNIX root with real folders for `/usr/bin` and `/Applications/Xcode_27.1.app`. Script: `scripts/mkroot3.sh`.
- Test project: `artifacts/inix-ubt-mac-15-813/project/`. It has one game module that depends on Core, CoreUObject and Engine.

## 2. Steps, results and exit codes

| # | Command (short) | Result |
|---|---|---|
| 1 | `fetch.sh`: `engine-pack.py fetch ...` | `ENGINE_FETCH_OK files=279317`, exit 0. 61 GB on disk. Log: `logs/fetch.tail.txt`. |
| 2 | `ubt.sh 600 -Mode=ValidatePlatforms -Platforms=Mac` with the clean dxrun | Mac engine .NET starts. 31 s. First run: `Mac INVALID`, because the root `plutil` found no Xcode `Info.plist`. With the stand-in `plutil` first in PATH: `Mac VALID`, exit 0. Log: `v3-validate.tail.txt`. |
| 3 | `build.sh` with a Program target (`TargetType.Program`) | `Targets with a unique build environment cannot be built with an installed engine.` (RulesError, rc 8). Use a Game target. |
| 4 | `build.sh` (target `HelloGame Mac Development`, arm64) | UBT starts the compiler. Fails: `clang++` path `/Applications/...` is not on the host. rc 6. |
| 5 | Add `Toolchains/XcodeDefault.xctoolchain/usr/bin` with host LLVM tools to the root | UHT runs (57 s). Compile fails: `no such sysroot directory`. The Linux clang cannot see the Darwin root paths. Log: `b3.tail.txt`. |
| 6 | `xcode-select -p` stand-in prints the host path of the root | Compile starts. Fails: `__config_site file not found`. Clang used its own Linux libc++. Log: `b4.tail.txt`. |
| 7 | Hard-link `clang-23` as `clang` and `clang++` in the toolchain. Link `include/c++/v1` to the SDK and `lib/clang` to the LLVM resource folder | `SharedPCH` (Engine) and `HelloGame.cpp` compile with Apple flags. Link fails: `unknown argument '-dead_strip'`. Log: `b6.tail.txt`. |
| 8 | `ld` bridge script (see section 3) | Link runs. Fails: `ld64.lld: must specify -platform_version`. Log: `b8.tail.txt`. |
| 9 | `ld` translates `-macosx_version_min V` to `-platform_version macos V 27.0` | Link runs against the full engine. One undefined symbol: `___isPlatformVersionAtLeast`. 13.6 s. |
| 10 | `ld` adds `libclang_rt.osx.a` from the Xcode 27.1 toolchain copy | Link passes. `Binaries/Mac/HelloGame`: Mach-O 64-bit arm64, 470 MB. Then `ApplePostBuildSync` fails (section 4). rc 6, 171 s in all. Log: `b9.tail.txt`. |

## 3. What the bridge holds

- dxrun: 3 patches (MIG 3615 `thread_swap_exception_ports`, `kern.memorystatus_level`, `proc_info` flavour 2). UBT now starts with no local patch.
- Root: `xcode-select`, `plutil` and `xcodebuild` stand-ins in `usr/bin`. A tools folder with `clang`, `clang++` (hard links, so clang finds the SDK libc++ and its resource folder), `ld`, `libtool`, `ar`, `lipo`, `strip`, `nm`, `dsymutil`.
- `ld`: a small shell script. It translates `-macosx_version_min`, then runs `ld64.lld` and adds `libclang_rt.osx.a`.
- Paths: the host Linux clang cannot read Darwin root paths. The stand-in `xcode-select -p` therefore prints a host path. UBT then reports "non-standard Xcode". This is harmless.
- Not done: a real `xcrun` stand-in in the root for UBT (UBT did not call it in this path).

## 4. Remaining blockers

1. `ApplePostBuildSync`: the app finalisation step (`AppleToolChain.cs`, "Failed to finalize the .app with Xcode"). UBT writes a stub Xcode project. It calls `/usr/libexec/PlistBuddy` (missing) and then `xcodebuild`, with code signing. UE 5.9 has no switch to skip it. Options: a `PlistBuddy` and `xcodebuild` stand-in that only makes the `.app` folder (about 2 to 3 days), or run UAT BuildCookRun, which may skip the stub project for staged builds (row 15.815).
2. Only Game targets build with the installed engine. A Program target (for example a tool) needs a source engine with a unique build environment. Not tested: the Editor target (`UnrealEditor`), which the cook needs. It compiles many more modules. Prebuilt Mac editor libraries exist in the engine, so a project Editor target should link in the same way. Next step.
3. Speed: UHT took 57 s, the shared PCH and the module compile about 60 s, the link 13 to 90 s. The cook is not tested (rows 15.814 and 15.815).
4. Warnings only: `ld64.lld` cannot find `-lswiftCxx` and the Swift library folder. Not blocking for a pure C++ target.
5. Metal shaders (`xcrun metal`, `metallib`): row 15.814.
6. Disk: the engine needs 61 GB. The shared repository drive had 34 GB free after the fetch. Use a pod volume for repeat runs.

## 5. Clean-up

The engine copy, the project output and the extra roots were deleted from `.data` after this note. Scripts, stand-ins, project sources and log tails stay in `docs/research/artifacts/inix-ubt-mac-15-813/`.

## 6. Pass 2: `.app` step and Editor target

Date: 6 Dec 2026, 12:40 ICT (05:40 GMT). Branch `thomas/docs/ubt-mac-dxrun-15-813-p2`. Same pod class, same dxrun binary (no C change), engine pack fetched again (279317 files, exit 0, about 1 h in two runs because the first run hit the 30-minute background limit).

### 6.1 What ApplePostBuildSync really calls

- `PlistBuddy`: UBT calls `/usr/libexec/PlistBuddy -c "Print :Key" Info.Template.plist` for `CFBundleIdentifier` and `LSApplicationCategoryType` (2 calls each, log `p2-plistbuddy-calls.txt`).
- `xcodebuild`: UBT generates a stub Xcode project (`.xcworkspace` and `.xcodeproj` with an OpenStep `project.pbxproj`). It then runs `$DEVELOPER_DIR/usr/bin/xcodebuild build -workspace ... -scheme HelloGame -configuration Development -destination generic/platform=macOS CODE_SIGN_ALLOW_ENTITLEMENTS_MODIFICATION=YES -allowProvisioningUpdates UE_XCODE_BUILD_MODE=PostBuildSync -hideShellScriptEnvironment`.
- The stub project has 3 build phases: copy resources (assets, launch screen, `UEMetadata`), a shell script that copies the executable and staged data into the `.app`, and a `dsym and strip` script. The last one has `runOnlyForDeploymentPostprocessing = 1`, so Xcode skips it for `build`.
- `UE_BUILD_FROM_XCODE=1` makes `PostBuildSync` return 0 at once, but then no `.app` exists. It is not a fix.
- Real Apple tools: the Xcode 27.1 package in our inputs holds only the toolchain and SDKs. It has no `xcodebuild` and no `PlistBuddy`. They are closed source and cannot run under dxrun from any file we have. Stand-ins are the only route.

### 6.2 The stand-ins (`artifacts/.../standins/`)

- `PlistBuddy` (+ `PlistBuddy.py`): `Print`, `Add`, `Set`, `Delete`, `Clear` on XML or binary plists, Apple output format and error text.
- `xcodebuild` (+ `xcodebuild.py`): reads the real workspace, project and `.xcconfig` chain, resolves the build settings (`CONFIGURATION_BUILD_DIR`, `EXECUTABLE_PATH` and others), runs the phases in order with the real UE shell script, writes `Contents/Info.plist` and `PkgInfo`, then signs the bundle ad hoc with `rcodesign` 0.29.0 and the `Sandbox.Server.entitlements` file.
- Deviation from Apple: asset catalogues are copied, not compiled (no `actool`), so there is no `Assets.car`. Code signing is ad hoc, not a team identity. `rcodesign verify` fails on ad hoc output (the tool says its verify command is unreliable), so proof is `print-signature-info`.
- Root: `scripts/mkroot4.sh` (mkroot3 plus real `usr/libexec`, the translating `ld`, the `clang-23` hard-link fix and `xcodebuild` in the Developer folder).

### 6.3 Results

| # | Command (short) | Result |
|---|---|---|
| 11 | `fetch.sh`, 2 runs | `ENGINE_FETCH_OK files=279317`, exit 0. Log: `p2-f3.tail.txt`. |
| 12 | `build.sh` (Game) with root4 and `PlistBuddy` only | `clang++` missing: the hard link pointed at the `clang` symlink. Fixed by linking `clang-23`. rc 6, 102 s. Log: `p2-c1.tail.txt`. |
| 13 | `build.sh` again | Compile and link pass, `PlistBuddy` works. `xcodebuild` missing in the Developer folder: `Failed to finalize the .app`. rc 6, 251 s. Log: `p2-c2.tail.txt`. |
| 14 | `build.sh` with the `xcodebuild` stand-in | `** BUILD SUCCEEDED **`, `Result: Succeeded`, **rc 0, 223 s** (UBA 144 s: PCH, `HelloGame.cpp`, link, post-build sync). Log: `p2-c3.tail.txt`. |
| 15 | `build-editor.sh` (`HelloEditor Mac Development`) | `Result: Succeeded`, **rc 0, 208 s** (UHT 70 s, 5 actions in 60 s). Output `libUnrealEditor-HelloGame.dylib` (Mach-O arm64 dylib) next to the prebuilt `UnrealEditor`. Log: `p2-e1.tail.txt`. |

Game `.app` proof (`p2-app-tree-and-signature.txt`): `Contents/MacOS/HelloGame` (470 MB Mach-O arm64), `Info.plist` (bundle id `com.YourCompany.HelloGame`, version 5.9.0, min macOS 14.00), `PkgInfo`, `Resources/` and `_CodeSignature/CodeResources`. The signature is `ADHOC`, identifier `com.YourCompany.HelloGame`, with entitlements and DER entitlements slots.

The Editor target builds only the project module as an editor dylib. The installed engine already holds the Mac editor binaries, so UBT does not rebuild `UnrealEditor`. This is the normal UE flow for a project Editor target.

### 6.4 Failure list, ranked

1. Cook is untested: the editor commandlet needs Mach exception ports and Metal shader tools (rows 15.814 and 15.815). The Editor binary was not started in this pass.
2. `xcodebuild` is a stand-in: no `actool` (asset catalogue copied, not compiled), ad hoc signing only. A project with a team identity, provisioning or iOS needs more work.
3. Every UBT run prints `ERROR writing file .../Trace.uba ... (Bad address)`. It is a `write` fault under dxrun. It does not change the result (rc 0). Cause not yet traced.
4. Pod and disk: 61 GB engine on a drive with 36 GB free at the low point. Use a pod volume for repeat runs. The first fetch run hits the 30-minute background limit, so run it with a 2-hour limit.
5. Warnings only: `-lswiftCxx`, `MobileDevice.framework`, `Fab` plugin dependency.

### 6.5 Clean-up

The engine copy, project output, root4 and the fetch work folder are deleted from `.data`. Scripts, stand-ins and log tails stay in `artifacts/inix-ubt-mac-15-813/`.
