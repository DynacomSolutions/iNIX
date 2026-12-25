# 15.812: how far manor-mac.yml runs under dxrun on Linux

Date: 5 Dec 2026, 18:10 ICT (11:10 GMT). Scope: board row 15.812, PR 1145, epic 15.

Verdict: the build and cook of the sample Unreal project does not run under dxrun yet. UnrealBuildTool (UBT) starts and detects Mac after three small dxrun fixes and stand-in tools. It then stops, because the only engine in the pod is the Linux engine, and that engine has no Mac content. Nothing after UBT could run. Every later step is an estimate. The owner order stands: iNIX replaces this job. This note lists what iNIX must add.

## 1. What the job needs

Source: a private Unreal CI workflow `manor-mac.yml`, runner pool `rw-mac-unreal` (MacBook VMs).

| Need | Detail |
|---|---|
| Engine | Mac Launcher build of Unreal Engine 5.9 (CL 60351404 or newer, arm64 slices) in `/Users/Shared/Epic Games` on the MacBook. The VM sees it as the read-only `/ue` share. |
| Writable engine view | About 27 GB, 191 s. Built by `engine-view.py`. |
| Apple tools | Xcode and SDK, Apple clang, ld, `xcrun metal` and `metallib` (Metal Toolchain). |
| Engine tools | UBT and UnrealAutomationTool (UAT, .NET), `RunUAT.sh BuildCookRun`, arm64, `-nullrhi`, `-corelimit=8`. |
| Content | Packs from the S3 store, 5.8 GB. Secrets are stored as write-only GitHub environment secrets, so only a CI job can read them. |
| Release | Brand, codesign, `rcodesign` notarise, archive, publish. Secrets are the repo `APPLE_*` set. |
| Time | Good run (29 Nov 2026, 22:14 ICT, 15:14 GMT): 22.6 min. Engine check 60 s, writable view 191 s, build and cook 1003 s, verify and archive 25 s, publish 40 s. |
| Project size | Small C++ (Demo/Source 48 KB, route module Source 20 KB, game module `SampleGame`). Content in repo: 220 MB. |

The native `manor-mac` job fails at "Build and cook the pinned Unreal project" since 29 Nov 2026, 18:30 ICT (11:30 GMT). Agent access to back up the Mac engine is still blocked.

## 2. Test set-up

- Pod: `agent-run --exec --toolset unreal-5.9 --node <ci-node> --memory 12Gi`. Darwin side: `darwin-run` with dxrun built from main (macOS 26.6.2 root, qemu-aarch64, `dxtrap`).
- UBT: the Mac .NET 10.0.7 osx-arm64 runtime (checksum checked against `releases.json`) runs `UnrealBuildTool.dll` from the Linux engine at `/opt/unreal/5.9` (CL 60351404, 75 GB, 6.6 GB of source, .NET for Linux only).
- Project: pinned commit `a530f9cd` (head of the good run), assembled as `SampleGame.uproject`.
- Stand-ins in `artifacts/inix-unreal-15-812/standins/`: `xcode-select`, `xcrun`, `xcodebuild`, `plutil`. They point to Linux LLVM 23.1.3 and the Xcode 27.1 SDK that iNIX already holds.
- Local dxrun fixes (not for commit, diff in `artifacts/inix-unreal-15-812/dxrun-local-hacks.diff`): MIG 3615, `kern.memorystatus_level`, `proc_info` flavour 2.
- Scripts: `artifacts/inix-unreal-15-812/scripts/`. Logs: `artifacts/inix-unreal-15-812/logs/`. Large trace files stay in scratch.

## 3. Steps

### 3.1 Start .NET and UBT under dxrun

Command: `darwin-run 900 dotnet UnrealBuildTool.dll -Help` (log `s2-ubt-help.log`, `s4-ubt-hack1.log`, `s5-ubt-h2.log`, `s6-ubt-h3.log`).

| Try | Result | Missing capability |
|---|---|---|
| Plain dxrun | "Failed to create CoreCLR, HRESULT 0x8007054F" | MIG 3615 `thread_swap_exception_ports` is not implemented. |
| Plus fix 1 | "GC: Failed to initialize GCToOSInterface" | sysctl `kern.memorystatus_level` is missing. |
| Plus fix 2 | `Process.StartTime` throws Win32Exception | `proc_info` flavour 2 (`PROC_PIDTASKALLINFO`) returns 0. |
| Plus fix 3 | UBT prints help in 26 s | None blocks. |

- Native Linux .NET prints the same help in 9 s. dxrun is about 3 times slower for UBT.
- The `System.FormatException` at `UnrealBuildTool.cs:555` after `-Help` also happens on native Linux. It is a UBT bug, not a dxrun fault.
- Other calls that dxrun does not implement but that did not block: BSD syscalls 38, 268 and 550, MIG 3616 and 204, sysctls `hw.cpufrequency`, `hw.cpufrequency_max`, `hw.l3cachesize`, `machdep.cpu.brand_string`, `vm.swapusage`, `security.mac.lockdown_mode_state`.
- CoreCLR on macOS uses Mach exception ports. dxrun maps faults to Linux signals. CoreCLR and Unreal crash handling need real Mach exception delivery. This is a risk for every later step. It did not fail in this test.
- Minor: a write to `Trace.uba` returns EFAULT ("Bad address", 0 bytes). UBT continues.

### 3.2 Platform check

Command: `UBT -Mode=ValidatePlatforms -Platforms=Mac` (logs `b1`, `b2`, `b3`, `b4`).

- Plain root: "Mac INVALID" after 33 s. The root has no `xcode-select`, `xcodebuild`, `xcrun` or `plutil`. The root `/usr/bin` holds only `arch`, `security` and `sw_vers`. Its Xcode.app is a 39 MB subset with no clang, ld or metal.
- With the stand-ins: "Mac VALID", Xcode 27.1 found, 45 s.
- Missing capability: Apple developer tools in the Darwin root, or iNIX stand-ins (the 4 stand-ins here are a first draft).

### 3.3 UBT build of SampleGame for Mac

Command: `UBT SampleGame Mac Shipping -Project=.../SampleGame.uproject -architecture=arm64 -NoUBA -NoMutex -SkipBuild` (logs `b5-build-shipping.log`, `d1-src-skipbuild.log`, `d2-src-skipbuild.log`).

First failure: after 82 s, `BuildException: The Mac platform is not supported from this engine distribution`.

Reason: the Linux engine is an installed build with no Mac distribution. It has no `Engine/Binaries/Mac` and no Mac libraries.

Route tested around it: build the engine for Mac from source. A writable engine view (20.7 GB, 306 s, 8 workers, 1631 copy tasks) had `InstalledBuild.txt` removed. Result, in two steps:

1. Rules compile fails (145 s). The modules `PlayFabParty`, `OnlineServicesXbl`, `OnlineSubsystemGDK` need the platform `GRDK`. `UnrealCanvasApp` needs a type `EditorApp`. The Linux engine does not hold these parts. I removed these four folders from the view.
2. After that (140 s), the rules compile passes and UBT stops with "Result: Failed (RulesError)". Cause: `Could not find definition for module 'MetalCPP'`. The folder `Engine/Source/ThirdParty/MetalCPP` holds only a `.tps` file. The metal-cpp headers are not in the engine. UBT also reports 30 Mac libraries that it cannot find, in 18 modules. Examples: `libz`, `libpng`, `libfreetype`, `libicu`, `libssl`, `libcrypto`, `libtbb`, `libBLAKE3`, `libharfbuzz`, `libOpenEXR`, `liboo2netmac64`. The Linux engine keeps only `Unix` folders for these libraries.

Missing capability: the Mac prebuilt third-party libraries and the metal-cpp headers. A from-source engine build also needs these 30 libraries, so it cannot start without the Mac engine. Building them from source is a large job and I do not recommend it. The Mac Launcher engine holds them already.

Not measured: compile actions (number, speed), because UBT never reached the action graph.

### 3.4 Apple clang, ld and the Xcode toolchain as Mach-O

Not run. Facts:

- The Darwin root has no clang, ld, metal or metallib.
- The Cirrus Xcode 27.1 image copy in `roots/inix-866-home/xcode-inputs/downloads/xcode-27-cirrus` holds SDKs and `toolchain/usr/lib` (1.6 GB of runtime libraries). It holds no compiler binaries.
- iNIX has Linux clang 23.1.3 and `ld64.lld` as host tools. Under dxrun a Darwin process can start a host ELF tool. The stand-in `xcrun` already maps `clang` and `ld` to these tools.
- Risk: UBT passes Apple flags (`-target arm64-apple-macos`, `-mmacosx-version-min`, `-fobjc-arc`, `-fmodules`, dSYM and `dsymutil` steps). Linux clang 23 should accept most of them. Only a real compile can show this.

### 3.5 Metal shader compile

Not run in Unreal. UE for Mac calls `xcrun metal` and `metallib`. Prior art in iNIX: Apple Metal Developer Tools for Windows under Wine (rows 4.INIX-168, 169, 170, 200). A `metal -c` through the stand-in takes 0.7 s warm and 2.2 s cold (`docs/research/inix-200-metal-speed.md`). Missing capability: an `xcrun metal` and `xcrun metallib` stand-in that Unreal calls with its real arguments, plus a test with the Unreal shader set (several thousand shaders in one cook).

### 3.6 Cook and BuildCookRun

Not run. Needs the Mac `UnrealEditor-Cmd` (arm64 Mach-O). No Mac engine is available in the pod. Facts:

- `-nullrhi` still loads AppKit, CoreGraphics, Metal and IOKit through the shared cache. dxrun provides the shared cache but has not run an engine of this size.
- The cook runs the editor under qemu-user. UBT showed a 3 times slowdown. Heavy native code usually slows more.
- The job has `timeout-minutes: 150`.

### 3.7 Content packs, brand, sign, notarise, archive, publish

Not run. Facts: `rcodesign` and the packaging scripts are Linux-capable in principle. `brand-mac.py`, `verify-mac.py`, `ditto` and `codesign` calls need stand-ins. Content packs need the three `BTS_CONTENT_*` secrets. These work only inside a CI job of the repo environment.

## 4. Missing capabilities and estimates

Estimates are my own. No Apple hardware ran any of this. Time is one agent working, in days of work.

| # | Missing capability | Kind | Estimate |
|---|---|---|---|
| 1 | MIG 3615 `thread_swap_exception_ports`, `kern.memorystatus_level`, `proc_info` flavour 2, plus the 11 other calls in section 3.1 | syscall, sysctl | 1 to 2 days. Local fixes exist (42-line diff). A clean patch needs tests. |
| 2 | Real Mach exception ports (fault to exception message, `EXC_BAD_ACCESS`, `EXC_BREAKPOINT`) | syscall | 3 to 6 days. Needed by CoreCLR debugging, Unreal crash handler and `ensure`. Not proved blocking for UBT. |
| 3 | Mac installed engine UE 5.9 in the pod (Mac binaries, Mac third-party libraries, metal-cpp, Mac `.NET`) | disk, data | About 70 to 80 GB on disk (Linux engine is 75 GB). Needs a source: the MacBook (row 75.869) or Epic Launcher. 0.5 day once access exists, plus transfer time. Disk on `.data` has 31 GB free now, so use a pod volume or `hq` archive. |
| 4 | Apple clang or the Linux clang bridge (`xcrun` stand-in) and `ld` | tool | 2 to 4 days to make UBT compile and link a Mac module with Linux clang 23 and `ld64.lld`. Risk: Apple-only flags and `dsymutil`. |
| 5 | Metal `xcrun metal` and `metallib` in Unreal | tool | 2 to 3 days on top of the Wine route. Unreal shader set must pass. |
| 6 | Mac `UnrealEditor-Cmd` under qemu-user: AppKit, CoreGraphics, IOKit, Metal framework start-up with `-nullrhi` | framework | 5 to 15 days. Largest unknown. No measurement exists. |
| 7 | CPU time for compile and cook under qemu: Mac build took 1003 s on the MacBook | time | Guess 3 to 10 times slower: 1 to 3 hours. Fits the 150 min limit only if the low end holds. Use pods with 16 cores or more. |
| 8 | RAM | RAM | UBT used under 12 GiB in every run. Cook on Mac: unknown. Plan 32 GiB. |
| 9 | Stand-ins for `ditto`, `codesign`, `plutil`, `xcodebuild`, `xcode-select` (finish the 4 drafts) | tool | 1 to 2 days. |
| 10 | Move `manor-mac.yml` to an iNIX runner label, with the `bts-content-read` environment | CI | 1 day after 1 to 9 work. |

Revised epic view: the 15 January 2027 target (18:00 ICT, 11:00 GMT) holds only if row 3 (engine supply) starts this week and item 6 finishes in under 8 days. I do not have enough data to confirm the date. Item 6 decides it.

## 5. Next three rows

The board rows 15.813 to 15.815 stay. This measurement changes their scope and order. The coordinator edits the board.

1. **15.813 UBT for Mac under dxrun**: first the clean dxrun patch for the 3 blocking and 11 other calls (item 1). Then the Mac engine in the pod (item 3) and `UBT SampleGame Mac Shipping` with `xcrun` stand-ins on Linux clang and `ld64.lld` (item 4). Proof: UBT runs with no local patch, and a linked arm64 `SampleGame` binary exists. Time per action is reported.
2. **15.814 Metal compiler under dxrun**: `xcrun metal` and `metallib` for Unreal through the Wine route (item 5). Proof: the Unreal Mac shader set compiles, with time per shader.
3. **15.815 UAT BuildCookRun**: real Mach exception ports (item 2), then `UnrealEditor-Cmd -nullrhi` and `BuildCookRun` under dxrun with the real content packs (items 6 to 8). Proof: a cooked and staged `SampleGame` archive, with cook time.

Row 15.813 depends on the Mac engine supply (item 3). If the coordinator cannot get that source this week, add a row before 15.813 for it.

Rows 15.816 and 15.817 (move four workflows, retire the pool and `/ue`) stay as planned.

## 6. Open questions for the coordinator

- Can the coordinator give the pod read access to the Mac engine (row 75.869: `macbook-agent` read, `macbook-ops` apply, `hq` `/srv/archive` write)? Without it, nothing after UBT can run.
- Is an `hq` pod volume for 80 GB of engine data allowed? The iNIX `.data` disk has 31 GB free (99% used).
- Who owns the `bts-content-read` secrets? A test job in the BTS repo needs them. I did not read or print them.

## 7. Clean-up

The writable view (20.7 GB), the assembled project, the Mac .NET download and the BTS source download in scratch are deleted after this note. Scripts, logs and notes stay in the artifacts folder and in scratch under `.data/DynacomSolutions/iNIX/scratch/20261205-unreal-measure/`.
