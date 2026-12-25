# 15.815: UnrealEditor-Cmd and Mac Cook under dxrun

Date: 8 Dec 2026, 04:25 ICT (7 Dec 2026, 21:25 GMT). Scope: board row 15.815. Follows 15.814 (`inix-metal-dxrun-15-814.md`).

Verdict: partial pass. `UnrealEditor-Cmd -run=Cook -targetplatform=Mac -nullrhi` now boots on Linux under `dxrun`, launches `zenserver` (macOS arm64), opens `ZenLocal` DerivedDataCache, enters `CookCommandlet`, and cooks Mac packages. One `dxrun` blocker was found and fixed in this pass: Darwin SysV semaphore syscalls (`semget`, `semop`, `semctl`, `semsys`).

## 1. Test setup

- Base commit: `origin/main` (`57dc4ea459`, containing PR #1172 with `LDRA`, `machdep.cpu.brand_string`, and case-insensitive APFS `volcap.h`).
- Pod: `agent-run --exec --toolset unreal-5.9 --node <ci-node> --memory 12Gi`.
- Darwin stack: rebuilt `dxrun`, `machbroker`, `lshost-macos` (`notifyhost-macos`), and `wshost-macos` built in scratch under `.data/DynacomSolutions/iNIX/scratch/ue-cook-15-815/`.
- Engine files: streamed `Engine/Binaries/Mac`, `Engine/Binaries/ThirdParty`, `Engine/Build`, `Engine/Config`, `Engine/Shaders`, and `Engine/Content/Internationalization` from the pinned UE 5.9 Mac pack (`manifest-0770f571...`, 474 s). For Probes 5 to 7, platform-independent `Engine/Content` folders were symlinked from `/opt/unreal/5.9/Engine/Content`.

## 2. Probes and results

| # | Command | Result |
|---|---|---|
| 1 | `UnrealEditor-Cmd -nullrhi -unattended -nop4 -nosplash -version` (non-commandlet mode) | Boots through `Object` subsystem, `MacEditor` profile, `Chaos` physics, `DirectoryWatcher`, and `Localization`. Then loops on WindowServer routines `32000` (2,350 calls) and `30378` (2,355 calls) and exits with `SIGSEGV` (`0x8b`). |
| 2 | `UnrealEditor-Cmd -run=Cook -targetplatform=Mac -nullrhi` (before fix) | Reaches `ZenServer` auto-launch. Fails repeatedly with `LogZenServiceState: Warning: Failed creating an SysV semaphore for named event '/tmp/Zen_51_Startup' (err: 78)` (`ENOSYS`). `DerivedDataCacheFactory.cpp:361` then aborts because `ZenLocal` is unreachable (rc 1). |
| 3 | Same with `-ddc=InstalledNoZenLocalFallback` (before fix) | Still attempts `ZenLocal` startup, hits the same `err: 78` SysV semaphore failure, and aborts at `DerivedDataCacheFactory.cpp:361`. |
| 4 | `UnrealEditor-Cmd -run=Cook -targetplatform=Mac -nullrhi` (after SysV semaphore fix) | **Blocker cleared.** `zen` prints version `5.8.16-202606120434-macosx-arm64-release-bfcab99`. `zenserver` installs, creates its SysV startup semaphore, detaches on `http://[::1]:8558` (`status: OK!`), and completes `ZenLocal` init in 7.38 s. Stops in CDO load only because `Engine/Content` assets were absent (`Manipulator.cpp:28`). |
| 5 | Same with `Engine/Content` symlinked | Enters `CookCommandlet` (`Executing Class /Script/UnrealEd.CookCommandlet`), builds Engine basic static meshes (`Plane`, `Cone`, `Cube`, `Sphere`, `Cylinder`), completes `Pre Content Initialisation`, and stops only because no `.uproject` path was given (`GetZenStoreProjectId()`). |
| 6 | `UnrealEditor-Cmd MinCook.uproject -run=Cook -targetplatform=Mac -nullrhi -NoShaderCompile -cooksinglepackage -map=/Engine/Maps/Templates/Template_Default` | Completes `Post Content Initialisation`, computes `GlobalDependenciesHash(Mac)`, writes `METAL_SM5` and `METAL_SM6` `AutogenShaderHeaders.ush`, and queues 165 packages. Stops on `Assertion failed: AllowShaderCompiling()` because `-NoShaderCompile` was passed. |
| 7 | Same without `-NoShaderCompile` (`-MaxShaderCompileWorkers=2`) | Writes `MinCook/Saved/Cooked/Mac/ue.projectstore`, queues `METAL_SM5` shader compilations, and reaches `Cooked packages 4 Packages Remain 187 Total 191` before the session restart stopped the background pod. |

## 3. Root cause and fix

`UnrealEditor-Cmd` uses a System V semaphore named event (`/tmp/Zen_<pid>_Startup`) to synchronise `zenserver` startup on macOS. `dxrun` did not implement Darwin BSD syscalls `DS_semctl` (254), `DS_semget` (255), `DS_semop` (256), or `DS_semsys` (251), so every call returned `-ENOSYS` (`-78`).

Fix:
- Added `scripts/darwinuser/dxrun/sysvsem.h` with Darwin arm64 (`struct dx_darwin_ipc_perm`, 24 bytes, `struct dx_darwin_semid_ds`, 72 bytes, `#pragma pack(4)`) and Linux aarch64 (`struct dx_linux_ipc64_perm`, 48 bytes, `struct dx_linux_semid64_ds`, 88 bytes) ABI definitions, command translation (`dx_semctl_cmd` for `IPC_RMID`, `IPC_SET`, `IPC_STAT`, `GETNCNT`, `GETPID`, `GETVAL`, `GETALL`, `GETZCNT`, `SETVAL`, `SETALL`), and `semid_ds` conversion helpers.
- Added Linux aarch64 syscall numbers `L_semget` (190), `L_semctl` (191), `L_semtimedop` (192), and `L_semop` (193) to `scripts/darwinuser/dxrun/dx.h`.
- Implemented `DS_semget`, `DS_semop`, `DS_semctl`, and `DS_semsys` in `scripts/darwinuser/dxrun/bsd.c`.
- Added deterministic host unit tests in `scripts/darwinuser/sysvsem815_test.c` and `scripts/darwinuser/sysvsem815_test.sh`.

## 4. Verification

- `sysvsem815_test.sh`: rc 0 (`darwin_ds=72, linux_ds=88, 10 cmds + round-trip + live kernel ok`).
- `volcap814_test.sh`, `ldra814_test.sh`, `mktimer949_test.sh`, `netif943_test.sh`, `psynch877_test.sh`: all rc 0.
- Darwin arm64 `semget`/`semctl`/`semop`/`IPC_STAT`/`GETALL`/`SETALL`/`IPC_RMID` probe under rebuilt `dxrun`: `DARWIN_SYSVSEM_OK id=1 v1=7 v2=4 nsems=2 out=10,20` (rc 0).
- Live `UnrealEditor-Cmd -run=Cook -targetplatform=Mac -nullrhi`: `zenserver` launches (`status: OK!`), `ZenLocal` DDC opens, and `CookCommandlet` cooks Mac packages.

## 5. Next steps for row 15.815

1. Wire the `xcrun` stand-in and Metal Toolchain asset (from 15.814) into the `UnrealEditor-Cmd` root so `LogMetalCompilerSetup` finds the Mac Metal toolchain instead of logging `Missing Mac Metal toolchain (macos SDK not found)`.
2. Bound shader worker count (`-corelimit=8` or `Engine.ini`) because `dxrun` reports `Cores=64`, causing `UnrealEditor-Cmd` to target 61 local `ShaderCompileWorker` processes by default.
3. Run a full `BuildCookRun` via `RunUAT.sh` on the sample Unreal project (`SampleGame.uproject`) and compare outputs against the Mac reference run.

## 6. Clean-up

All temporary scratch files, extracted UE 5.9 binaries, logs, and test binaries under `.data/DynacomSolutions/iNIX/scratch/ue-cook-15-815/` are deleted.

## 7. Pass 2: End-to-end SF_METAL_SM6 cook and Darwin AutomationTool BuildCookRun (8 Dec 2026)

Date: 8 Dec 2026, 07:48 ICT (8 Dec 2026, 00:48 GMT). Base commit: `origin/main` (`1070781415`, PR #1173 merged).

Verdict: **CookCommandlet and `SF_METAL_SM6` shader compilation complete end to end (`166/166` packages, `CookCommandlet_0` result `0`, `1,601/1,601` shader jobs compiled with zero shader errors, `896` Apple `MTLB` Metal libraries emitted in a 12.87 MiB `ShaderArchive-MinCook-SF_METAL_SM6-METAL_SM6.ushaderbytecode`).** Darwin `AutomationTool.dll -nocompileuat BuildCookRun` also runs end to end under `dxrun` (`mac-arm64/dotnet`) and drives Darwin `UnrealEditor-Cmd`. Row `15.815` stays `in_progress` until the sample Unreal project (`SampleGame.uproject`) is cooked and packaged on a full engine extract (with `Engine/Plugins`) and compared against the reference Mac run.

### 7.1 Blockers found and fixed

1. **Container OOM from uncapped `dx.ncpu` / `dx.memsize`:** `dxrun` computed `dx.ncpu` solely from `sched_getaffinity` (64 host CPUs on `<ci-node>`) and `dx.memsize` from host `sysinfo` (251 GiB). Inside a 12 GiB `unreal-5.9` pod, `UnrealEditor-Cmd` spawned 64 local `ShaderCompileWorker` processes and hit `OOMKilled` (`rc 137`) at 142/191 packages.
   - Fix: added `scripts/darwinuser/dxrun/cgroup.h` and wired `scripts/darwinuser/dxrun/main.c` to cap `dx.ncpu` by cgroup v2 `/sys/fs/cgroup/cpu.max`, cap `dx.memsize` by `/sys/fs/cgroup/memory.max`, and honour `DXRUN_NCPU` override.
   - Unit test: `scripts/darwinuser/cgroup815_test.c` and `scripts/darwinuser/cgroup815_test.sh`.
2. **Xcode 16 version gate for `SF_METAL_SM6`:** `MetalShaderCompiler.cpp:513` aborts with `Compiling shaders for Metal SM6 requires XCode 16.0 or above` unless `FMacPlatformMisc::XCodeVersionCompare(16, 0, 0) >= 0`. `MacPlatformMisc.cpp:270-288` runs `/usr/bin/xcode-select --print-path` and reads `CFBundleShortVersionString` from `<Xcode>.app/Contents/Info.plist`.
   - Fix: overlay root provides `/usr/bin/xcode-select` returning `/Applications/Xcode_27.1.app/Contents/Developer` and `/Applications/Xcode_27.1.app/Contents/Info.plist` with `CFBundleShortVersionString` = `27.1`.
3. **Metal toolchain check before `libmetalirconverter.dylib`:** the sample project (`Config/DefaultEngine.ini` and `Mac/MacEngine.ini`) targets `SF_METAL_SM6` only. In UE 5.9, `SF_METAL_SM6` (`bBindlessEnabled`) compiles all shaders in-process via DXC and `libmetalirconverter.dylib` without calling `metal -c`. However, `FMetalCompilerToolchain::DoMacSetup()` (`MetalShaderFormat.cpp:1010-1024`) still requires `xcrun --sdk macosx --find metal`, `xcrun --sdk iphoneos --find metal`, and `metal --version` to succeed before entering the `bBindlessEnabled` path.
   - Fix: overlay root provides `/usr/bin/xcrun` and `/Library/Developer/Toolchains/Metal.xctoolchain/usr/bin/metal` (version probe shim). Zero non-`--version` calls to `metal` occurred during the entire 1,601-job `SF_METAL_SM6` cook.

### 7.2 Probes and results

| # | Run | Result |
|---|---|---|
| 1 | `UnrealEditor-Cmd MinCook.uproject -run=Cook -targetplatform=Mac -nullrhi` (before `cgroup.h`) | Spawned 64 local workers, cooked 142/191 packages, hit pod OOM (`rc 137`). |
| 2 | Same after `cgroup.h` (before `Info.plist`) | Spawned 8 local workers (from cgroup `cpu.max`), cooked 142/191 packages, stopped at `MetalShaderCompiler.cpp:513` (`requires XCode 16.0 or above`). |
| 3 | Same with `Info.plist` (`27.1`), `SF_METAL_SM6` only, `metal` version check wired, `DXRUN_NCPU=7`, `-nozenstore -cooksinglepackage -map=/Engine/Maps/Entry -SkipEditorContent`, cold Zen DDC (`UE_LocalDataCachePath`) | **Cook complete.** `Cooked packages 166 Packages Remain 0 Total 166` in 20m 24s (`1224.90 s`). `Jobs assigned 1,601, completed 1,601 (100%)`, `1,630` shaders (`30.744 MiB`), `6.65x` effective parallelization (`1.32 jobs/sec`), `28` materials cooked, zero shader errors. Emitted `12.87 MiB` `ShaderArchive-MinCook-SF_METAL_SM6-METAL_SM6.ushaderbytecode` containing **896 `MTLB` Metal libraries**, `AssetRegistry.bin`, `CookMetadata.ucookmeta`, and `ue.projectstore`. |
| 4 | Same with warm Zen DDC (`UE_LocalDataCachePath`) and no `Engine/Platforms` symlink | `CookCommandlet_0 finished execution (result 0)` in **18.10 s** (153 s total wall time). Process exited `rc 1` only because the minimal 14.4 GiB engine stream omitted `Engine/Plugins`, causing two `LogInit: Error: RendererSettings failed to find console variable fx.GPUSimulationTextureSizeX/Y` lines. |
| 5 | Darwin `AutomationTool.dll -nocompileuat BuildCookRun -project=MinCook.uproject -platform=Mac -clientconfig=Development -skipbuild -cook -nozenstore -map=/Engine/Maps/Entry -unattended -nop4 -AdditionalCookerOptions="-SkipEditorContent -cooksinglepackage -nullrhi"` under `dxrun` (`mac-arm64/dotnet` + `lshost-macos` + `notifyhost-macos` + `wshost-macos`) | Script module init `3.79 s`, launched Darwin `UnrealEditor-Cmd`, completed cook (`LogCook: Display: Done!`, `17.60 s` warm DDC). Exited `25` only due to the same two missing-plugin `fx.GPUSimulationTextureSizeX/Y` init errors from the minimal stream. |

### 7.3 Recipe for Row 15.816 (sample Unreal project)

Run Darwin `AutomationTool.dll` directly under `dxrun` (`mac-arm64/dotnet` with `DOTNET_EnableWriteXorExecute=0`) inside `machbroker` + `lshost-macos` (`notifyhost-macos`) + `wshost-macos`, with:
- Full UE 5.9 Mac engine extract (`engine-pack.py fetch`, including `Engine/Plugins` so `Niagara`/`Cascade`/`ACLPlugin` load with zero init errors).
- Persistent `UE_LocalDataCachePath` for warm Zen DDC across runs and fresh `DXRUN_TMP` per run (avoids stale `/tmp/Zen_<pid>_Startup` collisions).
- Overlay Darwin root with `/usr/bin/xcode-select`, `/Applications/Xcode_27.1.app/Contents/Info.plist` (`27.1`), `/usr/bin/xcrun`, and `Metal.xctoolchain/usr/bin/metal` (real toolchain asset from 15.814 if any archive step or `SF_METAL_SM5` is used; version shim suffices for `SF_METAL_SM6` cook).
- Cgroup-aware `dxrun` (`cgroup.h`) or `DXRUN_NCPU` to bound `ShaderCompileWorker` concurrency to pod memory.

### 7.4 Verification and clean-up

- Host unit tests: `cgroup815_test.sh`, `sysvsem815_test.sh`, `volcap814_test.sh`, `ldra814_test.sh`, `mktimer949_test.sh`, `netif943_test.sh`, and `psynch877_test.sh` all passed (`rc 0`).
- All temporary scratch files, extracted UE 5.9 binaries, logs, and test binaries under `.data/DynacomSolutions/iNIX/scratch/ue-cook-15-815-p2/` are deleted.

## 8. Release and extract verification

### Release runs

| Run | Build path | Observed result |
|---|---|---|
| Linux import run | Native Linux editor import on `rw-linux-unreal`. | The import succeeded and saved the handoff. The release job was skipped. |
| Linux release run | Native Linux import, followed by a separate `rw-linux-unreal` release job. | The import reused the handoff. The release job installed iNIX and fetched Unreal. The release runner lost communication during Darwin root and Metal preparation. |
| Native Mac reference run | Native `rw-mac-unreal`, UE 5.9 CL 60738873, `RunUAT.sh BuildCookRun` for Mac arm64 Development. | The release contains a checked arm64 bundle and cooked data. The native job only checked the bundle. |

The Linux workflow pins iNIX at `c87944b507c016abba26a7cddde65787f6288e19` and Unreal at CL 60738873. The import job builds and runs the Linux editor.
The release job restores the import handoff and runs the Mac arm64 .NET host through dxrun and QEMU.
`AutomationTool.dll -nocompileuat BuildCookRun` builds and cooks the Shipping target, then stages, packages and archives it in a separate invocation.
An exact cooked cache hit skips the cook in release mode.
In the stalled Linux release run, the stalled step calls `fetch-metal.sh` followed by `install-overlay.sh`. The UnrealBuildTool preflight remained pending.
GitHub marked the failure as lost communication with the runner. Its annotation gives no underlying cause.

### Linux verification

1. Download `SampleGame-arm64.zip` and `SHA256SUMS` from the reference release.
2. Run `sha256sum -c SHA256SUMS`.
3. Create two directories. Extract with `bsdtar -xf SampleGame-arm64.zip -C FIRST` and `unzip -q SampleGame-arm64.zip -d SECOND`.
4. Compare both `SampleGame.app` directories with `python3 -IB scripts/bundle/compare_extracts.py REFERENCE CANDIDATE`.

The historical comparison found 68 matching entries below the bundle root. It detected a changed file byte, a missing path, two added paths and an executable permission change.
The current comparator also records the root directory as `.` and counts it as one entry.
It exits with status 1 for differences and 2 for unreadable, empty or invalid extracts. With one directory, it writes a deterministic reference inventory.

The Mac `UnrealPak` binary from CL 60738873 ran on Linux under dxrun.
Set `DX_SESSION_RUNNER` to the launcher that starts dxrun, machbroker, the notification service and the WindowServer helper.
The launcher takes the timeout in seconds as its first argument.

```sh
"$DX_SESSION_RUNNER" 120 "$UNREAL_PAK" "$PAKS/SampleGame-Mac.pak" -Extract "$WORK/pak" -unattended
"$DX_SESSION_RUNNER" 120 "$UNREAL_PAK" "$PAKS/SampleGame-Mac.utoc" -Extract "$WORK/iostore" -unattended
"$DX_SESSION_RUNNER" 120 "$UNREAL_PAK" "-ListContainer=$PAKS/*.utoc" "-Csv=$WORK/iostore.csv" -unattended
```

The extracted `.pak` contained 1,940 files and 26,733,589 bytes. The extracted game IoStore contained 2,309 files and 409,784,992 bytes.
The IoStore listing included one chunk in `global.utoc`. Its extraction stopped at the missing directory index.
Both payload trees and all five raw container files matched after the historical app was re-archived on Linux with the package-only archive step.
The fixture includes current loose frontend assets and the current bundle identifier to pass the current bundle verifier.

### Remaining verification

A `package_only` workflow option bypasses the cooked cache, verifies the ad hoc-signed package and retains the archive in the private workflow run.
The latest Linux runs provide no candidate package. Keep row 15.815 open until a Linux build produces a verified extract.
The historical Development bundle and current Shipping configuration have different source revisions, branding, signing and content. Record those differences when comparing the two extracts.
For a build parity verdict, record both source revisions, engine changelists and build configurations alongside the match results.
