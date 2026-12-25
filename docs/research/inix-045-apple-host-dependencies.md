# INIX-045: irreducible Apple-host executable dependencies

Task: 9.INIX-045 in `TASKS.md`. Access date for every source below: **2026-10-17**. Everything was done on x86-64 Linux (kernel 7.1.5-arch1-2). No Apple binary was executed. No Apple binary or SDK content is committed; only names, sizes, architectures and install names are recorded.

## 1. Scope and method

- **Question.** For each tool an Xcode build invokes, which Apple executable is it, what CPU slices does it ship, what does it link against, and is there a Linux open-source replacement good enough to remove it from the build?
- **Apple input.** The local Xcode 26.0-era disk image (`downloads/xcode-disk-26/partition/1.hfsx`, the HFS+ partition of the image whose hashes are recorded in the linux-toolchain-probes note). The 26.0 version is taken from that note and from the platform `SDKSettings`. This is one major version behind current stable (Xcode 27.1, per 1.INIX-002). **Every architecture and dependency claim below is for Xcode 26.0 and must be re-checked against 27.x once a 27 Xcode image is available.** No Xcode 27 toolchain was obtainable (1.INIX-002 section 6; download redirects to an authorisation requirement).
- **Listing.** `hfstar` (hfsfuse commit `3f49d96`, from the probes note) streamed the full partition to `tar -tv` (about 158 000 entries). The listing was used to find tools. The full partition was not hashed again.
- **Binary reads.** About 70 tool binaries were copied out with `hfsdump read` into scratch only (`.../scratch/20261017-inix-045/bin`, not committed). Architectures came from `llvm-lipo -archs` and install names from `llvm-otool -L`, both LLVM 23.1.3 (`downloads/llvm-23.1.3`). No `file` or `otool` from Apple was used.
- **Replacement smoke test.** One C file was compiled with LLVM 23.1.3 for `arm64-apple-macos27.0` and `x86_64-apple-macos12.0`, linked with `ld64.lld`, then passed through `llvm-lipo -create`, `llvm-strip -S`, `llvm-install-name-tool -id`, `llvm-libtool-darwin -static`, `llvm-ar`, `llvm-ranlib`, `dsymutil`, `llvm-otool -L` and `llvm-nm`. All exited 0 and `llvm-lipo -archs` reported `x86_64 arm64`. This is a freestanding object with no SDK frameworks; it shows the tools run and parse Mach-O, nothing more.
- **Maturity evidence** is GitHub repository metadata (stars, last push, latest release) read through the GitHub API on 2026-10-17, plus the local README or `--help` of the downloaded copies. Stars and push dates show activity, not correctness. A replacement is only called **replaceable** where this repository, 1.INIX-002 or the probes note has a passing Linux result for that function; otherwise the verdict is **partial** or **unknown**.

Verdict meaning:
- **replaceable**: a Linux-runnable open-source tool exists and a passing result exists for the function in scope.
- **partial**: a candidate exists but covers a subset, or has no passing evidence for the current SDK/format, or needs an Apple-only input.
- **irreducible**: no known Linux replacement and the Apple tool depends on macOS-only frameworks or services, so removing it needs either a new implementation or running Apple code (Darling/QEMU, INIX-046/047).
- **unknown**: not enough evidence either way. Left visible on purpose.

## 2. Findings that matter most

1. **Every Apple executable inspected is arm64 only.** All 63 Mach-O executables extracted from the Xcode 26.0 Developer, toolchain and SharedFrameworks directories (30 + 26 + 6 + `migcom`) report `arm64` from `llvm-lipo -archs`: no x86_64, no arm64e. The Platform helpers `assetutil`, `layerutil`, `traitsutil` and `pngcrush` are `arm64 arm64e`. The macOS-hosted `CoreUI` asset runtime and the toolchain dylibs (`libclang`, `libLTO`, `libtapi`, `libcodedirectory`) are `arm64`. Running any of them on x86-64 therefore needs ARM64 emulation (INIX-047) or a compatibility layer that also translates ARM64 (INIX-046). It is not a matter of selecting an x86_64 slice.
2. **Apple's `clang`, `ld`, `lipo`, `ar`, `strip`, `dsymutil`, `codesign_allocate` link only `libSystem`/`libc++` (and a few toolchain dylibs).** Their dependency closure is small, so they are the best Darling/QEMU candidates and also the easiest to replace with LLVM.
3. **The resource compilers are thin shims over large private-framework stacks.** `actool`, `ibtool` and `ictool` are 92 KB executables that link only `Security`; they daemonise `ibtoold`, which links `CoreUI`, `AssetCatalogFoundation`, `AssetCatalogKit`, `IBAutolayoutFoundation`, `IDEInterfaceBuilderKit`, `DVTFoundation`, `IDEFoundation` and `IDEKit` (from `Xcode.app/Contents/Frameworks`/`SharedFrameworks`) and macOS `Cocoa`/`AppKit`/`ApplicationServices`/`CoreGraphics`/`CoreServices`. Xcode ships `CoreUI` in a private AssetRuntime directory, but AppKit, Foundation and CoreGraphics come from the host macOS, which is not in the image. `momc`/`mapc` link `IDEModelFoundation`, `DVTKit`, `IDEFoundation` and host `CoreData`.
4. **`metal` is not in Xcode 26.0.** The toolchain `metal` is a 107 KB shim containing the string `error: cannot execute tool '%s' due to missing Metal Toolchain; use: xcodebuild -downloadComponent MetalToolchain`. The real compiler, `metallib` and AIR tooling arrive as a separate downloadable component. That component was not obtained here, so Metal architecture and dependencies are **unknown**.
5. **`xcodebuild` is a 100 KB launcher.** It links `DVTSystemPrerequisites` and loads `DVTFoundation`, `IDEFoundation` via `@executable_path/../../../Frameworks` and `SharedFrameworks`. The build engine is a separate arm64 service, `XCBBuildService` (51 KB), with `SWBBuildService` (54 KB, Swift Build) beside it in the same image. Xcode 26.0 therefore already contains the open-source Swift Build engine as an Apple binary.
6. **Swift Build specs name the Apple tools, they do not replace them.** The open `swiftlang/swift-build` specs call `actool`-family, `coremlc compile`, `xcstringstool compile`, `/usr/bin/codesign` (`ExecPath`, with `CODESIGN_ALLOCATE`), Metal, `libtool`, `lipo`, `ld` and others (spec files listed in section 5). Using Swift Build on Linux still requires a stand-in for each of those executables.
7. **Several tools named in the task are not in Xcode at all**: `plutil`, `codesign`, `productbuild`, `pkgbuild`, `xcrun`, `security`, `ditto`, `iconutil`, `sips`, `PlistBuddy`, `hdiutil`. The full listing contains none of them (only `Developer/usr/bin/ibtool` matched my filter). They are macOS system tools (`/usr/bin`, `/usr/libexec`) and were not available for inspection. Architecture and dependency data for them is **not available locally** and is marked `n/a (OS tool)`.
8. **`altool` is present** (`SharedFrameworks/ContentDelivery.framework/.../Resources/altool`, arm64, links `ContentDelivery`, `Security`). Apple states notarisation moved to `notarytool`; this document did not retrieve a primary page confirming `altool` upload retirement, so its status for App Store upload is **unverified**.

## 3. Tool inventory

Columns: **Apple arch** is from `llvm-lipo -archs` on the Xcode 26.0 binary. **Key links** are non-trivial install names from `llvm-otool -L` (libSystem, libc++, libobjc, libz and Swift runtime shims omitted). `shim` = small launcher/script.

### 3.1 Compile, link and binary utilities

| Tool (Xcode 26.0 path) | Apple arch | Key links | Linux candidate (source) | Maturity evidence | Verdict |
|---|---|---|---|---|---|
| `clang` (toolchain, 131 MB) | arm64 | `libresolv`, `libz` | LLVM clang 23.1.3, [llvm/llvm-project](https://github.com/llvm/llvm-project) | 41 086 stars, pushed 2026-10-16. Probes note: 20 SDK canaries, 10 targets, pass; macOS AppKit apps for arm64 and x86_64 built | replaceable |
| `swiftc` / `swift-frontend` (169 MB) / `swift-driver` | arm64 | stack of `lib_CompilerSwift*`, `libSwiftDriver` (all in toolchain), `libz` | Swift 6.4.1 Linux toolchain, [swiftlang/swift](https://github.com/swiftlang/swift), release `swift-6.4.1-RELEASE` published 2026-10-15; xtool SDK path, [xtool-org/xtool](https://github.com/xtool-org/xtool) | 70 508 stars, pushed 2026-10-16. Local `swift-6.4.1` present. Probes note: Foundation import attempt failed (missing `stdarg.h`, obsolete module data); retry with overlay **pending**. No Swift app compiled for Apple targets in any input | partial |
| `ld` (toolchain, 2.2 MB) and `ld-classic` | arm64 | `libtapi`, `libcodedirectory`, `libLTO`, `libswiftDemangle`, `Foundation`, `CoreAnalytics` (`ld-classic`: `libxar`, `libtapi`) | `ld64.lld` 23.1.3 (LLVM); alt: [tpoechtrager/cctools-port](https://github.com/tpoechtrager/cctools-port) | cctools-port 815 stars, pushed 2026-04-03, latest release tag dated 2016-06-25. LLD proven by probes note on arm64 and x86_64 macOS plus ios, tvos, watchos, xros device and simulator. LLVM 18 rejected `xros`; 22.1.8 and 23 accept it | replaceable |
| `Developer/usr/bin/ld` | arm64 | `libSystem` only (51 KB) | same as above | shim, no independent function | replaceable |
| `lipo` | arm64 | none beyond libSystem | `llvm-lipo` 23.1.3; `rcodesign macho-universal-create` | Smoke test above: create and `-archs` pass | replaceable |
| `ar`, `ranlib`, `libtool` | arm64 | libSystem only | `llvm-ar`, `llvm-ranlib`, `llvm-libtool-darwin` 23.1.3 | Smoke test: static archive built and listed | replaceable |
| `strip`, `bitcode_strip`, `segedit`, `install_name_tool`, `vtool` | arm64 | `libcodedirectory` | `llvm-strip`, `llvm-install-name-tool` 23.1.3; no LLVM `vtool` or `segedit` equivalent found | Smoke test: `llvm-strip -S` and `llvm-install-name-tool -id` pass on thin Mach-O only. Strip of linked frameworks, fat files and signed files not tested. `vtool` function (rewrite `LC_BUILD_VERSION`) has no verified Linux tool: unknown. `bitcode_strip` is moot for Xcode 14+ (not verified here) | partial |
| `nm-classic`, `otool-classic`, `dyld_info`, `size-classic` | arm64 | libSystem only | `llvm-nm`, `llvm-otool`, `llvm-objdump`, `llvm-size` 23.1.3 | Used throughout this task | replaceable |
| `dsymutil` (40 MB) | arm64 | `CoreFoundation`, `libz` | `dsymutil` 23.1.3 (same LLVM source) | Smoke test: runs and writes a `.dSYM`. UUID/Swift-DWARF parity with Apple's build not tested | replaceable |
| `tapi`, `readtapi` | arm64 | `libz` | `llvm-readtapi` 23.1.3 reads `.tbd` | `ld64.lld` consumed SDK `.tbd` stubs in the probes note | replaceable |
| `swift-stdlib-tool` | arm64 | libSystem only | copy the Swift runtime dylibs listed in the SDK; xtool does this for iOS | no standalone test; function is file copying plus `codesign` | partial |
| `docc` | arm64 | `Foundation`, `CryptoKit`, Swift shims | [swiftlang/swift-docc](https://github.com/swiftlang/swift-docc) (Swift Linux) | 1 370 stars, pushed 2026-10-16; not required for app builds | replaceable |
| `mig`, `migcom`, `iig` | arm64 / script | libSystem only | no Linux port found | not required by the target apps (Mach IPC); not searched deeply | unknown |

### 3.2 Resource compilers

| Tool | Apple arch | Key links | Linux candidate (source) | Maturity evidence | Verdict |
|---|---|---|---|---|---|
| `actool` (asset catalogues; shim to `ibtoold`) | arm64 | `Security`; `ibtoold`: `CoreUI`, `AssetCatalogFoundation`, `AssetCatalogKit`, `IDEInterfaceBuilderKit`, `AppKit`, `Cocoa`, `CoreGraphics` | [xtool-org/AssetKit](https://github.com/xtool-org/AssetKit) (MIT, clean-room, `.xcassets` to `Assets.car`, targets CoreUI 970); [viraptor/actool](https://github.com/viraptor/actool) | AssetKit: 2 stars, pushed 2026-05-25, no releases. README: supports imageset (PNG, SVG, JPG), colorset, appiconset (PNG only); excludes PDF, data sets, sticker sets, AR objects, and says macOS/tvOS/watchOS variants are limited to what structural attribute IDs encode; emits one rendition per tuple; needs `rsvg-convert` for SVG. Its only authoritative verification is a macOS-only test using Apple's `assetutil`. viraptor/actool: 11 stars, pushed 2026-06-03, not evaluated | partial |
| `assetutil`, `layerutil`, `traitsutil` (Platform helpers) | arm64, arm64e | not extracted | none found; AssetKit sidesteps them | needed only to inspect or post-process `.car`; unknown whether any build step requires them | unknown |
| `ibtool` / `ibtool3` / `ibtoold` (xib, storyboard, `nib`) | arm64 | `IDEInterfaceBuilderKit`, `IBAutolayoutFoundation`, `AppKit`, `CoreUI` | none found. [davidquesada/ibtool](https://github.com/davidquesada/ibtool) (93 stars, last push 2017-04-09, Python) | not a compiler for current storyboards. 1.INIX-002 notes Xcode 27 IB can compile UIKit documents without a simulator (`toolchain` mode), which only removes the runtime-download requirement | irreducible |
| `ictool` (Icon Composer `.icon`) | arm64 | `Security` shim, same pattern as `actool` | none found | no search hit; format not documented in any input | unknown |
| `momc` (Core Data model) / `mapc` (mapping model) | arm64 | `IDEModelFoundation`, `DVTKit`, `IDEFoundation`, `DVTFoundation`, host `CoreData` | none found | search for an open implementation returned no result; `.mom`/`.momd` compiled formats are undocumented | irreducible |
| `coremlc` -> `coremlcompiler` (10.5 MB) | arm64 | `MIL`, `Metal`, `VideoToolbox`, `Accelerate`, `CoreVideo`, `IOSurface`, `CoreAnalytics` | [apple/coremltools](https://github.com/apple/coremltools) (BSD-3, 5 435 stars, pushed 2026-09-30) converts models to `.mlpackage` but does not produce `.mlmodelc` | I have no evidence that coremltools compiles to `.mlmodelc` on Linux; not verified | irreducible |
| `xcstringstool` | arm64 | `XCStringsParser`, `SwiftSyntax`, `SwiftParser`, `Combine`, `ArgumentParserInternal` | none found. Swift Build spec shows the interface: `xcstringstool compile [options] --output-directory <dir> <input>` and a `--dry-run` output listing, [XCStrings.xcspec](https://github.com/swiftlang/swift-build/blob/main/Sources/SWBApplePlatform/Specs/XCStrings.xcspec) | `.xcstrings` is JSON and `.strings`/`.stringsdict` are plist, so a reimplementation looks tractable but none exists in my search (third-party `xcstrings` hits are editors/translators, e.g. [liamnichols/xcstrings-tool](https://github.com/liamnichols/xcstrings-tool), 372 stars, which generates Swift constants and does not compile) | partial |
| `genstrings` | arm64 | `XCStringsParser`, `Foundation` | GNU gettext is a different format; none equivalent found | not needed at build time (source-to-`.strings` extraction) | unknown |
| `intentbuilderc`, `appintentsmetadataprocessor`, `appshortcutstringsprocessor`, `appintentsnltrainingprocessor` | arm64 | `IDEIntentBuilderCore`, `IDEFoundation`; processor: `AppIntentsMetadataExtractor` | none found | only needed if the app uses Intents/App Intents; Swift Build specs `Intents.xcspec`, `AppIntentsMetadata.xcspec` name them | irreducible |
| `realitytool` (RealityKit assets) | arm64 | `RealityIO`, `RealityFoundation`, `CoreRE`, `CoreSimulator`, `Metal` | none found | OpenUSD exists, but a `.reality` writer was not found | irreducible |
| `TextureConverter`, `TextureAtlas` | arm64 | `AppKit`, `Metal`, `ImageIO`, `Accelerate`, `CoreGraphics` | none found for Apple formats; Metal Developer Tools for Windows (below) list a texture converter in the probes note's reading | no Linux evidence | unknown |
| `pngcrush` (Apple), `iphoneos-optimize` (perl script) | arm64, arm64e | `ImageIO`, `CoreGraphics`, `ApplicationServices` | [DHowett/pincrush](https://github.com/DHowett/pincrush) (CgBI PNG optimiser, 60 stars, last push 2017-02-12) | old; modern iOS accepts standard PNG, but Apple's `CopyPNGFile` spec still invokes `pngcrush` (not verified whether the step is required) | partial |
| `metal`, `metallib`, `metal-package-builder` | `metal` shim arm64; real compiler **not in image** | `metal-package-builder`: `MetalPerformanceShaders`, `Metal` | Apple Metal Developer Tools for Windows ([page](https://developer.apple.com/metal/tools/): "Windows-hosted tools, headers and libraries ... for iOS, macOS, and tvOS", Linux not mentioned) run under Wine; [imperatormk/metal-ir-pipeline](https://github.com/imperatormk/metal-ir-pipeline) (LLVM IR to AIR to metallib, 7 stars, pushed 2026-04-08); [KhronosGroup/SPIRV-Cross](https://github.com/KhronosGroup/SPIRV-Cross) emits MSL source only | Wine run not attempted. No evidence of watchOS or visionOS in the Windows package. A shader-free app does not need this stage | unknown |

### 3.3 Signing, packaging, distribution, devices

| Tool | Apple arch | Key links | Linux candidate (source) | Maturity evidence | Verdict |
|---|---|---|---|---|---|
| `codesign` (OS tool) | n/a (OS tool) | `Security`; Swift Build spec runs `/usr/bin/codesign` with `CODESIGN_ALLOCATE=codesign_allocate` | `rcodesign sign/verify`, [indygreg/apple-platform-rs](https://github.com/indygreg/apple-platform-rs) (`apple-codesign` 0.29.0, tag dated 2024-11-29, 869 stars, pushed 2026-10-10) | Probes note: signed macOS `.app` for arm64 and x86_64 with ad-hoc signature, tampering rejected at code page 0. Distribution identity signing, entitlements and provisioning profiles for iOS not exercised. xtool stubs `codesign` with `/bin/true` in its SDK builder, so real signing is separate | partial |
| `codesign_allocate`, `xcsigningtool`, `xarsigner` | arm64 | `xcsigningtool`: `DVTPortal`, `IDEFoundation` (Apple developer portal) | rcodesign (own signing implementation) | `xcsigningtool` talks to the Apple developer portal; the function (profile and certificate management) is covered at best by App Store Connect API clients, not tested | partial |
| `notarytool` | arm64 | `DiskImages`, `PackageKit`, `Network`, `AuthKit`, `CryptoKit`, `libxar` | `rcodesign notary-submit/-wait/-log/-list` (present in the downloaded 0.29.0 binary `--help`) | Local help lists them. No submission was made (needs credentials). Whether a live notarisation passes is untested | partial |
| `stapler` | arm64 | `Security`, `libxar`, `CoreServices` | `rcodesign staple` | help lists it; not run | partial |
| `productbuild`, `pkgbuild` (OS tools) | n/a (OS tool) | not available locally | `apple-flat-package` crate, README: "could be used to reimplement ... `pkgbuild` and `productbuild`" ([apple-platform-rs](https://github.com/indygreg/apple-platform-rs)); `apple-bom`, `apple-xar` crates; [hogliux/bomutils](https://github.com/hogliux/bomutils) (117 stars, pushed 2024-10-28); [mackyle/xar](https://github.com/mackyle/xar) | the README states it could be done, not that a CLI exists in the downloaded `rcodesign` (its `--help` has no pkg-build command). No built package was produced here | partial |
| `altool`, `altoolShim`, `swinfo`, `TransporterShim` | arm64 | `ContentDelivery`, `Security` | none verified (App Store Connect API has upload endpoints, not verified here); `iTMSTransporter` not inspected | not tested; credentials needed | unknown |
| `plutil`, `PlistBuddy` (OS tools) | n/a (OS tool) | not available locally | [libimobiledevice/libplist](https://github.com/libimobiledevice/libplist) `plistutil` (641 stars, pushed 2026-09-29); Python `plistlib`; `rcodesign` handles plists internally | binary/XML/JSON conversion is covered by libplist's documented purpose; not run here. `PlistBuddy` edit syntax has no direct clone found | replaceable |
| `CreateIPA`, `ipatool` | arm64; Ruby script | `AppleArchive`, `Bom`; ipatool is `#!/usr/bin/ruby` | an `.ipa` is a ZIP of `Payload/`; `zip` or xtool | format property, not a measured result | replaceable |
| `simctl`, `xcdevice`, `devicectl` | `simctl` is a bash script that `exec`s `/Library/Developer/PrivateFrameworks/CoreSimulator.framework/.../simctl` (not in image) | `xcdevice`: `MobileDevice`, `DTDeviceKitBase`, `IDEFoundation`; `devicectl`: zsh script | device install: [libimobiledevice/libimobiledevice](https://github.com/libimobiledevice/libimobiledevice) (8 263 stars, pushed 2026-06-10), [doronz88/pymobiledevice3](https://github.com/doronz88/pymobiledevice3) (2 883 stars, pushed 2026-10-16); xtool installs iOS apps | simulator: no replacement; the task brief says a simulator binary is not a Linux simulator. Device install is runtime/distribution scope (INIX-040 to 042), not build | simulator irreducible; device install partial |
| `xcodebuild` | arm64 | `DVTSystemPrerequisites` -> `DVTFoundation`, `IDEFoundation` | [swiftlang/swift-build](https://github.com/swiftlang/swift-build) (Apache-2.0, 2 246 stars, pushed 2026-10-16, release `swift-6.4.0-RELEASE`) plus xtool | project parsing and `.xcodeproj` integration were not tested; xtool SDK builder needs Swift 6.4 or later and substitutes OpenAppleMacros plug-ins (probes note). Swift Build specs still name the Apple resource tools above | partial |
| `XCBBuildService`, `SWBBuildService` | arm64 | `SWBBuildService` is a launcher for the open-source engine | Swift Build (as above) | these are Apple builds of the code in the repository above | replaceable |

## 4. Architecture and link summary (extracted binaries)

Source: `llvm-lipo -archs` over every extracted file. Counts are over executables, not scripts.

| Group | Files checked | Result |
|---|---|---|
| `Developer/usr/bin` Mach-O | 30 | all `arm64` |
| `Toolchains/XcodeDefault.xctoolchain/usr/bin` Mach-O | 26 (plus `libexec/migcom`; `ranlib` is a symlink to `libtool`) | all `arm64` |
| `SharedFrameworks` helpers (`altool`, `altoolShim`, `swinfo`, `TransporterShim`, `XCBBuildService`, `SWBBuildService`) | 6 | all `arm64` |
| Platform helpers (`assetutil`, `layerutil`, `traitsutil`, `pngcrush`) | 4 | `arm64 arm64e` |
| Platform `swift-plugin-server`, `csent`; `CoreUI` | 3 | `arm64` |
| Toolchain dylibs (`libclang`, `libLTO`, `libtapi`, `libcodedirectory`) | 4 | `arm64` |
| Scripts (not Mach-O) | `as` (zsh), `mig` (bash), `simctl` (bash), `devicectl` (zsh), `iphoneos-optimize` (perl), `ipatool` (ruby) | architecture-independent but call arm64 tools |

SDK-level architecture data (x86_64 simulator slices, `arm64e`, `arm64_32`) is a different question and is in `inix-002-platform-matrix.md` section 3.

## 5. Evidence sources

| Id | Source | Date | Used for |
|---|---|---|---|
| E1 | Local `downloads/xcode-disk-26/partition/1.hfsx` listing and extracted binaries | image dated 2025-09-20 in listing; read 2026-10-17 | architectures, install names, strings |
| E2 | `linux-toolchain-probes/docs/research/linux-container-probes.md` (checkpoint 2026-10-17, unmerged) | 2026-10-17 | probe results, image hashes, Metal-for-Windows lead |
| E3 | `inix-001-build-path-audit.md`, `inix-002-platform-matrix.md`, `inix-005-dependency-and-sensitive-config.md` (unmerged PRs) | 2026-10-17 | legacy stages, Xcode 27 facts, local inventory |
| E4 | GitHub API repository metadata (stars, `pushed_at`, latest release) for the repositories linked in the tables | read 2026-10-17 | maturity evidence |
| E5 | [swiftlang/swift-build specs](https://github.com/swiftlang/swift-build/tree/main/Sources/SWBApplePlatform/Specs) (`CoreML`, `XCStrings`, `AssetCatalogCompiler`, `CoreData`, `IBStoryboard*`, `Metal*`, `RealityAssets`, `Intents`, `AppIntentsMetadata`, `CopyPNGFile`, `Lipo`, `DarwinLibtool`; and `SWBUniversalPlatform/Specs/CodeSign.xcspec`) tree at `main` | read 2026-10-17 | which Apple executables Swift Build invokes |
| E6 | Local `rcodesign` 0.29.0 `--help`; `assetkit-e763558/README.md` | 2026-10-17 | replacement capability lists |
| E7 | [Apple Metal tools page](https://developer.apple.com/metal/tools/) | read 2026-10-17 | Windows-hosted Metal tools; no Linux mention |
| E8 | GitHub repository search (queries: `ibtool`, `momc coredata`, `mlmodelc`, `xcstrings`, `actool`, `metallib`, `CgBI`, `bomutils xar pkg`) | 2026-10-17 | absence evidence for replacements |

## 6. Unknowns left open

| Unknown | Why it matters | How to close |
|---|---|---|
| Whether Xcode 27.1 tools keep the same architecture/link profile | all data is 26.0 | repeat section 4 on a 27.x image once obtained (INIX-006) |
| Metal Toolchain component contents | `metal`, `metallib`, `metal-package-builder` | obtain the component from an Apple download, or test Metal Developer Tools for Windows under Wine (INIX-046 scope) |
| Behaviour of OS tools `codesign`, `plutil`, `productbuild`, `pkgbuild`, `security`, `xcrun` | not in the Xcode image | extract from a macOS installer/SDK image if one is permitted; otherwise rely on rcodesign/libplist tests |
| Whether the open `actool` replacements are accepted by iOS for the required platforms and Xcode 27 formats | AssetKit targets CoreUI 970 (Xcode 26), 2 stars | produce `Assets.car` from a fixture and validate with a device (runtime evidence, separate) |
| `.mlmodelc`, `.momd`, compiled storyboard (`.storyboardc`/`.nib`) formats | no open writer found | black-box format study, or run Apple tools under emulation (INIX-046/047) |
| Which of `assetutil`, `layerutil`, `traitsutil`, `pngcrush` are required by a minimal build | affects whether Apple helper binaries are needed at all | trace a Swift Build run with only a minimal app |
| `altool`/Transporter upload path on Linux | distribution row INIX-041 | read App Store Connect API upload docs; test with real credentials (out of scope here) |

## 7. Consequence for INIX-046 and INIX-047

- Candidates worth a Darling probe are the few Apple tools with a small closure: `clang`, `ld`, `lipo`, `dsymutil`, `codesign_allocate`. These already have LLVM replacements, so they are low value.
- The tools that have no replacement (`ibtool`/`actool` fallback, `momc`, `coremlc`, `intentbuilderc`, `realitytool`, `xcstringstool` if not reimplemented) sit on `AppKit`, `CoreData`, `Metal`, `CoreUI`, `CoreGraphics` and `Foundation` from the host macOS. Darling must supply those frameworks, and every one of these binaries is arm64 only, so Darling on x86 does not apply without ARM64 translation. INIX-046 should state the CPU architecture finding (section 2, item 1) first.
- QEMU TCG on x86 (INIX-047) is the only route that runs the arm64 binaries unchanged; it also needs the macOS host frameworks and, for the Xcode 27 launch path, an Apple-silicon-only host (1.INIX-002).
