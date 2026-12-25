# INIX-046: Darling evaluation for the irreducible Apple tools

Task: 9.INIX-046 in `TASKS.md`. Access date for every source: **2026-10-17**. Host: x86-64 Linux (kernel 7.1.5-arch1-2), no root, no system-wide install. Nothing was built. No Apple binary was executed, and no Apple or Darling binary is committed.

## 1. Conclusion

Darling cannot run any of the irreducible tools from INIX-045 on an x86-64 host today. The deciding fact is the CPU architecture, not the framework gaps:

- Every Xcode 26.0 tool binary is arm64 only (INIX-045 section 2).
- Darling is not a CPU emulator. It loads Mach-O files and runs their machine code natively on the Linux CPU. Its release build ships `x86_64` and `i386` slices only. The only arm64 work found is an open, unmerged pull request for Linux **arm64 hosts** that run arm64 Mach-O natively. It does not add arm64 execution on x86-64.
- Even with the architecture solved, the frameworks these tools need (CoreUI, the Xcode `IDE*`/`DVT*` stack, CoreML, Intents, RealityKit, CoreSimulator) are absent from Darling.

Verdicts: `ibtool` infeasible, `momc`/`mapc` infeasible, `coremlc` infeasible, `intentbuilderc` infeasible, `realitytool` infeasible, `simctl` infeasible. "Infeasible" means not achievable with current Darling on x86-64, shown by the architecture mismatch plus missing frameworks. It is not a proof that future work could not do it. Runtime was **not** verified (section 5).

## 2. Darling upstream status

Source: GitHub API for `darlinghq/darling`, read 2026-10-17. Issues are not readable on this host (policy block), so issue text was not used; pull requests and repository contents were.

| Fact | Value | Source |
|---|---|---|
| Repository | not archived, default branch `master`, 13 494 stars | `repos/darlinghq/darling` |
| Latest release | `v0.1.20260608`, published 2026-06-09T04:41:09Z, not a pre-release. Assets: `darling-source.tar.xz` (505 807 588 bytes) and `debs_20260608.zip` (118 018 438 bytes) | `repos/darlinghq/darling/releases` |
| Previous releases | `v0.1.20260222` (2026-02-22), `v0.1.20251023` (2025-10-31) | same |
| Latest `master` commit read | `60ba801decee7a00782f74f6be4c8ffb013f79ff`, 2026-09-06T18:24:20Z, merge of PR #1779 (HIToolbox build fix) | `repos/darlinghq/darling/commits` |
| Repository `pushed_at` | 2026-10-12T03:23:14Z (any branch) | `repos/darlinghq/darling` |
| Prebuilt packages | Ubuntu 24.04 (`noble`) `amd64` `.deb` files only (22 packages in the zip) | downloaded and listed locally |
| Simulated macOS version | `CMAKE_OSX_DEPLOYMENT_TARGET 11.0` (macOS 11, Big Sur) | `CMakeLists.txt` on `master` |
| Build slices | options `TARGET_i386` and `TARGET_x86_64`, both ON; `CMAKE_SYSTEM_PROCESSOR` set to `x86-64`; no arm64 target on `master` | `CMakeLists.txt` on `master` |
| README stance | "Higher-level frameworks are being actively reimplemented, with many CLI tools already functional. GUI application support is in active development", AppKit based on Cocotron, "an initial Metal backend powered by Vulkan translation". Its worked Xcode example is Xcode 11.3 with the `MacOSX10.11.sdk` | `README.md` on `master` |

Local checks on the downloaded 0.1.20260608 packages (`debs_20260608.zip`, SHA-256 `27469ef3932da2e91dd7fb34b70e3628a3e54b7af9fb5480051f44af35eca1fd`):

- `llvm-lipo -archs` (LLVM 23.1.3) on `libSystem.B.dylib`, `Foundation`, `AppKit`, `CoreData`, `CoreGraphics` and `Metal` inside the package: all report `x86_64 i386`. None has arm64.
- The prefix holds 43 framework directories under `System/Library/Frameworks`. Named matches for the tool dependencies: present `AppKit`, `Cocoa`, `CoreData`, `CoreGraphics`, `CoreImage`, `CoreText`, `Foundation`, `ImageIO`, `Metal`, `MetalKit`, `MetalPerformanceShaders`, `QuartzCore`. Absent: `CoreUI`, `AssetCatalog*`, `IDE*`, `DVT*`, `CoreML`, `Intents`, `RealityKit`, `CoreSimulator`, `SwiftUI`, `Combine`. This is a name match on directories; a present name does not mean API-complete. For example `CoreData` is a 312 740 byte binary linking only Foundation, CoreFoundation, libobjc and libSystem.

### 2.1 arm64 work

| Item | State | Meaning |
|---|---|---|
| PR [#1753](https://github.com/darlinghq/darling/pull/1753) "ARM64 (aarch64) runtime, ABI, and build-system support" | open, not draft, not merged, created 2026-05-20, updated 2026-10-03, 168 files, +6 185 / -1 297, merge state `dirty`; author `kkHAIKE` | Linux **arm64 host** support. Its body says real macOS Mach-O "including arm64e PAC-signed ones from macOS-26 CLT" load and run on that branch. Verified list in the body: hello world, bash, sh, perl, python, uname, plain HTTP and HTTPS via `openssl s_client`, and two CLT binaries (`echo_host`, `uname_host`). No Xcode tool, no AppKit. |
| PR [#1754](https://github.com/darlinghq/darling/pull/1754) "Upgrade bundled libc++ to LLVM 15.0.7" | open (title from search listing) | companion of #1753 |
| Translation of arm64 to x86-64 | none found | `src/startup/mldr/loader.c` on `master` references no ARM CPU type; PR #1753 is a native port, so it runs arm64 code only on arm64 CPUs |

Consequence: a Darling arm64 port helps only if an arm64 Linux host were available, and the INIX task rules say native ARM hosts are not substitutes for the x86 hosts. Running these tools on x86-64 needs instruction-level translation under Darling (or QEMU, INIX-047), which does not exist in upstream Darling.

## 3. Per-tool assessment

Tool facts come from INIX-045 (Xcode 26.0 images, `llvm-lipo`/`llvm-otool`). "Gap" lists dependencies named there that the Darling 0.1.20260608 package lacks (section 2 name check).

| Tool | Apple arch | Key dependencies (INIX-045) | Darling x86-64 today | Verdict |
|---|---|---|---|---|
| `ibtool` (shim over `ibtoold`) | arm64 | `CoreUI`, `AssetCatalogFoundation`, `AssetCatalogKit`, `IBAutolayoutFoundation`, `IDEInterfaceBuilderKit`, `DVTFoundation`, `IDEFoundation`, `IDEKit`, `AppKit`, `Cocoa`, `CoreGraphics` | Cannot load arm64. Gap: `CoreUI`, `AssetCatalog*`, all `IDE*`/`DVT*`. `AppKit` exists (Cocotron based, x86_64/i386) but is a reimplementation | infeasible |
| `momc`, `mapc` | arm64 | `IDEModelFoundation`, `DVTKit`, `IDEFoundation`, `DVTFoundation`, host `CoreData` | Cannot load arm64. Gap: `IDEModelFoundation`, `IDE*`/`DVT*`. A `CoreData` binary exists but is small and only a reimplementation | infeasible |
| `coremlc` (`coremlcompiler`, 10.5 MB) | arm64 | `MIL`, `Metal`, `VideoToolbox`, `Accelerate`, `CoreVideo`, `IOSurface`, `CoreAnalytics` | Cannot load arm64. Gap: `CoreML`, `MIL`. `Metal` (Vulkan-translation backend, x86_64) and the other frameworks exist as reimplementations; a Vulkan device is needed and none was tested | infeasible |
| `intentbuilderc` (and `appintentsmetadataprocessor`) | arm64 | `IDEIntentBuilderCore`, `IDEFoundation`; processor: `AppIntentsMetadataExtractor` | Cannot load arm64. Gap: `Intents`, `IDE*`, App Intents stack | infeasible |
| `realitytool` | arm64 | `RealityIO`, `RealityFoundation`, `CoreRE`, `CoreSimulator`, `Metal` | Cannot load arm64. Gap: `RealityKit` family, `CoreRE`, `CoreSimulator` | infeasible |
| `simctl` (script that `exec`s the CoreSimulator `simctl`, not in the image) | script plus arm64 helper not in image | `CoreSimulator.framework` (private, `/Library/Developer/PrivateFrameworks`) | A simulator needs the arm64 CoreSimulator service, launchd_sim and a simulated OS runtime. None exist in Darling, and Darling provides no virtual device | infeasible |

Each verdict has two independent blockers (architecture, then framework gap); either alone is enough to fail. If the architecture were solved, `ibtool`, `momc`, `intentbuilderc`, `realitytool` and `simctl` would still be infeasible (private Xcode frameworks absent, no known open source), and `coremlc` would be unknown, likely infeasible too (CoreML and MIL absent).

## 4. What would change the verdict

1. An arm64-to-x86-64 instruction translator inside or under Darling. None found upstream. QEMU user-mode TCG is an alternative (INIX-047), but then Darling is not involved.
2. The Xcode private frameworks (`IDE*`, `DVT*`, `CoreUI`, `AssetCatalog*`) loaded from the Apple image would still need the macOS system frameworks (AppKit, CoreGraphics, CoreData) at Apple-compatible behaviour. Darling's Cocotron-based AppKit and small CoreData are not that.
3. A Darling build that targets a macOS release near what Xcode 26 and 27 need. The simulated release is 11.0.

Open item: Xcode 27.x binaries were not available (INIX-045), so the architecture finding is for 26.0 only.

## 5. Runtime attempt and limits

One bounded run of the prebuilt userspace binary was attempted, extracted to scratch only, with `HOME` and `DPREFIX` in scratch:

```
systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M \
  timeout 600 root/usr/bin/darling shell /usr/bin/uname -a
```

Result, exit code 1, immediately: `Sorry, the '.../root/usr/bin/darling' binary is not setuid root, which is mandatory.` The message adds that Darling needs this to create mount and PID namespaces and perform mounts. Darling therefore cannot run unprivileged, and it also expects files under `/usr/libexec/darling`, which is absent on this host. Installing would need root, which this task forbids. So **no Mach-O file, arm64 or x86_64, was run under Darling**. Runtime is unverified; the verdicts rest on architecture, framework inventory and upstream status. Logs and extracted files are in the scratch directory `scratch/20261017-inix-046/` (not committed).

Other limits:

- The package inventory is by directory name plus `llvm-lipo`/`llvm-otool` on six binaries, not an API-level audit.
- Not tried: a source build of Darling master, or of PR #1753 (heavy, and still native-arm64 only).
- Issue text was unreadable on this host, so open Darling issues about Xcode tools were not consulted.

## 6. Sources

| Id | Source | Date |
|---|---|---|
| D1 | GitHub API `repos/darlinghq/darling` (metadata, releases, commits, contents of `README.md`, `CMakeLists.txt`, `src/startup/mldr/loader.c`, `.gitmodules`, `src/frameworks`, `src/external`) | read 2026-10-17 |
| D2 | GitHub API `repos/darlinghq/darling/pulls/1753` and pulls listing | read 2026-10-17 |
| D3 | Release asset `debs_20260608.zip` of `v0.1.20260608`, extracted to scratch | downloaded 2026-10-17 |
| D4 | `inix-045-apple-host-dependencies.md` (PR [#16](https://github.com/DynacomSolutions/iNIX/pull/16)) | 2026-10-17 |
