# INIX-087: clang resource headers in the Darwin Swift SDK bundle

Task: 2.INIX-087. Date 2026-10-17. Everything ran on x86-64 Linux (kernel 7.1.5); no Apple host. Evidence: `docs/research/evidence/inix-087-evidence.json` (`evidence-v1`, valid against `schemas/evidence-v1.schema.json`). Tools: `scripts/swift-sdk/fix_clang_headers.py` (with a `--dry-run` self-test) and `scripts/swift-sdk/make_evidence.py`. Compile and link only; nothing was run, so runtime is `unverified`.

## 1. Problem

Finding from 4.INIX-020: the bundle that `xtool sdk build` made from the Xcode 27.0 SDKs has no `usr/lib/clang/*/include`. Any Swift import of a clang module (AVFoundation, CoreLocation, even Foundation's C modules) fails with `'stdbool.h' file not found` and `module '_c_standard_library_obsolete' requires feature 'found_incompatible_headers__check_search_paths'`. The SDK's own modulemap (`usr/include/DarwinFoundation1.modulemap`) deliberately raises that second error when the compiler's builtin headers are not on the search path.

## 2. How the bundle finds the headers

`swift-sdk.json` gives `swiftResourcesPath` = `Developer/Toolchains/XcodeDefault.xctoolchain/usr/lib/swift`. Swift's clang importer takes the clang resource directory as `<swift resource dir>/clang`, so the bundle needs `usr/lib/swift/clang` to resolve to a directory with `include/stdbool.h`. In an OSS Linux toolchain that entry is a symlink `lib/swift/clang -> ../clang/21`; in Xcode it is `-> ../clang/<N>` too. `includeSearchPaths` and `toolset.json` are not involved (the first lists only `usr/lib` of the platform, the second the linker, librarian and `-use-ld=lld`). `xtool sdk build` copies `Toolchains/` from the Xcode it is given; here that was the Xcode 26.0 stand-in tree, which has `usr/lib/clang/17` holding `lib/` and `share/` only, and `swift/clang -> ../clang/17`. Apple's own headers belong to the Xcode toolchain, and the Cirrus extraction of Xcode 27.0 holds platform SDKs only, so they are not available there.

## 3. Which headers

| Candidate | Version | Verdict |
|---|---|---|
| Swift 6.4.1 toolchain `usr/lib/clang/21/include` | clang 21.0.0 (`swiftlang/llvm-project`), the clang that `swiftc` 6.4.1 embeds; 253 files | **chosen** |
| LLVM 23.1.3 `lib/clang/23/include` | clang 23 | rejected: newer than the importer, not the same fork |
| Xcode 26.0 `usr/lib/clang/17/include` (read from the disk image into scratch) | clang 17 | rejected, tested: fails |

Reasons. The headers are parsed by the clang inside `swiftc`, not by the Xcode clang, so they must match that one. `swiftc` 6.4.1 embeds clang 21; the Xcode 27 SDK interfaces say `swiftlang-6.4.0.31.4 clang-2100.3.31.1`, which is Apple's clang 21 as well, so the Swift 6.4.1 headers are also the closest match to what Apple's Xcode 27 toolchain ships. Experiment: a bundle copy with the Xcode 26 clang 17 headers (`--headers ... --major 17`) gets past `stdbool.h` but fails in `arm_neon.h` (`incompatible constant for this __builtin_neon function`), because the headers are older than the parser (command `x17-ios`). Clang 17 headers are therefore not correct for the 6.4.1 importer, even though the original bundle's layout is the Xcode 26 one. The script therefore takes `--swift-toolchain` and reads the major version from that toolchain's `bin/clang`. Pair the bundle with the same Swift toolchain version when it is used.

## 4. The fix

`fix_clang_headers.py --bundle <darwin.artifactbundle> --swift-toolchain <swift usr> --out <new bundle>` writes a new bundle. It never touches the source and refuses to overwrite `--out`. Everything not on the path to `usr/lib` is a symlink to the source (`--copy` copies instead). Under `usr/lib`: `clang/21/include` is a real copy of the toolchain headers (15 MB), `clang/17` and any other versions are kept, and `swift/` mirrors the source with `clang -> ../clang/21`. `--dry-run --work <dir>` builds a synthetic bundle and toolchain and checks the layout, that the source tree is unchanged, and that overwriting and a toolchain without `stdbool.h` are refused (`self-test ok`).

Run here: `python3 -I scripts/swift-sdk/fix_clang_headers.py --bundle ~/.swiftpm/swift-sdks/darwin.artifactbundle --swift-toolchain <swift-6.4.1 usr> --out $SCRATCH/sdks/darwin.artifactbundle`. The installed bundle was not modified and `xtool sdk install` was not run; builds used `--swift-sdks-path`.

## 5. Results

The probe package `ClangImports` imports Foundation, AVFoundation and CoreLocation, then UIKit (`UIView`) or AppKit (`NSView`), and calls `AVCaptureDevice.authorizationStatus` and `CLLocationManager`. `swift build --build-system native --swift-sdks-path ... --swift-sdk <triple>`, no `-Xcc` flag, no `unsafeFlags`.

| Cell | Bundle | Result |
|---|---|---|
| arm64-apple-ios, UIKit | corrected | pass (about 110 s on a loaded host) |
| arm64-apple-ios-simulator, UIKit | corrected | pass |
| arm64-apple-macosx release, AppKit | corrected | pass |
| arm64-apple-macosx debug | corrected | compiles and links; fails only at `unable to spawn process 'codesign'` (known from 3.INIX-013) |
| arm64-apple-ios | original | **fails**: `'stdbool.h' file not found`, `found_incompatible_headers__check_search_paths` |
| arm64-apple-macosx | original | **fails**: same module error |
| arm64-apple-ios | clang 17 headers | **fails** in `arm_neon.h` |

## 6. Upstream fix (xtool issue text, not filed)

> **`xtool sdk build` produces a Swift SDK without clang resource headers; every clang-module import fails.**
> Swift SDKs built from Xcode 27.0 SDKs with xtool 1.22.2 contain `Toolchains/XcodeDefault.xctoolchain/usr/lib/clang/<N>` without `include/`, and `usr/lib/swift/clang` points at it. With Swift 6.4.1 on Linux, `import Foundation` for the C-module overlays and any `import AVFoundation` or `import CoreLocation` then fail with `'stdbool.h' file not found` and `module '_c_standard_library_obsolete' requires feature 'found_incompatible_headers__check_search_paths'`. Expected: the bundle ships the builtin headers matching the Swift compiler's embedded clang (Swift 6.4: clang 21; `swift-frontend` resource dir `lib/clang/21/include`), and `swift/clang` points at that directory. Because the importer, not Apple's clang, parses them, headers from an older Xcode toolchain (clang 17) are wrong (`arm_neon.h` errors). Suggested: copy `lib/clang/<N>/include` from the Swift toolchain xtool already requires (6.4 or later) during `sdk build`, or declare it a documented install step. Repro: build any package that imports AVFoundation with `--swift-sdk arm64-apple-ios`.

## 7. Global bundle state (reported, not changed)

On first inspection (about 13:05 ICT), `~/.swiftpm/swift-sdks/darwin.artifactbundle/Developer/Toolchains/XcodeDefault.xctoolchain/usr/lib/clang/17` held `lib/` and `share/` only (directory mtime 10:06). This work did not delete or move anything there; the work started later and never wrote to the installed bundle. The coordinator asked for `clang/17/include` to be restored from the Xcode 26 disk image. The extraction was done into scratch (`hfstar` on `1.hfsx`, 255 files, 15 MB, tree sha256 `ec08a30c...0e56`), but writing into the global bundle was denied by the permission system, so it was not restored. Note that restoring clang 17 headers would not give working imports for the 6.4.1 importer (section 3); the corrected bundle is the fix.

## 8. Not done

Runtime; tvOS, watchOS and visionOS bundles (the same fix applies, untested); macOS debug builds (need `codesign`); the Swift Build backend; a real `xtool sdk build` with the fix; Xcode 27's own clang headers (no Xcode 27 `Toolchains/` tree is available without an Apple login).
