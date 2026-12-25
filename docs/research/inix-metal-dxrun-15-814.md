# 15.814: Metal shader compiler under dxrun for the Unreal cook

Date: 6 Dec 2026, 14:00 ICT (07:00 GMT). Scope: board row 15.814. Follows 15.812 and 15.813 (`inix-ubt-mac-15-813.md`).

Verdict: partial pass. Apple's own `metal`, `metallib`, `metal-ar`, `metal-nm` and `metal-pack` (Metal Toolchain 32023.921) run directly under dxrun. No Wine is needed. They compile and link a tiny shader and real MSL from the UE 5.9 engine tree, with exit code 0. One piece is open: the real cook shader. `ShaderCompileWorker` does not start under dxrun yet (section 5). Nothing ran on a Mac.

## 1. Where the Metal compiler is

| Question | Answer |
|---|---|
| Is `metal` in our Xcode 27.1 inputs? | No. The `xcode-27-cirrus` input holds SDKs and Swift libraries only. The Xcode toolchain `metal` is a shim that asks for the Metal Toolchain component. |
| Is it in the Darwin root of the inputs? | No. The root holds `arch`, `security`, `sw_vers` and a 39 MB Xcode subset. |
| Is it in the UE 5.9 Mac engine? | No. The engine calls it through `xcrun` (`FMetalCompilerToolchain`, `XcrunPath`). |
| Is it in the input registry? | Not reachable. The private registry refuses connections from agent pods, and no input script lists a Metal Toolchain artefact (`toolchains-inputs.sh` has only the Windows Metal cache). |
| Where does it come from? | The Metal Toolchain asset `com_apple_MobileAsset_MetalToolchain/389a215aea89fda945178f9fb8bcdc6aa0e20570.asset` on the Data volume of the public Cirrus image `macos-tahoe-xcode:27.1` (pinned in `scripts/sdk/xcode_images.py`). `scripts/darwinuser/root/data.txt` already names it, for 4.INIX-596. |

Licence: the asset is Apple's Metal Toolchain (build 27A266a, `metal` 32023.921.6). It is read from the same public image as the Xcode 27.1 inputs, which Thomas accepted. Nothing Apple-made is committed. Running it on non-Apple hardware stays under the owner-accepted risk of 4.INIX-596. The asset build is 27A266a. Xcode 27.1 is 27A9275. The image holds no newer Metal asset.

## 2. Steps and results

Pod: `agent-run --exec --toolset unreal-5.9 --node <ci-node> --memory 12Gi`. dxrun: the binary of 15.813 (three patches, no C change in this row). Root: the 15.813 consumer root with real folders for `Library/Developer/Toolchains` (symlink to the unpacked `Metal.xctoolchain`), the Xcode 27.1 SDK and `usr/bin/xcrun`. Scripts: `artifacts/inix-metal-dxrun-15-814/scripts/`.

| # | Step | Result |
|---|---|---|
| 1 | `ls-asset.sh`: list the asset folder on the Data volume | Same asset hash as the 27.0 image. 9 min, 5.2 GB of image layers read. |
| 2 | `get-metal.sh`: stream the 907 MB `dmg`, `7zz x` | 393 files, 3.16 GB, unpack 22 s. Universal binaries (x86_64 and arm64). |
| 3 | `metal --version`, `metallib --version` under dxrun | rc 0. `Apple metal version 32023.921 (metalfe-32023.921.6)`, `AIR-LLD 32023.921`. |
| 4 | `metal -c -std=metal3.2 -mmacosx-version-min=15.0 tiny.metal` | rc 0. 20.1 s cold, 1.4 s warm. 3616 byte `.air`. |
| 5 | `metallib tiny.air -o tiny.metallib` | rc 0, 1.1 s. 3760 bytes, magic `MTLB`. `metal-nm` lists `add_arrays`. |
| 6 | Same through the `xcrun` stand-in (`/bin/sh /usr/bin/xcrun -sdk macosx metal ...`) | rc 0: `--find`, `--show-sdk-path`, compile (19.8 s cold) and `metallib` (1.4 s). |
| 7 | Real engine MSL: `Engine/Binaries/ThirdParty/MaterialX/libraries` (`mx_math.metal`, point, directional and spot light) in `src/mxwrap.metal` | `metal -c` rc 0, 3.7 s, 11648 byte `.air`. `metallib` rc 0, 1.0 s, 4107 bytes. |
| 8 | `metal-ar q`, `metal-nm` | rc 0. |
| 9 | `metal-pack -compress-modules` | rc 1: needs `MetalLib` version 1.2.9 or later. Not a dxrun fault. |
| 10 | `ShaderCompileWorker` start | `dxrun: fatal: cannot rewrite LDRA at offset -3984 (writeback 1)`, rc 127 (section 5). |

Logs: `artifacts/inix-metal-dxrun-15-814/logs/`. The engine fetch (step 0) gave `ENGINE_FETCH_OK files=279317`, exit 0.

Notes:
- A script cannot be the first process of dxrun (`error -8`). UE starts `xcrun` from inside a Darwin process, where `/bin/sh` runs it. The stand-in is a shell script for that reason.
- Step 7 files are fragments. The wrapper adds the prelude (`vec2`, `LightData`) that MaterialX's shader generator adds. They are real engine MSL but not a cook output.

## 3. What the UE 5.9 cook calls

Read from `libShaderCompileWorker-MetalShaderFormat.dylib` and `-MetalShaderConverter.dylib` (strings; the pack holds headers only):
- UE 5.9 Mac compiles shaders by the Metal Shader Converter route: DXC makes DXIL, then `libmetalirconverter.dylib` (in the engine, `Binaries/ThirdParty/Apple/MetalShaderConverter/Mac`, 58 MB) makes the `metallib` (`IRCompilerAllocCompileAndLink`). This route does not call `metal -c`.
- The Metal tools are used for: the check `Mac metalfe found` (`xcrun --find metal`, `metal --version`), and the archive steps `metal-ar`, `metal-pack`, `metallib` (strip) and `air-pack`.
- All of them are in the toolchain asset and start under dxrun.

## 4. Failure list, ranked

1. `ShaderCompileWorker` cannot start under dxrun: LDRA rewrite fault. It needs a dxrun C change, with CI proof on the PR. This blocks a cook shader, so the row stays `in_progress`.
2. `libmetalirconverter.dylib` is untested under dxrun (58 MB arm64 dylib, no DXIL input yet).
3. The `xcrun` stand-in is mine. A real `xcrun` is not in our inputs.
4. Asset build 27A266a is older than Xcode 27.1.
5. Disk: the engine needs 58 GB. The drive had 14 GB free at the low point.

## 5. Pass 2: LDRA rewrite fix (7 Dec 2026)

Date: 7 Dec 2026, 16:40 ICT (09:40 GMT).

Root cause: `unpac()` in `scripts/darwinuser/dxrun/macho.c` called `dx_fatal()` whenever an `LDRAA` or `LDRAB` word had an offset outside the single-instruction unauthenticated `LDR`/`LDUR` range (`wb=1` with offset below `-256` or above `+255`, or `wb=0` with offset below `-256`). `LDRAA`/`LDRAB` encodes a 10-bit signed scaled offset in `[-4096, +4088]` (step 8). Inline data words in code sections can also match the `LDRA` bit mask (`(w & 0xff200400) == 0xf8200400`). `ShaderCompileWorker` hit `offset -3984 (writeback 1)` at load time.

Fix:
- Added `scripts/darwinuser/dxrun/ldra.h` with `dx_is_ldra()`, `dx_ldra_offset()`, `dx_unpac_ldra()` and `dx_emulate_ldra()`.
- Updated `scripts/darwinuser/dxrun/macho.c` (`unpac()`) to keep out-of-range `LDRA` words unchanged, matching `scripts/darwinuser/mkroot.py` (`unpac_section`). With PAC keys disabled (`PR_PAC_SET_ENABLED_KEYS`), the CPU runs real `LDRA` instructions directly as plain loads. Inline data words stay intact.
- Updated `scripts/darwinuser/dxrun/signal.c` (`dx_genuine_trap()`) to catch `SIGILL` on an unrewritten `LDRA` when `dx.pac == 0` and emulate the unauthenticated 64-bit load (with optional pre-index writeback and safe pipe-backed memory read). This covers stock QEMU without `PR_PAC_SET_ENABLED_KEYS` and non-PAuth CPUs.
- Added deterministic host unit tests in `scripts/darwinuser/ldra814_test.c` and `scripts/darwinuser/ldra814_test.sh` (all 28,672 `LDRAA`/`LDRAB` offset/writeback/register combinations plus `dx_emulate_ldra` boundary, `SP`/`XZR`, `Rt==Rn` and fault cases).

## 6. Pass 3: ShaderCompileWorker retest and libmetalirconverter probe (8 Dec 2026)

Date: 8 Dec 2026, 02:55 ICT (7 Dec 2026, 19:55 GMT).

Setup: rebuilt `dxrun` from `origin/main` (`ec5367f5f`, containing PR #1168 `f8fa5737a1`) with `scripts/darwinuser/build.sh`. Streamed `Engine/Binaries/Mac` (excluding editor/tool binaries), `Engine/Binaries/ThirdParty` (Mac), `Engine/Build` and `Engine/Config` from the pinned UE 5.9 Mac pack (`manifest-0770f571...`) in an `unreal-5.9` pod (1m56s).

| # | Test | Result |
|---|---|---|
| 1 | `ldra814_test.sh` (host unit test) | rc 0 (`exhaustive 28672 LDRA rewrite cases + emulation cases passed`). |
| 2 | `darwin-run 120 .../ShaderCompileWorker` (no arguments) | **LDRA blocker cleared.** Prints `ShaderCompileWorker (v31) is called by UnrealEditor, it requires specific command line arguments.` and exits cleanly (rc 255). |
| 3 | `dlopen(..., RTLD_NOW)` on `libmetalirconverter.dylib` (58 MB arm64) + `IRCompilerCreate()` + `IRCompilerDestroy()` | **Pass**, rc 0 (`IRCompilerCreate -> 0x300a1bfe0`, `IRCompilerDestroy OK`). |
| 4 | `ShaderCompileWorker <WorkDir> 999999 0 WorkerInputOnly.in WorkerOutputOnly.out` without `notifyd` | Boots Unreal Engine (`StartOfEnginePreInit`, loads `PakFile`, `RSA`, `SandboxFile`, reaches `StatSystemReady`). Trace showed `sysctl name2oid machdep.cpu.brand_string: unknown` (errno 2). Then aborts at `FMacApplicationInfo::Init()` (`Runtime/Core/Private/Mac/MacPlatformMisc.cpp:389`, `Assertion failed: Status == 0`, rc 3) because `notify_register_dispatch("com.apple.system.powersources.source", ...)` failed without `com.apple.system.notification_center`. |
| 5 | Fix `machdep.cpu.brand_string` in `scripts/darwinuser/dxrun/misc.c` (`"Apple M1"`) + `sysctlbyname` check under `dxrun` | **Pass**, rc 0 (`machdep.cpu.brand_string=Apple M1`, len 9). |
| 6 | `ShaderCompileWorker` with worker args under `machbroker` + `lshost` + `notifyhost-macos` (`com.apple.system.notification_center`) and `DXRUN_NOGUI=1` | Passes `MacPlatformMisc.cpp:389` with no assertion or crash. `FMacApplicationInfo::Init()` / AppKit then runs an in-process LaunchServices framework scan (~30 s, because `com.apple.lsd.mapdb` is absent), queries `com.apple.windowserver.active`, `com.apple.tsm.portname`, `com.apple.windowmanager.server` and `com.apple.CARenderServer` (all unknown), and blocks in `CFRunLoopRun` (`mach_msg2_trap` on port set `0x2f03` after `mk_timer_arm`) before reaching `FWorkLoop::Loop` (timeout rc 124). |

### Concrete findings and next blocker

1. The `LDRA` rewrite blocker from Pass 1 is fixed. Both `ShaderCompileWorker` and `libmetalirconverter.dylib` load and execute under `dxrun`.
2. Added `machdep.cpu.brand_string` (`"Apple M1"`) to `scripts/darwinuser/dxrun/misc.c` so `FMacPlatformMisc::GetCPUBrand()` succeeds.
3. **Next blocker for full `ShaderCompileWorker` job execution:** `FMacApplicationInfo::Init()` (called from `FMacPlatformMisc::PlatformInit()` during `FEngineLoop::PreInit`) requires:
   - `com.apple.system.notification_center` (`notifyhost` under `lshost`) for `notify_register_dispatch("com.apple.system.powersources.source", ...)`.
   - Unblocking the `CFRunLoopRun` wait in `FMacApplicationInfo::Init()` / AppKit when no WindowServer (`com.apple.windowserver.active`, `com.apple.windowmanager.server`) or `lsd` is present.

## 7. Pass 4: ShaderCompileWorker CFRunLoopRun stall fix (8 Dec 2026)

Date: 8 Dec 2026, 03:35 ICT (7 Dec 2026, 20:35 GMT).

Root cause: `DXRUN_BT=-47` captured the full stack of the `mach_msg2_trap` stall inside `CFRunLoopRun`. Symbolising the frames with `simsym.py` and disassembling `ShaderCompileWorker` and `libShaderCompileWorker-ApplicationCore.dylib` showed:

```
FEngineLoop::AppInitUpToSetupOutputDevices()
  -> FMacPlatformApplicationMisc::PreInit()
    -> [NSURL getResourceValue:&caseSensitive forKey:NSURLVolumeSupportsCaseSensitiveNamesKey error:nil]
    -> MainThreadCall(...) -> -[NSAlert runModal] -> _CFRunLoopRunSpecificWithOptions
```

`dxrun` set `VOL_CAP_FMT_CASE_SENSITIVE` (`0x100`) in `fs.c` (`ATTR_VOL_CAPABILITIES`) and returned `1` for `_PC_CASE_SENSITIVE` (`11`) in `bsd.c` (`pathconf`/`fpathconf`). Standard macOS APFS (`Macintosh HD`) is case-insensitive and case-preserving. Because `NSURLVolumeSupportsCaseSensitiveNamesKey` returned `YES`, Unreal Engine opened a modal `NSAlert` warning about a case-sensitive filesystem and blocked indefinitely waiting for user input.

After clearing `VOL_CAP_FMT_CASE_SENSITIVE`, `ShaderCompileWorker` passed the alert check and reached the next call in `FMacPlatformApplicationMisc::PreInit()`: `FMacApplication::UpdateScreensArray()`. Without `wshost`, `CGGetOnlineDisplayList` returned zero displays and triggered an array bounds assertion (`rc 3`). Starting `wshost` (`scripts/darwinuser/ws752/wshost.c`, serving `com.apple.windowserver.active` and forwarding `com.apple.system.notification_center` to `lshost` + `notifyhost-macos`) supplied a display. `ShaderCompileWorker` then completed `FEngineLoop::PreInit`, loaded `ShaderPreprocessor`, `MetalShaderFormat`, `ShaderFormatOpenGL`, `ShaderFormatVectorVM`, `ShaderFormatWGSL` and `VulkanShaderFormat`, entered `FWorkLoop::Loop`, and exited cleanly with `rc 0` (`ShaderCompileWorker - No jobs found for seconds, exiting`).

Fix:
- Added `scripts/darwinuser/dxrun/volcap.h` with `dx_vol_cap_fmt()` (clears `VOL_CAP_FMT_CASE_SENSITIVE`, keeps `VOL_CAP_FMT_CASE_PRESERVING` and `VOL_CAP_FMT_PATH_FROM_ID`) and `dx_pathconf_val()` (`_PC_CASE_SENSITIVE = 0`, `_PC_CASE_PRESERVING = 1`).
- Updated `scripts/darwinuser/dxrun/fs.c` and `scripts/darwinuser/dxrun/bsd.c` to use `volcap.h`.
- Added deterministic host unit tests in `scripts/darwinuser/volcap814_test.c` and `scripts/darwinuser/volcap814_test.sh`.

Verification:
- `volcap814_test.sh`: rc 0 (`cap=0x624f, _PC_CASE_SENSITIVE=0, _PC_CASE_PRESERVING=1`).
- `ldra814_test.sh`, `mktimer949_test.sh`, `netif943_test.sh`, `psynch877_test.sh`: all rc 0.
- Darwin `Foundation` probe under rebuilt `dxrun`: `NSURL_ok=1 caseSensitive=0 pc_cs=0 pc_cp=1` (rc 0).
- `ShaderCompileWorker` under `dxrun` + `machbroker` + `lshost-macos` (`notifyhost-macos`) + `wshost-macos`: reaches `FWorkLoop::Loop` and exits cleanly (`rc 0`).

## 8. Next steps

1. Run `libmetalirconverter` on one DXIL blob, then run one real `ShaderCompileWorker` shader job with the `xcrun` stand-in and Metal Toolchain. Then run the shader set (row 15.815).

## 9. Clean-up

The Pass 1, Pass 3 and Pass 4 engine extracts, layer cache, unpacked toolchain, `dmg`, root and scratch work folders are deleted from `.data`. Scripts, stand-ins, sources and log tails stay in `artifacts/inix-metal-dxrun-15-814/`.
