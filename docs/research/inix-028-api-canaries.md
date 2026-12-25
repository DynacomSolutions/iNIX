# INIX-028: current-release API canaries and the latest-SDK gate

Row 5.INIX-028. Result: **partial**. All five platforms compile, link and pass the gate against the Xcode 27.0 SDKs, and fail as expected against the Xcode 26.0 SDKs. Nothing was executed (no Apple device), so the availability guards are untested at runtime. Evidence: `docs/research/evidence/inix-028-evidence.json` (valid against `schemas/evidence-v1.schema.json`).

## Canaries

Defined in `examples/api-canaries/canaries.json`, sources in `examples/api-canaries/src/`, mapped into `examples/shared-core/coverage.json` (`canaries`). Each is exercised behind an availability guard (`#available` or `@available`) and exported as a C symbol so the gate can find it in the linked Mach-O. The same four canaries cover all five platforms (macOS, iOS, tvOS, watchOS, visionOS), because each API is 27.0 on every one of them.

| Id | Kind | Surface | Inventory row | Availability text recorded from the 27.0 SDK |
|---|---|---|---|---|
| system-stat | API | Swift | `system-stat` | `@available(anyAppleOS 27.0, *)` on `public struct Stat` (System.swiftmodule swiftinterface) |
| nstextblock-edge-width | API | Objective-C | `uikit-nstexttable` | `API_AVAILABLE(macos(27.0), ios(27.0), tvos(27.0), visionos(27.0), watchos(27.0))` on `-[NSTextBlock setWidth:type:forLayer:rectEdge:]` (UIKit and AppKit `NSTextTable.h`) |
| swift64-module-selector | compiler | Swift | none | `swift-compiler-version: Apple Swift version 6.4 (swiftlang-6.4.0.31.4 clang-2100.3.31.1)`; the interfaces use `Module::name` selectors, which the canary also uses (`Swift::Int`, `System::Stat`) |
| swift64-any-apple-os | compiler | Swift | none | `@available(anyAppleOS 27.0, *)`; the canary guards with `#available(anyAppleOS 27.0, *)` |

Notes:
- `system-stat` has a Swift surface only. `System.Stat` has no Objective-C declaration, so the Objective-C surface comes from the second API. Both rows are `new_in_27 = yes` and owned by 5.INIX-028 in the inventory CSV.
- The macOS enum names `NSTextBlockAbsoluteValueType` and `NSTextBlockBorder` are deprecated and unavailable off macOS; the canary uses the cross-platform `NSTextBlockValueTypeAbsolute` and `NSTextBlockLayerBorder`.
- The recorded availability text is copied by `run.py` from the SDK files at build time, so a stale claim cannot survive a run.

## Builds

Direct `swiftc` 6.4.1 and `clang` 23.1.3 with `ld64.lld`, explicit `-sdk` and `-isysroot`, and the minimal Swift resource directory of `scripts/macos-cross/run.py`. The global `darwin.artifactbundle` is not used. Targets: arm64 macOS 14.0, iOS 17.0, tvOS 17.0, watchOS 10.0 and visionOS 1.0 (the `shared-core` deployment floors), so every canary is genuinely guarded.

`__isPlatformVersionAtLeast`, which clang emits for Objective-C `@available`, comes from Darwin compiler-rt, which the Linux toolchain lacks. `src/compiler_rt_shim.c` provides a weak stand-in so the link succeeds. The binary is never run; a real compiler-rt would override it.

| Check | Expected | Result |
|---|---|---|
| Xcode 27.0 SDK, Swift canaries compile | pass | pass, 5 of 5 platforms |
| Xcode 27.0 SDK, Objective-C canary compile | pass | pass, 5 of 5 |
| Xcode 27.0 SDK, link and gate at floor 27.0 | pass | pass, 5 of 5 |
| Xcode 26.0 SDK, Swift canaries | fail | fail, `cannot find type 'System::Stat' in scope` |
| Xcode 26.0 SDK, Objective-C canary | fail | fail, `use of undeclared identifier` (`NSTextBlock` on iOS, tvOS, watchOS, visionOS; `NSTextBlockValueTypeAbsolute` on macOS) |
| Xcode 26.0 SDK, canary-free app, gate | fail | fail: SDK below floor and canaries missing |
| 27.0 SDK, unguarded 27 API, deployment target below 27 | fail | fail, `'Stat' is only available in <platform> 27.0 or newer` and `[-Werror,-Wunguarded-availability-new]` for Objective-C |

The old-SDK negative for the Swift canary reports "cannot find" rather than "only available in" because the 26 interfaces do not declare the type at all. The "only available in" diagnostic appears in the unguarded-use negative.

## Latest-SDK acceptance gate

`scripts/api-canaries/gate.py check --binary EXE --platform P [--floor V] [--results JSON]` parses the thin 64-bit Mach-O directly (no LLVM needed) and fails when:

1. `LC_BUILD_VERSION` platform is not the requested platform;
2. the recorded `sdk` is below the floor;
3. any canary symbol from `canaries.json` is not defined in the binary;
4. with `--results`, a canary has no recorded availability text containing the expected substring.

Floors are in `canaries.json`, and the self-test requires them to equal the stable SDK column of `docs/research/inix-002-platform-matrix.md` section 2.2 (iOS 27.1, others 27). `--floor` overrides them. `gate.py --self-test` builds synthetic Mach-O images and checks eleven cases, including the cases below.

**iOS floor (27.0 history; 5.INIX-518 reran against the 27.1 image and the iOS gate at 27.1 now passes, `inix-518-sdk-27-1-stable.md`).** The matrix floor is 27.1, but only the 27.0 SDKs were obtainable (Cirrus image, INIX-006 section 7). Recorded results for the real iOS 27.0 binary: `--floor 27.0` passes; `--floor 27.1` and the default manifest floor fail with `SDK 27.0 is below the iOS floor 27.1`. The gate for iOS therefore stays red until a 27.1 SDK is available, which is the intended behaviour. The other four platforms pass at their manifest floor of 27.0.

## Reproduce

```sh
python3 -I scripts/api-canaries/gate.py --self-test
python3 -I scripts/coverage/validate.py && python3 -I scripts/coverage/validate.py --self-test
systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M \
  python3 -I scripts/api-canaries/run.py --data <iNIX .data folder> --work <empty dir> --repo <absolute repo path> \
  --out docs/research/evidence/inix-028-evidence.json --schema schemas/evidence-v1.schema.json
go test ./...
```

Inputs: Xcode 27.0 SDKs under `downloads/xcode-27-cirrus/sdks/`, Xcode 26.0 SDKs under `downloads/xcode-disk-26/sdk-hfstar/Xcode.app/Contents/Developer/Platforms/`, Swift 6.4.1 and LLVM 23.1.3 under `downloads/`. Nothing is written into `downloads/`. The first run is slow (cold module caches, about 10 minutes for five platforms).

## Not covered

Runtime execution of any canary; iOS 27.1, tvOS, watchOS and visionOS 27.1 SDKs; iPadOS and Mac Catalyst (the iPadOS cell reuses the iOS SDK); simulator slices; signing and packaging; the SwiftUI, AppKit and other new-in-27 inventory rows owned by 5.INIX-028 (this row picks a minimal set, not the full 53). The inventory CSV status columns are unchanged.
