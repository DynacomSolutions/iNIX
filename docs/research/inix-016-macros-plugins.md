# INIX-016: Swift macros and build plugins on Linux

Task: 3.INIX-016. Date 2026-10-17. All steps ran on x86-64 Linux (kernel 7.1.5); no Apple host. Evidence: `docs/research/evidence/inix-016-evidence.json` (`evidence-v1`, validated with `jsonschema`). Fixture: `examples/macros-plugins`. Driver: `scripts/macros/` (`cell.sh`, `make_evidence.py`). Nothing was run on a device, so runtime is `unverified`.

## 1. Setup

- Toolchain: Swift 6.4.1 for Ubuntu 24.04. Backend: `--build-system native` (the Swift Build backend still fails, see 3.INIX-013).
- Swift SDK: the global `~/.swiftpm/swift-sdks/darwin.artifactbundle` (xtool 1.22.2, Xcode 27.0 SDKs), read-only. See section 6 for the overlay needed.
- Fixture (`swift-tools-version 6.0`, iOS 17 and macOS 14 minimum):
  - `MacroImpl`: `.macro` target with a `#stringify` expression macro, `swift-syntax` pinned `exact: "604.0.0"` (revision `050f1a34...`; the checkout is 13 MB).
  - `MacrosLib`: declares the macro. `AppCore`: an `@Observable` model, `#stringify(1 + 2)` and a generated file. `AppUI`: SwiftUI view with `@State`, `@Environment`, an `@Entry` key, and `#Preview` containing `@Previewable @State`.
  - `Codegen`: executable that writes `Generated.swift`; `CodegenPlugin`: build tool plugin running it for `AppCore`; `HostInfoPlugin`: command plugin (`swift package plugin host-info`) running it.
  - `PROBES=1` adds six one-file targets, one per Apple macro module (section 4). They are built one at a time with `--target`.
- Builds ran in a memory-limited `systemd-run --user --scope` (8G high, 12G max). Scratch use stayed near 4.2 GB.

## 2. Results per cell

Command shape: `swift build --swift-sdks-path <overlay> --swift-sdk <sdk> --build-system native -c <config> --scratch-path <dir> -v`.

| Cell | Result | Detail |
|---|---|---|
| host-native (Linux, all targets) | **fail** | `Views.swift:2:8: error: no such module 'SwiftUI'`. Expected: SwiftUI has no Linux build. |
| host-core (`--target AppCore`) | pass | Macro, `@Observable`, build tool plugin and generator all run on the host; `generatedByHost = "linux"`. |
| mac-native (arm64-apple-macosx, debug) | **fail** | `Applying debug entitlements to .../arm64-apple-macosx/debug/Codegen failed: unable to spawn process 'codesign' (No such file or directory)`. Every macro and plugin step before it passed. The trigger is the `Codegen` executable product, not the macros. |
| mac-native-stub (debug, logging `codesign` stub) | pass | |
| mac-native-rel (release) | pass | No `codesign` call. |
| ios-native (arm64-apple-ios, debug) | pass | `-dump-macro-expansions` shows expansions for `@Observable`, `#stringify`, `@Entry`, `@State` and `#Preview`. |
| ios-native-rel | pass | |
| sim-native (arm64-apple-ios-simulator, debug) | pass | |
| mac-swb, ios-swb (`--build-system swiftbuild`) | **fail** | `error: unable to find platform for 'macosx'` and `'iphoneos'`, as in 3.INIX-013. Not explored further. |
| plugin-host (`swift package plugin host-info`, no SDK) | pass | Default (Swift Build) backend, host only. |
| plugin-ios (same with `--swift-sdk arm64-apple-ios`) | **fail** | `unable to find platform for 'iphoneos'` (default backend). |
| plugin-ios-native (same with `--build-system native`) | pass | Runs the host tool `Codegen-tool`, prints `generatedByHost = "linux"`. |

Not run: tvOS, watchOS, visionOS, macOS x86_64, `swift test` of the macro, Swift Testing macros (`@Test`, `#expect`), execution of any output.

## 3. Linux host plugins versus Apple target libraries

From `file` and `llvm-objdump` on the iOS debug scratch directory:

| Artefact | Format | Role |
|---|---|---|
| `x86_64-unknown-linux-gnu/debug/MacroImpl-tool` | ELF x86-64 | the custom macro, loaded by `swift-frontend` with `-load-plugin-executable` |
| `x86_64-unknown-linux-gnu/debug/Codegen-tool` | ELF x86-64 | generator run by the build tool and command plugins |
| `plugins/cache/CodegenPlugin`, `HostInfoPlugin` | ELF x86-64 | the plugin binaries themselves (SwiftPM compiles manifests and plugins for the host) |
| `swift-syntax` objects under `x86_64-unknown-linux-gnu` (278 `.o`) | ELF x86-64 objects | linked only into the host macro plugin |
| `arm64-apple-ios/debug/AppCore.build/Model.swift.o`, `AppUI.build/Views.swift.o`, `MacrosLib.swift.o` | Mach-O arm64 objects | the Apple target library; `platform ios`, `minos 17.0` |
| `arm64-apple-ios/debug/Codegen` | Mach-O arm64 executable | the same `Codegen` source built as a target product; never run, and the reason macOS debug needs `codesign` |

A `strace -f -e trace=execve` of a native iOS build (`--target AppUI`) shows these process starts: 314 `swift-frontend`, 4 `MacroImpl-tool`, 1 `CodegenPlugin`, 1 `Codegen-tool`, and 5 starts of `darwin.artifactbundle/OpenAppleMacrosServer`. No Mach-O is executed. The generated file exists once under `plugins/outputs/.../destination/CodegenPlugin/`. Plugin tools are therefore built for the host even when `--swift-sdk` selects an Apple target; target code only ever goes through `swift-frontend` and `ld64.lld`.

## 4. Macro implementations on Linux

The compiler loads implementations three ways here: in process from the Linux toolchain (`-plugin-path .../lib/swift/host/plugins`), from a package macro target (`-load-plugin-executable`), or from the Swift SDK through `-external-plugin-path <platform>/Developer/usr/lib/swift/host/plugins#<platform>/Developer/usr/bin/swift-plugin-server`. SwiftPM adds the third form on its own for the bundle's platform directories.

The bundle's `swift-plugin-server` for every platform is a symlink to `OpenAppleMacrosServer`, a 69 MB static x86-64 ELF. The `libSwiftUIMacros.so`, `libPreviewsMacros.so` and `libFoundationModelsMacros.so` files beside it are empty (0 bytes) placeholders; the server contains the implementations.

Macro modules declared by the Xcode 27.0 iOS SDK interfaces (count of macro types per module, from `#externalMacro(module:type:)`), against what Linux provides:

| Module | Macros | Linux implementation | Probe result |
|---|---|---|---|
| ObservationMacros | `@Observable`, `@ObservationTracked`, `@ObservationIgnored` (3) | OSS `libObservationMacros.so` in the Swift 6.4.1 toolchain | pass (iOS, macOS) |
| SwiftMacros | `@DebugDescription`, `@TaskLocal`, `@Swiftify...`, `@DistributedResolvable` (5 declared) | OSS `libSwiftMacros.so` | `@DebugDescription` passes |
| SwiftUIMacros (declared in `SwiftUICore`) | `@Entry`, `@State` helpers, `@Animatable` family | `OpenAppleMacrosServer` (open reimplementation; names include `EntryMacro`, `StateMacro`, `Animatable*`) | `@Entry` and `@State` pass |
| PreviewsMacros | `#Preview`, `@Previewable` (4 types) | `OpenAppleMacrosServer` | pass |
| FoundationModelsMacros | `@Generable`, `@Guide` (2) | `OpenAppleMacrosServer` | pass (with `@available(iOS 26, *)`) |
| FoundationMacros | `#Predicate`, `#Expression`, `#bundle` (3) | OSS `libFoundationMacros.so`, but unusable for Apple targets | **fail**: expansion contains `FoundationEssentials`; `cannot find 'FoundationEssentials' in scope`, `'build_Comparison(lhs:rhs:op:)' is not imported through module 'FoundationEssentials'`. Apple's SDK has no such module. `#bundle` not probed. |
| SwiftDataMacros | `@Model`, `@Attribute`, `@Relationship`, `@Transient`, `#Unique`, `#Index`, `@Query`... (10) | **none** | **fail**: `external macro implementation type 'SwiftDataMacros.PersistentModelMacro' could not be found for macro 'Model()'; plugin for module 'SwiftDataMacros' not found` |
| TipKitMacros | `@Parameter`, `#Rule` (2) | **none** | **fail**: `plugin for module 'TipKitMacros' not found` (then `type 'ProbeTip' has no member '$ready'`) |
| AppIntentsMacros | `@ComputedProperty`, `@DeferredProperty`, `@AppEntity`/`@AppIntent` schema macros, `@UnionValue` (8 types) | **none** | **fail**: `plugin for module 'AppIntentsMacros' not found` (`@ComputedProperty(title:)`) |
| Testing (`libTestingMacros.so`) | `@Test`, `#expect`, `@Suite` | OSS, in the toolchain | not probed; Swift Testing is not in the SDK interfaces searched |

The server's coverage is a reimplementation by xtool, not Apple code; behaviour differences from Apple's macros were not compared beyond successful compilation. `@Previewable` produced no entry in the expansion dump, but it compiled without a missing plugin error.

## 5. Proprietary plugin and tool inventory

| Item | Linux status | Needs |
|---|---|---|
| SwiftUI macros (`@Entry`, `@State`, `@Animatable`) | OpenAppleMacros, working | none beyond the xtool bundle; keep the bundle's server hash in evidence |
| `#Preview`, `@Previewable` | working; previews themselves (rendering) do not exist off Mac | none for build |
| `@Observable` | OSS, working | none |
| `@Generable`, `@Guide` | working | none |
| SwiftData `@Model`, `@Query`, `#Index`, `#Unique` | missing | a replacement `SwiftDataMacros` plugin or a pre-expansion step; see 3.INIX-084 |
| TipKit `@Parameter`, `#Rule` | missing | same |
| App Intents macros, and the `appintentsmetadataprocessor` / metadata extractor that emits `Metadata.appintents` | macros missing; the extractor is a macOS binary in the SDK toolchain (`AppIntentsMetadataExtractor.framework`) | replacement for both; metadata step is outside macros |
| Foundation `#Predicate`, `#Expression` | OSS macro emits Linux-only spellings | a patched `FoundationMacros` that qualifies names via `Foundation`, or an overlay; see 3.INIX-084 |
| Xcode-only build plugins and phases (`appintentsmetadataprocessor`, asset, string, intents, Core Data and Core ML compilers, Previews thunk generation) | not run. SwiftPM build tool plugins are portable; these tools are Mach-O | replacement tools (3.INIX-018, 019, 020, 078) |
| `swift-plugin-server` and `libSwiftUIMacros.so` etc. in the bundle | server is a Linux ELF; `.so` files are empty placeholders | none; do not treat the empty files as implementations |

## 6. Environmental findings

- **The global bundle lacks clang builtin headers (a regression since 3.INIX-013).** `.../XcodeDefault.xctoolchain/usr/lib/swift/clang -> ../clang/17` now holds only `lib/` and `share/`; there is no `include/`, so `float.h` resolves to the SDK's copy and the Darwin module fails: `DarwinFoundation1.modulemap:306:8: error: module '_c_standard_library_obsolete' requires feature 'found_incompatible_headers__check_search_paths'`. The directory was modified at 10:06 ICT on 2026-10-17, after 3.INIX-013 had recorded passing cells, and the unmodified `examples/swiftpm-sample` fails the same way (a release build run as a control). The bundle was not edited. A scratch overlay (`--swift-sdks-path $SCRATCH/sdks`, all entries symlinks to the real bundle except `usr/lib/swift`, which gains `clang/include` linked to the Swift 6.4.1 toolchain's `lib/swift/clang/include`) restores the build. `-Xcc -isystem` and `-Xcc -resource-dir` flags alone did not. Follow-up 3.INIX-084.
- `import Observation` fails with the same error before the overlay, so the macro cells depend on it.
- `codesign` for macOS debug executables and the Swift Build backend failures are unchanged from 3.INIX-013 (3.INIX-077, 3.INIX-078).
- Network: `swift-syntax` 604.0.0 resolved from GitHub without setup.

## 7. Verdict

Partly viable. With the header overlay, native SwiftPM on Linux builds custom macros, `@Observable`, SwiftUI `@State`/`@Entry`/`#Preview`/`@Previewable`, a build tool plugin and a command plugin for macOS arm64, iOS arm64 and the simulator. Plugins and macro implementations are Linux ELF; Apple target code is Mach-O arm64 and not executed. Gaps: SwiftData, TipKit and App Intents macros have no Linux implementation; Foundation's `#Predicate` and `#Expression` expand to code the Apple SDK cannot compile; macOS debug needs a `codesign` stand-in; the Swift Build backend does not work; the bundle needs its clang headers restored.

## 8. Reproduce

```
scripts/macros/cell.sh ios-native arm64-apple-ios native debug -Xswiftc -Xfrontend -Xswiftc -dump-macro-expansions
STUB=1 scripts/macros/cell.sh mac-native-stub arm64-apple-macosx native debug
PROBES=1 SCR=b-probe-ios scripts/macros/cell.sh probe-SwiftData-ios arm64-apple-ios native debug --target ProbeSwiftData
python3 -I scripts/macros/make_evidence.py <iNIX .data> <repo> docs/research/evidence/inix-016-evidence.json
```

The overlay and the `codesign` stub are built by hand under the scratch directory (`sdks/darwin.artifactbundle`, `stub/codesign`). `cell.sh` expects them.
