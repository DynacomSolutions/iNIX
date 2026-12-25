# INIX-014: Xcode project and workspace ingestion on Linux

Task: 3.INIX-014. Date 2026-10-17. x86-64 Linux (kernel 7.1.5), no Apple host. Evidence: `docs/research/evidence/inix-014-evidence.json` (`evidence-v1`), plan output `docs/research/artifacts/inix-014-plan.json`. Fixtures: `examples/xcodeproj-fixtures/`. Prototype: `scripts/xcodeproj-ingest/` (`ingest.py`, `selftest.py`). Earlier route notes: `linux-project-ingestion.md`; engine result: `inix-013-swiftpm-engine.md` (SwiftPM native works for Darwin, Swift Build fails). Dependency and binary formats are 3.INIX-015, not covered here.

## 1. Fixtures

Hand-written; XcodeGen and Tuist are not installed and were not fetched (Tuist's generator is a macOS tool, XcodeGen needs a Swift build and adds nothing the hand-written file does not test).

- `App.xcodeproj` (objectVersion 77): targets `App` (application) and `Core` (framework); `App` depends on `Core` through `PBXTargetDependency` and a container proxy. Debug and Release at project and target level.
- App phases in order: Run Script `Generate` (input and output path, shell `/bin/sh`), Sources, Frameworks (Core and the local package product), Resources (`hello.txt`), Copy Files `CopyFiles` (to Resources, subpath `cfg`), Embed Frameworks (`CodeSignOnCopy`). Core: Sources, Frameworks.
- `Config/`: `Debug.xcconfig` and `Release.xcconfig` include `Base.xcconfig`, which includes `Common.xcconfig` and an optional `Local.xcconfig` (absent). `$(inherited)`, `$(TARGET_NAME:lower)`, `CODE_SIGN_IDENTITY[sdk=iphoneos*]`, `OTHER_SWIFT_FLAGS[sdk=iphonesimulator*]` and an `[sdk=...][arch=x86_64]` double condition. Precedence is exercised: project `SWIFT_VERSION = 5.0` and deployment 16.0 are overridden by the xcconfig; `Core` sets `MARKETING_VERSION = 2.0` in the pbxproj against 1.0 in the xcconfig.
- Shared scheme `App` with pre and post build shell actions, two build entries, launch arguments and environment, Archive on Release.
- `Fixture.xcworkspace` references the project and `Packages/LocalKit` (SwiftPM); the project also holds an `XCLocalSwiftPackageReference` to it.

## 2. Reader survey

| Reader | Run? | Structure (targets, phases, deps) | Schemes, workspace | xcconfig and effective settings | Result |
|---|---|---|---|---|---|
| Swift 6.4.1 `swift-build`, `swift-package`, `swift-sdk` | strings scan only | no `.pbxproj` string in any of the three; only PIF types (`SWBProtocol.Project.xcodeprojPath`) | none | none | **No `.xcodeproj` loader.** The Xcode-to-PIF translation lives in Xcode, not in the open toolchain. Swift Build consumes PIF, which a client must produce (as `linux-project-ingestion.md` said) |
| `pbxproj` 4.3.3 (PyPI; needs `openstep-parser`) | yes, library only | all targets, 8 phases, build configs, dependency ids, shell script text | no | settings dictionaries per configuration, xcconfig only as a file reference id | Reads the pbxproj; resolves nothing |
| tuist/XcodeProj `b505c06` (Swift, built with SwiftPM 6.4.1 on Linux) | yes, probe in scratch | all targets, phases by type and name, configurations with xcconfig path, local package | schemes with pre/post action titles and launch config; workspace children | raw settings keys per configuration; `XCConfig.swift` exists (read, not run); no layering, no `$(inherited)`, no `[sdk=]` evaluation | Best structural reader; builds on Linux in 29 s with `-j 4` |
| `ingest.py` (this task) | yes | all of the above | schemes, workspace, local package | full chain: includes, optional include, layers, `$(inherited)`, sdk and config conditionals, modifiers | Prototype; see section 3 |

Operational note: an unrestricted `swift build` of XcodeProj under `MemoryHigh=8G` stalled for 9 minutes (about 130 compiler processes, cgroup throttled). `-j 4` finished in 29 s. Heavy Swift builds on this host need `-j`.

No generator, translator or build engine on Linux produces effective build settings from a `.xcodeproj`. `xcbuild` (archived) was not tried.

## 3. Prototype results per feature

`ingest.py <xcodeproj|xcworkspace>` emits `xcodeproj-plan-v1`: projects, targets with ordered phases, resolved settings per configuration and SDK (iphoneos, iphonesimulator), a `swiftc` argument vector per target, schemes, packages, an `unsupported` list and a `semantics_unverified` list. The self-test asserts the phase count and order, so a dropped phase fails the test.

| Feature | Read | Resolved | Buildable mapping |
|---|---|---|---|
| Targets and dependency graph | yes | yes | direct: App depends on Core |
| Configurations Debug and Release | yes | yes | direct |
| xcconfig include chain, optional include | yes | yes (absent optional include is recorded) | direct; a missing required include aborts |
| `[sdk=]` and `[config=]` conditions, `$(inherited)`, `:lower`, `:c99extidentifier` | yes | yes | direct |
| `[arch=]` conditions | yes | **not resolved**: need a target architecture; listed as `deferred_condition` | open |
| Layer precedence (project, xcconfig, pbxproj) | yes | yes, from documentation | `semantics_unverified` until a Mac oracle exists |
| Sources, Frameworks | yes | yes | direct |
| Resources (plain files) | yes | yes | direct copy |
| Resources needing `actool`, `ibtool`, `.strings` compilation | detected by extension | n/a | needs migration (INIX-013 and 3.INIX-016 own the tools) |
| Copy Files | yes (destination, subpath, attributes) | yes | direct copy |
| Embed Frameworks with `CodeSignOnCopy` | yes | yes | copy direct, signing is a separate stage: flagged |
| Run Script with input/output paths | yes, full script text kept | paths kept literal (`DERIVED_FILE_DIR` is not modelled) | **needs migration** |
| Shared scheme, pre and post actions | yes | n/a | build entries and launch metadata direct; the two shell actions **needs migration** |
| Local SwiftPM package (project and workspace) | yes | n/a | direct, hand to SwiftPM |
| Remote package | detected | n/a | direct but needs network (INIX-012) |
| Unknown phase, aggregate or legacy target, build rules, user schemes | reported | n/a | `unsupported`, never skipped |

Smoke build: the `swiftc` vector the plan produced for `Core`, Debug, iphoneos (`-target arm64-apple-ios17.0 ... -DCOMMON -DBASE -DDEBUG -parse-as-library -emit-module -c Core/Core.swift`), with `$SDKROOT` set to the xtool iPhoneOS 27.0 SDK, compiled on Linux. `llvm-objdump` reports `platform ios`, `minos 17.0`. Only compile ran; the App target, link, resources, embed and signing were not run, and nothing was executed on a device.

### Resolved by INIX-082: `-DDEBUG` dropped on the simulator (resolver bug, fixed)

> Superseded: 3.INIX-082 checked this against swift-build's real macro resolver, confirmed a bug and fixed it; see `inix-082-xcodebuild-oracle.md`. The text below is the original finding. The plan artifact was regenerated; the sha256 for it in the INIX-014 evidence record is the pre-fix value.


In the fixture, `OTHER_SWIFT_FLAGS[sdk=iphonesimulator*]` sits in `Base.xcconfig` and `Debug.xcconfig` adds `-DDEBUG` unconditionally afterwards. The prototype lets a matching conditional win within the whole xcconfig layer, so Debug simulator gets `-DCOMMON -DBASE -DSIMULATOR` and loses `-DDEBUG`. This is the documented "more specific wins" rule, but it has not been checked against `xcodebuild`, and it changes behaviour (`#if DEBUG`). This is not accepted behaviour: it may be a resolver bug, and real Xcode may keep `-DDEBUG`. It is recorded in `semantics_unverified`, tracked as 3.INIX-082, and needs an Apple oracle or a published Xcode reference before the rule is trusted.

## 4. Direct support versus migration

**Direct (read the project as it is):** target graph, configurations, xcconfig and condition resolution for `sdk` and `config`, Sources, Frameworks, plain Resources, Copy Files, local SwiftPM packages, scheme build entries, launch arguments and environment. The reader plus a per-target compile and link driver can run these without a manifest.

**Migrate to a new manifest (the reader reports, the author rewrites):**

1. Run Script phases. They depend on Xcode's environment and may touch anything. A manifest step needs declared inputs, outputs, an env contract and a sandbox. Until rewritten, the plan must fail the build, not skip the phase.
2. Scheme pre and post actions, same reason.
3. Compiled resources (assets, storyboards, strings) until 3.INIX-016 gives Linux tools.
4. Signing-bearing copy phases (`CodeSignOnCopy`) and embed destinations, until the signing stage exists.
5. `[arch=]`, build rules, aggregate and legacy targets, unmodelled build settings, user schemes.

**Verdict:** partial. Direct ingestion is credible for the structural and settings-resolution half, and `xcodeproj-plan-v1` is a usable intermediate. It is not a drop-in for Xcode: layer and conditional semantics are unverified, built-in settings are missing, and scripts and actions must migrate. Recommended scope for the new manifest (feeds 9.INIX-057): treat the `.xcodeproj` as an importer that generates the manifest plus an explicit migration report, with the plan JSON as the import contract, rather than as the long-term source of truth. Swift Build gives no shortcut: it needs a PIF producer, and nothing open produces one from a `.xcodeproj`.

## 5. Not done

No `xcodebuild` oracle, no Objective-C or C targets, no test targets, no extensions or multi-platform targets, no Xcode 16 synchronised groups (`PBXFileSystemSynchronizedRootGroup`), no `.xcconfig` use of `$(inherited)` across the project layer, no `xcbuild`. The Swift smoke compiled one target only.
